#!/usr/bin/env python3
"""Self-test suite for Writing 04: Citation & Reference Management Skill.

Covers:
1. Full positive workflow (prep -> read -> build draft -> build final) on minimal example (GB/T 7714-2015).
2. Positive workflow B: APA 7th (with same-author/same-year a/b disambiguation), numeric range compression, superscript, JSON/CNKI ingestion.
3. Adversarial negative 1: Fabricated citation key & fabricated/tampered DOI blocked.
4. Adversarial negative 2: Erroneous manual merge of same-author distinct papers blocked by do_not_merge guard.
5. Adversarial negative 3: Dangling citation & unverified TODO claim checks blocked.
6. Exception degradation (empty input -> refused, corrupt BibTeX / missing bib -> partial) + dynamic output_contract JSON Schema & enum mapping.
7. Submission package compliance (UTF-8 text only, no binary/symlinks, <=50 files, <=2MB, frontmatter & line-count checks, secret scan).
"""

from __future__ import annotations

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
STUDIO = SKILL_ROOT / "scripts" / "studio.py"
EXAMPLE_DIR = SKILL_ROOT / "examples" / "minimal_example"


def run_studio(args: List[str]) -> Tuple[int, Dict[str, Any], str]:
    proc = subprocess.run(
        [sys.executable, str(STUDIO)] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    payload: Dict[str, Any] = {}
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            payload = {"raw_stdout": proc.stdout}
    return proc.returncode, payload, proc.stderr


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_1_positive_minimal_example() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        work = tmp_p / "work"
        out = tmp_p / "out"

        # 1. prep
        rc, res, err = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work)])
        assert_true(rc == 0, f"prep failed: rc={rc}, err={err}, out={res}")
        assert_true(res["input_status"] == "ready", f"unexpected input_status: {res}")
        assert_true(res["raw_records"] == 7, f"expected 7 raw records, got {res['raw_records']}")
        assert_true(res["canonical_entries"] == 5, f"expected 5 canonical entries, got {res['canonical_entries']}")
        assert_true(res["merged_groups"] == 2, f"expected 2 merged groups, got {res['merged_groups']}")
        assert_true(res["do_not_merge"] >= 1, f"expected do_not_merge guard for Zhang Wei, got {res['do_not_merge']}")
        assert_true((work / "ingest_brief.md").exists() and (work / "draft.template.json").exists(), "missing prep outputs")

        # 2. read (list + paginated + regex search)
        rc_r1, res_r1, _ = run_studio(["read", "--work-dir", str(work), "--source", "manuscript.md", "--start", "0", "--limit", "5"])
        assert_true(rc_r1 == 0 and len(res_r1.get("lines", [])) == 5, f"read paginated failed: {res_r1}")
        rc_r2, res_r2, _ = run_studio(["read", "--work-dir", str(work), "--search", "图 1"])
        assert_true(rc_r2 == 0 and len(res_r2.get("hits", [])) >= 1, f"read search failed: {res_r2}")

        # 3. build --mode draft
        rc_d, res_d, err_d = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(EXAMPLE_DIR / "draft_example.json"), "--mode", "draft",
        ])
        assert_true(rc_d == 0, f"draft build failed: {rc_d} {err_d} {res_d}")
        assert_true(res_d["status"] == "partial", f"draft build should produce partial status, got {res_d['status']}")

        # 4. build --mode final
        rc_f, res_f, err_f = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(EXAMPLE_DIR / "draft_example.json"), "--mode", "final",
        ])
        assert_true(rc_f == 0, f"final build failed: {rc_f} {err_f} {res_f}")
        assert_true(res_f["status"] == "completed", f"expected completed, got {res_f['status']}")
        assert_true(res_f["actionable_fixes"] == [], f"expected no actionable_fixes: {res_f['actionable_fixes']}")

        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(result["case_id"] == "illustrative-example-01", "case_id mismatch")
        assert_true(len(result["formatted_references"]) == 4, f"expected 4 cited refs, got {len(result['formatted_references'])}")
        assert_true(len(result["uncited_entries"]) == 1 and result["uncited_entries"][0]["canonical_id"] == "wang2020", "wang2020 should be isolated in uncited_entries")
        assert_true(result["dangling_citations"] == [], "expected zero dangling citations")

        # Verify GB/T 7714 formatting & sequential body + caption sync
        ms = (out / "manuscript_updated.md").read_text(encoding="utf-8")
        assert_true("活性位点的筛选[1]" in ms, f"missing [1] in manuscript:\n{ms}")
        assert_true("降低了 18%[2]" in ms, f"missing [2] in manuscript:\n{ms}")
        assert_true("活性上限[3]" in ms, f"missing [3] in manuscript:\n{ms}")
        assert_true("循环寿命提升 35%[4]" in ms, f"missing inserted [4] in manuscript:\n{ms}")
        assert_true("来自先前工作[4]" in ms, f"Figure 1 caption citation not renumbered from [1] to [4]:\n{ms}")
        assert_true("[1] ZHANG W, SUN H." in ms and "[J]." in ms, "GB/T 7714 formatting missing in ref [1]")
        assert_true("[2] CHEN L, PATEL R, WU J." in ms and "DOI: 10.1000/jmi.2024.001" in ms, "preprint not merged to published edition in ref [2]")
        assert_true("wang2020" not in result["formatted_references"][-1].lower(), "uncited entry leaked into formatted_references")

        # Verify all expected editable deliverables exist
        for fname in ("result.json", "manuscript_updated.md", "references_formatted.md", "references_clean.bib", "dedup_and_audit.json", "audit_report.md"):
            assert_true((out / fname).exists() and (out / fname).stat().st_size > 0, f"missing artifact {fname}")


