from __future__ import annotations

import json
import logging
import os

from langchain_anthropic import ChatAnthropic

_ALL_AGENTS = [
    "security",
    "auth",
    "performance",
    "api",
    "testing",
    "architecture",
    "ui_ux",
    "accessibility",
    "seo",
    "code_quality",
]

_ROUTING_SYSTEM = """You are a triage engineer. Given a list of changed files \
and a git diff summary, return a JSON array of agent names to activate. \
Available agents: security, auth, performance, api, testing, architecture, \
ui_ux, accessibility, seo, code_quality. Only include agents genuinely \
relevant to the changes. Return ONLY a JSON array, nothing else. \
Example: ["security", "performance", "testing"]"""

log = logging.getLogger(__name__)


def select_relevant_agents(state: dict) -> dict:
    changed = state.get("changed_files", [])
    raw_diff = state.get("raw_diff", "")

    if not changed and not raw_diff:
        return {"relevant_agents": _ALL_AGENTS}

    try:
        anthropic_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not anthropic_key:
            raise RuntimeError("no key")

        llm = ChatAnthropic(model="claude-sonnet-4-5", temperature=0)
        user_msg = (
            f"Changed files: {', '.join(changed)}\n\n"
            f"Diff:\n{raw_diff}"
        )
        response = llm.invoke(
            [
                {"role": "system", "content": _ROUTING_SYSTEM},
                {"role": "user", "content": user_msg},
            ]
        )
        # json is already imported at the top of this module
        text = response.content.strip()
        agents = json.loads(text)
        valid = [a for a in agents if a in _ALL_AGENTS]
        return {"relevant_agents": valid or _ALL_AGENTS}
    except Exception:
        log.exception("Routing LLM failed — activating all agents as fallback.")
        return {"relevant_agents": _ALL_AGENTS}
