"""Agentic Pipeline: a local, autonomous coding framework.

Detects a PROJECT_PLAN.md in the current repository, decomposes it into
milestones, and drives a LangGraph workflow of specialised agents (planner,
debaters, judge, architect, implementor, reviewer, tester, linter, committer,
memory, resume) backed by local Ollama models to implement it autonomously.
"""
from .config import load_config, Config

__all__ = ["load_config", "Config", "__version__"]
__version__ = "0.1.0"