def test_2_apa7_disambiguation_and_range_compression() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        inp = tmp_p / "input"
        work = tmp_p / "work"
        out_num = tmp_p / "out_num"
        out_apa = tmp_p / "out_apa"
        inp.mkdir()

        (inp / "case.json").write_text(json.dumps({"case_id": "apa-range-test"}), encoding="utf-8")
        (inp / "task.md").write_text("Format citations and synchronize references.", encoding="utf-8")
        # JSON bibliography with same-author same-year pair (Smith 2024a/2024b) + CNKI third record
        (inp / "refs.json").write_text(
            json.dumps(
                {
                    "references": [
                        {
                            "id": "s2024_alpha",
                            "title": "Alpha Catalytic Kinetics under High Pressure",
                            "authors": ["Smith, John A.", "Doe, Jane"],
                            "year": "2024",
                            "journal": "Catalysis Today",
                            "volume": "410",
                            "issue": "2",
                            "pages": "10-22",
                            "doi": "10.1000/ct.2024.001",
                        },
                        {
                            "id": "s2024_beta",
                            "title": "Beta Zeolite Frameworks for Carbon Capture",
                            "authors": ["Smith, John A.", "Doe, Jane"],
                            "year": "2024",
                            "journal": "Zeolite Chemistry",
                            "volume": "15",
                            "pages": "88-99",
                            "doi": "10.1000/zc.2024.002",
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (inp / "cnki_refs.txt").write_text(
            "Title-题名: 碳捕集吸附材料分子模拟综述\n"
            "Author-作者: 赵雷; 钱敏; 孙涛; 周伟\n"
            "Source-文献来源: 物理化学学报\n"
            "Year-年: 2023\n"
            "Volume-卷: 39\n"
            "Period-期: 4\n"
            "PageCount-页码: 100-115\n"
            "DOI: 10.1000/whxb.2023.04\n",
            encoding="utf-8",
        )
        (inp / "manuscript.md").write_text(
            "# Review\n\n"
            "Recent studies explored catalysts and adsorption\\cite{s2024_beta,s2024_alpha,cnki_1}.\n\n"
            "## Appendix A\n\n"
            "Supplementary benchmark follows\\cite{s2024_alpha}.\n",
            encoding="utf-8",
        )

        rc, prep_res, err = run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])
        assert_true(rc == 0 and prep_res["canonical_entries"] == 3, f"prep failed: {prep_res} {err}")
        assert_true(prep_res["do_not_merge"] >= 1, "same-author same-year distinct DOIs must trigger do_not_merge")

        brief = json.loads((work / "case_brief.json").read_text(encoding="utf-8"))
        cids = [e["canonical_id"] for e in brief["canonical_entries"]]

        # Numeric superscript with range compression [1-3]
        draft_num = {
            "case_id": "apa-range-test",
            "target_style": "gbt7714-2015",
            "marker_style": "superscript",
            "compress_ranges": True,
            "claim_citation_checks": [
                {
                    "location": "line 3 (body)",
                    "claim_text": "Recent studies explored catalysts and adsorption.",
                    "cited_canonical_ids": cids,
                    "alignment_status": "supported",
                    "evidence_basis": "All three bibliography titles match catalysis and adsorption.",
                }
            ],
            "summary": "Verified numeric superscript range compression and appendix sync.",
        }
        dnum_path = tmp_p / "draft_num.json"
        dnum_path.write_text(json.dumps(draft_num, ensure_ascii=False), encoding="utf-8")
        rc1, r1, e1 = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out_num), "--draft", str(dnum_path), "--mode", "final"])
        assert_true(rc1 == 0, f"numeric build failed: {r1} {e1}")
        ms_num = (out_num / "manuscript_updated.md").read_text(encoding="utf-8")
        assert_true("^[1-3]^" in ms_num, f"expected range-compressed superscript ^[1-3]^:\n{ms_num}")
        assert_true("赵雷, 钱敏, 孙涛, 等." in ms_num, f"expected GB/T 7714 '>3 Chinese authors -> 等':\n{ms_num}")

        # APA 7th with 2024a / 2024b disambiguation
        draft_apa = dict(draft_num, target_style="apa7", marker_style="author_year")
        dapa_path = tmp_p / "draft_apa.json"
        dapa_path.write_text(json.dumps(draft_apa, ensure_ascii=False), encoding="utf-8")
        rc2, r2, e2 = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out_apa), "--draft", str(dapa_path), "--mode", "final"])
        assert_true(rc2 == 0, f"APA build failed: {r2} {e2}")
        ms_apa = (out_apa / "manuscript_updated.md").read_text(encoding="utf-8")
        assert_true("2024a" in ms_apa and "2024b" in ms_apa, f"expected APA 2024a/2024b disambiguation:\n{ms_apa}")
        assert_true("https://doi.org/10.1000/ct.2024.001" in ms_apa, f"expected APA DOI URL:\n{ms_apa}")


