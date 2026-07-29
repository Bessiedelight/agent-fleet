from __future__ import annotations

import os

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from fleet.agents import AGENT_REGISTRY
from fleet.memory import load_memory_context
from fleet.nodes import (
    aggregate_and_finalize,
    chat_ingest,
    human_review_checkpoint,
    ingest_pull_request,
    select_relevant_agents,
)
from fleet.preprocessing import pack_into_bins, split_diff_by_file
from fleet.state import ReviewState


def _route_from_start(state: dict) -> str:
    """Fork: chat paste → chat_ingest, CLI diff → ingest."""
    if state.get("messages"):
        return "chat_ingest"
    return "ingest"


def _route_after_ingest(state: dict):
    if state.get("needs_splitting"):
        return "bin_splitter"
    return "load_memory"


def _fan_out_to_agents(state: dict) -> list[Send]:
    return [
        Send(agent_name, {**state, "diff_slice": state["raw_diff"]})
        for agent_name in state.get("relevant_agents", [])
    ]


def _bin_splitter(state: dict) -> list[Send]:
    per_file = split_diff_by_file(state["raw_diff"])
    bins = pack_into_bins(per_file)
    return [
        Send(
            "load_memory",
            {
                **state,
                "raw_diff": diff_bin.content,
                "changed_files": diff_bin.files,
            },
        )
        for diff_bin in bins
    ]


def _build_graph():
    builder = StateGraph(ReviewState)

    builder.add_node("ingest", ingest_pull_request)
    builder.add_node("chat_ingest", chat_ingest)
    builder.add_node("bin_splitter", _bin_splitter)
    builder.add_node("load_memory", load_memory_context)
    builder.add_node("orchestrator", select_relevant_agents)

    for name, fn in AGENT_REGISTRY.items():
        builder.add_node(name, fn)

    builder.add_node("human_review", human_review_checkpoint)
    builder.add_node("aggregate", aggregate_and_finalize)

    builder.add_conditional_edges(START, _route_from_start, ["chat_ingest", "ingest"])
    builder.add_conditional_edges("ingest", _route_after_ingest, ["bin_splitter", "load_memory"])
    builder.add_edge("chat_ingest", "load_memory")
    builder.add_edge("load_memory", "orchestrator")
    builder.add_conditional_edges("orchestrator", _fan_out_to_agents)

    for name in AGENT_REGISTRY:
        builder.add_edge(name, "human_review")

    builder.add_edge("human_review", "aggregate")
    builder.add_edge("aggregate", END)

    # The LangGraph API server (langgraph dev / LangSmith cloud) injects its
    # own managed checkpointer and will crash if the graph already has one.
    # Only attach a checkpointer when running via the CLI (main.py).
    if os.getenv("LANGGRAPH_API_URL"):
        # Running inside the LangGraph server — no checkpointer needed.
        return builder.compile()

    pg_conn = os.getenv("REVIEW_STATE_CONN", "")
    if pg_conn:
        from langgraph.checkpoint.postgres import PostgresSaver
        checkpointer = PostgresSaver.from_conn_string(pg_conn)
    else:
        from langgraph.checkpoint.memory import MemorySaver
        checkpointer = MemorySaver()

    return builder.compile(checkpointer=checkpointer)


graph = _build_graph()

