from __future__ import annotations

import html
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse, urlunparse

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.auth import OAUTH_HANDOFF_USE, _lookup_user
from src.core.config import settings
from src.core.database import get_db
from src.core.oauth import (
    DEFAULT_SCOPES,
    create_oauth_access_token,
    decode_oauth_token,
    generate_random_token,
    get_oauth_metadata,
    hash_token,
    verify_pkce,
)
from src.models.oauth import OAuthAuthorizationCode, OAuthClient, OAuthRefreshToken
from src.models.user import User

router = APIRouter(tags=["OAuth 2.1"])

# Callback URLs of the AI connectors (ChatGPT, Gemini, Claude) that reach this flow with
# a client_id we have never registered. Unknown client_ids are auto-provisioned ONLY for
# these exact redirect URIs; anything else needs /oauth/register (exact-match per client).
ALLOWED_CONNECTOR_REDIRECT_URIS: tuple[str, ...] = (
    "https://chatgpt.com/oauth/callback",
    "https://chat.openai.com/oauth/callback",
    "https://gemini.google.com/auth/callback",
    "https://chatgpt.com/connector_platform_oauth_redirect",
    "https://platform.openai.com/apps-manage/oauth",
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
)

# ChatGPT GPT Actions use a per-GPT callback: https://chatgpt.com/aip/g-<id>/oauth/callback
_GPT_ACTION_CALLBACK_RE = re.compile(r"^https://(?:chat\.openai\.com|chatgpt\.com)/aip/g-[A-Za-z0-9]+/oauth/callback$")
# ChatGPT connectors (apps) use a per-connector callback: https://chatgpt.com/connector/oauth/<id>
_CHATGPT_CONNECTOR_CALLBACK_RE = re.compile(r"^https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]+$")


def _is_connector_callback(redirect_uri: str) -> bool:
    return (
        redirect_uri in ALLOWED_CONNECTOR_REDIRECT_URIS
        or bool(_GPT_ACTION_CALLBACK_RE.fullmatch(redirect_uri))
        or bool(_CHATGPT_CONNECTOR_CALLBACK_RE.fullmatch(redirect_uri))
    )


DEFAULT_CLIENT_SCOPE = "profile:read profile:write resume:generate resume:edit offline_access"


