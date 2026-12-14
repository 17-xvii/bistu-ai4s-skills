#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comprehensive self-test suite for `02-academic-polishing` Skill.
Verifies:
  1. End-to-end positive pipeline (`prep -> read -> build --mode draft -> build --mode final`)
  2. Adversarial negative guardrails:
     - Neg 1: Number/unit, formula/LaTeX, citation, and cross-reference drift blocking
     - Neg 2: Hedging strengthening, correlation->causation upgrade, negation flip, silent weakening,
              plus non-false-positive check for legitimate hype-word tone polishing
     - Neg 3: Unlogged edit, phantom edit, over-rewrite, terminology violation, and abbr-before-def
  3. Graceful degradation (empty/non-editing input -> refused/enum-mapped) & dynamic output_contract mapping
     + bilingual glossary conflict detection
  4. Harbor package compliance (pure UTF-8 text, no binaries, no symlinks, <=50 files, <=2MB, SKILL.md lint)
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Set

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
EXAMPLE_INPUT = SKILL_ROOT / "examples" / "minimal_example" / "input"
EXAMPLE_DRAFT = SKILL_ROOT / "examples" / "minimal_example" / "draft_example.json"


def run_studio(args: List[str]) -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(STUDIO_PY)] + args
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")


def _extract_error_codes(work_dir: Path) -> Set[str]:
    report = json.loads((work_dir / "audit_report.json").read_text(encoding="utf-8"))
    return {f["code"] for f in report.get("actionable_fixes", []) if f.get("severity") == "error"}


def test_1_positive_end_to_end() -> None:
    print("[TEST 1] Positive end-to-end: prep -> read -> build draft -> build final")
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        work = tdir / "work"
        out = tdir / "output"

        # 1a. prep
        r_prep = run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work)])
        assert r_prep.returncode == 0, f"prep failed: {r_prep.stderr}\n{r_prep.stdout}"
        for fname in ("case_brief.json", "work_index.json", "draft.template.json", "ingest_brief.md"):
            assert (work / fname).is_file(), f"Missing prep output: {fname}"

        brief = json.loads((work / "case_brief.json").read_text(encoding="utf-8"))
        widx = json.loads((work / "work_index.json").read_text(encoding="utf-8"))
        assert brief["case_id"] == "example-academic-polishing-001"
        assert len(widx["sentences"]) == 6, f"Expected 6 sentences, got {len(widx['sentences'])}"

        # 检查锁定实体提取精准性
        s_map = {s["sid"]: s for s in widx["sentences"]}
        assert "num:1" in s_map["p2-s1"]["locked_invariants"]["citations"]
        assert "num:2" in s_map["p2-s1"]["locked_invariants"]["citations"]
        assert "cite:wang2023" in s_map["p2-s2"]["locked_invariants"]["citations"]
        assert any("300 K" in x for x in s_map["p2-s2"]["locked_invariants"]["numbers_and_units"])
        assert "fig:2" in s_map["p4-s1"]["locked_invariants"]["cross_refs"]
        assert "table:1" in s_map["p4-s1"]["locked_invariants"]["cross_refs"]
        assert any("$R^2 = 0.94$" in x for x in s_map["p4-s1"]["locked_invariants"]["formulas_and_latex"])
        assert s_map["p4-s2"]["hedging_profile"]["level"] == "hedged"
        assert s_map["p4-s2"]["hedging_profile"]["negation_count"] == 1

        # 1b. read
        r_read = run_studio(["read", "--work-dir", str(work), "--start", "0", "--limit", "10", "--only-risks"])
        assert r_read.returncode == 0, f"read failed: {r_read.stderr}"
        assert "[p4-s2]" in r_read.stdout and "HEDGE=hedged" in r_read.stdout

        # 1c. build --mode draft
        r_draft = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(EXAMPLE_DRAFT), "--mode", "draft",
        ])
        assert r_draft.returncode == 0, f"build draft failed: {r_draft.stderr}\n{r_draft.stdout}"
        res_draft = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res_draft["status"] == "partial", f"Draft mode must be partial, got {res_draft['status']}"

        # 1d. build --mode final
        r_final = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(EXAMPLE_DRAFT), "--mode", "final",
        ])
        assert r_final.returncode == 0, f"build final failed: {r_final.stderr}\n{r_final.stdout}"
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "completed", f"Expected completed, got {res['status']}"
        assert res["audit_summary"]["error_count"] == 0
        assert res["audit_summary"]["invariant_conservation_pass"] is True
        assert res["audit_summary"]["hedging_preservation_pass"] is True
        assert res["audit_summary"]["terminology_consistency_pass"] is True
        assert res["audit_summary"]["abbreviation_audit_pass"] is True
        assert len(res["change_log"]) == 8

        manuscript_md = (out / "polished_manuscript.md").read_text(encoding="utf-8")
        changelog_md = (out / "change_log.md").read_text(encoding="utf-8")
        term_md = (out / "terminology_table.md").read_text(encoding="utf-8")
        assert "[-" not in manuscript_md and "{+" not in manuscript_md, "Diff markers leaked into polished_manuscript.md"
        assert "14.8%" in manuscript_md and "$R^2 = 0.94$" in manuscript_md and "\\cite{wang2023}" in manuscript_md
        assert "p2-s1" in changelog_md and "Inline Diff" in changelog_md
        assert "graph neural network (GNN)" in term_md
    print("  PASS")


