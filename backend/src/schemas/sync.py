from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from resumer_core.schemas.profile import (
    EMPTY_PROFILE_REVISION,
    MAX_PROFILE_SYNC_BYTES,
    MAX_SECTION_ENTRIES,
    ProfileContact,
    ProfileDocument,
    SyncEducation,
    SyncExperience,
    SyncExtracurricular,
    SyncProject,
    _coerce_list_non_null,
    profile_revision,
)
from src.schemas.pipeline import TailoredResume


class SyncProfileResponse(BaseModel):
    revision: str
    updated_at: datetime | None
    document: ProfileDocument


class SyncProfilePushRequest(BaseModel):
    base_revision: str | None = None
    force: bool = False
    document: ProfileDocument

    @field_validator("document")
    @classmethod
    def limit_section_sizes(cls, v: ProfileDocument) -> ProfileDocument:
        # Applied to pushes only. Documents loaded from the database are never capped, so an
        # existing web profile always reads back, even one that is larger than a push may be.
        for section in ("experiences", "projects", "education", "extracurriculars"):
            if len(getattr(v, section)) > MAX_SECTION_ENTRIES:
                raise ValueError(f"{section} has more than {MAX_SECTION_ENTRIES} entries")
        return v


class SyncProfileStats(BaseModel):
    created: int
    updated: int
    deleted: int


class SyncProfilePushResponse(BaseModel):
    revision: str
    updated_at: datetime
    document: ProfileDocument
    stats: SyncProfileStats


class SyncGenerationItem(BaseModel):
    id: str
    local_id: str | None
    origin: Literal["cloud", "local"]
    template_id: str
    job_title: str | None
    company: str | None
    job_description: str
    creativity_mode: str
    resume_json: dict[str, Any]
    font_size: float | None
    page_count: int | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    pdf_path: str


class SyncGenerationsPage(BaseModel):
    items: list[SyncGenerationItem]
    next_cursor: str | None = None


class SyncGenerationPushRequest(BaseModel):
    local_id: str = Field(..., pattern=r"^[A-Za-z0-9_-]{1,64}$")
    template_id: str = Field(..., min_length=1, max_length=100)
    job_title: str | None = Field(default=None, max_length=300)
    company: str | None = Field(default=None, max_length=300)
    job_description: str = Field(..., max_length=20000)
    creativity_mode: Literal["proper", "larp", "super_larp"] = "proper"
    resume_json: dict[str, Any]
    client_model: str | None = Field(default=None, max_length=200)
    created_at: datetime | None = None

    @field_validator("resume_json")
    @classmethod
    def validate_resume_shape(cls, v: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(v, dict):
            raise ValueError("resume_json must be a JSON object")
        # Validate against pipeline TailoredResume schema (same shape editor saves).
        TailoredResume.model_validate(v)
        return v


class SyncGenerationPushResponse(BaseModel):
    id: str
    created: bool
    pdf_path: str


__all__ = [
    "EMPTY_PROFILE_REVISION",
    "MAX_PROFILE_SYNC_BYTES",
    "MAX_SECTION_ENTRIES",
    "ProfileContact",
    "ProfileDocument",
    "SyncEducation",
    "SyncExperience",
    "SyncExtracurricular",
    "SyncGenerationItem",
    "SyncGenerationPushRequest",
    "SyncGenerationPushResponse",
    "SyncGenerationsPage",
    "SyncProfilePushRequest",
    "SyncProfilePushResponse",
    "SyncProfileResponse",
    "SyncProfileStats",
    "SyncProject",
    "_coerce_list_non_null",
    "profile_revision",
]
