"""fleet/preprocessing/constants.py — shared tokenisation constants.

A single source of truth for TOKEN_BUDGET and the tiktoken encoder so
ast_slicer.py and bin_packer.py can't drift out of sync when one is tuned.
"""
from __future__ import annotations

import tiktoken

# Target token budget per bin / diff slice sent to an LLM agent.
TOKEN_BUDGET: int = 10_000

# Shared encoder instance — cl100k_base is compatible with all Claude models.
encoder = tiktoken.get_encoding("cl100k_base")