def test_2_adversarial_invariant_drift() -> None:
    print("[TEST 2] Adversarial negative 1: number/unit, formula, citation & cross-ref drift blocking")
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        work = tdir / "work"
        out = tdir / "output"
        assert run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work)]).returncode == 0

        bad_draft = json.loads(EXAMPLE_DRAFT.read_text(encoding="utf-8"))
        # 故意篡改引用 [1, 2] -> [1], 改数值 14.8% -> 15%, 改单位 ms -> s, 改公式 0.94 -> 0.95, 改 Fig. 2 -> Fig. 3
        for s in bad_draft["sentences"]:
            if s["sid"] == "p2-s1":
                s["polished"] = s["polished"].replace("[1, 2]", "[1]")
            elif s["sid"] == "p4-s1":
                s["polished"] = (
                    "As shown in Fig. 3 and Table 1, our GNN achieves a 15% error reduction "
                    "with a latency of 12.5 ± 0.4 s ($R^2 = 0.95$, p < 0.01)."
                )
        bad_path = work / "bad_inv.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        r = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(bad_path), "--mode", "final"])
        assert r.returncode == 2, f"Expected exit code 2 on invariant drift, got {r.returncode}"
        codes = _extract_error_codes(work)
        for expected in ("NUM_UNIT_DRIFT", "FORMULA_LATEX_DRIFT", "CITATION_DRIFT", "CROSSREF_DRIFT"):
            assert expected in codes, f"Missing expected guardrail error {expected}; got {codes}"
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "partial", "Final build with errors must downgrade to partial"
        assert res["audit_summary"]["invariant_conservation_pass"] is False
    print("  PASS")


