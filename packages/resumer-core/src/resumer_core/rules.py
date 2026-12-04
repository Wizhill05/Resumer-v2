"""Pure resume rules, skill normalization, bullet density, and trimming helpers.

Moved out of backend/src/pipeline/nodes.py so resumer_core has zero dependency on
LangChain, OpenAI, SQLAlchemy, or FastAPI.
"""

from __future__ import annotations

import ast
import copy
import itertools
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from resumer_core.render import REPAIR_TARGET_LINES_MAX, REPAIR_TARGET_LINES_MIN
from resumer_core.skill_categories import merge_skill_categories
from resumer_core.skill_enrichment import collect_evidence_skills, enrich_skills

def _coerce_skill_items(items: Any) -> list[str]:
    if items is None:
        return []

    if isinstance(items, str):
        text = items.strip()
        if text.startswith("[") and text.endswith("]"):
            try:
                parsed = ast.literal_eval(text)
                if isinstance(parsed, (list, tuple)):
                    items = parsed
                else:
                    items = [text]
            except (ValueError, SyntaxError):
                items = [text.strip("[]")]
        else:
            items = [part.strip() for part in text.split(",")]
    elif not isinstance(items, (list, tuple, set)):
        items = [items]

    cleaned = []
    seen = set()
    for item in items:
        if isinstance(item, (list, tuple, set)):
            candidates = _coerce_skill_items(item)
        else:
            candidates = [str(item)]
        for candidate in candidates:
            skill = candidate.strip().strip("[]'")
            skill = re.sub(r"\s+", " ", skill)
            if not skill or skill in seen:
                continue
            seen.add(skill)
            cleaned.append(skill)
    return cleaned


def _normalize_skills(skills: Any) -> dict[str, list[str]]:
    if not isinstance(skills, dict):
        return {}
    # Merge on canonical keys (shared logic in core) so drifted variants like
    # "Programming & Backend" vs "Programming Backend" collapse into one.
    return merge_skill_categories(
        {category: _coerce_skill_items(items) for category, items in skills.items()}
    )


VALID_CREATIVITY_MODES = ("proper", "larp", "super_larp")


def _apply_professional_sans_skill_budget(skills: dict[str, list[str]]) -> dict[str, list[str]]:
    """Enforce professional-sans generation-only skill budget:
    max 4 categories, max 20 skills, and approximately 300/320 characters across all skill values.
    """
    capped_categories = list(skills.items())[:4]
    budgeted: dict[str, list[str]] = {}
    current_count = 0
    current_chars = 0

    for cat, items in capped_categories:
        cat_items = []
        for item in items:
            s = (item or "").strip()
            if not s:
                continue
            if len(s) > 320:
                s = s[:320].strip()
            if current_count >= 20:
                break
            if current_chars + len(s) > 320:
                if current_count == 0:
                    s = s[:320 - current_chars].strip()
                    if s:
                        cat_items.append(s)
                        current_count += 1
                        current_chars += len(s)
                break
            cat_items.append(s)
            current_count += 1
            current_chars += len(s)
        if cat_items:
            budgeted[cat] = cat_items
        if current_count >= 20 or current_chars >= 320:
            break

    return budgeted


SkillCovered = Callable[[str, Iterable[str]], bool]


def drop_covered_additions(
    skills: dict[str, list[str]], original: Iterable[str], covered: SkillCovered
) -> dict[str, list[str]]:
    """Remove skills added after ``original`` (enrichment / coverage) that ``covered`` says another kept
    skill already names. Skills the writer produced are never removed. Own-model merge only."""
    original_keys = {s.casefold().strip() for s in original}
    kept_all = [s for items in skills.values() for s in items]
    out: dict[str, list[str]] = {}
    for category, items in skills.items():
        kept: list[str] = []
        for s in items:
            if s.casefold().strip() not in original_keys:
                others = [o for o in kept_all if o is not s and o.casefold().strip() != s.casefold().strip()]
                if covered(s, others):
                    kept_all = [o for o in kept_all if o is not s]
                    continue
            kept.append(s)
        out[category] = kept
    return {k: v for k, v in out.items() if v or not skills.get(k)}