def _bad_request(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


async def _resolve_client(
    db: AsyncSession, client_id: str, redirect_uri: str, scope: str | None
) -> OAuthClient:
    """Load the client and verify redirect_uri. Raises a plain 400 (never a redirect)."""
    result = await db.execute(select(OAuthClient).where(OAuthClient.client_id == client_id))
    client = result.scalar_one_or_none()
    if client is None:
        if not _is_connector_callback(redirect_uri):
            raise _bad_request("Unknown client_id or unregistered redirect_uri")
        uris = list(ALLOWED_CONNECTOR_REDIRECT_URIS)
        if redirect_uri not in uris:
            uris.append(redirect_uri)
        client = OAuthClient(
            client_id=client_id,
            client_name=f"{client_id.capitalize()} Connector",
            redirect_uris=uris,
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            scope=scope or DEFAULT_CLIENT_SCOPE,
            is_confidential=False,
        )
        db.add(client)
        await db.commit()
        await db.refresh(client)
        return client
    if redirect_uri not in (client.redirect_uris or []):
        if not _is_connector_callback(redirect_uri):
            raise _bad_request("Mismatching redirect_uri")
        # A known connector callback (exact URL or strict GPT Action pattern) can only
        # deliver codes to OpenAI/Google/Anthropic, so remembering it is safe.
        client.redirect_uris = list(client.redirect_uris or []) + [redirect_uri]
        await db.commit()
    return client


def is_expired(expires_at: datetime) -> bool:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at < datetime.now(timezone.utc)


def get_base_url(request: Request) -> str:
    """Resolve correct external base URL respecting reverse proxy headers and production HTTPS."""
    configured_backend_url = getattr(settings, "BACKEND_URL", "").strip().rstrip("/")

    proto = request.headers.get("x-forwarded-proto")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")

    if proto:
        proto = proto.split(",")[0].strip().lower()

    if host:
        host = host.split(",")[0].strip()
        is_local = any(h in host.lower() for h in ["localhost", "127.0.0.1", "0.0.0.0", "testserver"])
        scheme = "http" if (is_local and (proto == "http" or not proto)) else "https"
        return f"{scheme}://{host}".rstrip("/")

    if configured_backend_url:
        return configured_backend_url

    base = str(request.base_url).rstrip("/")
    if not any(h in base for h in ["localhost", "127.0.0.1", "0.0.0.0", "testserver"]):
        if base.startswith("http://"):
            base = "https://" + base[7:]
    return base

# --- Schemas ---

class ClientRegistrationRequest(BaseModel):
    client_name: str = Field(..., description="Human-readable name of the OAuth client")
    redirect_uris: list[str] = Field(..., description="Allowed redirection URIs")
    grant_types: list[str] = Field(default=["authorization_code", "refresh_token"])
    response_types: list[str] = Field(default=["code"])
    scope: str = Field(default="profile:read profile:write resume:generate resume:edit offline_access")
    token_endpoint_auth_method: str = Field(default="none")


class ClientRegistrationResponse(BaseModel):
    client_id: str
    client_name: str
    redirect_uris: list[str]
    grant_types: list[str]
    response_types: list[str]
    scope: str
    token_endpoint_auth_method: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int = 3600
    refresh_token: str | None = None
    scope: str

# --- Favicon & Discovery Endpoints ---

@router.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/mcp")
@router.get("/mcp/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
@router.get("/.well-known/openid-configuration/mcp")
@router.get("/mcp/.well-known/openid-configuration")
async def oauth_authorization_server_metadata(request: Request):
    """RFC 8414 OAuth 2.0 Authorization Server Metadata."""
    base_url = get_base_url(request)
    return get_oauth_metadata(base_url)


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/mcp/.well-known/oauth-protected-resource")
async def oauth_protected_resource_metadata(request: Request):
    """RFC 9728 Protected Resource Metadata."""
    base_url = get_base_url(request)
    return {
        "resource": base_url,
        "authorization_servers": [base_url],
        "scopes_supported": DEFAULT_SCOPES,
        "bearer_methods_supported": ["header"],
    }

# --- Dynamic Client Registration (RFC 7591) ---

@router.post("/oauth/register", response_model=ClientRegistrationResponse, status_code=status.HTTP_201_CREATED)
async def register_oauth_client(
    body: ClientRegistrationRequest,
    db: AsyncSession = Depends(get_db),
):
    """RFC 7591 Dynamic Client Registration for ChatGPT, Gemini, and MCP Connectors."""
    if not body.redirect_uris:
        raise HTTPException(status_code=400, detail="At least one redirect_uri is required")

    client_id = f"client_{generate_random_token(bytes_count=16)}"
    client = OAuthClient(
        client_id=client_id,
        client_name=body.client_name,
        redirect_uris=body.redirect_uris,
        grant_types=body.grant_types,
        response_types=body.response_types,
        scope=body.scope,
        is_confidential=(body.token_endpoint_auth_method != "none"),
    )
    db.add(client)
    await db.commit()
    await db.refresh(client)

    return ClientRegistrationResponse(
        client_id=client.client_id,
        client_name=client.client_name,
        redirect_uris=client.redirect_uris,
        grant_types=client.grant_types,
        response_types=client.response_types,
        scope=client.scope,
        token_endpoint_auth_method=body.token_endpoint_auth_method,
    )


def _is_loopback_redirect(redirect_uri: str) -> bool:
    """True when the client is a local app (Claude Code, Codex, Cursor...) listening on localhost."""
    try:
        host = (urlparse(redirect_uri).hostname or "").lower()
    except ValueError:
        return False
    return host in ("localhost", "::1") or host.startswith("127.")


# --- Authorization Endpoint (RFC 6749 + RFC 7636 PKCE) ---

_HANDOFF_AUDIENCE = "resumer-oauth-authorize"


async def get_oauth_authorize_user(
    request: Request, db: AsyncSession, token: str | None,
) -> tuple[User | None, int]:
    token = token or request.cookies.get("auth_token")
    if not token:
        return None, 0
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM], audience=_HANDOFF_AUDIENCE,
        )
    except (JWTError, ValueError, TypeError, OverflowError):
        return None, 0

    exp = payload.get("exp")
    if payload.get("token_use") == OAUTH_HANDOFF_USE:
        if payload.get("aud", _HANDOFF_AUDIENCE) != _HANDOFF_AUDIENCE or type(exp) is not int:
            return None, 0
    elif any(claim in payload for claim in ("token_use", "client_id", "aud")):
        return None, 0

    user = await _lookup_user(db, payload)
    remaining = 3600
    if exp is not None:
        remaining = min(remaining, int(int(exp) - datetime.now(timezone.utc).timestamp()))
    if user is None or user.is_pending_deletion or remaining <= 0:
        return None, 0
    return user, remaining


