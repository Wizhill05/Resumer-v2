import json
import logging
import re
from pathlib import Path
from typing import Any
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup, escape
from resumer_core.config import get_config
from resumer_core.schemas.template import TemplateManifest

# Never print(): `resumer mcp` speaks JSON-RPC on stdout, so diagnostics go through logging (stderr).
logger = logging.getLogger(__name__)
_TEMPLATE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")


def _valid_template_id(template_id: str) -> bool:
    """Template ids are single directory names; reject separators and `..` from user input."""
    return isinstance(template_id, str) and bool(_TEMPLATE_ID_RE.fullmatch(template_id))


class TemplateRegistryService:
    @staticmethod
    def list_templates() -> list[TemplateManifest]:
        templates = []
        templates_dir = get_config().templates_dir
        if not templates_dir.exists():
            return []

        for item in templates_dir.iterdir():
            if item.is_dir():
                manifest_path = item / "manifest.json"
                if manifest_path.exists():
                    try:
                        with open(manifest_path, encoding="utf-8") as f:
                            data = json.load(f)
                            templates.append(TemplateManifest(**data))
                    except Exception as e:
                        logger.warning("Error loading template manifest for %s: %s", item.name, e)
        order_priority = {"personal-classic": 0, "professional-sans": 1}
        templates.sort(key=lambda t: (order_priority.get(t.id, 99), t.name))
        return templates

    @staticmethod
    def get_template_manifest(template_id: str) -> TemplateManifest | None:
        if not _valid_template_id(template_id):
            return None
        manifest_path = get_config().templates_dir / template_id / "manifest.json"
        if not manifest_path.exists():
            return None
        try:
            with open(manifest_path, encoding="utf-8") as f:
                data = json.load(f)
                return TemplateManifest(**data)
        except Exception:
            return None

    @staticmethod
    def get_template_html(template_id: str) -> str | None:
        if not _valid_template_id(template_id):
            return None
        template_path = get_config().templates_dir / template_id / "template.jinja2"
        if not template_path.exists():
            return None
        try:
            return template_path.read_text(encoding="utf-8")
        except Exception:
            return None

    @staticmethod
    def get_jinja_env(template_id: str) -> Environment | None:
        """Return a Jinja2 Environment with FileSystemLoader rooted at templates dir.
        Supports {% include %} for loading style.css and other partials."""
        if not _valid_template_id(template_id):
            return None
        templates_dir = get_config().templates_dir
        template_dir = templates_dir / template_id
        if not template_dir.exists():
            return None
        # Root loader at templates/ so includes like 'personal-classic/style.css' resolve
        env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=False,
        )
        
        def format_date(value: str) -> str:
            if not value:
                return ""
            try:
                # If it is in YYYY-MM-DD format
                from datetime import datetime
                dt = datetime.strptime(value, "%Y-%m-%d")
                return dt.strftime("%b %Y")  # e.g., "Jun 2023"
            except Exception:
                return str(value)

        def markdown_filter(value: Any) -> Markup:
            if not value:
                return Markup("")
            escaped = escape(value)
            # Replace **text** with <strong>text</strong>
            res = re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", str(escaped))
            # Replace *text* with <em>text</em>
            res = re.sub(r"\*(.*?)\*", r"<em>\1</em>", res)
            # Replace `text` with <code>text</code>
            res = re.sub(r"`([^`]*)`", r"<code>\1</code>", res)
            return Markup(res)

        env.filters["format_date"] = format_date
        env.filters["markdown"] = markdown_filter
        return env

    @staticmethod
    def render_template(template_id: str, context: dict) -> str | None:
        """Render a template with the given context using FileSystemLoader."""
        env = TemplateRegistryService.get_jinja_env(template_id)
        if not env:
            return None
        try:
            template = env.get_template(f"{template_id}/template.jinja2")
            return template.render(**context)
        except Exception as e:
            logger.warning("Error rendering template %s: %s", template_id, e)
            return None