def test_3_adversarial_hedging_causation_negation() -> None:
    print("[TEST 3] Adversarial negative 2: hedging drift, correlation->causation, negation flip & hype-tone allowlist")
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        inp = tdir / "input"
        work = tdir / "work"
        out = tdir / "output"
        inp.mkdir()

        case_obj = {
            "case_id": "neg-hedging-002",
            "target_genre": "journal_paper",
            "manuscript": (
                "These preliminary findings may suggest that feature A is associated with lower error, "
                "although the model does not work on noisy inputs.\n\n"
                "Our experiments confirmed a 20% speedup on GPU clusters.\n\n"
                "This method provides a revolutionary improvement in convergence speed."
            ),
        }
        (inp / "case.json").write_text(json.dumps(case_obj, ensure_ascii=False), encoding="utf-8")
        assert run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)]).returncode == 0

        # 构造坏润色：
        # p1-s1: may suggest -> proves, associated with -> directly causes, does not work -> works
        # p2-s1: confirmed -> may suggest (强结论被静默削弱)
        # p3-s1: revolutionary -> substantial (合规去宣传化 edit_type="tone"，不应报错!)
        tpl = json.loads((work / "draft.template.json").read_text(encoding="utf-8"))
        for s in tpl["sentences"]:
            if s["sid"] == "p1-s1":
                s["polished"] = (
                    "These preliminary findings prove that feature A directly causes lower error, "
                    "although the model works on noisy inputs."
                )
                s["edits"] = [
                    {"original_span": "may suggest", "revised_span": "prove", "edit_type": "clarity", "reason": "Made statement punchier and stronger."},
                    {"original_span": "is associated with", "revised_span": "directly causes", "edit_type": "clarity", "reason": "Simplified verb phrase."},
                    {"original_span": "does not work", "revised_span": "works", "edit_type": "conciseness", "reason": "Shortened verbal construction."},
                ]
            elif s["sid"] == "p2-s1":
                s["polished"] = "Our experiments may suggest a 20% speedup on GPU clusters."
                s["edits"] = [
                    {"original_span": "confirmed", "revised_span": "may suggest", "edit_type": "clarity", "reason": "Softened wording arbitrarily."}
                ]
            elif s["sid"] == "p3-s1":
                s["polished"] = "This method provides a substantial improvement in convergence speed."
                s["edits"] = [
                    {"original_span": "revolutionary", "revised_span": "substantial", "edit_type": "tone", "reason": "Replace promotional hype adjective with objective academic wording."}
                ]
        bad_path = work / "bad_hedge.json"
        bad_path.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")

        r = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(bad_path), "--mode", "final"])
        assert r.returncode == 2, f"Expected exit code 2, got {r.returncode}"
        report = json.loads((work / "audit_report.json").read_text(encoding="utf-8"))
        codes = {f["code"] for f in report["actionable_fixes"] if f["severity"] == "error"}
        for expected in ("HEDGING_STRENGTHENED", "CORRELATION_TO_CAUSATION", "NEGATION_DRIFT", "HEDGING_WEAKENED"):
            assert expected in codes, f"Missing expected hedging/logic error {expected}; got {codes}"
        # 确认 p3-s1 合规去宣传化未被误报任何错误
        p3_errors = [f for f in report["actionable_fixes"] if f["sid"] == "p3-s1" and f["severity"] == "error"]
        assert not p3_errors, f"Legitimate hype-word tone fix in p3-s1 should not trigger errors: {p3_errors}"
    print("  PASS")


def test_4_adversarial_edits_terminology_abbr() -> None:
    print("[TEST 4] Adversarial negative 3: unlogged/phantom edit, over-rewrite, terminology & abbr order blocking")
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        work = tdir / "work"
        out = tdir / "output"
        assert run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work)]).returncode == 0

        bad = json.loads(EXAMPLE_DRAFT.read_text(encoding="utf-8"))
        for s in bad["sentences"]:
            if s["sid"] == "p2-s1":
                # 1) 保留禁用变体 Graph-Neural-Net 且先裸用 GNN，同时清空 edits 触发 UNLOGGED_EDIT
                s["polished"] = (
                    "In materials informatics, numerous Graph-Neural-Net and GNN models "
                    "have been proposed to predict thermal conductivity [1, 2]."
                )
                s["edits"] = []
            elif s["sid"] == "p2-s2":
                # 2) 在更晚的句子才定义 full name (GNN) -> 触发 ABBR_USED_BEFORE_DEFINITION
                s["polished"] = (
                    "In this work, we investigate a physics-informed graph neural network (GNN) "
                    "trained at 300 K with fine-tuning across 1,250 crystal structures \\cite{wang2023}."
                )
                # 3) 插入幽灵 edit（原文不存在该片段）
                s["edits"] = [
                    {
                        "original_span": "nonexistent phantom phrase",
                        "revised_span": "investigate",
                        "edit_type": "conciseness",
                        "reason": "Simulated phantom edit record.",
                    }
                ]
            elif s["sid"] == "p4-s2":
                # 4) 整句推倒重写（高 token_edit_ratio 且未标 chinglish/syntax）-> 触发 OVER_REWRITE
                s["polished"] = (
                    "Initial experimental trials may suggest markedly divergent behavior across multiple "
                    "independent benchmarks while operational stability does not persist reliably within "
                    "non-crystalline molecular systems."
                )
                s["edits"] = [
                    {
                        "original_span": "These preliminary findings",
                        "revised_span": "Initial experimental trials",
                        "edit_type": "collocation",
                        "reason": "Rewrote entire sentence freely without minimal-edit restraint.",
                    }
                ]
        bad_path = work / "bad_edit.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")

        r = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(bad_path), "--mode", "final"])
        assert r.returncode == 2, f"Expected exit code 2, got {r.returncode}"
        codes = _extract_error_codes(work)
        for expected in ("UNLOGGED_EDIT", "PHANTOM_EDIT", "OVER_REWRITE", "TERMINOLOGY_INCONSISTENCY", "ABBR_USED_BEFORE_DEFINITION"):
            assert expected in codes, f"Missing expected error {expected}; got {codes}"
    print("  PASS")


