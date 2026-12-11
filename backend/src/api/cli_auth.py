from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.generation import daily_generation_quota, generation_caps
from src.core.auth import (
    generate_cli_token,
    get_current_user,
    get_web_session_user,
    hash_cli_token,
)
from src.core.client_ip import trusted_client_ip
from src.core.config import settings
from src.core.database import get_db
from src.models.cli_auth import CliDeviceCode, CliToken
from src.models.user import User
from src.services.rate_limit import check_rate_limit

router = APIRouter(prefix="/cli-auth", tags=["cli-auth"])

USER_CODE_ALPHABET = "BCDFGHJKLMNPQRSTVWXZ"
DEVICE_CODE_TTL_SECONDS = 600
DEFAULT_POLL_INTERVAL_SECONDS = 5
SLOW_DOWN_INCREMENT_SECONDS = 5
DEVICE_START_HOURLY_LIMIT = 20
UNKNOWN_CODE_HOURLY_LIMIT = 20
ACCESS_TOKEN_HOURLY_LIMIT = 10
MAX_ACTIVE_TOKENS = 25
ACCESS_TOKEN_CLIENT_NAME = "access-token"
DEFAULT_ACCESS_TOKEN_NAME = "MCP access token"


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _hash_device_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _generate_user_code() -> str:
    chars = "".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(8))
    return f"{chars[:4]}-{chars[4:]}"


def normalize_user_code(raw: str) -> str:
    cleaned = "".join(ch for ch in raw.upper() if ch not in (" ", "-", "\t", "\n", "\r"))
    if len(cleaned) == 8:
        return f"{cleaned[:4]}-{cleaned[4:]}"
    return cleaned


def _trim_truncate(value: str | None, max_len: int, *, default: str | None = None) -> str | None:
    if value is None:
        return default
    cleaned = value.strip()
    if not cleaned:
        return default
    return cleaned[:max_len]


def _client_ip_for_rate_limit(request: Request) -> str:
    trusted = trusted_client_ip(request)
    if trusted:
        return trusted
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


# ── Request / Response Schemas ────────────────────────────────────────────────


class DeviceStartRequest(BaseModel):
    client_name: str | None = None
    device_name: str | None = None
    platform: str | None = None
    cli_version: str | None = None


class DeviceStartResponse(BaseModel):
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    interval: int


class DevicePollRequest(BaseModel):
    device_code: str


class DeviceApproveRequest(BaseModel):
    user_code: str
    decision: Literal["approve", "deny"]


class DeviceInspectResponse(BaseModel):
    user_code: str
    client_name: str
    device_name: str | None
    platform: str | None
    cli_version: str | None
    status: str
    created_at: datetime
    expires_at: datetime


class CreateAccessTokenRequest(BaseModel):
    name: str | None = None


class CreateAccessTokenResponse(BaseModel):
    id: str
    name: str | None
    token: str
    token_prefix: str
    created_at: datetime


