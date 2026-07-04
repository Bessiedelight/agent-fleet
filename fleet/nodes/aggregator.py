from __future__ import annotations

from collections import defaultdict

from fleet.state import Finding

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
SEVERITY_WEIGHT = {"critical": 40, "high": 15, "medium": 5, "low": 1, "info": 0}


def aggregate_and_finalize(state: dict) -> dict:
    findings: list[Finding] = list(state.get("findings", []))
    human_decisions: dict = state.get("human_decisions", {})

    approved: list[Finding] = []
    for f in findings:
        key = f"{f.agent}:{f.file_path}:{f.line_start}:{f.title}"
        verdict = human_decisions.get(key, "approve")
        if verdict != "reject":
            if verdict == "refine" and key in human_decisions:
                pass
            approved.append(f)

    seen: dict[tuple, Finding] = {}
    for f in approved:
        bucket = (f.file_path, f.line_start // 5)
        if (
            bucket not in seen
            or SEVERITY_ORDER[f.severity] < SEVERITY_ORDER[seen[bucket].severity]
        ):
            seen[bucket] = f

    deduped = sorted(seen.values(), key=lambda f: SEVERITY_ORDER[f.severity])

    security_findings = [f for f in deduped if f.agent in ("security", "auth")]
    penalty = sum(SEVERITY_WEIGHT[f.severity] for f in security_findings)
    security_rating = max(0, 100 - penalty)

    counts: dict[str, int] = defaultdict(int)
    for f in deduped:
        counts[f.severity] += 1

    if security_rating < 50:
        flag = "blocked"
    elif deduped:
        flag = "needs_attention"
    else:
        flag = "clear"

    report = {
        "pr_number": state.get("pr_number"),
        "repo_name": state.get("repo_name"),
        "security_rating": security_rating,
        "summary_counts": dict(counts),
        "flag": flag,
        "findings": [f.model_dump() for f in deduped],
    }
    return {"final_report": report}
