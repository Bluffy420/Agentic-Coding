"""kiro — the in-project CLI for the agentic pipeline.

See :mod:`agentic.cli.dispatch` for the command registry and
:mod:`agentic.cli.commands` for the individual slash commands. The ``kiro.py``
launcher at the repo root is the entry point.
"""
from .context import CliContext
from .dispatch import dispatch, registry

__all__ = ["CliContext", "dispatch", "registry"]
