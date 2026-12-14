#!/usr/bin/env python3
"""
Comprehensive self-test suite for `05-methods-experiments` Skill.

Verifies:
  1. Positive end-to-end pipeline (`prep` -> `read` -> `build --mode draft` -> `build --mode final`)
     covering 4-tier provenance, ML + wet-lab units (mL/°C/min/g/M/pH), cross-source conflict detection,
     startup-only log audit, 4 CSV/MD tables, and status decoupling (not reported != partial).
  2. Adversarial Guardrail 1: Incomplete startup-only log fabricated as "completed training".
  3. Adversarial Guardrail 2: Silently flattening cross-source parameter conflicts.
  4. Adversarial Guardrail 3: Fabricated value mismatch at anchor + invalid anchor file + boilerplate limitation.
  5. Adversarial Guardrail 4: Prose-to-parameter-table numerical mismatch.
  6. Degradation (empty / corrupted input -> honest `refused`) and dynamic JSON Schema `output_contract` mapping.
  7. Submission package compliance (UTF-8 text only, no binary/symlinks/junk, <=50 files, <=2MB, frontmatter, no secrets).
"""

from __future__ import annotations

import copy
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
EXAMPLE_DIR = SKILL_ROOT / "examples" / "minimal_example"
EXPECTED_GITHUB_URL = "https://github.com/17-xvii/bistu-ai4s-skills/tree/main/05-methods-experiments"


