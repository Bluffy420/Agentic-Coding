"""LangGraph workflow construction.

Wires the agent nodes into a StateGraph implementing this topology:

    planner -> debater_a -> debater_b -> judge -> architect -> implementor
            -> reviewer -> tester -> linter -> committer -> memory -> planner

with conditional repair loops:

    reviewer --fail--> implementor
    tester   --fail--> implementor
    linter   --fail--> implementor

and the planner ending the run when no milestones remain.

The graph loops (memory -> planner) until the planner reports ``finished``,
processing one milestone per loop.
"""
from __future__ import annotations

from functools import partial

from langgraph.graph import StateGraph, END

from .state import PipelineState, AgentContext
from .nodes import build_nodes
from . import edges


def build_workflow(ctx: AgentContext):
    """Compile and return the LangGraph application."""
    cfg = ctx.config
    nodes = build_nodes(ctx)
    graph = StateGraph(PipelineState)

    # -- register nodes (resume is handled outside the graph) ----------
    for name in (
        "planner", "research", "debater_a", "debater_b", "judge", "architect",
        "implementor", "fix_planner", "reviewer", "testwriter", "tester",
        "linter", "committer", "memory",
    ):
        graph.add_node(name, nodes[name])

    graph.set_entry_point("planner")

    # -- happy-path linear edges ---------------------------------------
    graph.add_edge("research", "debater_a")  # prior art -> debate
    graph.add_edge("debater_a", "debater_b")
    graph.add_edge("debater_b", "judge")
    graph.add_edge("judge", "architect")
    graph.add_edge("architect", "implementor")   # first pass: no fix plan
    graph.add_edge("implementor", "reviewer")
    graph.add_edge("fix_planner", "implementor") # repair: diagnose → apply
    graph.add_edge("testwriter", "tester")
    graph.add_edge("committer", "memory")
    graph.add_edge("memory", "planner")

    # -- conditional edges (routing + repair loops) --------------------
    graph.add_conditional_edges(
        "planner",
        edges.route_after_planner,
        {"research": "research", "END": END},
    )
    graph.add_conditional_edges(
        "reviewer",
        partial(edges.route_after_reviewer, cfg=cfg),
        {"implementor": "fix_planner", "testwriter": "testwriter",
         "committer": "committer", "memory": "memory"},
    )
    graph.add_edge("tester", "linter")
    graph.add_conditional_edges(
        "linter",
        partial(edges.route_after_linter, cfg=cfg),
        {"implementor": "fix_planner", "reviewer": "reviewer", "memory": "memory",
         "committer": "committer"},
    )

    return graph.compile()
