# Minimal Runnable Example `[ILLUSTRATIVE EXAMPLE ONLY]`

> **Notice**: All files in this directory are synthetic `[ILLUSTRATIVE EXAMPLE ONLY]` materials created solely to illustrate the input/output contract and CLI workflow. They do **not** represent official benchmark cases or pre-computed answers.

## Files

- `input/case.json`: Minimal synthetic journal-paper excerpt containing grammatical errors, Chinglish phrasing, terminology drift (`Graph-Neural-Net`, `fine tuning`), abbreviation ordering, locked numbers/units (`300 K`, `14.8%`, `12.5 ± 0.4 ms`, `p < 0.01`, `1,250`), inline LaTeX (`$R^2 = 0.94$`, `\cite{wang2023}`), numeric citations (`[1, 2]`), cross-references (`Fig. 2`, `Table 1`), hedging (`may suggest`), correlation (`associated with`), and negation (`does not`).
- `draft_example.json`: Illustrative sentence-level polished draft demonstrating minimal surgical edits with verified spans, controlled `edit_type`, and clear academic rationales.

## How to Run Locally

```bash
# 1. Prepare work index, invariant anchors, and draft template
python3 scripts/studio.py prep \
  --input-dir examples/minimal_example/input \
  --work-dir /tmp/polish_demo_work

# 2. Optional: inspect sentences and locked anchors in paginated view
python3 scripts/studio.py read \
  --work-dir /tmp/polish_demo_work \
  --start 0 --limit 20 --only-risks

# 3. Build early draft & run deterministic audit
python3 scripts/studio.py build \
  --work-dir /tmp/polish_demo_work \
  --out-dir /tmp/polish_demo_out \
  --draft examples/minimal_example/draft_example.json \
  --mode draft

# 4. Build final verified deliverables (expects 0 errors -> status: "completed")
python3 scripts/studio.py build \
  --work-dir /tmp/polish_demo_work \
  --out-dir /tmp/polish_demo_out \
  --draft examples/minimal_example/draft_example.json \
  --mode final
```

## Expected Illustrative Outputs

- `/tmp/polish_demo_out/result.json`: `status == "completed"`, `error_count == 0`, `invariant_conservation_pass == true`, `hedging_preservation_pass == true`, `terminology_consistency_pass == true`, `abbreviation_audit_pass == true`.
- `/tmp/polish_demo_out/polished_manuscript.md`: Clean publication-ready text with no diff artifacts.
- `/tmp/polish_demo_out/change_log.md`: Sentence-by-sentence original/polished comparison, inline diff, controlled edit tags, and rationales.
- `/tmp/polish_demo_out/terminology_table.md`: Full-text terminology and abbreviation audit table.
