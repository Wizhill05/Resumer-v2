import ast
import hashlib
import json
import re
import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


# ── LLM output coercion helpers ─────────────────────────────────────────────
# LLM function-calling sometimes returns list[str] as a plain comma-separated
# string and date fields as human strings like "Jan 2025". These helpers
# normalise the values before Pydantic validation so all model outputs parse cleanly.

def _coerce_str_to_list(v):
    """'React, Node.js, Python' or "['React', 'Node']" → real list."""
    if v is None:
        return v
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        v = v.strip()
        if v.startswith("["):
            try:
                parsed = ast.literal_eval(v)
                if isinstance(parsed, list):
                    return [str(i) for i in parsed]
            except (ValueError, SyntaxError):
                pass
        return [s.strip() for s in v.split(",") if s.strip()]
    return v


_MONTH_FORMATS = ["%B %Y", "%b %Y", "%Y-%m-%d", "%Y-%m", "%m/%Y", "%m-%Y"]


def _coerce_str_to_date(v):
    """'Jan 2025' or 'June 2023' → date(2025, 1, 1)."""
    if v is None or isinstance(v, date):
        return v
    if isinstance(v, str):
        v = v.strip()
        if not v or v.lower() in ("present", "current", "now", "ongoing"):
            return None
        for fmt in _MONTH_FORMATS:
            try:
                return datetime.strptime(v, fmt).date()
            except ValueError:
                continue
        # Last resort: extract year only
        year_match = re.search(r"\b(19|20)\d{2}\b", v)
        if year_match:
            return date(int(year_match.group()), 1, 1)
    return v


class ReadinessGap(BaseModel):
    field: str
    message: str


class ReadinessSplit(BaseModel):
    template_id: str
    projects: int
    experiences: int
    additional_projects: int
    additional_experiences: int


class GenerationReadiness(BaseModel):
    is_ready: bool
    next_steps: str
    missing: list[ReadinessGap]
    skills_count: int
    skills_needed: int
    usable_projects: int
    usable_experiences: int
    supported_splits: list[ReadinessSplit]


# Profile
class ProfileUpdate(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    subtitle: str | None = None
    summary: str | None = None
    skills: list[str] | None = None
    notify_on_completion: bool | None = None

    @field_validator("skills", mode="before")
    @classmethod
    def coerce_skills(cls, v):
        return _coerce_str_to_list(v)


class ProfileOut(ProfileUpdate):
    id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# Projects
class ProjectCreate(BaseModel):
    name: str
    description: str | None = None
    technologies: list[str] | None = None
    github_url: str | None = None
    live_url: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    bullet_points: list[str] | None = None
    sort_order: int = 0

    @field_validator("technologies", "bullet_points", mode="before")
    @classmethod
    def coerce_lists(cls, v):
        return _coerce_str_to_list(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v):
        return _coerce_str_to_date(v)


class ProjectUpdate(ProjectCreate):
    name: str | None = None


class ProjectOut(ProjectCreate):
    id: uuid.UUID
    user_id: uuid.UUID
    source: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# Experiences
class ExperienceCreate(BaseModel):
    role: str
    organization: str
    location: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    bullet_points: list[str] | None = None
    sort_order: int = 0

    @field_validator("bullet_points", mode="before")
    @classmethod
    def coerce_lists(cls, v):
        return _coerce_str_to_list(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v):
        return _coerce_str_to_date(v)


class ExperienceUpdate(ExperienceCreate):
    role: str | None = None
    organization: str | None = None


class ExperienceOut(ExperienceCreate):
    id: uuid.UUID
    user_id: uuid.UUID
    source: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# Education
class EducationCreate(BaseModel):
    degree: str
    institution: str
    location: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    gpa: str | None = None
    coursework: list[str] | None = None
    sort_order: int = 0

    @field_validator("coursework", mode="before")
    @classmethod
    def coerce_lists(cls, v):
        return _coerce_str_to_list(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v):
        return _coerce_str_to_date(v)


class EducationUpdate(EducationCreate):
    degree: str | None = None
    institution: str | None = None


class EducationOut(EducationCreate):
    id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# Extracurriculars
class ExtracurricularCreate(BaseModel):
    title: str
    organization: str | None = None
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    bullet_points: list[str] | None = None
    sort_order: int = 0

    @field_validator("bullet_points", mode="before")
    @classmethod
    def coerce_lists(cls, v):
        return _coerce_str_to_list(v)

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def coerce_dates(cls, v):
        return _coerce_str_to_date(v)


class ExtracurricularUpdate(ExtracurricularCreate):
    title: str | None = None


class ExtracurricularOut(ExtracurricularCreate):
    id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# Imports
class ImportWarning(BaseModel):
    scope: str
    message: str


class DuplicateCandidate(BaseModel):
    imported_index: int
    imported_type: Literal["profile", "experience", "project", "education", "extracurricular", "skill"]
    existing_id: str | None = None
    existing_type: str
    confidence: float
    reason: str
    suggested_action: Literal["merge", "skip", "create"]


class ResumeImportDraft(BaseModel):
    profile: ProfileUpdate = ProfileUpdate()
    experiences: list[ExperienceCreate] = Field(default_factory=list)
    projects: list[ProjectCreate] = Field(default_factory=list)
    education: list[EducationCreate] = Field(default_factory=list)
    extracurriculars: list[ExtracurricularCreate] = Field(default_factory=list)
    duplicate_candidates: list[DuplicateCandidate] = Field(default_factory=list)
    warnings: list[ImportWarning] = Field(default_factory=list)


class GitHubProjectImportRequest(BaseModel):
    url: str


class GitHubRepoItem(BaseModel):
    name: str
    full_name: str
    description: str | None = None
    html_url: str
    language: str | None = None
    stargazers_count: int = 0
    updated_at: str | None = None
    private: bool = False


class GitHubReposResponse(BaseModel):
    repos: list[GitHubRepoItem] = Field(default_factory=list)
    connected: bool = False
    github_username: str | None = None
    source: Literal["token", "public"] = "public"


class GitHubProjectDraft(ProjectCreate):
    github_url: str | None = None
    duplicate_candidates: list[DuplicateCandidate] = Field(default_factory=list)
    warnings: list[ImportWarning] = Field(default_factory=list)


class ImportApplyRequest(BaseModel):
    profile: ProfileUpdate | None = None
    experiences: list[ExperienceCreate] = Field(default_factory=list)
    projects: list[ProjectCreate] = Field(default_factory=list)
    education: list[EducationCreate] = Field(default_factory=list)
    extracurriculars: list[ExtracurricularCreate] = Field(default_factory=list)


# ── Canonical ProfileDocument v1 & revision (shared by backend and CLI) ──────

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

