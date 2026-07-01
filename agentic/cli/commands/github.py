"""/github — create a GitHub repo for this project and optionally push to it.

Uses a Personal Access Token + the GitHub REST API (stdlib only; no `gh`
required). Pushing publishes code to an external service, so the command shows
the target repo and visibility and asks for confirmation before creating the
repo and before pushing (unless --yes). It refuses to push if it spots an
unignored secret file (.env, credentials, *.pem, etc.).
"""
from __future__ import annotations

import os
from typing import List

from ...tools.git import Git
from ...tools import github as gh
from ..context import CliContext
from ..dispatch import command

# Filenames/patterns that commonly hold secrets and should not be pushed.
_SECRET_HINTS = (".env", "credentials", "secrets", "id_rsa")
_SECRET_EXTS = (".pem", ".key", ".pfx")


def _confirm(prompt: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _scan_secrets(workdir: str) -> List[str]:
    found: List[str] = []
    for root, dirs, files in os.walk(workdir):
        dirs[:] = [d for d in dirs if d not in (".git", ".venv", "node_modules",
                                                 "__pycache__", "storage")]
        for f in files:
            low = f.lower()
            if low.endswith(_SECRET_EXTS) or any(h in low for h in _SECRET_HINTS):
                if low.endswith((".example", ".sample", ".template")):
                    continue
                found.append(os.path.relpath(os.path.join(root, f), workdir))
    return found


@command("github", "create a GitHub repo and optionally push",
         "/github <repo-name> [--private] [--push] [--yes]")
def github_cmd(args: List[str], ctx: CliContext) -> int:
    positional = [a for a in args if not a.startswith("--")]
    if not positional:
        print("Usage: /github <repo-name> [--private] [--push] [--yes]")
        return 1
    name = positional[0]
    private = "--private" in args
    push = "--push" in args
    assume_yes = "--yes" in args

    token = gh.find_token()
    if not token:
        print("No GitHub token found.")
        print("  Set GITHUB_TOKEN, or write it to ~/.config/kiro/github_token")
        print("  (needs a PAT with 'repo' scope). The token is never logged.")
        return 1

    visibility = "private" if private else "public"
    print(f"Will create {visibility} GitHub repo '{name}' under your account.")
    if not _confirm("Create it?", assume_yes):
        print("Aborted — no repo created.")
        return 1

    try:
        info = gh.create_repo(name, token, private=private)
    except gh.GitHubError as exc:
        print(f"Could not create repo: {exc}")
        return 1

    clone_url = info.get("clone_url", "")
    html_url = info.get("html_url", clone_url)
    print(f"Created: {html_url}")

    if not push:
        print(f"To push later: git remote add origin {clone_url} && "
              f"git push -u origin main")
        return 0

    # -- push path (publishes code) --------------------------------------
    secrets = _scan_secrets(ctx.workdir)
    if secrets:
        print("WARNING: possible secret files in the tree:")
        for s in secrets[:10]:
            print(f"  - {s}")
        if not _confirm("Push anyway (these will be published)?", assume_yes):
            print("Aborted before push. Repo was created but is empty.")
            return 1

    git = Git(ctx.workdir)
    if not git.is_repo():
        git.init()
    # Ensure there is at least one commit to push.
    if not git.current_sha():
        git.commit("chore: initial commit (kiro /github)")
    print(f"Pushing {ctx.workdir} to {clone_url} ...")
    git.shell.run("git remote remove origin")  # idempotent; ignore failure
    if not git.shell.run(f"git remote add origin {clone_url}").ok:
        print("Could not add remote 'origin'.")
        return 1
    git.shell.run("git branch -M main")
    res = git.shell.run("git push -u origin main")
    if res.ok:
        print(f"Pushed. View at {html_url}")
        return 0
    print("Push failed:")
    print(res.stderr[:800] if hasattr(res, "stderr") else "")
    print("Token may lack push scope, or the remote already has content.")
    return 1
