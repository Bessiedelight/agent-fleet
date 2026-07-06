from __future__ import annotations

import logging
import os
from typing import Any

from fleet.state import Finding

log = logging.getLogger(__name__)

try:
    from langgraph.store.postgres import PostgresStore
    from langchain_anthropic import AnthropicEmbeddings

    _CONN = os.getenv("REVIEW_MEMORY_CONN", "")
    if _CONN:
        _embeddings = AnthropicEmbeddings(model="claude-embedding-v1")
        store = PostgresStore.from_conn_string(
            _CONN,
            index={"embed": _embeddings, "dims": 1536, "fields": ["text"]},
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


def load_memory_context(state: dict) -> dict:
    s = _get_store()
    namespace = (state["repo_name"], "findings")
    context_by_agent: dict[str, str] = {}

    for agent_name in state["relevant_agents"]:
        query = f"{agent_name} issues in files: {', '.join(state['changed_files'])}"
        try:
            results = s.search(namespace, query=query, limit=5)
            summaries = [item.value.get("summary", "") for item in results]
            context_by_agent[agent_name] = "\n".join(summaries) if summaries else "No prior findings."
        except Exception:
            log.exception(
                "Memory store failed for agent '%s' — using empty context.", agent_name
            )
            context_by_agent[agent_name] = "No prior findings."

    rules_namespace = (state["repo_name"], "rules")
    try:
        rules = s.search(rules_namespace, query="coding rules", limit=20)
        context_by_agent["team_rules"] = [r.value.get("text", "") for r in rules]
    except Exception:
        log.exception("Memory store failed fetching team rules — using empty list.")
        context_by_agent["team_rules"] = []

    return {"memory_context": context_by_agent}


def persist_finding(repo_name: str, finding: Finding, human_verdict: str) -> None:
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
        },
    )
