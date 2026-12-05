import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import logging
import re
import time
import uuid

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, status, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.files import get_client_pdf_settings
from src.core.auth import get_current_user
from src.core.config import settings
from src.core.analytics import capture_generation
from src.core.database import get_db
from src.core.executor import trigger_pipeline
from src.core.file_links import format_resume_filename, resolve_resume_username
from src.core.notify import send_completion_email
from src.core.storage import StorageService
from src.models.generation import Generation, UserRateLimit, GenerationLog, UserCreditOverride
from src.models.user import User
from src.services.account_deletion import delete_generation_artifacts
from src.schemas.generation import (
    GenerationCreate,
    GenerationListItem,
    GenerationListPage,
    GenerationOut,
    GenerationSummary,
)
from src.schemas.template import DEFAULT_SECTION_ORDER
from src.services.content_split import resolve_default_split, resolve_default_mode, is_valid_mode
from resumer_core.render import safe_url_fetcher
from src.services.template_layout import get_generation_section_order, resolve_section_order
from src.schemas.generation import (
    EditorManifest,
    EditorPayload,
    EditorProfileOut,
    EditorSaveRequest,
    EditorSaveResponse,
    OrphanDetectionRequest,
    OrphanDetectionResponse,
    RenderHtmlRequest,
    RenderHtmlResponse,
    RenderPdfPreviewResponse,
    ReplaceProjectRequest,
    ReplaceProjectResponse,
)
from resumer_core.templates import TemplateRegistryService

router = APIRouter(prefix="/generate", tags=["generation"])

STUCK_TIMEOUT_MINUTES = 15
CLIENT_DRAFT_CLAIM_TTL = timedelta(minutes=5)


# ── Helpers ───────────────────────────────────────────────────────────────────


async def _user_email(db: AsyncSession, user_id) -> str | None:
    res = await db.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    return u.email if u else None


def is_quota_exempt(user: User) -> bool:
    return "*" in settings.admin_emails or user.email in settings.admin_emails


async def generation_caps(user: User, db: AsyncSession) -> tuple[int, int]:
    if is_quota_exempt(user):
        return 0, 0
    override = await db.get(UserCreditOverride, user.id)
    daily = override.daily_cap if override else None
    monthly = override.monthly_cap if override else None
    return (
        settings.DEFAULT_DAILY_CAP if daily is None else daily,
        settings.DEFAULT_MONTHLY_CAP if monthly is None else monthly,
    )


async def daily_generation_quota(user: User, db: AsyncSession, limit: int) -> dict:
    bucket = await db.get(UserRateLimit, user.id, populate_existing=True)
    reset = bucket.reset_at if bucket else None
    if reset and reset.tzinfo is None:
        reset = reset.replace(tzinfo=timezone.utc)
    active = reset is not None and reset > datetime.now(timezone.utc)
    used = bucket.request_count if active else 0
    return {
        "limit": limit or None,
        "used": used,
        "remaining": max(0, limit - used) if limit else None,
        "resets_at": reset.isoformat() if active else None,
    }


def client_terminal_metadata(metadata: dict) -> dict:
    snapshot = metadata.get("client_brief") or {}
    return {
        "_analytics": metadata.get("_analytics"),
        "inference_source": "client",
        "client_submissions": metadata.get("client_submissions", 0),
        "client_draft_revision": metadata.get("client_draft_revision", 0),
        "quality": {"requirements": snapshot.get("requirements", {})},
    }


async def reap_abandoned_drafts(db: AsyncSession) -> None:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    claim_at = Generation.render_metadata["client_claim"]["at"].as_string()
    conditions = (
        Generation.status == "drafting",
        Generation.inference_source == "client",
        Generation.updated_at < cutoff,
        or_(claim_at.is_(None), claim_at <= (now - CLIENT_DRAFT_CLAIM_TTL).isoformat()),
    )
    drafts = (await db.scalars(select(Generation).where(*conditions))).all()
    abandoned = []
    for draft in drafts:
        statement = (
            update(Generation)
            .where(*conditions, Generation.id == draft.id, Generation.updated_at == draft.updated_at)
            .values(
                status="failed",
                completed_at=now,
                error_message="Draft abandoned before submission.",
                render_metadata=client_terminal_metadata(draft.render_metadata or {}),
            )
            .returning(Generation)
            .execution_options(synchronize_session=False, populate_existing=True)
        )
        changed = await db.scalar(statement)
        if changed is not None:
            abandoned.append(changed)
    for draft in abandoned:
        await delete_generation_artifacts(db, draft)
    if drafts:
        await db.commit()
    for draft in abandoned:
        capture_generation(draft, "abandoned")


async def check_rate_limit(user: User, db: AsyncSession) -> None:
    """Atomic upsert-and-increment. Row-level lock prevents the TOCTOU race
    where two concurrent requests both read the same count and bypass the cap."""
    if is_quota_exempt(user):
        return

    now = datetime.now(timezone.utc)
    reset_at = now + timedelta(hours=24)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    daily_cap, monthly_cap = await generation_caps(user, db)

    monthly_result = await db.execute(
        select(func.count(Generation.id)).where(
            Generation.user_id == user.id,
            Generation.inference_source == "server",
            Generation.created_at >= month_start,
        )
    )
    monthly_count = monthly_result.scalar() or 0
    if monthly_cap and monthly_count >= monthly_cap:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Monthly cap reached: {monthly_cap} generations per month.",
        )

    stmt = (
        pg_insert(UserRateLimit)
        .values(user_id=user.id, request_count=1, reset_at=reset_at)
        .on_conflict_do_update(
            index_elements=[UserRateLimit.user_id],
            set_={
                "request_count": case(
                    (UserRateLimit.reset_at <= now, 1),
                    else_=UserRateLimit.request_count + 1,
                ),
                "reset_at": case(
                    (UserRateLimit.reset_at <= now, reset_at),
                    else_=UserRateLimit.reset_at,
                ),
            },
            # At the cap, leave the row alone so a rejected attempt does not use up a build.
            where=or_(UserRateLimit.reset_at <= now, UserRateLimit.request_count < daily_cap) if daily_cap else None,
        )
        .returning(UserRateLimit.request_count, UserRateLimit.reset_at)
    )
    row = (await db.execute(stmt)).one_or_none()
    await db.commit()

    if row is None:
        reset = (
            await db.execute(select(UserRateLimit.reset_at).where(UserRateLimit.user_id == user.id))
        ).scalar_one()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit: {daily_cap} generations per day. Resets at {reset.isoformat()}",
        )


