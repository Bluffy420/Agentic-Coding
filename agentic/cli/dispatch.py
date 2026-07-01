"""Command registry and dispatcher for the kiro CLI.

Commands register themselves with :func:`command`. :func:`dispatch` parses a
leading ``/token``, strips the slash, and routes to the handler. Handlers have
the signature ``fn(args: list[str], ctx: CliContext) -> int`` and return a
process-style exit code.
"""
from __future__ import annotations

import shlex
from typing import Callable, Dict, List

from .context import CliContext

Handler = Callable[[List[str], CliContext], int]

_REGISTRY: Dict[str, "Command"] = {}


class Command:
    def __init__(self, name: str, handler: Handler, summary: str, usage: str):
        self.name = name
        self.handler = handler
        self.summary = summary
        self.usage = usage


def command(name: str, summary: str = "", usage: str = "") -> Callable[[Handler], Handler]:
    """Decorator: register ``fn`` as the handler for ``/name``."""
    def deco(fn: Handler) -> Handler:
        _REGISTRY[name] = Command(name, fn, summary or fn.__doc__ or "", usage or f"/{name}")
        return fn
    return deco


def registry() -> Dict[str, Command]:
    # Import command modules for their registration side effects (lazy to avoid
    # import cycles and to keep --help cheap).
    from . import commands  # noqa: F401
    return _REGISTRY


def dispatch(line: str, ctx: CliContext) -> int:
    """Parse and run one command line. Returns an exit code."""
    line = line.strip()
    if not line:
        return 0
    reg = registry()
    try:
        tokens = shlex.split(line)
    except ValueError:
        tokens = line.split()
    name = tokens[0].lstrip("/").lower()
    args = tokens[1:]

    if name in ("help", "?"):
        return _help(args, ctx)
    if name in ("exit", "quit"):
        return 0
    cmd = reg.get(name)
    if cmd is None:
        print(f"Unknown command: /{name}. Type /help for the list.")
        return 1
    try:
        return cmd.handler(args, ctx)
    except KeyboardInterrupt:
        print("\n(interrupted)")
        return 130
    except Exception as exc:  # noqa: BLE001 - surface, don't crash the REPL
        print(f"/{name} failed: {exc!r}")
        return 1


def _help(args: List[str], ctx: CliContext) -> int:
    reg = registry()
    print("kiro — agentic pipeline CLI. Commands (call with a leading '/'):\n")
    for name in sorted(reg):
        cmd = reg[name]
        print(f"  /{name:<11} {cmd.summary}")
    print("  /help        show this help")
    print("  /exit        leave the interactive shell")
    print(f"\nTarget project: {ctx.workdir}")
    print(f"Active config : {ctx.config_name}  (override with --config or /config NAME)")
    return 0
