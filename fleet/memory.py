from __future__ import annotations

import os
from typing import Any

from fleet.state import Finding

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

        class _Item:
            def __init__(self, value: dict) -> None:
                self.value = value

        return [_Item(v) for v in items[:limit]]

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
        results = s.search(namespace, query=query, limit=5)
        summaries = [item.value.get("summary", "") for item in results]
        context_by_agent[agent_name] = "\n".join(summaries) if summaries else "No prior findings."

    rules_namespace = (state["repo_name"], "rules")
    rules = s.search(rules_namespace, query="coding rules", limit=20)
    context_by_agent["team_rules"] = [r.value.get("text", "") for r in rules]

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
