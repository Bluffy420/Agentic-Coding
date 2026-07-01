"""Shared context for the kiro CLI.

A :class:`CliContext` carries everything a command handler needs: the target
project workdir (defaults to the current directory so kiro can be "called inside
any project"), the pipeline repo root, the selected config name, and helpers to
resolve config paths and open the project database. Persistent CLI preferences
(the default config name) live in ``~/.config/kiro/state.json``.
"""
from __future__ import annotations

import glob
import json
import os
from typing import Dict, List, Optional

from ..config import REPO_ROOT, Config, load_config

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "kiro")
STATE_FILE = os.path.join(CONFIG_DIR, "state.json")
DEFAULT_CONFIG_NAME = "6gb"


def _load_state() -> Dict[str, object]:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _save_state(state: Dict[str, object]) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)


class CliContext:
    """Per-invocation CLI state shared across command handlers."""

    def __init__(self, workdir: Optional[str] = None,
                 config_name: Optional[str] = None):
        self.workdir = os.path.abspath(workdir or os.getcwd())
        self.repo_root = REPO_ROOT
        self._state = _load_state()
        self.config_name = (
            config_name
            or str(self._state.get("config_name", DEFAULT_CONFIG_NAME))
        )

    # -- config resolution ------------------------------------------------
    def config_path(self, name: Optional[str] = None) -> str:
        """Absolute path to ``config/config.<name>.yaml`` (name=None -> default)."""
        n = name or self.config_name
        # 'full'/'default'/'config' all map to the base config.yaml.
        fname = "config.yaml" if n in ("full", "default", "config") else f"config.{n}.yaml"
        return os.path.join(self.repo_root, "config", fname)

    def available_configs(self) -> List[str]:
        """Names of all config/config.*.yaml profiles (e.g. ['6gb','fast','full'])."""
        names: List[str] = []
        for p in sorted(glob.glob(os.path.join(self.repo_root, "config", "config*.yaml"))):
            base = os.path.basename(p)
            if base == "config.yaml":
                names.append("full")
            elif base.startswith("config.") and base.endswith(".yaml"):
                names.append(base[len("config."):-len(".yaml")])
        return names

    def load_config(self, name: Optional[str] = None) -> Config:
        return load_config(self.config_path(name))

    def set_default_config(self, name: str) -> None:
        self.config_name = name
        self._state["config_name"] = name
        _save_state(self._state)

    # -- project db -------------------------------------------------------
    def db_path(self) -> str:
        """Path to the target project's memory.db (per the selected config)."""
        return self.load_config().database_path(self.workdir)

    def has_db(self) -> bool:
        return os.path.exists(self.db_path())
