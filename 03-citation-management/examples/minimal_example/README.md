# Minimal Illustrative Example `[ILLUSTRATIVE EXAMPLE ONLY]`

> **[ILLUSTRATIVE EXAMPLE ONLY]** This synthetic minimal case demonstrates the input structure, CLI invocation, and draft schema of `citation-management`. It is **NOT** a formal benchmark case or official test output.

## What This Example Demonstrates

1. **Multi-format ingestion**: Combines `input/library.bib` (BibTeX), `input/library_extra.ris` (RIS), and `input/manuscript.md` (mixed `\cite{}`, author-year, and numeric markers across body + figure caption).
2. **Explainable deduplication & anti-false-merge**:
   - Auto-merges the arXiv preprint (`chen2023preprint`) with its published journal record in `library_extra.ris` (`DOI: 10.1000/jmi.2024.001`).
   - Protects two distinct papers by the same first author (`Zhang Wei`, 2022 vs. 2024) via `do_not_merge`.
3. **Placement, sequential renumbering & formatting**:
   - Moves/inserts a missing citation on an empirical claim, resolves all mixed markers, renumbers `1..4` by first appearance (including the figure caption), excludes the uncited entry (`wang2020unused`), and formats to `GB/T 7714-2015`.
4. **Verification**: Flags missing DOI/pages in `li2021dft` without fabricating metadata, and validates every `claim_citation_checks` entry.

## Run Locally (Example Commands)

```bash
python3 ../../scripts/studio.py prep \
  --input-dir ./input \
  --work-dir /tmp/cit_demo_work

python3 ../../scripts/studio.py build \
  --work-dir /tmp/cit_demo_work \
  --out-dir /tmp/cit_demo_out \
  --draft ./draft_example.json \
  --mode final
```

Inspect `/tmp/cit_demo_out/result.json`, `manuscript_updated.md`, `references_formatted.md`, `dedup_and_audit.json`, and `audit_report.md`.