async def reap_stuck_generations(db: AsyncSession) -> None:
    """Mark in_progress runs older than the timeout as failed + notify.
    Covers Job executions that died (OOM, preemption) without reaching a
    terminal status. Runs lazily on each POST /generate — zero infra."""
    await reap_abandoned_drafts(db)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=STUCK_TIMEOUT_MINUTES)
    result = await db.execute(
        select(Generation).where(
            Generation.status == "in_progress",
            Generation.inference_source == "server",
            Generation.updated_at < cutoff,
        )
    )
    stuck = result.scalars().all()
    for gen in stuck:
        gen.status = "failed"
        gen.completed_at = datetime.now(timezone.utc)
        gen.error_message = "Pipeline interrupted (job did not complete within timeout)"
    if stuck:
        await db.commit()
        for gen in stuck:
            capture_generation(gen, "failed")
            # Best-effort notification; non-fatal.
            email = await _user_email(db, gen.user_id)
            send_completion_email(email, gen)


# ── Generation CRUD ───────────────────────────────────────────────────────────


@router.post("", response_model=GenerationOut)
async def start_generation(
    data: GenerationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await reap_stuck_generations(db)

    # ── Validate template exists and resolve content split ─────────────────────
    manifest = TemplateRegistryService.get_template_manifest(data.template_id)
    if not manifest:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Template '{data.template_id}' not found.",
        )

    if data.content_split is not None:
        # Check requested split exists in manifest's allowed list.
        allowed = [
            (s.projects, s.experience) for s in manifest.allowed_content_splits
        ]
        req = (data.content_split.projects, data.content_split.experience)
        if req not in allowed:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Invalid content_split {req} for template '{data.template_id}'. "
                    f"Allowed splits (projects, experience): {allowed}"
                ),
            )
        resolved_split = {"projects": data.content_split.projects, "experience": data.content_split.experience}
    else:
        d = resolve_default_split(current_user, manifest)
        resolved_split = {"projects": d.projects, "experience": d.experience}

    # ── Validate the same profile and content rules as readiness ──────────────
    from src.models.profile import Profile, UserExperience, UserProject
    from src.services.readiness import assess_profile, select_viable_split, split_availability

    profile = (await db.execute(select(Profile).where(Profile.user_id == current_user.id))).scalar_one_or_none()
    exp_rows = (
        await db.execute(select(UserExperience).where(UserExperience.user_id == current_user.id))
    ).scalars().all()
    proj_rows = (
        await db.execute(select(UserProject).where(UserProject.user_id == current_user.id))
    ).scalars().all()

    assessment = assess_profile(current_user, profile, proj_rows, exp_rows)
    if not assessment.is_profile_ready:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=[gap.message for gap in assessment.blocking_gaps])

    exp_count = assessment.usable_experience_count
    proj_count = assessment.usable_project_count
    if data.content_split is None:
        available = split_availability(manifest, proj_count, exp_count)
        chosen = select_viable_split(available, d)
        if chosen:
            resolved_split = {"projects": chosen.projects, "experience": chosen.experience}

    if exp_count < resolved_split["experience"] or proj_count < resolved_split["projects"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Insufficient usable profile entries. You selected {resolved_split['experience']} experiences "
                f"and {resolved_split['projects']} projects, but you only have {exp_count} usable experiences "
                f"and {proj_count} usable projects in your profile."
            ),
        )

    # ── Resolve creativity mode: explicit per-run choice wins, else user default ──
    if data.creativity_mode is not None and not is_valid_mode(data.creativity_mode):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid creativity_mode '{data.creativity_mode}'. Allowed: proper, larp, super_larp.",
        )
    # Per-run override only; the stored default changes via /profile/defaults.
    resolved_mode = data.creativity_mode or resolve_default_mode(current_user)

    resolved_order = resolve_section_order(
        explicit_order=data.section_order,
        user=current_user,
        template_id=data.template_id,
        manifest=manifest,
    )

    # Charge a build only once the request is known to be valid. Charging first meant a
    # user whose profile was not ready burned the daily cap on rejected clicks.
    await check_rate_limit(current_user, db)

    if data.content_split is not None:
        current_user.preferred_projects = data.content_split.projects
        current_user.preferred_experience = data.content_split.experience

    gen = Generation(
        user_id=current_user.id,
        template_id=data.template_id,
        job_description=data.job_description,
        job_title=data.job_title,
        company=data.company,
        keywords=data.keywords,
        instructions=data.instructions,
        model_used=data.model_used,
        status="pending",
        content_split=resolved_split,
        section_order=resolved_order,
        send_email=data.send_email,
        creativity_mode=resolved_mode,
        render_metadata={"_analytics": data.analytics_context.model_dump() if data.analytics_context else None},
    )
    db.add(gen)
    await db.commit()
    await db.refresh(gen)

    # Trigger the pipeline (in-process asyncio task on EC2). If the trigger
    # itself fails, surface a 502 and mark the run failed so it isn't stuck pending.
    capture_generation(gen, "accepted")
    try:
        await trigger_pipeline(str(gen.id))
    except Exception as e:
        gen.status = "failed"
        gen.completed_at = datetime.now(timezone.utc)
        gen.error_message = f"Failed to start pipeline: {e}"
        await db.commit()
        await db.refresh(gen)
        capture_generation(gen, "failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to start pipeline: {e}",
        )
    return gen


def _editor_revision_col():
    """`render_metadata->>'editor_revision'` as an int, selected on its own so
    the (large) JSONB blob never leaves the database."""
    return func.coalesce(Generation.render_metadata["editor_revision"].as_integer(), 0)


