"""Unified tool registry shared by the Resumer CLI and stdio MCP server."""

from __future__ import annotations

import os
import re
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal, Mapping

from pydantic import BaseModel, Field, ValidationError

from resumer.cloud import (
    CloudClient,
    CloudError,
    load_credentials,
    resolve_api_url,
    resolve_resumer_home,
)
from resumer.doctor import assess_local_profile, run_checks
from resumer.store import LocalStore
from resumer_core.draft import (
    build_client_brief,
    max_submissions,
    merge_draft,
    render_brief,
)
from resumer_core.layout import (
    find_split,
    is_valid_mode,
    resolve_section_order,
    select_viable_split,
    split_availability,
)
from resumer_core.pdfium import open_pdf
from resumer_core.render import (
    detect_resume_orphans,
    fit_and_render_pdf,
    render_document_at,
)
from resumer_core.schemas.profile import (
    EMPTY_PROFILE_REVISION,
    ProfileDocument,
    SyncEducation,
    SyncExperience,
    SyncExtracurricular,
    SyncProject,
)
from resumer_core.session import DraftSession, DraftSessionError
from resumer_core.templates import TemplateRegistryService

MAX_IMPORT_PDF_BYTES = 10 * 1024 * 1024
MAX_IMPORT_PAGES = 20
MAX_IMPORT_TEXT_CHARS = 30_000


class ToolError(Exception):
    """Structured error raised by registry tools and mapped to CLI/MCP error outputs."""

    def __init__(self, code: str, message: str, details: Any = None) -> None:
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            payload["details"] = self.details
        return payload


@dataclass
class ToolContext:
    """Execution context passed to every registry tool."""

    store: LocalStore
    home: Path = field(init=False)
    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    client_name: str | None = None
    cloud_client_factory: Callable[[str, str | None], CloudClient] | None = None

    def __post_init__(self) -> None:
        self.home = self.store.home

    def make_cloud_client(self, *, timeout: float = 30.0) -> tuple[CloudClient, Any]:
        creds = load_credentials(self.home, env=self.env)
        if creds is None:
            raise ToolError(
                "not_logged_in",
                "Not signed in to Resumer Cloud. Run `resumer login` first.",
            )
        if self.cloud_client_factory is not None:
            client = self.cloud_client_factory(creds.api_url, creds.token)
        else:
            api_url = resolve_api_url(self.home, env=self.env)
            client = CloudClient(api_url=api_url, token=creds.token, timeout=timeout)
        return client, creds


# ── Tool parameter models ─────────────────────────────────────────────────────


class EmptyParams(BaseModel):
    pass


class ContactPatch(BaseModel):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    linkedin_url: str | None = None
    github_url: str | None = None
    portfolio_url: str | None = None
    subtitle: str | None = None


class ProfileUpdateParams(BaseModel):
    contact: ContactPatch | None = None
    summary: str | None = None
    skills: list[str] | None = None


class AddExperienceParams(BaseModel):
    role: str
    organization: str
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    bullet_points: list[str] = Field(default_factory=list)
    sort_order: int = 0


class UpdateExperienceParams(BaseModel):
    id: str
    role: str | None = None
    organization: str | None = None
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    bullet_points: list[str] | None = None
    sort_order: int | None = None


class DeleteByIdParams(BaseModel):
    id: str


class AddProjectParams(BaseModel):
    name: str
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    github_url: str | None = None
    live_url: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    bullet_points: list[str] = Field(default_factory=list)
    sort_order: int = 0


class UpdateProjectParams(BaseModel):
    id: str
    name: str | None = None
    description: str | None = None
    technologies: list[str] | None = None
    github_url: str | None = None
    live_url: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    bullet_points: list[str] | None = None
    sort_order: int | None = None


class AddEducationParams(BaseModel):
    degree: str
    institution: str
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    gpa: str | None = None
    coursework: list[str] = Field(default_factory=list)
    sort_order: int = 0


class UpdateEducationParams(BaseModel):
    id: str
    degree: str | None = None
    institution: str | None = None
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    gpa: str | None = None
    coursework: list[str] | None = None
    sort_order: int | None = None


class AddExtracurricularParams(BaseModel):
    title: str
    organization: str | None = None
    description: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    bullet_points: list[str] = Field(default_factory=list)
    sort_order: int = 0


class UpdateExtracurricularParams(BaseModel):
    id: str
    title: str | None = None
    organization: str | None = None
    description: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    bullet_points: list[str] | None = None
    sort_order: int | None = None


class ImportPdfParams(BaseModel):
    path: str


class StartBriefParams(BaseModel):
    job_description: str
    template_id: str = "personal-classic"
    job_title: str | None = None
    company: str | None = None
    creativity_mode: str = "proper"
    instructions: str | None = None
    content_split: dict[str, int] | None = None
    client_model: str | None = None


class EvaluateDraftParams(BaseModel):
    generation_id: str
    resume_json: dict[str, Any]


class ApplyRevisionsParams(BaseModel):
    generation_id: str
    revisions: list[dict[str, Any]]


class FinalizeResumeParams(BaseModel):
    generation_id: str
    force: bool = False


class GenerationIdParams(BaseModel):
    generation_id: str


class RenderPreviewParams(BaseModel):
    generation_id: str
    pages: list[int] | None = None


class ListGenerationsParams(BaseModel):
    status: str | None = None
    limit: int = Field(default=20, ge=1, le=200)


