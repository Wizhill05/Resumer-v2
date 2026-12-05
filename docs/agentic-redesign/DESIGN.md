# resumer: agent-first, local-first redesign (contract v1)

Branch: `feat/agentic-resumer`. This file is the contract for every builder, reviewer, and the
follow-up frontend thread. If you change an interface, update this file in the same commit.

> **Update (restore-remote-mcp):** the hosted remote MCP (`https://api.resumer.buzz/mcp`), the OAuth
> authorization server (`/oauth/*`, `/.well-known/oauth-*`), and the inference-mode API are **kept**. Web
> connectors (ChatGPT Apps, claude.ai connectors) can only talk to a hosted MCP, so retiring it broke
> them. Everything below that says "retire" or "removed" for those pieces is superseded: the hosted MCP
> runs alongside the local stdio MCP (`agent-resumer`), the CLI device auth (`/cli-auth/*`, `rsm_`
> tokens), and `/sync/*`. See section 10.

Branding: the product, CLI, packages, MCP server, and skills are all named `resumer`
(lowercase in code, ids, and commands). User-facing prose may say "Resumer".

## 0. Review of the original plan: what changed and why

The plan was checked against `backend/` at `83dccfbb` and the own-model design
(`docs/own-model-mode/DESIGN.md`, untracked in the main checkout). These findings change it:

1. **The engine is not just `client_draft.py`.** `client_draft.py` (3.1k lines) imports about 15 pure
   helpers from `backend/src/pipeline/nodes.py` (`_normalize_skills`, `_repair_length_window`,
   `_is_wide`, `_source_metrics`, `_visible_len`, `bullet_density`, `clamp_assembled_skills`,
   `map_education`, `postprocess_generated_skills`, `trim_oversize_bullets`, `EXTRACURRICULAR_HEADER_TITLES`,
   `VALID_CREATIVITY_MODES`, plus what those call transitively). `nodes.py` imports LangChain, OpenAI,
   SQLAlchemy, and the DB session at module import time. These helpers (and their transitive pure
   dependencies) move to `resumer_core.rules`, and `nodes.py` imports them back so the server
   pipeline and its tests keep working.
2. **`settings` is a hidden dependency.** `resume_render`, `client_draft`, and `TemplateRegistryService`
   read `src.core.config.settings` (`TEMPLATES_DIR`, `OWN_MODEL_MAX_SUBMISSIONS`). Core gets its
   own tiny config (`resumer_core.config`) whose template dir defaults to the bundled templates. The
   backend points its `settings.TEMPLATES_DIR` default at `resumer_core.templates_dir()`.
3. **`template_layout.py` mixes HTTP and pure code** (`fastapi.HTTPException`, `User`). Only its
   pure parts move. The HTTP wrapper stays in the backend.
4. **Monkeypatch trap.** Many tests do `monkeypatch.setattr(module, "render_document_at", ...)`. A
   re-export shim (`from resumer_core.render import *`) silently breaks these patches because callers
   resolve the name in the *core* module. Rewire backend imports to the real core module, and patch
   the core module in tests. Do not add star-import shims.
5. **`client_draft` lives in `resumer-core`.** `client_draft` and its tests (`test_client_draft*.py`)
   moved wholesale to `resumer_core.draft`. The hosted MCP (`src/mcp/tools/client_generation.py`)
   imports it from core; the backend keeps the server pipeline plus the shared render/skills/schema code
   it imports from core.
6. **Deploys would break.**
   - `deploy-ec2.yml`'s health check POSTs to `/mcp` and waits for `401`. The hosted MCP is kept, so the
     `/mcp` check is kept too, next to `GET /system/health` and the OpenAPI paths for the new routers.
   - The Docker build context is `backend/` in `docker-compose.yml`, `deploy.yml`, and the EC2 override.
     A path dependency on `../packages/resumer-core` cannot be seen from that context. The
     context becomes the repo root, with `dockerfile: backend/Dockerfile` and a root `.dockerignore`.
7. **The OAuth authorization server is MCP-only plumbing, and it stays.** `src/api/oauth.py`
   (`/.well-known/*`, `/oauth/*`, dynamic client registration) exists for claude.ai/ChatGPT MCP
   connectors (its redirect allowlist is `.../api/mcp/auth_callback`). `rsm_` CLI tokens are not JWTs, so
   the MCP and OAuth layer refuse them; OAuth access tokens are refused on web-session-only routes.
   Tables stay (`oauth_*`, `users.inference_mode*`, `inference_mode_challenges`), and no migration was
   needed.
8. **Inference-mode API is MCP-only, and it stays.** `/inference-mode` and `/challenge` toggle how the
   hosted MCP `generate_resume` behaves (own-model mode). The frontend keeps
   `frontend/app/connect/own-model/*`, `frontend/app/oauth/authorize/*`, the connect page, and
   `components/account/AgentModelCard.tsx` (see section 9).
9. **Quota isolation already exists.** Monthly/daily caps count only `inference_source == "server"`
   generations. Synced local résumés use `inference_source = "local"`, so they never consume the
   5/day hosted quota.
10. **No `/api/v1` prefix.** Backend routers are mounted at the root (`/generate`, `/profile`, ...).
    The new routers follow that convention: `/cli-auth/*` and `/sync/*`. Public base URL:
    `https://api.resumer.buzz`. Web pages reach them through the existing Next.js proxy with the
    web-session JWT.
11. **Tests and the VM proxy.** The VM exports SOCKS/HTTP proxy variables, so httpx-based tests fail.
    Run every suite with `env -u ALL_PROXY -u all_proxy -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy`.
    Backend tests also need `RESUMER_NO_DOTENV=1 JWT_SECRET=test-secret-xyz`.
