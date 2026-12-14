# Draft JSON Schema & Controlled Vocabularies

Edit `/app/work/draft.json` (initialized from `/app/work/draft.template.json`) before running `build`.

## Top-Level Structure

| Field | Type | Required | Purpose |
|---|---|---|---|
| `language` | `"zh" \| "en" \| "bilingual"` | yes | Output manuscript language (follows `task.md` / materials) |
| `title` | `string` | yes | Section heading for the manuscript |
| `summary` | `string` | yes | 2–4 sentence grounded summary (no unverified completion claims) |
| `method_steps` | `array<object>` | yes | Ordered steps: `step_id`, `title`, `input`, `operation`, `output`, `criterion`, `source_ref` |
| `experimental_setup` | `object` | yes | Separated `training`, `validation`, `testing` (or wet-lab stages), plus `hardware`, `software_env`, `random_seed`, `repetitions`, `execution_status`, `source_refs` |
| `parameters` | `array<object>` | yes | `name`, `canonical_key`, `value`, `unit`, `target_object`, `provenance_tier`, `source_ref`, `conflict_values` (list of `{tier, value, source_ref}`), `notes` |
| `conflict_resolutions` | `array<object>` | if conflicts | One entry per `prep` conflict: `conflict_id`, `canonical_key`, `conflicting_entries`, `selected_value`, `rationale`, `needs_author_confirmation` |
| `datasets` | `array<object>` | yes | `name`, `version`, `size`, `preprocessing`, `split_ratio`, `split_method`, `subset_usage`, `source_ref`, `missing_fields` |
| `baselines` | `array<object>` | yes | `name`, `version`, `same_budget`, `budget_notes`, `metrics`, `statistical_method`, `repetitions`, `source_ref` |
| `reproducibility_and_limitations` | `object` | yes | `reproducibility_checklist` (list of `{item, value_or_status, command_or_detail, source_ref}`) and `limitations` (list of `{id, category, failure_scenario, trigger_condition, scope_boundary, evidence_ref}`) |
| `author_confirmation_checklist` | `array<object>` | yes | `id`, `topic`, `question`, `reason`, `blocking_reproduction` (`bool`), `related_refs` |
| `material_gaps` | `array<string>` | yes | Objective gaps in provided materials (missing seed, incomplete log, etc.) |
| `prose_sections` | `object` | optional | Optional polished prose overrides per section key (`method_steps`, `experimental_setup`, `parameters`, `datasets`, `baselines`, `reproducibility_and_limitations`); checked for prose-table numeric alignment and log honesty |
| `change_records` | `array<object>` | optional | Explicit edit/audit records `{section, action, rationale, refs}` |

## Controlled Vocabularies

- **`provenance_tier`** (ordered lowest to highest precedence):
  1. `code_default` — Hardcoded defaults in source code (`argparse`, signatures, constants)
  2. `declared_config` — Config files (`.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, config `.json`)
  3. `invocation` — Launch scripts or CLI flags (`.sh`, `python train.py --lr ...`)
  4. `observed_log` — Runtime logs or lab measurements actually recorded during execution
  5. `experiment_note` — Markdown/text/LaTeX/PDF narrative notes when not matching above
  6. `not_reported` — Absent from all input artifacts (must pair with `author_confirmation_checklist`)
- **`same_budget`**: `yes` | `no` | `unverified` | `not reported`
- **`log_status`** (auto-assigned by `prep`): `completed` | `incomplete_startup_only` | `incomplete_truncated` | `failed_or_aborted` | `unknown`
- **`source_ref` format**: `<rel_path>:L<start>` or `<rel_path>:L<start>-L<end>` or `<rel_path>#P<para>`, multiple joined by `; `, or literal `not reported` / `author_confirmation_needed`.

## Status Decoupling & Degradation Rules

- **`completed` (or contract success enum like `ok`/`success`)**: `--mode final` passed all 7 deterministic checks, even when source files objectively omit items (e.g., `random_seed: "not reported"`) that are explicitly listed in `author_confirmation_checklist`.
- **`partial`**: Used for `--mode draft` checkpoints, OR `--mode final` when any hard guardrail fails (`INVALID_ANCHOR_*`, `VALUE_MISMATCH_AT_ANCHOR`, `UNREPORTED_PARAMETER_CONFLICT`, `LOG_COMPLETION_FABRICATION`, `PROSE_TABLE_MISMATCH`, `BOILERPLATE_LIMITATION`, missing elements).
- **`refused`**: Used when `/input` contains zero readable experimental artifacts (empty, missing, or wholly corrupted).
