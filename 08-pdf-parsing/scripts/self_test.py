#!/usr/bin/env python3
"""
科研 PDF 文档解析 Skill 全量自测套件 (scripts/self_test.py)
使用 tempfile.TemporaryDirectory 在隔离临时目录运行：
1. 完整正向链路 (prep -> read -> build draft -> build final)
2. 真实二进制多页双栏 PDF 生成与解析
3. 5 项对抗性负例护栏阻断校验
4. 异常降级 (空输入/加密PDF/损坏PDF/扫描+乱码+图片表混合文档) 与动态契约映射
5. 提交包合规检查 (纯 UTF-8 文本、无二进制、无 symlink、<=50 文件、<=2MB)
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
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
MINIMAL_EXAMPLE = SKILL_ROOT / "examples" / "minimal_example"


def run_studio(args: List[str]) -> Tuple[int, Dict[str, Any], str]:
    proc = subprocess.run(
        [sys.executable, str(STUDIO_PY), *args],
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
        except json.JSONDecodeError:
            parsed = {"raw_stdout": stdout}
    return proc.returncode, parsed, proc.stderr.strip()


def build_minimal_real_pdf(pages_ops: List[str]) -> bytes:
    """用纯标准库构造一份合法的真实多页 %PDF-1.4 二进制文件，仅在临时目录测试使用。"""
    objects: List[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Helvetica Font
    page_obj_ids = [4 + 2 * i for i in range(len(pages_ops))]
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids_str}] /Count {len(pages_ops)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for i, stream_str in enumerate(pages_ops):
        content_id = 4 + 2 * i + 1
        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        stream_bytes = stream_str.encode("latin-1")
        content_dict = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        objects.append(page_dict)
        objects.append(content_dict)

    out = bytearray(b"%PDF-1.4\n")
    offsets: List[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def test_1_positive_end_to_end() -> None:
    """正向测试 A：双栏 XY-Cut + 页眉页脚剥离 + 跨页续表合并 + 章节树 + 公式保真 + 动态契约映射。"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir = tmp_path / "input"
        work_dir = tmp_path / "work"
        out_dir = tmp_path / "output"
        in_dir.mkdir()
        for fname in ("case.json", "task.md", "sample_paper.layout.json"):
            shutil.copy2(MINIMAL_EXAMPLE / fname, in_dir / fname)

        rc, res_prep, err = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0 and res_prep.get("ok") is True, f"prep 失败: rc={rc}, res={res_prep}, err={err}"
        for wf in ("ingest_brief.md", "case_brief.json", "work_index.json", "draft.template.json"):
            assert (work_dir / wf).exists(), f"缺少工作文件: {wf}"

        # 测试 read 分页/过滤检索
        rc_r, res_r, _ = run_studio(["read", "--work-dir", str(work_dir), "--page", "1", "--type", "equation"])
        assert rc_r == 0 and res_r.get("total_matched") == 1, f"read 检索公式失败: {res_r}"

        # 先运行 draft 模式
        draft_src = MINIMAL_EXAMPLE / "draft_example.json"
        rc_d, res_d, err_d = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(draft_src), "--mode", "draft",
        ])
        assert rc_d == 0 and res_d.get("passed") is True, f"draft build 失败: {res_d} {err_d}"

        # 再运行 final 模式
        rc_f, res_f, err_f = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--draft", str(draft_src), "--mode", "final",
        ])
        assert rc_f == 0 and res_f.get("passed") is True, f"final build 失败: {res_f} {err_f}"

        for art in ("result.json", "parsed_document.md", "structure.json", "tables.json"):
            assert (out_dir / art).exists(), f"缺少交付文件: {art}"

        result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        md_text = (out_dir / "parsed_document.md").read_text(encoding="utf-8")

        # 1) 状态与动态契约字段校验
        assert result["case_id"] == "demo-reading-01-minimal"
        assert result["status"] == "success"
        for req_f in ("case_id", "status", "summary", "parsed_sections", "extracted_tables", "equations", "provenance_map", "uncertainty"):
            assert req_f in result, f"缺失契约必填字段: {req_f}"

        # 2) 双栏阅读顺序严格校验（左栏全部早于右栏，通栏标题摘要最早）
        texts_p1 = [b["text"] for b in result["blocks"] if b["page"] == 1]
        idx_title = next(i for i, t in enumerate(texts_p1) if "Layout-Aware Multi-Column" in t)
        idx_abs = next(i for i, t in enumerate(texts_p1) if t.startswith("Abstract:"))
        idx_l1 = next(i for i, t in enumerate(texts_p1) if "Left column paragraph one" in t)
        idx_l2 = next(i for i, t in enumerate(texts_p1) if "Left column paragraph two" in t)
        idx_eq = next(i for i, t in enumerate(texts_p1) if "α_i = β^2" in t)
        idx_r1 = next(i for i, t in enumerate(texts_p1) if "2. Experimental Results" in t)
        idx_r2 = next(i for i, t in enumerate(texts_p1) if "Right column paragraph one" in t)
        assert idx_title < idx_abs < idx_l1 < idx_l2 < idx_eq < idx_r1 < idx_r2, (
            f"双栏顺序错乱: title={idx_title}, abs={idx_abs}, l1={idx_l1}, l2={idx_l2}, eq={idx_eq}, r1={idx_r1}, r2={idx_r2}"
        )

        # 3) 重复页眉页脚剥离校验
        assert len(result["headers_footers"]) == 4, f"应剥离 4 条页眉页脚，实际: {len(result['headers_footers'])}"
        assert "Journal of Computational Layout Analysis" not in md_text, "页眉泄露到 parsed_document.md"
        assert "Page 1 of 2" not in md_text and "Page 2 of 2" not in md_text, "页脚页码泄露到正文"
        assert len(result["footnotes"]) == 1 and "Corresponding author" in result["footnotes"][0]["text"]

        # 4) 章节层级树校验
        sec_map = {s["number"] or s["title"]: s for s in result["sections"]}
        assert "1" in sec_map and "1.1" in sec_map and "2" in sec_map and "3" in sec_map and "References" in sec_map
        assert sec_map["1.1"]["parent_id"] == sec_map["1"]["section_id"], "1.1 未正确挂载到父章节 1"
        assert len(result["references"]) == 2, f"参考文献应拆分 2 条，实际 {len(result['references'])}"

        # 5) 跨页续表合并与重复表头去重校验
        assert len(result["tables"]) == 1, f"跨页续表应合并为 1 张表，实际 {len(result['tables'])}"
        t1 = result["tables"][0]
        assert t1["continuation_merged"] is True
        assert t1["pages"] == [1, 2]
        assert len(t1["bboxes"]) == 2
        assert len(t1["rows"]) == 3, f"重复表头去重后应有 3 条数据行，实际 {len(t1['rows'])}"

        # 6) 公式与全量 bbox 锚点校验
        assert len(result["equations"]) == 1
        assert result["equations"][0]["equation_number"] == "(1)"
        assert "\\alpha_i" in (result["equations"][0]["latex"] or "")
        for b in result["blocks"]:
            assert isinstance(b["page"], int) and b["page"] >= 1
            assert isinstance(b["bbox"], list) and len(b["bbox"]) == 4


