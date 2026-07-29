from __future__ import annotations

import logging

from langchain_core.messages import AIMessage, HumanMessage

log = logging.getLogger(__name__)

_FILENAME_PLACEHOLDER = "pasted_code.py"

_HELP_TEXT = (
    "Paste the source code you want reviewed and I'll run the full Fleet analysis on it.\n\n"
    "**Tips:**\n"
    "- Paste a complete file or a specific function/class\n"
    "- Optionally start your message with a filename, e.g.:\n"
    "  `[auth/views.py]`\n"
    "  followed by the code on the next line\n"
    "- To review a git diff instead, use the CLI: `python main.py <file.diff>`"
)


def _parse_message(content: str) -> tuple[str, str]:
    """Return (filename, code).  Supports optional [filename] header line."""
    content = content.strip()
    if content.startswith("[") and "]" in content:
        end = content.index("]")
        filename = content[1:end].strip() or _FILENAME_PLACEHOLDER
        code = content[end + 1 :].strip()
    else:
        filename = _FILENAME_PLACEHOLDER
        code = content
    return filename, code


def chat_ingest(state: dict) -> dict:
    """
    Entry node for the LangSmith Studio chat interface.

    Reads the latest HumanMessage, extracts pasted source code, and
    synthesises the fields the rest of the pipeline expects so every
    downstream node (orchestrator, agents, aggregator) works unchanged.
    """
    messages: list = state.get("messages", [])

    # Find the last human message
    human_msgs = [m for m in messages if isinstance(m, HumanMessage)]
    if not human_msgs:
        return {
            "messages": [AIMessage(content=_HELP_TEXT)],
            "raw_diff": "",
            "changed_files": [],
            "diff_token_count": 0,
            "needs_splitting": False,
            "impact_slice": "",
            "findings": [],
            "memory_context": {},
            "human_decisions": {},
            "final_report": None,
            "pr_number": 0,
            "repo_name": "chat-review",
            "repo_root": ".",
            "_old_sources": {},
        }

    last_content: str = human_msgs[-1].content

    # Empty or help request
    if not last_content.strip() or last_content.strip().lower() in ("help", "?"):
        return {
            "messages": [AIMessage(content=_HELP_TEXT)],
            "raw_diff": "",
            "changed_files": [],
            "diff_token_count": 0,
            "needs_splitting": False,
            "impact_slice": "",
            "findings": [],
            "memory_context": {},
            "human_decisions": {},
            "final_report": None,
            "pr_number": 0,
            "repo_name": "chat-review",
            "repo_root": ".",
            "_old_sources": {},
        }

    filename, code = _parse_message(last_content)
    log.info("chat_ingest: reviewing pasted code as '%s' (%d chars)", filename, len(code))

    # Wrap the pasted code in a minimal unified-diff envelope so every
    # downstream node that reads `raw_diff` gets something sensible.
    pseudo_diff = (
        f"diff --git a/{filename} b/{filename}\n"
        f"--- a/{filename}\n"
        f"+++ b/{filename}\n"
        f"@@ -0,0 +1,{len(code.splitlines())} @@\n"
        + "\n".join(f"+{line}" for line in code.splitlines())
    )

    from fleet.preprocessing import measure_diff

    token_count, needs_splitting = measure_diff(pseudo_diff)

    return {
        "raw_diff": pseudo_diff,
        "changed_files": [filename],
        "_old_sources": {},
        "diff_token_count": token_count,
        "needs_splitting": needs_splitting,
        "impact_slice": "",
        "findings": [],
        "memory_context": {},
        "human_decisions": {},
        "final_report": None,
        "pr_number": 0,
        "repo_name": "chat-review",
        "repo_root": ".",
    }