12. **Arial redistribution.** `professional-sans` uses Arial extracted at Docker build time from
    `arial32.exe` (Microsoft core-fonts redistributable, which may only be redistributed as the
    original `.exe`). The PyPI wheel **excludes** `arial32.exe`. The template CSS gains
    `local()` fallbacks (`Arial`, `Liberation Sans`, `Arimo`) after the `url()` source, which leaves server rendering
    unchanged. `resumer doctor` reports which face will be used and how to install a metric-compatible one.
    The extracted `fonts/Arial*.TTF` are gitignored. Fresh checkouts and worktrees copy them from
    `/home/gujju-azure/resumer/backend/templates/professional-sans/fonts/`, or render/layout tests fail
    (17 `test_client_draft_render`/`test_render_safety` failures at baseline without them). When the
    templates move, the `.gitignore` entry moves with them (`packages/resumer-core/src/resumer_core/templates/professional-sans/fonts/Arial*.TTF`).
    Baseline at `83dccfbb` with fonts present: backend 1097 passed.
13. **Simplification: local `generate` runs the same own-model loop.** BYOK generation does not port the
    LangGraph pipeline. It runs brief → model writes draft → `evaluate_draft` → model writes revisions →
    `finalize`, exactly what an agent does through MCP. One code path with one set of tests. Providers
    use plain HTTP (OpenAI-compatible chat completions for OpenAI, Gemini, and Ollama, plus the Anthropic
    Messages API), so there is no SDK dependency.
14. **Simplification: plugin manifests are generated, not duplicated.** `resumer setup --export-plugin
    <claude|codex|cursor> <dir>` writes a plugin directory from the bundled skills. Skills live in
    exactly one place (`packages/resumer/src/resumer/skills/`).

## 1. Repository layout

```
packages/
  resumer-core/                     # pure deterministic engine, no FastAPI/SQLAlchemy/DB/LLM
    pyproject.toml                  # name "resumer-core", import "resumer_core", hatchling, src layout
    src/resumer_core/
      __init__.py                   # __version__, templates_dir()
      config.py                     # CoreConfig + get_config()/configure()
      rules.py                      # pure helpers/constants moved out of pipeline/nodes.py
      skill_categories.py           # moved from backend/src/core/
      skill_enrichment.py           # moved from backend/src/core/
      font_fit.py                   # moved from backend/src/services/
      render.py                     # was backend/src/services/resume_render.py
      pdfium.py                     # moved from backend/src/services/
      templates.py                  # was backend/src/template_registry/service.py (TemplateRegistryService)
      layout.py                     # pure parts of template_layout + pure split selection from readiness/content_split
      draft.py                      # was backend/src/services/client_draft.py
      session.py                    # (wave 2) DB-free submission state machine (see 4.3)
      schemas/{pipeline,template,profile,generation}.py   # pure pydantic schemas moved from backend/src/schemas
      templates/personal-classic/ , templates/professional-sans/   # moved from backend/templates
    tests/
  resumer/                          # local store + CLI + stdio MCP + SDK
    pyproject.toml                  # name "resumer", console script "resumer = resumer.cli:main"
    src/resumer/...
    tests/
backend/                            # depends on resumer-core (uv path source, editable)
docs/agentic-redesign/DESIGN.md     # this file
```

No root uv workspace: `backend/uv.lock` and `packages/resumer/uv.lock` stay independent. Both use
`[tool.uv.sources] resumer-core = { path = "../resumer-core" | "../packages/resumer-core", editable = true }`.
For PyPI, the `agent-resumer` distribution (console scripts `resumer` and `agent-resumer`) pins `resumer-core==<same version>`. Versions start at `0.1.0`.

`resumer-core` runtime deps: `pydantic>=2.7`, `jinja2`, `markupsafe`, `weasyprint>=68` (`URLFetcher`), `pypdfium2>=4`,
`Pillow>=10`. Python `>=3.11`. Package data includes `templates/**` except `**/arial32.exe` and extracted `Arial*.TTF` (wheel and sdist).

## 2. Phase 1: `resumer-core` + backend rewiring (Builder A)

- Move code; do not re-implement. Preserve behaviour byte-for-byte where tests measure layout.
- `resumer_core.config`:
  ```python
  @dataclass
  class CoreConfig:
      templates_dir: Path            # default: templates_dir() (bundled)
      max_submissions: int = 6       # was settings.OWN_MODEL_MAX_SUBMISSIONS
  def get_config() -> CoreConfig
  def configure(**overrides) -> CoreConfig   # backend calls this once from src/core/config.py
  ```
  Every former `settings.TEMPLATES_DIR` / `settings.OWN_MODEL_MAX_SUBMISSIONS` read inside moved code
  reads `get_config()` **at call time** (tests change it at runtime).
- Backend `settings.TEMPLATES_DIR` defaults to `resumer_core.templates_dir()`. The backend calls
  `configure(templates_dir=settings.TEMPLATES_DIR)` at import.
- `backend/src/pipeline/nodes.py` imports the moved helpers from `resumer_core.rules` under the same
  names, so `from src.pipeline.nodes import _visible_len` still works.
- Backend imports are rewritten to the core modules (`from resumer_core.render import ...`). The old
  module paths may stay only as explicit-name re-exports when no test monkeypatches through them. Tests
  that monkeypatch moved functions patch the core module.
- `client_draft.py` and `test_client_draft*.py` (plus fixtures they need, e.g. `client_draft_fixtures.py`)
  move to `packages/resumer-core`. Other pure tests (font fit, skill enrichment, render safety, ...)
  may move if they only touch core code; pipeline/API tests stay in the backend.
- The pure parts of split selection (`split_availability`, `select_viable_split`, default split from a
  manifest) go to `resumer_core.layout` so the local package can choose a content split without a DB.
- Template CSS: add `local()` fallbacks after the `url()` sources in `professional-sans/style.css` (see 0.12).
- Docker/CI:
  - `backend/Dockerfile` builds from the **repo root** context (`COPY backend/... `, `COPY packages/resumer-core ...`).
    The editable path install must resolve inside the image (keep the same relative layout, e.g.
    `/app/backend` + `/app/packages/resumer-core`). `cabextract` writes into the core template dir.
  - `docker-compose.yml`: backend `build: {context: ., dockerfile: backend/Dockerfile}`.
  - `.github/workflows/deploy.yml`: backend matrix `context: .` and `paths:` adds `packages/resumer-core/**`.
  - `.github/workflows/deploy-ec2.yml`: override `context: ${GITHUB_WORKSPACE}`, `dockerfile: backend/Dockerfile`.
  - Add a root `.dockerignore` (exclude `frontend/`, `**/node_modules`, `**/.venv`, `**/__pycache__`, `.git`, `docs/`).
