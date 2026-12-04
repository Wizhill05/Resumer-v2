from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from fastapi import HTTPException, status

from resumer_core.layout import (
    get_generation_section_order,
    resolve_section_order as _core_resolve_section_order,
    validate_section_order as _core_validate_section_order,
)
from resumer_core.pdfium import render_page_images
from resumer_core.render import fit_and_render_pdf
from resumer_core.schemas.template import (
    DEFAULT_SECTION_ORDER,
    SECTION_IDS,
    TemplateManifest,
)
from src.core.config import settings
from src.models.user import User


def validate_section_order(
    section_order: Any,
    supported_sections: Sequence[str] = SECTION_IDS,
) -> list[str]:
    """Validate that section_order is an exact permutation of supported_sections.

    Wraps resumer_core.layout.validate_section_order, raising HTTPException(422).
    """
    try:
        return _core_validate_section_order(section_order, supported_sections)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


def resolve_section_order(
    explicit_order: Sequence[str] | None = None,
    user: User | None = None,
    template_id: str = "personal-classic",
    manifest: TemplateManifest | None = None,
) -> list[str]:
    """Resolve section order by precedence:
    1. Explicit requested order (if provided and valid)
    2. User's saved preference for this template
    3. Template's default section order
    4. Historical default section order
    """
    preferred_orders = user.preferred_section_orders if user else None
    try:
        return _core_resolve_section_order(
            explicit_order=explicit_order,
            preferred_orders=preferred_orders,
            template_id=template_id,
            manifest=manifest,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc


def save_user_template_layout(
    user: User,
    template_id: str,
    section_order: Sequence[str],
    supported_sections: Sequence[str] = SECTION_IDS,
) -> list[str]:
    """Validate and persist layout preference for a given template on User.

    Assigns a fresh dictionary to preferred_section_orders to guarantee
    SQLAlchemy change tracking detects the mutation.
    """
    validated = validate_section_order(section_order, supported_sections)
    existing = dict(user.preferred_section_orders) if user.preferred_section_orders else {}
    existing[template_id] = list(validated)
    user.preferred_section_orders = dict(existing)
    return validated


def load_sample_resume_fixture(sample_name: str = "dario-altman") -> dict[str, Any]:
    """Load fictional sample resume fixture for authentic template preview without LLM credits.

    Searches repo root and backend directory for sample-resume/{sample_name}.json.
    """
    candidate_paths = [
        settings.BACKEND_DIR.parent / "sample-resume" / f"{sample_name}.json",
        settings.BACKEND_DIR / "sample-resume" / f"{sample_name}.json",
        Path("sample-resume") / f"{sample_name}.json",
    ]
    for p in candidate_paths:
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception as e:
                raise RuntimeError(f"Failed to read sample resume fixture at {p}: {e}") from e

    raise FileNotFoundError(
        f"Sample resume fixture '{sample_name}.json' not found in candidate paths: "
        f"{[str(p) for p in candidate_paths]}"
    )


def render_template_preview_pages(
    *,
    template_id: str,
    manifest: TemplateManifest,
    section_order: Sequence[str] | None = None,
    scale: float = 1.25,
) -> tuple[list[str], Any, list[str]]:
    """Render authentic WeasyPrint PDF pages for a template preview.

    Uses fictional sample resume fixture (Dario Altman) and requested section order.
    Does NOT require a generation DB record or consume LLM credits.
    Returns (page_images, fit_result, effective_section_order).
    """
    sample_data = load_sample_resume_fixture("dario-altman")
    profile = sample_data.get("profile", {})
    resume = sample_data.get("resume", {})

    effective_order = resolve_section_order(
        explicit_order=section_order,
        template_id=template_id,
        manifest=manifest,
    )

    pdf_bytes, fit_result = fit_and_render_pdf(
        template_id=template_id,
        profile=profile,
        resume=resume,
        manifest=manifest.model_dump(),
        section_order=effective_order,
    )

    page_images = render_page_images(pdf_bytes, scale=scale)

    return page_images, fit_result, effective_order


__all__ = [
    "DEFAULT_SECTION_ORDER",
    "SECTION_IDS",
    "get_generation_section_order",
    "load_sample_resume_fixture",
    "render_template_preview_pages",
    "resolve_section_order",
    "save_user_template_layout",
    "validate_section_order",
]
