from __future__ import annotations

import operator
from typing import Annotated, Literal, Optional

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import TypedDict


class Finding(BaseModel):
    agent: str = ""
    file_path: str
    line_start: int
    line_end: int
    severity: Literal["critical", "high", "medium", "low", "info"]
    title: str
    explanation: str
    suggestion: str
    confidence: float = Field(ge=0.0, le=1.0)
    requires_human_review: bool = False


class ReviewState(TypedDict):
    # ── Chat interface (LangSmith Studio) ─────────────────────
    messages: Annotated[list[AnyMessage], add_messages]
    # ── PR / repo metadata ────────────────────────────────────
    pr_number: int
    repo_name: str
    repo_root: str
    # ── Diff / code payload ───────────────────────────────────
    raw_diff: str
    changed_files: list[str]
    _old_sources: Optional[dict]
    # ── Pipeline state ────────────────────────────────────────
    relevant_agents: list[str]
    findings: Annotated[list[Finding], operator.add]
    memory_context: dict
    # Keyed by agent name → list of past KB records that include human_verdict.
    # Populated by load_memory_context; consumed by aggregate_and_finalize.
    prior_verdicts: dict
    human_decisions: dict
    impact_slice: str
    diff_token_count: int
    needs_splitting: bool
    final_report: Optional[dict]