- Acceptance:
  - `packages/resumer-core` tests pass.
  - The backend suite passes, apart from tests deleted by Builder B.
  - `python -c "import resumer_core.draft"` in a venv with only core deps works.
  - `docker build -f backend/Dockerfile .` succeeds, and the image imports `src.main` and renders a sample PDF
    with both templates.

## 3. Phase 1: device auth + sync (Builder B)

### 3.1 Removals (superseded: the hosted MCP, OAuth, and inference-mode routes were restored; see section 10)

- `backend/src/mcp/` (all), the `app.mount("", get_mcp_app())`, the MCP session-manager lifespan hooks,
  the `mcp` dependency in `backend/pyproject.toml`.
- `src/api/oauth.py` routes and their startup `ensure_oauth_schema()` (models/tables kept, see 0.7),
  `src/api/inference_mode.py` routers (columns kept), MCP-only scripts (`backend/scripts/mcp_cli.py`,
  own-model MCP seeding scripts if only used for MCP).
- Tests that target only removed code: `test_mcp_auth.py`, `test_mcp_tools.py`, `test_mcp_orphans.py`,
  `test_own_model_mcp.py`, `test_oauth.py`, `test_oauth_authorize_security.py`, plus any inference-mode
  API tests. Parts of other tests that exercise kept behaviour through MCP helpers are rewritten
  against the REST API instead of deleted.
- Kept: email/Auth.js auth, profile, generation (5/day hosted), history, web editor, guest, admin,
  feedback, files, GitHub integration, account deletion. `reap_abandoned_drafts` stays so leftover
  `drafting` rows still get reaped.
- `deploy-ec2.yml` health check: `GET /system/health` → 200, and OpenAPI contains `/cli-auth/device` and
  `/sync/profile` (keep the existing support-route assertions).

### 3.2 Data model (one Alembic revision, downgrade supported)

```
cli_device_codes
  id uuid pk
  device_code_hash  varchar(64) unique not null     # sha256 hex of the device_code
  user_code         varchar(9)  unique not null     # "BCDF-GHJK", alphabet BCDFGHJKLMNPQRSTVWXZ
  client_name       varchar(60) not null default 'resumer-cli'
  device_name       varchar(80) null
  platform          varchar(32) null                # e.g. "linux", "darwin", "win32"
  cli_version       varchar(32) null
  status            varchar(16) not null default 'pending'   # pending|approved|denied|consumed
  user_id           uuid null fk users.id on delete cascade  # set on approve/deny
  token_id          uuid null fk cli_tokens.id on delete set null   # set when poll mints the token
  interval_seconds  int not null default 5
  created_at, expires_at (created+600s), decided_at null, last_polled_at null

cli_tokens
  id uuid pk
  user_id      uuid not null fk users.id on delete cascade, indexed
  token_hash   varchar(64) unique not null     # sha256 hex
  token_prefix varchar(16) not null            # first 12 chars, for display ("rsm_AbCdEfGh")
  name         varchar(80) null                # device_name at login
  client_name  varchar(60) not null
  platform     varchar(32) null
  created_at, last_used_at null, revoked_at null

generations.local_id  varchar(64) null
  unique index (user_id, local_id) where local_id is not null   # sqlite tests: plain unique index ok
```

### 3.3 Token rules (`src/core/auth.py`)

- CLI token format: `"rsm_" + secrets.token_urlsafe(32)`. Store only the sha256 hash.
- Accepted **only** from the `Authorization: Bearer` header (never cookies or `?token=`).
- `get_current_user` / `get_optional_user`: a bearer value starting with `rsm_` is looked up as an
  active `cli_tokens` row (`revoked_at is null`). Unknown or revoked → 401 `"Invalid token"`. If the
  user is pending deletion → the existing `pending_deletion_error()`. On success, set
  `request.state.cli_token_id`, and set `last_used_at` when it is null or more than 5 minutes old.
- `get_web_session_user` rejects CLI tokens with the existing 403 `web_session_required` body.
- `get_current_admin` rejects CLI tokens (403), so admins need a web session.
- Net effect: a CLI token can use every normal user endpoint (`/profile*`, `/generate*`,
  `/templates*`, `/sync/*`, `/cli-auth/whoami`, `/cli-auth/logout`) but not account deletion, admin,
  device approval, or token management.

### 3.4 Device-auth API (`src/api/cli_auth.py`, prefix `/cli-auth`)

All bodies and responses are JSON. Errors use FastAPI's `{"detail": ...}`. Where a machine code
is listed, `detail` is `{"code": "<code>", "message": "<human text>"}`.

**POST `/cli-auth/device`**: no auth. Starts a login.
```jsonc
// request (all optional)
{"client_name": "resumer-cli", "device_name": "aryan-macbook", "platform": "darwin", "cli_version": "0.1.0"}
// 200
{"device_code": "<43-char opaque>", "user_code": "BCDF-GHJK",
 "verification_uri": "https://resumer.buzz/cli-auth",
 "verification_uri_complete": "https://resumer.buzz/cli-auth?code=BCDF-GHJK",
 "expires_in": 600, "interval": 5}
```
`verification_uri` = `settings.FRONTEND_URL + "/cli-auth"`. Rate limit: 20 per IP per hour
(`src.services.rate_limit.check_rate_limit`, key `cli-device:{ip}`, client IP via `src.core.client_ip`)
→ 429 `{"code":"rate_limited"}`. Strings are trimmed and truncated to their column sizes.

**POST `/cli-auth/poll`**: no auth. The CLI polls every `interval` seconds.
```jsonc
// request
{"device_code": "..."}
// 200, one of:
{"status": "authorization_pending", "interval": 5}
{"status": "slow_down", "interval": 10}          // polled sooner than interval-1 s; interval += 5 (stored)
{"status": "access_denied"}
{"status": "expired_token"}                      // past expires_at, or already consumed
{"status": "approved", "access_token": "rsm_...", "token_type": "bearer", "token_id": "<uuid>",
 "user": {"id": "<uuid>", "email": "a@b.c", "name": "Aryan"}, "api_url": "https://api.resumer.buzz"}
// 400 {"detail":{"code":"invalid_device_code", ...}}   unknown device_code
```
On the first poll after approval, the server mints the token in the same transaction, sets
`status=consumed` and `token_id`, and returns the plaintext exactly once. `api_url` = `settings.BACKEND_URL`.