class CliTokenItem(BaseModel):
    id: str
    name: str | None
    client_name: str
    platform: str | None
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post("/device", response_model=DeviceStartResponse)
async def start_device_auth(
    request: Request,
    payload: DeviceStartRequest = Body(default_factory=DeviceStartRequest),
    db: AsyncSession = Depends(get_db),
):
    ip = _client_ip_for_rate_limit(request)
    await check_rate_limit(
        db,
        key=f"cli-device:{ip}",
        limit=DEVICE_START_HOURLY_LIMIT,
        window=timedelta(hours=1),
        friendly={"code": "rate_limited", "message": "Too many login attempts. Try again later."},
    )

    client_name = _trim_truncate(payload.client_name, 60, default="resumer-cli") or "resumer-cli"
    device_name = _trim_truncate(payload.device_name, 80)
    platform = _trim_truncate(payload.platform, 32)
    cli_version = _trim_truncate(payload.cli_version, 32)

    device_code = secrets.token_urlsafe(32)
    device_code_hash = _hash_device_code(device_code)

    # Generate a unique user_code (retry on rare collision).
    user_code = _generate_user_code()
    for _ in range(10):
        existing = await db.execute(
            select(CliDeviceCode.id).where(CliDeviceCode.user_code == user_code)
        )
        if existing.scalar_one_or_none() is None:
            break
        user_code = _generate_user_code()

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=DEVICE_CODE_TTL_SECONDS)
    row = CliDeviceCode(
        device_code_hash=device_code_hash,
        user_code=user_code,
        client_name=client_name,
        device_name=device_name,
        platform=platform,
        cli_version=cli_version,
        status="pending",
        interval_seconds=DEFAULT_POLL_INTERVAL_SECONDS,
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    await db.commit()

    frontend_base = (settings.FRONTEND_URL or "http://localhost:3000").rstrip("/")
    verification_uri = f"{frontend_base}/cli-auth"
    return DeviceStartResponse(
        device_code=device_code,
        user_code=user_code,
        verification_uri=verification_uri,
        verification_uri_complete=f"{verification_uri}?code={user_code}",
        expires_in=DEVICE_CODE_TTL_SECONDS,
        interval=DEFAULT_POLL_INTERVAL_SECONDS,
    )


@router.post("/poll")
async def poll_device_auth(
    payload: DevicePollRequest,
    db: AsyncSession = Depends(get_db),
):
    raw_code = (payload.device_code or "").strip()
    if not raw_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_device_code", "message": "Unknown device code."},
        )

    code_hash = _hash_device_code(raw_code)
    res = await db.execute(
        select(CliDeviceCode).where(CliDeviceCode.device_code_hash == code_hash)
    )
    row = res.scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_device_code", "message": "Unknown device code."},
        )

    now = datetime.now(timezone.utc)
    if row.status == "consumed" or now >= _as_utc(row.expires_at):
        return {"status": "expired_token"}

    if row.status == "denied":
        return {"status": "access_denied"}

    if row.status == "pending":
        if row.last_polled_at is not None:
            elapsed = (now - _as_utc(row.last_polled_at)).total_seconds()
            if elapsed < (row.interval_seconds - 1):
                row.interval_seconds += SLOW_DOWN_INCREMENT_SECONDS
                row.last_polled_at = now
                await db.commit()
                return {"status": "slow_down", "interval": row.interval_seconds}

        row.last_polled_at = now
        await db.commit()
        return {"status": "authorization_pending", "interval": row.interval_seconds}

    if row.status == "approved":
        if row.user_id is None:
            return {"status": "expired_token"}
        user_res = await db.execute(select(User).where(User.id == row.user_id))
        user = user_res.scalar_one_or_none()
        if user is None or user.is_pending_deletion:
            return {"status": "access_denied"}

        # Atomic conditional transition approved -> consumed so token is minted once.
        plaintext = generate_cli_token()
        cli_token = CliToken(
            user_id=user.id,
            token_hash=hash_cli_token(plaintext),
            token_prefix=plaintext[:12],
            name=row.device_name,
            client_name=row.client_name,
            platform=row.platform,
            created_at=now,
        )
        db.add(cli_token)
        await db.flush()

        claim = await db.execute(
            update(CliDeviceCode)
            .where(CliDeviceCode.id == row.id, CliDeviceCode.status == "approved")
            .values(status="consumed", token_id=cli_token.id, last_polled_at=now)
        )
        if (claim.rowcount or 0) == 0:
            await db.rollback()
            return {"status": "expired_token"}

        await db.commit()

        api_url = (settings.BACKEND_URL or "https://api.resumer.buzz").rstrip("/")
        return {
            "status": "approved",
            "access_token": plaintext,
            "token_type": "bearer",
            "token_id": str(cli_token.id),
            "user": {
                "id": str(user.id),
                "email": user.email,
                "name": user.name,
            },
            "api_url": api_url,
        }

    return {"status": "expired_token"}


@router.get("/device/{user_code}", response_model=DeviceInspectResponse)
async def inspect_device_code(
    user_code: str,
    user: User = Depends(get_web_session_user),
    db: AsyncSession = Depends(get_db),
):
    normalized = normalize_user_code(user_code)
    res = await db.execute(
        select(CliDeviceCode).where(CliDeviceCode.user_code == normalized)
    )
    row = res.scalar_one_or_none()
    if row is None:
        await check_rate_limit(
            db,
            key=f"cli-code-lookup:{user.id}",
            limit=UNKNOWN_CODE_HOURLY_LIMIT,
            window=timedelta(hours=1),
            friendly={"code": "rate_limited", "message": "Too many invalid code lookups. Try again later."},
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "unknown_code", "message": "Device code not found."},
        )

    now = datetime.now(timezone.utc)
    effective_status = "expired" if (row.status == "pending" and now >= _as_utc(row.expires_at)) else row.status
    return DeviceInspectResponse(
        user_code=row.user_code,
        client_name=row.client_name,
        device_name=row.device_name,
        platform=row.platform,
        cli_version=row.cli_version,
        status=effective_status,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


@router.post("/approve")
async def approve_device_code(
    payload: DeviceApproveRequest,
    user: User = Depends(get_web_session_user),
    db: AsyncSession = Depends(get_db),
):
    normalized = normalize_user_code(payload.user_code)
    res = await db.execute(
        select(CliDeviceCode).where(CliDeviceCode.user_code == normalized)
    )
    row = res.scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "unknown_code", "message": "Device code not found."},
        )

    if row.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "already_decided",
                "message": "This login request has already been decided.",
                "status": row.status,
            },
        )

    now = datetime.now(timezone.utc)
    if now >= _as_utc(row.expires_at):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={"code": "expired", "message": "This login code has expired."},
        )

    new_status = "approved" if payload.decision == "approve" else "denied"
    row.user_id = user.id
    row.status = new_status
    row.decided_at = now
    await db.commit()
    return {"status": new_status}


