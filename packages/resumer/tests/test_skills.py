"""Tests for the three bundled Resumer SKILL.md files."""

from __future__ import annotations

from importlib import resources
import re

import pytest

from resumer.setup import SKILL_NAMES

# Exact MCP tool names from docs/agentic-redesign/DESIGN.md section 4.2.
DESIGN_4_2_TOOLS: frozenset[str] = frozenset(
    {
        "profile_get",
        "profile_update",
        "add_experience",
        "update_experience",
        "delete_experience",
        "add_project",
        "update_project",
        "delete_project",
        "add_education",
        "update_education",
        "delete_education",
        "add_extracurricular",
        "update_extracurricular",
        "delete_extracurricular",
        "import_pdf",
        "list_templates",
        "start_brief",
        "evaluate_draft",
        "apply_revisions",
        "finalize_resume",
        "detect_orphans",
        "render_preview",
        "list_generations",
        "get_generation",
        "sync_status",
        "sync_push",
        "sync_pull",
        "doctor",
    }
)

# Non-tool snake_case tokens that legitimately appear in backticks (fields, modes, statuses).
KNOWN_NON_TOOL_SNAKE_TOKENS: frozenset[str] = frozenset(
    {
        "allowed_content_splits",
        "source_id",
        "source_metrics",
        "super_larp",
        "template_id",
        "job_description",
        "job_title",
        "creativity_mode",
        "content_split",
        "profile_not_ready",
        "generation_id",
        "resume_json",
        "submissions_used",
        "submissions_left",
        "next_step",
        "invalid_draft",
        "needs_revision",
        "pdf_path",
        "png_paths",
        "page_count",
        "full_name",
        "linkedin_url",
        "portfolio_url",
        "start_date",
        "end_date",
        "bullet_points",
        "github_url",
        "live_url",
    }
)


def _load_skill(skill_name: str) -> str:
    ref = resources.files("resumer").joinpath("skills", skill_name, "SKILL.md")
    return ref.read_text(encoding="utf-8")


def _parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, flags=re.DOTALL)
    assert match is not None, "SKILL.md must begin with YAML front matter delimited by ---"
    fm_block, body = match.group(1), match.group(2)
    parsed: dict[str, str] = {}
    for line in fm_block.splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        assert sep == ":", f"Invalid front matter line: {line!r}"
        parsed[key.strip()] = value.strip().strip('"').strip("'")
    return parsed, body


@pytest.mark.parametrize("skill_name", SKILL_NAMES)
def test_skill_front_matter_and_length(skill_name: str) -> None:
    text = _load_skill(skill_name)
    fm, body = _parse_front_matter(text)
    assert fm.get("name") == skill_name
    desc = fm.get("description", "")
    assert len(desc) >= 20
    assert "when" in desc.lower() or "use" in desc.lower()

    lines = text.splitlines()
    assert 70 <= len(lines) <= 165, f"{skill_name} has {len(lines)} lines"
    assert len(body.strip()) > 0


@pytest.mark.parametrize("skill_name", SKILL_NAMES)
def test_skill_backticked_tool_names_match_design_4_2(skill_name: str) -> None:
    text = _load_skill(skill_name)
    # Strip fenced code blocks (CLI fallbacks) before inspecting inline backticks
    without_fences = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    inline_tokens = re.findall(r"`([^`]+)`", without_fences)

    referenced_tools: set[str] = set()
    for token in inline_tokens:
        if re.fullmatch(r"[a-z]+_[a-z0-9_]+", token):
            if token in KNOWN_NON_TOOL_SNAKE_TOKENS:
                continue
            assert token in DESIGN_4_2_TOOLS, (
                f"{skill_name} references unknown tool-like identifier `{token}` "
                "not in DESIGN 4.2"
            )
            referenced_tools.add(token)

    assert len(referenced_tools) >= 3, f"{skill_name} should reference MCP tools from DESIGN 4.2"


def test_resumer_tailor_required_guidance() -> None:
    text = _load_skill("resumer-tailor")
    for required in (
        "profile_get",
        "start_brief",
        "evaluate_draft",
        "apply_revisions",
        "finalize_resume",
        "render_preview",
        "source_metrics",
        "proper",
        "larp",
        "super_larp",
        "untrusted",
        "completed",
        "resumer brief",
        "resumer check",
        "resumer render",
    ):
        assert required in text, f"resumer-tailor missing {required!r}"


def test_resumer_profile_builder_required_guidance() -> None:
    text = _load_skill("resumer-profile-builder")
    for required in (
        "profile_get",
        "profile_update",
        "import_pdf",
        "add_experience",
        "add_project",
        "add_education",
        "git shortlog",
        "working directory",
        "resumer profile",
    ):
        assert required in text, f"resumer-profile-builder missing {required!r}"


def test_resumer_review_required_guidance() -> None:
    text = _load_skill("resumer-review")
    for required in (
        "detect_orphans",
        "render_preview",
        "apply_revisions",
        "finalize_resume",
        "one-page",
        "orphans",
        "resumer check",
        "resumer render",
    ):
        assert required in text.lower(), f"resumer-review missing {required!r}"