def run_studio(args: List[str]) -> Tuple[int, Dict[str, Any], str]:
    cmd = [sys.executable, str(STUDIO_PY)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    stdout = proc.stdout.strip()
    stderr = proc.stderr.strip()
    parsed: Dict[str, Any] = {}
    if stdout:
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"studio.py did not emit valid JSON:\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}") from exc
    return proc.returncode, parsed, stderr


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_1_positive_pipeline() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="methods_t1_") as tmp:
        tmp_path = Path(tmp)
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "out"

        # 1. prep
        rc, prep_out, err = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        assert_true(rc == 0, f"prep failed (rc={rc}): {err}")
        assert_true(prep_out["has_readable_materials"] is True, "expected readable materials")
        assert_true(prep_out["detected_conflicts"] >= 2, f"expected >=2 conflicts (batch_size & lr), got {prep_out}")
        assert_true(prep_out["log_guardrail_active"] is True, "expected incomplete log guardrail active")

        brief = json.loads((work_dir / "case_brief.json").read_text(encoding="utf-8"))
        # Verify 4-tier provenance presence
        tiers = {p["provenance_tier"] for p in brief["extracted_parameters"]}
        for req_tier in ("code_default", "declared_config", "invocation", "observed_log"):
            assert_true(req_tier in tiers, f"missing provenance tier '{req_tier}' in extracted params: {tiers}")

        # Verify wet-lab units extracted (mL, °C, min, g, M, pH)
        units = {p["unit"] for p in brief["extracted_parameters"] if p.get("unit")}
        for req_unit in ("mL", "°C", "min", "g", "M", "pH"):
            assert_true(req_unit in units, f"missing wet-lab unit '{req_unit}' in extracted units: {units}")

        # Verify batch_size conflict detected across code/config/invocation
        conflict_keys = {c["canonical_key"] for c in brief["detected_conflicts"]}
        assert_true("batch_size" in conflict_keys, f"batch_size conflict missing: {conflict_keys}")
        assert_true("learning_rate" in conflict_keys, f"learning_rate conflict missing: {conflict_keys}")

        # Verify train.log audited as incomplete_startup_only
        log_statuses = {lr["source"]: lr["status"] for lr in brief["log_audit"]["logs"]}
        assert_true(
            log_statuses.get("train.log") == "incomplete_startup_only",
            f"expected train.log=incomplete_startup_only, got {log_statuses}",
        )

        # 2. read (pagination + search)
        rc, rd_page, _ = run_studio(["read", "--work-dir", str(work_dir), "--source", "config.yaml", "--start", "1", "--limit", "5"])
        assert_true(rc == 0 and "L1:" in rd_page.get("content", ""), f"read pagination failed: {rd_page}")
        rc, rd_search, _ = run_studio(["read", "--work-dir", str(work_dir), "--search", "80 °C|batch_size"])
        assert_true(rc == 0 and rd_search.get("hit_count", 0) >= 4, f"read search failed: {rd_search}")

        # 3. build --mode draft (early safe checkpoint)
        rc, draft_out, _ = run_studio([
            "build",
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
            "--draft", str(EXAMPLE_DIR / "sample_draft.json"),
            "--mode", "draft",
        ])
        assert_true(rc == 0, f"draft build failed: {draft_out}")
        assert_true(draft_out["status"] == "partial", f"draft build should emit partial status, got {draft_out}")

        # 4. build --mode final (status decoupling: objective missing seed != partial!)
        rc, final_out, err = run_studio([
            "build",
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
            "--draft", str(EXAMPLE_DIR / "sample_draft.json"),
            "--mode", "final",
        ])
        assert_true(rc == 0, f"final build should pass (rc={rc}): {final_out} | {err}")
        assert_true(final_out["status"] == "completed", f"status decoupling failed: expected completed, got {final_out}")
        assert_true(final_out["hard_error_count"] == 0, f"unexpected hard errors: {final_out}")
        assert_true(final_out["verified_anchor_count"] >= 15, f"too few verified anchors: {final_out}")

        # Verify all deliverables exist and are well-formed
        result_json = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert_true(result_json["case_id"] == "illustrative-example-methods-01", "case_id mismatch")
        assert_true(result_json["status"] == "completed", "result.json status mismatch")
        assert_true(all(result_json["six_elements_coverage"].values()), f"6 elements incomplete: {result_json['six_elements_coverage']}")

        manuscript = (out_dir / "methods_and_experiments.md").read_text(encoding="utf-8")
        assert_true("batch_size" in manuscript and "80" in manuscript and "not reported" in manuscript, "manuscript content missing key facts")

        expected_tables = [
            "01_parameters_provenance",
            "02_datasets_splits",
            "03_baselines_controls",
            "04_reproducibility_limitations",
        ]
        for stem in expected_tables:
            csv_p = out_dir / "tables" / f"{stem}.csv"
            md_p = out_dir / "tables" / f"{stem}.md"
            assert_true(csv_p.is_file() and md_p.is_file(), f"missing table files for {stem}")
            with csv_p.open("r", encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            assert_true(len(rows) >= 2, f"CSV {stem} has no data rows")

        return {
            "extracted_parameters": prep_out["extracted_parameters"],
            "detected_conflicts": prep_out["detected_conflicts"],
            "verified_anchor_count": final_out["verified_anchor_count"],
            "tables_generated": len(expected_tables) * 2,
        }


def test_2_guardrail_fabricated_log_completion() -> None:
    with tempfile.TemporaryDirectory(prefix="methods_t2_") as tmp:
        tmp_path = Path(tmp)
        work_dir, out_dir = tmp_path / "work", tmp_path / "out"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        assert_true(rc == 0, "prep failed")

        bad_draft = json.loads((EXAMPLE_DIR / "sample_draft.json").read_text(encoding="utf-8"))
        bad_draft["summary"] = "The model trained for all 50 epochs and training completed successfully with strong convergence."
        bad_path = work_dir / "bad_log_draft.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(bad_path), "--mode", "final"])
        assert_true(rc == 2, f"expected exit code 2 for fabricated completion claim, got {rc}: {out}")
        assert_true(out["status"] == "partial", f"expected partial status, got {out['status']}")
        fixes = "\n".join(out["actionable_fixes"])
        assert_true("LOG_COMPLETION_FABRICATION" in fixes, f"expected LOG_COMPLETION_FABRICATION, got: {fixes}")


def test_3_guardrail_flattened_conflict() -> None:
    with tempfile.TemporaryDirectory(prefix="methods_t3_") as tmp:
        tmp_path = Path(tmp)
        work_dir, out_dir = tmp_path / "work", tmp_path / "out"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        assert_true(rc == 0, "prep failed")

        bad_draft = json.loads((EXAMPLE_DIR / "sample_draft.json").read_text(encoding="utf-8"))
        # Silently flatten batch_size conflict to single value 128
        for p in bad_draft["parameters"]:
            if p["canonical_key"] == "batch_size":
                p["conflict_values"] = []
                p["notes"] = "Single effective batch size."
        bad_draft["conflict_resolutions"] = [
            c for c in bad_draft["conflict_resolutions"] if c["canonical_key"] != "batch_size"
        ]
        bad_path = work_dir / "bad_conflict_draft.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(bad_path), "--mode", "final"])
        assert_true(rc == 2, f"expected exit code 2 for flattened conflict, got {rc}: {out}")
        fixes = "\n".join(out["actionable_fixes"])
        assert_true("UNREPORTED_PARAMETER_CONFLICT" in fixes, f"expected UNREPORTED_PARAMETER_CONFLICT, got: {fixes}")


def test_4_guardrail_anchors_values_and_boilerplate() -> None:
    with tempfile.TemporaryDirectory(prefix="methods_t4_") as tmp:
        tmp_path = Path(tmp)
        work_dir, out_dir = tmp_path / "work", tmp_path / "out"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        assert_true(rc == 0, "prep failed")

        bad_draft = json.loads((EXAMPLE_DIR / "sample_draft.json").read_text(encoding="utf-8"))
        # 1) Fabricated value at valid anchor (config.yaml:L12 has 0.01, not 0.25)
        for p in bad_draft["parameters"]:
            if p["canonical_key"] == "weight_decay":
                p["value"] = "0.25"
        # 2) Non-existent file anchor
        bad_draft["method_steps"][0]["source_ref"] = "nonexistent_notes.md:L99"
        # 3) Boilerplate limitation with empty trigger
        bad_draft["reproducibility_and_limitations"]["limitations"] = [
            {
                "id": "LIM-BAD",
                "category": "general",
                "failure_scenario": "Future work will improve performance on more datasets.",
                "trigger_condition": "",
                "scope_boundary": "general",
                "evidence_ref": "not reported",
            }
        ]
        bad_path = work_dir / "bad_anchor_draft.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(bad_path), "--mode", "final"])
        assert_true(rc == 2, f"expected exit code 2, got {rc}: {out}")
        fixes = "\n".join(out["actionable_fixes"])
        assert_true("VALUE_MISMATCH_AT_ANCHOR" in fixes, f"missing VALUE_MISMATCH_AT_ANCHOR: {fixes}")
        assert_true("INVALID_ANCHOR_FILE" in fixes, f"missing INVALID_ANCHOR_FILE: {fixes}")
        assert_true("BOILERPLATE_LIMITATION" in fixes, f"missing BOILERPLATE_LIMITATION: {fixes}")


def test_5_guardrail_prose_table_mismatch() -> None:
    with tempfile.TemporaryDirectory(prefix="methods_t5_") as tmp:
        tmp_path = Path(tmp)
        work_dir, out_dir = tmp_path / "work", tmp_path / "out"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        assert_true(rc == 0, "prep failed")

        bad_draft = json.loads((EXAMPLE_DIR / "sample_draft.json").read_text(encoding="utf-8"))
        bad_draft["prose_sections"]["parameters"] = "We trained the network with a learning rate of 1e-2 and batch size of 128."
        bad_path = work_dir / "bad_prose_draft.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(bad_path), "--mode", "final"])
        assert_true(rc == 2, f"expected exit code 2 for prose-table mismatch, got {rc}: {out}")
        fixes = "\n".join(out["actionable_fixes"])
        assert_true("PROSE_TABLE_MISMATCH" in fixes, f"missing PROSE_TABLE_MISMATCH: {fixes}")


def test_6_degradation_and_dynamic_contract() -> None:
    # 6a: Empty / corrupted input -> honest `refused`
    with tempfile.TemporaryDirectory(prefix="methods_t6a_") as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text("{corrupted json", encoding="utf-8")

        rc, prep_out, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert_true(rc == 0 and prep_out["has_readable_materials"] is False, f"expected graceful empty prep: {prep_out}")

        rc, build_out, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "final"])
        assert_true(rc == 0, f"refused degradation should exit 0 cleanly, got {rc}: {build_out}")
        assert_true(build_out["status"] == "refused", f"expected refused status, got {build_out}")
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert_true(res["status"] == "refused", "result.json refused status mismatch")

    # 6b: Dynamic JSON Schema output_contract with custom field names & status enum
    with tempfile.TemporaryDirectory(prefix="methods_t6b_") as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        shutil.copytree(EXAMPLE_DIR / "input", in_dir)
        custom_case = {
            "case_id": "custom-schema-case-99",
            "output_contract": {
                "type": "object",
                "required": [
                    "case_id",
                    "delivery_status",
                    "methods_markdown",
                    "parameter_provenance",
                    "open_author_questions",
                    "tables_bundle",
                    "custom_reviewer_tag",
                ],
                "properties": {
                    "case_id": {"type": "string"},
                    "delivery_status": {"type": "string", "enum": ["ok", "degraded", "blocked"]},
                    "methods_markdown": {"type": "string"},
                    "parameter_provenance": {"type": "array"},
                    "open_author_questions": {"type": "array"},
                    "tables_bundle": {"type": "object"},
                    "custom_reviewer_tag": {"type": "string"},
                },
            },
        }
        (in_dir / "case.json").write_text(json.dumps(custom_case, ensure_ascii=False, indent=2), encoding="utf-8")
        extra_path = tmp_path / "extra.json"
        extra_path.write_text(json.dumps({"custom_reviewer_tag": "harbor-v1-verified"}), encoding="utf-8")

        rc, _, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert_true(rc == 0, "custom contract prep failed")
        rc, out, _ = run_studio([
            "build",
            "--work-dir", str(work_dir),
            "--out-dir", str(out_dir),
            "--draft", str(EXAMPLE_DIR / "sample_draft.json"),
            "--extra-fields", str(extra_path),
            "--mode", "final",
        ])
        assert_true(rc == 0, f"custom contract final build failed: {out}")
        assert_true(out["status"] == "ok", f"expected mapped enum status 'ok', got {out['status']}")
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert_true(res["case_id"] == "custom-schema-case-99", "custom case_id mismatch")
        assert_true(res["delivery_status"] == "ok", f"delivery_status mismatch: {res.get('delivery_status')}")
        assert_true(isinstance(res["methods_markdown"], str) and len(res["methods_markdown"]) > 200, "methods_markdown missing")
        assert_true(isinstance(res["parameter_provenance"], list) and len(res["parameter_provenance"]) >= 10, "parameter_provenance missing")
        assert_true(isinstance(res["open_author_questions"], list) and len(res["open_author_questions"]) >= 1, "open_author_questions missing")
        assert_true(isinstance(res["tables_bundle"], dict) and len(res["tables_bundle"]) == 4, "tables_bundle missing")
        assert_true(res["custom_reviewer_tag"] == "harbor-v1-verified", "extra_fields merge failed")


