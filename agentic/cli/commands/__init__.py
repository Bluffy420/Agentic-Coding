"""kiro CLI command modules.

Importing this package registers every command with the dispatcher (each module
uses the ``@command`` decorator at import time).
"""
from . import status      # noqa: F401  /status, /monitor
from . import run         # noqa: F401  /run, /resume
from . import checkpoint  # noqa: F401  /checkpoint
from . import control     # noqa: F401  /stop
from . import github      # noqa: F401  /github
from . import config_cmd  # noqa: F401  /config, /models
from . import project     # noqa: F401  /init, /plan

__all__ = ["status", "run", "checkpoint", "control", "github", "config_cmd", "project"]
