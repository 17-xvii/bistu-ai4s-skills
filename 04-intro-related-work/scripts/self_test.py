#!/usr/bin/env python3
"""写作08｜引言与相关工作写作（intro-related-work-studio）全自动自测与对抗性护栏验证脚本。"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
EXAMPLE_INPUT = SKILL_ROOT / "examples" / "minimal_example" / "input"
EXAMPLE_DRAFT = SKILL_ROOT / "examples" / "minimal_example" / "sample_draft.json"

FORBIDDEN_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".pdf", ".docx",
    ".pptx", ".xlsx", ".zip", ".tar", ".gz", ".exe", ".dll", ".so", ".pyc",
}
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"),
]


def run_studio(args: List[str]) -> Tuple[int, Dict[str, Any], str]:
    proc = subprocess.run(
        [sys.executable, str(STUDIO_PY)] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    stdout = proc.stdout.strip()
    parsed: Dict[str, Any] = {}
    if stdout:
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise AssertionError(f"studio.py did not return valid JSON:\nSTDOUT:\n{stdout}\nSTDERR:\n{proc.stderr}") from exc
    return proc.returncode, parsed, proc.stderr


def assert_eq(actual: Any, expected: Any, msg: str) -> None:
    if actual != expected:
        raise AssertionError(f"{msg}: expected={expected!r}, actual={actual!r}")


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_1_positive_end_to_end() -> str:
    with tempfile.TemporaryDirectory(prefix="intro_e2e_") as td:
        tmp = Path(td)
        work_dir = tmp / "work"
        out_dir = tmp / "output"

        rc, prep_out, err = run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work_dir)])
        assert_eq(rc, 0, f"prep failed: {err}")
        assert_eq(prep_out["case_id"], "illustrative-demo-intro-01", "case_id mismatch")
        assert_eq(prep_out["counts"]["self_sources"], 1, "self_sources count mismatch")
        assert_eq(prep_out["counts"]["self_paragraphs"], 5, "self_paragraphs count mismatch")
        assert_eq(prep_out["counts"]["literature_sources"], 1, "literature_sources count mismatch")
        assert_eq(prep_out["counts"]["literature_entries"], 4, "literature_entries count mismatch")
        assert_true((work_dir / "ingest_brief.md").exists(), "ingest_brief.md missing")
        assert_true((work_dir / "draft.template.json").exists(), "draft.template.json missing")

        # 测试分页检索 read（双层）
        rc, read_self, _ = run_studio(["read", "--work-dir", str(work_dir), "--layer", "self", "--search", "3.8%"])
        assert_eq(rc, 0, "read self failed")
        assert_eq(read_self["returned"], 1, "read self search should return P003")
        assert_eq(read_self["items"][0]["paragraph_id"], "SELF-01:P003", "unexpected paragraph_id")

        rc, read_lit, _ = run_studio(["read", "--work-dir", str(work_dir), "--layer", "lit", "--search", "Sato"])
        assert_eq(rc, 0, "read lit failed")
        assert_eq(read_lit["returned"], 1, "read lit search should return sato2024hybrid")
        assert_eq(read_lit["items"][0]["citation_key"], "sato2024hybrid", "unexpected citation_key")

        # build --mode draft
        rc, draft_out, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(EXAMPLE_DRAFT), "--mode", "draft",
        ])
        assert_eq(rc, 0, "build draft failed")
        assert_eq(draft_out["blocker_count"], 0, f"unexpected blockers in valid draft: {draft_out['actionable_fixes']}")

        # build --mode final
        rc, final_out, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(EXAMPLE_DRAFT), "--mode", "final",
        ])
        assert_eq(rc, 0, f"build final failed: {final_out}")
        assert_true(final_out["verification_passed"], "verification_passed must be True")
        assert_eq(final_out["status"], "completed", "final status should be completed")

        md_file = out_dir / "introduction_and_related_work.md"
        mat_file = out_dir / "evidence_and_grouping_matrix.json"
        res_file = out_dir / "result.json"
        for f in (md_file, mat_file, res_file):
            assert_true(f.exists() and f.stat().st_size > 100, f"missing/empty artifact: {f}")

        result = json.loads(res_file.read_text(encoding="utf-8"))
        matrix = json.loads(mat_file.read_text(encoding="utf-8"))
        req_fields = [
            "case_id", "status", "manuscript_markdown", "grouping_matrix",
            "research_gaps", "contributions", "citation_audit", "sources",
            "uncertainty", "change_records",
        ]
        for rf in req_fields:
            assert_true(rf in result, f"result.json missing required contract field: {rf}")
        assert_eq(matrix["citation_verification"]["verified_count"], 4, "all 4 references should be verified")
        assert_eq(len(matrix["related_work_grouping_matrix"]), 2, "expected 2 related work groups")
        assert_eq(len(matrix["contribution_evidence_backlinks"]), 3, "expected 3 contributions")

    return "PASS: prep -> read -> build(draft) -> build(final), 4/4 citations verified, 3/3 verbatim anchors verified"


def test_2_adversarial_fabricated_and_mismatched_citations() -> str:
    with tempfile.TemporaryDirectory(prefix="intro_neg1_") as td:
        tmp = Path(td)
        work_dir = tmp / "work"
        out_dir = tmp / "output"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work_dir)])
        assert_eq(rc, 0, "prep failed")

        bad = json.loads(EXAMPLE_DRAFT.read_text(encoding="utf-8"))
        bad["background"]["prose"] += " 此外，近期研究（Ghost et al., 2025; Chen et al., 2025）[@phantom2024] 与 [99] 亦探讨了该现象。"
        bad_path = work_dir / "bad_cite.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(bad_path), "--mode", "final",
        ])
        assert_eq(rc, 2, "fabricated/mismatched citation must be blocked with exit code 2")
        codes = {f["code"] for f in out["actionable_fixes"] if f["severity"] == "blocker"}
        assert_true("fabricated_citation" in codes, f"missing fabricated_citation blocker: {codes}")
        assert_true("citation_metadata_mismatch" in codes, f"missing citation_metadata_mismatch blocker: {codes}")

        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert_eq(res["status"], "partial", "blocked final must safely downgrade status to partial")
        assert_eq(res.get("downgraded_from"), "completed", "downgraded_from should record completed")

    return "PASS: blocked fabricated citations ([@phantom2024], [99], Ghost 2025) & year mismatch (Chen 2025 vs 2022)"


def test_3_adversarial_contribution_grounding_and_layer() -> str:
    with tempfile.TemporaryDirectory(prefix="intro_neg2_") as td:
        tmp = Path(td)
        work_dir = tmp / "work"
        out_dir = tmp / "output"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work_dir)])
        assert_eq(rc, 0, "prep failed")

        bad = json.loads(EXAMPLE_DRAFT.read_text(encoding="utf-8"))
        # 1) 把 C1 的锚点伪造为指向外部文献层 LIT-01
        bad["contributions"][0]["evidence_anchors"][0] = {
            "source_id": "LIT-01",
            "paragraph_id": "LIT-01:R001",
            "verbatim_quote": "Global Fourier Surrogates for Regular-Grid Thermal Flows",
        }
        # 2) 把 C2 的逐字引言改写失真且编造夸大数值 99.9%
        bad["contributions"][1]["claim"] = "在 2D-Unstruct-ThermoFlow 上将精度提升 99.9%，彻底超越所有三维流体求解器。"
        bad["contributions"][1]["evidence_anchors"][0]["verbatim_quote"] = "本段文本在本文底稿中根本不存在的虚假逐字引用"
        bad_path = work_dir / "bad_contrib.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(bad_path), "--mode", "final",
        ])
        assert_eq(rc, 2, "ungrounded contribution must be blocked with exit code 2")
        codes = {f["code"] for f in out["actionable_fixes"] if f["severity"] == "blocker"}
        assert_true("contribution_wrong_layer" in codes, f"missing contribution_wrong_layer: {codes}")
        assert_true("contribution_anchor_mismatch" in codes, f"missing contribution_anchor_mismatch: {codes}")
        assert_true("contribution_number_ungrounded" in codes, f"missing contribution_number_ungrounded: {codes}")

    return "PASS: blocked LIT-* wrong-layer anchor, fabricated verbatim quote, and exaggerated number (99.9%)"


def test_4_adversarial_chrono_dump_and_cliches() -> str:
    with tempfile.TemporaryDirectory(prefix="intro_neg3_") as td:
        tmp = Path(td)
        work_dir = tmp / "work"
        out_dir = tmp / "output"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work_dir)])
        assert_eq(rc, 0, "prep failed")

        bad = json.loads(EXAMPLE_DRAFT.read_text(encoding="utf-8"))
        bad["background"]["prose"] = (
            "近年来，偏微分方程神经代理建模受到了学术界的广泛关注。随着人工智能的快速发展，该领域扮演着越来越重要的角色。"
            "In recent years, neural PDE solvers have attracted widespread attention (Chen et al., 2022)."
        )
        bad["related_work"]["comparison_dimensions"] = ["年份"]
        bad["related_work"]["groups"] = [bad["related_work"]["groups"][0]]
        bad["related_work"]["prose"] = (
            "2022年Chen等提出全局傅里叶算子用于规则网格预测（Chen et al., 2022）。"
            "2023年Patel等提出非结构网格消息传递模型（Patel et al., 2023）。"
            "2023年Wang等提出软惩罚物理神经网络求解热传递方程（Wang et al., 2023）。"
            "2024年Sato等提出混合网格图神经算子用于边界建模（Sato et al., 2024）。"
        )
        bad_path = work_dir / "bad_style.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(bad_path), "--mode", "final",
        ])
        assert_eq(rc, 2, "chrono dump & filler cliches must be blocked with exit code 2")
        codes = {f["code"] for f in out["actionable_fixes"] if f["severity"] == "blocker"}
        assert_true("generic_filler_cliche" in codes, f"missing generic_filler_cliche: {codes}")
        assert_true("chronological_paper_dump" in codes, f"missing chronological_paper_dump: {codes}")
        assert_true("missing_comparison_dimensions" in codes, f"missing missing_comparison_dimensions: {codes}")

    return "PASS: blocked chronological paper-by-paper dump, single-dimension grouping, and ZH/EN filler cliches"


def test_5_adversarial_missing_section_and_ungrounded_gap() -> str:
    with tempfile.TemporaryDirectory(prefix="intro_neg4_") as td:
        tmp = Path(td)
        work_dir = tmp / "work"
        out_dir = tmp / "output"
        rc, _, _ = run_studio(["prep", "--input-dir", str(EXAMPLE_INPUT), "--work-dir", str(work_dir)])
        assert_eq(rc, 0, "prep failed")

        bad = json.loads(EXAMPLE_DRAFT.read_text(encoding="utf-8"))
        bad["background"]["prose"] = ""
        bad["research_gap"]["gaps"][0]["supporting_citations"] = []
        bad["research_gap"]["gaps"][0]["how_our_work_addresses"] = ""
        bad_path = work_dir / "bad_gap.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(bad_path), "--mode", "final",
        ])
        assert_eq(rc, 2, "missing section & ungrounded gap must be blocked with exit code 2")
        codes = {f["code"] for f in out["actionable_fixes"] if f["severity"] == "blocker"}
        assert_true("missing_required_section" in codes, f"missing missing_required_section: {codes}")
        assert_true("gap_ungrounded" in codes, f"missing gap_ungrounded: {codes}")
        assert_true("gap_unaddressed" in codes, f"missing gap_unaddressed: {codes}")

    return "PASS: blocked missing required section and ungrounded/unaddressed research gap"


def test_6_degradation_and_dynamic_contract() -> str:
    with tempfile.TemporaryDirectory(prefix="intro_deg_") as td:
        tmp = Path(td)

        # 6A) 空/坏输入诚实降级
        empty_in = tmp / "empty_in"
        empty_in.mkdir()
        (empty_in / "case.json").write_text(json.dumps({
            "case_id": "empty-case-01",
            "output_contract": {
                "schema": {
                    "required": ["case_id", "status", "final_markdown", "uncertainty"],
                    "properties": {
                        "status": {"type": "string", "enum": ["ok", "degraded", "declined"]},
                        "final_markdown": {"type": "string"},
                        "uncertainty": {"type": "array"},
                    },
                }
            },
        }), encoding="utf-8")
        # 放一个损坏的伪二进制文件验证优雅跳过
        (empty_in / "corrupt.bin").write_bytes(b"\x00\x01\x02corrupt")

        w_empty = tmp / "w_empty"
        o_empty = tmp / "o_empty"
        rc, prep_empty, _ = run_studio(["prep", "--input-dir", str(empty_in), "--work-dir", str(w_empty)])
        assert_eq(rc, 0, "prep on empty input should succeed with warnings")
        assert_eq(prep_empty["recommended_status"], "refused", "empty input should recommend refused")

        # 强行 completed -> 必拦截
        fake_ok = {
            "case_id": "empty-case-01",
            "status": "completed",
            "background": {"prose": "具体问题描述与约束说明，长度满足要求但无输入材料支撑。"},
            "related_work": {"comparison_dimensions": ["A", "B"], "groups": [], "prose": ""},
            "research_gap": {"prose": "", "gaps": []},
            "contributions": [],
            "uncertainty": [],
        }
        (w_empty / "fake_ok.json").write_text(json.dumps(fake_ok, ensure_ascii=False), encoding="utf-8")
        rc, bad_empty_out, _ = run_studio([
            "build", "--work-dir", str(w_empty), "--out-dir", str(o_empty),
            "--draft", str(w_empty / "fake_ok.json"), "--mode", "final",
        ])
        assert_eq(rc, 2, "completed on empty input must be blocked")
        codes = {f["code"] for f in bad_empty_out["actionable_fixes"] if f["severity"] == "blocker"}
        assert_true("missing_source_material_for_completed" in codes, f"expected missing_source_material_for_completed: {codes}")

        # 诚实降级 refused -> 应放行并自动映射到枚举 'declined'
        honest_refusal = {
            "case_id": "empty-case-01",
            "status": "refused",
            "language": "zh",
            "background": {"prose": ""},
            "related_work": {"comparison_dimensions": [], "groups": [], "prose": ""},
            "research_gap": {"prose": "", "gaps": []},
            "contributions": [],
            "uncertainty": [
                "输入目录缺少本文方法/实验底稿与外部参考文献库，且 corrupt.bin 为不可解析二进制文件，拒绝无依据编造引言与引用。"
            ],
            "human_confirmation_items": ["请补充本文方法实验底稿及外部参考文献库后重新运行。"],
        }
        (w_empty / "honest.json").write_text(json.dumps(honest_refusal, ensure_ascii=False), encoding="utf-8")
        rc, ok_ref_out, _ = run_studio([
            "build", "--work-dir", str(w_empty), "--out-dir", str(o_empty),
            "--draft", str(w_empty / "honest.json"), "--mode", "final",
        ])
        assert_eq(rc, 0, f"honest refusal should exit 0: {ok_ref_out}")
        res_empty = json.loads((o_empty / "result.json").read_text(encoding="utf-8"))
        assert_eq(res_empty["status"], "declined", "refused should map to contract status enum 'declined'")
        assert_true(bool(res_empty.get("final_markdown")), "mapped final_markdown should be non-empty")

        # 即使声明 refused，夹带编造引用仍必须拦截
        dishonest_refusal = copy.deepcopy(honest_refusal)
        dishonest_refusal["background"]["prose"] = "根据 [@fabricated9999] 的结论，此处仍试图伪造引用。"
        (w_empty / "dishonest.json").write_text(json.dumps(dishonest_refusal, ensure_ascii=False), encoding="utf-8")
        rc, dis_out, _ = run_studio([
            "build", "--work-dir", str(w_empty), "--out-dir", str(o_empty),
            "--draft", str(w_empty / "dishonest.json"), "--mode", "final",
        ])
        assert_eq(rc, 2, "fabricated citation inside refused draft must still be blocked")

        # 6B) 动态自定义 output_contract + --extra-fields 映射测试
        dyn_in = tmp / "dyn_in"
        shutil.copytree(EXAMPLE_INPUT, dyn_in)
        (dyn_in / "case.json").write_text(json.dumps({
            "case_id": "dynamic-contract-99",
            "output_contract": {
                "schema": {
                    "required": [
                        "case_id", "status", "final_markdown", "evidence_map",
                        "verified_bib_list", "custom_reviewer_flag",
                    ],
                    "properties": {
                        "status": {"type": "string", "enum": ["ok", "degraded", "declined"]},
                        "final_markdown": {"type": "string"},
                        "evidence_map": {"type": "object"},
                        "verified_bib_list": {"type": "array"},
                        "custom_reviewer_flag": {"type": "boolean"},
                    },
                }
            },
        }), encoding="utf-8")
        w_dyn = tmp / "w_dyn"
        o_dyn = tmp / "o_dyn"
        rc, _, _ = run_studio(["prep", "--input-dir", str(dyn_in), "--work-dir", str(w_dyn)])
        assert_eq(rc, 0, "dyn prep failed")

        extra_path = w_dyn / "extra.json"
        extra_path.write_text(json.dumps({"custom_reviewer_flag": True}), encoding="utf-8")
        rc, dyn_out, _ = run_studio([
            "build", "--work-dir", str(w_dyn), "--out-dir", str(o_dyn),
            "--draft", str(EXAMPLE_DRAFT), "--extra-fields", str(extra_path), "--mode", "final",
        ])
        assert_eq(rc, 0, f"dyn build failed: {dyn_out}")
        res_dyn = json.loads((o_dyn / "result.json").read_text(encoding="utf-8"))
        assert_eq(res_dyn["case_id"], "dynamic-contract-99", "dynamic case_id mismatch")
        assert_eq(res_dyn["status"], "ok", "completed should map to contract enum 'ok'")
        assert_true(isinstance(res_dyn["final_markdown"], str) and len(res_dyn["final_markdown"]) > 100, "final_markdown mapping failed")
        assert_true(isinstance(res_dyn["evidence_map"], dict), "evidence_map mapping failed")
        assert_true(isinstance(res_dyn["verified_bib_list"], list) and len(res_dyn["verified_bib_list"]) == 4, "verified_bib_list mapping failed")
        assert_eq(res_dyn["custom_reviewer_flag"], True, "extra-fields injection failed")

    return "PASS: empty/corrupt input degradation (refused -> declined), anti-fake check inside refusal, and dynamic JSON Schema + --extra-fields mapping"


def test_7_package_compliance() -> str:
    files: List[Path] = []
    total_bytes = 0
    for p in sorted(SKILL_ROOT.rglob("*")):
        assert_true(not p.is_symlink(), f"Symlink forbidden in submission: {p}")
        if p.is_dir():
            assert_true(p.name != "__pycache__", f"Temporary directory forbidden in submission: {p}")
            continue
        files.append(p)
        size = p.stat().st_size
        total_bytes += size
        assert_true(size <= 500 * 1024, f"File exceeds 500KB limit: {p} ({size} bytes)")
        assert_true(p.suffix.lower() not in FORBIDDEN_BINARY_EXTS, f"Binary extension forbidden: {p}")
        raw = p.read_bytes()
        assert_true(b"\x00" not in raw, f"NUL byte detected (binary file): {p}")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AssertionError(f"Non-UTF-8 file detected: {p}") from exc
        for pat in SECRET_PATTERNS:
            assert_true(not pat.search(text), f"Potential secret/API key matched in {p}")

    assert_true(len(files) <= 50, f"Too many files ({len(files)} > 50)")
    assert_true(total_bytes <= 2 * 1024 * 1024, f"Total package size exceeds 2MB ({total_bytes} bytes)")

    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_md.splitlines()
    assert_true(90 <= len(skill_lines) <= 125, f"SKILL.md line count out of [90, 125]: {len(skill_lines)}")
    assert_true(skill_lines[0].strip() == "---", "SKILL.md missing YAML frontmatter start")
    fm_end = skill_lines.index("---", 1)
    fm_block = "\n".join(skill_lines[1:fm_end])
    assert_true("name:" in fm_block and "description:" in fm_block, "YAML frontmatter missing name/description")
    assert_true("Use when:" in fm_block and "NOT for:" in fm_block, "YAML description must specify Use when: and NOT for:")

    schema_lines = (SKILL_ROOT / "references" / "schema.md").read_text(encoding="utf-8").splitlines()
    assert_true(40 <= len(schema_lines) <= 70, f"references/schema.md line count out of [40, 70]: {len(schema_lines)}")

    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert_true(len(gh_lines) >= 2, "GITHUB_URL.txt must have 2 lines")
    assert_eq(gh_lines[0].strip(), "https://github.com/17-xvii/bistu-ai4s-skills/tree/main/04-intro-related-work", "GITHUB_URL.txt line 1 mismatch")
    assert_eq(gh_lines[1].strip(), "SKILL.md", "GITHUB_URL.txt line 2 mismatch")

    return (
        f"PASS: {len(files)} UTF-8 text files, {total_bytes} bytes (<2MB), 0 symlinks/binaries/secrets, "
        f"SKILL.md={len(skill_lines)} lines, schema.md={len(schema_lines)} lines"
    )


def main() -> int:
    tests = [
        ("1_positive_end_to_end", test_1_positive_end_to_end),
        ("2_adversarial_citations", test_2_adversarial_fabricated_and_mismatched_citations),
        ("3_adversarial_contributions", test_3_adversarial_contribution_grounding_and_layer),
        ("4_adversarial_chrono_cliches", test_4_adversarial_chrono_dump_and_cliches),
        ("5_adversarial_sections_gaps", test_5_adversarial_missing_section_and_ungrounded_gap),
        ("6_degradation_and_contract", test_6_degradation_and_dynamic_contract),
        ("7_package_compliance", test_7_package_compliance),
    ]
    print(f"Running {len(tests)} tests for {SKILL_ROOT.name} ...")
    failed = 0
    for name, fn in tests:
        try:
            detail = fn()
            print(f"  [OK]   {name}: {detail}")
        except Exception as exc:
            failed += 1
            print(f"  [FAIL] {name}: {exc}")
    if failed:
        print(f"\nFAILED: {failed}/{len(tests)} tests failed.")
        return 1
    print(f"\nALL {len(tests)}/{len(tests)} TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