@router.post("/tokens", response_model=CreateAccessTokenResponse, status_code=status.HTTP_201_CREATED)
async def create_access_token(
    payload: CreateAccessTokenRequest = Body(default_factory=CreateAccessTokenRequest),
    user: User = Depends(get_web_session_user),
    db: AsyncSession = Depends(get_db),
):
    """Mint a token from a signed-in browser for an agent that can't finish a browser login.

    Coding agents on a server or another computer can't receive the hosted MCP's
    OAuth redirect (it points at localhost on the agent's machine). They send this
    token as an ``Authorization: Bearer`` header instead.
    """
    await check_rate_limit(
        db,
        key=f"access-token-create:{user.id}",
        limit=ACCESS_TOKEN_HOURLY_LIMIT,
        window=timedelta(hours=1),
        friendly={"code": "rate_limited", "message": "Too many tokens created. Try again in an hour."},
    )
    active = await db.execute(
        select(func.count())
        .select_from(CliToken)
        .where(CliToken.user_id == user.id, CliToken.revoked_at.is_(None))
    )
    if (active.scalar_one() or 0) >= MAX_ACTIVE_TOKENS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "too_many_tokens",
                "message": "You have too many active tokens. Revoke unused ones on your account page first.",
            },
        )

    plaintext = generate_cli_token()
    now = datetime.now(timezone.utc)
    token = CliToken(
        user_id=user.id,
        token_hash=hash_cli_token(plaintext),
        token_prefix=plaintext[:12],
        name=_trim_truncate(payload.name, 80, default=DEFAULT_ACCESS_TOKEN_NAME),
        client_name=ACCESS_TOKEN_CLIENT_NAME,
        platform=None,
        created_at=now,
    )
    db.add(token)
    await db.commit()
    return CreateAccessTokenResponse(
        id=str(token.id),
        name=token.name,
        token=plaintext,
        token_prefix=token.token_prefix,
        created_at=now,
    )


@router.get("/tokens", response_model=list[CliTokenItem])
async def list_cli_tokens(
    user: User = Depends(get_web_session_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(CliToken)
        .where(CliToken.user_id == user.id, CliToken.revoked_at.is_(None))
        .order_by(CliToken.created_at.desc())
    )
    tokens = res.scalars().all()
    return [
        CliTokenItem(
            id=str(t.id),
            name=t.name,
            client_name=t.client_name,
            platform=t.platform,
            token_prefix=t.token_prefix,
            created_at=t.created_at,
            last_used_at=t.last_used_at,
        )
        for t in tokens
    ]


@router.delete("/tokens/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_cli_token(
    token_id: str,
    user: User = Depends(get_web_session_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        parsed_id = uuid.UUID(token_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Token not found."},
        )

    res = await db.execute(
        select(CliToken).where(
            CliToken.id == parsed_id,
            CliToken.user_id == user.id,
            CliToken.revoked_at.is_(None),
        )
    )
    token = res.scalar_one_or_none()
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Token not found."},
        )

    token.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/whoami")
async def whoami(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    cli_token_id = getattr(request.state, "cli_token_id", None)
    token_info: dict | None = None
    if cli_token_id is not None:
        token = await db.get(CliToken, cli_token_id)
        if token is not None:
            token_info = {
                "id": str(token.id),
                "name": token.name,
                "created_at": token.created_at.isoformat() if token.created_at else None,
                "last_used_at": token.last_used_at.isoformat() if token.last_used_at else None,
            }

    daily_cap, _ = await generation_caps(user, db)
    quota = await daily_generation_quota(user, db, daily_cap)
    return {
        "user": {
            "id": str(user.id),
            "email": user.email,
            "name": user.name,
        },
        "token": token_info,
        "quota": quota,
    }


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout_cli_token(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    cli_token_id = getattr(request.state, "cli_token_id", None)
    if cli_token_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "not_a_cli_token", "message": "This endpoint requires a CLI token."},
        )

    token = await db.get(CliToken, cli_token_id)
    if token is not None and token.user_id == user.id and token.revoked_at is None:
        token.revoked_at = datetime.now(timezone.utc)
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