def _ensure_jd_skill_coverage(
    skills: dict[str, list[str]],
    jd_skills: list[str],
    mode: str,
    template_id: str | None = None,
    covered: SkillCovered | None = None,
) -> dict[str, list[str]]:
    """In LARP modes guarantee JD skills appear in the skills section.

    Proper mode returns skills untouched (or budgeted if professional-sans).
    LARP/Super-LARP append any missing JD extracted_skills (case-insensitive)
    to the first non-soft category, creating one if needed.
    Caps injected skills to avoid unbounded stuffing.
    ``covered`` (own-model merge only) replaces the exact match with a broader duplicate rule.
    When template_id is 'professional-sans', respects the layout budget:
    at most 4 categories and roughly 20 skills/320 chars total.
    """
    if template_id == "professional-sans":
        skills = _apply_professional_sans_skill_budget(skills)

    if mode not in ("larp", "super_larp") or not jd_skills:
        return skills
    missing = []
    if covered is None:  # server pipeline: exact, case-insensitive match only
        existing_lower = {s.lower() for items in skills.values() for s in items}
        for s in jd_skills:
            name = (s or "").strip()
            if name and name.lower() not in existing_lower:
                missing.append(name)
                existing_lower.add(name.lower())
    else:  # own-model merge: the caller's alias / product-token rule
        existing = [s for items in skills.values() for s in items]
        for s in jd_skills:
            name = (s or "").strip()
            if name and not covered(name, existing):
                missing.append(name)
                existing.append(name)
    if not missing:
        return skills

    target_key = None
    for key in skills:
        if "soft" not in key.lower():
            target_key = key
            break
    if target_key is None:
        if template_id == "professional-sans" and len(skills) >= 4:
            target_key = next(iter(skills))
        else:
            target_key = next(iter(skills), "Tools & Technologies")
            skills.setdefault(target_key, [])

    if template_id == "professional-sans":
        for s in missing:
            s_clean = s.strip()
            if len(s_clean) > 320:
                s_clean = s_clean[:320].strip()
            current_count = sum(len(items) for items in skills.values())
            current_chars = sum(len(item) for items in skills.values() for item in items)
            if current_count >= 20 or current_chars + len(s_clean) > 320:
                break
            skills[target_key].append(s_clean)
    else:
        missing = missing[:15]
        skills[target_key] = [*skills.get(target_key, []), *missing]

    return skills


def postprocess_generated_skills(
    skills_raw: Any,
    *,
    evidence: dict[str, Any],
    project_names: list[str],
    job_analysis: dict[str, Any],
    keywords: list[str],
    mode: str,
    template_id: str | None,
    manifest: dict[str, Any],
    covered: SkillCovered | None = None,
) -> tuple[dict[str, list[str]], int, int]:
    """Normalize -> enrich from candidate evidence -> professional-sans budget -> JD coverage.

    Returns (skills, count before enrichment, count after enrichment). Shared by summary_skills_node and
    the own-model merge. The server pipeline passes no ``covered`` and gets exactly its original
    behaviour (exact, case-insensitive JD matching). The own-model merge passes its duplicate rule
    (aliases, product tokens): JD coverage skips covered skills and covered additions are dropped.
    """
    skills = _normalize_skills(skills_raw)
    written = {k: list(v) for k, v in skills.items()}
    jd_skills = job_analysis.get("extracted_skills") or []
    compact = template_id == "professional-sans"
    job_terms = [*jd_skills, *(job_analysis.get("key_requirements") or []), *(keywords or [])]
    before = sum(len(v) for v in skills.values())
    skills = enrich_skills(
        skills,
        collect_evidence_skills(evidence, project_names),
        job_terms,
        floor_total=14 if compact else 16,
        max_total=20 if compact else 24,
        max_categories=manifest.get("max_skills_categories") or 6,
    )
    after = sum(len(v) for v in skills.values())
    if compact:
        skills = _apply_professional_sans_skill_budget(skills)
    skills = _ensure_jd_skill_coverage(skills, jd_skills, mode, template_id=template_id, covered=covered)
    if covered is not None:
        skills = drop_covered_additions(skills, [s for items in written.values() for s in items], covered)
    return skills, before, after