class GetGenerationParams(BaseModel):
    generation_id: str
    include_brief: bool = False


class SyncActionParams(BaseModel):
    what: Literal["all", "profile", "generations"] = "all"
    force: bool = False


# ── Helpers ───────────────────────────────────────────────────────────────────


def _save_doc_or_raise(store: LocalStore, raw: dict[str, Any]) -> tuple[ProfileDocument, str]:
    try:
        doc = ProfileDocument.model_validate(raw)
    except ValidationError as exc:
        raise ToolError("validation_error", "Profile validation failed.", details=exc.errors()) from exc
    stored = store.save_profile(doc)
    return stored.document, stored.revision


def _add_entry(
    ctx: ToolContext,
    section: str,
    entry_cls: type[BaseModel],
    payload: dict[str, Any],
) -> dict[str, Any]:
    stored = ctx.store.get_profile()
    data = stored.document.model_dump(mode="json")
    try:
        entry = entry_cls.model_validate({"id": str(uuid.uuid4()), **payload})
    except ValidationError as exc:
        raise ToolError("validation_error", f"Invalid {section} entry.", details=exc.errors()) from exc
    entry_dict = entry.model_dump(mode="json")
    data[section].append(entry_dict)
    _, rev = _save_doc_or_raise(ctx.store, data)
    return {"revision": rev, "entry": entry_dict}