@router.get("", response_model=list[GenerationOut])
async def list_generations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Legacy full list, kept byte-compatible for older clients.

    Deprecated: the web app uses GET /generate/list (paginated, lightweight) and
    GET /generate/summary. This still returns every row with the full
    GenerationOut shape, but no longer loads columns the schema doesn't expose
    (guest_input_snapshot, keywords, instructions, ...) and reads only
    editor_revision out of render_metadata.
    """
    result = await db.execute(
        select(
            Generation.id,
            Generation.user_id,
            Generation.template_id,
            Generation.job_title,
            Generation.company,
            Generation.status,
            Generation.model_used,
            Generation.job_description,
            Generation.created_at,
            Generation.completed_at,
            Generation.thumb_storage_key,
            Generation.content_split,
            Generation.send_email,
            Generation.creativity_mode,
            Generation.section_order,
            _editor_revision_col().label("editor_revision"),
        )
        .where(Generation.user_id == current_user.id)
        .order_by(Generation.created_at.desc(), Generation.id.desc())
    )
    out: list[GenerationOut] = []
    for row in result.mappings():
        data = dict(row)
        revision = data.pop("editor_revision")
        out.append(GenerationOut(**data, render_metadata={"editor_revision": revision}))
    return out


LIST_DEFAULT_LIMIT = 30
LIST_MAX_LIMIT = 100


def _encode_cursor(created_at: datetime, gen_id: uuid.UUID) -> str:
    raw = f"{created_at.isoformat()}|{gen_id}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        ts, _, raw_id = base64.urlsafe_b64decode(padded.encode()).decode().partition("|")
        return datetime.fromisoformat(ts), uuid.UUID(raw_id)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid cursor")


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/list", response_model=GenerationListPage)
async def list_generations_page(
    limit: int = Query(LIST_DEFAULT_LIMIT, ge=1, le=LIST_MAX_LIMIT),
    cursor: str | None = Query(None, max_length=200),
    q: str | None = Query(None, max_length=200, description="Case-insensitive substring of company or job title"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Lightweight, keyset-paginated history (newest first, ties broken by id)."""
    base = [Generation.user_id == current_user.id]
    unfiltered_total = (
        await db.execute(select(func.count()).select_from(Generation).where(*base))
    ).scalar_one()

    filters = list(base)
    term = (q or "").strip()
    if term:
        pattern = f"%{_like_escape(term)}%"
        filters.append(
            or_(
                Generation.company.ilike(pattern, escape="\\"),
                Generation.job_title.ilike(pattern, escape="\\"),
            )
        )
        total = (
            await db.execute(select(func.count()).select_from(Generation).where(*filters))
        ).scalar_one()
    else:
        total = unfiltered_total

    page_filters = list(filters)
    if cursor:
        c_ts, c_id = _decode_cursor(cursor)
        page_filters.append(
            or_(
                Generation.created_at < c_ts,
                and_(Generation.created_at == c_ts, Generation.id < c_id),
            )
        )

    result = await db.execute(
        select(
            Generation.id,
            Generation.template_id,
            Generation.job_title,
            Generation.company,
            Generation.status,
            Generation.created_at,
            Generation.thumb_storage_key,
            _editor_revision_col().label("pdf_version"),
        )
        .where(*page_filters)
        .order_by(Generation.created_at.desc(), Generation.id.desc())
        .limit(limit + 1)
    )
    rows = result.mappings().all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [GenerationListItem(**row) for row in rows]
    next_cursor = _encode_cursor(items[-1].created_at, items[-1].id) if has_more and items else None
    return GenerationListPage(
        items=items, next_cursor=next_cursor, total=total, unfiltered_total=unfiltered_total
    )


class GenerationQuotaSummary(GenerationSummary):
    daily_cap: int | None
    monthly_cap: int | None
    resets_at: str | None


