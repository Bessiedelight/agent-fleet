from __future__ import annotations

from langgraph.types import interrupt

from fleet.state import Finding


def human_review_checkpoint(state: dict) -> dict:
    findings: list[Finding] = state.get("findings", [])

    risky = [
        f
        for f in findings
        if f.severity == "critical" or f.confidence < 0.75 or f.requires_human_review
    ]

    if not risky:
        return {"human_decisions": {}}

    decisions = interrupt(
        {
            "type": "review_required",
            "message": (
                f"{len(risky)} finding(s) need your review before this report is finalized."
            ),
            "findings": [f.model_dump() for f in risky],
        }
    )
    return {"human_decisions": decisions or {}}
