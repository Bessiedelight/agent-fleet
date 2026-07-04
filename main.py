from __future__ import annotations

import argparse
import json
import os
import sys
import uuid

from fleet.graph import graph
from fleet.memory import persist_finding
from fleet.state import Finding


def _read_diff(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _extract_changed_files(raw_diff: str) -> list[str]:
    import re

    return re.findall(r"^diff --git a/.+? b/(.+?)$", raw_diff, re.MULTILINE)


def _print_report(report: dict) -> None:
    flag_icons = {"clear": "✅", "needs_attention": "⚠️", "blocked": "🚫"}
    flag = report.get("flag", "clear")
    print(f"\n{'=' * 60}")
    print(f"  Fleet Code Review — PR #{report.get('pr_number', '?')}")
    print(f"  Repo : {report.get('repo_name', 'unknown')}")
    print(f"  Flag : {flag_icons.get(flag, '?')} {flag.upper()}")
    print(f"  Security Rating : {report.get('security_rating', '?')}/100")
    counts = report.get("summary_counts", {})
    if counts:
        parts = "  ".join(f"{k}: {v}" for k, v in counts.items())
        print(f"  Findings : {parts}")
    print(f"{'=' * 60}\n")

    for f in report.get("findings", []):
        sev = f["severity"].upper()
        print(f"[{sev}] [{f['agent']}] {f['file_path']}:{f['line_start']}")
        print(f"  {f['title']}")
        print(f"  {f['explanation']}")
        print(f"  → {f['suggestion']}")
        print()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="fleet-review",
        description="Multi-agent code review system — The Fleet",
    )
    parser.add_argument("diff", help="Path to a .diff file, or '-' to read from stdin")
    parser.add_argument("--pr", type=int, default=0, help="Pull request number")
    parser.add_argument("--repo", default="unknown", help="Repository name")
    parser.add_argument(
        "--repo-root", default=".", help="Path to the repository root for AST analysis"
    )
    parser.add_argument(
        "--output", choices=["text", "json"], default="text", help="Output format"
    )
    parser.add_argument(
        "--thread-id", default=None, help="Resume an interrupted review by thread ID"
    )
    parser.add_argument(
        "--resume",
        default=None,
        help="JSON string of human decisions to resume an interrupted graph",
    )
    args = parser.parse_args()

    thread_id = args.thread_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}

    if args.resume:
        from langgraph.types import Command

        decisions = json.loads(args.resume)
        result = graph.invoke(Command(resume=decisions), config=config)
    else:
        raw_diff = _read_diff(args.diff)
        changed_files = _extract_changed_files(raw_diff)

        initial_state = {
            "pr_number": args.pr,
            "repo_name": args.repo,
            "repo_root": os.path.abspath(args.repo_root),
            "raw_diff": raw_diff,
            "changed_files": changed_files,
            "relevant_agents": [],
            "findings": [],
            "memory_context": {},
            "human_decisions": {},
            "impact_slice": "",
            "diff_token_count": 0,
            "needs_splitting": False,
            "final_report": None,
        }

        result = graph.invoke(initial_state, config=config)

    if result is None:
        print(f"\n⏸  Review paused — human input required.")
        print(f"   Thread ID : {thread_id}")
        print(
            "   Run again with --thread-id and --resume to continue.\n"
        )
        return

    report = result.get("final_report") if isinstance(result, dict) else None

    if report is None:
        print("Review complete — no final report generated (graph may be paused).")
        print(f"Thread ID: {thread_id}")
        return

    if args.output == "json":
        print(json.dumps(report, indent=2))
    else:
        _print_report(report)

    repo_name = args.repo
    for finding_dict in report.get("findings", []):
        finding = Finding(**finding_dict)
        persist_finding(repo_name, finding, "approve")


if __name__ == "__main__":
    main()
