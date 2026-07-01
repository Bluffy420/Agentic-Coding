"""GitHub repository creation via the REST API (stdlib only).

The pipeline already commits locally (see :mod:`agentic.tools.git`). This tool
adds the *remote* half for the ``/github`` CLI command: create a repository
under the authenticated user and report its clone URL, using nothing but the
Python standard library (``urllib``) so no extra dependency is required.

Authentication is a GitHub Personal Access Token (PAT) with ``repo`` scope. It
is read, in order, from the ``GITHUB_TOKEN`` environment variable, then
``~/.config/kiro/github_token``. The token is never logged or echoed.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

API_URL = "https://api.github.com/user/repos"
_TOKEN_FILE = os.path.join(
    os.path.expanduser("~"), ".config", "kiro", "github_token"
)


def find_token() -> Optional[str]:
    """Return a GitHub token from env or the kiro token file, or None."""
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok.strip()
    try:
        with open(_TOKEN_FILE, "r", encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


class GitHubError(RuntimeError):
    """Raised when the GitHub API rejects a request."""


def create_repo(
    name: str,
    token: str,
    private: bool = False,
    description: str = "",
) -> Dict[str, Any]:
    """Create a repo under the authenticated user; return the parsed API response.

    Raises :class:`GitHubError` on any non-success status (incl. 422 when the
    repository already exists).
    """
    payload = json.dumps(
        {"name": name, "private": bool(private), "description": description}
    ).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "kiro-cli",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = json.loads(exc.read().decode("utf-8"))
            detail = body.get("message", "")
            errors = body.get("errors") or []
            if errors:
                detail += " — " + "; ".join(
                    e.get("message", str(e)) for e in errors
                )
        except Exception:  # noqa: BLE001 - best-effort error detail
            pass
        raise GitHubError(f"GitHub API {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise GitHubError(f"Network error reaching GitHub: {exc.reason}") from exc
