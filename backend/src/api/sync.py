from __future__ import annotations

import asyncio
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy import and_, delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.generation import render_and_upload_resume_artifacts
from src.core.auth import get_current_user
from src.core.database import get_db
from src.models.generation import Generation
from src.models.profile import (
    Profile,
    UserEducation,
    UserExperience,
    UserExtracurricular,
    UserProject,
)
from src.models.user import User
from src.schemas.sync import (
    EMPTY_PROFILE_REVISION,
    MAX_PROFILE_SYNC_BYTES,
    ProfileContact,
    ProfileDocument,
    SyncEducation,
    SyncExperience,
    SyncExtracurricular,
    SyncGenerationItem,
    SyncGenerationPushRequest,
    SyncGenerationPushResponse,
    SyncGenerationsPage,
    SyncProfilePushRequest,
    SyncProfilePushResponse,
    SyncProfileResponse,
    SyncProfileStats,
    SyncProject,
    profile_revision,
)
from src.services.rate_limit import check_rate_limit
from resumer_core.templates import TemplateRegistryService

router = APIRouter(prefix="/sync", tags=["sync"])

SYNC_PUSH_DAILY_LIMIT = 60


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _parse_uuid_or_none(value: str | None) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


async def _load_profile_document(
    db: AsyncSession, user_id: uuid.UUID
) -> tuple[ProfileDocument, datetime | None]:
    profile_res = await db.execute(select(Profile).where(Profile.user_id == user_id))
    profile = profile_res.scalar_one_or_none()

    exp_res = await db.execute(
        select(UserExperience).where(UserExperience.user_id == user_id)
    )
    proj_res = await db.execute(
        select(UserProject).where(UserProject.user_id == user_id)
    )
    edu_res = await db.execute(
        select(UserEducation).where(UserEducation.user_id == user_id)
    )
    extra_res = await db.execute(
        select(UserExtracurricular).where(UserExtracurricular.user_id == user_id)
    )

    exps = sorted(exp_res.scalars().all(), key=lambda r: (r.sort_order or 0, str(r.id)))
    projs = sorted(proj_res.scalars().all(), key=lambda r: (r.sort_order or 0, str(r.id)))
    edus = sorted(edu_res.scalars().all(), key=lambda r: (r.sort_order or 0, str(r.id)))
    extras = sorted(extra_res.scalars().all(), key=lambda r: (r.sort_order or 0, str(r.id)))

    timestamps: list[datetime] = []
    if profile and profile.updated_at:
        timestamps.append(_as_utc(profile.updated_at))
    for group in (exps, projs, edus, extras):
        for row in group:
            if row.updated_at:
                timestamps.append(_as_utc(row.updated_at))
    updated_at = max(timestamps) if timestamps else None

    contact = ProfileContact(
        full_name=profile.full_name if profile else None,
        email=profile.email if profile else None,
        phone=profile.phone if profile else None,
        location=profile.location if profile else None,
        linkedin_url=profile.linkedin_url if profile else None,
        github_url=profile.github_url if profile else None,
        portfolio_url=profile.portfolio_url if profile else None,
        subtitle=profile.subtitle if profile else None,
    )

    doc = ProfileDocument(
        schema_version=1,
        contact=contact,
        summary=profile.summary if profile else None,
        skills=list(profile.skills) if (profile and profile.skills) else [],
        experiences=[
            SyncExperience(
                id=str(e.id),
                role=e.role,
                organization=e.organization,
                location=e.location,
                start_date=e.start_date,
                end_date=e.end_date,
                bullet_points=list(e.bullet_points) if e.bullet_points else [],
                sort_order=e.sort_order or 0,
            )
            for e in exps
        ],
        projects=[
            SyncProject(
                id=str(p.id),
                name=p.name,
                description=p.description,
                technologies=list(p.technologies) if p.technologies else [],
                github_url=p.github_url,
                live_url=p.live_url,
                start_date=p.start_date,
                end_date=p.end_date,
                bullet_points=list(p.bullet_points) if p.bullet_points else [],
                sort_order=p.sort_order or 0,
            )
            for p in projs
        ],
        education=[
            SyncEducation(
                id=str(ed.id),
                degree=ed.degree,
                institution=ed.institution,
                location=ed.location,
                start_date=ed.start_date,
                end_date=ed.end_date,
                gpa=ed.gpa,
                coursework=list(ed.coursework) if ed.coursework else [],
                sort_order=ed.sort_order or 0,
            )
            for ed in edus
        ],
        extracurriculars=[
            SyncExtracurricular(
                id=str(ex.id),
                title=ex.title,
                organization=ex.organization,
                description=ex.description,
                start_date=ex.start_date,
                end_date=ex.end_date,
                bullet_points=list(ex.bullet_points) if ex.bullet_points else [],
                sort_order=ex.sort_order or 0,
            )
            for ex in extras
        ],
    )
    return doc, updated_at


