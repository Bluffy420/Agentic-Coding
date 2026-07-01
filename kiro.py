"""kiro — in-project CLI for the Agentic Pipeline.

Call it inside any target project (defaults to the current directory as the
project workdir):

    python kiro.py /status              # one command, then exit
    python kiro.py                      # interactive shell (/command ... /exit)
    python kiro.py --workdir PATH /run  # explicit target project

Common commands: /run /resume /status /monitor /checkpoint /stop /github /config
/models /init /plan. Type /help for the full list.

The CLI locates the pipeline repo via this file's directory, so it works no
matter which project directory you launch it from.
"""
from __future__ import annotations

import os
import sys

# Ensure the pipeline package is importable regardless of cwd.
_REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from agentic.cli import CliContext, dispatch  # noqa: E402


def _split_workdir(argv):
    """Pull an optional ``--workdir PATH`` out of argv; return (workdir, rest)."""
    workdir = None
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] == "--workdir" and i + 1 < len(argv):
            workdir = argv[i + 1]
            i += 2
            continue
        rest.append(argv[i])
        i += 1
    return workdir, rest


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    workdir, rest = _split_workdir(argv)
    ctx = CliContext(workdir=workdir)

    if rest:
        # One-shot mode: everything after flags is a single command line.
        return dispatch(" ".join(rest), ctx)

    # Interactive REPL.
    print("kiro — agentic pipeline CLI. Type /help, or /exit to quit.")
    print(f"  project: {ctx.workdir}")
    print(f"  config : {ctx.config_name}")
    while True:
        try:
            line = input("kiro> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line.lstrip("/").lower() in ("exit", "quit"):
            break
        dispatch(line, ctx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
