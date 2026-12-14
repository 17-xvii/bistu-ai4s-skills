---
name: methods-experiments-writing
description: >
  Synthesize reproducible, fully sourced Methods and Experiments sections from scattered scientific artifacts
  (code, configs, CLI scripts, run logs, wet-lab notes, PDFs) with 4-tier provenance tracking, cross-source
  conflict preservation, log-completion auditing, 4 structured tables, and contract-aligned result.json.
  Use when: drafting, completing, auditing, or restructuring a paper's Methods and/or Experiments section from
  raw code/config/log/protocol files, building parameter provenance tables, aligning prose numbers with logs,
  or flagging missing reproducibility items for author confirmation.
  NOT for: writing Introduction/Related Work narratives, polishing prose without changing facts, formatting
  bibliographies, compiling LaTeX errors, or fabricating experimental results not present in input files.
---

# Methods and Experiments Section Writing Skill

Transform scattered experimental artifacts under `/input` into an editable, evidence-anchored Methods and
Experiments manuscript (`methods_and_experiments.md`), four structured CSV/Markdown tables, and a
contract-compliant `/app/output/result.json`.

## Six Hard Red Lines

1. **Read Actual Files Only**: Never invent values from topic labels or conventions; inspect real source files via `prep` and `read`.
2. **Preserve 4-Tier Provenance & Conflicts**: Classify every parameter into `code_default` < `declared_config` < `invocation` < `observed_log`. Never silently flatten cross-source conflicts (e.g., `batch_size` differing across code/YAML/CLI/log); explicitly report all conflicting values and provenance tiers.
3. **Never Fabricate Log Completion**: If logs contain only startup lines (`Starting training...`), truncate mid-run, or abort with errors, NEVER write that training/experiments finished or converged. Record the incomplete log as an audit gap.
4. **Anchor Every Number & Step**: Every reported step, parameter, dataset split, baseline, and command must cite a verified `file:L{line}` (or `#P{para}`) anchor whose text contains the value, or be explicitly marked `not reported`.
5. **Decouple Objective Material Gaps from Completion Status**: Missing facts in source files (e.g., unreported `seed`, hardware, or dataset version) MUST be marked `not reported` and added to `author_confirmation_checklist`, while keeping final delivery status at the contract's completed state (`completed`/`ok`) once all hard checks pass. Reserve `partial` for draft/unresolved audit failures and `refused` for empty/unreadable inputs.
6. **Concrete Failure Modes Only**: Limitations must specify concrete failure scenarios, trigger conditions, and applicability boundaries—never generic boilerplate ("future work will improve performance").

## 900s / 64-Request Four-Phase Execution Plan

| Phase | Budget Target | Action | Exit Artifact |
|---|---|---|---|
| 1. Ingest & Audit | 0–150s (1–4 req) | Locate `$SKILL_DIR`, run `prep`, inspect `ingest_brief.md` (detected conflicts, log status, contract fields) | `/app/work/ingest_brief.md`, `draft.template.json` |
| 2. Targeted Read & Draft | 150–450s (5–22 req) | Use `read` on key lines/sections; copy `draft.template.json` to `/app/work/draft.json` and fill all 6 elements with exact `file:L{n}` anchors | `/app/work/draft.json` |
| 3. Early Draft Build | 450–650s (23–38 req) | Run `build --mode draft` to save an honest partial deliverable early and review `actionable_fixes` | `/app/output/result.json` (draft), `methods_and_experiments.md`, 4 tables |
| 4. Final Audit & Delivery | 650–850s (39–56 req) | Resolve every item in `actionable_fixes`, run `build --mode final`, confirm exit code `0` and zero `hard_errors` | Final `/app/output/result.json`, manuscript, 4 CSV/MD tables |

## Core Commands (2 Primary Commands)

First auto-detect `$SKILL_DIR` (works in Harbor `/skills/weekly-skill` or local workspaces):

```bash
SKILL_DIR="$(for d in /skills/weekly-skill /app/submission .; do [ -f "$d/scripts/studio.py" ] && echo "$d" && break; done)"
```

### Command 1: `prep` (Ingest, 4-Tier Extraction, Conflict & Log Audit)

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep --input-dir /input --work-dir /app/work
```

Outputs `/app/work/ingest_brief.md`, `case_brief.json`, `work_index.json`, and `draft.template.json`.
For long source files, paginate/search without blowing token budgets:

```bash
python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --source <relpath> --start 1 --limit 60
python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --search "batch_size|seed|°C|mL"
```

### Command 2: `build` (Verify Six Elements, Enforce Guardrails, Export Deliverables)

```bash
# Phase 3: early safe checkpoint
python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode draft

# Phase 4: strict final delivery (optional --extra-fields /app/work/extra.json for custom contract fields)
python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode final
```

## Six Mandatory Elements & Deliverables

See `references/schema.md` for exact `draft.json` fields and controlled vocabularies.
Every `build` generates:
- `/app/output/methods_and_experiments.md` — Editable academic manuscript covering all 6 elements (Method Steps, Experimental Setup [Train/Val/Test separated], Parameters & Provenance, Datasets & Splits, Baselines & Controls, Reproducibility & Concrete Limitations) plus Author Confirmation Checklist.
- `/app/output/tables/01_parameters_provenance.{csv,md}` — Parameter values, units, targets, 4-tier provenance, anchors, conflicts.
- `/app/output/tables/02_datasets_splits.{csv,md}` — Dataset names, versions, sizes, preprocessing, splits, randomness, subset roles.
- `/app/output/tables/03_baselines_controls.{csv,md}` — Baselines, versions, same-budget audit, metrics, statistics/repeats.
- `/app/output/tables/04_reproducibility_limitations.{csv,md}` — Reproducibility checklist items and concrete failure-mode limitations.
- `/app/output/result.json` — Atomic JSON dynamically aligned with all `/input/case.json` `output_contract` fields and `case_id`.

## Failure & Degradation Policy

- **Empty / unreadable `/input`**: `prep` records `no_readable_materials`; `build` writes an honest `refused` `result.json` explaining what is missing—never fabricates data.
- **Unresolved hard guardrail errors in `--mode final`**: `build` writes a `partial` `result.json` with exact `actionable_fixes` and exits non-zero (`2`) so the Agent fixes and re-runs before finishing.
- **PDF without text layer / missing PDF tool**: `prep` records `pdf_needs_ocr_or_tool` in `material_gaps` and proceeds honestly with all other readable files.