@router.get("/summary", response_model=GenerationQuotaSummary)
async def generation_summary(
    month_start: datetime | None = Query(
        None, description="Start of the caller's current month (ISO 8601); defaults to the UTC month start"
    ),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Aggregates only (count/max); never loads generation rows' content."""
    now = datetime.now(timezone.utc)
    if month_start is None:
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif month_start.tzinfo is None:
        month_start = month_start.replace(tzinfo=timezone.utc)

    agg = (
        await db.execute(
            select(
                func.count(Generation.id),
                func.count(Generation.id).filter(
                    Generation.inference_source == "server", Generation.created_at >= month_start
                ),
                func.count(Generation.id).filter(
                    or_(
                        and_(Generation.inference_source == "server", Generation.status != "failed"),
                        and_(Generation.inference_source == "client", Generation.status == "completed"),
                    )
                ),
            ).where(Generation.user_id == current_user.id)
        )
    ).one()
    latest = (
        await db.execute(
            select(Generation.created_at, Generation.company, Generation.job_title)
            .where(Generation.user_id == current_user.id)
            .order_by(Generation.created_at.desc(), Generation.id.desc())
            .limit(1)
        )
    ).first()
    daily_cap, monthly_cap = await generation_caps(current_user, db)
    quota = await daily_generation_quota(current_user, db, daily_cap)
    return GenerationQuotaSummary(
        total=agg[0],
        usable_total=agg[2],
        used_today=quota["used"],
        this_month=agg[1],
        daily_cap=quota["limit"],
        monthly_cap=monthly_cap or None,
        resets_at=quota["resets_at"],
        latest_created_at=latest.created_at if latest else None,
        latest_company=latest.company if latest else None,
        latest_job_title=latest.job_title if latest else None,
    )


@router.get("/{gen_id}", response_model=GenerationOut)
async def get_generation(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    return gen


@router.get("/{gen_id}/logs")
async def get_logs(
    gen_id: str,
    since: int = 0,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Cursor-based log poll for the History progress bar. Returns logs with
    id > `since` plus the current status so the client can detect terminal."""
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")

    log_result = await db.execute(
        select(GenerationLog)
        .where(GenerationLog.generation_id == gen.id, GenerationLog.id > since)
        .order_by(GenerationLog.id)
    )
    logs = [
        {
            "id": l.id,
            "node": l.node_name,
            "message": l.message,
            "level": l.level,
            "timestamp": l.timestamp.isoformat() if l.timestamp else None,
        }
        for l in log_result.scalars().all()
    ]
    return {"logs": logs, "status": gen.status}


@router.get("/{gen_id}/preview")
async def preview_generation(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Fetch generation and verify ownership
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")

    if gen.status != "completed":
        raise HTTPException(status_code=400, detail="Generation is not completed yet.")

    # Try fetching from storage if configured and file actually exists
    storage = StorageService()
    if storage.enabled and gen.pdf_storage_key and storage.file_exists(gen.pdf_storage_key):
        presigned_url = storage.get_presigned_url(gen.pdf_storage_key)
        if presigned_url:
            return RedirectResponse(presigned_url)

    # Fallback: Render PDF on the fly
    metadata = gen.render_metadata or {}
    tailored_resume = metadata.get("tailored_resume")
    font_size = metadata.get("font_size")

    if not tailored_resume:
        raise HTTPException(status_code=404, detail="Resume data missing from generation record.")

    from src.models.profile import Profile
    if gen.inference_source == "client":
        profile_data, font_size = get_client_pdf_settings(metadata)
    elif gen.is_guest and gen.guest_input_snapshot:
        profile_data = gen.guest_input_snapshot.get("profile") or {}
    else:
        profile_data = metadata.get("profile")
        if not profile_data:
            profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
            profile = profile_res.scalar_one_or_none()
            if not profile:
                raise HTTPException(status_code=404, detail="Profile not found")
            profile_data = {
                "full_name": profile.full_name,
                "email": profile.email,
                "phone": profile.phone,
                "location": profile.location,
                "linkedin_url": profile.linkedin_url,
                "github_url": profile.github_url,
                "portfolio_url": profile.portfolio_url,
                "subtitle": profile.subtitle,
            }

    template_manifest = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not template_manifest:
        raise HTTPException(status_code=500, detail="Template files missing.")

    font_base_url = str(settings.TEMPLATES_DIR / gen.template_id)
    html_rendered = TemplateRegistryService.render_template(
        gen.template_id,
        {
            "profile": profile_data,
            "resume": tailored_resume,
            "font_size": font_size or template_manifest.max_font_size,
            "page_margin_mm": template_manifest.page_margin_mm,
            "section_order": get_generation_section_order(
                gen.section_order, gen.template_id
            ),
        },
    )
    if not html_rendered:
        raise HTTPException(status_code=500, detail="Template rendering failed.")

    try:
        from weasyprint import HTML
    except (OSError, ImportError) as e:
        raise HTTPException(
            status_code=500,
            detail=f"PDF rendering is not configured on this host (missing Pango/Cairo system libraries): {e}"
        )

    pdf_bytes = HTML(string=html_rendered, base_url=font_base_url, url_fetcher=safe_url_fetcher).write_pdf()
    return Response(content=pdf_bytes, media_type="application/pdf")


@router.get("/{gen_id}/html", response_class=HTMLResponse)
async def get_generation_html(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Render the full HTML resume with fonts and icons for iframe preview."""
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")

    if gen.status != "completed":
        raise HTTPException(status_code=400, detail="Generation is not completed yet.")

    metadata = gen.render_metadata or {}
    tailored_resume = metadata.get("tailored_resume")
    font_size = metadata.get("font_size")

    if not tailored_resume:
        intermediates = metadata.get("intermediate_resumes") or []
        if intermediates and isinstance(intermediates, list):
            tailored_resume = intermediates[-1].get("tailored_resume")

    if not tailored_resume:
        # Fall back to storage PDF redirect if raw resume JSON is not stored
        storage = StorageService()
        if storage.enabled and gen.pdf_storage_key and storage.file_exists(gen.pdf_storage_key):
            presigned_url = storage.get_presigned_url(gen.pdf_storage_key)
            if presigned_url:
                return RedirectResponse(presigned_url)
        raise HTTPException(status_code=404, detail="Resume data missing from generation record.")
    from src.models.profile import Profile
    if gen.is_guest and gen.guest_input_snapshot:
        profile_data = gen.guest_input_snapshot.get("profile") or {}
    else:
        profile_data = metadata.get("profile")
        if not profile_data:
            profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
            profile = profile_res.scalar_one_or_none()
            if profile:
                profile_data = {
                    "full_name": profile.full_name,
                    "email": profile.email,
                    "phone": profile.phone,
                    "location": profile.location,
                    "linkedin_url": profile.linkedin_url,
                    "github_url": profile.github_url,
                    "portfolio_url": profile.portfolio_url,
                    "subtitle": profile.subtitle,
                }
            else:
                profile_data = {}

    manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not manifest_obj:
        raise HTTPException(status_code=500, detail="Template manifest missing.")

    from resumer_core.render import render_resume_html

    html = render_resume_html(
        template_id=gen.template_id,
        profile=profile_data,
        resume=tailored_resume,
        font_size=font_size or manifest_obj.max_font_size,
        page_margin_mm=manifest_obj.page_margin_mm,
        section_order=get_generation_section_order(
            gen.section_order, gen.template_id
        ),
    )
    if html is None:
        raise HTTPException(status_code=500, detail="Template rendering failed.")

    # Rewrite relative asset URLs so fonts/icons load in the browser iframe.
    asset_base = f"/api/backend/templates/{gen.template_id}/assets"
    html = re.sub(
        r"""url\(['"]?(fonts/[^'")\s]+)['"]?\)""",
        lambda m: f"url('{asset_base}/{m.group(1)}')",
        html,
    )
    html = re.sub(
        r"""src=["'](?:personal-classic/)?(icons/[^"']+)["']""",
        lambda m: f'src="{asset_base}/{m.group(1)}"',
        html,
    )

    return HTMLResponse(content=html)


@router.get("/{gen_id}/pdf-pages")
async def get_generation_pdf_pages(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return high-resolution A4 page images for the generation's PDF."""
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")

    if gen.status != "completed":
        raise HTTPException(status_code=400, detail="Generation is not completed yet.")

    pdf_bytes = None

    # 1. Try reading PDF from storage if exists
    storage = StorageService()
    if storage.enabled and gen.pdf_storage_key and storage.file_exists(gen.pdf_storage_key):
        try:
            pdf_bytes = storage.download_bytes(gen.pdf_storage_key)
        except Exception:
            pdf_bytes = None

    # 2. If not in storage or storage disabled, render PDF on the fly
    if not pdf_bytes:
        metadata = gen.render_metadata or {}
        tailored_resume = metadata.get("tailored_resume")
        font_size = metadata.get("font_size")

        if not tailored_resume:
            intermediates = metadata.get("intermediate_resumes") or []
            if intermediates and isinstance(intermediates, list):
                tailored_resume = intermediates[-1].get("tailored_resume")

        if not tailored_resume:
            raise HTTPException(status_code=404, detail="Resume data missing from generation record.")

        from src.models.profile import Profile
        if gen.inference_source == "client":
            profile_data, font_size = get_client_pdf_settings(metadata)
        elif gen.is_guest and gen.guest_input_snapshot:
            profile_data = gen.guest_input_snapshot.get("profile") or {}
        else:
            profile_data = metadata.get("profile")
            if not profile_data:
                profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
                profile = profile_res.scalar_one_or_none()
                if profile:
                    profile_data = {
                        "full_name": profile.full_name,
                        "email": profile.email,
                        "phone": profile.phone,
                        "location": profile.location,
                        "linkedin_url": profile.linkedin_url,
                        "github_url": profile.github_url,
                        "portfolio_url": profile.portfolio_url,
                        "subtitle": profile.subtitle,
                    }
                else:
                    profile_data = {}

        manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
        if not manifest_obj:
            raise HTTPException(status_code=500, detail="Template manifest missing.")

        from resumer_core.render import fit_and_render_pdf, render_resume_pdf

        section_order = get_generation_section_order(gen.section_order, gen.template_id)
        try:
            if gen.inference_source == "client":
                pdf_bytes, _ = render_resume_pdf(
                    template_id=gen.template_id,
                    profile=profile_data,
                    resume=tailored_resume,
                    font_size=font_size,
                    page_margin_mm=manifest_obj.page_margin_mm,
                    section_order=section_order,
                )
            else:
                pdf_bytes, _ = fit_and_render_pdf(
                    template_id=gen.template_id,
                    profile=profile_data,
                    resume=tailored_resume,
                    manifest=manifest_obj.model_dump(),
                    section_order=section_order,
                )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"PDF rendering failed: {e}")

    from resumer_core.pdfium import render_page_images

    try:
        page_images = render_page_images(pdf_bytes, scale=1.5, quality=85)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF page rasterization failed: {e}")

    return {
        "page_images": page_images,
        "page_count": len(page_images),
    }


@router.get("/{gen_id}/thumb")
async def thumb_generation(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    if not gen.thumb_storage_key:
        raise HTTPException(status_code=404, detail="Thumbnail not available")

    storage = StorageService()
    presigned_url = storage.get_presigned_url(gen.thumb_storage_key)
    if not presigned_url:
        raise HTTPException(status_code=404, detail="Thumbnail not available")
    return RedirectResponse(presigned_url)


@router.delete("/{gen_id}", status_code=204)
async def delete_generation(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Generation)
        .where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
        .with_for_update()
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")

    await delete_generation_artifacts(db, gen)

    # Delete DB row (logs cascade via FK ondelete=CASCADE)
    await db.delete(gen)
    await db.commit()


@router.get("/{gen_id}/download")
async def download_generation(
    gen_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Generation).where(Generation.id == uuid.UUID(gen_id), Generation.user_id == current_user.id)
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")

    if gen.status != "completed":
        raise HTTPException(status_code=400, detail="Generation is not completed yet.")

    from src.models.profile import Profile

    async def _resolve_download_username() -> str | None:
        render_profile_name = ((gen.render_metadata or {}).get("profile") or {}).get("full_name")
        if render_profile_name and render_profile_name.strip():
            return render_profile_name.strip()
        try:
            profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
            profile = profile_res.scalar_one_or_none()
            if profile and profile.full_name and profile.full_name.strip():
                return profile.full_name.strip()
        except Exception:
            pass
        user_name = getattr(current_user, "name", None)
        if user_name and user_name.strip():
            return user_name.strip()
        return None

    _username = await _resolve_download_username()
    _filename = format_resume_filename(username=_username, job_title=gen.job_title)

    # Try R2 presigned URL with content-disposition
    storage = StorageService()
    if storage.enabled and gen.pdf_storage_key and storage.file_exists(gen.pdf_storage_key):
        presigned_url = storage.get_presigned_url(
            gen.pdf_storage_key,
            response_content_disposition=f'attachment; filename="{_filename}"',
        )
        if presigned_url:
            return RedirectResponse(presigned_url)

    # Fallback: render on-the-fly and serve as attachment
    metadata = gen.render_metadata or {}
    tailored_resume = metadata.get("tailored_resume")
    font_size = metadata.get("font_size")

    if not tailored_resume:
        raise HTTPException(status_code=404, detail="Resume data missing from generation record.")

    profile_data = metadata.get("profile")
    if gen.inference_source == "client":
        profile_data, font_size = get_client_pdf_settings(metadata)
    elif not profile_data:
        profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
        profile = profile_res.scalar_one_or_none()
        if not profile:
            raise HTTPException(status_code=404, detail="Profile not found")
        profile_data = {
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "location": profile.location,
            "linkedin_url": profile.linkedin_url,
            "github_url": profile.github_url,
            "portfolio_url": profile.portfolio_url,
            "subtitle": profile.subtitle,
        }

    template_manifest = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not template_manifest:
        raise HTTPException(status_code=500, detail="Template files missing.")

    font_base_url = str(settings.TEMPLATES_DIR / gen.template_id)
    html_rendered = TemplateRegistryService.render_template(
        gen.template_id,
        {
            "profile": profile_data,
            "resume": tailored_resume,
            "font_size": font_size or template_manifest.max_font_size,
            "page_margin_mm": template_manifest.page_margin_mm,
            "section_order": get_generation_section_order(
                gen.section_order, gen.template_id
            ),
        },
    )
    if not html_rendered:
        raise HTTPException(status_code=500, detail="Template rendering failed.")

    try:
        from weasyprint import HTML
    except (OSError, ImportError) as e:
        raise HTTPException(status_code=500, detail=f"PDF rendering unavailable: {e}")

    pdf_bytes = HTML(string=html_rendered, base_url=font_base_url, url_fetcher=safe_url_fetcher).write_pdf()
    username = resolve_resume_username(
        (profile_data or {}).get("full_name"), _username
    )
    filename = format_resume_filename(username=username, job_title=gen.job_title)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Editor endpoints ───────────────────────────────────────────────────────────


async def _get_completed_gen_for_editor(
    gen_id: str,
    current_user,
    db: AsyncSession,
    *,
    requires_server_inference: bool = False,
):
    """Shared ownership + status guard for all editor routes."""
    if not settings.ENABLE_RESUME_EDITOR:
        raise HTTPException(status_code=503, detail="Resume editor is not enabled.")

    try:
        gen_uuid = uuid.UUID(gen_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Generation not found")

    result = await db.execute(
        select(Generation).where(
            Generation.id == gen_uuid, Generation.user_id == current_user.id
        )
    )
    gen = result.scalar_one_or_none()
    if not gen:
        raise HTTPException(status_code=404, detail="Generation not found")
    if requires_server_inference and gen.inference_source == "client":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "client_built_resume",
                "message": "This résumé was written by your assistant's model. Ask your assistant to swap the project.",
            },
        )

    if gen.status != "completed":
        raise HTTPException(status_code=400, detail="Generation is not completed yet.")
    metadata = gen.render_metadata or {}
    if not metadata.get("tailored_resume"):
        raise HTTPException(
            status_code=400, detail="Generation has no editable resume data."
        )
    return gen


@router.get("/{gen_id}/editor", response_model=EditorPayload)
async def get_editor_payload(
    gen_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return all data the split-pane editor needs to initialise."""
    gen = await _get_completed_gen_for_editor(gen_id, current_user, db)

    manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not manifest_obj:
        raise HTTPException(status_code=500, detail="Template manifest missing.")

    metadata = gen.render_metadata or {}

    # Load profile (prefer override in metadata)
    profile_data = metadata.get("profile")
    if not profile_data:
        from src.models.profile import Profile
        profile_res = await db.execute(
            select(Profile).where(Profile.user_id == current_user.id)
        )
        profile = profile_res.scalar_one_or_none()
        profile_data = {
            "full_name": profile.full_name if profile else None,
            "email": profile.email if profile else None,
            "phone": profile.phone if profile else None,
            "location": profile.location if profile else None,
            "linkedin_url": profile.linkedin_url if profile else None,
            "github_url": profile.github_url if profile else None,
            "portfolio_url": profile.portfolio_url if profile else None,
            "subtitle": profile.subtitle if profile else None,
        }

    profile_out = EditorProfileOut(**profile_data)

    return EditorPayload(
        id=gen.id,
        template_id=gen.template_id,
        job_title=gen.job_title,
        company=gen.company,
        status=gen.status,
        editor_revision=metadata.get("editor_revision", 0),
        profile=profile_out,
        tailored_resume=metadata["tailored_resume"],
        font_size=metadata.get("font_size"),
        page_count=metadata.get("page_count"),
        fit_warning=metadata.get("fit_warning", False),
        manifest=EditorManifest(
            min_font_size=manifest_obj.min_font_size,
            max_font_size=manifest_obj.max_font_size,
            target_pages=manifest_obj.target_pages,
            page_margin_mm=manifest_obj.page_margin_mm,
        ),
    )


@router.post("/{gen_id}/render-html", response_model=RenderHtmlResponse)
async def render_html_for_editor(
    gen_id: str,
    data: RenderHtmlRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Jinja-only render for live editor preview. No WeasyPrint, no PDF."""
    gen = await _get_completed_gen_for_editor(gen_id, current_user, db)

    manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not manifest_obj:
        raise HTTPException(status_code=500, detail="Template manifest missing.")

    # Resolve profile for header: check request data, metadata, then database
    profile_data = None
    if data.profile:
        profile_data = data.profile
    else:
        metadata = gen.render_metadata or {}
        profile_data = metadata.get("profile")

    if not profile_data:
        from src.models.profile import Profile
        profile_res = await db.execute(
            select(Profile).where(Profile.user_id == current_user.id)
        )
        profile = profile_res.scalar_one_or_none()
        profile_data = {
            "full_name": profile.full_name if profile else "",
            "email": profile.email if profile else None,
            "phone": profile.phone if profile else None,
            "location": profile.location if profile else None,
            "linkedin_url": profile.linkedin_url if profile else None,
            "github_url": profile.github_url if profile else None,
            "portfolio_url": profile.portfolio_url if profile else None,
            "subtitle": profile.subtitle if profile else None,
        }

    font_size = data.font_size if data.font_size is not None else manifest_obj.max_font_size

    from resumer_core.render import render_resume_html

    html = render_resume_html(
        template_id=gen.template_id,
        profile=profile_data,
        resume=data.resume,
        font_size=font_size,
        page_margin_mm=manifest_obj.page_margin_mm,
        section_order=get_generation_section_order(
            gen.section_order, gen.template_id
        ),
    )
    if html is None:
        raise HTTPException(status_code=500, detail="Template rendering failed.")

    # Rewrite relative asset URLs so fonts/icons load in the browser iframe.
    # CSS: url('fonts/...') → url('/api/backend/templates/{id}/assets/fonts/...')
    # HTML: src="personal-classic/icons/..." → src="/api/backend/templates/{id}/assets/icons/..."
    asset_base = f"/api/backend/templates/{gen.template_id}/assets"
    html = re.sub(
        r"""url\(['"]?(fonts/[^'")\s]+)['"]?\)""",
        lambda m: f"url('{asset_base}/{m.group(1)}')",
        html,
    )
    html = re.sub(
        r"""src=["'](?:personal-classic/)?(icons/[^"']+)["']""",
        lambda m: f'src="{asset_base}/{m.group(1)}"',
        html,
    )

    return RenderHtmlResponse(html=html, template_id=gen.template_id)


@router.post("/{gen_id}/render-pdf-preview", response_model=RenderPdfPreviewResponse)
async def render_pdf_preview_for_editor(
    gen_id: str,
    data: RenderHtmlRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Render the same paginated document that the editor exports.

    Browser layout cannot faithfully emulate WeasyPrint's page fragmentation.
    Returning rasterized PDF pages makes each visible boundary authoritative,
    including the final line on every page.
    """
    gen = await _get_completed_gen_for_editor(gen_id, current_user, db)
    manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not manifest_obj:
        raise HTTPException(status_code=500, detail="Template manifest missing.")

    profile_data = data.profile or (gen.render_metadata or {}).get("profile")
    if not profile_data:
        from src.models.profile import Profile

        profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
        profile = profile_res.scalar_one_or_none()
        profile_data = {
            "full_name": profile.full_name if profile else "",
            "email": profile.email if profile else None,
            "phone": profile.phone if profile else None,
            "location": profile.location if profile else None,
            "linkedin_url": profile.linkedin_url if profile else None,
            "github_url": profile.github_url if profile else None,
            "portfolio_url": profile.portfolio_url if profile else None,
            "subtitle": profile.subtitle if profile else None,
        }

    manifest_data = manifest_obj.model_dump()
    section_order = get_generation_section_order(gen.section_order, gen.template_id)

    def _render_preview_pages():
        from resumer_core.pdfium import render_page_images
        from resumer_core.render import fit_and_render_pdf

        pdf_bytes, fit_result = fit_and_render_pdf(
            template_id=gen.template_id,
            profile=profile_data,
            resume=data.resume,
            manifest=manifest_data,
            section_order=section_order,
        )
        return render_page_images(pdf_bytes), fit_result

    try:
        # WeasyPrint font fitting + rasterizing take seconds; keep them off the event loop.
        page_images, fit_result = await asyncio.to_thread(_render_preview_pages)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Preview render failed: {exc}") from exc

    return RenderPdfPreviewResponse(
        page_images=page_images,
        font_size=fit_result.font_size,
        page_count=fit_result.page_count,
        fit_warning=not fit_result.fits_target,
    )



@router.post("/{gen_id}/detect-orphans", response_model=OrphanDetectionResponse)
async def detect_orphans_for_editor(
    gen_id: str,
    data: OrphanDetectionRequest | None = None,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Inspect WeasyPrint layout tree for orphan lines and page overflow in a tailored resume.

    Accepts optional candidate resume JSON in body to evaluate before saving, or evaluates
    the currently saved generation state if omitted.
    """
    gen = await _get_completed_gen_for_editor(gen_id, current_user, db)
    metadata = gen.render_metadata or {}

    candidate_resume = data.resume if (data and data.resume is not None) else metadata.get("tailored_resume", {})
    if not candidate_resume:
        raise HTTPException(status_code=400, detail="Generation has no editable resume data.")

    profile_data = (data.profile if data else None) or metadata.get("profile")
    if not profile_data:
        from src.models.profile import Profile

        profile_res = await db.execute(select(Profile).where(Profile.user_id == current_user.id))
        profile = profile_res.scalar_one_or_none()
        profile_data = {
            "full_name": profile.full_name if profile else "",
            "email": profile.email if profile else None,
            "phone": profile.phone if profile else None,
            "location": profile.location if profile else None,
            "linkedin_url": profile.linkedin_url if profile else None,
            "github_url": profile.github_url if profile else None,
            "portfolio_url": profile.portfolio_url if profile else None,
            "subtitle": profile.subtitle if profile else None,
        }

    font_size = data.font_size if (data and data.font_size is not None) else metadata.get("font_size")

    from resumer_core.render import detect_resume_orphans

    manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not manifest_obj:
        raise HTTPException(status_code=500, detail="Template manifest missing.")
    manifest_data = manifest_obj.model_dump()

    # WeasyPrint layout inspection is CPU-bound; keep it off the event loop.
    result = await asyncio.to_thread(
        detect_resume_orphans,
        template_id=gen.template_id,
        profile=profile_data,
        resume=candidate_resume,
        manifest=manifest_data,
        font_size=font_size,
        section_order=get_generation_section_order(
            gen.section_order, gen.template_id
        ),
    )
    if not result.get("success"):
        raise HTTPException(status_code=500, detail=result.get("error", "Orphan detection failed."))

    result["generation_id"] = str(gen.id)
    return OrphanDetectionResponse(**result)

def render_and_upload_resume_artifacts(
    *,
    gen_id: uuid.UUID | str,
    template_id: str,
    profile_data: dict,
    resume: dict,
    manifest_obj,
    section_order: list[str] | None = None,
) -> dict:
    """Render PDF/Markdown/thumbnail with WeasyPrint font-fitting and upload to storage.

    Shared by POST /generate/{id}/save (web editor) and POST /sync/generations (local sync).
    """
    from resumer_core.render import build_resume_markdown, fit_and_render_pdf

    manifest_data = manifest_obj.model_dump()
    resolved_order = get_generation_section_order(section_order, template_id)

    try:
        pdf_bytes, fit_result = fit_and_render_pdf(
            template_id=template_id,
            profile=profile_data,
            resume=resume,
            manifest=manifest_data,
            section_order=resolved_order,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF render failed: {e}")

    md_text = build_resume_markdown(
        profile=profile_data,
        resume=resume,
        section_order=resolved_order,
    )

    thumb_bytes: bytes | None = None
    try:
        from resumer_core.pdfium import render_thumbnail
        thumb_bytes = render_thumbnail(pdf_bytes)
    except Exception as thumb_err:
        print(f"[editor/save] Thumbnail generation skipped: {thumb_err}")

    pdf_key = f"runs/{gen_id}/resume.pdf"
    md_key = f"runs/{gen_id}/resume.md"
    thumb_key = f"runs/{gen_id}/thumb.webp"

    storage = StorageService()
    pdf_uploaded = bool(storage.upload_bytes(pdf_bytes, pdf_key, "application/pdf"))
    md_uploaded = bool(storage.upload_bytes(md_text.encode("utf-8"), md_key, "text/markdown"))
    thumb_uploaded = bool(thumb_bytes and storage.upload_bytes(thumb_bytes, thumb_key, "image/webp"))

    return {
        "fit_result": fit_result,
        "pdf_key": pdf_key,
        "md_key": md_key,
        "thumb_key": thumb_key,
        "pdf_uploaded": pdf_uploaded,
        "md_uploaded": md_uploaded,
        "thumb_uploaded": thumb_uploaded,
    }


@router.post("/{gen_id}/save", response_model=EditorSaveResponse)
async def save_editor(
    gen_id: str,
    data: EditorSaveRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Persist edited resume: WeasyPrint fit, R2 upload, metadata update."""
    _log = logging.getLogger("resumer.editor.save")
    _t0 = time.monotonic()

    gen = await _get_completed_gen_for_editor(gen_id, current_user, db)

    metadata = dict(gen.render_metadata or {})
    current_revision = metadata.get("editor_revision", 0)
    if data.expected_revision != current_revision:
        raise HTTPException(
            status_code=409,
            detail=f"Revision conflict: expected {data.expected_revision}, current {current_revision}. Reload and retry.",
        )

    manifest_obj = TemplateRegistryService.get_template_manifest(gen.template_id)
    if not manifest_obj:
        raise HTTPException(status_code=500, detail="Template manifest missing.")

    # Resolve profile: check request data, metadata, then database
    profile_data = None
    if data.profile:
        profile_data = data.profile
    else:
        profile_data = metadata.get("profile")

    if not profile_data:
        from src.models.profile import Profile
        profile_res = await db.execute(
            select(Profile).where(Profile.user_id == current_user.id)
        )
        profile = profile_res.scalar_one_or_none()
        profile_data = {
            "full_name": profile.full_name if profile else "",
            "email": profile.email if profile else None,
            "phone": profile.phone if profile else None,
            "location": profile.location if profile else None,
            "linkedin_url": profile.linkedin_url if profile else None,
            "github_url": profile.github_url if profile else None,
            "portfolio_url": profile.portfolio_url if profile else None,
            "subtitle": profile.subtitle if profile else None,
        }

    # WeasyPrint font fitting and the storage uploads block for seconds; run them in a
    # worker thread so other requests keep flowing. Only plain values cross over; the
    # DB session stays on the event loop.
    rendered = await asyncio.to_thread(
        render_and_upload_resume_artifacts,
        gen_id=gen_id,
        template_id=gen.template_id,
        profile_data=profile_data,
        resume=data.resume,
        manifest_obj=manifest_obj,
        section_order=gen.section_order,
    )
    fit_result = rendered["fit_result"]
    pdf_key = rendered["pdf_key"]
    thumb_key = rendered["thumb_key"]
    pdf_uploaded = rendered["pdf_uploaded"]
    thumb_uploaded = rendered["thumb_uploaded"]

    # Snapshot original resume on first edit
    new_revision = current_revision + 1
    if current_revision == 0 and "pre_edit_snapshot" not in metadata:
        metadata["pre_edit_snapshot"] = {
            "tailored_resume": metadata.get("tailored_resume"),
            "font_size": metadata.get("font_size"),
            "page_count": metadata.get("page_count"),
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }

    metadata["tailored_resume"] = data.resume
    metadata["profile"] = profile_data
    metadata["font_size"] = fit_result.font_size
    metadata["page_count"] = fit_result.page_count
    metadata["fit_warning"] = not fit_result.fits_target
    metadata["editor_revision"] = new_revision
    metadata["edited_at"] = datetime.now(timezone.utc).isoformat()

    gen.render_metadata = metadata
    if pdf_uploaded:
        gen.pdf_storage_key = pdf_key
    if thumb_uploaded:
        gen.thumb_storage_key = thumb_key

    await db.commit()

    _elapsed_ms = int((time.monotonic() - _t0) * 1000)
    _log.info(
        "editor.save gen=%s revision=%d font_size=%.2f page_count=%d fit_warning=%s elapsed_ms=%d",
        gen_id, new_revision, fit_result.font_size, fit_result.page_count,
        not fit_result.fits_target, _elapsed_ms,
    )

    return EditorSaveResponse(
        editor_revision=new_revision,
        font_size=fit_result.font_size,
        page_count=fit_result.page_count,
        fit_warning=not fit_result.fits_target,
        pdf_storage_key=pdf_key if pdf_uploaded else None,
        thumb_storage_key=thumb_key if thumb_uploaded else None,
    )


@router.post("/{gen_id}/replace-project", response_model=ReplaceProjectResponse)
async def replace_project_for_editor(
    gen_id: str,
    data: ReplaceProjectRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Replace an existing project in the resume with another project from user profile.

    Edits are unlimited and free. Re-tailors the projects with LLM and runs orphan repair.
    """
    gen = await _get_completed_gen_for_editor(gen_id, current_user, db, requires_server_inference=True)
    # 1. Fetch replacement project from UserProject, verifying ownership
    from src.models.profile import UserProject

    proj_res = await db.execute(
        select(UserProject).where(
            UserProject.id == data.profile_project_id,
            UserProject.user_id == current_user.id,
        )
    )
    user_project = proj_res.scalar_one_or_none()
    if not user_project:
        raise HTTPException(
            status_code=404, detail="Profile project not found or access denied."
        )

    # 2. Check target project index
    projects = data.current_resume.get("projects") or []
    if data.target_project_index < 0 or data.target_project_index >= len(projects):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target_project_index {data.target_project_index}. Resume has {len(projects)} projects.",
        )

    # 3. Resolve profile data
    metadata = gen.render_metadata or {}
    profile_data = data.profile or metadata.get("profile")
    if not profile_data:
        from src.models.profile import Profile

        profile_res = await db.execute(
            select(Profile).where(Profile.user_id == current_user.id)
        )
        profile = profile_res.scalar_one_or_none()
        profile_data = {
            "full_name": profile.full_name if profile else "",
            "email": profile.email if profile else None,
            "phone": profile.phone if profile else None,
            "location": profile.location if profile else None,
            "linkedin_url": profile.linkedin_url if profile else None,
            "github_url": profile.github_url if profile else None,
            "portfolio_url": profile.portfolio_url if profile else None,
            "subtitle": profile.subtitle if profile else None,
        }

    # 4. Set status to remaking_project and launch detached background task
    import asyncio
    from src.services.resume_retailor import run_background_replace_project

    gen.status = "remaking_project"
    await db.commit()

    asyncio.create_task(
        run_background_replace_project(
            gen_id=str(gen.id),
            target_project_index=data.target_project_index,
            profile_project_id=data.profile_project_id,
            current_resume=data.current_resume,
            profile_data=profile_data,
            user_id=current_user.id,
        )
    )

    return ReplaceProjectResponse(
        success=True,
        status="remaking_project",
        generation_id=str(gen.id),
    )


# ── Guest claim endpoint ───────────────────────────────────────────────────────


@router.post("/claim-guest")
async def claim_guest_generations(
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    guest_token: str | None = Cookie(default=None, alias="resumer_guest_token"),
):
    """Transfer all guest generations matching the browser cookie to the logged-in user.

    Called after a guest logs in so their trial resume appears in History.
    Safe to call multiple times (idempotent — already-claimed rows won't match).
    """
    if not guest_token:
        return {"claimed": 0}

    token_hash = hashlib.sha256(guest_token.encode("utf-8")).hexdigest()

    result = await db.execute(
        select(Generation).where(
            Generation.guest_token_hash == token_hash,
            Generation.is_guest == True,  # noqa: E712
        )
    )
    generations = result.scalars().all()

    if not generations:
        return {"claimed": 0}

    for gen in generations:
        gen.user_id = current_user.id
        gen.is_guest = False
        gen.guest_token_hash = None
        gen.expires_at = None  # remove TTL — belongs to real account now

    await db.commit()
    return {"claimed": len(generations)}
