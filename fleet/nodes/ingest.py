from __future__ import annotations

import os

from fleet.preprocessing import (
    build_impact_slice,
    detect_signature_changes,
    measure_diff,
)


def _get_old_and_new(file_path: str, state: dict) -> tuple[str, str]:
    full_path = os.path.join(state.get("repo_root", "."), file_path)
    try:
        new_src = open(full_path, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        new_src = ""
    old_src = state.get("_old_sources", {}).get(file_path, "")
    return old_src, new_src


def ingest_pull_request(state: dict) -> dict:
    raw_diff = state.get("raw_diff", "")
    if not raw_diff.strip():
        return {
            "diff_token_count": 0,
            "needs_splitting": False,
            "impact_slice": "",
            "findings": [],
            "memory_context": {},
            "human_decisions": {},
            "final_report": None,
        }

    token_count, needs_splitting = measure_diff(raw_diff)

    sig_changes = []
    for file_path in state.get("changed_files", []):
        if not file_path.endswith(".py"):
            continue
        old_src, new_src = _get_old_and_new(file_path, state)
        if old_src or new_src:
            sig_changes.extend(detect_signature_changes(file_path, old_src, new_src))

    impact_slice = build_impact_slice(sig_changes, state.get("repo_root", "."))

    return {
        "diff_token_count": token_count,
        "needs_splitting": needs_splitting,
        "impact_slice": impact_slice,
        "findings": [],
        "memory_context": {},
        "human_decisions": {},
        "final_report": None,
    }