async def _replace_section(
    db: AsyncSession,
    model_cls: type,
    user_id: uuid.UUID,
    items: list[Any],
    *,
    fields_fn,
    has_source: bool,
    now: datetime,
) -> tuple[int, int, int]:
    """Replace-by-id within a single section. Returns (created, updated, deleted)."""
    existing_res = await db.execute(select(model_cls).where(model_cls.user_id == user_id))
    existing_by_id = {row.id: row for row in existing_res.scalars().all()}

    candidate_new_uuids: set[uuid.UUID] = set()
    for item in items:
        parsed = _parse_uuid_or_none(item.id)
        if parsed is not None and parsed not in existing_by_id:
            candidate_new_uuids.add(parsed)

    foreign_ids: set[uuid.UUID] = set()
    if candidate_new_uuids:
        collision_res = await db.execute(
            select(model_cls.id).where(model_cls.id.in_(candidate_new_uuids))
        )
        foreign_ids = set(collision_res.scalars().all())

    created = 0
    updated = 0
    seen_ids: set[uuid.UUID] = set()

    for item in items:
        parsed = _parse_uuid_or_none(item.id)
        attrs = fields_fn(item)
        if parsed is not None and parsed in existing_by_id and parsed not in seen_ids:
            row = existing_by_id[parsed]
            for k, v in attrs.items():
                setattr(row, k, v)
            row.updated_at = now
            seen_ids.add(parsed)
            updated += 1
        else:
            if parsed is not None and parsed not in foreign_ids and parsed not in seen_ids:
                row_id = parsed
            else:
                row_id = uuid.uuid4()
            seen_ids.add(row_id)
            kwargs = {"id": row_id, "user_id": user_id, **attrs, "updated_at": now}
            if has_source:
                kwargs["source"] = "cli"
            db.add(model_cls(**kwargs))
            created += 1

    to_delete = [row_id for row_id in existing_by_id if row_id not in seen_ids]
    if to_delete:
        await db.execute(
            delete(model_cls).where(model_cls.user_id == user_id, model_cls.id.in_(to_delete))
        )
    deleted = len(to_delete)
    return created, updated, deleted