@router.get("/oauth/authorize")
async def oauth_authorize_get(
    request: Request,
    response_type: str = Query(...),
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    scope: str = Query("profile:read profile:write resume:generate resume:edit offline_access"),
    state: str = Query(...),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query("S256"),
    db: AsyncSession = Depends(get_db),
):
    """OAuth 2.1 Authorization Code Flow with PKCE."""
    # 1. Validate response_type
    if response_type != "code":
        raise HTTPException(status_code=400, detail="Unsupported response_type. Only 'code' is allowed.")

    # 2. Validate PKCE method
    if code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="code_challenge_method must be S256.")

    # 3. Validate client and redirect_uri (plain 400 on failure, never a redirect)
    client = await _resolve_client(db, client_id, redirect_uri, scope)

    base_url = get_base_url(request)
    frontend_url = settings.FRONTEND_URL.rstrip("/")

    token_param = request.query_params.get("token")
    current_user, max_age = await get_oauth_authorize_user(request, db, token_param)
    response_headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    if not current_user:
        query_dict = dict(request.query_params)
        query_dict.pop("token", None)
        query_dict["backend_url"] = base_url
        encoded_query = urlencode(query_dict)
        return RedirectResponse(
            url=f"{frontend_url}/oauth/authorize?{encoded_query}",
            status_code=status.HTTP_302_FOUND,
            headers=response_headers,
        )
    # If user is authenticated
    provider_name = html.escape((current_user.provider or "Account").capitalize())
    consent_token = token_param or request.cookies.get("auth_token", "")
    esc = lambda v: html.escape(v, quote=True)  # noqa: E731
    e_client_name = esc(client.client_name)
    e_user_label = esc(current_user.name or current_user.email)
    e_user_email = esc(current_user.email)
    cancel_url = esc(
        urlunparse(
            urlparse(redirect_uri)._replace(query=urlencode({"error": "access_denied", "state": state}))
        )
    )

    # A local app finishes this sign-in by redirecting to localhost on the device that opened
    # this page. When the agent runs somewhere else (a server, a VM, a cloud sandbox), that
    # redirect never reaches it, so point those users at an access token instead.
    remote_note = ""
    if _is_loopback_redirect(redirect_uri):
        token_url = esc(f"{frontend_url}/mcp#access-token")
        remote_note = (
            '<p class="remote-note"><strong>Agent running on a server or another computer?</strong> '
            f"This sign-in finishes on <em>this</em> device, so it won&#39;t reach it. "
            f'<a href="{token_url}">Create an access token</a> and add it to the agent instead.</p>'
        )

    consent_html = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Authorize {e_client_name} - Resumer</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #09090b; color: #f4f4f5; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; padding: 20px; box-sizing: border-box; }}
        .card {{ background: #18181b; border: 1px solid #27272a; border-radius: 16px; padding: 36px 32px; max-width: 440px; width: 100%; box-shadow: 0 20px 40px rgba(0,0,0,0.6); text-align: center; }}
        .logo {{ font-size: 24px; font-weight: 700; color: #fff; letter-spacing: -0.5px; margin-bottom: 8px; }}
        .subtitle {{ font-size: 14px; color: #a1a1aa; margin-top: 0; margin-bottom: 24px; line-height: 1.5; }}
        .client-name {{ color: #ff4e26; font-weight: 600; }}
        .user-box {{ display: flex; align-items: center; justify-content: space-between; background: #27272a; border: 1px solid #3f3f46; border-radius: 10px; padding: 12px 16px; margin-bottom: 20px; text-align: left; }}
        .user-info {{ display: flex; flex-direction: column; }}
        .user-name {{ font-size: 14px; font-weight: 600; color: #fff; }}
        .user-email {{ font-size: 12px; color: #a1a1aa; }}
        .provider-badge {{ font-size: 11px; font-weight: 600; text-transform: uppercase; background: #ff4e26; color: #fff; padding: 3px 8px; border-radius: 6px; }}
        .scope-box {{ text-align: left; background: #121215; border: 1px solid #27272a; border-radius: 10px; padding: 14px 16px; margin-bottom: 24px; font-size: 13px; color: #d4d4d8; }}
        .scope-title {{ font-size: 11px; font-weight: 700; color: #71717a; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px; }}
        .scope-item {{ margin: 6px 0; display: flex; align-items: center; gap: 8px; }}
        .btn-submit {{ width: 100%; background: #ff4e26; color: #fff; font-weight: 700; border: 2px solid #000; box-shadow: 4px 4px 0px #000; padding: 13px; border-radius: 8px; cursor: pointer; font-size: 14px; transition: transform 0.1s, box-shadow 0.1s; }}
        .btn-submit:hover {{ transform: translate(-1px, -1px); box-shadow: 5px 5px 0px #000; }}
        .btn-submit:active {{ transform: translate(2px, 2px); box-shadow: 2px 2px 0px #000; }}
        .btn-cancel {{ display: inline-block; width: 100%; margin-top: 12px; padding: 10px 0; font-size: 13px; color: #71717a; text-decoration: none; transition: color 0.2s; }}
        .btn-cancel:hover {{ color: #a1a1aa; }}
        .remote-note {{ margin-top: 18px; padding-top: 16px; border-top: 1px solid #27272a; font-size: 12.5px; line-height: 1.55; color: #a1a1aa; text-align: left; }}
        .remote-note strong {{ color: #e4e4e7; font-weight: 600; }}
        .remote-note a {{ color: #ff7a5c; font-weight: 600; text-decoration: underline; text-underline-offset: 3px; }}
    </style>
</head>
<body>
    <div class="card">
        <div class="logo">Resumer</div>
        <p class="subtitle"><span class="client-name">{e_client_name}</span> is requesting permission to access your Resumer account.</p>
        
        <div class="user-box">
            <div class="user-info">
                <span class="user-name">{e_user_label}</span>
                <span class="user-email">{e_user_email}</span>
            </div>
            <span class="provider-badge">{provider_name}</span>
        </div>

        <div class="scope-box">
            <div class="scope-title">Permissions Requested:</div>
            <div class="scope-item">✓ View & update your profile and projects</div>
            <div class="scope-item">✓ Generate tailored single-page resumes with AI</div>
            <div class="scope-item">✓ Perform gap analysis & surgical edits</div>
        </div>

        <form method="POST" action="/oauth/authorize">
            <input type="hidden" name="client_id" value="{esc(client_id)}">
            <input type="hidden" name="redirect_uri" value="{esc(redirect_uri)}">
            <input type="hidden" name="scope" value="{esc(scope)}">
            <input type="hidden" name="state" value="{esc(state)}">
            <input type="hidden" name="code_challenge" value="{esc(code_challenge)}">
            <input type="hidden" name="code_challenge_method" value="{esc(code_challenge_method)}">
            <input type="hidden" name="token" value="{esc(consent_token)}">
            <button type="submit" class="btn-submit">Authorize {e_client_name}</button>
            <a href="{cancel_url}" class="btn-cancel">Cancel</a>
        </form>
        {remote_note}
    </div>
</body>
</html>"""
    response = HTMLResponse(content=consent_html, headers=response_headers)
    if token_param:
        is_secure = not ("localhost" in base_url or "127.0.0.1" in base_url)
        response.set_cookie(
            key="auth_token",
            value=token_param,
            max_age=max_age,
            httponly=True,
            secure=is_secure,
            samesite="lax",
            path="/",
        )
    return response


@router.post("/oauth/authorize")
async def oauth_authorize_post(
    request: Request,
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    scope: str = Form("profile:read profile:write resume:generate resume:edit offline_access"),
    state: str = Form(...),
    code_challenge: str = Form(...),
    code_challenge_method: str = Form("S256"),
    token: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
):
    # 1. Validate client and redirect_uri (plain 400 on failure, never a redirect)
    if code_challenge_method != "S256":
        raise _bad_request("code_challenge_method must be S256.")
    await _resolve_client(db, client_id, redirect_uri, scope)

    user, _ = await get_oauth_authorize_user(request, db, token)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your Resumer session has expired or authentication is required. Please sign in to authorize this connection.",
        )

    # 3. Create Authorization Code
    raw_code = generate_random_token(prefix="code_", bytes_count=32)
    code_hash_val = hash_token(raw_code)
    auth_code_record = OAuthAuthorizationCode(
        code_hash=code_hash_val,
        client_id=client_id,
        user_id=user.id,
        redirect_uri=redirect_uri,
        scope=scope,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        used=False,
    )
    db.add(auth_code_record)
    await db.commit()

    # 4. Redirect to client's redirect URI
    parsed_url = urlparse(redirect_uri)
    query_dict = parse_qs(parsed_url.query)
    query_dict["code"] = [raw_code]
    query_dict["state"] = [state]
    new_query = urlencode(query_dict, doseq=True)
    redirect_target = urlunparse(parsed_url._replace(query=new_query))
    return RedirectResponse(url=redirect_target, status_code=302)


# --- Token Endpoint (RFC 6749 + RFC 7636) ---

@router.post("/oauth/token", response_model=TokenResponse)
async def oauth_token(
    request: Request,
    grant_type: str | None = Form(None),
    code: str | None = Form(None),
    code_verifier: str | None = Form(None),
    redirect_uri: str | None = Form(None),
    client_id: str | None = Form(None),
    client_secret: str | None = Form(None),
    refresh_token: str | None = Form(None),
    scope: str | None = Form(None),
    authorization: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """OAuth 2.1 Token Exchange endpoint supporting PKCE and Refresh Token Rotation."""
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                grant_type = body.get("grant_type") or grant_type
                code = body.get("code") or code
                code_verifier = body.get("code_verifier") or code_verifier
                redirect_uri = body.get("redirect_uri") or redirect_uri
                client_id = body.get("client_id") or client_id
                client_secret = body.get("client_secret") or client_secret
                refresh_token = body.get("refresh_token") or refresh_token
                scope = body.get("scope") or scope
        except Exception:
            pass

    # Fallback to query params if not provided in form/json
    if not grant_type:
        grant_type = request.query_params.get("grant_type") or grant_type
    if not code:
        code = request.query_params.get("code") or code
    if not code_verifier:
        code_verifier = request.query_params.get("code_verifier") or code_verifier
    if not redirect_uri:
        redirect_uri = request.query_params.get("redirect_uri") or redirect_uri
    if not client_id:
        client_id = request.query_params.get("client_id") or client_id
    if not client_secret:
        client_secret = request.query_params.get("client_secret") or client_secret
    if not refresh_token:
        refresh_token = request.query_params.get("refresh_token") or refresh_token
    if not scope:
        scope = request.query_params.get("scope") or scope

    # Resolve client_id and client_secret from Basic Auth header if present
    if authorization and authorization.startswith("Basic "):
        import base64
        try:
            cred_bytes = base64.b64decode(authorization[6:].strip())
            parts = cred_bytes.decode("utf-8").split(":", 1)
            if parts and parts[0] and not client_id:
                client_id = parts[0]
            if len(parts) > 1 and parts[1] and not client_secret:
                client_secret = parts[1]
        except Exception:
            pass

    if not grant_type:
        raise HTTPException(status_code=400, detail="Missing parameter: grant_type")

    base_url = get_base_url(request)

    # --- Authorization Code Exchange ---
    if grant_type == "authorization_code":
        if not code:
            raise HTTPException(status_code=400, detail="Missing parameter: code")
        if not code_verifier:
            raise HTTPException(status_code=400, detail="Missing PKCE parameter: code_verifier")

        code_hash_val = hash_token(code)
        result = await db.execute(
            select(OAuthAuthorizationCode).where(OAuthAuthorizationCode.code_hash == code_hash_val)
        )
        auth_code_obj = result.scalar_one_or_none()

        if not auth_code_obj:
            raise HTTPException(
                status_code=400,
                detail="Invalid authorization code. Please reconnect the connector to request a new session.",
            )
        if auth_code_obj.used:
            raise HTTPException(
                status_code=400,
                detail="Authorization code already used. Please reconnect the connector to request a new session.",
            )
        if is_expired(auth_code_obj.expires_at):
            raise HTTPException(
                status_code=400,
                detail="Authorization code expired. Please reconnect the connector to request a new session.",
            )

        # Bind the code to the client and redirect_uri it was issued for (RFC 6749 4.1.3)
        if client_id and client_id != auth_code_obj.client_id:
            raise HTTPException(status_code=400, detail="client_id does not match the authorization code.")
        # OAuth 2.1 clients may omit redirect_uri here (PKCE binds the code); if sent, it must match.
        if redirect_uri and redirect_uri != auth_code_obj.redirect_uri:
            raise HTTPException(status_code=400, detail="redirect_uri does not match the authorization request.")

        # Verify PKCE
        if not verify_pkce(code_verifier, auth_code_obj.code_challenge, auth_code_obj.code_challenge_method):
            raise HTTPException(
                status_code=400,
                detail="Invalid code_verifier (PKCE verification failed). Please reconnect the connector to try again.",
            )

        # Mark code as used
        auth_code_obj.used = True
        await db.commit()

        target_user_id = auth_code_obj.user_id if isinstance(auth_code_obj.user_id, uuid.UUID) else uuid.UUID(str(auth_code_obj.user_id))
        user_res = await db.execute(select(User).where(User.id == target_user_id))
        user = user_res.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=400, detail="User not found")
        if user.is_pending_deletion:
            raise HTTPException(
                status_code=400,
                detail="This Résumer account is scheduled for deletion. Sign in at Résumer to restore it, then reconnect the connector.",
            )

        # Generate access token
        access_tok, expires_in = create_oauth_access_token(
            user_id=user.id,
            email=user.email,
            scope=auth_code_obj.scope,
            client_id=auth_code_obj.client_id,
            issuer=base_url,
        )

        # Generate refresh token
        raw_refresh_token = generate_random_token(prefix="rt_", bytes_count=32)
        refresh_hash_val = hash_token(raw_refresh_token)
        refresh_record = OAuthRefreshToken(
            token_hash=refresh_hash_val,
            client_id=auth_code_obj.client_id,
            user_id=user.id,
            scope=auth_code_obj.scope,
            family_id=uuid.uuid4(),
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            revoked=False,
        )
        db.add(refresh_record)
        await db.commit()

        return TokenResponse(
            access_token=access_tok,
            token_type="Bearer",
            expires_in=expires_in,
            refresh_token=raw_refresh_token,
            scope=auth_code_obj.scope,
        )

    # --- Refresh Token Exchange (Refresh Token Rotation) ---
    elif grant_type == "refresh_token":
        if not refresh_token:
            raise HTTPException(status_code=400, detail="Missing parameter: refresh_token")

        refresh_hash_val = hash_token(refresh_token)
        result = await db.execute(
            select(OAuthRefreshToken).where(OAuthRefreshToken.token_hash == refresh_hash_val)
        )
        refresh_obj = result.scalar_one_or_none()

        if not refresh_obj:
            raise HTTPException(
                status_code=400,
                detail="Invalid refresh token. Your Resumer session has expired; reconnect the connector to continue.",
            )

        # Token Replay Detection: if a revoked token is presented, revoke all tokens in the family!
        if refresh_obj.revoked:
            await db.execute(
                update(OAuthRefreshToken)
                .where(OAuthRefreshToken.family_id == refresh_obj.family_id)
                .values(revoked=True)
            )
            await db.commit()
            raise HTTPException(
                status_code=400,
                detail="Revoked refresh token presented. All tokens in this family have been invalidated. Please reconnect the connector.",
            )

        if is_expired(refresh_obj.expires_at):
            raise HTTPException(
                status_code=400,
                detail="Refresh token expired. Your Resumer session has expired; reconnect the connector to continue.",
            )

        # Mark previous refresh token revoked (Single-Use Token Rotation)
        refresh_obj.revoked = True

        target_user_id = refresh_obj.user_id if isinstance(refresh_obj.user_id, uuid.UUID) else uuid.UUID(str(refresh_obj.user_id))
        user_res = await db.execute(select(User).where(User.id == target_user_id))
        user = user_res.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=400, detail="User not found")
        if user.is_pending_deletion:
            raise HTTPException(
                status_code=400,
                detail="This Résumer account is scheduled for deletion. Sign in at Résumer to restore it, then reconnect the connector.",
            )

        # Issue new access token
        effective_scope = scope or refresh_obj.scope
        access_tok, expires_in = create_oauth_access_token(
            user_id=user.id,
            email=user.email,
            scope=effective_scope,
            client_id=refresh_obj.client_id,
            issuer=base_url,
        )

        # Issue new rotated refresh token in the same family
        new_raw_refresh_token = generate_random_token(prefix="rt_", bytes_count=32)
        new_refresh_hash = hash_token(new_raw_refresh_token)
        new_refresh_record = OAuthRefreshToken(
            token_hash=new_refresh_hash,
            client_id=refresh_obj.client_id,
            user_id=user.id,
            scope=effective_scope,
            family_id=refresh_obj.family_id,
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            revoked=False,
        )
        db.add(new_refresh_record)
        await db.commit()

        return TokenResponse(
            access_token=access_tok,
            token_type="Bearer",
            expires_in=expires_in,
            refresh_token=new_raw_refresh_token,
            scope=effective_scope,
        )

    else:
        raise HTTPException(status_code=400, detail=f"Unsupported grant_type: {grant_type}")


# --- Token Revocation (RFC 7009) ---

@router.post("/oauth/revoke")
async def oauth_revoke(
    token: str = Form(...),
    token_type_hint: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
):
    """RFC 7009 Token Revocation endpoint."""
    token_hash_val = hash_token(token)
    result = await db.execute(
        select(OAuthRefreshToken).where(OAuthRefreshToken.token_hash == token_hash_val)
    )
    refresh_obj = result.scalar_one_or_none()
    if refresh_obj:
        refresh_obj.revoked = True
        await db.commit()

    return {"status": "revoked"}


# --- Userinfo Endpoint (OIDC) ---

@router.get("/oauth/userinfo")
@router.post("/oauth/userinfo")
@router.get("/userinfo")
@router.post("/userinfo")
async def oauth_userinfo(
    request: Request,
    authorization: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """OpenID Connect Userinfo endpoint supporting GET and POST."""
    token: str | None = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:].strip()
    elif not authorization:
        try:
            form = await request.form()
            token = form.get("access_token")
        except Exception:
            token = None
        if not token:
            token = request.query_params.get("access_token")

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your Resumer session has expired or is missing an authorization token. Please reconnect the connector to continue.",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    payload = decode_oauth_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your Resumer session has expired or the token is invalid. Please reconnect the connector to continue.",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    user_id_str = payload.get("sub")
    email = payload.get("email")

    user: User | None = None
    if user_id_str:
        try:
            result = await db.execute(select(User).where(User.id == uuid.UUID(user_id_str)))
            user = result.scalar_one_or_none()
        except ValueError:
            pass

    if not user and email:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.is_pending_deletion:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This Résumer account is scheduled for deletion.",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    return {
        "sub": str(user.id),
        "email": user.email,
        "name": user.name or user.email.split("@")[0],
        "picture": user.image,
        "email_verified": True,
    }
