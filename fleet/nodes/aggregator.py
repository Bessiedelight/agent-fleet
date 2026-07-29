from __future__ import annotations

from collections import defaultdict
import copy
import logging

from langchain_core.messages import AIMessage

from fleet.git_utils import make_decision_key
from fleet.memory import persist_finding, search_similar_findings
from fleet.state import Finding

log = logging.getLogger(__name__)

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
SEVERITY_WEIGHT = {"critical": 40, "high": 15, "medium": 5, "low": 1, "info": 0}


def aggregate_and_finalize(state: dict) -> dict:
    findings: list[Finding] = list(state.get("findings", []))
    human_decisions: dict = state.get("human_decisions", {})

    approved: list[Finding] = []
    for f in findings:
        key = make_decision_key(f.agent, f.file_path, f.line_start, f.title)
        verdict = human_decisions.get(key, "approve")
        if verdict == "reject":
            continue
        if verdict == "refine" and key in human_decisions:
            # Apply the human's correction: the value for a refine verdict is
            # expected to be a string containing the corrected explanation.
            correction = human_decisions[key]
            if isinstance(correction, str) and correction not in ("refine", ""):
                f = copy.copy(f)
                f.explanation = f"{f.explanation}\n[Human correction]: {correction}"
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

    # ── Persist every approved finding + its human verdict into the KB ────────
    repo_name = state.get("repo_name", "unknown")
    for f in deduped:
        key = make_decision_key(f.agent, f.file_path, f.line_start, f.title)
        verdict = human_decisions.get(key, "approve")
        try:
            persist_finding(repo_name, f, verdict)
        except Exception:
            log.exception("Failed to persist finding '%s' to KB.", f.title)

    # ── Attach prior KB verdicts to each finding in the report ───────────────
    # We search the KB once per finding so the report shows whether a similar
    # issue was previously approved / rejected by a human reviewer.
    findings_with_history: list[dict] = []
    for f in deduped:
        fd = f.model_dump()
        query = f"{f.title} {f.explanation[:120]}"
        similar = search_similar_findings(repo_name, query, limit=3)
        if similar:
            fd["prior_similar"] = [
                {
                    "summary": s["summary"],
                    "human_verdict": s["human_verdict"],
                    "severity": s["severity"],
                }
                for s in similar
            ]
        findings_with_history.append(fd)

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
        "repo_name": repo_name,
        "security_rating": security_rating,
        "summary_counts": dict(counts),
        "flag": flag,
        # Each finding now carries a `prior_similar` list when available
        "findings": findings_with_history,
    }

    result: dict = {"final_report": report}

    # ── Chat reply for LangSmith Studio ───────────────────────────────────────
    if state.get("messages"):
        flag_icon = {"clear": "✅", "needs_attention": "⚠️", "blocked": "🚫"}.get(flag, "❓")
        lines = [
            f"{flag_icon} **Fleet Review Complete** — Security Rating: **{security_rating}/100**",
            "",
        ]
        if not deduped:
            lines.append("No issues found. Code looks clean! 🎉")
        else:
            count_str = "  |  ".join(f"{k.upper()}: {v}" for k, v in counts.items())
            lines.append(f"**Findings:** {count_str}")
            lines.append("")
            for fd in findings_with_history:
                prior_note = ""
                if fd.get("prior_similar"):
                    verdicts = ", ".join(
                        f"`{p['human_verdict']}`" for p in fd["prior_similar"]
                    )
                    prior_note = f"\n📚 *Similar past issue — human verdict(s): {verdicts}*"
                lines.append(
                    f"**[{fd['severity'].upper()}]** `{fd['file_path']}:{fd['line_start']}` — {fd['title']}\n"
                    f"> {fd['explanation']}\n"
                    f"💡 *{fd['suggestion']}*"
                    f"{prior_note}"
                )
                lines.append("")
        result["messages"] = [AIMessage(content="\n".join(lines))]

    return result