_METRIC_TOKEN = re.compile(
    r"(?<![A-Za-z0-9.])(?!(?:19|20)\d\d\b)[$<>~]?\d[\d,.]*\s?(?:%|x|ms|s|[kKMB]|\+)?(?![A-Za-z])"
)


_BOLD_SPAN = re.compile(r"\*\*(.+?)\*\*")


def _source_metrics(texts: list[str]) -> list[str]:
    """Distinct numbers stated in the source text, in order (years and version-like tokens excluded)."""
    found: list[str] = []
    for text in texts:
        for match in _METRIC_TOKEN.finditer(text or ""):
            token = match.group(0).strip(" .,")
            if token and token not in found:
                found.append(token)
    return found[:12]


def _is_metric_span(span: str) -> bool:
    span = span.strip()
    return bool(
        re.match(r"^[<>~$+\-]?\s?\d", span)
        or re.search(r"\d\s?(?:%|x\b|ms\b|s\b|[KMB]\b|\+)", span)
    )


def bullet_density(text: str) -> tuple[int, int]:
    """(bold metric spans, bold technology spans) in a bullet."""
    spans = _BOLD_SPAN.findall(text or "")
    metrics = sum(1 for s in spans if _is_metric_span(s))
    return metrics, len(spans) - metrics


EXTRACURRICULAR_HEADER_TITLES = frozenset({
    "achievements", "activities", "extra-curricular",
    "extracurricular", "awards", "honors",
})


