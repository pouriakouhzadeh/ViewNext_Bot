"""Central logging setup.

The user requested that failures to open a news source must be written to a log file
(in addition to systemd journal). This module configures Python's root logger to
write both to stdout and to a rotating file.
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

from config import LOG_FILE, LOG_LEVEL


def setup_logging() -> None:
    """Configure root logging.

    Safe to call multiple times.
    """

    root = logging.getLogger()

    # If the root logger already has handlers, assume the app configured it.
    if root.handlers:
        return

    level = getattr(logging, (LOG_LEVEL or "INFO").upper(), logging.INFO)
    root.setLevel(level)

    fmt = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler -> captured by systemd journal
    ch = logging.StreamHandler()
    ch.setLevel(level)
    ch.setFormatter(fmt)
    root.addHandler(ch)

    # Rotating file handler
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        fh = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=5, encoding="utf-8")
        fh.setLevel(level)
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:
        # File logging should never crash the service.
        root.exception("Failed to configure file logging")

def _coerce_level(level):
    """Convert string/int log level to logging module constant."""
    if level is None:
        return None
    if isinstance(level, int):
        return level
    if isinstance(level, str):
        s = level.strip().upper()
        return getattr(logging, s, logging.INFO)
    return logging.INFO


def get_logger(name: str | None = None, level=None) -> logging.Logger:
    """Return a module logger with logging configured.

    Backwards-compatible helper used by runner.py and services.
    """
    setup_logging()
    lvl = _coerce_level(level)
    if lvl is not None:
        root = logging.getLogger()
        root.setLevel(lvl)
        for h in root.handlers:
            try:
                h.setLevel(lvl)
            except Exception:
                pass
    return logging.getLogger(name or __name__)
