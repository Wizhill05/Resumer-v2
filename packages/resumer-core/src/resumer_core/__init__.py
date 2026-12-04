"""resumer_core: pure, DB-free deterministic resume engine."""

from pathlib import Path

__version__ = "0.1.0"


def templates_dir() -> Path:
    """Return the path to the bundled resume templates directory."""
    return Path(__file__).resolve().parent / "templates"


__all__ = ["__version__", "templates_dir"]