def test_5_degradation_and_dynamic_contract() -> None:
    print("[TEST 5] Graceful degradation (empty/refused) + glossary conflict + dynamic output_contract mapping")
    # 5A: 空底稿 + 自定义 status_enum 与必填字段
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        inp = tdir / "input_empty"
        work = tdir / "work_empty"
        out = tdir / "out_empty"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({
            "case_id": "empty-contract-001",
            "manuscript": "   ",
            "output_contract": {
                "schema": {
                    "type": "object",
                    "required": ["case_id", "status", "edited_text", "revision_log", "custom_flag"],
                    "properties": {
                        "status": {"type": "string", "enum": ["ok", "incomplete", "declined", "error"]},
                        "edited_text": {"type": "string"},
                        "revision_log": {"type": "array"},
                        "custom_flag": {"type": "boolean"},
                    },
                }
            },
        }, ensure_ascii=False), encoding="utf-8")

        assert run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)]).returncode == 0
        r_b = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--mode", "final"])
        assert r_b.returncode == 0, f"Refused build should exit 0 gracefully: {r_b.stderr}"
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "declined", f"Expected enum-mapped 'declined', got {res['status']}"
        for f in ("case_id", "status", "edited_text", "revision_log", "custom_flag"):
            assert f in res, f"Missing dynamically mapped required field: {f}"
        assert res["custom_flag"] is False

    # 5B: 中英双语 + 术语表冲突检测 + extra-fields 透传 + status_enum 映射为 "ok"
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        inp = tdir / "input_bilingual"
        work = tdir / "work_bilingual"
        out = tdir / "out_bilingual"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({
            "case_id": "bilingual-conflict-002",
            "glossary": [
                {"concept": "注意力机制", "preferred": "attention mechanism"},
                {"concept": "注意力机制", "preferred": "self-attention module"},
            ],
            "manuscript": "实验结果表明，该方法在准确率上提升了 3.5%，可能提示注意力机制具有一定鲁棒性（见图1）。",
            "output_contract": {
                "required_fields": ["case_id", "status", "polished_manuscript", "reviewer_note"],
                "status_enum": ["ok", "partial", "refused"],
            },
        }, ensure_ascii=False), encoding="utf-8")

        assert run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)]).returncode == 0
        brief = json.loads((work / "case_brief.json").read_text(encoding="utf-8"))
        assert len(brief["glossary_conflicts"]) == 1, "Failed to detect input glossary conflict"
        assert "genre_unspecified" in brief["anomalies"], "Failed to flag unspecified target genre"

        tpl = json.loads((work / "draft.template.json").read_text(encoding="utf-8"))
        # 最小润色一处中文表达并完整登记
        tpl["sentences"][0]["polished"] = "实验结果表明，该方法将准确率提升了 3.5%，可能提示注意力机制具有一定鲁棒性（见图1）。"
        tpl["sentences"][0]["edits"] = [{
            "original_span": "在准确率上提升了",
            "revised_span": "将准确率提升了",
            "edit_type": "conciseness",
            "reason": "改用更紧凑地道的中文学术动宾结构，保持数值与限定词不变。",
        }]
        draft_p = work / "draft.json"
        draft_p.write_text(json.dumps(tpl, ensure_ascii=False, indent=2), encoding="utf-8")

        ef_p = work / "extra.json"
        ef_p.write_text(json.dumps({"reviewer_note": "Confirmed conservative journal tone."}), encoding="utf-8")

        r_fin = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(draft_p), "--extra-fields", str(ef_p), "--mode", "final",
        ])
        assert r_fin.returncode == 0, f"Bilingual build failed: {r_fin.stdout}\n{r_fin.stderr}"
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert res["status"] == "ok", f"Expected enum-mapped 'ok', got {res['status']}"
        assert res["reviewer_note"] == "Confirmed conservative journal tone."
        assert "3.5%" in res["polished_manuscript"]
        assert any(m.get("category") == "terminology_conflict" for m in res["manual_review_items"])
    print("  PASS")


