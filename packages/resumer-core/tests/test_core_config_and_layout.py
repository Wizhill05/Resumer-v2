"""Tests for resumer_core config, templates_dir, and pure layout/split helpers."""

from __future__ import annotations

import pytest

import resumer_core
from resumer_core.config import configure, get_config, reset_config
from resumer_core.layout import (
    default_split_for_manifest,
    get_generation_section_order,
    resolve_section_order,
    select_viable_split,
    split_availability,
    split_is_allowed,
    validate_section_order,
)
from resumer_core.schemas.template import DEFAULT_SECTION_ORDER, ContentSplit
from resumer_core.templates import TemplateRegistryService


def test_templates_dir_points_to_bundled_templates():
    tdir = resumer_core.templates_dir()
    assert tdir.is_dir()
    assert (tdir / "personal-classic" / "manifest.json").is_file()
    assert (tdir / "professional-sans" / "manifest.json").is_file()


def test_configure_and_reset_config(tmp_path):
    try:
        cfg = configure(templates_dir=tmp_path, max_submissions=9)
        assert cfg.templates_dir == tmp_path
        assert cfg.max_submissions == 9
        assert get_config().templates_dir == tmp_path
        assert TemplateRegistryService.list_templates() == []
    finally:
        reset_config()
    assert get_config().templates_dir == resumer_core.templates_dir()
    assert get_config().max_submissions == 6
    assert len(TemplateRegistryService.list_templates()) >= 2


def test_validate_section_order_accepts_permutation_and_rejects_invalid():
    reversed_order = list(reversed(DEFAULT_SECTION_ORDER))
    assert validate_section_order(reversed_order) == reversed_order
    with pytest.raises(ValueError):
        validate_section_order(["summary", "summary"])
    with pytest.raises(ValueError):
        validate_section_order(None)


def test_resolve_and_generation_section_order():
    manifest = TemplateRegistryService.get_template_manifest("personal-classic")
    assert manifest is not None
    custom = list(reversed(manifest.default_section_order))
    assert resolve_section_order(preferred_orders={"personal-classic": custom}, manifest=manifest) == custom
    assert get_generation_section_order(None, "personal-classic") == manifest.default_section_order


def test_split_selection_helpers():
    manifest = TemplateRegistryService.get_template_manifest("personal-classic")
    assert manifest is not None
    assert split_is_allowed(2, 2, manifest)
    assert not split_is_allowed(99, 99, manifest)
    assert default_split_for_manifest(manifest, 3, 1) == ContentSplit(
        projects=3, experience=1, label="Project Focused (3 Projects, 1 Experience)"
    )
    avail = split_availability(manifest, usable_project_count=3, usable_experience_count=1)
    chosen = select_viable_split(avail, manifest.default_content_split)
    assert chosen is not None and chosen.is_available
    assert (chosen.projects, chosen.experience) == (3, 1)


def test_template_registry_rejects_path_like_template_ids() -> None:
    from resumer_core.templates import TemplateRegistryService as T

    assert T.get_template_manifest("personal-classic") is not None
    for bad in ("../personal-classic", "personal-classic/../professional-sans", "/etc", "", ".."):
        assert T.get_template_manifest(bad) is None
        assert T.get_template_html(bad) is None
        assert T.get_jinja_env(bad) is None
