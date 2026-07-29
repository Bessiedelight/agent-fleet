from __future__ import annotations

import logging
import os
from typing import Any

from fleet.state import Finding

log = logging.getLogger(__name__)

try:
    from langgraph.store.postgres import PostgresStore
    from langchain_community.embeddings.fastembed import FastEmbedEmbeddings

    _CONN = os.getenv("REVIEW_MEMORY_CONN", "")
    if _CONN:
        _embeddings = FastEmbedEmbeddings(model_name="BAAI/bge-small-en-v1.5")
        store = PostgresStore.from_conn_string(
            _CONN,
            index={"embed": _embeddings, "dims": 384, "fields": ["text"]},
        )
    else:
        store = None
except Exception:
    store = None


class _InMemoryStore:
    def __init__(self) -> None:
        self._data: dict[tuple, list[dict]] = {}

    def search(self, namespace: tuple, query: str, limit: int = 5) -> list[Any]:
        items = self._data.get(namespace, [])
        query_lower = query.lower()

        class _Item:
            def __init__(self, value: dict) -> None:
                self.value = value

        # Filter by query substring so the fallback path approximates semantic
        # search rather than silently returning unrelated items.
        matched = [
            _Item(v)
            for v in items
            if query_lower in str(v).lower()
        ]
        # If nothing matched the query, fall back to recency order so the
        # caller still gets *some* context rather than an empty list.
        return (matched or [_Item(v) for v in items])[:limit]

    def put(self, namespace: tuple, key: str, value: dict) -> None:
        self._data.setdefault(namespace, []).append(value)


_fallback_store = _InMemoryStore()


def _get_store():
    return store if store is not None else _fallback_store


def search_similar_findings(
    repo_name: str,
    query: str,
    limit: int = 5,
) -> list[dict]:
    """Return past findings (with human verdicts) semantically similar to *query*.

    Each returned dict has the shape::

        {
            "summary": str,          # title + explanation
            "severity": str,
            "agent": str,
            "human_verdict": str,    # "approve" | "reject" | "refine"
        }
    """
    s = _get_store()
    namespace = (repo_name, "findings")
    try:
        results = s.search(namespace, query=query, limit=limit)
        return [item.value for item in results if "human_verdict" in item.value]
    except Exception:
        log.exception("search_similar_findings failed for query '%s'.", query)
        return []


def load_memory_context(state: dict) -> dict:
    s = _get_store()
    repo_name = state.get("repo_name", "unknown")
    namespace = (repo_name, "findings")
    context_by_agent: dict[str, str] = {}
    prior_verdicts_by_agent: dict[str, list[dict]] = {}

    for agent_name in state.get("relevant_agents") or []:
        files_str = ', '.join(state.get('changed_files') or [])
        query = f"{agent_name} issues in files: {files_str}"
        try:
            results = s.search(namespace, query=query, limit=5)
            items = [item.value for item in results]
            # ── Prior context (summaries only) for the agent system prompt ──
            summaries = [v.get("summary", "") for v in items]
            context_by_agent[agent_name] = "\n".join(summaries) if summaries else "No prior findings."
            # ── Prior verdicts: only items where a human has weighed in ──────
            prior_verdicts_by_agent[agent_name] = [
                v for v in items if "human_verdict" in v
            ]
        except Exception:
            log.exception(
                "Memory store failed for agent '%s' — using empty context.", agent_name
            )
            context_by_agent[agent_name] = "No prior findings."
            prior_verdicts_by_agent[agent_name] = []

    rules_namespace = (repo_name, "rules")
    try:
        rules = s.search(rules_namespace, query="coding rules", limit=20)
        context_by_agent["team_rules"] = [r.value.get("text", "") for r in rules]
    except Exception:
        log.exception("Memory store failed fetching team rules — using empty list.")
        context_by_agent["team_rules"] = []

    return {
        "memory_context": context_by_agent,
        "prior_verdicts": prior_verdicts_by_agent,
    }


def persist_finding(repo_name: str, finding: Finding, human_verdict: str) -> None:
    """Persist a finding + its human verdict into the knowledge base.

    The stored record is later retrieved by :func:`load_memory_context` and
    :func:`search_similar_findings` to surface past human decisions to agents
    on future reviews.
    """
    s = _get_store()
    namespace = (repo_name, "findings")
    s.put(
        namespace,
        key=f"{finding.file_path}:{finding.line_start}:{finding.title}",
        value={
            "summary": f"{finding.title}: {finding.explanation}",
            "severity": finding.severity,
            "agent": finding.agent,
            "human_verdict": human_verdict,
            # Store suggestion so future agents can re-use it
            "suggestion": finding.suggestion,
        },
    )
    log.info(
        "Persisted finding to KB: [%s] %s → verdict=%s",
        finding.severity,
        finding.title,
        human_verdict,
    )