def test_6_package_compliance() -> None:
    print("[TEST 6] Harbor package compliance (UTF-8, no binaries/symlinks, <=50 files, <=2MB, SKILL.md lint)")
    all_files: List[Path] = []
    total_bytes = 0
    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})")

    for root, dirs, files in os.walk(SKILL_ROOT):
        assert "__pycache__" not in dirs, f"Found forbidden __pycache__ in {root}"
        for d in dirs:
            dp = Path(root) / d
            assert not dp.is_symlink(), f"Forbidden symlink directory: {dp}"
        for fn in files:
            fp = Path(root) / fn
            assert not fp.is_symlink(), f"Forbidden symlink file: {fp}"
            all_files.append(fp)
            raw = fp.read_bytes()
            sz = len(raw)
            total_bytes += sz
            assert sz <= 500 * 1024, f"File exceeds 500KB limit: {fp} ({sz} bytes)"
            assert b"\x00" not in raw, f"Binary/null bytes detected in {fp}"
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AssertionError(f"Non-UTF-8 file detected: {fp}: {exc}") from exc
            assert not secret_re.search(text), f"Potential secret/API key detected in {fp}"

    assert len(all_files) <= 50, f"File count {len(all_files)} exceeds 50 limit"
    assert total_bytes <= 2 * 1024 * 1024, f"Total size {total_bytes} exceeds 2MB limit"

    # SKILL.md 合规检查
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    lines = skill_md.splitlines()
    assert 90 <= len(lines) <= 125, f"SKILL.md line count {len(lines)} outside 90-125 target range"
    assert skill_md.startswith("---\n") and "name: academic-polishing" in skill_md
    assert "Use when:" in skill_md and "NOT for:" in skill_md

    # GITHUB_URL.txt 检查
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert len(gh_lines) >= 2
    assert gh_lines[0].strip() == "https://github.com/17-xvii/bistu-ai4s-skills/tree/main/02-academic-polishing"
    assert gh_lines[1].strip() == "SKILL.md"

    # 确认 required 核心文件齐全
    for rel in (
        "SKILL.md",
        "scripts/studio.py",
        "scripts/self_test.py",
        "references/schema.md",
        "references/style_rules.md",
        "examples/minimal_example/README.md",
        "examples/minimal_example/input/case.json",
        "examples/minimal_example/draft_example.json",
        "SUBMISSION.md",
        "GITHUB_URL.txt",
    ):
        assert (SKILL_ROOT / rel).is_file(), f"Missing required deliverable file: {rel}"

    print(f"  PASS (files={len(all_files)}, total_bytes={total_bytes}, SKILL.md_lines={len(lines)})")


def main() -> int:
    tests = [
        test_1_positive_end_to_end,
        test_2_adversarial_invariant_drift,
        test_3_adversarial_hedging_causation_negation,
        test_4_adversarial_edits_terminology_abbr,
        test_5_degradation_and_dynamic_contract,
        test_6_package_compliance,
    ]
    for fn in tests:
        fn()
    print("\nALL 6 SELF-TEST SUITES PASSED (EXIT 0).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