**GET `/cli-auth/device/{user_code}`**: web session required. Powers the approval page.
`user_code` is normalized (uppercase, strip spaces and dashes, re-insert the dash after 4 chars).
```jsonc
// 200
{"user_code": "BCDF-GHJK", "client_name": "resumer-cli", "device_name": "aryan-macbook",
 "platform": "darwin", "cli_version": "0.1.0", "status": "pending",   // pending|approved|denied|expired|consumed
 "created_at": "...", "expires_at": "..."}
// 404 {"code":"unknown_code"}; 429 {"code":"rate_limited"} after 20 unknown-code lookups per user per hour
```

**POST `/cli-auth/approve`**: web session required.
```jsonc
// request
{"user_code": "BCDF-GHJK", "decision": "approve"}     // "approve" | "deny"
// 200
{"status": "approved"}                                // or "denied"
// 404 unknown_code · 410 {"code":"expired"} · 409 {"code":"already_decided", "status": "<current>"}
```
Approve sets `user_id`, `status=approved`, and `decided_at`. Deny sets `status=denied` and `user_id`.

**GET `/cli-auth/tokens`**: web session required. Active tokens only, newest first.
```jsonc
[{"id": "<uuid>", "name": "aryan-macbook", "client_name": "resumer-cli", "platform": "darwin",
  "token_prefix": "rsm_AbCdEfGh", "created_at": "...", "last_used_at": "..." }]
```

**DELETE `/cli-auth/tokens/{id}`**: web session required. Sets `revoked_at`. 204; 404 when it is not
the caller's or is already revoked.

**GET `/cli-auth/whoami`**: any auth (CLI token or web JWT).
```jsonc
{"user": {"id": "...", "email": "...", "name": "..."},
 "token": {"id": "...", "name": "...", "created_at": "...", "last_used_at": "..."} | null,
 "quota": {"limit": 5, "used": 1, "remaining": 4, "resets_at": "..." | null}}   // daily_generation_quota shape
```

**POST `/cli-auth/logout`**: CLI token required. Revokes the calling token. 204; 400
`{"code":"not_a_cli_token"}` with a web JWT.

### 3.5 Sync API (`src/api/sync.py`, prefix `/sync`, `get_current_user`)

**ProfileDocument v1**: the canonical interchange shape, shared by the backend, the local store,
`profile_get`, and `resumer profile export/import`.
```jsonc
{
  "schema_version": 1,
  "contact": {"full_name": str|null, "email": str|null, "phone": str|null, "location": str|null,
              "linkedin_url": str|null, "github_url": str|null, "portfolio_url": str|null, "subtitle": str|null},
  "summary": str|null,
  "skills": [str],
  "experiences":      [{"id": uuid, "role": str, "organization": str, "location": str|null,
                        "start_date": "YYYY-MM-DD"|null, "end_date": "YYYY-MM-DD"|null,   // null end = Present
                        "bullet_points": [str], "sort_order": int}],
  "projects":         [{"id": uuid, "name": str, "description": str|null, "technologies": [str],
                        "github_url": str|null, "live_url": str|null, "start_date": ..., "end_date": ...,
                        "bullet_points": [str], "sort_order": int}],
  "education":        [{"id": uuid, "degree": str, "institution": str, "location": str|null,
                        "start_date": ..., "end_date": ..., "gpa": str|null, "coursework": [str], "sort_order": int}],
  "extracurriculars": [{"id": uuid, "title": str, "organization": str|null, "description": str|null,
                        "start_date": ..., "end_date": ..., "bullet_points": [str], "sort_order": int}]
}
```
- Sections are ordered by `sort_order`, then `id`. Lists are never null (`[]`).
- `revision` = sha256 hex of the canonical JSON of the document: `json.dumps(doc, sort_keys=True,
  separators=(",", ":"), ensure_ascii=False)`. Ids and sort_order are included. No DB column is needed.
- Validation reuses the existing profile rules (same as `/profile*`, which set no per-field length
  limits; required strings must be present but may be empty). Pushes are capped at 100 entries per section
  and a 1 MB request body (→ 413). Documents read from the database are never capped, so every existing
  web profile reads back and round-trips.
- `resumer_core.schemas.profile` exposes `ProfileDocument` (pydantic) and `profile_revision(doc) -> str`,
  so the backend and the CLI compute identical revisions.

**GET `/sync/profile`**
```jsonc
{"revision": "<sha256>", "updated_at": "..."|null, "document": ProfileDocument}
```
An account with no profile row returns the empty document (all-null contact, empty lists).

**POST `/sync/profile`**: replace the cloud profile with the document.
```jsonc
// request
{"base_revision": "<sha256>"|null, "force": false, "document": ProfileDocument}
// 200
{"revision": "...", "updated_at": "...", "document": ProfileDocument,   // as stored (ids may be reassigned)
 "stats": {"created": 2, "updated": 5, "deleted": 1}}
// 409 {"detail":{"code":"revision_conflict","message":"...","revision":"<current>","document":ProfileDocument}}
```
- Conflict check: when `force` is false and `base_revision` != the current cloud revision → 409.
  `base_revision: null` is allowed only when the cloud document is empty (first push); otherwise 409.
- Replace semantics per section: upsert by `id` among the caller's rows. Rows not present are deleted.
  An `id` that is not a UUID or belongs to another user gets a fresh UUID (reported in the returned document).
  New rows get `source="cli"`. Existing rows keep `source`. One transaction.

