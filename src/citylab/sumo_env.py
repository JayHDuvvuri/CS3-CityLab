"""Locate a SUMO installation.

SUMO is an optional development tool. The ``eclipse-sumo`` pip package puts
the binaries in the venv's ``bin`` directory and the SUMO data tree inside
the ``sumo`` Python package. This module finds both without requiring the
caller to set ``SUMO_HOME`` or ``PATH``.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def sumo_home() -> Path | None:
    """``SUMO_HOME`` if set, else the ``sumo`` pip package directory, else None."""
    env = os.environ.get("SUMO_HOME")
    if env:
        return Path(env)
    try:
        import sumo  # type: ignore[import-not-found]
    except ImportError:
        return None
    return Path(sumo.__file__).parent


def find_binary(name: str) -> str | None:
    """Path to a SUMO binary (``sumo``, ``netconvert``): PATH, then SUMO_HOME/bin."""
    found = shutil.which(name)
    if found:
        return found
    home = sumo_home()
    if home is not None:
        cand = home / "bin" / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def ensure_sumo_home() -> Path | None:
    """Set ``SUMO_HOME`` in this process if it is unset and a location is known."""
    home = sumo_home()
    if home is not None:
        os.environ.setdefault("SUMO_HOME", str(home))
    return home


if __name__ == "__main__":
    # Used by scripts: prints SUMO_HOME so a shell can `export SUMO_HOME=$(python -m citylab.sumo_env)`.
    home = sumo_home()
    if home is None:
        raise SystemExit("SUMO not found: pip install eclipse-sumo, or set SUMO_HOME")
    print(home)
