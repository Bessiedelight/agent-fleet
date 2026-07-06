from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field

import tiktoken

from fleet.preprocessing.constants import TOKEN_BUDGET, encoder  # noqa: F401 — re-exported for back-compat


@dataclass
class SignatureChange:
    file_path: str
    function_name: str
    old_signature: str
    new_signature: str
    change_type: str = "signature_modified"


def _extract_signatures(source: str) -> dict[str, ast.FunctionDef]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _format_signature(node: ast.FunctionDef) -> str:
    args = [a.arg for a in node.args.args]
    return f"{node.name}({', '.join(args)})"


def detect_signature_changes(
    file_path: str, old_source: str, new_source: str
) -> list[SignatureChange]:
    old_sigs = _extract_signatures(old_source)
    new_sigs = _extract_signatures(new_source)
    changes: list[SignatureChange] = []
    for name, new_node in new_sigs.items():
        old_node = old_sigs.get(name)
        if old_node is None:
            continue
        old_str = _format_signature(old_node)
        new_str = _format_signature(new_node)
        if old_str != new_str:
            changes.append(
                SignatureChange(
                    file_path=file_path,
                    function_name=name,
                    old_signature=old_str,
                    new_signature=new_str,
                )
            )
    return changes


def find_call_sites_batch(
    repo_root: str, function_names: set[str], exclude_files: set[str]
) -> dict[str, list[dict]]:
    """Walk the repo ONCE and collect call sites for all *function_names*.

    This replaces the old per-function ``find_call_sites`` that did a full
    ``os.walk`` for every changed function, resulting in N×O(repo) I/O.
    """
    results: dict[str, list[dict]] = {name: [] for name in function_names}
    abs_excludes = {os.path.abspath(p) for p in exclude_files}

    for root, _, files in os.walk(repo_root):
        for filename in files:
            if not filename.endswith(".py"):
                continue
            full_path = os.path.join(root, filename)
            if os.path.abspath(full_path) in abs_excludes:
                continue
            try:
                source = open(full_path, encoding="utf-8").read()
                tree = ast.parse(source)
            except (SyntaxError, UnicodeDecodeError, OSError):
                continue
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in function_names
                ):
                    call_text = ast.get_source_segment(source, node) or ""
                    results[node.func.id].append(
                        {
                            "file_path": full_path,
                            "line_number": node.lineno,
                            "call_text": call_text,
                        }
                    )
    return results


def build_impact_slice(changes: list[SignatureChange], repo_root: str) -> str:
    if not changes:
        return ""

    # Single repo walk for all changed function names instead of one walk per function.
    names = {c.function_name for c in changes}
    exclude_files = {c.file_path for c in changes}
    all_call_sites = find_call_sites_batch(repo_root, names, exclude_files)

    sections: list[str] = []
    for change in changes:
        sites = all_call_sites.get(change.function_name, [])
        if not sites:
            continue
        sections.append(
            f"Signature of `{change.function_name}` changed from "
            f"`{change.old_signature}` to `{change.new_signature}`.\n"
            f"Found {len(sites)} external call site(s) that may be affected:"
        )
        for site in sites[:15]:
            sections.append(
                f"  {site['file_path']}:{site['line_number']}  {site['call_text']}"
            )
    return "\n".join(sections)
