"""Resumer CLI entrypoint (`resumer`) dispatching through the unified tool registry."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Mapping, Sequence

from pydantic import ValidationError

from resumer import __version__, mcp_server, setup, tools
from resumer.cloud import (
    CloudClient,
    CloudError,
    clear_credentials,
    load_credentials,
    login_flow,
    resolve_api_url,
    resolve_resumer_home,
)
from resumer.llm import generate_resume_byok
from resumer.store import LocalStore
from resumer.telemetry import capture_event, maybe_print_notice, telemetry_status
from resumer_core.draft import merge_draft, normalize_draft
from resumer_core.pdfium import open_pdf
from resumer_core.render import fit_and_render_pdf
from resumer_core.schemas.pipeline import TailoredResume
from resumer_core.schemas.profile import ProfileDocument
from resumer_core.templates import TemplateRegistryService


class CLIUsageError(Exception):
    """Raised for invalid CLI arguments (maps to exit code 2)."""


def _print_json(data: Any, *, stream: Any = None) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False), file=stream or sys.stdout)


def _error_exit(
    code: str,
    message: str,
    *,
    as_json: bool,
    exit_code: int = 1,
    details: Any = None,
) -> int:
    if as_json:
        err: dict[str, Any] = {"code": code, "message": message}
        if details is not None:
            err["details"] = details
        _print_json({"ok": False, "error": err})
    else:
        print(f"Error [{code}]: {message}", file=sys.stderr)
    return exit_code


def _read_jd_arg(raw: str) -> str:
    if raw == "-":
        return sys.stdin.read()
    candidate = Path(raw)
    if candidate.exists() and candidate.is_file():
        return candidate.read_text(encoding="utf-8")
    return raw


def _read_json_file(path_str: str) -> Any:
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        raise tools.ToolError("file_not_found", f"File not found: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CLIUsageError(f"Invalid JSON in {path}: {exc}") from exc


def _parse_json_or_at_file(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    text = raw
    if raw.startswith("@"):
        fpath = Path(raw[1:])
        if not fpath.exists() or not fpath.is_file():
            raise CLIUsageError(f"Args file not found: {fpath}")
        text = fpath.read_text(encoding="utf-8")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CLIUsageError(f"Invalid JSON arguments: {exc}") from exc
    if not isinstance(parsed, dict):
        raise CLIUsageError("Tool --args must decode to a JSON object.")
    return parsed


def _open_in_os(path: Path) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    elif sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, str(path)])
        else:
            raise tools.ToolError("no_opener", f"No desktop opener found; PDF is at {path}")


def _rasterize_to_dir(pdf_bytes: bytes, out_pdf: Path, scale: float = 1.5) -> list[str]:
    png_paths: list[str] = []
    with open_pdf(pdf_bytes) as doc:
        for idx in range(len(doc)):
            target = out_pdf.with_name(f"{out_pdf.stem}-page-{idx + 1}.png")
            with closing(doc[idx]) as page:
                with closing(page.render(scale=scale)) as bitmap:
                    with bitmap.to_pil() as img:
                        img.save(target, format="PNG")
            png_paths.append(str(target))
    return png_paths


# ── Command handlers ──────────────────────────────────────────────────────────


def _cmd_setup(args: argparse.Namespace, store: LocalStore, home: Path, env: Mapping[str, str]) -> int:
    user_home = Path(env["HOME"]) if env.get("HOME") else Path.home()
    code = setup.run(args, home=user_home, env=env)
    if code == 0 and not getattr(args, "dry_run", False) and not getattr(args, "uninstall", False) and not getattr(args, "export_plugin", None):
        mode = "single" if getattr(args, "agent", None) else "interactive"
        capture_event(
            "setup_completed",
            store=store,
            env=env,
            properties={
                "agents": list(getattr(args, "agent", None) or []),
                "mode": mode,
            },
        )
    return code


def _cmd_doctor(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    result = tools.call_tool(ctx, "doctor")
    if args.json:
        _print_json(result)
    else:
        print("Resumer doctor:")
        for check in result["checks"]:
            mark = "OK" if check["ok"] else ("FAIL" if check.get("required") else "WARN")
            print(f"  [{mark}] {check['id']}: {check['detail']}")
            if not check["ok"] and check.get("fix"):
                print(f"         fix: {check['fix']}")
    return 0 if result["ok"] else 1


def _cmd_profile(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    sub = args.profile_cmd or "show"

    if sub == "show":
        res = tools.call_tool(ctx, "profile_get")
        if args.json:
            _print_json(res)
            return 0
        doc = res["document"]
        contact = doc.get("contact") or {}
        print(f"Profile revision: {res['revision'][:12]}")
        print(f"Name: {contact.get('full_name') or '(unset)'}")
        print(f"Email: {contact.get('email') or '(unset)'}")
        print(f"Skills ({len(doc.get('skills') or [])}): {', '.join(doc.get('skills') or []) or '(none)'}")
        print(f"Experiences: {len(doc.get('experiences') or [])}")
        print(f"Projects: {len(doc.get('projects') or [])}")
        print(f"Education: {len(doc.get('education') or [])}")
        print(f"Extracurriculars: {len(doc.get('extracurriculars') or [])}")
        return 0

    if sub == "export":
        res = tools.call_tool(ctx, "profile_get")
        payload = json.dumps(res["document"], indent=2, ensure_ascii=False) + "\n"
        out_path = getattr(args, "output", None)
        if out_path:
            Path(out_path).write_text(payload, encoding="utf-8")
            if args.json:
                _print_json({"ok": True, "path": out_path, "revision": res["revision"]})
            else:
                print(f"Exported profile ({res['revision'][:12]}) to {out_path}")
        else:
            print(payload, end="")
        return 0

    if sub == "import":
        target = Path(args.file).expanduser()
        if not target.exists() or not target.is_file():
            raise tools.ToolError("file_not_found", f"File not found: {target}")
        if target.suffix.lower() == ".pdf" or target.read_bytes()[:4] == b"%PDF":
            res = tools.call_tool(ctx, "import_pdf", {"path": str(target)})
            if args.json:
                _print_json(res)
            else:
                print(f"Extracted {res['pages']} page(s) from {target}:")
                print(f"Detected emails: {res['detected']['emails']}")
                print(f"Detected urls: {res['detected']['urls']}")
                print(f"Detected headings: {res['detected']['headings']}")
                print("\n--- Text ---\n" + res["text"])
            return 0

        raw = _read_json_file(str(target))
        doc_payload = raw["document"] if isinstance(raw, dict) and "document" in raw else raw
        try:
            doc = ProfileDocument.model_validate(doc_payload)
        except ValidationError as exc:
            raise tools.ToolError("validation_error", "Invalid ProfileDocument JSON.", details=exc.errors()) from exc
        stored = ctx.store.save_profile(doc)
        out = {"ok": True, "revision": stored.revision, "document": stored.document.model_dump(mode="json")}
        if args.json:
            _print_json(out)
        else:
            print(f"Imported profile (revision {stored.revision[:12]}).")
        return 0

    if sub == "edit":
        editor = os.environ.get("EDITOR") or shutil.which("nano") or shutil.which("vi")
        if not editor:
            raise tools.ToolError("no_editor", "Set $EDITOR to edit the profile.")
        current = ctx.store.get_profile()
        initial = json.dumps(current.document.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
        with tempfile.NamedTemporaryFile("w+", suffix=".json", encoding="utf-8", delete=False) as tf:
            tmp_path = Path(tf.name)
            tf.write(initial)
        try:
            subprocess.run([editor, str(tmp_path)], check=True)
            edited_raw = json.loads(tmp_path.read_text(encoding="utf-8"))
            doc = ProfileDocument.model_validate(edited_raw)
        except json.JSONDecodeError as exc:
            raise tools.ToolError("invalid_json", f"Edited profile is not valid JSON: {exc}") from exc
        except ValidationError as exc:
            raise tools.ToolError("validation_error", "Edited profile failed validation.", details=exc.errors()) from exc
        finally:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        saved = ctx.store.save_profile(doc)
        if args.json:
            _print_json({"ok": True, "revision": saved.revision})
        else:
            print(f"Saved profile (revision {saved.revision[:12]}).")
        return 0

    raise CLIUsageError(f"Unknown profile subcommand: {sub}")


def _cmd_templates(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    items = tools.call_tool(ctx, "list_templates")
    if args.json:
        _print_json(items)
        return 0
    for tmpl in items:
        splits = ", ".join(s["label"] for s in tmpl["allowed_content_splits"])
        print(f"{tmpl['id']}: {tmpl['name']} — {tmpl['description']} (splits: {splits})")
    return 0


def _cmd_brief(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    jd_text = _read_jd_arg(args.jd)
    params: dict[str, Any] = {
        "job_description": jd_text,
        "template_id": args.template,
        "creativity_mode": args.mode,
    }
    if args.title:
        params["job_title"] = args.title
    if args.company:
        params["company"] = args.company
    brief = tools.call_tool(ctx, "start_brief", params)
    if args.output:
        Path(args.output).write_text(json.dumps(brief, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        _print_json(brief)
    elif args.output:
        print(f"Started generation {brief['generation_id']}; brief written to {args.output}")
    else:
        _print_json(brief)
    return 0


def _cmd_check(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    draft_data = _read_json_file(args.draft_file)
    if not isinstance(draft_data, dict):
        raise CLIUsageError("Draft JSON must be an object.")
    gen_id = args.generation
    if not gen_id:
        latest = ctx.store.get_latest_generation(status="drafting")
        if latest is None:
            raise tools.ToolError(
                "not_found",
                "No drafting generation found. Run `resumer brief` first or pass --generation ID.",
            )
        gen_id = latest["id"]

    report = tools.call_tool(
        ctx,
        "evaluate_draft",
        {"generation_id": gen_id, "resume_json": draft_data},
    )
    if args.json:
        _print_json(report)
    else:
        print(
            f"Generation {gen_id}: status={report['status']} "
            f"(submissions {report['submissions_used']}/{report['submissions_used'] + report['submissions_left']})"
        )
        for err in report.get("errors") or []:
            print(f"  [error] {err.get('path')}: {err.get('message')}")
        for issue in report.get("issues") or []:
            print(f"  [{issue.get('severity', 'issue')}:{issue.get('kind')}] {issue.get('path', '')} {issue.get('instruction', '')}")
    return 0


def _is_client_draft_shape(data: dict[str, Any]) -> bool:
    if isinstance(data.get("skills"), list):
        return True
    for sec in ("experiences", "projects", "extracurriculars"):
        for item in data.get(sec) or []:
            if isinstance(item, dict) and "source_id" in item:
                return True
    return False


def _cmd_render(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    raw = _read_json_file(args.input_file)
    if not isinstance(raw, dict):
        raise CLIUsageError("Input JSON must be an object.")
    out_pdf = Path(args.output)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)

    template_id = args.template or "personal-classic"
    section_order: list[str] | None = None

    if _is_client_draft_shape(raw):
        gen = (
            ctx.store.get_generation(args.generation)
            if args.generation
            else ctx.store.get_latest_generation()
        )
        if gen is None or not gen.get("snapshot"):
            raise tools.ToolError(
                "generation_required",
                "Client-draft JSON uses source_id references and requires --generation ID (or an active local generation).",
            )
        snapshot = gen["snapshot"]
        draft, errors = normalize_draft(snapshot, raw)
        if errors or draft is None:
            raise tools.ToolError("invalid_draft", "Draft validation failed.", details=errors)
        tailored, _ = merge_draft(snapshot, draft)
        profile_dict = snapshot.get("profile") or {}
        manifest = snapshot.get("manifest") or {}
        template_id = snapshot.get("template_id") or template_id
        section_order = snapshot.get("section_order")
    else:
        try:
            TailoredResume.model_validate(raw)
        except ValidationError as exc:
            raise tools.ToolError("validation_error", "Invalid TailoredResume JSON.", details=exc.errors()) from exc
        tailored = raw
        if args.generation:
            gen = ctx.store.get_generation(args.generation)
            if gen and gen.get("snapshot"):
                template_id = gen["snapshot"].get("template_id") or template_id
                section_order = gen["snapshot"].get("section_order")
        manifest_obj = TemplateRegistryService.get_template_manifest(template_id)
        if manifest_obj is None:
            raise tools.ToolError("unknown_template", f"Unknown template '{template_id}'.")
        manifest = manifest_obj.model_dump()
        stored_profile = ctx.store.get_profile()
        profile_dict = stored_profile.document.contact.model_dump(mode="json")

    pdf_bytes, fit_res = fit_and_render_pdf(
        template_id=template_id,
        profile=profile_dict,
        resume=tailored,
        manifest=manifest,
        section_order=section_order,
    )
    out_pdf.write_bytes(pdf_bytes)
    png_paths = _rasterize_to_dir(pdf_bytes, out_pdf) if args.png else []

    payload = {
        "ok": True,
        "pdf_path": str(out_pdf),
        "png_paths": png_paths,
        "template_id": template_id,
        "font_size": fit_res.font_size,
        "page_count": fit_res.page_count,
        "fits_target": fit_res.fits_target,
    }
    if args.json:
        _print_json(payload)
    else:
        print(f"Rendered {out_pdf} ({fit_res.page_count} page(s) at {fit_res.font_size}pt)")
        for p in png_paths:
            print(f"  PNG: {p}")
    return 0


def _generate_cloud(args: argparse.Namespace, ctx: tools.ToolContext, jd_text: str) -> dict[str, Any]:
    client, _ = ctx.make_cloud_client(timeout=30.0)
    try:
        # Step 1: push local profile (resolving conflicts per --prefer)
        prefer = getattr(args, "prefer", None)
        stored = ctx.store.get_profile()
        try:
            put_resp = client.put_profile(
                stored.document.model_dump(mode="json"),
                base_revision=stored.synced_revision,
                force=(prefer == "local"),
            )
            returned_doc = ProfileDocument.model_validate(put_resp["document"])
            ctx.store.save_profile(returned_doc, synced_revision=put_resp["revision"])
        except CloudError as exc:
            if exc.code == "revision_conflict" and prefer == "remote":
                remote = client.get_profile()
                ctx.store.save_profile(
                    ProfileDocument.model_validate(remote["document"]),
                    synced_revision=remote["revision"],
                )
            elif exc.code == "revision_conflict":
                raise tools.ToolError(
                    "revision_conflict",
                    "Local and cloud profiles differ. Pass --prefer local or --prefer remote, or run `resumer sync`.",
                    details=exc.detail,
                ) from exc
            else:
                raise tools.ToolError(exc.code, str(exc), details=exc.detail) from exc

        # Step 2: start hosted generation
        start_payload: dict[str, Any] = {
            "template_id": args.template,
            "job_description": jd_text,
            "creativity_mode": args.mode,
            "send_email": False,
        }
        if args.title:
            start_payload["job_title"] = args.title
        if args.company:
            start_payload["company"] = args.company

        try:
            started = client.start_generation(start_payload)
        except CloudError as exc:
            raise tools.ToolError(exc.code, str(exc), details=exc.detail) from exc

        cloud_id = str(started["id"])
        created_since = started.get("created_at")
        if not args.json:
            print(f"Started cloud generation {cloud_id}; polling...", file=sys.stderr)

        # Step 3: poll until completed/failed (10 min timeout)
        deadline = time.monotonic() + 600.0
        gen_status: dict[str, Any] = started
        while gen_status.get("status") not in ("completed", "failed"):
            if time.monotonic() > deadline:
                raise tools.ToolError("cloud_timeout", f"Cloud generation {cloud_id} timed out after 10 minutes.")
            time.sleep(3.0)
            gen_status = client.get_generation(cloud_id)

        if gen_status.get("status") == "failed":
            raise tools.ToolError(
                "cloud_generation_failed",
                gen_status.get("error_message") or "Cloud generation failed.",
            )

        # Step 4: download PDF and fetch synced resume_json
        pdf_bytes = client.download(f"/generate/{cloud_id}/download")
        resume_json: dict[str, Any] | None = None
        if created_since:
            page = client.list_generations(since=created_since, limit=20)
            for item in page.get("items") or []:
                if item.get("id") == cloud_id:
                    resume_json = item.get("resume_json")
                    break

        local_id = cloud_id
        if ctx.store.get_generation(local_id) is None:
            saved_pdf = ctx.store.write_generation_artifact(local_id, "resume.pdf", pdf_bytes)
            now = datetime.now(timezone.utc).isoformat()
            ctx.store.create_generation(
                generation_id=local_id,
                cloud_id=cloud_id,
                status="completed",
                template_id=args.template,
                job_title=gen_status.get("job_title") or args.title,
                company=gen_status.get("company") or args.company,
                job_description=jd_text,
                creativity_mode=args.mode,
                snapshot={},
                session={"status": "completed", "snapshot": {}},
                resume_json=resume_json,
                pdf_path=str(saved_pdf),
                synced_at=now,
            )
        else:
            saved_pdf = ctx.store.write_generation_artifact(local_id, "resume.pdf", pdf_bytes)

        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(pdf_bytes)
            final_pdf_path = str(out_path)
        else:
            final_pdf_path = str(saved_pdf)

        return {
            "status": "completed",
            "mode": "cloud",
            "generation_id": local_id,
            "cloud_id": cloud_id,
            "pdf_path": final_pdf_path,
            "resume_json": resume_json,
            "template_id": args.template,
        }
    finally:
        client.close()


def _cmd_generate(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    jd_text = _read_jd_arg(args.jd)
    if args.cloud:
        result = _generate_cloud(args, ctx, jd_text)
    else:
        result = generate_resume_byok(
            ctx,
            job_description=jd_text,
            template_id=args.template,
            job_title=args.title,
            company=args.company,
            creativity_mode=args.mode,
            model=args.model,
        )
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(Path(result["pdf_path"]).read_bytes())
            result["output_path"] = str(out_path)

    if args.json:
        _print_json(result)
    else:
        pdf_dest = result.get("output_path") or result["pdf_path"]
        print(f"Generated resume PDF: {pdf_dest}")
        for w in result.get("warnings") or []:
            print(f"  warning: {w}")
    return 0


def _cmd_generations(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    sub = args.gen_cmd or "list"
    if sub == "list":
        rows = tools.call_tool(
            ctx,
            "list_generations",
            {"status": getattr(args, "status", None), "limit": getattr(args, "limit", 20)},
        )
        if args.json:
            _print_json(rows)
            return 0
        if not rows:
            print("No local generations yet.")
            return 0
        for row in rows:
            title = row.get("job_title") or "Untitled"
            company = f" @ {row['company']}" if row.get("company") else ""
            print(f"{row['id']}  [{row['status']}]  {title}{company}  ({row['template_id']})")
        return 0

    if sub == "show":
        rec = tools.call_tool(ctx, "get_generation", {"generation_id": args.id})
        if args.json:
            _print_json(rec)
            return 0
        print(f"ID: {rec['id']}  Status: {rec['status']}  Template: {rec['template_id']}")
        print(f"Role: {rec.get('job_title') or '(none)'}  Company: {rec.get('company') or '(none)'}")
        print(f"PDF: {rec.get('pdf_path') or '(none)'}")
        return 0

    if sub == "open":
        rec = tools.call_tool(ctx, "get_generation", {"generation_id": args.id})
        pdf_path = rec.get("pdf_path")
        if not pdf_path or not Path(pdf_path).exists():
            raise tools.ToolError("pdf_not_found", f"No rendered PDF found for generation '{args.id}'.")
        if args.json:
            _print_json({"ok": True, "pdf_path": pdf_path})
        else:
            _open_in_os(Path(pdf_path))
            print(pdf_path)
        return 0

    raise CLIUsageError(f"Unknown generations subcommand: {sub}")


def _cmd_login(args: argparse.Namespace, store: LocalStore, env: Mapping[str, str]) -> int:
    api_url = resolve_api_url(store.home, env=env)
    client = CloudClient(api_url=api_url)
    echo = (lambda msg: print(msg, file=sys.stderr)) if args.json else print
    try:
        creds = login_flow(
            client,
            home=store.home,
            open_browser=not args.no_browser,
            echo=echo,
        )
    except CloudError as exc:
        raise tools.ToolError(exc.code, str(exc), details=exc.detail) from exc
    finally:
        client.close()

    if args.json:
        _print_json(
            {
                "ok": True,
                "api_url": creds.api_url,
                "token_id": creds.token_id,
                "user": creds.user,
            }
        )
    else:
        email = creds.user.get("email") or "your account"
        print(f"Signed in as {email} ({creds.api_url}).")
    return 0


def _cmd_logout(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    creds = load_credentials(ctx.home, env=ctx.env)
    if creds is not None:
        client = CloudClient(api_url=creds.api_url, token=creds.token)
        try:
            client.logout()
        except CloudError:
            pass
        finally:
            client.close()
    clear_credentials(ctx.home, env=ctx.env)
    if args.json:
        _print_json({"ok": True, "logged_out": True})
    else:
        print("Signed out.")
    return 0


def _cmd_whoami(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    client, _ = ctx.make_cloud_client()
    try:
        info = client.whoami()
    except CloudError as exc:
        raise tools.ToolError(exc.code, str(exc), details=exc.detail) from exc
    finally:
        client.close()
    if args.json:
        _print_json(info)
    else:
        user = info.get("user") or {}
        quota = info.get("quota") or {}
        print(f"User: {user.get('name') or ''} <{user.get('email') or ''}>")
        if quota:
            print(f"Hosted quota: {quota.get('remaining')}/{quota.get('limit')} remaining")
    return 0


def _cmd_sync(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    sub = args.sync_cmd or "status"
    if sub == "status":
        res = tools.call_tool(ctx, "sync_status")
        if args.json:
            _print_json(res)
        else:
            p = res["profile"]
            g = res["generations"]
            print(f"Logged in: {res['logged_in']}")
            print(f"Profile state: {p['state']} (local={p['local_revision'][:12]})")
            print(f"Generations: {g['unpushed']} unpushed, {g['remote_new']} remote new")
        return 0

    if sub == "push":
        force = getattr(args, "prefer", None) == "local" or bool(getattr(args, "force", False))
        res = tools.call_tool(ctx, "sync_push", {"what": args.what, "force": force})
        if args.json:
            _print_json(res)
        else:
            print(f"Pushed profile and {res['generations']['pushed']} generation(s).")
        return 0

    if sub == "pull":
        force = getattr(args, "prefer", None) == "remote" or bool(getattr(args, "force", False))
        res = tools.call_tool(ctx, "sync_pull", {"what": args.what, "force": force})
        if args.json:
            _print_json(res)
        else:
            print(f"Pulled profile and {res['generations']['pulled']} generation(s).")
        return 0

    raise CLIUsageError(f"Unknown sync subcommand: {sub}")


def _cmd_telemetry(args: argparse.Namespace, store: LocalStore, env: Mapping[str, str]) -> int:
    action = args.telemetry_cmd
    if action == "on":
        store.set_kv("telemetry_enabled", True)
    elif action == "off":
        store.set_kv("telemetry_enabled", False)

    enabled, reason = telemetry_status(store, env=env)
    payload = {"enabled": enabled, "reason": reason}
    if args.json:
        _print_json(payload)
    else:
        print(f"Telemetry: {'on' if enabled else 'off'} ({reason})")
    return 0


def _cmd_tool(args: argparse.Namespace, ctx: tools.ToolContext) -> int:
    parsed = _parse_json_or_at_file(args.args)
    res = tools.call_tool(ctx, args.name, parsed)
    _print_json(res)
    return 0


# ── Parser & main ─────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    json_parent = argparse.ArgumentParser(add_help=False)
    json_parent.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Output machine-readable JSON.",
    )

    parser = argparse.ArgumentParser(
        prog="resumer",
        description="Local-first, agent-first résumé engine, CLI, and stdio MCP server.",
    )
    parser.add_argument("--version", action="store_true", help="Print the resumer version and exit.")
    parser.add_argument("--json", action="store_true", default=False, help="Output machine-readable JSON.")

    sub = parser.add_subparsers(dest="command")

    # setup
    p_setup = sub.add_parser("setup", help="Configure coding agents with Resumer MCP and skills.")
    setup.add_arguments(p_setup)

    # doctor
    sub.add_parser("doctor", parents=[json_parent], help="Check Python, WeasyPrint, fonts, store, profile, and cloud.")

    # mcp
    sub.add_parser("mcp", parents=[json_parent], help="Run the local stdio MCP server.")

    # profile
    p_profile = sub.add_parser("profile", parents=[json_parent], help="Show, export, import, or edit the local profile.")
    p_profile_sub = p_profile.add_subparsers(dest="profile_cmd")
    p_profile_sub.add_parser("show", parents=[json_parent], help="Show local profile summary.")
    p_prof_exp = p_profile_sub.add_parser("export", parents=[json_parent], help="Export canonical ProfileDocument JSON.")
    p_prof_exp.add_argument("-o", "--output", help="Destination file path.")
    p_prof_imp = p_profile_sub.add_parser("import", parents=[json_parent], help="Import ProfileDocument JSON or extract text from PDF.")
    p_prof_imp.add_argument("file", help="Path to profile JSON or résumé PDF.")
    p_profile_sub.add_parser("edit", parents=[json_parent], help="Edit ProfileDocument JSON in $EDITOR.")

    # templates
    sub.add_parser("templates", parents=[json_parent], help="List bundled résumé templates.")

    # brief
    p_brief = sub.add_parser("brief", parents=[json_parent], help="Create a tailoring brief and start a draft generation.")
    p_brief.add_argument("--jd", required=True, help="Job description file path, '-' for stdin, or literal text.")
    p_brief.add_argument("--template", default="personal-classic", help="Template ID (default: personal-classic).")
    p_brief.add_argument("--mode", default="proper", choices=["proper", "larp", "super_larp"], help="Creativity mode.")
    p_brief.add_argument("--title", default=None, help="Target job title.")
    p_brief.add_argument("--company", default=None, help="Target company name.")
    p_brief.add_argument("-o", "--output", default=None, help="Write brief JSON to file.")

    # check
    p_check = sub.add_parser("check", parents=[json_parent], help="Evaluate a client-draft JSON against a drafting generation.")
    p_check.add_argument("draft_file", help="Path to client-draft JSON.")
    p_check.add_argument("--generation", default=None, help="Generation ID (defaults to most recent drafting generation).")

    # render
    p_render = sub.add_parser("render", parents=[json_parent], help="Render a draft or tailored résumé JSON to PDF (and optional PNGs).")
    p_render.add_argument("input_file", help="Path to draft.json or tailored resume.json.")
    p_render.add_argument("-o", "--output", required=True, help="Output PDF file path.")
    p_render.add_argument("--png", action="store_true", help="Also rasterize PNG page previews.")
    p_render.add_argument("--generation", default=None, help="Generation ID for client-draft snapshot lookup.")
    p_render.add_argument("--template", default=None, help="Template ID override for pipeline-shape JSON.")

    # generate
    p_gen = sub.add_parser("generate", parents=[json_parent], help="Tailor and compile a résumé using BYOK LLM or --cloud.")
    p_gen.add_argument("--jd", required=True, help="Job description file path, '-' for stdin, or literal text.")
    p_gen.add_argument("--model", default=None, help="Provider and model (e.g. anthropic:claude-sonnet-5-5, openai:gpt-5.1).")
    p_gen.add_argument("--cloud", action="store_true", help="Use hosted Resumer Cloud generation instead of BYOK.")
    p_gen.add_argument("--template", default="personal-classic", help="Template ID.")
    p_gen.add_argument("--mode", default="proper", choices=["proper", "larp", "super_larp"], help="Creativity mode.")
    p_gen.add_argument("--title", default=None, help="Target job title.")
    p_gen.add_argument("--company", default=None, help="Target company name.")
    p_gen.add_argument("--prefer", choices=["local", "remote"], default=None, help="Conflict resolution preference when using --cloud.")
    p_gen.add_argument("-o", "--output", default=None, help="Copy generated PDF to this path.")

    # generations
    p_gens = sub.add_parser("generations", parents=[json_parent], help="List, inspect, or open local generations.")
    p_gens_sub = p_gens.add_subparsers(dest="gen_cmd")
    p_gens_list = p_gens_sub.add_parser("list", parents=[json_parent], help="List local generations.")
    p_gens_list.add_argument("--status", default=None, choices=["drafting", "completed", "failed"])
    p_gens_list.add_argument("--limit", type=int, default=20)
    p_gens_show = p_gens_sub.add_parser("show", parents=[json_parent], help="Show generation details.")
    p_gens_show.add_argument("id", help="Generation ID.")
    p_gens_open = p_gens_sub.add_parser("open", parents=[json_parent], help="Open generation PDF.")
    p_gens_open.add_argument("id", help="Generation ID.")

    # login / logout / whoami
    p_login = sub.add_parser("login", parents=[json_parent], help="Sign in to Resumer Cloud via device authorization.")
    p_login.add_argument("--no-browser", action="store_true", help="Do not open the verification URL automatically.")
    sub.add_parser("logout", parents=[json_parent], help="Revoke and remove stored CLI credentials.")
    sub.add_parser("whoami", parents=[json_parent], help="Show current cloud user and hosted quota.")

    # sync
    p_sync = sub.add_parser("sync", parents=[json_parent], help="Check sync status, push, or pull with Resumer Cloud.")
    p_sync_sub = p_sync.add_subparsers(dest="sync_cmd")
    p_sync_sub.add_parser("status", parents=[json_parent], help="Show local vs cloud sync state.")
    p_sync_push = p_sync_sub.add_parser("push", parents=[json_parent], help="Push local profile and generations.")
    p_sync_push.add_argument("--what", default="all", choices=["all", "profile", "generations"])
    p_sync_push.add_argument("--prefer", choices=["local", "remote"], default=None)
    p_sync_push.add_argument("--force", action="store_true")
    p_sync_pull = p_sync_sub.add_parser("pull", parents=[json_parent], help="Pull cloud profile and generations.")
    p_sync_pull.add_argument("--what", default="all", choices=["all", "profile", "generations"])
    p_sync_pull.add_argument("--prefer", choices=["local", "remote"], default=None)
    p_sync_pull.add_argument("--force", action="store_true")

    # telemetry
    p_tel = sub.add_parser("telemetry", parents=[json_parent], help="Enable, disable, or inspect anonymous telemetry.")
    p_tel.add_argument("telemetry_cmd", choices=["on", "off", "status"])

    # tool escape hatch
    p_tool = sub.add_parser("tool", parents=[json_parent], help="Invoke any registry tool directly by name.")
    p_tool.add_argument("name", help="Registry tool name.")
    p_tool.add_argument("--args", default=None, help="JSON object string or @file.json.")

    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    cloud_client_factory: Callable[[str, str | None], CloudClient] | None = None,
) -> int:
    active_env = os.environ if env is None else env
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    as_json = bool(getattr(args, "json", False))

    if args.version:
        if as_json:
            _print_json({"version": __version__})
        else:
            print(f"resumer {__version__}")
        return 0

    if not args.command:
        parser.print_help()
        return 0

    if args.command == "mcp":
        mcp_server.run_stdio_server(home=home, env=active_env)
        return 0

    resumer_home = resolve_resumer_home(home, active_env)
    store = LocalStore(resumer_home, env=active_env)
    ctx = tools.ToolContext(
        store=store,
        env=active_env,
        cloud_client_factory=cloud_client_factory,
    )

    started = perf_counter()
    exit_code = 1
    error_code: str | None = None
    try:
        if args.command != "setup":
            maybe_print_notice(store, env=active_env)

        if args.command == "setup":
            exit_code = _cmd_setup(args, store, resumer_home, active_env)
        elif args.command == "doctor":
            exit_code = _cmd_doctor(args, ctx)
        elif args.command == "profile":
            exit_code = _cmd_profile(args, ctx)
        elif args.command == "templates":
            exit_code = _cmd_templates(args, ctx)
        elif args.command == "brief":
            exit_code = _cmd_brief(args, ctx)
        elif args.command == "check":
            exit_code = _cmd_check(args, ctx)
        elif args.command == "render":
            exit_code = _cmd_render(args, ctx)
        elif args.command == "generate":
            exit_code = _cmd_generate(args, ctx)
        elif args.command == "generations":
            exit_code = _cmd_generations(args, ctx)
        elif args.command == "login":
            exit_code = _cmd_login(args, store, active_env)
        elif args.command == "logout":
            exit_code = _cmd_logout(args, ctx)
        elif args.command == "whoami":
            exit_code = _cmd_whoami(args, ctx)
        elif args.command == "sync":
            exit_code = _cmd_sync(args, ctx)
        elif args.command == "telemetry":
            exit_code = _cmd_telemetry(args, store, active_env)
        elif args.command == "tool":
            exit_code = _cmd_tool(args, ctx)
        else:
            raise CLIUsageError(f"Unknown command: {args.command}")
    except CLIUsageError as exc:
        error_code = "usage_error"
        exit_code = _error_exit("usage_error", str(exc), as_json=as_json, exit_code=2)
    except tools.ToolError as exc:
        error_code = exc.code
        exit_code = _error_exit(exc.code, exc.message, as_json=as_json, exit_code=1, details=exc.details)
    except CloudError as exc:
        # Cloud calls outside a tool wrapper (e.g. `generate --cloud` polling/downloads) must not
        # surface as a traceback, which would also break `--json` consumers.
        error_code = exc.code
        exit_code = _error_exit(exc.code, str(exc), as_json=as_json, exit_code=1, details=exc.detail)
    finally:
        duration_ms = int((perf_counter() - started) * 1000)
        capture_event(
            "cli_command",
            store=store,
            env=active_env,
            properties={
                "command": args.command,
                "success": exit_code == 0,
                "error_code": error_code,
                "duration_ms": duration_ms,
                "template_id": getattr(args, "template", None),
            },
            # The process exits right after this; give the daemon sender up to 0.5 s.
            wait=True,
        )
        store.close()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