@router.get("/profile", response_model=SyncProfileResponse)
async def get_sync_profile(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc, updated_at = await _load_profile_document(db, user.id)
    return SyncProfileResponse(
        revision=profile_revision(doc),
        updated_at=updated_at,
        document=doc,
    )


@router.post("/profile", response_model=SyncProfilePushResponse)
async def push_sync_profile(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    raw_body = await request.body()
    if len(raw_body) > MAX_PROFILE_SYNC_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail={
                "code": "payload_too_large",
                "message": "Profile document exceeds the 1 MB limit.",
            },
        )

    try:
        payload = SyncProfilePushRequest.model_validate_json(raw_body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(include_url=False, include_context=False),
        )

    current_doc, _ = await _load_profile_document(db, user.id)
    current_rev = profile_revision(current_doc)
    cloud_is_empty = current_rev == EMPTY_PROFILE_REVISION

    if not payload.force:
        if payload.base_revision is None:
            if not cloud_is_empty:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "revision_conflict",
                        "message": "Cloud profile is not empty. Pull first or pass force=true.",
                        "revision": current_rev,
                        "document": current_doc.model_dump(mode="json"),
                    },
                )
        elif payload.base_revision != current_rev:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "revision_conflict",
                    "message": "Cloud profile changed since base_revision.",
                    "revision": current_rev,
                    "document": current_doc.model_dump(mode="json"),
                },
            )

    now = datetime.now(timezone.utc)
    doc = payload.document

    # Upsert Profile row in the same transaction.
    profile_res = await db.execute(select(Profile).where(Profile.user_id == user.id))
    profile = profile_res.scalar_one_or_none()
    contact = doc.contact
    if profile is None:
        profile = Profile(
            user_id=user.id,
            full_name=contact.full_name,
            email=contact.email,
            phone=contact.phone,
            location=contact.location,
            linkedin_url=contact.linkedin_url,
            github_url=contact.github_url,
            portfolio_url=contact.portfolio_url,
            subtitle=contact.subtitle,
            summary=doc.summary,
            skills=list(doc.skills),
            created_at=now,
            updated_at=now,
        )
        db.add(profile)
    else:
        profile.full_name = contact.full_name
        profile.email = contact.email
        profile.phone = contact.phone
        profile.location = contact.location
        profile.linkedin_url = contact.linkedin_url
        profile.github_url = contact.github_url
        profile.portfolio_url = contact.portfolio_url
        profile.subtitle = contact.subtitle
        profile.summary = doc.summary
        profile.skills = list(doc.skills)
        profile.updated_at = now

    c1, u1, d1 = await _replace_section(
        db,
        UserExperience,
        user.id,
        doc.experiences,
        fields_fn=lambda e: {
            "role": e.role,
            "organization": e.organization,
            "location": e.location,
            "start_date": e.start_date,
            "end_date": e.end_date,
            "bullet_points": list(e.bullet_points),
            "sort_order": e.sort_order,
        },
        has_source=True,
        now=now,
    )
    c2, u2, d2 = await _replace_section(
        db,
        UserProject,
        user.id,
        doc.projects,
        fields_fn=lambda p: {
            "name": p.name,
            "description": p.description,
            "technologies": list(p.technologies),
            "github_url": p.github_url,
            "live_url": p.live_url,
            "start_date": p.start_date,
            "end_date": p.end_date,
            "bullet_points": list(p.bullet_points),
            "sort_order": p.sort_order,
        },
        has_source=True,
        now=now,
    )
    c3, u3, d3 = await _replace_section(
        db,
        UserEducation,
        user.id,
        doc.education,
        fields_fn=lambda ed: {
            "degree": ed.degree,
            "institution": ed.institution,
            "location": ed.location,
            "start_date": ed.start_date,
            "end_date": ed.end_date,
            "gpa": ed.gpa,
            "coursework": list(ed.coursework),
            "sort_order": ed.sort_order,
        },
        has_source=False,
        now=now,
    )
    c4, u4, d4 = await _replace_section(
        db,
        UserExtracurricular,
        user.id,
        doc.extracurriculars,
        fields_fn=lambda ex: {
            "title": ex.title,
            "organization": ex.organization,
            "description": ex.description,
            "start_date": ex.start_date,
            "end_date": ex.end_date,
            "bullet_points": list(ex.bullet_points),
            "sort_order": ex.sort_order,
        },
        has_source=False,
        now=now,
    )

    await db.commit()

    stored_doc, stored_updated_at = await _load_profile_document(db, user.id)
    return SyncProfilePushResponse(
        revision=profile_revision(stored_doc),
        updated_at=stored_updated_at or now,
        document=stored_doc,
        stats=SyncProfileStats(
            created=c1 + c2 + c3 + c4,
            updated=u1 + u2 + u3 + u4,
            deleted=d1 + d2 + d3 + d4,
        ),
    )


# ── Generations Sync ──────────────────────────────────────────────────────────


def _encode_sync_cursor(updated_at: datetime, gen_id: uuid.UUID) -> str:
    raw = json.dumps({"u": _as_utc(updated_at).isoformat(), "i": str(gen_id)}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_sync_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
        ts = _as_utc(datetime.fromisoformat(data["u"]))
        gid = uuid.UUID(data["i"])
        return ts, gid
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_cursor", "message": "Invalid pagination cursor."},
        )


def _normalize_dt_for_db(db: AsyncSession, dt: datetime) -> datetime:
    """SQLite stores datetimes without timezone offset; match dialect convention."""
    try:
        dialect_name = db.get_bind().dialect.name
    except Exception:
        dialect_name = getattr(getattr(getattr(db, "bind", None), "dialect", None), "name", "postgresql")
    utc_dt = _as_utc(dt)
    if dialect_name == "sqlite":
        return utc_dt.replace(tzinfo=None)
    return utc_dt


