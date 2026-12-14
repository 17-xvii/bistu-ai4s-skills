# Minimal Example (`[ILLUSTRATIVE EXAMPLE ONLY]`)

> **[ILLUSTRATIVE EXAMPLE ONLY]** This synthetic minimal example demonstrates the interface, 4-tier provenance extraction, cross-source conflict handling, incomplete-log guardrail, wet-lab unit extraction, and output artifacts. It is **not** an official evaluation case or pre-generated test answer.

## Synthetic Scenario

The `input/` directory mimics scattered experimental artifacts combining a computational model and wet-lab catalyst sample preparation:
- `train.py` (`code_default`): defaults `batch_size=32`, `lr=1e-3`, `epochs=50`.
- `config.yaml` (`declared_config`): sets `batch_size: 64`, `lr: 3e-4`, `epochs: 50`, `dataset: SynthCat-v1.2`.
- `run.sh` (`invocation`): passes `--batch_size 128 --lr 3e-4`.
- `train.log` (`observed_log`): records `Starting training...` and `Effective batch_size=128, lr=3e-4`, but **no completion lines**.
- `wetlab_protocol.md` (`experiment_note`): records catalyst preparation (`2.5 g`, `50 mL`, `0.5 M`, `80 °C`, `30 min`, `pH 7.2`) and baseline comparison; `random_seed` and GPU hardware are intentionally absent (`not reported`).

## How to Run Locally

```bash
python3 ../../scripts/studio.py prep --input-dir ./input --work-dir /tmp/methods_demo/work
python3 ../../scripts/studio.py build --work-dir /tmp/methods_demo/work --out-dir /tmp/methods_demo/out --draft ./sample_draft.json --mode draft
python3 ../../scripts/studio.py build --work-dir /tmp/methods_demo/work --out-dir /tmp/methods_demo/out --draft ./sample_draft.json --mode final
```

Expected final deliverables in `/tmp/methods_demo/out/`:
- `methods_and_experiments.md`
- `tables/01_parameters_provenance.{csv,md}`
- `tables/02_datasets_splits.{csv,md}`
- `tables/03_baselines_controls.{csv,md}`
- `tables/04_reproducibility_limitations.{csv,md}`
- `result.json` (`status: "completed"` because all hard gates pass and objective gaps are honestly routed to `author_confirmation_checklist`).