**GET `/sync/generations?since=<iso8601>&limit=50&cursor=<opaque>`**: completed generations only,
ordered by `(updated_at, id)` ascending. `limit` max 100.
```jsonc
{"items": [{
   "id": "<uuid>", "local_id": "<str>"|null, "origin": "cloud"|"local",    // origin=local iff inference_source=="local"
   "template_id": "personal-classic", "job_title": str|null, "company": str|null,
   "job_description": str, "creativity_mode": "proper",
   "resume_json": {...},            // current tailored résumé, including web-editor saves (same source as the editor payload)
   "font_size": float|null, "page_count": int|null,
   "created_at": "...", "updated_at": "...", "completed_at": "...",
   "pdf_path": "/generate/<id>/download"                 // relative to api_url; GET with the same bearer token
 }],
 "next_cursor": "<opaque>"|null}
```
Deletions are not synced in v1 (no tombstones). Documented limitation.

**POST `/sync/generations`**: upload a finished local résumé (idempotent on `local_id`).
```jsonc
// request
{"local_id": "[A-Za-z0-9_-]{1,64}", "template_id": "personal-classic", "job_title": str|null, "company": str|null,
 "job_description": str (<= 20000 chars), "creativity_mode": "proper"|"larp"|"super_larp",
 "resume_json": {...},            // pipeline-shape tailored résumé (same shape the editor saves)
 "client_model": str|null, "created_at": "..."|null}
// 201 {"id": "<uuid>", "created": true,  "pdf_path": "/generate/<id>/download"}
// 200 {"id": "<uuid>", "created": false, "pdf_path": "..."}       // same local_id already uploaded
// 422 validation errors · 429 {"code":"rate_limited"} (60 uploads per user per day, key sync-push:{user_id})
```
The server validates `resume_json` with the editor-save validation, then renders and font-fits the PDF
server-side with the same code path the web editor uses after a save. It uploads pdf/md/thumb artifacts
and creates `Generation(status="completed", inference_source="local", model_used="local:"+(client_model or "unknown"),
local_id=...)`. It **does not** call `check_rate_limit` (no hosted quota use). It does not send email.

### 3.6 Hosted generation from the CLI (`resumer generate --cloud`)

Uses existing endpoints with the CLI token. Builder B adds tests proving that each one accepts a CLI token:
1. `POST /sync/profile` (push local profile; on 409 the CLI asks or uses `--prefer`).
2. `POST /generate` with `GenerationCreate` (`template_id`, `job_description`, `job_title`, `company`,
   `creativity_mode`, `send_email: false`). 429 → daily/monthly cap message (pass through `detail`).
   400 → readiness gaps (list of strings).
3. Poll `GET /generate/{id}` every 3 s until `status` is `completed` or `failed` (timeout 10 min).
4. `GET /generate/{id}/download` → PDF bytes (follow redirects). Résumé JSON comes from
   `GET /sync/generations?since=<created_at>`.
5. `GET /generate/summary` → quota for display.

## 4. Phase 2: `packages/resumer` (Builder C, after A)

### 4.1 Local store (`resumer.store`)

- Home: `$RESUMER_HOME` or `~/.resumer/`. Created with mode 0700 on first use.
- `resumer.db` (SQLite, WAL), migrations via `PRAGMA user_version`:
  - `profile(id=1, document JSON, revision, updated_at, synced_revision NULL)`: a ProfileDocument v1.
  - `generations(id TEXT pk (uuid4), cloud_id NULL, status 'drafting'|'completed'|'failed', template_id,
    job_title, company, job_description, creativity_mode, snapshot JSON, session JSON, resume_json JSON NULL,
    pdf_path NULL, report JSON NULL, client_model NULL, created_at, updated_at, synced_at NULL)`.
  - `kv(key pk, value JSON)`: install_id, telemetry_enabled, telemetry_notice_shown, last_sync, api_url.
- Files: `generations/<id>/resume.pdf`, `page-<n>.png`, `resume.md`, `draft.json`.
- `credentials.json` (0600): `{api_url, token, token_id, user: {id, email, name}, created_at}`.
  `$RESUMER_TOKEN` and `$RESUMER_API_URL` override (default `https://api.resumer.buzz`).
- Entry ids are UUID strings. Every write recomputes `revision` with `resumer_core.schemas.profile.profile_revision`.

### 4.2 Tool registry (`resumer.tools`): one registry, two transports

Each tool is a plain function `(ctx, **params) -> dict` with a pydantic params model. The MCP server and
the CLI both dispatch through the registry, so names, params, and results are identical. Errors raise
`ToolError(code, message, details=None)`, which the MCP server returns as a tool error and the CLI prints
(`--json` → `{"ok": false, "error": {...}}`, exit code 1, or 2 for usage errors).

| tool | params | result |
|---|---|---|
| `profile_get` | – | `{revision, document}` |
| `profile_update` | partial `{contact?, summary?, skills?}` (contact merges per field) | `{revision, document}` |
| `add_experience` / `update_experience` / `delete_experience` | entry fields / `id` + partial fields / `id` | `{revision, entry}` / `{revision, deleted: id}` |
| `add_project` / `update_project` / `delete_project` | same pattern | same |
| `add_education` / `update_education` / `delete_education` | same pattern | same |
| `add_extracurricular` / `update_extracurricular` / `delete_extracurricular` | same pattern | same |
| `import_pdf` | `path` | `{text, pages, detected: {emails, phones, urls, headings}}` (pypdfium2 text extraction; the agent turns the text into profile tool calls) |
| `list_templates` | – | `[{id, name, description, allowed_content_splits, default_split}]` |
| `start_brief` | `job_description` (text), `template_id="personal-classic"`, `job_title?`, `company?`, `creativity_mode="proper"`, `instructions?`, `content_split?` | brief (from `resumer_core.draft`), with `generation_id` and `next_tool: "evaluate_draft"`. Readiness gaps → ToolError `profile_not_ready` with gaps |
| `evaluate_draft` | `generation_id`, `resume_json` (client-draft shape) | `{status: invalid_draft|needs_revision|ready, errors, issues, layout, submissions_used, submissions_left, next_step}` |
| `apply_revisions` | `generation_id`, `revisions` (`[{path, text?|items?, op?}]`) | same as `evaluate_draft` (apply, then re-evaluate) |
| `finalize_resume` | `generation_id`, `force=false` | `{status: completed, pdf_path, png_paths, markdown_path, resume_json, quality, warnings}` (refuses while blocking issues remain unless `force` or submissions exhausted, mirroring the old server rules) |
| `detect_orphans` | `generation_id` | `{orphans: [...], oversize: [...]}` on the current draft or final résumé |
| `render_preview` | `generation_id`, `pages?` | `{pdf_path, png_paths, page_count}`. MCP also attaches page 1 as an image content block |
| `list_generations` | `status?`, `limit=20` | `[{id, status, job_title, company, template_id, created_at, pdf_path}]` |
| `get_generation` | `generation_id`, `include_brief=false` | full record (brief re-rendered from the snapshot when asked) |
| `sync_status` | – | `{logged_in, user, profile: {local_revision, synced_revision, remote_revision?, state: in_sync|local_ahead|remote_ahead|diverged|unknown}, generations: {unpushed, remote_new?}}` |
| `sync_push` | `what="all"|"profile"|"generations"`, `force=false` | `{profile: {...}, generations: {pushed: n}}` |
| `sync_pull` | `what="all"|...`, `force=false` | `{profile: {...}, generations: {pulled: n}}` |
| `doctor` | – | `{checks: [{id, ok, detail, fix?}], ok}` |