@router.get("/generations", response_model=SyncGenerationsPage)
async def list_sync_generations(
    since: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conditions = [
        Generation.user_id == user.id,
        Generation.status == "completed",
    ]
    if since is not None:
        conditions.append(Generation.updated_at >= _normalize_dt_for_db(db, since))
    if cursor is not None:
        cursor_ts, cursor_id = _decode_sync_cursor(cursor)
        db_cursor_ts = _normalize_dt_for_db(db, cursor_ts)
        conditions.append(
            or_(
                Generation.updated_at > db_cursor_ts,
                and_(Generation.updated_at == db_cursor_ts, Generation.id > cursor_id),
            )
        )

    stmt = (
        select(Generation)
        .where(*conditions)
        .order_by(Generation.updated_at.asc(), Generation.id.asc())
        .limit(limit + 1)
    )
    rows = list((await db.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    page_rows = rows[:limit]

    items: list[SyncGenerationItem] = []
    for gen in page_rows:
        metadata = gen.render_metadata or {}
        items.append(
            SyncGenerationItem(
                id=str(gen.id),
                local_id=gen.local_id,
                origin="local" if gen.inference_source == "local" else "cloud",
                template_id=gen.template_id,
                job_title=gen.job_title,
                company=gen.company,
                job_description=gen.job_description,
                creativity_mode=gen.creativity_mode or "proper",
                resume_json=metadata.get("tailored_resume") or {},
                font_size=metadata.get("font_size"),
                page_count=metadata.get("page_count"),
                created_at=gen.created_at,
                updated_at=gen.updated_at,
                completed_at=gen.completed_at,
                pdf_path=f"/generate/{gen.id}/download",
            )
        )

    next_cursor = None
    if has_more and page_rows:
        last = page_rows[-1]
        next_cursor = _encode_sync_cursor(last.updated_at, last.id)

    return SyncGenerationsPage(items=items, next_cursor=next_cursor)


@router.post("/generations", response_model=SyncGenerationPushResponse)
async def push_sync_generation(
    payload: SyncGenerationPushRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Idempotency check on (user_id, local_id).
    existing_res = await db.execute(
        select(Generation).where(
            Generation.user_id == user.id,
            Generation.local_id == payload.local_id,
        )
    )
    existing = existing_res.scalar_one_or_none()
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return SyncGenerationPushResponse(
            id=str(existing.id),
            created=False,
            pdf_path=f"/generate/{existing.id}/download",
        )

    # Sync push rate limit (60 uploads per user per day — separate from hosted generation quota).
    await check_rate_limit(
        db,
        key=f"sync-push:{user.id}",
        limit=SYNC_PUSH_DAILY_LIMIT,
        window=timedelta(days=1),
        friendly={"code": "rate_limited", "message": "Daily sync upload limit reached."},
    )

    manifest_obj = TemplateRegistryService.get_template_manifest(payload.template_id)
    if manifest_obj is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown template_id: {payload.template_id}",
        )

    profile_res = await db.execute(select(Profile).where(Profile.user_id == user.id))
    profile = profile_res.scalar_one_or_none()
    profile_data = {
        "full_name": (profile.full_name if profile and profile.full_name else user.name) or "",
        "email": (profile.email if profile and profile.email else user.email) or None,
        "phone": profile.phone if profile else None,
        "location": profile.location if profile else None,
        "linkedin_url": profile.linkedin_url if profile else None,
        "github_url": profile.github_url if profile else None,
        "portfolio_url": profile.portfolio_url if profile else None,
        "subtitle": profile.subtitle if profile else None,
    }

    gen_id = uuid.uuid4()
    # WeasyPrint font fitting takes seconds; keep it off the event loop.
    rendered = await asyncio.to_thread(
        render_and_upload_resume_artifacts,
        gen_id=gen_id,
        template_id=payload.template_id,
        profile_data=profile_data,
        resume=payload.resume_json,
        manifest_obj=manifest_obj,
        section_order=None,
    )
    fit_result = rendered["fit_result"]

    now = datetime.now(timezone.utc)
    created_ts = _as_utc(payload.created_at) if payload.created_at else now
    model_used = f"local:{payload.client_model or 'unknown'}"

    gen = Generation(
        id=gen_id,
        user_id=user.id,
        template_id=payload.template_id,
        job_title=payload.job_title,
        company=payload.company,
        job_description=payload.job_description,
        creativity_mode=payload.creativity_mode,
        status="completed",
        inference_source="local",
        client_model=payload.client_model,
        model_used=model_used,
        local_id=payload.local_id,
        send_email=False,
        pdf_storage_key=rendered["pdf_key"] if rendered["pdf_uploaded"] else None,
        md_storage_key=rendered["md_key"] if rendered["md_uploaded"] else None,
        thumb_storage_key=rendered["thumb_key"] if rendered["thumb_uploaded"] else None,
        render_metadata={
            "tailored_resume": payload.resume_json,
            "profile": profile_data,
            "font_size": fit_result.font_size,
            "page_count": fit_result.page_count,
            "fit_warning": not fit_result.fits_target,
            "editor_revision": 0,
        },
        created_at=created_ts,
        updated_at=now,
        completed_at=now,
    )
    db.add(gen)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing_res = await db.execute(
            select(Generation).where(
                Generation.user_id == user.id,
                Generation.local_id == payload.local_id,
            )
        )
        existing = existing_res.scalar_one_or_none()
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return SyncGenerationPushResponse(
                id=str(existing.id),
                created=False,
                pdf_path=f"/generate/{existing.id}/download",
            )
        raise

    response.status_code = status.HTTP_201_CREATED
    return SyncGenerationPushResponse(
        id=str(gen.id),
        created=True,
        pdf_path=f"/generate/{gen.id}/download",
    )