def test_3_adversarial_fabrication_blocked() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        work = tmp_p / "work"
        out = tmp_p / "out"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work)])
        assert_true(rc == 0, "prep failed")

        bad_draft = json.loads((EXAMPLE_DIR / "draft_example.json").read_text(encoding="utf-8"))
        bad_draft["edit_operations"].append({
            "action": "insert_citation",
            "anchor_text": "活性上限",
            "canonical_ids": ["fabricated_hallucinated_2099"],
            "reason": "adversarial fabrication test",
        })
        bad_draft["metadata_overrides"] = {"li2021": {"doi": "10.9999/invented.doi"}}
        bad_path = tmp_p / "bad_draft.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False), encoding="utf-8")

        rc_f, res_f, _ = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(bad_path), "--mode", "final"])
        assert_true(rc_f == 2, f"expected exit code 2 blocking fabricated ref/DOI, got {rc_f}: {res_f}")
        assert_true(res_f["status"] == "partial", f"expected partial status on blocked run, got {res_f['status']}")
        fixes_blob = " ".join(res_f.get("actionable_fixes", []))
        assert_true("fabricated" in fixes_blob, f"expected fabricated error in actionable_fixes: {fixes_blob}")


def test_4_adversarial_false_merge_blocked() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        work = tmp_p / "work"
        out = tmp_p / "out"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work)])
        assert_true(rc == 0, "prep failed")

        brief = json.loads((work / "case_brief.json").read_text(encoding="utf-8"))
        dnm_pair = brief["do_not_merge"][0]["record_ids"]

        bad_draft = json.loads((EXAMPLE_DIR / "draft_example.json").read_text(encoding="utf-8"))
        bad_draft["manual_merges"] = [
            {"record_ids": dnm_pair, "reason": "Wrongly trying to merge same-author papers"}
        ]
        bad_path = tmp_p / "bad_merge.json"
        bad_path.write_text(json.dumps(bad_draft, ensure_ascii=False), encoding="utf-8")

        rc_f, res_f, _ = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(bad_path), "--mode", "final"])
        assert_true(rc_f == 2, f"expected exit code 2 blocking false merge, got {rc_f}: {res_f}")
        fixes_blob = " ".join(res_f.get("actionable_fixes", []))
        assert_true("erroneous_merge_detected" in fixes_blob, f"expected erroneous_merge_detected: {fixes_blob}")
        audit = json.loads((out / "dedup_and_audit.json").read_text(encoding="utf-8"))
        assert_true(audit["deduplication"]["canonical_count"] == 5, "false merge should NOT reduce canonical_count")


