from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field

import tiktoken

encoder = tiktoken.get_encoding("cl100k_base")
TOKEN_BUDGET = 10_000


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


def find_call_sites(
    repo_root: str, function_name: str, exclude_file: str
) -> list[dict]:
    call_sites: list[dict] = []
    for root, _, files in os.walk(repo_root):
        for filename in files:
            if not filename.endswith(".py"):
                continue
            full_path = os.path.join(root, filename)
            if os.path.abspath(full_path) == os.path.abspath(exclude_file):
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
                    and node.func.id == function_name
                ):
                    call_text = ast.get_source_segment(source, node) or ""
                    call_sites.append(
                        {
                            "file_path": full_path,
                            "line_number": node.lineno,
                            "call_text": call_text,
                        }
                    )
    return call_sites


def build_impact_slice(changes: list[SignatureChange], repo_root: str) -> str:
    sections: list[str] = []
    for change in changes:
        sites = find_call_sites(repo_root, change.function_name, change.file_path)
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
