"""LangGraph wiring for the 4-stage pipeline.

Each stage (discovery, architect, implementer, builder) is its own small graph:

        START → <stage node> → <gate node> → END
                                   │  ▲
                                   └──┘  (loop back on "refine")

  - The **node** runs the AI generation for that stage.
  - The **gate** calls LangGraph's `interrupt()` to PAUSE and wait for the user's
    approve/refine decision (human-in-the-loop). On "refine" it loops back to the
    node; on "approve" it ends, and `projects.py` starts the next stage's graph.

All four graphs share one SQLite checkpointer, so a paused run can be resumed
later (even after a restart). `State` is the shared data passed between nodes.
"""
from __future__ import annotations

import sqlite3
from typing import Optional, TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from langgraph.checkpoint.sqlite import SqliteSaver

from . import utils
from .discovery import discovery_node, discovery_gate, discovery_route
from .architect import architect_node
from .implementer import implementer_node
from .builder import builder_node


class State(TypedDict, total=False):
    """The shared state object passed between every node in every stage graph.

    `total=False` means every key is optional — they get filled in as the
    pipeline progresses.

    idea            : the user's original one-line idea.
    thread_id       : unique project id (used for checkpoints, logs, progress).
    llm             : optional {provider, model} override chosen in the UI.
    conversation    : full discovery Q&A history.
    discovery_turn  : the latest discovery question/brief produced.
    requirements    : approved requirements brief {content, version}.
    architecture    : approved system design       {content, version}.
    implementation  : approved build blueprint      {content, version}.
    build           : build-and-test artifact       {content, files, test, version}.
    refine_history  : per-stage list of the user's "refine" feedback notes.
    audit           : append-only log of every approve/refine decision.
    research        : per-stage web-research results.
    current_stage   : the stage currently in play.
    last_decision   : the most recent gate decision (drives the refine/approve route).
    spec_changes    : history of approved requirement change requests (dynamic requirements).
    """
    idea: str
    thread_id: str
    llm: dict
    conversation: list
    discovery_turn: dict
    requirements: dict
    architecture: dict
    implementation: dict
    build: dict
    refine_history: dict
    audit: list
    research: dict
    current_stage: str
    last_decision: dict
    spec_changes: list
    quality: dict


def _audit_entry(state: State, stage: str, decision: dict, version) -> dict:
    """Build one append-only audit record for an approve/refine decision."""
    return {"stage": stage, "action": decision.get("action"),
            "version": version, "feedback": decision.get("feedback") or decision.get("text") or "",
            "ts": utils._now()}


def _gate(stage: str):
    """Factory that builds the gate node for a stage.

    The returned `gate(state)` pauses the graph via `interrupt()` to show the
    user the generated artifact, then records their decision: on "refine" it
    appends the feedback to `refine_history` (so the next regeneration sees it)
    and always writes an audit entry. Discovery has its own gate (in
    discovery.py) because its interrupt payload differs."""
    artifact_key = {
        "architect": "architecture",
        "implementer": "implementation",
        "builder": "build",
    }[stage]

    def gate(state: State):
        decision = interrupt({
            "stage": stage,
            "artifact": state.get(artifact_key),
        })
        rh = dict(state.get("refine_history", {}))
        if decision.get("action") == "refine":
            rh[stage] = rh.get(stage, []) + [decision.get("feedback", "")]
        version = (state.get(artifact_key) or {}).get("version")
        audit = list(state.get("audit", [])) + [_audit_entry(state, stage, decision, version)]
        return {"last_decision": decision, "refine_history": rh, "audit": audit}

    return gate


def _route(state: State) -> str:
    """Conditional-edge router: loop back to the node on "refine", else finish."""
    return "refine" if state.get("last_decision", {}).get("action") == "refine" else "approve"


# One shared SQLite checkpointer for all stage graphs, so paused (interrupted)
# runs survive across requests and restarts. Stored under data/ (override with
# CHECKPOINTS_DB).
import os
_CHECKPOINTS_DB = os.getenv("CHECKPOINTS_DB", os.path.join("data", "checkpoints.sqlite"))
os.makedirs(os.path.dirname(_CHECKPOINTS_DB) or ".", exist_ok=True)
conn = sqlite3.connect(_CHECKPOINTS_DB, check_same_thread=False)
checkpointer = SqliteSaver(conn)

def build_discovery_graph():
    """Compile the Discovery graph (interview → requirements brief)."""
    g = StateGraph(State)
    g.add_node("discovery", discovery_node)
    g.add_node("discovery_gate", discovery_gate)
    
    g.add_edge(START, "discovery")
    g.add_edge("discovery", "discovery_gate")
    g.add_conditional_edges("discovery_gate", discovery_route,
                            {"loop": "discovery", "approve": END})
    return g.compile(checkpointer=checkpointer)


def build_architect_graph():
    """Compile the Architect graph (requirements → system design)."""
    g = StateGraph(State)
    g.add_node("architect", architect_node)
    g.add_node("architect_gate", _gate("architect"))
    
    g.add_edge(START, "architect")
    g.add_edge("architect", "architect_gate")
    g.add_conditional_edges("architect_gate", _route,
                            {"refine": "architect", "approve": END})
    return g.compile(checkpointer=checkpointer)


def build_implementer_graph():
    """Compile the Implementer graph (design → build blueprint)."""
    g = StateGraph(State)
    g.add_node("implementer", implementer_node)
    g.add_node("implementer_gate", _gate("implementer"))

    g.add_edge(START, "implementer")
    g.add_edge("implementer", "implementer_gate")
    g.add_conditional_edges("implementer_gate", _route,
                            {"refine": "implementer", "approve": END})
    return g.compile(checkpointer=checkpointer)


def build_builder_graph():
    """Compile the Builder graph (blueprint → real code + passing tests)."""
    g = StateGraph(State)
    g.add_node("builder", builder_node)
    g.add_node("builder_gate", _gate("builder"))

    g.add_edge(START, "builder")
    g.add_edge("builder", "builder_gate")
    g.add_conditional_edges("builder_gate", _route,
                            {"refine": "builder", "approve": END})
    return g.compile(checkpointer=checkpointer)
