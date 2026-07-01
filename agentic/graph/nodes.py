"""Graph node factories.

Each pipeline agent is wrapped as a LangGraph node: a callable
``(state) -> state`` that instantiates (once) and invokes the agent. The node
functions are closures over a shared :class:`AgentContext`.

Building the nodes here (rather than inline in ``workflow.py``) keeps the graph
wiring declarative and makes the node set easy to test in isolation.
"""
from __future__ import annotations

from typing import Callable, Dict

from ..agents import (
    PlannerAgent,
    ResearchAgent,
    DebaterAgent,
    JudgeAgent,
    ArchitectAgent,
    ImplementorAgent,
    ReviewerAgent,
    FixPlannerAgent,
    TestWriterAgent,
    TesterAgent,
    LintAgent,
    CommitAgent,
    MemoryAgent,
    ResumeAgent,
)
from .gate import PipelineStopped
from .state import AgentContext

Node = Callable[[dict], dict]


def build_nodes(ctx: AgentContext) -> Dict[str, Node]:
    """Instantiate every agent once and return name -> node-callable."""
    planner = PlannerAgent(ctx)
    research = ResearchAgent(ctx)
    debater_a = DebaterAgent(ctx, side="a")
    debater_b = DebaterAgent(ctx, side="b")
    judge = JudgeAgent(ctx)
    architect = ArchitectAgent(ctx)
    implementor = ImplementorAgent(ctx)
    reviewer = ReviewerAgent(ctx)
    fix_planner = FixPlannerAgent(ctx)
    testwriter = TestWriterAgent(ctx)
    tester = TesterAgent(ctx)
    linter = LintAgent(ctx)
    committer = CommitAgent(ctx)
    memory = MemoryAgent(ctx)
    resume = ResumeAgent(ctx)

    def wrap(agent) -> Node:
        def _node(state: dict) -> dict:
            # Cooperative stop: `kiro /stop` sets this flag in the project's
            # DB from another shell. We only check between nodes (not mid
            # LLM-call), so it takes effect at the next step boundary rather
            # than instantly — Ctrl-C in the pipeline's own terminal is still
            # the fastest way to stop it. PipelineStopped is a BaseException
            # so it is NOT caught by the `except Exception` below; it
            # propagates up to main.py, which checkpoints and exits.
            if ctx.db.kv_get("stop_requested"):
                ctx.db.kv_set("stop_requested", "")
                raise PipelineStopped(state.get("current_milestone", ""))
            try:
                return agent.run(state)
            except Exception as exc:  # noqa: BLE001 - keep the graph alive
                ctx.db.log_execution(
                    agent.name, "exception",
                    milestone=state.get("current_milestone", ""),
                    detail=repr(exc),
                )
                state.setdefault("history", []).append(
                    f"{agent.name} raised: {exc!r}"
                )
                # Surface as a soft failure so routing can react where relevant.
                return state
        return _node

    return {
        "planner": wrap(planner),
        "research": wrap(research),
        "debater_a": wrap(debater_a),
        "debater_b": wrap(debater_b),
        "judge": wrap(judge),
        "architect": wrap(architect),
        "implementor": wrap(implementor),
        "reviewer": wrap(reviewer),
        "fix_planner": wrap(fix_planner),
        "testwriter": wrap(testwriter),
        "tester": wrap(tester),
        "linter": wrap(linter),
        "committer": wrap(committer),
        "memory": wrap(memory),
        "resume": wrap(resume),
    }