def test_5_adversarial_dangling_and_todo_blocked() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        inp = tmp_p / "input"
        work = tmp_p / "work"
        out = tmp_p / "out"
        shutil.copytree(EXAMPLE_DIR / "input", inp)
        ms_p = inp / "manuscript.md"
        orig_ms = ms_p.read_text(encoding="utf-8")
        ms_p.write_text(
            orig_ms.replace("## 参考文献", "额外一句含孤立引用\\cite{ghost_key_404}。\n\n## 参考文献"),
            encoding="utf-8",
        )

        rc, prep_res, _ = run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])
        assert_true(rc == 0 and prep_res["unresolved_tokens"] >= 1, f"expected unresolved token: {prep_res}")

        # Build directly with unedited template (has TODO evidence_basis + unresolved ghost_key_404)
        rc_f, res_f, _ = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--mode", "final"])
        assert_true(rc_f == 2, f"expected exit code 2 on dangling citation + TODO, got {rc_f}: {res_f}")
        fixes_blob = " ".join(res_f.get("actionable_fixes", []))
        assert_true("dangling_citation" in fixes_blob and "evidence_basis" in fixes_blob, f"missing expected fix messages: {fixes_blob}")


def test_6_exception_degradation_and_dynamic_contract() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)

        # 6A: Empty input + custom JSON Schema contract with custom status enum
        inp_empty = tmp_p / "empty_in"
        inp_empty.mkdir()
        (inp_empty / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "empty-case-99",
                    "output_contract": {
                        "type": "object",
                        "required": ["case_id", "status", "custom_report", "bibliography", "uncertainty"],
                        "properties": {
                            "case_id": {"type": "string"},
                            "status": {"type": "string", "enum": ["OK", "DEGRADED", "REJECTED"]},
                            "custom_report": {"type": "string"},
                            "bibliography": {"type": "array"},
                            "uncertainty": {"type": "array"},
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        work_e = tmp_p / "work_e"
        out_e = tmp_p / "out_e"
        extra_p = tmp_p / "extra.json"
        extra_p.write_text(json.dumps({"custom_report": "Verified empty input refusal."}), encoding="utf-8")

        rc1, p1, _ = run_studio(["prep", "--input-dir", str(inp_empty), "--work-dir", str(work_e)])
        assert_true(rc1 == 0 and p1["input_status"] == "empty_or_unusable", f"unexpected empty prep: {p1}")
        rc2, b1, _ = run_studio([
            "build", "--work-dir", str(work_e), "--out-dir", str(out_e),
            "--extra-fields", str(extra_p), "--mode", "final",
        ])
        assert_true(rc2 == 0, f"refusal build should exit 0 cleanly: {b1}")
        res_e = json.loads((out_e / "result.json").read_text(encoding="utf-8"))
        assert_true(res_e["status"] == "REJECTED", f"status enum mapping failed: {res_e['status']}")
        assert_true(res_e["custom_report"] == "Verified empty input refusal.", "extra-fields mapping failed")
        for req in ("case_id", "status", "custom_report", "bibliography", "uncertainty"):
            assert_true(req in res_e, f"missing required contract field: {req}")

        # 6B: Corrupt/truncated BibTeX + manuscript with dangling citation -> graceful partial
        inp_bad = tmp_p / "corrupt_in"
        inp_bad.mkdir()
        (inp_bad / "case.json").write_text(json.dumps({"case_id": "corrupt-bib-01"}), encoding="utf-8")
        (inp_bad / "manuscript.md").write_text("Claim with broken ref[1].\n", encoding="utf-8")
        (inp_bad / "broken.bib").write_text("@article{broken_entry, title = {Unclosed Brace\n", encoding="utf-8")
        work_b = tmp_p / "work_b"
        out_b = tmp_p / "out_b"

        rc3, p3, _ = run_studio(["prep", "--input-dir", str(inp_bad), "--work-dir", str(work_b)])
        assert_true(rc3 == 0, f"corrupt bib prep crashed: {p3}")
        brief_b = json.loads((work_b / "case_brief.json").read_text(encoding="utf-8"))
        assert_true(any("Truncated/unclosed" in w for w in brief_b["parse_warnings"]), f"expected parse warning: {brief_b['parse_warnings']}")
        rc4, b4, _ = run_studio(["build", "--work-dir", str(work_b), "--out-dir", str(out_b), "--mode", "draft"])
        assert_true(rc4 == 0 and b4["status"] == "partial", f"expected graceful partial: {b4}")


def test_7_package_compliance() -> None:
    files: List[Path] = []
    total_bytes = 0
    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|API_KEY\s*=\s*['\"][^'\"]+['\"])")

    for p in sorted(SKILL_ROOT.rglob("*")):
        assert_true(not p.is_symlink(), f"symlink forbidden: {p}")
        if "__pycache__" in p.parts:
            raise AssertionError(f"temporary __pycache__ found in skill dir: {p}")
        if p.is_file():
            files.append(p)
            raw = p.read_bytes()
            sz = len(raw)
            total_bytes += sz
            assert_true(sz <= 500 * 1024, f"file exceeds 500KB: {p} ({sz} bytes)")
            assert_true(b"\x00" not in raw, f"binary/null byte detected in {p}")
            text = raw.decode("utf-8")
            assert_true(not secret_re.search(text), f"potential secret detected in {p}")

    assert_true(len(files) <= 50, f"file count {len(files)} exceeds 50")
    assert_true(total_bytes <= 2 * 1024 * 1024, f"total size {total_bytes} exceeds 2MB")

    # SKILL.md checks
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_md.splitlines()
    assert_true(90 <= len(skill_lines) <= 125, f"SKILL.md line count {len(skill_lines)} outside [90, 125]")
    assert_true(skill_md.startswith("---\n"), "SKILL.md missing YAML frontmatter start")
    fm_end = skill_md.find("\n---\n", 4)
    assert_true(fm_end != -1, "SKILL.md missing YAML frontmatter end")
    fm = skill_md[4:fm_end]
    assert_true("name:" in fm and "description:" in fm and "Use when" in fm and "NOT for" in fm, "invalid SKILL.md frontmatter fields")

    # references/schema.md checks
    schema_lines = (SKILL_ROOT / "references" / "schema.md").read_text(encoding="utf-8").splitlines()
    assert_true(40 <= len(schema_lines) <= 70, f"references/schema.md line count {len(schema_lines)} outside [40, 70]")

    # GITHUB_URL.txt checks
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert_true(len(gh_lines) >= 2 and gh_lines[0].startswith("https://github.com/") and gh_lines[1].strip() == "SKILL.md", f"invalid GITHUB_URL.txt: {gh_lines}")


def main() -> int:
    tests = [
        ("test_1_positive_minimal_example", test_1_positive_minimal_example),
        ("test_2_apa7_disambiguation_and_range_compression", test_2_apa7_disambiguation_and_range_compression),
        ("test_3_adversarial_fabrication_blocked", test_3_adversarial_fabrication_blocked),
        ("test_4_adversarial_false_merge_blocked", test_4_adversarial_false_merge_blocked),
        ("test_5_adversarial_dangling_and_todo_blocked", test_5_adversarial_dangling_and_todo_blocked),
        ("test_6_exception_degradation_and_dynamic_contract", test_6_exception_degradation_and_dynamic_contract),
        ("test_7_package_compliance", test_7_package_compliance),
    ]
    passed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}", file=sys.stderr)
            return 1
    print(f"\nALL {passed}/{len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
