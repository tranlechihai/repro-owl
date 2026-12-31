"""Where things live. Everything private (games, database, evidence, builds, keys) is under REPROOWL_HOME, never in the repository."""

import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parents[2]


def home() -> Path:
    return Path(os.environ.get("REPROOWL_HOME", ROOT / "workspace"))


def games() -> Path:
    """One folder for each game: its profile, rules and cases."""
    return Path(os.environ.get("REPROOWL_GAMES", home() / "games"))


def evidence() -> Path:
    return home() / "evidence"


def providers() -> Path:
    return Path(os.environ.get("REPROOWL_PROVIDERS", PACKAGE / "brain/providers"))