def test_7_package_compliance() -> Dict[str, Any]:
    files: List[Path] = []
    total_bytes = 0
    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|BEGIN\s+PRIVATE\s+KEY)")

    for root, dirs, fnames in os.walk(SKILL_ROOT):
        assert_true("__pycache__" not in dirs, f"__pycache__ junk directory found in {root}")
        for d in dirs:
            p = Path(root) / d
            assert_true(not p.is_symlink(), f"symlink directory prohibited: {p}")
        for fn in fnames:
            p = Path(root) / fn
            assert_true(not p.is_symlink(), f"symlink file prohibited: {p}")
            assert_true(not fn.endswith((".pyc", ".pyo", ".tmp")), f"temporary/binary file prohibited: {p}")
            raw = p.read_bytes()
            assert_true(b"\x00" not in raw, f"binary NUL byte detected in {p}")
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AssertionError(f"Non-UTF-8 file detected: {p}") from exc
            assert_true(len(raw) <= 500 * 1024, f"File exceeds 500KB limit: {p} ({len(raw)} bytes)")
            assert_true(not secret_re.search(text), f"Potential secret/credential leaked in {p}")
            files.append(p)
            total_bytes += len(raw)

    assert_true(len(files) <= 50, f"Package exceeds 50 files: {len(files)}")
    assert_true(total_bytes <= 2 * 1024 * 1024, f"Package exceeds 2MB: {total_bytes} bytes")

    # Verify SKILL.md frontmatter
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_md.splitlines()
    assert_true(skill_lines[0].strip() == "---", "SKILL.md missing opening YAML frontmatter ---")
    assert_true("---" in skill_lines[1:20], "SKILL.md missing closing YAML frontmatter ---")
    assert_true("name:" in skill_md and "description:" in skill_md, "SKILL.md frontmatter missing name/description")
    assert_true("Use when:" in skill_md and "NOT for:" in skill_md, "SKILL.md description missing Use when:/NOT for:")
    assert_true(80 <= len(skill_lines) <= 135, f"SKILL.md line count out of concise target range: {len(skill_lines)}")

    # Verify GITHUB_URL.txt
    gh_path = SKILL_ROOT / "GITHUB_URL.txt"
    assert_true(gh_path.is_file(), "GITHUB_URL.txt missing")
    gh_lines = [ln.strip() for ln in gh_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert_true(len(gh_lines) >= 2, f"GITHUB_URL.txt must have 2 lines, got {gh_lines}")
    assert_true(gh_lines[0] == EXPECTED_GITHUB_URL, f"GITHUB_URL.txt line 1 mismatch: {gh_lines[0]}")
    assert_true(gh_lines[1] == "SKILL.md", f"GITHUB_URL.txt line 2 mismatch: {gh_lines[1]}")

    # Verify SUBMISSION.md exists
    assert_true((SKILL_ROOT / "SUBMISSION.md").is_file(), "SUBMISSION.md missing")

    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "skill_md_lines": len(skill_lines),
    }


