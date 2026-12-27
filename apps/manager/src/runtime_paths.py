"""Paths shared by the standalone manager and the release built from it."""
from pathlib import Path


def resources(app):
    """Resolve from the scripts, independent of the process working directory."""
    if (app / "data").is_dir():
        return app / "data", app / "RaceDisplay.html"
    repo = app.parent.parent
    return repo / "shared", repo / "build/web/RaceDisplay.html"


APP = Path(__file__).resolve().parents[1]
DATA, PREVIEW = resources(APP)
