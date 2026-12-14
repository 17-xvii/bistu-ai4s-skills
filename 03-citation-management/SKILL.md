---
name: citation-management
description: Deterministic academic reference and citation management workflow for manuscripts and multi-format bibliography libraries. Use when inserting or relocating in-text citations, renumbering sequential citations and synchronizing body/caption/appendix markers with reference lists, deduplicating multi-source libraries (BibTeX/RIS/EndNote/CNKI/JSON/plain text) with anti-false-merge guards, formatting to GB/T 7714-2015 or APA 7th, or verifying claim-to-reference grounding and missing metadata. NOT for literature search/discovery on the live web, full-paper peer review without a bibliography task, or inventing missing DOIs/references.
---

# Citation & Reference Management Skill (Writing 04)

Deliver editable manuscripts, synchronized reference lists, explainable deduplication records, and claim-level provenance audits under Bohrium Harbor runtime constraints (64 requests, 900s, 16384 tokens/response).

## Six Hard Red Lines

1. **Zero Fabrication**: Every cited `canonical_id`, DOI, year, author, and venue MUST trace back to real records parsed from `/input`. Never invent missing DOIs, page numbers, or unprovided papers.
2. **Never False-Merge Same-Author Works**: Entries sharing authors but differing in title/DOI/publication are protected by `do_not_merge` guards. Never merge distinct papers by the same author.
3. **Strict Bidirectional Sync**: In sequential numeric mode, body/caption/appendix citations and the reference list MUST form a gap-free `1..N` bijection (zero dangling citations; uncited entries isolated outside `1..N`).
4. **Claim-Level Grounding Required**: Every key citation point must specify exact placement ("挂得对") and verified `alignment_status` + `evidence_basis` ("对得上"); flag weak/mismatched support honestly instead of smoothing over it.
5. **Honest Uncertainty & Graceful Degradation**: Record missing metadata (`doi`, `volume`, `pages`, `year`), parse warnings, or unreadable inputs explicitly in `manual_review_items` and `uncertainty`; return `refused` or `partial` when inputs are empty or incomplete.
6. **Early Draft, Incremental Convergence**: Run `build --mode draft` early to persist honest partial deliverables in `/app/output`, then resolve all `actionable_fixes` before `build --mode final`.

## 900s Four-Phase Execution Rhythm

| Phase | Target Window | Budget | Actions & Exit Criteria |
|---|---|---|---|
| **1. Ingest & Audit** | 0–120s | 2–5 reqs | Detect `$SKILL_DIR`, run `prep`, read `/app/work/ingest_brief.md` and `task.md`; check `output_contract`, `do_not_merge`, unresolved markers, and missing fields. |
| **2. Semantic Review & Draft** | 120–420s | 8–18 reqs | Use `read` on long manuscripts/bibliographies as needed; author `/app/work/draft.json` per `references/schema.md` (resolve `legacy_ref_map`, verify `manual_merges` only for true bilingual/cross-edition duplicates, specify `edit_operations`, and complete `claim_citation_checks`). |
| **3. Deterministic Draft Build** | 420–620s | 4–8 reqs | Run `build --mode draft` to produce early `/app/output/result.json`, `manuscript_updated.md`, `references_formatted.md`, `dedup_and_audit.json`, and `audit_report.md`; inspect `actionable_fixes`. |
| **4. Final Verify & Publish** | 620–900s | 4–8 reqs | Fix all blocking items in `/app/work/draft.json`, run `build --mode final` until exit code `0` (`actionable_fixes == []`), verify `/app/output/result.json` satisfies all `output_contract` fields and `status` enum. |

## Core Commands (2 Primary Commands + Optional Reader)

First locate the installed skill directory dynamically:

```bash
for d in "/skills/weekly-skill" "/app/submission" "$(pwd)"; do
  [ -f "$d/scripts/studio.py" ] && SKILL_DIR="$d" && break
done
```

### Command 1 — `prep` (Ingest, Deduplicate & Generate Editable Skeleton)

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep \
  --input-dir /input \
  --work-dir /app/work
```

Outputs in `/app/work/`:
- `ingest_brief.md`: Compact catalog of canonical IDs, auto-merged duplicate groups, `do_not_merge` pairs, unresolved markers, uncited claim candidates, missing fields, and `output_contract`.
- `case_brief.json` & `work_index.json`: Structured parsed state and line-indexed source cache.
- `draft.template.json`: Editable skeleton to copy/save as `/app/work/draft.json`.

*(Optional for long files)* Paginated or regex source inspection:
```bash
python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --source manuscript.md --start 0 --limit 60
python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --search "Table|Figure|图|表" --limit 30
```

### Command 2 — `build` (Renumber, Format, Verify & Atomically Publish)

```bash
# Early safety checkpoint (allows partial output while surfacing actionable_fixes)
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work --out-dir /app/output \
  --draft /app/work/draft.json --mode draft

# Final strict gate (exit code 0 only when all hard verification gates pass)
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work --out-dir /app/output \
  --draft /app/work/draft.json --mode final
```

Optional contract extension: pass `--extra-fields /app/work/extra.json` if `case.json` requires domain-specific top-level fields beyond standard aliases.

## Deliverables Written to `/app/output/`

- `result.json`: Atomically written JSON containing `case_id`, `status`, all dynamic `output_contract` fields, `sources`, `change_log`, `manual_review_items`, and `uncertainty`.
- `manuscript_updated.md`: Editable manuscript with updated body/caption/appendix citation markers and synchronized reference section.
- `references_formatted.md`: Target-style bibliography (`GB/T 7714-2015` or `APA 7th`) plus isolated uncited entries list.
- `references_clean.bib`: Deduplicated, normalized BibTeX export for downstream tools.
- `dedup_and_audit.json` & `audit_report.md`: Machine- and human-readable audit covering merge rationale, `do_not_merge` guards, renumbering map, unified diff, missing metadata, and claim-reference checks.

## Supported Input Formats & Degradation

- **Bibliography & Manuscript Inputs**: BibTeX (`.bib`), RIS (`.ris`), EndNote/BibJSON (`.json`), plain reference lists, and Markdown / LaTeX / plain-text manuscripts (supporting `[1]`, `[2-4]`, `^[1]^`, `[^1]`, `\cite{k}`, `(Author, 2024)`, and `[@key]`).
- **Degradation Policy**: Missing `/input` files or unreadable inputs exit cleanly in `final` mode with `status: refused` (mapped to the contract's `status` enum); incomplete bibliographies or unresolved citations degrade to `partial` with explicit `actionable_fixes` and `manual_review_items`.

## Verification Checklist & References

Before ending the run, confirm:
- `build --mode final` exited with code `0` (or honestly documented `partial`/`refused` for unrecoverable inputs).
- Zero `dangling_citations`, zero `fabricated_reference` or `erroneous_merge_detected` errors, and no `TODO` strings left in `claim_citation_checks`.
- Detailed draft JSON schema, controlled labels, and exception rules: see `references/schema.md`.
- Minimal end-to-end walkthrough: see `examples/minimal_example/README.md`.