def main() -> int:
    # Ensure Python does not leave __pycache__ inside SKILL_ROOT during self_test
    sys.dont_write_bytecode = True

    t1 = test_1_positive_pipeline()
    print(f"[PASS] Test 1: Positive pipeline (params={t1['extracted_parameters']}, conflicts={t1['detected_conflicts']}, anchors={t1['verified_anchor_count']}, table_files={t1['tables_generated']})")

    test_2_guardrail_fabricated_log_completion()
    print("[PASS] Test 2: Adversarial guardrail — incomplete startup-only log fabrication blocked")

    test_3_guardrail_flattened_conflict()
    print("[PASS] Test 3: Adversarial guardrail — silently flattened cross-source conflict blocked")

    test_4_guardrail_anchors_values_and_boilerplate()
    print("[PASS] Test 4: Adversarial guardrail — fabricated anchor value, invalid file anchor & boilerplate limitation blocked")

    test_5_guardrail_prose_table_mismatch()
    print("[PASS] Test 5: Adversarial guardrail — prose-to-parameter-table numeric mismatch blocked")

    test_6_degradation_and_dynamic_contract()
    print("[PASS] Test 6: Empty/corrupt degradation -> refused & dynamic JSON Schema output_contract mapping")

    t7 = test_7_package_compliance()
    print(f"[PASS] Test 7: Submission compliance (files={t7['file_count']}/50, bytes={t7['total_bytes']}/2097152, SKILL.md={t7['skill_md_lines']} lines)")

    print("ALL 7 SELF-TESTS PASSED (100% GREEN).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