def test_2_real_binary_pdf_parsing() -> None:
    """正向测试 B：在临时目录生成真实 %PDF-1.4 双栏多页文件，端到端解析并检测页码跳号异常。"""
    p1_stream = "\n".join([
        "BT /F1 8 Tf 1 0 0 1 60 760 Tm (IEEE Transactions on Science Parsing) Tj ET",
        "BT /F1 15 Tf 1 0 0 1 70 710 Tm (Real Binary PDF Two-Column Test Paper) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 60 620 Tm (1. Introduction) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 60 590 Tm (Left column first sentence on page one.) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 60 540 Tm (Left column second sentence on page one.) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 330 620 Tm (2. Methods) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 330 590 Tm (Right column first sentence on page one.) Tj ET",
        "BT /F1 8 Tf 1 0 0 1 280 28 Tm (Page 1) Tj ET",
    ])
    p2_stream = "\n".join([
        "BT /F1 8 Tf 1 0 0 1 60 760 Tm (IEEE Transactions on Science Parsing) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 60 660 Tm (3. Results) Tj ET",
        "BT /F1 10 Tf 1 0 0 1 60 630 Tm (Summary findings on the second page.) Tj ET",
        "BT /F1 8 Tf 1 0 0 1 280 28 Tm (Page 3) Tj ET",
    ])
    pdf_bytes = build_minimal_real_pdf([p1_stream, p2_stream])

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        (in_dir / "real_sample.pdf").write_bytes(pdf_bytes)
        (in_dir / "case.json").write_text(json.dumps({"case_id": "real-pdf-binary-01"}), encoding="utf-8")
        (in_dir / "task.md").write_text("Parse the real binary two-column PDF.", encoding="utf-8")

        rc, prep_out, err = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0 and prep_out.get("ok") is True, f"真实 PDF prep 失败: {prep_out} {err}"

        rc_f, fin_out, err_f = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "final"
        ])
        assert rc_f == 0 and fin_out.get("passed") is True, f"真实 PDF build 失败: {fin_out} {err_f}"

        result = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert len(result["headers_footers"]) >= 4, "真实 PDF 重复页眉页脚应被剥离"
        p1_texts = [b["text"] for b in result["blocks"] if b["page"] == 1]
        l_idx = next(i for i, t in enumerate(p1_texts) if "Left column second" in t)
        r_idx = next(i for i, t in enumerate(p1_texts) if "Right column first" in t)
        assert l_idx < r_idx, f"真实二进制 PDF 双栏排序错误: {p1_texts}"
        anom_codes = {a["code"] for a in result["anomalies"]}
        assert "page_number_anomaly" in anom_codes, f"未检测到页码跳号异常 (Page 1 -> Page 3): {anom_codes}"