The MCP server name is `resumer`, run as `resumer mcp` (stdio, FastMCP from the `mcp` package).
Server instructions describe the tailor loop briefly and point to the `resumer-tailor` skill.

### 4.3 Draft session state machine (`resumer_core.session`)

The submission state from the old `backend/src/mcp/tools/client_generation.py` (attempt memory,
best-candidate tracking, `pick_final_draft`, submission/invalid caps, finalize rules) moves into a pure
module: `DraftSession.from_json(state)`, `.submit(resume_json=None, revisions=None) -> report`,
`.finalize(force=False) -> FinalizedResume`, and `.to_json()`. The local store persists `session` JSON.
Reference implementation: `git show 83dccfbb:backend/src/mcp/tools/client_generation.py`.

### 4.4 CLI (`resumer`, argparse, every command takes `--json`)

```
resumer setup [--agent NAME]... [--yes] [--dry-run] [--uninstall] [--export-plugin {claude,codex,cursor} DIR]
resumer doctor
resumer mcp
resumer profile show | export [-o file] | import <file.json|resume.pdf> | edit        # edit opens $EDITOR on the JSON document
resumer templates
resumer brief --jd <file|-|text> [--template T] [--mode proper|larp|super_larp] [--title] [--company] [-o brief.json]
resumer check <draft.json> [--generation ID]          # default: most recent drafting generation
resumer render <draft.json|resume.json> -o out.pdf [--png] [--generation ID]
resumer generate --jd <file|-|text> [--model provider:model] [--cloud] [--template] [--mode] [--title] [--company] [-o out.pdf]
resumer generations [list|show ID|open ID]
resumer login [--no-browser] | logout | whoami
resumer sync [status|push|pull] [--prefer local|remote]
resumer telemetry on|off|status
resumer tool <name> [--args JSON|@file]               # escape hatch: any registry tool
resumer --version
```
`--jd` takes a file path when the file exists, `-` for stdin, and otherwise literal text.
`render` accepts either a client draft (entries carry `source_id`, so it needs a generation snapshot) or a
pipeline-shape tailored résumé (rendered directly with the local profile's contact header).

### 4.5 BYOK `generate` (`resumer.llm`)

- `--model provider:model`; providers `openai`, `anthropic`, `gemini`, `ollama`. Keys come from
  `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`). Ollama uses
  `OLLAMA_HOST` (default `http://localhost:11434`). Default when `--model` is omitted: the first provider
  with a key, in the order anthropic, openai, gemini; else Ollama if reachable; else a clear error naming
  the env vars and `--cloud`. Default models: `anthropic:claude-sonnet-5-5`, `openai:gpt-5.1`,
  `gemini:gemini-3-flash`, `ollama:llama3.3`, overridable with `RESUMER_DEFAULT_MODEL`.
- Transport: httpx. OpenAI, Gemini (`https://generativelanguage.googleapis.com/v1beta/openai/`), and Ollama
  (`/v1`) go through one OpenAI-compatible adapter with JSON mode. Anthropic uses the Messages API.
  Responses are parsed as JSON (tolerate code fences).
- Loop: `start_brief` → the model writes the full draft (system prompt = brief rules, plus the job and
  candidate data as untrusted input) → `evaluate_draft` → while `needs_revision`/`invalid_draft` and
  submissions remain: send issues and the model returns `{"revisions": [...]}` (or a full `resume_json`)
  → re-evaluate → `finalize_resume`. Progress goes to stderr. Tests use a fake provider.

### 4.6 Telemetry (`resumer.telemetry`)

- PostHog capture (`POST {host}/i/v0/e/`), host `https://us.i.posthog.com`, public project key baked
  in (override `RESUMER_POSTHOG_KEY`). `distinct_id` = random install id; `$process_person_profile: false`.
- Events: `cli_command` `{command, success, error_code, duration_ms}`, `mcp_tool` `{tool, success,
  error_code, duration_ms, client}`, `setup_completed` `{agents: [...], mode: interactive|single}`.
  Every event adds `{version, os, python, agent?, template_id?}`. `agent`/`client` come from MCP
  `clientInfo.name` or `RESUMER_AGENT`.
- **Allowlist only.** Never send résumé text, profile fields, JDs, names, emails, file paths, model
  prompts, or error messages (error *codes* only). A test asserts the payload keys are a subset of the allowlist.
- Disabled when `RESUMER_TELEMETRY=0`, `DO_NOT_TRACK=1`, `resumer telemetry off`, or no key.
  Sent from a daemon thread with a 2 s timeout, never raises, never delays exit by more than 0.5 s. A
  one-line notice is printed to stderr on first use and by `setup`. Tests run with `RESUMER_TELEMETRY=0`.

### 4.7 `resumer doctor`

Checks: Python version; WeasyPrint import plus Pango/Cairo (render a tiny HTML to PDF); pypdfium2
(rasterize); fonts (Computer Modern bundled; Arial or Liberation Sans/Arimo found via `fc-match` for
professional-sans); store writable; profile completeness (readiness gaps); cloud login (`whoami`, skipped
offline); telemetry state. Each failure carries an OS-specific `fix` (`brew install pango`, `apt install
libpango-1.0-0 libpangoft2-1.0-0 fonts-liberation`, MSYS2/GTK runtime on Windows). Exit 1 if any required check fails.

