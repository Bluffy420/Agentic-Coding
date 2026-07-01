"""/run and /resume — drive the pipeline's main.py on the target project.

Wraps the long ``python -u main.py --workdir … --config …`` invocation. Per the
runtime notes: uses ``python -u`` (Python block-buffers stdout to a non-TTY) and
passes the target workdir explicitly (never a ``/tmp`` path, which MSYS mangles).
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import List

from ..context import CliContext
from ..dispatch import command


def _base_argv(ctx: CliContext, config_name: str) -> List[str]:
    main_py = os.path.join(ctx.repo_root, "main.py")
    return [
        sys.executable, "-u", main_py,
        "--workdir", ctx.workdir,
        "--config", ctx.config_path(config_name),
    ]


def _invoke(argv: List[str], ctx: CliContext) -> int:
    print("kiro> " + " ".join(
        a if " " not in a else f'"{a}"' for a in argv) + "\n")
    # Run from the repo root so `agentic` imports resolve; workdir is passed
    # explicitly via --workdir.
    proc = subprocess.run(argv, cwd=ctx.repo_root)
    return proc.returncode


def _parse_common(args: List[str], ctx: CliContext):
    """Extract --config NAME / --no-commit / --no-tests / --no-lint and a
    leading milestone count. Returns (config_name, passthrough_flags, n)."""
    config_name = ctx.config_name
    flags: List[str] = []
    n = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--config" and i + 1 < len(args):
            config_name = args[i + 1]
            i += 2
            continue
        if a in ("--no-commit", "--no-tests", "--no-lint", "--fresh",
                 "--non-interactive", "--interactive"):
            flags.append(a)
        elif a.isdigit():
            n = int(a)
        else:
            print(f"(ignoring unrecognised arg: {a})")
        i += 1
    return config_name, flags, n


def _with_auto_interactive(flags: List[str]) -> List[str]:
    """Pass --interactive down by default when kiro itself is attached to a
    real terminal (i.e. you're typing at ``kiro>`` or ran it from a normal
    shell), unless the caller already said --interactive/--non-interactive
    explicitly.

    This matters because subprocess stdio inheritance is unreliable on
    Windows: main.py's own ``sys.stdin.isatty()`` can come back False for the
    child even though kiro's terminal is plainly interactive, which would
    otherwise make the escalation gate silently fall back to blocking instead
    of prompting. kiro already knows the truth here, so it tells main.py
    directly instead of letting it guess.
    """
    if "--interactive" in flags or "--non-interactive" in flags:
        return flags
    try:
        if sys.stdin.isatty():
            return flags + ["--interactive"]
    except Exception:  # noqa: BLE001
        pass
    return flags


@command("run", "run the pipeline on this project",
         "/run [N_milestones] [--config NAME] [--no-commit] [--no-tests] "
         "[--no-lint] [--fresh] [--interactive] [--non-interactive]")
def run_cmd(args: List[str], ctx: CliContext) -> int:
    if not os.path.exists(ctx.load_config().plan_path(ctx.workdir)):
        print(f"No PROJECT_PLAN.md in {ctx.workdir}. Use /init to scaffold one.")
        return 1
    config_name, flags, n = _parse_common(args, ctx)
    flags = _with_auto_interactive(flags)
    argv = _base_argv(ctx, config_name)
    if n is not None:
        argv += ["--max-milestones", str(n)]
    argv += flags
    return _invoke(argv, ctx)


@command("resume", "resume the pipeline from the last checkpoint",
         "/resume [--config NAME] [--interactive] [--non-interactive]")
def resume_cmd(args: List[str], ctx: CliContext) -> int:
    # Resume == run without --fresh; main.py restores the latest checkpoint.
    config_name, flags, _ = _parse_common(args, ctx)
    flags = [f for f in flags if f != "--fresh"]  # never reset on resume
    flags = _with_auto_interactive(flags)
    if not ctx.has_db():
        print("No prior run to resume (no database yet). Use /run instead.")
        return 1
    argv = _base_argv(ctx, config_name) + flags
    return _invoke(argv, ctx)
