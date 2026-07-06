"""fleet/git_utils.py — helpers that talk to git so the rest of the pipeline stays pure-Python."""
from __future__ import annotations

import logging
import subprocess
from typing import Optional

log = logging.getLogger(__name__)


def _run_git(args: list[str], cwd: str) -> Optional[str]:
    """Run a git sub-command and return stdout, or None on failure."""
    try:
        result = subprocess.run(
            ["git"] + args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            log.warning("git %s exited %d: %s", " ".join(args), result.returncode, result.stderr.strip())
            return None
        return result.stdout
    except FileNotFoundError:
        log.error("git executable not found — Impact Slicing will be skipped.")
        return None
    except subprocess.TimeoutExpired:
        log.error("git %s timed out — Impact Slicing will be skipped.", " ".join(args))
        return None


def fetch_old_sources(
    changed_files: list[str],
    repo_root: str,
    base_ref: str = "HEAD~1",
) -> dict[str, str]:
    """Return a mapping of file_path -> source at *base_ref* for every changed .py file.

    Shells out to ``git show <base_ref>:<file_path>`` for each file.  Files
    that did not exist at *base_ref* (i.e. genuinely new files) return an
    empty string and are omitted from the result so the caller can distinguish
    "old source was empty string" from "file is brand-new".
    """
    old_sources: dict[str, str] = {}
    for file_path in changed_files:
        if not file_path.endswith(".py"):
            continue
        content = _run_git(["show", f"{base_ref}:{file_path}"], cwd=repo_root)
        if content is not None:
            # git returns empty string for a legitimately empty file; that's fine.
            old_sources[file_path] = content
        else:
            # File didn't exist at base_ref — treat as a new addition, not an error.
            log.debug("'%s' not found at %s (new file, skipping old-source fetch)", file_path, base_ref)
    return old_sources


def make_decision_key(agent: str, file_path: str, line_start: int, title: str) -> str:
    """Build the canonical human-decision key used by the aggregator.

    Centralising key construction here means the caller never has to hand-type
    the format string and risk a silent typo that flips a rejection to approval.

    Example::

        key = make_decision_key("security", "auth/views.py", 42, "SQL injection risk")
        decisions = {key: "reject"}
    """
    return f"{agent}:{file_path}:{line_start}:{title}"
