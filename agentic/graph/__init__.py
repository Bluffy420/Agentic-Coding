"""LangGraph workflow subsystem.

``build_workflow`` is intentionally not imported here to avoid a circular
import: ``graph.workflow`` -> ``graph.nodes`` -> ``agents`` -> ``agents.base``
-> ``graph.state``. Import it directly from :mod:`agentic.graph.workflow`.
"""
from .state import PipelineState, AgentContext

__all__ = ["PipelineState", "AgentContext"]