def test_3_adversarial_negative_gates() -> None:
    """对抗性负例测试：验证 5 大硬门禁在 --mode final 下严格阻断。"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        for fname in ("case.json", "task.md", "sample_paper.layout.json"):
            shutil.copy2(MINIMAL_EXAMPLE / fname, in_dir / fname)

        rc, _, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0
        work_index = json.loads((work_dir / "work_index.json").read_text(encoding="utf-8"))
        para_id = next(b["block_id"] for b in work_index["blocks"] if b["type"] == "paragraph")
        eq_block_id = next(b["block_id"] for b in work_index["blocks"] if b["type"] == "equation")

        # 负例 3A: 页眉页脚泄露进正文 -> 必须报 HEADER_FOOTER_LEAK
        draft_3a = work_dir / "draft_3a.json"
        draft_3a.write_text(json.dumps({
            "block_edits": [{
                "block_id": para_id,
                "text": "Journal of Computational Layout Analysis, Vol. 18 (2026) leaked inside body text.",
            }]
        }), encoding="utf-8")
        rc_a, out_a, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir / "3a"),
            "--draft", str(draft_3a), "--mode", "final",
        ])
        codes_a = {f["code"] for f in out_a.get("actionable_fixes", [])}
        assert rc_a != 0 and "HEADER_FOOTER_LEAK" in codes_a, f"负例 3A 未阻断页眉泄露: rc={rc_a}, out={out_a}"

        # 负例 3B: 非法 bbox 或越界页码 -> 必须报 INVALID_BBOX_OR_PAGE
        draft_3b = work_dir / "draft_3b.json"
        draft_3b.write_text(json.dumps({
            "block_edits": [{
                "block_id": para_id,
                "page": 99,
                "bbox": [400.0, 200.0, 100.0, 250.0],
            }]
        }), encoding="utf-8")
        rc_b, out_b, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir / "3b"),
            "--draft", str(draft_3b), "--mode", "final",
        ])
        codes_b = {f["code"] for f in out_b.get("actionable_fixes", [])}
        assert rc_b != 0 and "INVALID_BBOX_OR_PAGE" in codes_b, f"负例 3B 未阻断非法坐标/页码: rc={rc_b}, out={out_b}"

        # 负例 3C: 无来源幻觉新增块 -> 必须报 UNGROUNDED_CONTENT
        draft_3c = work_dir / "draft_3c.json"
        draft_3c.write_text(json.dumps({
            "added_blocks": [{
                "page": 1,
                "bbox": [50.0, 500.0, 290.0, 540.0],
                "text": "Fabricated experimental result claiming 99.99% accuracy.",
            }]
        }), encoding="utf-8")
        rc_c, out_c, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir / "3c"),
            "--draft", str(draft_3c), "--mode", "final",
        ])
        codes_c = {f["code"] for f in out_c.get("actionable_fixes", [])}
        assert rc_c != 0 and "UNGROUNDED_CONTENT" in codes_c, f"负例 3C 未阻断无来源幻觉内容: rc={rc_c}, out={out_c}"

        # 负例 3D: 公式希腊字母/数值漂移 -> 必须报 FORMULA_SYMBOL_DRIFT
        draft_3d = work_dir / "draft_3d.json"
        draft_3d.write_text(json.dumps({
            "block_edits": [{
                "block_id": eq_block_id,
                "text": "a_i = b^3 + sum x_j (9)",
            }]
        }), encoding="utf-8")
        rc_d, out_d, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir / "3d"),
            "--draft", str(draft_3d), "--mode", "final",
        ])
        codes_d = {f["code"] for f in out_d.get("actionable_fixes", [])}
        assert rc_d != 0 and "FORMULA_SYMBOL_DRIFT" in codes_d, f"负例 3D 未阻断公式符号篡改: rc={rc_d}, out={out_d}"


def test_4_degradation_and_honest_status() -> None:
    """异常降级与动态契约测试：空输入、加密PDF、损坏PDF、混合扫描/乱码/图片表文档与 HONEST_STATUS_GATE。"""
    # 4A: 空输入 + 自定义契约枚举映射
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({
            "case_id": "empty-case-01",
            "output_contract": {
                "required_fields": ["case_id", "status", "uncertainty", "custom_note"],
                "status_enum": ["completed", "partial_success", "failed"],
            },
        }), encoding="utf-8")

        rc, _, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0
        rc_f, out_f, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir),
            "--extra-fields", json.dumps({"custom_note": "No PDF found in /input"}),
            "--mode", "final",
        ])
        assert rc_f == 0 and out_f.get("status") == "failed", f"空输入动态枚举映射异常: {out_f}"
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert res["custom_note"] == "No PDF found in /input"
        assert any(a["code"] == "missing_input_pdf" for a in res["anomalies"])

    # 4B: 加密 PDF 检测与诚实拒答
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({"case_id": "encrypted-01"}), encoding="utf-8")
        (in_dir / "secret.pdf").write_bytes(
            b"%PDF-1.5\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R /Encrypt 5 0 R >>\n%%EOF\n"
        )
        rc, _, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0
        rc_f, out_f, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "final"
        ])
        assert rc_f == 0 and out_f.get("status") == "refused", f"加密 PDF 应诚实拒答: {out_f}"
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert any(a["code"] == "encrypted_pdf" for a in res["anomalies"])

    # 4C: 损坏 PDF 检测
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({"case_id": "corrupted-01"}), encoding="utf-8")
        (in_dir / "broken.pdf").write_bytes(b"NOT_A_VALID_PDF_HEADER_DATA_1234567890")
        rc, _, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0
        rc_f, out_f, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "final"
        ])
        assert rc_f == 0 and out_f.get("status") == "refused"
        res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        assert any(a["code"] == "corrupted_pdf" for a in res["anomalies"])

    # 4D: 混合异常文档（乱码字体 + 图片型表格 + 不可读扫描页）-> 自动降级 partial + 阻断虚报 success 与编造不可读页
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        in_dir, work_dir, out_dir = tmp_path / "in", tmp_path / "work", tmp_path / "out"
        in_dir.mkdir()
        (in_dir / "case.json").write_text(json.dumps({"case_id": "mixed-anomaly-01"}), encoding="utf-8")
        mixed_layout = {
            "pages": [
                {
                    "page": 1, "width": 612.0, "height": 792.0,
                    "blocks": [
                        {"bbox": [60, 60, 550, 90], "text": "Mixed Anomaly Document", "font_size": 15.0, "is_bold": True},
                        {"bbox": [60, 120, 550, 160], "text": "Normal readable paragraph on page one.", "font_size": 10.0},
                        {"bbox": [60, 180, 550, 220], "text": "Garbled font (cid:12)(cid:19)(cid:44) \ufffd\ufffd\ufffd sample.", "font_size": 10.0},
                        {"bbox": [60, 250, 550, 270], "text": "Table 1. Image-only experimental summary.", "font_size": 9.5, "is_bold": True},
                    ],
                    "tables": [],
                    "images": [{"bbox": [60, 275, 550, 480], "coverage": 0.22}],
                },
                {
                    "page": 2, "width": 612.0, "height": 792.0,
                    "blocks": [],
                    "tables": [],
                    "images": [{"bbox": [10, 10, 602, 782], "coverage": 0.94}],
                },
            ]
        }
        (in_dir / "mixed.layout.json").write_text(json.dumps(mixed_layout, ensure_ascii=False), encoding="utf-8")
        rc, _, _ = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert rc == 0

        # 尝试虚报 success 必须被 HONEST_STATUS_GATE 拦截
        fake_ok_draft = work_dir / "fake_ok.json"
        work_index = json.loads((work_dir / "work_index.json").read_text(encoding="utf-8"))
        unreadable_id = next(b["block_id"] for b in work_index["blocks"] if b["type"] == "unreadable")
        fake_ok_draft.write_text(json.dumps({
            "status_override": "success",
            "block_edits": [{"block_id": unreadable_id, "text": "Guessed scan text without OCR."}],
        }), encoding="utf-8")
        rc_bad, out_bad, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir / "bad"),
            "--draft", str(fake_ok_draft), "--mode", "final",
        ])
        bad_codes = {f["code"] for f in out_bad.get("actionable_fixes", [])}
        assert rc_bad != 0 and "HONEST_STATUS_GATE" in bad_codes and "UNGROUNDED_CONTENT" in bad_codes, (
            f"未拦截虚报 success 或编造扫描页: {out_bad}"
        )

        # 诚实运行则通过且状态为 partial
        rc_ok, out_ok, _ = run_studio([
            "build", "--work-dir", str(work_dir), "--out-dir", str(out_dir / "good"), "--mode", "final"
        ])
        assert rc_ok == 0 and out_ok.get("status") == "partial", f"混合异常文档应降级为 partial: {out_ok}"
        res_good = json.loads((out_dir / "good" / "result.json").read_text(encoding="utf-8"))
        anom_codes = {a["code"] for a in res_good["anomalies"]}
        assert {"garbled_font_encoding", "scan_no_text_layer", "image_table_or_equation_suspected"}.issubset(anom_codes), (
            f"缺失预期异常代码: {anom_codes}"
        )


def test_5_package_hygiene_and_compliance() -> None:
    """提交包合规检查：纯 UTF-8 文本、无二进制、无 symlink、<=50 文件、单文件 <=500KB、总大小 <=2MB。"""
    forbidden_exts = {".pdf", ".docx", ".pptx", ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".pyc", ".exe", ".dll"}
    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})")

    files: List[Path] = []
    total_bytes = 0
    for root, dirs, fnames in os.walk(SKILL_ROOT):
        # 禁止出现 __pycache__ 或 symlink
        assert "__pycache__" not in dirs, f"提交包内发现 __pycache__: {root}"
        for d in dirs:
            dp = Path(root) / d
            assert not dp.is_symlink(), f"禁止 symlink 目录: {dp}"
        for fn in fnames:
            fp = Path(root) / fn
            assert not fp.is_symlink(), f"禁止 symlink 文件: {fp}"
            assert fp.suffix.lower() not in forbidden_exts, f"禁止提交二进制文件: {fp}"
            raw = fp.read_bytes()
            assert b"\x00" not in raw, f"文件含 NUL 字节（疑似二进制）: {fp}"
            text = raw.decode("utf-8")  # 必须合法 UTF-8
            assert not secret_re.search(text), f"检测到疑似敏感凭据: {fp}"
            size = len(raw)
            assert size <= 500 * 1024, f"单文件超过 500KB: {fp} ({size}B)"
            total_bytes += size
            files.append(fp)

    assert len(files) <= 50, f"文件数超过 50: {len(files)}"
    assert total_bytes <= 2 * 1024 * 1024, f"提交包总大小超过 2MB: {total_bytes}B"

    # SKILL.md 规范检查
    skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_lines = skill_md.splitlines()
    assert 90 <= len(skill_lines) <= 125, f"SKILL.md 行数需在 90-125 行之间，当前为 {len(skill_lines)} 行"
    assert skill_md.startswith("---\n") and "\nname:" in skill_md and "\ndescription:" in skill_md
    assert "Use when:" in skill_md and "NOT for:" in skill_md

    # GITHUB_URL.txt 与 SUBMISSION.md 检查
    gh_lines = [ln.strip() for ln in (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(gh_lines) >= 2 and gh_lines[0].startswith("https://github.com/"), f"GITHUB_URL.txt 格式不规范: {gh_lines}"
    assert gh_lines[1] == "SKILL.md"

    sub_md = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("好任务", "好作品", "好效果"):
        assert heading in sub_md, f"SUBMISSION.md 缺少必需板块: {heading}"


def main() -> int:
    tests = [
        ("1. Positive E2E (XY-Cut + HF Strip + ContTable + Tree + Formula)", test_1_positive_end_to_end),
        ("2. Real Binary Multi-Page Two-Column PDF + Page Number Anomaly", test_2_real_binary_pdf_parsing),
        ("3. Adversarial Negative Gates (4+ Blocking Guards)", test_3_adversarial_negative_gates),
        ("4. Degradation Matrix + Dynamic Contract + Honest Status Gate", test_4_degradation_and_honest_status),
        ("5. Submission Package Hygiene & UTF-8 Compliance", test_5_package_hygiene_and_compliance),
    ]
    print(f"Running self_test for Skill at: {SKILL_ROOT}")
    for label, fn in tests:
        fn()
        print(f"  [PASS] {label}")
    print(f"\nALL {len(tests)}/{len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
