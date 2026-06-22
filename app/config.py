"""Application configuration and on-disk paths.

All data lives in a per-user application data directory so the tool works
offline and survives app upgrades. On Windows this resolves to
``%APPDATA%\\CrescentHRCommission``.
"""
from __future__ import annotations

import os
from pathlib import Path


APP_DIR_NAME = "CrescentHRCommission"


def data_dir() -> Path:
    """Return (and create) the per-user directory where app data is stored."""
    # Allow tests / power users to override the location.
    override = os.environ.get("CRESCENT_DATA_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":  # Windows
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_DIR_NAME
    else:  # macOS / Linux (dev)
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def db_path() -> Path:
    """Path to the SQLite database file."""
    return data_dir() / "commission.db"


def exports_dir() -> Path:
    """Directory where generated Excel reports are saved."""
    d = data_dir() / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d
