from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import tiktoken

from fleet.preprocessing.constants import TOKEN_BUDGET, encoder  # noqa: F401

_FILE_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$", re.MULTILINE)
_HUNK_RE = re.compile(r"(@@ .+? @@.*?)(?=@@ |\Z)", re.DOTALL)
_FILE_META_RE = re.compile(r"(diff --git.*?\n(?:.*?\n)*?)(?=@@)", re.DOTALL)


@dataclass
class DiffBin:
    label: str
    content: str = ""
    token_count: int = 0
    files: list[str] = field(default_factory=list)


def split_diff_by_file(raw_diff: str) -> dict[str, str]:
    matches = list(_FILE_HEADER_RE.finditer(raw_diff))
    per_file: dict[str, str] = {}
    for i, match in enumerate(matches):
        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw_diff)
        per_file[match.group(2)] = raw_diff[start:end]
    return per_file


def _count_tokens(text: str) -> int:
    return len(encoder.encode(text))


def split_by_hunks(file_path: str, file_diff: str, budget: int = TOKEN_BUDGET) -> list[DiffBin]:
    meta_match = _FILE_META_RE.match(file_diff)
    header = meta_match.group(1) if meta_match else f"diff --git a/{file_path} b/{file_path}\n"
    header_tokens = _count_tokens(header)

    hunks = _HUNK_RE.findall(file_diff)
    bins: list[DiffBin] = []
    current = DiffBin(
        label=f"{file_path}_hunk_0",
        content=header,
        token_count=header_tokens,
        files=[file_path],
    )

    for hunk in hunks:
        hunk_tokens = _count_tokens(hunk)
        if current.token_count + hunk_tokens > budget and current.content != header:
            bins.append(current)
            current = DiffBin(
                label=f"{file_path}_hunk_{len(bins)}",
                content=header,
                token_count=header_tokens,
                files=[file_path],
            )
        current.content += hunk
        current.token_count += hunk_tokens

    if current.content != header:
        bins.append(current)
    return bins


def pack_into_bins(per_file: dict[str, str], budget: int = TOKEN_BUDGET) -> list[DiffBin]:
    bins: list[DiffBin] = []
    current = DiffBin(label="bin_0")

    # Sort by directory so files from the same package land in the same bin,
    # giving agents tighter, more coherent context to reason about.
    sorted_files = sorted(per_file.items(), key=lambda kv: os.path.dirname(kv[0]))

    for file_path, file_diff in sorted_files:
        file_tokens = _count_tokens(file_diff)

        if file_tokens > budget:
            for hunk_bin in split_by_hunks(file_path, file_diff, budget):
                bins.append(hunk_bin)
            continue

        if current.token_count + file_tokens > budget and current.files:
            bins.append(current)
            current = DiffBin(label=f"bin_{len(bins)}")

        current.content += file_diff
        current.token_count += file_tokens
        current.files.append(file_path)

    if current.files:
        bins.append(current)
    return bins


def measure_diff(raw_diff: str) -> tuple[int, bool]:
    token_count = _count_tokens(raw_diff)
    return token_count, token_count > TOKEN_BUDGET
