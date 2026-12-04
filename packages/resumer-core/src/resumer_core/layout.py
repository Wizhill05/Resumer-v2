"""Pure section-order and content-split selection helpers (DB-free, HTTP-free)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from resumer_core.schemas.template import (
    DEFAULT_SECTION_ORDER,
    SECTION_IDS,
    ContentSplit,
    TemplateManifest,
)
from resumer_core.templates import TemplateRegistryService

VALID_CREATIVITY_MODES = ("proper", "larp", "super_larp")
DEFAULT_CREATIVITY_MODE = "proper"


def is_valid_mode(mode: str | None) -> bool:
    return (mode or "") in VALID_CREATIVITY_MODES


# ── Section order ─────────────────────────────────────────────────────────────


def validate_section_order(
    section_order: Any,
    supported_sections: Sequence[str] = SECTION_IDS,
) -> list[str]:
    """Validate that section_order is an exact permutation of supported_sections.

    Raises ValueError for:
    - non-list / non-sequence input
    - duplicate section IDs
    - unknown section IDs
    - missing section IDs
    - extra section IDs
    """
    if section_order is None or not isinstance(section_order, (list, tuple)):
        raise ValueError("section_order must be a list of section identifiers")

    expected_set = set(supported_sections)
    if len(section_order) != len(expected_set):
        raise ValueError(
            f"section_order must contain exactly {len(expected_set)} sections, "
            f"got {len(section_order)}"
        )

    seen: set[str] = set()
    for sid in section_order:
        if not isinstance(sid, str):
            raise ValueError(f"Invalid section identifier type: {type(sid).__name__}")
        if sid not in expected_set:
            raise ValueError(
                f"Unknown section identifier '{sid}'. "
                f"Supported section IDs: {sorted(expected_set)}"
            )
        if sid in seen:
            raise ValueError(f"Duplicate section identifier '{sid}'")
        seen.add(sid)

    missing = expected_set - seen
    if missing:
        raise ValueError(f"Missing required section identifiers: {sorted(missing)}")

    return list(section_order)


def resolve_section_order(
    explicit_order: Sequence[str] | None = None,
    preferred_orders: Mapping[str, Sequence[str]] | None = None,
    template_id: str = "personal-classic",
    manifest: TemplateManifest | None = None,
) -> list[str]:
    """Resolve section order by precedence:
    1. Explicit requested order (if provided and valid; raises ValueError if invalid)
    2. Saved preference for this template (if valid)
    3. Template's default section order
    4. Historical default section order
    """
    if manifest is None:
        manifest = TemplateRegistryService.get_template_manifest(template_id)

    supported = (
        manifest.default_section_order
        if manifest and manifest.default_section_order
        else DEFAULT_SECTION_ORDER
    )

    if explicit_order is not None:
        return validate_section_order(explicit_order, supported)

    if preferred_orders:
        pref = preferred_orders.get(template_id)
        if pref:
            try:
                return validate_section_order(pref, supported)
            except ValueError:
                pass

    if manifest and manifest.default_section_order:
        return list(manifest.default_section_order)

    return list(DEFAULT_SECTION_ORDER)


def get_generation_section_order(
    generation_section_order: Sequence[str] | None,
    template_id: str = "personal-classic",
) -> list[str]:
    """Resolve section order for an existing generation.

    Legacy null values always resolve to template/historical default,
    NEVER to the user's current saved preference.
    """
    if generation_section_order:
        try:
            return validate_section_order(generation_section_order)
        except ValueError:
            pass

    manifest = TemplateRegistryService.get_template_manifest(template_id)
    if manifest and manifest.default_section_order:
        return list(manifest.default_section_order)
    return list(DEFAULT_SECTION_ORDER)


# ── Content split selection ───────────────────────────────────────────────────


def default_split_for_manifest(
    manifest: TemplateManifest,
    preferred_projects: int | None = None,
    preferred_experience: int | None = None,
) -> ContentSplit:
    """Return the manifest split entry that acts as the default.

    An explicit (preferred_projects, preferred_experience) pair wins when it is a
    valid split for the template; otherwise the template's default split applies.
    """
    if preferred_projects is not None and preferred_experience is not None:
        for split in manifest.allowed_content_splits:
            if (
                split.projects == preferred_projects
                and split.experience == preferred_experience
            ):
                return split
    return manifest.default_content_split


def split_is_allowed(projects: int, experience: int, manifest: TemplateManifest) -> bool:
    return (projects, experience) in {
        (s.projects, s.experience) for s in manifest.allowed_content_splits
    }


@dataclass(frozen=True)
class SplitAvailability:
    """One allowed split plus how many usable entries it still needs."""

    template_id: str
    projects: int
    experience: int
    label: str
    additional_projects: int
    additional_experiences: int

    @property
    def is_available(self) -> bool:
        return self.additional_projects == 0 and self.additional_experiences == 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "projects": self.projects,
            "experience": self.experience,
            "label": self.label,
            "additional_projects": self.additional_projects,
            "additional_experiences": self.additional_experiences,
        }


def split_availability(
    template: TemplateManifest,
    usable_project_count: int,
    usable_experience_count: int,
) -> list[SplitAvailability]:
    """Describe every allowed split for *template* against usable entry counts."""
    return [
        SplitAvailability(
            template_id=template.id,
            projects=split.projects,
            experience=split.experience,
            label=split.label,
            additional_projects=max(0, split.projects - usable_project_count),
            additional_experiences=max(0, split.experience - usable_experience_count),
        )
        for split in template.allowed_content_splits
    ]


def find_split(
    availability: Iterable[SplitAvailability],
    projects: int,
    experience: int,
) -> SplitAvailability | None:
    for split in availability:
        if split.projects == projects and split.experience == experience:
            return split
    return None


def select_viable_split(
    availability: Iterable[SplitAvailability],
    preferred: ContentSplit | None,
) -> SplitAvailability | None:
    """Pick the preferred split when it fits, otherwise the closest viable one.

    Generation and readiness use this same function so an agent that omits
    ``content_split`` never gets an incompatible default while another allowed
    split is satisfiable.
    """
    availability = list(availability)
    preferred_availability = None
    if preferred is not None:
        preferred_availability = find_split(
            availability, preferred.projects, preferred.experience
        )
        if preferred_availability and preferred_availability.is_available:
            return preferred_availability

    viable = [split for split in availability if split.is_available]
    if not viable:
        return None

    if preferred_availability is not None:
        return min(
            viable,
            key=lambda split: (
                abs(split.projects - preferred_availability.projects)
                + abs(split.experience - preferred_availability.experience),
                -split.projects,
                -split.experience,
            ),
        )

    return max(viable, key=lambda split: (split.projects + split.experience, split.projects))
