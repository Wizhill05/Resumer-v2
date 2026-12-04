from __future__ import annotations

import uuid

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from resumer_core.layout import (
    DEFAULT_CREATIVITY_MODE,
    VALID_CREATIVITY_MODES,
    default_split_for_manifest,
    is_valid_mode,
    split_is_allowed,
)
from resumer_core.schemas.template import ContentSplit, TemplateManifest
from src.models.user import User


def resolve_default_split(user: User | None, manifest: TemplateManifest) -> ContentSplit:
    """Return the manifest split entry that acts as this user's default.

    A stored per-user preference wins when it is a valid split for the
    requested template; otherwise the template default applies.
    """
    return default_split_for_manifest(
        manifest,
        preferred_projects=user.preferred_projects if user is not None else None,
        preferred_experience=user.preferred_experience if user is not None else None,
    )


def resolve_default_mode(user: User | None) -> str:
    """Return this user's default creativity mode (stored pref, else proper)."""
    if user is not None and (user.preferred_creativity_mode or "") in VALID_CREATIVITY_MODES:
        return user.preferred_creativity_mode  # type: ignore[return-value]
    return DEFAULT_CREATIVITY_MODE


async def save_user_split_preference(
    db: AsyncSession,
    user_id: uuid.UUID,
    projects: int,
    experience: int,
) -> None:
    """Persist a user's chosen split as their new hidden default."""
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(preferred_projects=projects, preferred_experience=experience)
    )


__all__ = [
    "DEFAULT_CREATIVITY_MODE",
    "VALID_CREATIVITY_MODES",
    "default_split_for_manifest",
    "is_valid_mode",
    "resolve_default_mode",
    "resolve_default_split",
    "save_user_split_preference",
    "split_is_allowed",
]