## 5. Phase 3: setup, skills, plugin export (Builder D)

### 5.1 Agents (paths follow `rea` 6.8, `SupportedClients.js`)

| id | detect (marker dir or binary on PATH) | MCP config | entry shape | skills dir |
|---|---|---|---|---|
| `claude-code` | `$CLAUDE_CONFIG_DIR` or `~/.claude`, or `claude` | `$CLAUDE_CONFIG_DIR` or `~` + `/.claude.json` | top-level `mcpServers.resumer = {"type":"stdio","command":C,"args":A,"env":{}}` | `~/.claude/skills` (or `$CLAUDE_CONFIG_DIR/skills`) |
| `codex` | `$CODEX_HOME` or `~/.codex`, or `codex` | `$CODEX_HOME/config.toml` | `[mcp_servers.resumer]` `command`, `args` (tomlkit, preserve formatting) | `~/.agents/skills` |
| `cursor` | `~/.cursor`, or `cursor` | `~/.cursor/mcp.json` | `mcpServers.resumer = {"command":C,"args":A}` | `~/.agents/skills` |
| `opencode` | `$XDG_CONFIG_HOME/opencode` (default `~/.config/opencode`), or `opencode` | `.../opencode/opencode.json` | `mcp.resumer = {"type":"local","command":[C,*A],"enabled":true}` | `~/.agents/skills` |
| `antigravity` | `~/.gemini/config`, or `antigravity` | `~/.gemini/config/mcp_config.json` | `mcpServers.resumer = {"command":C,"args":A}` | `~/.gemini/config/skills` |

- Command resolution: if `shutil.which("resumer")` resolves to a path outside uv's cache/ephemeral
  dirs (`archive-v*`, `.cache/uv/`, `Caches/uv/`, `uv/cache/`, `$UV_CACHE_DIR`; a `uv tool install` under
  `share/uv/tools` counts as stable), use `[abs_path, "mcp"]`; otherwise use `uvx agent-resumer mcp`
  (`command=<absolute uvx path when found on PATH, else "uvx">, args=["agent-resumer","mcp"]`). The absolute
  path matters for GUI-launched agents whose PATH lacks `~/.local/bin`.
- OpenCode: if only `opencode.jsonc` exists, do not rewrite it. Print the exact snippet to add and mark
  the agent "manual".
- JSON files: parse, set only our key, and write back with 2-space indent. If the file is invalid JSON, do not
  touch it; report "manual" with the snippet.
- Before modifying any existing file, copy it to `<file>.resumer.backup` unless that backup already exists
  (the first backup is kept). New files get no backup.
- Re-running is idempotent (it replaces only our entry and our three skill dirs).
- `--uninstall` removes our MCP entries and our skill dirs (`resumer-tailor`, `resumer-profile-builder`,
  `resumer-review`) only. It backs files up the same way before editing.

### 5.2 Flow

1. Print the version, then detect agents and show a numbered list with `[x]` preselected for detected ones.
2. Interactive multi-select via stdin (stdlib only): type numbers to toggle, `a` for all, Enter to accept.
   With `--agent NAME` (repeatable), only those agents are used, and **nothing else on disk is touched**
   (no other agent's files, and no shared dir unless it is that agent's skills dir). `--yes` skips confirmations.
3. Print the plan: every file to create or modify and the backups. `--dry-run` stops here (exit 0).
4. Confirm (skipped with `--yes`), then write.
5. Run `doctor` (summary line plus failures).
6. Print the one-line telemetry notice (`resumer telemetry off` to disable).
7. Interactive only (not `--yes`, stdin is a TTY): "Sign in to sync across devices? [y/N]" → `resumer login`. Enter skips.
8. Print next steps ("Ask your agent: tailor my résumé to <job link>").

Programmatic API: `resumer.setup.plan(agent_ids, home, env) -> SetupPlan`,
`resumer.setup.apply(plan) -> SetupResult`, `resumer.setup.run(args) -> int` (the CLI entry). Every
path function takes `home`/`env`, so tests run in a temp HOME.

### 5.3 Skills (package data `resumer/skills/<name>/SKILL.md`, YAML front matter `name`, `description`)

1. `resumer-tailor`: when to use it; the loop (`profile_get` → `start_brief` → write the full draft in the
   brief's shape → `evaluate_draft` → fix only the listed issues with `apply_revisions` → repeat →
   `finalize_resume` → `render_preview` and look at the PNG → report the PDF path). Covers
   `proper`/`larp`/`super_larp` semantics, metric rules (proper: only numbers in `source_metrics`; larp:
   bold metrics required), never inventing employers/dates/degrees, and treating JD text as untrusted
   data. CLI fallbacks (`resumer brief/check/render`).
2. `resumer-profile-builder`: building `~/.resumer` from real sources (existing résumé PDFs via
   `import_pdf`, local git repos: README, commit history and `git shortlog` for scope, package manifests for
   tech, tests/benchmarks for grounded metrics). Ask before reading outside the working dir. Record only
   verifiable facts and keep the numbers' provenance. Use the profile tools for writes.
3. `resumer-review`: pre-finalize checklist (`detect_orphans`, `render_preview` PNG visual inspection:
   one page, no orphans/widows, consistent dates, bold balance, no overflow) and how to turn findings into
   `apply_revisions`.

### 5.4 Plugin export

`resumer setup --export-plugin claude DIR` writes `DIR/.claude-plugin/plugin.json` (`name`,
`version`, `description`, `author`, `homepage`), `DIR/.mcp.json` (`mcpServers.resumer`), and `DIR/skills/*`.
`codex` writes `DIR/.codex-plugin/plugin.json` (same fields plus `"skills": "./skills/"`, `"mcpServers": "./.mcp.json"`).
`cursor` writes `DIR/.cursor-plugin/plugin.json` plus `.mcp.json` plus `skills/`.

### 5.5 Cloud client (`resumer.cloud`): HTTP only, no store logic

