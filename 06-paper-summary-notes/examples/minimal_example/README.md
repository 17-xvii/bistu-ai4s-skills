# Minimal Calling Example — `[ILLUSTRATIVE EXAMPLE ONLY]`

> **[ILLUSTRATIVE EXAMPLE ONLY]** This folder contains a synthetic micro-paper and sample draft solely to demonstrate the `prep -> build` interface and deterministic verification flow. It is **not** an official evaluation case or formal test output.

## Files

- `input/case.json`: Minimal `case_id` and `output_contract` definition.
- `input/task.md`: Minimal reading/note-taking prompt.
- `input/sample_paper.md`: Synthetic Markdown paper with native sections, preconditions, abbreviations (`SA-GNN`, `MAE`), scientific Unicode symbols (`−`, `×`, `≤`), figure/supplementary references (without image attachments), and administrative back-matter (`Acknowledgments & Funding`).
- `sample_draft.json`: Example filled draft conforming to `references/schema.md`.

## Run Locally

```bash
python3 scripts/studio.py prep \
  --input-dir examples/minimal_example/input \
  --work-dir /tmp/r10_demo_work

python3 scripts/studio.py build \
  --work-dir /tmp/r10_demo_work \
  --out-dir /tmp/r10_demo_out \
  --draft examples/minimal_example/sample_draft.json \
  --mode final
```

Inspect `/tmp/r10_demo_out/result.json`, `structured_notes.md`, `paper_card.json`, and `knowledge_items.json`.
