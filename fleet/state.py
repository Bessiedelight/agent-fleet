from __future__ import annotations

import operator
from typing import Annotated, Literal, Optional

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
    pr_number: int
    repo_name: str
    repo_root: str
    raw_diff: str
    changed_files: list[str]
    relevant_agents: list[str]
    findings: Annotated[list[Finding], operator.add]
    memory_context: dict
    human_decisions: dict
    impact_slice: str
    diff_token_count: int
    needs_splitting: bool
    final_report: Optional[dict]
