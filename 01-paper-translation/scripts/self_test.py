#!/usr/bin/env python3
"""
科研文献翻译 Skill（01-paper-translation）自动化端到端自测套件。

覆盖四大验证维度：
  1. 完整正向链路（prep -> read -> build --mode draft -> build --mode final）
  2. 四类本题专属对抗性负例护栏阻断（漏重错段、跨节术语漂移、数字/单位/公式/图表/引用守恒、否定反转与占位符）
  3. 异常输入诚实降级（空/坏输入 -> refused，伪 PDF/不可译段 + XML -> partial）与动态 output_contract 映射
  4. 提交包合规检查（纯 UTF-8 文本、无二进制、无 symlink、<=50 文件、<=500KB/文件、<=2MB 总量、无凭据）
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
from typing import Any, Dict, List, Tuple

sys.dont_write_bytecode = True

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
MINIMAL_EXAMPLE_DIR = SKILL_ROOT / "examples" / "minimal_example"


def run_studio(args: List[str]) -> Tuple[int, str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, "-B", str(STUDIO_PY), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Test 1: 正向完整闭环
# ---------------------------------------------------------------------------


def test_positive_pipeline() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="paper_trans_pos_") as tmp:
        tmp_dir = Path(tmp)
        work_dir = tmp_dir / "work"
        out_dir = tmp_dir / "output"
        in_dir = MINIMAL_EXAMPLE_DIR / "input"
        sample_draft = MINIMAL_EXAMPLE_DIR / "sample_draft.json"

        rc, out, err = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0, f"prep 失败: rc={rc}, stderr={err}"
        prep_summary = json.loads(out)
        assert prep_summary["ingest_status"] == "ok"
        assert prep_summary["paragraph_count"] == 9, f"预期 9 段，实际 {prep_summary['paragraph_count']}"

        for fname in ("case_brief.json", "work_index.json", "ingest_brief.md", "draft.template.json"):
            assert (work_dir / fname).exists(), f"缺少 prep 产物 {fname}"

        work_index = load_json(work_dir / "work_index.json")
        term_names = {t["source_term"].lower() for t in work_index["candidate_glossary"]}
        assert "band gap" in term_names, f"未检出预置术语 band gap: {term_names}"
        assert "graph neural network" in term_names, f"未自动识别缩写术语 graph neural network: {term_names}"
        assert "density functional theory" in term_names, f"未自动识别缩写术语 density functional theory: {term_names}"

        # 检查 read 分页检索
        rc_r, out_r, err_r = run_studio(["read", "--work-dir", str(work_dir), "--start", "0", "--limit", "5", "--json"])
        assert rc_r == 0, f"read 失败: {err_r}"
        read_data = json.loads(out_r)
        assert read_data["total_matched"] == 9 and len(read_data["items"]) == 5

        rc_r2, out_r2, _ = run_studio(["read", "--work-dir", str(work_dir), "--section", "Conclusion", "--search", "disordered"])
        assert rc_r2 == 0 and "P009" in out_r2

        # build --mode draft
        rc_d, out_d, err_d = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(sample_draft), "--mode", "draft",
        ])
        assert rc_d == 0, f"build draft 失败: rc={rc_d}, stderr={err_d}"

        # build --mode final
        rc_f, out_f, err_f = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(sample_draft), "--mode", "final",
        ])
        assert rc_f == 0, f"build final 失败: rc={rc_f}, stdout={out_f}, stderr={err_f}"

        for fname in ("result.json", "bilingual_translation.md", "glossary.json", "qa_report.json"):
            assert (out_dir / fname).exists(), f"缺少 build 产物 {fname}"

        result = load_json(out_dir / "result.json")
        qa = load_json(out_dir / "qa_report.json")
        metrics = qa["metrics"]

        assert result["case_id"] == "illustrative-paper-translation-001"
        assert result["status"] == "completed", f"预期 completed，实际 {result['status']}"
        assert metrics["paragraph_coverage_rate"] == 1.0
        assert metrics["term_consistency_rate"] == 1.0
        assert metrics["conservation_pass_rate"] == 1.0
        assert metrics["negation_pass_rate"] == 1.0
        assert metrics["blocking_count"] == 0, f"正向用例不应有 blocking 项: {qa['blocking_issues']}"

        # 验证动态 output_contract 必填字段 100% 覆盖
        for req_f in ("case_id", "status", "bilingual_paragraphs", "glossary", "uncertainties", "sources", "qa_summary", "translated_text"):
            assert req_f in result and result[req_f] is not None, f"缺少合约字段 {req_f}"
        assert isinstance(result["translated_text"], str) and "带隙" in result["translated_text"]

        return {
            "paragraphs": metrics["total_paragraphs"],
            "term_checks": metrics["term_checks_total"],
            "conservation_checks": metrics["conservation_checks_total"],
            "negation_checks": metrics["negation_checks_total"],
            "status": result["status"],
        }


# ---------------------------------------------------------------------------
# Test 2: 四类对抗性负例护栏阻断
# ---------------------------------------------------------------------------


def test_adversarial_guardrails() -> Dict[str, Any]:
    base_draft = load_json(MINIMAL_EXAMPLE_DIR / "sample_draft.json")
    in_dir = MINIMAL_EXAMPLE_DIR / "input"
    results: Dict[str, Any] = {}

    with tempfile.TemporaryDirectory(prefix="paper_trans_neg_") as tmp:
        tmp_dir = Path(tmp)
        work_dir = tmp_dir / "work"
        rc, _, err = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0, f"prep 失败: {err}"

        # 负例 A：漏段 (删除 P007) + 重段 (复制 P003) + 错位 (交换 P008/P009)
        draft_a = copy.deepcopy(base_draft)
        draft_a["paragraphs"] = [p for p in draft_a["paragraphs"] if p["paragraph_id"] != "P007"]
        p3 = copy.deepcopy(next(p for p in draft_a["paragraphs"] if p["paragraph_id"] == "P003"))
        draft_a["paragraphs"].insert(3, p3)
        # 交换最后两段
        draft_a["paragraphs"][-2], draft_a["paragraphs"][-1] = draft_a["paragraphs"][-1], draft_a["paragraphs"][-2]
        path_a = tmp_dir / "draft_a.json"
        out_a = tmp_dir / "out_a"
        save_json(path_a, draft_a)
        rc_a, _, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_a), "--draft", str(path_a), "--mode", "final"])
        assert rc_a == 2, f"负例 A 应阻断返回 2，实际 {rc_a}"
        qa_a = load_json(out_a / "qa_report.json")
        res_a = load_json(out_a / "result.json")
        assert res_a["status"] == "partial", "阻断时 result.json 应诚实降级为 partial"
        assert "P007" in qa_a["alignment"]["missing_paragraphs"]
        assert "P003" in qa_a["alignment"]["duplicate_paragraphs"]
        assert len(qa_a["alignment"]["order_mismatches"]) > 0
        results["neg_a_alignment_blockings"] = qa_a["metrics"]["blocking_count"]

        # 负例 B：跨章节术语漂移（图注 P006 带隙->能隙，结论 P009 图神经网络->图神经模型）
        draft_b = copy.deepcopy(base_draft)
        for p in draft_b["paragraphs"]:
            if p["paragraph_id"] == "P006":
                p["target_text"] = p["target_text"].replace("带隙", "能隙")
            if p["paragraph_id"] == "P009":
                p["target_text"] = p["target_text"].replace("图神经网络", "图神经模型")
        path_b = tmp_dir / "draft_b.json"
        out_b = tmp_dir / "out_b"
        save_json(path_b, draft_b)
        rc_b, _, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_b), "--draft", str(path_b), "--mode", "final"])
        assert rc_b == 2, f"负例 B 术语漂移应阻断返回 2，实际 {rc_b}"
        qa_b = load_json(out_b / "qa_report.json")
        gloss_blocks = [i for i in qa_b["blocking_issues"] if i["check"] == "glossary_consistency"]
        violated_pids = {i["paragraph_id"] for i in gloss_blocks}
        assert {"P006", "P009"}.issubset(violated_pids), f"未精确定位 P006/P009 术语漂移: {gloss_blocks}"
        assert qa_b["metrics"]["term_consistency_rate"] < 1.0
        results["neg_b_glossary_blockings"] = len(gloss_blocks)

        # 负例 C：数字/单位/公式/图表编号/文献引用破坏
        draft_c = copy.deepcopy(base_draft)
        for p in draft_c["paragraphs"]:
            if p["paragraph_id"] == "P003":
                p["target_text"] = (
                    p["target_text"]
                    .replace("0.042 eV", "0.42 eV")
                    .replace("[1, 2]", "")
                    .replace("（Chen et al., 2023）", "")
                )
            if p["paragraph_id"] == "P005":
                p["target_text"] = (
                    p["target_text"]
                    .replace("式 (1)", "前文公式")
                    .replace("$E_g = E_{\\text{CBM}} - E_{\\text{VBM}}$", "带隙差值")
                )
            if p["paragraph_id"] == "P006":
                p["target_text"] = p["target_text"].replace("图 1", "图 2").replace("1.5 × 10^-3 eV", "1.5 × 10^-3")
        path_c = tmp_dir / "draft_c.json"
        out_c = tmp_dir / "out_c"
        save_json(path_c, draft_c)
        rc_c, _, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_c), "--draft", str(path_c), "--mode", "final"])
        assert rc_c == 2, f"负例 C 守恒破坏应阻断返回 2，实际 {rc_c}"
        qa_c = load_json(out_c / "qa_report.json")
        checks_hit = {i["check"] for i in qa_c["blocking_issues"]}
        for expected_chk in ("number_unit_conservation", "citation_conservation", "formula_conservation", "ref_conservation"):
            assert expected_chk in checks_hit, f"未触发预期核验 {expected_chk}，实际触发: {checks_hit}"
        results["neg_c_conservation_checks_hit"] = sorted(checks_hit)

        # 负例 D：否定关系反转（P005 去掉所有否定词）+ 译文残留未登记占位符 [?]
        draft_d = copy.deepcopy(base_draft)
        for p in draft_d["paragraphs"]:
            if p["paragraph_id"] == "P005":
                p["target_text"] = (
                    "如式 (1) 所示，电子带隙定义为 $E_g = E_{\\text{CBM}} - E_{\\text{VBM}}$，"
                    "其中 $E_{\\text{CBM}}$ 与 $E_{\\text{VBM}}$ 分别表示导带底和价带顶。"
                    "尽管更深层的消息传递可提升模型容量，将层数增加到超过 6 层显著提升了验证准确率（达到 $p < 0.01$），这可能表明存在轻微的过平滑现象。"
                )
            if p["paragraph_id"] == "P009":
                p["target_text"] = p["target_text"] + " [?]"
        path_d = tmp_dir / "draft_d.json"
        out_d = tmp_dir / "out_d"
        save_json(path_d, draft_d)
        rc_d, _, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_d), "--draft", str(path_d), "--mode", "final"])
        assert rc_d == 2, f"负例 D 否定反转与占位符应阻断返回 2，实际 {rc_d}"
        qa_d = load_json(out_d / "qa_report.json")
        checks_d = {i["check"] for i in qa_d["blocking_issues"]}
        assert "negation_audit" in checks_d, f"未检出否定反转: {qa_d['blocking_issues']}"
        assert "verifiability" in checks_d, f"未检出残留占位符: {qa_d['blocking_issues']}"
        results["neg_d_relation_and_verif_hit"] = sorted(checks_d)

    return results


# ---------------------------------------------------------------------------
# Test 3: 异常降级 + 动态 output_contract 映射 + XML/伪PDF 鲁棒性
# ---------------------------------------------------------------------------


def test_degradation_and_dynamic_contract() -> Dict[str, Any]:
    results: Dict[str, Any] = {}

    with tempfile.TemporaryDirectory(prefix="paper_trans_deg_") as tmp:
        tmp_dir = Path(tmp)

        # 3a. 空论文输入 + 自定义 status enum ["ok", "partial", "rejected"] + JSON Schema 自定义必填字段
        in_empty = tmp_dir / "in_empty"
        work_empty = tmp_dir / "work_empty"
        out_empty = tmp_dir / "out_empty"
        save_json(
            in_empty / "case.json",
            {
                "case_id": "custom-contract-empty-002",
                "output_contract": {
                    "schema": {
                        "type": "object",
                        "required": [
                            "case_id",
                            "status",
                            "bilingual_pairs",
                            "terminology",
                            "evidence",
                            "manual_review_items",
                            "full_translation",
                            "custom_meta",
                        ],
                        "properties": {
                            "case_id": {"type": "string"},
                            "status": {"type": "string", "enum": ["ok", "partial", "rejected"]},
                            "bilingual_pairs": {"type": "array"},
                            "terminology": {"type": "array"},
                            "evidence": {"type": "array"},
                            "manual_review_items": {"type": "array"},
                            "full_translation": {"type": "string"},
                            "custom_meta": {"type": "string"},
                        },
                    }
                },
            },
        )
        rc_p, _, err_p = run_studio(["prep", "--input-dir", str(in_empty), "--work-dir", str(work_empty)])
        assert rc_p == 0, f"空输入 prep 不应崩溃: {err_p}"
        cb_empty = load_json(work_empty / "case_brief.json")
        assert cb_empty["ingest_status"] == "empty_or_unreadable"

        rc_b, _, err_b = run_studio([
            "build", "--work-dir", str(work_empty), "--out-dir", str(out_empty),
            "--extra-fields", '{"custom_meta": "audit-v1"}', "--mode", "final",
        ])
        assert rc_b == 0, f"空输入诚实拒答 build 应返回 0，实际 {rc_b}: {err_b}"
        res_empty = load_json(out_empty / "result.json")
        assert res_empty["status"] == "rejected", f"refused 应映射到自定义 enum 'rejected'，实际 {res_empty['status']}"
        assert res_empty["custom_meta"] == "audit-v1"
        for f in ("case_id", "status", "bilingual_pairs", "terminology", "evidence", "manual_review_items", "full_translation", "custom_meta"):
            assert f in res_empty, f"动态契约缺少字段 {f}"
        results["empty_mapped_status"] = res_empty["status"]

        # 3b. 损坏 case.json 场景不崩溃且诚实拒答
        in_corrupt = tmp_dir / "in_corrupt"
        in_corrupt.mkdir(parents=True)
        (in_corrupt / "case.json").write_text("{broken json!!!", encoding="utf-8")
        work_corrupt = tmp_dir / "work_corrupt"
        out_corrupt = tmp_dir / "out_corrupt"
        rc_cp, _, _ = run_studio(["prep", "--input-dir", str(in_corrupt), "--work-dir", str(work_corrupt)])
        assert rc_cp == 0
        rc_cb, _, _ = run_studio(["build", "--work-dir", str(work_corrupt), "--out-dir", str(out_corrupt), "--mode", "final"])
        assert rc_cb == 0
        res_corrupt = load_json(out_corrupt / "result.json")
        assert res_corrupt["status"] == "refused"
        results["corrupt_json_status"] = res_corrupt["status"]

        # 3c. JATS XML + 无文字层伪 PDF + 显式 untranslatable 段落诚实降级 partial
        in_mixed = tmp_dir / "in_mixed"
        in_mixed.mkdir(parents=True)
        save_json(in_mixed / "case.json", {"case_id": "mixed-xml-pdf-003", "translation_direction": "en->zh"})
        (in_mixed / "scan_only.pdf").write_bytes(b"%PDF-1.4\n%fake scanned pdf without text layer\n%%EOF\n")
        (in_mixed / "article.xml").write_text(
            "<article><front><article-meta><title-group><article-title>Catalyst Screening Study</article-title></title-group>"
            "<abstract><p>The catalyst achieves 92.4% selectivity at 450 K [3].</p></abstract></article-meta></front>"
            "<body><sec><title>Results</title><p>[IMAGE-ONLY FORMULA BLOCK UNREADABLE]</p></sec></body></article>\n",
            encoding="utf-8",
        )
        work_mixed = tmp_dir / "work_mixed"
        out_mixed = tmp_dir / "out_mixed"
        rc_mp, _, err_mp = run_studio(["prep", "--input-dir", str(in_mixed), "--work-dir", str(work_mixed)])
        assert rc_mp == 0, f"mixed prep 失败: {err_mp}"
        cb_mixed = load_json(work_mixed / "case_brief.json")
        assert any("pdf_" in w for w in cb_mixed["ingest_warnings"]), f"应记录伪 PDF 降级警告: {cb_mixed['ingest_warnings']}"

        tpl_mixed = load_json(work_mixed / "draft.template.json")
        # 填充正常段落，并将图片公式段落诚实标为 untranslatable
        for p in tpl_mixed["paragraphs"]:
            if "Catalyst Screening" in p["source_text"]:
                p["target_text"] = "催化剂筛选研究"
                p["rationale"] = "标题直译"
            elif "92.4%" in p["source_text"]:
                p["target_text"] = "该催化剂在 450 K 下实现了 92.4% 的选择性 [3]。"
                p["rationale"] = "保留 450 K、92.4% 与 [3]"
            elif p["source_text"] == "Results":
                p["target_text"] = "结果"
                p["rationale"] = "标准章节名"
            else:
                p["status"] = "untranslatable"
                p["target_text"] = ""
                p["needs_manual_review"] = True
                p["rationale"] = "原文仅为不可读图片公式占位，无文本层。"
                tpl_mixed["uncertainties"].append(
                    {
                        "paragraph_id": p["paragraph_id"],
                        "source_span": p["source_text"],
                        "candidate_translations": [],
                        "chosen": "",
                        "reason": "原稿该段为纯图片公式且无文字层，需人工对照原始图片补录。",
                        "manual_review_needed": True,
                    }
                )
        draft_mixed_path = tmp_dir / "draft_mixed.json"
        save_json(draft_mixed_path, tpl_mixed)
        rc_mb, out_mb, err_mb = run_studio([
            "build", "--work-dir", str(work_mixed), "--out-dir", str(out_mixed),
            "--draft", str(draft_mixed_path), "--mode", "final",
        ])
        assert rc_mb == 0, f"显式不可译诚实降级应返回 0，实际 {rc_mb}: {out_mb} {err_mb}"
        res_mixed = load_json(out_mixed / "result.json")
        assert res_mixed["status"] == "partial", f"含不可译段与扫描 PDF 应诚实返回 partial，实际 {res_mixed['status']}"
        assert len(res_mixed["limits"]) >= 1
        results["mixed_xml_pdf_status"] = res_mixed["status"]

    return results


# ---------------------------------------------------------------------------
# Test 4: 提交包纯文本/体积/元信息/安全合规审计
# ---------------------------------------------------------------------------


def test_submission_package_hygiene() -> Dict[str, Any]:
    forbidden_exts = {".pdf", ".docx", ".pptx", ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".tar", ".gz", ".pyc", ".pyo", ".exe", ".dll", ".so"}
    secret_re = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY)")

    files: List[Path] = []
    total_bytes = 0
    for p in sorted(SKILL_ROOT.rglob("*")):
        assert not p.is_symlink(), f"禁止 symlink: {p}"
        if p.is_dir():
            assert p.name != "__pycache__", f"提交目录不得残留 __pycache__: {p}"
            continue
        files.append(p)
        raw = p.read_bytes()
        size = len(raw)
        total_bytes += size
        assert p.suffix.lower() not in forbidden_exts, f"禁止二进制或非文本扩展名: {p}"
        assert b"\x00" not in raw, f"检测到空字节（疑似二进制文件）: {p}"
        assert size <= 500 * 1024, f"单文件超过 500KB: {p} ({size} bytes)"
        text = raw.decode("utf-8")
        assert not secret_re.search(text), f"检测到疑似敏感凭据模式: {p}"

    assert 1 <= len(files) <= 50, f"文件数超限: {len(files)} (上限 50)"
    assert total_bytes <= 2 * 1024 * 1024, f"总大小超过 2MB: {total_bytes} bytes"

    # 检查 SKILL.md 规范
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_md.splitlines()
    assert 85 <= len(skill_lines) <= 130, f"SKILL.md 行数应在 90-125 行附近，当前 {len(skill_lines)}"
    assert skill_md.startswith("---\n"), "SKILL.md 缺少 YAML frontmatter"
    fm_end = skill_md.find("\n---\n", 4)
    assert fm_end > 0, "SKILL.md YAML frontmatter 未闭合"
    fm = skill_md[4:fm_end]
    assert "name:" in fm and "description:" in fm, "frontmatter 必须含 name 与 description"
    assert "Use when:" in fm and "NOT for:" in fm, "description 必须清晰包含 Use when: 与 NOT for:"

    # 检查 GITHUB_URL.txt
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert len(gh_lines) >= 2
    assert gh_lines[0].startswith("https://github.com/"), f"GITHUB_URL.txt 第一行应为公开 GitHub URL: {gh_lines[0]}"
    assert gh_lines[1].strip() == "SKILL.md", f"GITHUB_URL.txt 第二行应为 SKILL.md: {gh_lines[1]}"

    # 检查 SUBMISSION.md
    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("好任务", "好作品", "好效果"):
        assert heading in sub_md, f"SUBMISSION.md 缺少必备章节：{heading}"

    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "skill_md_lines": len(skill_lines),
    }


def main() -> int:
    report: Dict[str, Any] = {}
    tests = [
        ("1_positive_pipeline", test_positive_pipeline),
        ("2_adversarial_guardrails", test_adversarial_guardrails),
        ("3_degradation_and_contract", test_degradation_and_dynamic_contract),
        ("4_submission_package_hygiene", test_submission_package_hygiene),
    ]
    for name, fn in tests:
        res = fn()
        report[name] = {"status": "PASS", "detail": res}
        print(f"[PASS] {name}: {json.dumps(res, ensure_ascii=False)}")

    print("\nALL SELF-TESTS PASSED (4/4).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
