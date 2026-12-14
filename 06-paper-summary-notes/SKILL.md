---
name: paper-summary-notes
description: >-
  Deterministic scientific paper summarization and structured note-taking with native section alignment,
  6-field paper cards (including conclusion preconditions), deduplicated retrievable knowledge items,
  and 100% verbatim provenance anchoring. Use when: summarizing single or multiple research papers into
  section-aligned notes, standardized comparison cards, or anchored knowledge entries from JSON, JATS XML,
  Markdown, TXT, or PDF files. NOT for: open-ended web literature discovery, full-text translation,
  manuscript polishing, LaTeX compilation repair, or fabricating unreadable/missing figures and tables.
---

# Paper Summary & Structured Notes (`paper-summary-notes`)

Turn real scientific papers into **section-aligned**, **field-complete**, **verbatim-anchored**, and **reusable** structured notes using deterministic pre-indexing and verification (`scripts/studio.py`).

## Six Hard Red Lines

1. **Ground Every Fact in Actual Files**: Never infer scientific data, sample sizes, or metrics from domain labels or memory; inspect actual `/input` files only.
2. **Preserve Native Section Skeleton & Argument Flow**: Every `section_summaries` entry must follow the paper's original core section outline and strictly increasing order (filtering administrative back-matter like Funding/COI/References) and record `transition_from_prev` for non-opening sections.
3. **Complete All 6 Paper-Card Fields Including Preconditions**: Always fill `research_question`, `data_and_samples`, `methods_and_preconditions` (explicit `method` + `preconditions` under which conclusions hold), `main_findings`, `conclusions`, and `limitations_and_unreported`. Explicitly mark missing elements `not_reported`.
4. **Zero Fabricated Quotes or Fake Page Numbers**: Every reported claim must carry a verbatim substring `quote` verified against `work_index.json`. Never invent `page_number` or `"p. X"` when `has_pdf_page_numbers` is `false`; never guess numbers hidden in missing figure pixels or supplementary attachments.
5. **Separate Machine-Verifiable vs. Human-Review Items**: Tag every knowledge item and card field with `verification_tier` (`machine_verifiable` or `human_review_required` + `review_reason`), deduplicate entries, and normalize abbreviations via `terminology_glossary`.
6. **Checkpoint Early & Satisfy Dynamic `output_contract`**: Write an honest `draft` build early before spending remaining turns polishing, and ensure `/app/output/result.json` contains `case_id` and every field/status enum required by `/input/case.json`.

## 900s / 64-Request Four-Phase Cadence

| Phase | Target Budget | Goal & Concrete Action |
|---|---|---|
| **1. Prep & Scope** | Requests 1–4 (~60s) | Run Command 1 (`prep`). Read `/app/work/ingest_brief.md` to confirm `case_id`, `output_contract`, native section outlines, `has_pdf_page_numbers`, `missing_modalities`, and `input_issues`. |
| **2. Grounded Reading** | Requests 5–22 (~240s) | Read indexed paragraphs (for long papers use `studio.py read --work-dir /app/work --source S1 --start 0 --limit 25` or `--search`). Capture exact quotes, preconditions, terms/abbreviations, and unreported gaps. |
| **3. Draft & Checkpoint** | Requests 23–40 (~280s) | Populate `/app/work/draft.json` from `draft.template.json` (see `references/schema.md`). Run Command 2 with `--mode draft` to persist honest partial deliverables under `/app/output` and get `actionable_fixes`. |
| **4. Verify & Finalize** | Requests 41–60 (~260s) | Fix every blocker in `actionable_fixes` (section order, missing preconditions, duplicates, unverified quotes, fake pages). Run Command 2 with `--mode final` until exit code `0` (`validation_passed: true`). |

## Primary Commands

Resolve `$SKILL_DIR` once per shell call (works under Harbor `/skills/weekly-skill` or local checkouts):

```bash
SKILL_DIR="$(for d in /skills/weekly-skill /skills/paper-summary-notes /app/submission .; do [ -f "$d/scripts/studio.py" ] && { echo "$d"; break; }; done)"
```

