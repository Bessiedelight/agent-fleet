from __future__ import annotations

import logging

from langchain_anthropic import ChatAnthropic

from fleet.prompts import PROMPT_MAP
from fleet.state import Finding

log = logging.getLogger(__name__)


def _build_agent(agent_name: str, system_prompt_template: str):
    llm = ChatAnthropic(model="claude-sonnet-4-5", temperature=0)
    structured_llm = llm.with_structured_output(list[Finding])

    def agent_node(state: dict) -> dict:
        memory_snippet = state.get("memory_context", {}).get(
            agent_name, "No prior findings."
        )
        impact = state.get("impact_slice", "")
        system = system_prompt_template.format(memory_context=memory_snippet)

        user_content = state.get("diff_slice") or state.get("raw_diff", "")
        if impact:
            user_content = f"=== IMPACT SLICE ===\n{impact}\n\n=== DIFF ===\n{user_content}"

        try:
            result: list[Finding] = structured_llm.invoke(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_content},
                ]
            )
        except Exception:
            log.exception("Agent '%s' failed — returning empty findings.", agent_name)
            result = []

        for finding in result:
            finding.agent = agent_name

        return {"findings": result}

    agent_node.__name__ = f"{agent_name}_agent"
    return agent_node


AGENT_REGISTRY: dict[str, callable] = {
    name: _build_agent(name, prompt) for name, prompt in PROMPT_MAP.items()
}