def _update_entry(
    ctx: ToolContext,
    section: str,
    entry_cls: type[BaseModel],
    entry_id: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    stored = ctx.store.get_profile()
    data = stored.document.model_dump(mode="json")
    items: list[dict[str, Any]] = data[section]
    for idx, existing in enumerate(items):
        if existing.get("id") == entry_id:
            merged = {**existing, **patch, "id": entry_id}
            try:
                entry = entry_cls.model_validate(merged)
            except ValidationError as exc:
                raise ToolError("validation_error", f"Invalid {section} update.", details=exc.errors()) from exc
            entry_dict = entry.model_dump(mode="json")
            items[idx] = entry_dict
            _, rev = _save_doc_or_raise(ctx.store, data)
            return {"revision": rev, "entry": entry_dict}
    raise ToolError("not_found", f"Entry '{entry_id}' not found in {section}.")


def _delete_entry(ctx: ToolContext, section: str, entry_id: str) -> dict[str, Any]:
    stored = ctx.store.get_profile()
    data = stored.document.model_dump(mode="json")
    items: list[dict[str, Any]] = data[section]
    remaining = [item for item in items if item.get("id") != entry_id]
    if len(remaining) == len(items):
        raise ToolError("not_found", f"Entry '{entry_id}' not found in {section}.")
    data[section] = remaining
    _, rev = _save_doc_or_raise(ctx.store, data)
    return {"revision": rev, "deleted": entry_id}


def _require_generation(ctx: ToolContext, generation_id: str) -> dict[str, Any]:
    gen = ctx.store.get_generation(generation_id)
    if gen is None:
        raise ToolError("not_found", f"Generation '{generation_id}' not found.")
    return gen


def _rasterize_pdf_to_pngs(
    store: LocalStore,
    generation_id: str,
    pdf_bytes: bytes,
    *,
    pages: list[int] | None = None,
    scale: float = 1.5,
) -> tuple[list[Path], int]:
    """Render selected (or all) 1-based pages of `pdf_bytes` to `generations/<id>/page-<n>.png`."""
    png_paths: list[Path] = []
    with open_pdf(pdf_bytes) as doc:
        total_pages = len(doc)
        if pages is not None:
            requested = []
            for p in pages:
                if p < 1 or p > total_pages:
                    raise ToolError(
                        "invalid_page",
                        f"Requested page {p} is out of range (1..{total_pages}).",
                    )
                if p not in requested:
                    requested.append(p)
            indices = [p - 1 for p in requested]
        else:
            indices = list(range(total_pages))

        gen_dir = store.generation_dir(generation_id)
        for idx in indices:
            page_num = idx + 1
            out_path = gen_dir / f"page-{page_num}.png"
            with closing(doc[idx]) as page:
                with closing(page.render(scale=scale)) as bitmap:
                    with bitmap.to_pil() as image:
                        image.save(out_path, format="PNG")
            png_paths.append(out_path)
    return png_paths, total_pages


def _project_is_usable(project: Any) -> bool:
    name = (project.name or "").strip()
    desc = (project.description or "").strip()
    bullets = [b for b in (project.bullet_points or []) if str(b or "").strip()]
    return bool(name and (desc or bullets))


def _experience_is_usable(exp: Any) -> bool:
    role = (exp.role or "").strip()
    org = (exp.organization or "").strip()
    bullets = [b for b in (exp.bullet_points or []) if str(b or "").strip()]
    return bool(role and org and bullets)


# ── Profile & PDF import tools ────────────────────────────────────────────────


def profile_get(ctx: ToolContext) -> dict[str, Any]:
    stored = ctx.store.get_profile()
    return {
        "revision": stored.revision,
        "document": stored.document.model_dump(mode="json"),
    }


def profile_update(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = ProfileUpdateParams.model_validate(raw_params)
    stored = ctx.store.get_profile()
    data = stored.document.model_dump(mode="json")

    if "contact" in params.model_fields_set:
        if params.contact is None:
            data["contact"] = {}
        else:
            contact_dict = dict(data.get("contact") or {})
            for field_name in params.contact.model_fields_set:
                contact_dict[field_name] = getattr(params.contact, field_name)
            data["contact"] = contact_dict

    if "summary" in params.model_fields_set:
        data["summary"] = params.summary

    if "skills" in params.model_fields_set:
        if params.skills is None:
            data["skills"] = []
        else:
            seen: set[str] = set()
            cleaned: list[str] = []
            for skill in params.skills:
                s = str(skill).strip()
                if s and s.casefold() not in seen:
                    seen.add(s.casefold())
                    cleaned.append(s)
            data["skills"] = cleaned

    doc, rev = _save_doc_or_raise(ctx.store, data)
    return {"revision": rev, "document": doc.model_dump(mode="json")}


def add_experience(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = AddExperienceParams.model_validate(raw_params)
    return _add_entry(ctx, "experiences", SyncExperience, params.model_dump())


def update_experience(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = UpdateExperienceParams.model_validate(raw_params)
    patch = {k: getattr(params, k) for k in params.model_fields_set - {"id"}}
    return _update_entry(ctx, "experiences", SyncExperience, params.id, patch)


def delete_experience(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = DeleteByIdParams.model_validate(raw_params)
    return _delete_entry(ctx, "experiences", params.id)


def add_project(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = AddProjectParams.model_validate(raw_params)
    return _add_entry(ctx, "projects", SyncProject, params.model_dump())


def update_project(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = UpdateProjectParams.model_validate(raw_params)
    patch = {k: getattr(params, k) for k in params.model_fields_set - {"id"}}
    return _update_entry(ctx, "projects", SyncProject, params.id, patch)


def delete_project(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = DeleteByIdParams.model_validate(raw_params)
    return _delete_entry(ctx, "projects", params.id)


def add_education(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = AddEducationParams.model_validate(raw_params)
    return _add_entry(ctx, "education", SyncEducation, params.model_dump())


def update_education(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = UpdateEducationParams.model_validate(raw_params)
    patch = {k: getattr(params, k) for k in params.model_fields_set - {"id"}}
    return _update_entry(ctx, "education", SyncEducation, params.id, patch)


def delete_education(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = DeleteByIdParams.model_validate(raw_params)
    return _delete_entry(ctx, "education", params.id)


def add_extracurricular(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = AddExtracurricularParams.model_validate(raw_params)
    return _add_entry(ctx, "extracurriculars", SyncExtracurricular, params.model_dump())


def update_extracurricular(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = UpdateExtracurricularParams.model_validate(raw_params)
    patch = {k: getattr(params, k) for k in params.model_fields_set - {"id"}}
    return _update_entry(ctx, "extracurriculars", SyncExtracurricular, params.id, patch)


def delete_extracurricular(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = DeleteByIdParams.model_validate(raw_params)
    return _delete_entry(ctx, "extracurriculars", params.id)


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL_RE = re.compile(
    r"(?:https?://[^\s<>()\[\]{}\"']+|(?:github\.com|linkedin\.com)/[^\s<>()\[\]{}\"']+)",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")
_KNOWN_HEADINGS = {
    "summary",
    "profile",
    "objective",
    "experience",
    "work experience",
    "professional experience",
    "employment",
    "projects",
    "technical projects",
    "education",
    "skills",
    "technical skills",
    "extracurriculars",
    "extracurricular activities",
    "leadership",
    "activities",
    "certifications",
    "awards",
    "publications",
}


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        cleaned = item.strip().rstrip(".,;:")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned)
    return out


def import_pdf(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    del ctx
    params = ImportPdfParams.model_validate(raw_params)
    pdf_path = Path(params.path).expanduser()
    if not pdf_path.exists() or not pdf_path.is_file():
        raise ToolError("file_not_found", f"PDF file not found: {pdf_path}")

    size = pdf_path.stat().st_size
    if size > MAX_IMPORT_PDF_BYTES:
        raise ToolError("file_too_large", f"PDF exceeds {MAX_IMPORT_PDF_BYTES // (1024 * 1024)} MB limit.")

    data = pdf_path.read_bytes()
    if not data.startswith(b"%PDF"):
        raise ToolError("invalid_pdf", f"File is not a valid PDF: {pdf_path}")

    chunks: list[str] = []
    try:
        with open_pdf(data) as doc:
            page_count = len(doc)
            if page_count > MAX_IMPORT_PAGES:
                raise ToolError("too_many_pages", f"PDF has {page_count} pages (limit {MAX_IMPORT_PAGES}).")
            for idx in range(page_count):
                with closing(doc[idx]) as page:
                    with closing(page.get_textpage()) as textpage:
                        chunks.append(textpage.get_text_range())
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError("pdf_read_error", f"Could not extract text from PDF: {exc}") from exc

    raw_text = "\n".join(chunks)
    lines = [re.sub(r"[ \t]+", " ", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", ln)).strip() for ln in raw_text.splitlines()]
    text = "\n".join(ln for ln in lines if ln)[:MAX_IMPORT_TEXT_CHARS]

    emails = _dedupe_preserve(_EMAIL_RE.findall(text))
    urls = _dedupe_preserve(_URL_RE.findall(text))
    phones = _dedupe_preserve([m.strip() for m in _PHONE_RE.findall(text) if sum(c.isdigit() for c in m) >= 7])
    headings: list[str] = []
    for ln in lines:
        norm = ln.strip(":").strip().lower()
        if norm in _KNOWN_HEADINGS or (
            2 <= len(ln) <= 40 and ln.isupper() and any(ch.isalpha() for ch in ln)
        ):
            headings.append(ln.strip(":").strip())

    return {
        "text": text,
        "pages": page_count,
        "detected": {
            "emails": emails,
            "phones": phones,
            "urls": urls,
            "headings": _dedupe_preserve(headings),
        },
    }


# ── Templates & tailoring loop ────────────────────────────────────────────────


def list_templates(ctx: ToolContext) -> list[dict[str, Any]]:
    del ctx
    return [
        {
            "id": t.id,
            "name": t.name,
            "description": t.description,
            "allowed_content_splits": [s.model_dump() for s in t.allowed_content_splits],
            "default_split": t.default_content_split.model_dump(),
        }
        for t in TemplateRegistryService.list_templates()
    ]


def start_brief(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = StartBriefParams.model_validate(raw_params)
    if not params.job_description or not params.job_description.strip():
        raise ToolError("invalid_argument", "job_description cannot be empty.")

    if not is_valid_mode(params.creativity_mode):
        raise ToolError(
            "invalid_mode",
            f"Unsupported creativity_mode '{params.creativity_mode}'. Expected one of: proper, larp, super_larp.",
        )

    manifest = TemplateRegistryService.get_template_manifest(params.template_id)
    if manifest is None:
        raise ToolError("unknown_template", f"Unknown template_id '{params.template_id}'.")

    stored = ctx.store.get_profile()
    doc = stored.document
    assessment = assess_local_profile(doc)
    blocking_non_split = [g for g in assessment["gaps"] if g["field"] != "content_split"]

    usable_projects = [p for p in doc.projects if _project_is_usable(p)]
    usable_experiences = [e for e in doc.experiences if _experience_is_usable(e)]
    availability = split_availability(manifest, len(usable_projects), len(usable_experiences))

    chosen_split = None
    if params.content_split is not None:
        req_proj = params.content_split.get("projects")
        req_exp = params.content_split.get("experience")
        if req_proj is None or req_exp is None:
            raise ToolError(
                "invalid_content_split",
                "content_split must include integer 'projects' and 'experience'.",
            )
        candidate = find_split(availability, int(req_proj), int(req_exp))
        if candidate is None:
            raise ToolError(
                "invalid_content_split",
                f"Split {req_proj}p/{req_exp}e is not allowed for template '{params.template_id}'.",
                details={"allowed_splits": [s.model_dump() for s in manifest.allowed_content_splits]},
            )
        if not candidate.is_available:
            raise ToolError(
                "profile_not_ready",
                (
                    f"Profile needs {candidate.additional_projects} more usable project(s) and "
                    f"{candidate.additional_experiences} more usable experience(s) for split {candidate.label}."
                ),
                details={"gaps": assessment["gaps"], **assessment},
            )
        chosen_split = candidate
    else:
        chosen_split = select_viable_split(availability, manifest.default_content_split)

    if blocking_non_split or chosen_split is None:
        gaps = list(assessment["gaps"])
        if chosen_split is None and not any(g["field"] == "content_split" for g in gaps):
            gaps.append(
                {
                    "field": "content_split",
                    "message": f"Add usable projects/experiences to satisfy a split for '{params.template_id}'.",
                }
            )
        gap_summary = "; ".join(g["message"] for g in gaps)
        raise ToolError(
            "profile_not_ready",
            f"Profile is not ready for resume generation: {gap_summary}",
            details={
                "gaps": gaps,
                "skills_count": assessment["skills_count"],
                "usable_projects": assessment["usable_projects"],
                "usable_experiences": assessment["usable_experiences"],
            },
        )

    doc_json = doc.model_dump(mode="json")
    profile_dict = {
        **(doc_json.get("contact") or {}),
        "summary": doc_json.get("summary") or "",
        "skills": doc_json.get("skills") or [],
    }
    section_order = resolve_section_order(None, None, params.template_id, manifest)
    content_split_dict = {"projects": chosen_split.projects, "experience": chosen_split.experience}

    built = build_client_brief(
        profile=profile_dict,
        experiences=[e.model_dump(mode="json") for e in usable_experiences],
        projects=[p.model_dump(mode="json") for p in usable_projects],
        education=doc_json.get("education") or [],
        extracurriculars=doc_json.get("extracurriculars") or [],
        template_manifest=manifest.model_dump(),
        content_split=content_split_dict,
        creativity_mode=params.creativity_mode,
        section_order=section_order,
        job_description=params.job_description,
        job_title=params.job_title,
        company=params.company,
        instructions=params.instructions,
    )

    generation_id = str(uuid.uuid4())
    session = DraftSession.create(built["snapshot"], client_model=params.client_model)
    ctx.store.create_generation(
        generation_id=generation_id,
        status="drafting",
        template_id=params.template_id,
        job_title=params.job_title,
        company=params.company,
        job_description=params.job_description,
        creativity_mode=params.creativity_mode,
        snapshot=built["snapshot"],
        session=session.to_json(),
        client_model=params.client_model,
    )

    brief = render_brief(built["snapshot"], generation_id=generation_id)
    return {
        **brief,
        "generation_id": generation_id,
        "status": "awaiting_draft",
        "next_tool": "evaluate_draft",
        "submissions_used": 0,
        "submissions_left": max_submissions(),
        "draft_revision": 0,
    }


def _run_session_submit(
    ctx: ToolContext,
    generation_id: str,
    *,
    resume_json: dict[str, Any] | None = None,
    revisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    gen = _require_generation(ctx, generation_id)
    session = DraftSession.from_json(gen["session"])
    try:
        report = session.submit(resume_json=resume_json, revisions=revisions)
    except DraftSessionError as exc:
        raise ToolError(exc.code, exc.message, details=exc.details) from exc

    if session.client_draft is not None:
        ctx.store.write_generation_artifact(
            generation_id,
            "draft.json",
            __import__("json").dumps(session.client_draft, indent=2, ensure_ascii=False) + "\n",
        )

    ctx.store.update_generation(
        generation_id,
        session=session.to_json(),
        report=report,
    )
    return report


def evaluate_draft(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = EvaluateDraftParams.model_validate(raw_params)
    return _run_session_submit(ctx, params.generation_id, resume_json=params.resume_json)


def apply_revisions(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = ApplyRevisionsParams.model_validate(raw_params)
    return _run_session_submit(ctx, params.generation_id, revisions=params.revisions)


def finalize_resume(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = FinalizeResumeParams.model_validate(raw_params)
    gen = _require_generation(ctx, params.generation_id)
    session = DraftSession.from_json(gen["session"])
    try:
        result = session.finalize(force=params.force)
    except DraftSessionError as exc:
        if session.status == "failed":
            ctx.store.update_generation(
                params.generation_id,
                status="failed",
                session=session.to_json(),
            )
        raise ToolError(exc.code, exc.message, details=exc.details) from exc

    pdf_path = ctx.store.write_generation_artifact(params.generation_id, "resume.pdf", result.pdf_bytes)
    md_path = ctx.store.write_generation_artifact(params.generation_id, "resume.md", result.markdown)
    png_paths, _ = _rasterize_pdf_to_pngs(ctx.store, params.generation_id, result.pdf_bytes)

    analysis = (session.latest or {}).get("draft", {}).get("job_analysis") or {}
    job_title = gen["job_title"] or analysis.get("job_title")
    company = gen["company"] or analysis.get("company")

    warnings = list(result.warnings) + list(session.finalized_warnings)
    ctx.store.update_generation(
        params.generation_id,
        status="completed",
        job_title=job_title,
        company=company,
        session=session.to_json(),
        resume_json=result.tailored_resume,
        pdf_path=str(pdf_path),
    )

    return {
        "status": "completed",
        "generation_id": params.generation_id,
        "pdf_path": str(pdf_path),
        "png_paths": [str(p) for p in png_paths],
        "markdown_path": str(md_path),
        "resume_json": result.tailored_resume,
        "page_count": result.page_count,
        "font_size": result.font_size,
        "fits_target": result.fits_target,
        "quality": result.quality,
        "warnings": warnings,
    }


def _resume_for_inspection(gen: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], float | None]:
    snapshot = gen["snapshot"]
    session = DraftSession.from_json(gen["session"])
    pinned = (session.attempts.get("_layout") or {}).get("pinned_font_size")

    if gen.get("resume_json") is not None:
        return snapshot, gen["resume_json"], pinned
    if session.latest and session.latest.get("tailored_resume") is not None:
        return snapshot, session.latest["tailored_resume"], session.latest.get("pinned_font_size") or pinned
    if session.client_draft is not None:
        tailored, _ = merge_draft(snapshot, session.client_draft)
        return snapshot, tailored, pinned
    raise ToolError("no_draft", "No draft has been submitted yet for this generation.")


def detect_orphans(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = GenerationIdParams.model_validate(raw_params)
    gen = _require_generation(ctx, params.generation_id)
    snapshot, resume, pinned = _resume_for_inspection(gen)
    manifest = snapshot.get("manifest") or {}
    template_id = snapshot.get("template_id") or gen["template_id"]
    profile = snapshot.get("profile") or {}
    section_order = snapshot.get("section_order")

    result = detect_resume_orphans(
        template_id=template_id,
        profile=profile,
        resume=resume,
        manifest=manifest,
        font_size=pinned,
        section_order=section_order,
    )
    if not result.get("success"):
        raise ToolError("orphan_detection_failed", result.get("error", "Orphan detection failed."))

    findings = result.get("orphans") or []
    orphans = [f for f in findings if f.get("fix_type") != "oversize"]
    oversize = [f for f in findings if f.get("fix_type") == "oversize"]
    return {
        "generation_id": params.generation_id,
        "orphans": orphans,
        "oversize": oversize,
        "font_size": result.get("font_size"),
        "page_count": result.get("page_count"),
        "fits_target": result.get("fits_target"),
        "has_horizontal_overflow": result.get("has_horizontal_overflow"),
        "actionable_instructions_for_ai": result.get("actionable_instructions_for_ai"),
    }


def render_preview(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = RenderPreviewParams.model_validate(raw_params)
    gen = _require_generation(ctx, params.generation_id)

    pdf_path_str = gen.get("pdf_path")
    pdf_path = Path(pdf_path_str) if pdf_path_str else None
    if gen["status"] == "completed" and pdf_path is not None and pdf_path.exists():
        pdf_bytes = pdf_path.read_bytes()
    else:
        snapshot, resume, pinned = _resume_for_inspection(gen)
        manifest = snapshot.get("manifest") or {}
        template_id = snapshot.get("template_id") or gen["template_id"]
        profile = snapshot.get("profile") or {}
        section_order = snapshot.get("section_order")

        if pinned is not None:
            doc = render_document_at(
                template_id=template_id,
                profile=profile,
                resume=resume,
                font_size=float(pinned),
                page_margin_mm=float(manifest.get("page_margin_mm", 15.0)),
                section_order=section_order,
            )
            pdf_bytes = doc.write_pdf()
        else:
            pdf_bytes, _ = fit_and_render_pdf(
                template_id=template_id,
                profile=profile,
                resume=resume,
                manifest=manifest,
                section_order=section_order,
            )
        filename = "resume.pdf" if gen["status"] == "completed" else "preview.pdf"
        pdf_path = ctx.store.write_generation_artifact(params.generation_id, filename, pdf_bytes)

    png_paths, page_count = _rasterize_pdf_to_pngs(
        ctx.store,
        params.generation_id,
        pdf_bytes,
        pages=params.pages,
    )
    return {
        "pdf_path": str(pdf_path),
        "png_paths": [str(p) for p in png_paths],
        "page_count": page_count,
    }


# ── History ───────────────────────────────────────────────────────────────────


def list_generations(ctx: ToolContext, **raw_params: Any) -> list[dict[str, Any]]:
    params = ListGenerationsParams.model_validate(raw_params)
    rows = ctx.store.list_generations(status=params.status, limit=params.limit)
    return [
        {
            "id": row["id"],
            "status": row["status"],
            "job_title": row["job_title"],
            "company": row["company"],
            "template_id": row["template_id"],
            "created_at": row["created_at"],
            "pdf_path": row["pdf_path"],
        }
        for row in rows
    ]


def get_generation(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = GetGenerationParams.model_validate(raw_params)
    gen = _require_generation(ctx, params.generation_id)
    session_data = gen.get("session") or {}
    snapshot = gen.get("snapshot") or {}

    record: dict[str, Any] = {
        "id": gen["id"],
        "cloud_id": gen["cloud_id"],
        "status": gen["status"],
        "template_id": gen["template_id"],
        "job_title": gen["job_title"],
        "company": gen["company"],
        "job_description": gen["job_description"],
        "creativity_mode": gen["creativity_mode"],
        "resume_json": gen["resume_json"],
        "pdf_path": gen["pdf_path"],
        "report": gen["report"],
        "client_model": gen["client_model"],
        "created_at": gen["created_at"],
        "updated_at": gen["updated_at"],
        "synced_at": gen["synced_at"],
        "draft_revision": session_data.get("draft_revision", 0),
        "submissions_used": session_data.get("submissions", 0),
        "submissions_left": max(0, max_submissions() - int(session_data.get("submissions", 0))),
    }
    if params.include_brief and snapshot:
        record["brief"] = render_brief(snapshot, generation_id=gen["id"])
    return record


# ── Cloud sync ────────────────────────────────────────────────────────────────


def _compute_profile_sync_state(
    *,
    local_rev: str,
    synced_rev: str | None,
    remote_rev: str | None,
) -> str:
    if remote_rev is None:
        return "unknown"
    if local_rev == remote_rev:
        return "in_sync"
    if synced_rev is None:
        if local_rev == EMPTY_PROFILE_REVISION:
            return "remote_ahead"
        if remote_rev == EMPTY_PROFILE_REVISION:
            return "local_ahead"
        return "diverged"
    if local_rev == synced_rev and remote_rev != synced_rev:
        return "remote_ahead"
    if remote_rev == synced_rev and local_rev != synced_rev:
        return "local_ahead"
    return "diverged"


def _find_local_generation_for_cloud(
    store: LocalStore,
    item: dict[str, Any],
) -> dict[str, Any] | None:
    existing = store.get_generation_by_cloud_id(item["id"])
    if existing is not None:
        return existing
    local_id = item.get("local_id")
    if local_id:
        return store.get_generation(local_id)
    return None


def sync_status(ctx: ToolContext) -> dict[str, Any]:
    stored = ctx.store.get_profile()
    unpushed = ctx.store.count_unpushed_generations()
    creds = load_credentials(ctx.home, env=ctx.env)
    if creds is None:
        return {
            "logged_in": False,
            "user": None,
            "profile": {
                "local_revision": stored.revision,
                "synced_revision": stored.synced_revision,
                "remote_revision": None,
                "state": "unknown",
            },
            "generations": {
                "unpushed": unpushed,
                "remote_new": None,
            },
        }

    client, _ = ctx.make_cloud_client(timeout=10.0)
    try:
        user_info = creds.user
        try:
            who = client.whoami()
            user_info = who.get("user") or user_info
            remote_profile = client.get_profile()
            remote_rev = remote_profile.get("revision")

            remote_new = 0
            cursor: str | None = None
            while True:
                page = client.list_generations(cursor=cursor, limit=100)
                for item in page.get("items") or []:
                    if _find_local_generation_for_cloud(ctx.store, item) is None:
                        remote_new += 1
                cursor = page.get("next_cursor")
                if not cursor:
                    break

            state = _compute_profile_sync_state(
                local_rev=stored.revision,
                synced_rev=stored.synced_revision,
                remote_rev=remote_rev,
            )
            return {
                "logged_in": True,
                "user": user_info,
                "profile": {
                    "local_revision": stored.revision,
                    "synced_revision": stored.synced_revision,
                    "remote_revision": remote_rev,
                    "state": state,
                },
                "generations": {
                    "unpushed": unpushed,
                    "remote_new": remote_new,
                },
            }
        except CloudError as exc:
            if exc.code in ("http_401", "invalid_token"):
                raise ToolError("auth_expired", "Cloud session expired or revoked. Run `resumer login`.") from exc
            return {
                "logged_in": True,
                "user": user_info,
                "error": exc.code,
                "profile": {
                    "local_revision": stored.revision,
                    "synced_revision": stored.synced_revision,
                    "remote_revision": None,
                    "state": "unknown",
                },
                "generations": {
                    "unpushed": unpushed,
                    "remote_new": None,
                },
            }
    finally:
        client.close()


def sync_push(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = SyncActionParams.model_validate(raw_params)
    client, _ = ctx.make_cloud_client()
    profile_res: dict[str, Any] | None = None
    pushed_count = 0
    now = datetime.now(timezone.utc).isoformat()

    try:
        if params.what in ("all", "profile"):
            stored = ctx.store.get_profile()
            try:
                resp = client.put_profile(
                    stored.document.model_dump(mode="json"),
                    base_revision=stored.synced_revision,
                    force=params.force,
                )
            except CloudError as exc:
                if exc.code == "revision_conflict":
                    raise ToolError(
                        "revision_conflict",
                        "Cloud profile changed since last sync. Pull first or pass force=True.",
                        details=exc.detail,
                    ) from exc
                raise ToolError(exc.code, str(exc), details=exc.detail) from exc

            returned_doc = ProfileDocument.model_validate(resp["document"])
            returned_rev = resp["revision"]
            ctx.store.save_profile(
                returned_doc,
                synced_revision=returned_rev,
                updated_at=resp.get("updated_at"),
            )
            profile_res = {
                "revision": returned_rev,
                "stats": resp.get("stats") or {},
            }

        if params.what in ("all", "generations"):
            for gen in ctx.store.list_unpushed_generations():
                payload = {
                    "local_id": gen["id"],
                    "template_id": gen["template_id"],
                    "job_title": gen["job_title"],
                    "company": gen["company"],
                    "job_description": gen["job_description"],
                    "creativity_mode": gen["creativity_mode"],
                    "resume_json": gen["resume_json"],
                    "client_model": gen["client_model"],
                    "created_at": gen["created_at"],
                }
                try:
                    resp = client.push_generation(payload)
                except CloudError as exc:
                    raise ToolError(exc.code, str(exc), details=exc.detail) from exc
                ctx.store.update_generation(
                    gen["id"],
                    cloud_id=resp["id"],
                    synced_at=now,
                )
                if resp.get("created", True):
                    pushed_count += 1

        ctx.store.set_kv("last_sync", now)
    finally:
        client.close()

    return {
        "profile": profile_res,
        "generations": {"pushed": pushed_count},
    }


def sync_pull(ctx: ToolContext, **raw_params: Any) -> dict[str, Any]:
    params = SyncActionParams.model_validate(raw_params)
    client, _ = ctx.make_cloud_client()
    profile_res: dict[str, Any] | None = None
    pulled_count = 0
    now = datetime.now(timezone.utc).isoformat()

    try:
        if params.what in ("all", "profile"):
            stored = ctx.store.get_profile()
            try:
                resp = client.get_profile()
            except CloudError as exc:
                raise ToolError(exc.code, str(exc), details=exc.detail) from exc

            remote_rev = resp["revision"]
            has_local_changes = (
                stored.revision != stored.synced_revision
                and stored.revision != EMPTY_PROFILE_REVISION
                and stored.revision != remote_rev
            )
            if has_local_changes and not params.force:
                raise ToolError(
                    "revision_conflict",
                    "Local profile has unpushed changes. Push first or pass force=True.",
                    details={
                        "local_revision": stored.revision,
                        "synced_revision": stored.synced_revision,
                        "remote_revision": remote_rev,
                    },
                )
            remote_doc = ProfileDocument.model_validate(resp["document"])
            saved = ctx.store.save_profile(
                remote_doc,
                synced_revision=remote_rev,
                updated_at=resp.get("updated_at"),
            )
            profile_res = {
                "revision": saved.revision,
                "updated_at": saved.updated_at,
            }

        if params.what in ("all", "generations"):
            cursor: str | None = None
            while True:
                try:
                    page = client.list_generations(cursor=cursor, limit=100)
                except CloudError as exc:
                    raise ToolError(exc.code, str(exc), details=exc.detail) from exc
                for item in page.get("items") or []:
                    existing = _find_local_generation_for_cloud(ctx.store, item)
                    if existing is not None:
                        if existing.get("cloud_id") is None:
                            ctx.store.update_generation(
                                existing["id"],
                                cloud_id=item["id"],
                                synced_at=item.get("updated_at") or now,
                            )
                        continue

                    gid = item.get("local_id") or item["id"]
                    if ctx.store.get_generation(gid) is not None:
                        gid = str(uuid.uuid4())

                    pdf_local_path: str | None = None
                    if item.get("pdf_path"):
                        try:
                            pdf_bytes = client.download(item["pdf_path"])
                            saved_pdf = ctx.store.write_generation_artifact(gid, "resume.pdf", pdf_bytes)
                            pdf_local_path = str(saved_pdf)
                        except CloudError:
                            pdf_local_path = None

                    ctx.store.create_generation(
                        generation_id=gid,
                        cloud_id=item["id"],
                        status="completed",
                        template_id=item["template_id"],
                        job_title=item.get("job_title"),
                        company=item.get("company"),
                        job_description=item["job_description"],
                        creativity_mode=item.get("creativity_mode") or "proper",
                        snapshot={},
                        session={"status": "completed", "snapshot": {}},
                        resume_json=item.get("resume_json"),
                        pdf_path=pdf_local_path,
                        created_at=item.get("created_at"),
                        updated_at=item.get("updated_at"),
                        synced_at=item.get("updated_at") or now,
                    )
                    pulled_count += 1

                cursor = page.get("next_cursor")
                if not cursor:
                    break

        ctx.store.set_kv("last_sync", now)
    finally:
        client.close()

    return {
        "profile": profile_res,
        "generations": {"pulled": pulled_count},
    }


def doctor(ctx: ToolContext) -> dict[str, Any]:
    return run_checks(store=ctx.store, home=ctx.home, env=ctx.env)


# ── Registry dispatch ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ToolSpec:
    name: str
    fn: Callable[..., Any]
    params_model: type[BaseModel]
    description: str


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec("profile_get", profile_get, EmptyParams, "Return the local canonical ProfileDocument and revision."),
    ToolSpec("profile_update", profile_update, ProfileUpdateParams, "Update contact fields (merged per field), summary, or skills."),
    ToolSpec("add_experience", add_experience, AddExperienceParams, "Add a work experience entry to the local profile."),
    ToolSpec("update_experience", update_experience, UpdateExperienceParams, "Update an existing work experience entry by id."),
    ToolSpec("delete_experience", delete_experience, DeleteByIdParams, "Delete a work experience entry by id."),
    ToolSpec("add_project", add_project, AddProjectParams, "Add a project entry to the local profile."),
    ToolSpec("update_project", update_project, UpdateProjectParams, "Update an existing project entry by id."),
    ToolSpec("delete_project", delete_project, DeleteByIdParams, "Delete a project entry by id."),
    ToolSpec("add_education", add_education, AddEducationParams, "Add an education entry to the local profile."),
    ToolSpec("update_education", update_education, UpdateEducationParams, "Update an existing education entry by id."),
    ToolSpec("delete_education", delete_education, DeleteByIdParams, "Delete an education entry by id."),
    ToolSpec("add_extracurricular", add_extracurricular, AddExtracurricularParams, "Add an extracurricular entry to the local profile."),
    ToolSpec("update_extracurricular", update_extracurricular, UpdateExtracurricularParams, "Update an existing extracurricular entry by id."),
    ToolSpec("delete_extracurricular", delete_extracurricular, DeleteByIdParams, "Delete an extracurricular entry by id."),
    ToolSpec("import_pdf", import_pdf, ImportPdfParams, "Extract raw text and detected contact/headings from a PDF résumé."),
    ToolSpec("list_templates", list_templates, EmptyParams, "List available résumé templates and allowed content splits."),
    ToolSpec("start_brief", start_brief, StartBriefParams, "Build a tailoring brief and start a local draft session."),
    ToolSpec("evaluate_draft", evaluate_draft, EvaluateDraftParams, "Validate, render, and measure a full client-draft JSON."),
    ToolSpec("apply_revisions", apply_revisions, ApplyRevisionsParams, "Apply targeted revision patches to an active draft and re-evaluate."),
    ToolSpec("finalize_resume", finalize_resume, FinalizeResumeParams, "Verify layout and compile final PDF, PNG pages, and markdown."),
    ToolSpec("detect_orphans", detect_orphans, GenerationIdParams, "Detect orphan/oversize bullets on the current draft or final résumé."),
    ToolSpec("render_preview", render_preview, RenderPreviewParams, "Render PDF and PNG previews for a generation."),
    ToolSpec("list_generations", list_generations, ListGenerationsParams, "List local résumé generations."),
    ToolSpec("get_generation", get_generation, GetGenerationParams, "Get full details (and optional brief) for a generation."),
    ToolSpec("sync_status", sync_status, EmptyParams, "Check cloud authentication and local/remote sync state."),
    ToolSpec("sync_push", sync_push, SyncActionParams, "Push local profile and completed generations to Resumer Cloud."),
    ToolSpec("sync_pull", sync_pull, SyncActionParams, "Pull profile and completed generations from Resumer Cloud."),
    ToolSpec("doctor", doctor, EmptyParams, "Run environment, WeasyPrint, font, store, profile, and cloud checks."),
)

TOOLS_BY_NAME: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


def call_tool(ctx: ToolContext, name: str, params: Mapping[str, Any] | None = None) -> Any:
    """Validate `params` and invoke the named registry tool."""
    spec = TOOLS_BY_NAME.get(name)
    if spec is None:
        raise ToolError("unknown_tool", f"Unknown tool '{name}'.")
    raw = dict(params or {})
    if spec.params_model is EmptyParams:
        if raw:
            try:
                EmptyParams.model_validate(raw)
            except ValidationError as exc:
                raise ToolError("validation_error", "Invalid tool parameters.", details=exc.errors()) from exc
        return spec.fn(ctx)
    try:
        validated = spec.params_model.model_validate(raw)
    except ValidationError as exc:
        raise ToolError("validation_error", f"Invalid parameters for {name}.", details=exc.errors()) from exc
    return spec.fn(ctx, **validated.model_dump(exclude_unset=True))