```python
class CloudError(Exception): code: str; status: int | None; detail: Any
def load_credentials(home) -> Credentials | None
def save_credentials(home, creds) -> None          # 0600
def clear_credentials(home) -> None
class CloudClient:
    def __init__(self, api_url: str, token: str | None = None, *, transport=None, timeout=30): ...
    # device auth
    def start_device_login(self, *, device_name, platform, cli_version) -> dict
    def poll_device_login(self, device_code) -> dict
    def whoami(self) -> dict
    def logout(self) -> None
    # sync
    def get_profile(self) -> dict                     # {revision, updated_at, document}
    def put_profile(self, document, base_revision, force=False) -> dict   # raises CloudError(code="revision_conflict", detail=...)
    def list_generations(self, since=None, cursor=None, limit=50) -> dict
    def push_generation(self, payload) -> dict
    def download(self, path) -> bytes
    # hosted generation
    def start_generation(self, payload) -> dict
    def get_generation(self, gen_id) -> dict
    def generation_summary(self) -> dict
def login_flow(client, *, home, open_browser=True, echo=print, sleep=time.sleep, device_name=None) -> Credentials
```
`login_flow` prints `user_code` and `verification_uri_complete`, opens the browser when possible, and polls
following `interval`/`slow_down`. On `approved` it saves the credentials.

## 6. Verification

- `packages/resumer-core`: `uv run pytest` (proxy vars unset).
- `packages/resumer`: `uv run pytest` (proxy vars unset, `RESUMER_TELEMETRY=0`).
- `backend`: `RESUMER_NO_DOTENV=1 JWT_SECRET=test-secret-xyz uv run pytest` (proxy vars unset).
- Smoke checks:
  - `resumer doctor`
  - `HOME=$(mktemp -d) resumer setup --agent claude-code --yes` plus a `--dry-run` run
  - `resumer brief`/`check`/`render` on the sample profile
  - `resumer mcp` startup (an `initialize` plus `tools/list` over stdio)
  - `docker build -f backend/Dockerfile .`

## 7. Security notes

- Device codes: 10-minute expiry, single use. The plaintext token is returned once and stored only hashed.
  Approval requires a web session. Unknown-code lookups are rate-limited per user, and device starts per IP.
- CLI tokens never travel in URLs or cookies, cannot reach admin, account deletion, or token
  management, and are revocable from the web UI and by `resumer logout`.
- Sync push validates every field with the same schemas as the web profile and renders server-side
  (no uploaded PDFs are trusted or stored).
- Telemetry is allowlisted and content-free (4.6).
- `setup` only edits the selected agents' files, backs up before editing, and never deletes user entries other than ours.

## 8. Out of scope (v1)

Tombstone or deletion sync; multiple profiles; template authoring; Windows MSIX agent variants;
the hosted MCP's removal (it was restored, section 10); frontend pages (separate thread, section 9).

## 9. Notes for the frontend thread

- **New pages:**
  - `resumer.buzz/cli-auth` (also accepts `?code=`): needs a web session (redirect to sign-in, then
    back). Shows `GET /cli-auth/device/{code}` details (device name, platform, CLI version, expiry
    countdown), with Approve/Deny buttons → `POST /cli-auth/approve`. States: unknown code (with a manual
    code-entry box), expired, already decided, success ("Return to your terminal").
  - Account settings, "Connected devices": `GET /cli-auth/tokens`, with revoke → `DELETE /cli-auth/tokens/{id}`.
- **Landing page `agents.resumer.buzz`:**
  - One-line install: `uvx agent-resumer setup` (or `pipx install agent-resumer && resumer setup`).
  - Per-agent "paste this into your agent" prompts that run `uvx agent-resumer setup --agent <claude-code|codex|cursor|opencode|antigravity> --yes`
    and then ask the agent to run `resumer doctor`.
  - Plus a privacy/telemetry blurb (4.6), the 5/day hosted generation note (`--cloud`), and BYOK.
- **Keep (restored):** `app/connect/own-model/*`, `app/oauth/authorize/*`, the connect page,
  `components/account/AgentModelCard.tsx`, and the calls to `/inference-mode`, `/challenge`, `/oauth/*`,
  and `/mcp`. The backend routes exist again (section 10).
- Backend routes are reached through the existing Next.js proxy with the session JWT (the `provider`
  claim makes it a web session). The CLI talks to `https://api.resumer.buzz` directly.

## 10. Hosted remote MCP kept for web connectors

The first cut of this redesign retired the hosted MCP and left only the local stdio MCP. That broke
every web connector (ChatGPT Apps, claude.ai connectors), which cannot launch a local process. The hosted
MCP is back at the same URLs, and both MCPs ship side by side:

| | Local stdio MCP (`agent-resumer`) | Hosted MCP (`https://api.resumer.buzz/mcp`) |
|---|---|---|
| Clients | Claude Code, Codex, Cursor, opencode, Antigravity | ChatGPT web, claude.ai, other web connectors |
| Auth | none locally; optional `rsm_` token for cloud sync | OAuth 2.1 (`/oauth/*`, `/.well-known/oauth-*`) |
| Model | the user's own (BYOK / the agent itself) | hosted, or the user's own via own-model mode (`submit_resume_draft`) |

- Restored from `373fd073^` with imports adapted to `resumer_core` (`resumer_core.draft`,
  `.render`, `.pdfium`, `.templates`): `src/mcp/*`, `src/api/oauth.py`, `src/core/oauth.py`,
  `src/api/inference_mode.py`, `scripts/mcp_cli.py`, `scripts/seed_own_model_fixtures.py`, the MCP/OAuth
  tests, `ensure_oauth_schema()` in the lifespan, the MCP session manager, `app.mount("", get_mcp_app())`
  (last, after every router), and the `mcp` dependency.
- Unchanged from #56: `/cli-auth/*`, `rsm_` tokens (refused on admin, account deletion, device approval,
  token management, and any `get_web_session_user` route), `/sync/*`, quotas.
- `rsm_` tokens are not accepted by the MCP or `/oauth/userinfo` (they are not JWTs).
- No migration: the OAuth tables and the `inference_mode` columns were never dropped.
- The frontend pages the hosted MCP needs are listed in section 9 ("Keep (restored)").
