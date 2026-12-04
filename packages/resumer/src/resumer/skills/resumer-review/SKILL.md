---
name: resumer-review
description: Use when the user asks to review, polish, or visually check a drafted or tailored Resumer résumé for orphans, page overflow, formatting consistency, or layout defects before finalizing.
---

# Resumer Pre-Finalize Review Checklist

Use this skill before calling `finalize_resume`—or whenever the user asks to audit, polish, or fix layout and visual formatting issues in a generated résumé.

## Step 1: Run Deterministic Checks

1. Call `get_generation` with `generation_id` to inspect the current draft, status, template, creativity mode, and any open evaluator issues.
2. Call `detect_orphans` with `generation_id` to list exact `orphans` (bullets with trailing 1–3 word lines) and `oversize` bullets that exceed ideal line density.
3. Call `render_preview` with `generation_id` to generate the PDF and PNG page images. Always inspect every rendered PNG visually—character counts alone cannot catch font-wrap collisions or awkward whitespace.

## Step 2: Visual Inspection Checklist (PNG)

Inspect the rendered PNG image(s) carefully against all five criteria:

1. **One-page fit:**
   - Confirm `page_count` is `1` (unless the user explicitly requested a multi-page résumé).
   - Verify no section or single bullet spills onto a sparse page 2, and check that bottom whitespace feels balanced rather than cramped or half-empty.
2. **No orphans or widows:**
   - Check the final line of every bullet point.
   - Any bullet ending with 1–3 hanging words wastes a full line; tighten it by a few filler words so it pulls onto the previous line cleanly.
3. **Consistent dates, locations, and punctuation:**
   - Verify date ranges use one uniform style (e.g., `May 2024 – Present`) with consistent en-dashes and right alignment across experiences, projects, education, and extracurriculars.
   - Confirm bullet punctuation (periods vs no periods) is consistent across the entire résumé.
4. **Balanced bolding:**
   - Check that bold (`**...**`) highlights key metrics or compact impact phrases rather than entire sentences or erratic words.
   - Avoid unbolded walls of text in `larp` mode and avoid over-bolding in `proper` mode.
5. **No overflow or clipping:**
   - Inspect header contact links, right-aligned dates, and skill category rows for awkward line wraps, overlapping columns, or clipped characters.

## Step 3: Turn Findings into Targeted Revisions

Never rewrite the whole résumé during a layout review. Map each concrete finding to a surgical patch in `apply_revisions` using the exact JSON path:

| Defect observed | Targeted fix via `apply_revisions` |
|---|---|
| Trailing 1–3 word orphan line | Trim 2–5 filler words at that exact bullet path without dropping the metric or core technical detail |
| Oversize 3+ line bullet | Condense redundant clauses into a crisp 1–2 line bullet |
| Page 2 spillover (1–3 lines) | Tighten the longest orphan bullets first, then trim the least relevant skill item if needed |
| Inconsistent bolding or punctuation | Patch only the inconsistent bullet paths so formatting matches the rest of the page |

Rules while editing:
- Never invent new employers, titles, dates, degrees, or metrics while tightening text.
- In `proper` mode, keep every numeric value grounded in the brief's `source_metrics`.
- Call `apply_revisions` with `generation_id` and the minimal `revisions` list:
  ```json
  [
    {"path": "experiences[1].bullet_points[0]", "text": "Cut p95 API latency by **38%** via Redis caching and batched SQL reads."}
  ]
  ```
- Re-run `render_preview` (and `detect_orphans` if needed) after applying revisions to confirm the updated PNG passes every checklist item.

## Step 4: Finalize and Report

- Once `apply_revisions` returns `ready` and the rendered PNG passes all visual checks, call `finalize_resume` with `generation_id`.
- Report the finalized `pdf_path`, confirm the visual checklist passed, and summarize the specific layout adjustments made.

## CLI Fallbacks (Without MCP)

```bash
# List or inspect existing generations
resumer generations list
resumer generations show <GENERATION_ID>

# Run orphan detection and preview rendering via CLI
resumer tool detect_orphans --args '{"generation_id": "<GENERATION_ID>"}'
resumer check draft.json --generation <GENERATION_ID>
resumer render draft.json -o preview.pdf --png --generation <GENERATION_ID>
```
