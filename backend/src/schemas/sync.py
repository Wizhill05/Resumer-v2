from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from src.schemas.pipeline import TailoredResume
from src.schemas.profile import _coerce_str_to_date, _coerce_str_to_list

MAX_PROFILE_SYNC_BYTES = 1_048_576  # 1 MB
MAX_SECTION_ENTRIES = 100


def _coerce_list_non_null(v: Any) -> list[str]:
    if v is None:
        return []
    coerced = _coerce_str_to_list(v)
    return coerced if isinstance(coerced, list) else v


class ProfileContact(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=60)
    location: str | None = Field(default=None, max_length=200)
    linkedin_url: str | None = Field(default=None, max_length=500)
    github_url: str | None = Field(default=None, max_length=500)
    portfolio_url: str | None = Field(default=None, max_length=500)
    subtitle: str | None = Field(default=None, max_length=200)


class SyncExperience(BaseModel):
    id: str = Field(..., min_length=1, max_length=128)
    role: str = Field(..., min_length=1, max_length=200)
    organization: str = Field(..., min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    bullet_points: list[str] = Field(default_factory=list)
    sort_order: int = 0

    @field_validator("bullet_points", mode="before")
    @classmethod
    def coerce_bullets(cls, v: Any):
        return _coerce_list_non_null(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v: Any):
        return _coerce_str_to_date(v)


class SyncProject(BaseModel):
    id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    technologies: list[str] = Field(default_factory=list)
    github_url: str | None = Field(default=None, max_length=500)
    live_url: str | None = Field(default=None, max_length=500)
    start_date: date | None = None
    end_date: date | None = None
    bullet_points: list[str] = Field(default_factory=list)
    sort_order: int = 0

    @field_validator("technologies", "bullet_points", mode="before")
    @classmethod
    def coerce_lists(cls, v: Any):
        return _coerce_list_non_null(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v: Any):
        return _coerce_str_to_date(v)


class SyncEducation(BaseModel):
    id: str = Field(..., min_length=1, max_length=128)
    degree: str = Field(..., min_length=1, max_length=200)
    institution: str = Field(..., min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    gpa: str | None = Field(default=None, max_length=40)
    coursework: list[str] = Field(default_factory=list)
    sort_order: int = 0

    @field_validator("coursework", mode="before")
    @classmethod
    def coerce_lists(cls, v: Any):
        return _coerce_list_non_null(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v: Any):
        return _coerce_str_to_date(v)


class SyncExtracurricular(BaseModel):
    id: str = Field(..., min_length=1, max_length=128)
    title: str = Field(..., min_length=1, max_length=200)
    organization: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    start_date: date | None = None
    end_date: date | None = None
    bullet_points: list[str] = Field(default_factory=list)
    sort_order: int = 0

    @field_validator("bullet_points", mode="before")
    @classmethod
    def coerce_lists(cls, v: Any):
        return _coerce_list_non_null(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v: Any):
        return _coerce_str_to_date(v)


class ProfileDocument(BaseModel):
    schema_version: Literal[1] = 1
    contact: ProfileContact = Field(default_factory=ProfileContact)
    summary: str | None = Field(default=None, max_length=5000)
    skills: list[str] = Field(default_factory=list)
    experiences: list[SyncExperience] = Field(default_factory=list, max_length=MAX_SECTION_ENTRIES)
    projects: list[SyncProject] = Field(default_factory=list, max_length=MAX_SECTION_ENTRIES)
    education: list[SyncEducation] = Field(default_factory=list, max_length=MAX_SECTION_ENTRIES)
    extracurriculars: list[SyncExtracurricular] = Field(default_factory=list, max_length=MAX_SECTION_ENTRIES)

    @field_validator("skills", mode="before")
    @classmethod
    def coerce_skills(cls, v: Any):
        return _coerce_list_non_null(v)

    @field_validator("experiences", "projects", "education", "extracurriculars", mode="before")
    @classmethod
    def coerce_sections_non_null(cls, v: Any):
        return [] if v is None else v


def profile_revision(doc: ProfileDocument | dict[str, Any]) -> str:
    payload = doc.model_dump(mode="json") if isinstance(doc, ProfileDocument) else doc
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


EMPTY_PROFILE_REVISION = profile_revision(ProfileDocument())


class SyncProfileResponse(BaseModel):
    revision: str
    updated_at: datetime | None
    document: ProfileDocument


class SyncProfilePushRequest(BaseModel):
    base_revision: str | None = None
    force: bool = False
    document: ProfileDocument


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