def clamp_assembled_skills(skills: Any, manifest: dict[str, Any]) -> dict[str, list[str]]:
    """Final skills clamp at assembly: category limit from the manifest, professional-sans item cap."""
    max_skills_cat = manifest.get("max_skills_categories")
    skills_assembled = _normalize_skills(skills)
    if max_skills_cat and len(skills_assembled) > max_skills_cat:
        skills_assembled = {k: v for k, v in list(skills_assembled.items())[:max_skills_cat]}
    if manifest.get("id") == "professional-sans":
        total_items = sum(len(v) for v in skills_assembled.values())
        if total_items > 22:
            capped_skills: dict[str, list[str]] = {}
            for cat, items in skills_assembled.items():
                capped_skills[cat] = items[:max(1, 20 // len(skills_assembled))]
            skills_assembled = capped_skills
    return skills_assembled


def map_education(education: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Education entries exactly as assembly_node maps them (rendered as-is)."""
    return [
        {
            "institution": edu.get("institution"),
            "degree": edu.get("degree"),
            "location": edu.get("location"),
            "start_date": edu.get("start_date"),
            "end_date": edu.get("end_date"),
            "gpa": edu.get("gpa"),
            "coursework": edu.get("coursework") or [],
        }
        for edu in education or []
    ]


FINAL_TRIM_MAX_ITER = 6


_CLAUSE_BREAK = re.compile(
    r"(?<=[;:])\s+"
    r"|(?<=,)\s+(?=\w+ing\b)"
    r"|\s+(?=(?:with|using|while|enabling|ensuring|allowing|leveraging|via|plus|yielding|achieving|"
    r"delivering|saving|resulting|driving|improving)\b)",
    re.I,
)


_DANGLING_TAIL = re.compile(
    r"[\s,;:\-–—]*(?:\b(?:and|or|with|using|while|to|for|by|via|in|on|of|the|a|an|plus|so|that|which|across|through|"
    r"enabling|ensuring|allowing|leveraging)\b[\s,;:]*)+$",
    re.I,
)


def _tidy_trimmed(text: str) -> str:
    if text.count("**") % 2:
        cut = text.rfind("**")
        text = text[:cut] + text[cut + 2:]
    return _DANGLING_TAIL.sub("", text).rstrip(" ,;:-–—")


_TAIL_BREAK = re.compile(
    r"(?<=[;:])\s+"
    r"|(?<=,)\s+(?=\w+ing\b)"
    r"|\s+(?=(?:with|using|while|enabling|ensuring|allowing|leveraging|via|plus|yielding|achieving|"
    r"delivering|saving|resulting|driving|improving|across|for|to|by|at|in|on|and|or|through|into|from)\b)",
    re.I,
)


def _trim_bullet(text: str, max_visible: int) -> str:
    """Shorten text to at most max_visible visible characters without breaking its grammar.

    Two safe operations are considered: dropping whole clauses (strict boundaries, the action clause is
    always kept) and cutting the tail at a preposition or connector. Whichever candidate that fits keeps the
    most bold spans (metrics and technologies) wins, then the longest. If nothing fits, the action clause is
    cut at a word boundary.
    """
    if _visible_len(text) <= max_visible:
        return text
    candidates: list[str] = []
    segments = [s for s in _CLAUSE_BREAK.split(text) if s and s.strip()]
    removable = list(range(1, len(segments)))[:10]
    for drop_count in range(1, len(removable) + 1):
        for dropped in itertools.combinations(removable, drop_count):
            candidates.append(" ".join(seg for i, seg in enumerate(segments) if i not in dropped))
    candidates.extend(text[: m.start()] for m in _TAIL_BREAK.finditer(text) if m.start() > 0)

    best: tuple[int, int, str] | None = None
    for candidate in candidates:
        tidy = _tidy_trimmed(candidate)
        length = _visible_len(tidy)
        if not tidy or length > max_visible:
            continue
        score = (len(_BOLD_SPAN.findall(tidy)), length, tidy)
        if best is None or score[:2] > best[:2]:
            best = score
    out = best[2] if best else segments[0]
    if _visible_len(out) > max_visible:
        words = out.split(" ")
        while words and _visible_len(" ".join(words)) > max_visible:
            words.pop()
        out = _tidy_trimmed(" ".join(words))
    # Word and clause cuts assume space-separated words. Unspaced scripts (CJK) and long tokens (URLs)
    # leave nothing or a stub: cut at a script-aware boundary instead.
    if _needs_unicode_cut(text) and _visible_len(out) < max_visible * 0.6:
        cut = unicode_cut(text, max_visible)
        if _visible_len(cut) > _visible_len(out):
            out = cut
    return out


_BREAK_PUNCT = set(",.;:!?)]}/-–—、。，．；：！？）」』】〉》")


_LONG_WORD = re.compile(r"[^\s]{30,}")


def _is_wide(ch: str) -> bool:
    """East Asian wide/fullwidth characters: each one is a line-break opportunity and ~1em wide."""
    return unicodedata.east_asian_width(ch) in ("W", "F")


def _attaches_to_previous(ch: str) -> bool:
    """True for code points that must stay with the previous character (same grapheme cluster)."""
    cp = ord(ch)
    return (
        unicodedata.combining(ch) != 0
        or unicodedata.category(ch) in ("Mn", "Me", "Mc")
        or 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF  # variation selectors
        or 0x1F3FB <= cp <= 0x1F3FF  # emoji skin-tone modifiers
        or cp == 0x200D
    )


def _needs_unicode_cut(text: str) -> bool:
    plain = text.replace("**", "")
    return any(_is_wide(c) for c in plain) or bool(_LONG_WORD.search(plain))


def unicode_cut(text: str, max_visible: int) -> str:
    """Longest prefix of ``text`` with at most ``max_visible`` visible characters (``**`` not counted).

    Cuts at a line-break opportunity when one is near the limit (a space, punctuation, or either side of
    a CJK character), otherwise at a grapheme boundary (never between a base character and its
    combining marks or modifiers). Never cuts inside a ``**bold**`` pair: the cut moves before the pair.
    Only when the text opens with a bold span longer than the limit (no other non-empty cut exists) is
    the pair closed at the cut, so the markers stay balanced. Always terminates and always returns at
    most ``max_visible`` visible chars.
    """
    max_visible = max(int(max_visible), 0)
    if _visible_len(text) <= max_visible:
        return text
    points: list[tuple[int, int, bool]] = []  # (index into text, visible chars before, inside bold)
    in_bold, vis, i, n = False, 0, 0, len(text)
    while i < n:
        points.append((i, vis, in_bold))
        if text.startswith("**", i):
            in_bold = not in_bold
            i += 2
            continue
        vis += 1
        i += 1
    points.append((n, vis, in_bold))
    plain = text.replace("**", "")

    def visible_before(v: int) -> str:
        return plain[v - 1] if v > 0 else ""

    def visible_next(v: int) -> str:
        return plain[v] if v < len(plain) else ""

    def grapheme_ok(v: int) -> bool:
        nxt, prev = visible_next(v), visible_before(v)
        return not (nxt and _attaches_to_previous(nxt)) and prev != "\u200d"

    def good_break(v: int) -> bool:
        prev, nxt = visible_before(v), visible_next(v)
        return (
            prev.isspace() or nxt.isspace() or prev in _BREAK_PUNCT
            or (prev and _is_wide(prev)) or (nxt and _is_wide(nxt))
        )

    fitting = [p for p in points if p[1] <= max_visible and grapheme_ok(p[1])]
    outside = [p for p in fitting if not p[2]]
    window = max(4, min(12, max_visible // 8))

    def pick(cands: list[tuple[int, int, bool]]) -> tuple[int, int, bool] | None:
        if not cands:
            return None
        top = max(p[1] for p in cands)
        good = [p for p in cands if p[1] >= top - window and good_break(p[1])]
        return max(good or cands, key=lambda p: (p[1], p[0]))

    choice = pick(outside)
    if choice is None or choice[1] == 0:
        inside = pick([p for p in fitting if p[2]])
        if inside is not None and inside[1] > 0:
            out = text[: inside[0]].rstrip() + "**"
            if out.endswith("****"):
                out = out[:-4]
            return out.rstrip(" ,;:-–—、，；：")
    if choice is None:
        return ""
    return text[: choice[0]].rstrip().rstrip(" ,;:-–—、，；：")


def _resume_bullet_ref(resume: dict[str, Any], finding: dict[str, Any]) -> tuple[list, int, str] | None:
    """(container, index, key) addressing the text of a detector finding inside the resume."""
    section = _SECTION_ALIASES.get(finding.get("section") or "")
    entry, bullet = finding.get("entry_idx"), finding.get("bullet_idx")
    if section is None or entry is None:
        return None
    try:
        if section == "experience":
            return resume["experiences"][entry]["bullet_points"], bullet, ""
        if section == "projects":
            return resume["projects"][entry]["bullet_points"], bullet, ""
        return resume["extracurriculars"], entry, "description"
    except (KeyError, IndexError, TypeError):
        return None


@dataclass
class OversizeTrimResult:
    """Outcome of trim_oversize_bullets. ``rendered`` is False when nothing was re-rendered."""

    resume: dict[str, Any]
    rendered: bool = False
    pdf_bytes: bytes = b""
    page_count: int = 0
    findings: list[dict[str, Any]] = field(default_factory=list)
    page_fill_percent: float | None = None
    trimmed: dict[tuple, tuple[str, str]] = field(default_factory=dict)
    remaining_oversize: list[dict[str, Any]] = field(default_factory=list)
    error: Exception | None = None
    hard_truncated: set[tuple] = field(default_factory=set)

    @property
    def chars_removed(self) -> int:
        return sum(_visible_len(a) - _visible_len(b) for a, b in self.trimmed.values())


HARD_TRUNCATE_LINE_FACTORS = (1.7, 1.4, 1.0, 0.8)


def _finding_chars_per_line(finding: dict[str, Any], text: str) -> float:
    cpl = finding.get("charsPerLine")
    if isinstance(cpl, (int, float)) and cpl > 0:
        return float(cpl)
    target = finding.get("targetCharsMax")
    if isinstance(target, (int, float)) and target > 0:
        return float(target) / REPAIR_TARGET_LINES_MAX
    lines = finding.get("renderedLines") or 3
    return _visible_len(text) / max(float(lines), 1.0)


def trim_oversize_bullets(
    resume_in: dict[str, Any],
    oversize: list[dict[str, Any]],
    render: Callable[[dict[str, Any]], tuple[bytes, int, list[dict[str, Any]], float | None]],
    *,
    hard_truncate: bool = False,
) -> OversizeTrimResult:
    """Deterministic layout guard: trim every bullet the render shows on 3+ lines, re-render, repeat.

    ``render(resume)`` renders at the final (fixed) font size and returns (pdf bytes, page count,
    detector findings, page fill %). The input resume is not mutated. Shared by finalize_layout_node
    (server pipeline) and the own-model finalize step so both apply the same trimming.

    With ``hard_truncate`` (own-model finalize), bullets still on 3+ lines after the grammatical trims
    are cut to HARD_TRUNCATE_LINE_FACTORS x their chars-per-line at a safe boundary (``unicode_cut``),
    re-rendering after each step; the last factor is below one line, so the loop is bounded and ends
    verified unless measurement itself is wrong.
    """
    resume = copy.deepcopy(resume_in)
    result = OversizeTrimResult(resume=resume)
    if not oversize:
        return result
    shrink = 1.0
    current = oversize

    def replace(finding: dict[str, Any], make: Callable[[str], str]) -> bool:
        ref = _resume_bullet_ref(resume, finding)
        if ref is None:
            return False
        container, index, key = ref
        try:
            original = container[index][key] if key else container[index]
        except (IndexError, KeyError, TypeError):
            return False
        shorter = make(original)
        if not shorter or shorter == original:
            return False
        if key:
            container[index][key] = shorter
        else:
            container[index] = shorter
        ident = (finding.get("section"), finding.get("entry_idx"), finding.get("bullet_idx"))
        result.trimmed[ident] = (result.trimmed.get(ident, (original, shorter))[0], shorter)
        return True

    def rerender() -> bool:
        try:
            pdf_bytes, pages, found, fill = render(resume)
        except Exception as exc:
            result.error = exc
            return False
        result.rendered = True
        result.pdf_bytes, result.page_count, result.findings, result.page_fill_percent = pdf_bytes, pages, found, fill
        return True

    for _ in range(FINAL_TRIM_MAX_ITER):
        for finding in current:
            limit_base = finding.get("targetCharsMax")
            replace(finding, lambda t, b=limit_base: _trim_bullet(t, int((b or _visible_len(t)) * shrink)))
        if not rerender():
            return result
        current = [o for o in result.findings if o.get("fix_type") == "oversize"]
        if not current:
            break
        shrink *= 0.93

    if hard_truncate and current:
        for factor in HARD_TRUNCATE_LINE_FACTORS:
            changed = False
            for finding in current:
                ident = (finding.get("section"), finding.get("entry_idx"), finding.get("bullet_idx"))

                def cut(t: str, f: dict[str, Any] = finding) -> str:
                    return unicode_cut(t, int(_finding_chars_per_line(f, t) * factor))

                if replace(finding, cut):
                    result.hard_truncated.add(ident)
                    changed = True
            if not changed:
                continue
            if not rerender():
                return result
            current = [o for o in result.findings if o.get("fix_type") == "oversize"]
            if not current:
                break

    result.remaining_oversize = current
    return result


_REPAIR_AIM_FRACTION = 0.5


def _visible_len(text: str) -> int:
    return len(text.replace("**", ""))


_SECTION_ALIASES = {
    "experience": "experience", "experiences": "experience",
    "project": "projects", "projects": "projects",
    "extracurricular": "extracurriculars", "extracurriculars": "extracurriculars",
}


def _repair_length_window(orphan: dict[str, Any], current_text: str) -> dict[str, int] | None:
    """Visible-character window that renders as a well-filled 2-line bullet."""
    lo, hi = orphan.get("targetCharsMin"), orphan.get("targetCharsMax")
    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
        cpl = orphan.get("charsPerLine")
        if not isinstance(cpl, (int, float)) or cpl <= 0:
            return None
        lo, hi = cpl * REPAIR_TARGET_LINES_MIN, cpl * REPAIR_TARGET_LINES_MAX
    lo, hi = int(lo), int(hi)
    current = _visible_len(current_text)
    if hi <= lo:
        return None
    if orphan.get("fix_type") == "oversize":
        return {"min": lo, "max": hi, "aim": lo + round((hi - lo) * _REPAIR_AIM_FRACTION), "current": current}
    if current >= hi - 4:
        return None
    aim = max(lo + round((hi - lo) * _REPAIR_AIM_FRACTION), current + 8)
    return {"min": lo, "max": hi, "aim": min(aim, hi - 2), "current": current}