### Command 1 — Ingest, Outline Extraction & Contract Inspection (`prep`)

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep --input-dir /input --work-dir /app/work
```

Produces `/app/work/ingest_brief.md`, `case_brief.json`, `work_index.json`, and editable `draft.template.json`.
*(Long-document helper: `python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --source S1 --start 0 --limit 25 [--section ...] [--search ...]`)*

### Command 2 — Deterministic Verification & Atomic Delivery (`build`)

```bash
python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode draft
# After fixing actionable_fixes, run final strict gate:
python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode final
```

Optional `--extra-fields <json_file_or_str>` supplies any custom `output_contract` fields not covered by automatic semantic mapping.

## What `build` Enforces Deterministically

- **Structure Alignment**: Checks coverage and strict ordering of all native `is_core_argument` sections plus non-empty `transition_from_prev`.
- **6-Field Paper Card**: Verifies all 6 fields, mandatory `preconditions` list, evidence presence for reported fields, and multi-paper `cross_paper_comparison`.
- **Knowledge Dedup & Triage**: Maps abbreviations/aliases to `canonical_term`, blocks duplicate/near-duplicate entries (`Jaccard >= 0.85`), detects glossary conflicts, and compiles `human_review_queue`.
- **100% Verbatim Anchor Audit**: Applies scientific Unicode normalization (`–`/`−`/`×`/Greek/smart quotes/whitespace), backfills exact `char_span`, auto-reanchors mistyped `paragraph_id` (logged in `change_log`), and hard-blocks unverified quotes (`UNVERIFIED_QUOTE`) or fake page numbers (`FABRICATED_PAGE_NUMBER`).
- **Exit Behavior**: `--mode final` always writes honest atomic outputs, returning exit code `0` when clean or `2` with compact `actionable_fixes` if blockers force degradation to `partial`.

## Degradation & Edge-Case Rules

| Input Condition | Required Behavior |
|---|---|
| Empty / corrupted / encrypted PDF / zero readable text | Run `build --mode final` directly (no draft needed); emits honest `refused`/`unverifiable` (mapped to contract enum) with `manual_takeover_points`. |
| Scanned/low-text PDF or two-column order risk | Extract only verifiable text, preserve honest `partial` status, flag affected items `human_review_required`. |
| Missing figure pixels, raw tables, or supplementary files | Cite only values stated explicitly in prose/captions; record gaps in `unreported_and_uncertainties`. |
| Non-Chinese / multilingual papers | Keep `quote` verbatim in source language; write structured notes in task language while preserving technical terms. |

## Four-Pillar Quality Check Before `--mode final`

- **Aligned (`对得上`)**: Confirm `section_summaries` matches every `[CORE]` section from `ingest_brief.md` in native ascending order with explicit `transition_from_prev`, excluding `[BACK_MATTER]` sections.
- **Retained (`留得住`)**: Confirm every paper has all 6 card fields, non-empty `methods_and_preconditions.preconditions`, and explicit `not_reported` labels for omitted controls, metrics, or experimental validations.
- **Traceable (`找得回`)**: Confirm every reported claim carries a copied verbatim `quote` (`>= 4` chars) and `page_number: null` whenever `has_pdf_page_numbers` is `false`.
- **Reusable (`用得上`)**: Confirm `terminology_glossary` maps all abbreviations/aliases, `knowledge_items` are atomic and deduplicated, and `human_review_required` items explain exact takeover locations.

## Multi-Paper & Cross-Study Comparison

When `/input` contains multiple papers (`S1`, `S2`, ...):
1. Populate one `papers[]` object per `source_id` in `/app/work/draft.json` using each paper's own native section outline.
2. Share unified `terminology_glossary` canonical names across papers so `build` emits an aligned `cross_paper_comparison` matrix in both `result.json` and `paper_card.json`.

## Output Artifacts (`/app/output`)

- `result.json`: All original `output_contract` fields + `case_id`, mapped `status`, structured notes, verified `evidence`, `uncertainties`, `change_log`, and `manual_takeover_points`.
- `structured_notes.md`: Reusable Markdown note sheet (paper card table, native section summaries, glossary, knowledge items, human review queue).
- `paper_card.json` & `knowledge_items.json`: Standalone machine-reusable cards and tag/type-indexed knowledge store.

For detailed draft JSON fields and controlled vocabularies, read `references/schema.md`.
For a synthetic end-to-end calling sample (`[ILLUSTRATIVE EXAMPLE ONLY]`), see `examples/minimal_example/README.md`.
