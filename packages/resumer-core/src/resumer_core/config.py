"""Runtime configuration for resumer_core (no env or DB dependencies)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from resumer_core import templates_dir as _default_templates_dir


@dataclass
class CoreConfig:
    templates_dir: Path = field(default_factory=_default_templates_dir)
    max_submissions: int = 6
    max_invalid_submissions: int = 10


_config: CoreConfig = CoreConfig()


def get_config() -> CoreConfig:
    """Return the active CoreConfig instance."""
    return _config


def configure(**overrides: Any) -> CoreConfig:
    """Update active CoreConfig fields in place and return it."""
    for key, value in overrides.items():
        if not hasattr(_config, key):
            raise TypeError(f"Unknown CoreConfig field: {key!r}")
        if key == "templates_dir":
            value = Path(value)
        elif key in ("max_submissions", "max_invalid_submissions"):
            value = int(value)
        setattr(_config, key, value)
    return _config


def reset_config() -> CoreConfig:
    """Restore default CoreConfig values."""
    global _config
    _config = CoreConfig()
    return _config
