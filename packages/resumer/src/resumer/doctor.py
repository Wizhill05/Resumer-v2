"""Environment, PDF rendering, font, store, profile, and cloud diagnostics (`resumer doctor`)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Mapping

from resumer.cloud import CloudClient, CloudError, load_credentials, resolve_resumer_home
from resumer.telemetry import telemetry_status
from resumer_core import templates_dir
from resumer_core.layout import select_viable_split, split_availability
from resumer_core.schemas.profile import ProfileDocument
from resumer_core.templates import TemplateRegistryService

if TYPE_CHECKING:
    from resumer.store import LocalStore

MIN_DISTINCT_SKILLS = 3


def _pango_fix() -> str:
    if sys.platform == "darwin":
        return "brew install pango"
    if sys.platform.startswith("win"):
        return "Install the GTK3 / MSYS2 runtime for WeasyPrint: https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#windows"
    return "sudo apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b"


def _fonts_fix() -> str:
    if sys.platform == "darwin":
        return "brew install --cask font-liberation-sans"
    if sys.platform.startswith("win"):
        return "Ensure Arial is installed in Windows Fonts."
    return "sudo apt-get install -y fonts-liberation"


def _has_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _project_usable(project: Any) -> bool:
    name = getattr(project, "name", None)
    desc = getattr(project, "description", None)
    bullets = getattr(project, "bullet_points", None) or []
    return _has_text(name) and (_has_text(desc) or any(_has_text(b) for b in bullets))


def _experience_usable(exp: Any) -> bool:
    role = getattr(exp, "role", None)
    org = getattr(exp, "organization", None)
    bullets = getattr(exp, "bullet_points", None) or []
    return _has_text(role) and _has_text(org) and any(_has_text(b) for b in bullets)


def assess_local_profile(doc: ProfileDocument) -> dict[str, Any]:
    """Evaluate local ProfileDocument against the same readiness rules as the backend."""
    contact = doc.contact
    gaps: list[dict[str, str]] = []

    if not _has_text(contact.full_name):
        gaps.append({"field": "full_name", "message": "Add your full name."})
    if not _has_text(contact.email):
        gaps.append({"field": "email", "message": "Add a contact email."})
    if not any(_has_text(u) for u in (contact.github_url, contact.linkedin_url, contact.portfolio_url)):
        gaps.append(
            {
                "field": "professional_link",
                "message": "Add a GitHub, LinkedIn, or portfolio link.",
            }
        )

    seen_skills: dict[str, str] = {}
    for skill in doc.skills:
        if _has_text(skill):
            seen_skills.setdefault(skill.strip().casefold(), skill.strip())
    if len(seen_skills) < MIN_DISTINCT_SKILLS:
        gaps.append(
            {
                "field": "skills",
                "message": f"Add {MIN_DISTINCT_SKILLS - len(seen_skills)} more distinct skill(s).",
            }
        )

    usable_projects = [p for p in doc.projects if _project_usable(p)]
    usable_experiences = [e for e in doc.experiences if _experience_usable(e)]

    templates = TemplateRegistryService.list_templates()
    fits_any_split = False
    for tmpl in templates:
        avail = split_availability(tmpl, len(usable_projects), len(usable_experiences))
        if select_viable_split(avail, tmpl.default_content_split) is not None:
            fits_any_split = True
            break

    if not fits_any_split:
        gaps.append(
            {
                "field": "content_split",
                "message": (
                    "Add usable projects or experiences to satisfy at least one template split "
                    f"(currently {len(usable_experiences)} usable experiences, {len(usable_projects)} usable projects)."
                ),
            }
        )

    return {
        "is_ready": len(gaps) == 0,
        "gaps": gaps,
        "skills_count": len(seen_skills),
        "usable_projects": len(usable_projects),
        "usable_experiences": len(usable_experiences),
    }


def _check_python() -> dict[str, Any]:
    ok = sys.version_info >= (3, 11)
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    check: dict[str, Any] = {
        "id": "python",
        "ok": ok,
        "required": True,
        "detail": f"Python {ver}",
    }
    if not ok:
        check["fix"] = "Install Python 3.11 or newer."
    return check


def _check_weasyprint_and_pdfium() -> tuple[dict[str, Any], dict[str, Any]]:
    pdf_bytes: bytes | None = None
    try:
        import weasyprint  # type: ignore[import-untyped]

        pdf_bytes = weasyprint.HTML(string="<html><body><p>ok</p></body></html>").write_pdf()
        if not pdf_bytes or not pdf_bytes.startswith(b"%PDF"):
            raise RuntimeError("WeasyPrint returned invalid PDF output")
        wp_check: dict[str, Any] = {
            "id": "weasyprint",
            "ok": True,
            "required": True,
            "detail": f"WeasyPrint {getattr(weasyprint, '__version__', 'ok')} (Pango/Cairo ok)",
        }
    except Exception as exc:
        wp_check = {
            "id": "weasyprint",
            "ok": False,
            "required": True,
            "detail": f"WeasyPrint/Pango check failed: {type(exc).__name__}: {exc}",
            "fix": _pango_fix(),
        }

    try:
        from resumer_core.pdfium import open_pdf

        if pdf_bytes is None:
            raise RuntimeError("Skipped PDF rasterization because WeasyPrint failed")
        with open_pdf(pdf_bytes) as doc:
            if len(doc) < 1:
                raise RuntimeError("Rendered PDF has 0 pages")
            with closing(doc[0]) as page:
                with closing(page.render(scale=1.0)) as bitmap:
                    with bitmap.to_pil() as img:
                        _ = img.size
        pdfium_check: dict[str, Any] = {
            "id": "pypdfium2",
            "ok": True,
            "required": True,
            "detail": "pypdfium2 PDF rasterization ok",
        }
    except Exception as exc:
        pdfium_check = {
            "id": "pypdfium2",
            "ok": False,
            "required": True,
            "detail": f"pypdfium2 check failed: {type(exc).__name__}: {exc}",
            "fix": "Reinstall pypdfium2 and Pillow in the resumer environment.",
        }

    return wp_check, pdfium_check


def _fc_match_sans() -> str | None:
    fc_match = shutil.which("fc-match")
    if not fc_match:
        return None
    for candidate in ("Arial", "Liberation Sans", "Arimo"):
        try:
            proc = subprocess.run(
                [fc_match, "-f", "%{family}\n", candidate],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            family = proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else ""
            if any(target.lower() in family.lower() for target in ("arial", "liberation sans", "arimo")):
                return family
        except Exception:
            continue
    return None


def _check_fonts() -> dict[str, Any]:
    tdir = templates_dir()
    cm_dir = tdir / "personal-classic" / "fonts"
    cm_bundled = cm_dir.exists() and any(cm_dir.glob("*.ttf"))
    arial_dir = tdir / "professional-sans" / "fonts"
    arial_bundled = (arial_dir / "Arial.TTF").exists()

    sans_face: str | None = "Arial (bundled)" if arial_bundled else _fc_match_sans()
    if sans_face is None and sys.platform in ("darwin", "win32"):
        sans_face = "Arial (system)"

    if not cm_bundled:
        return {
            "id": "fonts",
            "ok": False,
            "required": True,
            "detail": "Bundled Computer Modern fonts missing from personal-classic template.",
            "fix": "Reinstall the resumer-core package.",
        }

    if sans_face is None:
        return {
            "id": "fonts",
            "ok": False,
            "required": False,
            "detail": "Computer Modern bundled; no Arial / Liberation Sans / Arimo found for professional-sans.",
            "fix": _fonts_fix(),
        }

    return {
        "id": "fonts",
        "ok": True,
        "required": True,
        "detail": f"Computer Modern bundled; professional-sans using {sans_face}",
    }


def _check_store(
    store: LocalStore | None,
    home: Path | str | None,
    env: Mapping[str, str],
) -> tuple[dict[str, Any], ProfileDocument | None]:
    from resumer.store import LocalStore

    resolved_home = resolve_resumer_home(home, env)
    created_store = False
    active_store = store
    try:
        if active_store is None:
            active_store = LocalStore(resolved_home, env=env)
            created_store = True
        probe = active_store.home / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        stored = active_store.get_profile()
        return (
            {
                "id": "store",
                "ok": True,
                "required": True,
                "detail": f"Store writable at {active_store.home}",
            },
            stored.document,
        )
    except Exception as exc:
        return (
            {
                "id": "store",
                "ok": False,
                "required": True,
                "detail": f"Store at {resolved_home} is not writable: {exc}",
                "fix": f"Check permissions on {resolved_home} or set RESUMER_HOME to a writable directory.",
            },
            None,
        )
    finally:
        if created_store and active_store is not None:
            active_store.close()


def _check_profile(doc: ProfileDocument | None) -> dict[str, Any]:
    if doc is None:
        return {
            "id": "profile",
            "ok": False,
            "required": False,
            "detail": "Profile could not be read.",
        }
    assessment = assess_local_profile(doc)
    if assessment["is_ready"]:
        return {
            "id": "profile",
            "ok": True,
            "required": False,
            "detail": (
                f"Profile ready ({assessment['usable_experiences']} experiences, "
                f"{assessment['usable_projects']} projects, {assessment['skills_count']} skills)"
            ),
        }
    gap_msgs = "; ".join(g["message"] for g in assessment["gaps"][:3])
    return {
        "id": "profile",
        "ok": False,
        "required": False,
        "detail": f"Profile incomplete: {gap_msgs}",
        "fix": "Run `resumer profile import <resume.pdf>` or ask your agent to populate your profile.",
    }


def _check_cloud(
    home: Path | str | None,
    env: Mapping[str, str],
    cloud_client_factory: Callable[[], CloudClient] | None = None,
) -> dict[str, Any]:
    creds = load_credentials(home, env=env)
    if creds is None:
        return {
            "id": "cloud",
            "ok": True,
            "required": False,
            "detail": "Not signed in (local-only mode; run `resumer login` to sync)",
        }

    client = (
        cloud_client_factory()
        if cloud_client_factory is not None
        else CloudClient(api_url=creds.api_url, token=creds.token, timeout=3.0)
    )
    try:
        info = client.whoami()
        email = (info.get("user") or {}).get("email") or creds.user.get("email") or "authenticated"
        return {
            "id": "cloud",
            "ok": True,
            "required": False,
            "detail": f"Signed in as {email} ({creds.api_url})",
        }
    except CloudError as exc:
        if exc.code == "network_error":
            return {
                "id": "cloud",
                "ok": True,
                "required": False,
                "detail": f"Offline (skipped cloud check for {creds.api_url})",
            }
        return {
            "id": "cloud",
            "ok": False,
            "required": False,
            "detail": f"Cloud auth failed ({exc.code})",
            "fix": "Run `resumer login` to refresh your CLI token.",
        }
    finally:
        client.close()


def _check_telemetry(
    store: LocalStore | None,
    env: Mapping[str, str],
) -> dict[str, Any]:
    enabled, reason = telemetry_status(store, env=env)
    return {
        "id": "telemetry",
        "ok": True,
        "required": False,
        "detail": f"Telemetry {reason}" if not enabled else "Telemetry enabled (allowlisted metadata only)",
    }


def run_checks(
    store: LocalStore | None = None,
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    *,
    cloud_client_factory: Callable[[], CloudClient] | None = None,
) -> dict[str, Any]:
    """Run all `resumer doctor` diagnostics and return `{checks, ok}`."""
    active_env = os.environ if env is None else env
    checks: list[dict[str, Any]] = [_check_python()]
    wp_check, pdfium_check = _check_weasyprint_and_pdfium()
    checks.extend([wp_check, pdfium_check, _check_fonts()])

    store_check, profile_doc = _check_store(store, home, active_env)
    checks.append(store_check)
    checks.append(_check_profile(profile_doc))
    checks.append(_check_cloud(home, active_env, cloud_client_factory=cloud_client_factory))
    checks.append(_check_telemetry(store, active_env))

    overall_ok = all(c["ok"] for c in checks if c.get("required", True))
    return {"checks": checks, "ok": overall_ok}


def run_doctor(
    echo: Callable[[str], Any] = print,
    *,
    store: LocalStore | None = None,
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Run diagnostics, print a human summary via `echo`, and return overall ok."""
    report = run_checks(store=store, home=home, env=env)
    echo("Resumer doctor:")
    for check in report["checks"]:
        mark = "OK" if check["ok"] else ("FAIL" if check.get("required") else "WARN")
        echo(f"  [{mark}] {check['id']}: {check['detail']}")
        if not check["ok"] and check.get("fix"):
            echo(f"         fix: {check['fix']}")
    return bool(report["ok"])
