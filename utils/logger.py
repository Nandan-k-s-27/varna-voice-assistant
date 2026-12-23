"""
VARNA - Centralized Logger
One rotating log file shared by every module.
"""

import contextlib
import logging
import sys
from logging.handlers import RotatingFileHandler

from utils.config import section
from utils.paths import user_data_path

_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)-20s | %(message)s"
_ROOT_NAME = "varna_app"
_configured = False


def _configure() -> None:
    global _configured
    if _configured:
        return
    _configured = True

    level = getattr(logging, str(section("logging").get("level", "INFO")).upper(), logging.INFO)
    root = logging.getLogger(_ROOT_NAME)
    root.setLevel(level)
    root.propagate = False
    formatter = logging.Formatter(_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")

    # The packaged app has no console, so sys.stdout is None there.
    if sys.stdout is not None:
        with contextlib.suppress(AttributeError, ValueError):
            sys.stdout.reconfigure(errors="replace")
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        root.addHandler(console)

    try:
        log_dir = user_data_path("logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / "varna.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:
        # Logging must never stop the assistant from starting.
        root.addHandler(logging.NullHandler())


def get_logger(name: str) -> logging.Logger:
    """Return a named logger that writes to the shared console and file."""
    _configure()
    return logging.getLogger(_ROOT_NAME).getChild(name)
