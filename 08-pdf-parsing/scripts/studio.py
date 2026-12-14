#!/usr/bin/env python3
"""
科研 PDF 文档解析核心引擎 (Research PDF Parsing Studio)
纯 Python 3.9+ 标准库实现全部版面分析、XY-Cut 排栏、页眉页脚剥离、
章节层级树、跨页续表合并、公式符号保真核验、异常诊断与动态契约映射；
运行时自动探测并优先调用 fitz / pdfplumber / pdftotext / pypdf / tesseract。
"""

from __future__ import annotations

import argparse
import collections
import copy
import datetime
import importlib.util
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# 常量与受控词表
# ---------------------------------------------------------------------------

GREEK_CHARS = set("αβγδεζηθικλμνξοπρσςτυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩϵϑϕϖϱ")
MATH_OPERATORS = set("±×÷≤≥≠≈≡∝∞∑∏∫∮∂∇√∛∈∉∋⊂⊃⊆⊇∪∩∧∨¬⇒⇔→←↔∀∃⊥∥∠°′″·⋅⊗⊕")
SYMBOL_FONT_MAP = {
    "a": "α", "b": "β", "g": "γ", "d": "δ", "e": "ε", "z": "ζ", "h": "η",
    "q": "θ", "i": "ι", "k": "κ", "l": "λ", "m": "μ", "n": "ν", "x": "ξ",
    "p": "π", "r": "ρ", "s": "σ", "t": "τ", "u": "υ", "f": "φ", "c": "χ",
    "y": "ψ", "w": "ω", "G": "Γ", "D": "Δ", "Q": "Θ", "L": "Λ", "X": "Ξ",
    "P": "Π", "S": "Σ", "F": "Φ", "Y": "Ψ", "W": "Ω",
}
LATEX_GREEK_TO_CHAR = {
    "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ",
    "\\epsilon": "ε", "\\varepsilon": "ε", "\\zeta": "ζ", "\\eta": "η",
    "\\theta": "θ", "\\iota": "ι", "\\kappa": "κ", "\\lambda": "λ",
    "\\mu": "μ", "\\nu": "ν", "\\xi": "ξ", "\\pi": "π", "\\rho": "ρ",
    "\\sigma": "σ", "\\tau": "τ", "\\upsilon": "υ", "\\phi": "φ",
    "\\varphi": "φ", "\\chi": "χ", "\\psi": "ψ", "\\omega": "ω",
    "\\Gamma": "Γ", "\\Delta": "Δ", "\\Theta": "Θ", "\\Lambda": "Λ",
    "\\Xi": "Ξ", "\\Pi": "Π", "\\Sigma": "Σ", "\\Phi": "Φ",
    "\\Psi": "Ψ", "\\Omega": "Ω",
}

STANDARD_SECTIONS = {
    "abstract", "introduction", "background", "related work", "literature review",
    "methodology", "methods", "materials and methods", "method", "approach",
    "experimental setup", "experiments", "experiment", "evaluation", "results",
    "results and discussion", "discussion", "limitations", "conclusion",
    "conclusions", "concluding remarks", "acknowledgments", "acknowledgements",
    "funding", "references", "bibliography", "appendix", "supplementary material",
    "摘要", "引言", "绪论", "相关工作", "研究背景", "方法", "研究方法", "材料与方法",
    "实验", "实验设置", "实验结果", "结果与讨论", "讨论", "局限性", "结论", "总结",
    "致谢", "参考文献", "附录",
}

DEGRADING_ANOMALY_CODES = {
    "scan_no_text_layer",
    "ocr_low_confidence",
    "garbled_font_encoding",
    "image_table_or_equation_suspected",
    "backend_fallback",
}
REFUSAL_ANOMALY_CODES = {
    "missing_input_pdf",
    "encrypted_pdf",
    "corrupted_pdf",
}

VALID_BLOCK_TYPES = {
    "title", "author", "affiliation", "abstract", "keywords",
    "section_heading", "paragraph", "figure_caption", "table_caption",
    "equation", "footnote", "reference", "header", "footer", "unreadable",
}


# ---------------------------------------------------------------------------
# 基础 IO 与原子写入
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, path)


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def read_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not path.exists():
        return None, f"file_not_found: {path}"
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text), None
    except Exception as exc:
        return None, f"json_parse_error: {exc}"


def round_bbox(bbox: Sequence[float]) -> List[float]:
    return [round(float(v), 2) for v in bbox[:4]]


def valid_bbox_geometry(
    bbox: Any, page_w: Optional[float] = None, page_h: Optional[float] = None
) -> Tuple[bool, str]:
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return False, "bbox 必须为 4 元数值列表 [x0, y0, x1, y1]"
    try:
        x0, y0, x1, y1 = [float(v) for v in bbox]
    except (TypeError, ValueError):
        return False, "bbox 坐标包含非数值元素"
    if any(math.isnan(v) or math.isinf(v) for v in (x0, y0, x1, y1)):
        return False, "bbox 包含 NaN 或 Inf"
    if x1 < x0 or y1 < y0:
        return False, f"bbox 逆序: [{x0}, {y0}, {x1}, {y1}]"
    if x0 < -20.0 or y0 < -20.0:
        return False, f"bbox 含明显负坐标: [{x0}, {y0}, {x1}, {y1}]"
    if page_w and x1 > page_w + 30.0:
        return False, f"bbox x1={x1} 超出页宽 {page_w}"
    if page_h and y1 > page_h + 30.0:
        return False, f"bbox y1={y1} 超出页高 {page_h}"
    return True, ""


# ---------------------------------------------------------------------------
# 工具环境探测与契约解析
# ---------------------------------------------------------------------------

def probe_tools() -> Dict[str, Any]:
    py_pkgs = {}
    for mod in ("fitz", "pdfplumber", "pypdf", "PyPDF2", "pytesseract", "PIL"):
        py_pkgs[mod] = importlib.util.find_spec(mod) is not None
    cli_tools = {}
    for cmd in ("pdftotext", "pdftoppm", "pdfinfo", "tesseract"):
        cli_tools[cmd] = shutil.which(cmd)
    return {
        "python_version": sys.version.split()[0],
        "python_packages": py_pkgs,
        "cli_tools": cli_tools,
    }


def extract_contract_info(case_data: Optional[Dict[str, Any]], task_text: str) -> Dict[str, Any]:
    case_data = case_data if isinstance(case_data, dict) else {}
    case_id = (
        case_data.get("case_id")
        or case_data.get("id")
        or case_data.get("caseId")
        or "unknown_case"
    )
    contract = (
        case_data.get("output_contract")
        or case_data.get("output_schema")
        or case_data.get("contract")
        or {}
    )
    required_fields: List[str] = []
    field_types: Dict[str, str] = {}
    status_enum: List[str] = []

    def _collect_schema(obj: Any) -> None:
        if not isinstance(obj, dict):
            return
        for key in ("required_fields", "required"):
            val = obj.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item not in required_fields:
                        required_fields.append(item)
        props = obj.get("properties")
        if isinstance(props, dict):
            for k, spec in props.items():
                if isinstance(spec, dict):
                    if "type" in spec and isinstance(spec["type"], str):
                        field_types[k] = spec["type"]
                    if k == "status" and isinstance(spec.get("enum"), list):
                        for st in spec["enum"]:
                            if isinstance(st, str) and st not in status_enum:
                                status_enum.append(st)
        fields_obj = obj.get("fields")
        if isinstance(fields_obj, dict):
            for k, spec in fields_obj.items():
                if isinstance(spec, dict):
                    if spec.get("required") and k not in required_fields:
                        required_fields.append(k)
                    if isinstance(spec.get("type"), str):
                        field_types[k] = spec["type"]
                    if k == "status" and isinstance(spec.get("enum"), list):
                        for st in spec["enum"]:
                            if isinstance(st, str) and st not in status_enum:
                                status_enum.append(st)
        for key in ("status_enum", "allowed_statuses", "status_values"):
            val = obj.get(key)
            if isinstance(val, list):
                for st in val:
                    if isinstance(st, str) and st not in status_enum:
                        status_enum.append(st)
        for subkey in ("schema", "json_schema", "result_schema", "result_json"):
            if isinstance(obj.get(subkey), dict):
                _collect_schema(obj[subkey])

    _collect_schema(contract)
    if isinstance(case_data.get("required_fields"), list):
        for item in case_data["required_fields"]:
            if isinstance(item, str) and item not in required_fields:
                required_fields.append(item)

    if not status_enum:
        status_enum = ["success", "partial", "unverifiable", "refused"]

    return {
        "case_id": str(case_id),
        "required_fields": required_fields,
        "field_types": field_types,
        "status_enum": status_enum,
        "raw_contract": contract,
        "task_excerpt": task_text[:1200],
    }


def align_status_to_enum(canonical_status: str, status_enum: Sequence[str]) -> str:
    if not status_enum:
        return canonical_status
    lower_map = {s.lower(): s for s in status_enum}
    if canonical_status.lower() in lower_map:
        return lower_map[canonical_status.lower()]
    synonym_groups = {
        "success": ["success", "ok", "completed", "complete", "passed", "done"],
        "partial": ["partial", "partial_success", "partially_completed", "degraded", "warning"],
        "unverifiable": ["unverifiable", "uncertain", "inconclusive", "partial", "refused"],
        "refused": ["refused", "failed", "error", "rejected", "unreadable", "unverifiable", "partial"],
    }
    for candidate in synonym_groups.get(canonical_status, [canonical_status]):
        if candidate in lower_map:
            return lower_map[candidate]
    return status_enum[0]


# ---------------------------------------------------------------------------
# PDF 二进制诊断与纯标准库原生 PDF 解析器
# ---------------------------------------------------------------------------

def inspect_pdf_binary(pdf_path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "path": str(pdf_path),
        "name": pdf_path.name,
        "size_bytes": 0,
        "valid_header": False,
        "has_eof": False,
        "encrypted": False,
        "estimated_pages": 0,
        "error": None,
    }
    if not pdf_path.exists():
        info["error"] = "file_not_found"
        return info
    try:
        raw = pdf_path.read_bytes()
    except Exception as exc:
        info["error"] = f"read_error: {exc}"
        return info
    info["size_bytes"] = len(raw)
    if len(raw) < 16:
        info["error"] = "empty_or_truncated_file"
        return info
    header_pos = raw[:1024].find(b"%PDF-")
    info["valid_header"] = header_pos >= 0
    if not info["valid_header"]:
        info["error"] = "missing_pdf_header"
        return info
    info["has_eof"] = b"%%EOF" in raw[-4096:]
    # 检查根 trailer / 字典中的 /Encrypt
    if re.search(rb"/Encrypt(?:\s+\d+\s+\d+\s+R|\s*<<)", raw):
        info["encrypted"] = True
    # 估算页面数量（排除 /Pages）
    pages_matches = re.findall(rb"/Type\s*/Page(?![a-zA-Z])", raw)
    info["estimated_pages"] = len(pages_matches)
    return info


def _decode_pdf_literal(raw_bytes: bytes) -> str:
    """解码 PDF 字符串字面量 (...)，支持常见转义与八进制。"""
    out = bytearray()
    i = 0
    n = len(raw_bytes)
    while i < n:
        ch = raw_bytes[i]
        if ch == 92 and i + 1 < n:  # backslash
            nxt = raw_bytes[i + 1]
            escapes = {
                ord("n"): 10, ord("r"): 13, ord("t"): 9,
                ord("b"): 8, ord("f"): 12, ord("("): 40,
                ord(")"): 41, ord("\\"): 92,
            }
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if 48 <= nxt <= 55:  # octal
                oct_digits = bytes([nxt])
                j = i + 2
                while j < min(i + 4, n) and 48 <= raw_bytes[j] <= 55:
                    oct_digits += bytes([raw_bytes[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
                continue
            out.append(nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    for enc in ("utf-8", "latin-1"):
        try:
            return out.decode(enc)
        except UnicodeDecodeError:
            continue
    return out.decode("utf-8", errors="replace")


def _decode_pdf_hex(hex_bytes: bytes) -> str:
    cleaned = re.sub(rb"\s+", b"", hex_bytes)
    if len(cleaned) % 2 == 1:
        cleaned += b"0"
    try:
        data = bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return ""
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16-be", errors="replace")
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le", errors="replace")
    for enc in ("utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _parse_pdf_content_stream(
    stream_bytes: bytes, page_num: int, page_w: float, page_h: float
) -> List[Dict[str, Any]]:
    """纯标准库解析 PDF 页面内容流中的 BT...ET 文本与 Tm/Td 坐标。"""
    blocks: List[Dict[str, Any]] = []
    # 分词解析流内文本操作
    try:
        text_stream = stream_bytes.decode("latin-1")
    except Exception:
        return blocks

    bt_segments = re.findall(r"BT(.*?)ET", text_stream, flags=re.DOTALL)
    for seg in bt_segments:
        cur_x, cur_y = 72.0, page_h - 72.0
        font_size = 10.0
        font_name = "F1"
        line_chunks: List[Tuple[float, float, float, str, str]] = []

        # 逐条匹配操作符
        token_re = re.compile(
            r"(?P<tf>/[A-Za-z0-9_+.-]+\s+[-+]?\d*\.?\d+\s+Tf)"
            r"|(?P<tm>[-+]?\d*\.?\d+\s+[-+]?\d*\.?\d+\s+[-+]?\d*\.?\d+\s+[-+]?\d*\.?\d+\s+[-+]?\d*\.?\d+\s+[-+]?\d*\.?\d+\s+Tm)"
            r"|(?P<td>[-+]?\d*\.?\d+\s+[-+]?\d*\.?\d+\s+T[dD])"
            r"|(?P<tj>\((?:\\.|[^\\()])*\)\s*Tj)"
            r"|(?P<hex_tj><[0-9A-Fa-f\s]+>\s*Tj)"
            r"|(?P<tj_arr>\[(?:[^\[\]]|\((?:\\.|[^\\()])*\))*\]\s*TJ)"
        )
        for m in token_re.finditer(seg):
            if m.group("tf"):
                parts = m.group("tf").split()
                font_name = parts[0].lstrip("/")
                try:
                    font_size = max(4.0, abs(float(parts[1])))
                except ValueError:
                    pass
            elif m.group("tm"):
                parts = m.group("tm").split()
                try:
                    cur_x = float(parts[4])
                    cur_y = float(parts[5])
                except ValueError:
                    pass
            elif m.group("td"):
                parts = m.group("td").split()
                try:
                    cur_x += float(parts[0])
                    cur_y += float(parts[1])
                except ValueError:
                    pass
            elif m.group("tj"):
                raw_lit = m.group("tj")
                inner = raw_lit[raw_lit.find("(") + 1 : raw_lit.rfind(")")]
                txt = _decode_pdf_literal(inner.encode("latin-1"))
                if txt.strip():
                    line_chunks.append((cur_x, cur_y, font_size, font_name, txt))
            elif m.group("hex_tj"):
                raw_hex = m.group("hex_tj")
                inner = raw_hex[raw_hex.find("<") + 1 : raw_hex.rfind(">")]
                txt = _decode_pdf_hex(inner.encode("latin-1"))
                if txt.strip():
                    line_chunks.append((cur_x, cur_y, font_size, font_name, txt))
            elif m.group("tj_arr"):
                arr = m.group("tj_arr")
                parts_txt: List[str] = []
                for sub in re.finditer(r"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>|[-+]?\d*\.?\d+", arr):
                    tok = sub.group(0)
                    if tok.startswith("("):
                        parts_txt.append(_decode_pdf_literal(tok[1:-1].encode("latin-1")))
                    elif tok.startswith("<"):
                        parts_txt.append(_decode_pdf_hex(tok[1:-1].encode("latin-1")))
                    else:
                        try:
                            if float(tok) < -180.0:
                                parts_txt.append(" ")
                        except ValueError:
                            pass
                txt = "".join(parts_txt)
                if txt.strip():
                    line_chunks.append((cur_x, cur_y, font_size, font_name, txt))

        if not line_chunks:
            continue
        # 将同一 BT 段中垂直紧密相邻且 x 接近的行合并为一个块
        grouped: List[List[Tuple[float, float, float, str, str]]] = []
        for item in line_chunks:
            if not grouped:
                grouped.append([item])
                continue
            prev = grouped[-1][-1]
            dy = abs(prev[1] - item[1])
            dx = abs(prev[0] - item[0])
            if dy <= max(prev[2], item[2]) * 1.8 and dx < 120.0:
                grouped[-1].append(item)
            else:
                grouped.append([item])

        for grp in grouped:
            xs = [g[0] for g in grp]
            ys_top = [max(0.0, page_h - g[1] - g[2]) for g in grp]
            ys_bot = [min(page_h, page_h - g[1] + g[2] * 0.25) for g in grp]
            max_w = max(len(g[4]) * g[2] * 0.52 for g in grp)
            x0 = max(0.0, min(xs))
            x1 = min(page_w, x0 + max(12.0, max_w))
            y0 = max(0.0, min(ys_top))
            y1 = min(page_h, max(ys_bot))
            text = "\n".join(g[4].strip() for g in grp if g[4].strip())
            if not text:
                continue
            avg_size = statistics.mean(g[2] for g in grp)
            blocks.append({
                "page": page_num,
                "bbox": round_bbox([x0, y0, max(x0 + 1.0, x1), max(y0 + 1.0, y1)]),
                "text": text,
                "font_size": round(avg_size, 2),
                "font_name": grp[0][3],
                "is_bold": "bold" in grp[0][3].lower() or "bx" in grp[0][3].lower(),
                "is_italic": "italic" in grp[0][3].lower() or "oblique" in grp[0][3].lower(),
                "extraction_method": "native_stdlib_pdf",
            })
    return blocks


def extract_pdf_native_stdlib(pdf_path: Path) -> Dict[str, Any]:
    """纯标准库最小 PDF 解析器：解析间接对象、MediaBox 与页面内容流。"""
    raw = pdf_path.read_bytes()
    objects: Dict[int, bytes] = {}
    for m in re.finditer(rb"(\d+)\s+\d+\s+obj\b(.*?)endobj", raw, flags=re.DOTALL):
        obj_id = int(m.group(1))
        objects[obj_id] = m.group(2)

    page_objs: List[Tuple[int, bytes]] = []
    for obj_id in sorted(objects.keys()):
        body = objects[obj_id]
        if re.search(rb"/Type\s*/Page(?![a-zA-Z])", body):
            page_objs.append((obj_id, body))

    pages: List[Dict[str, Any]] = []
    for idx, (_, body) in enumerate(page_objs, start=1):
        page_w, page_h = 612.0, 792.0
        mb = re.search(
            rb"/MediaBox\s*\[\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s*\]",
            body,
        )
        if mb:
            x0, y0, x1, y1 = [float(mb.group(i)) for i in range(1, 5)]
            page_w = max(100.0, abs(x1 - x0))
            page_h = max(100.0, abs(y1 - y0))

        content_ids: List[int] = []
        single_c = re.search(rb"/Contents\s+(\d+)\s+\d+\s+R", body)
        arr_c = re.search(rb"/Contents\s*\[(.*?)\]", body, flags=re.DOTALL)
        if single_c:
            content_ids.append(int(single_c.group(1)))
        elif arr_c:
            content_ids.extend(int(n) for n in re.findall(rb"(\d+)\s+\d+\s+R", arr_c.group(1)))

        has_image_xobj = bool(re.search(rb"/XObject|/Subtype\s*/Image", body))
        page_blocks: List[Dict[str, Any]] = []
        for cid in content_ids:
            cbody = objects.get(cid, b"")
            sm = re.search(rb"stream\r?\n(.*?)\r?\n?endstream", cbody, flags=re.DOTALL)
            if not sm:
                continue
            sdata = sm.group(1)
            if b"/FlateDecode" in cbody:
                try:
                    sdata = zlib.decompress(sdata)
                except Exception:
                    try:
                        sdata = zlib.decompress(sdata.strip())
                    except Exception:
                        continue
            page_blocks.extend(_parse_pdf_content_stream(sdata, idx, page_w, page_h))

        images: List[Dict[str, Any]] = []
        if has_image_xobj and not page_blocks:
            images.append({"bbox": [0.0, 0.0, page_w, page_h], "coverage": 1.0})

        pages.append({
            "page": idx,
            "width": round(page_w, 2),
            "height": round(page_h, 2),
            "blocks": page_blocks,
            "tables": [],
            "images": images,
            "backend": "native_stdlib_pdf",
            "bbox_available": True,
        })

    return {"pages": pages, "backend": "native_stdlib_pdf", "anomalies": []}


# ---------------------------------------------------------------------------
# 运行时多后端 PDF 提取（fitz / pdfplumber / pdftotext / pypdf / tesseract）
# ---------------------------------------------------------------------------

def _reconstruct_line_with_scripts(line_dict: Dict[str, Any]) -> Tuple[str, float, str, bool, bool]:
    """从 PyMuPDF line dict 重建行文本，还原 Symbol 希腊字母与上下标标记。"""
    spans = line_dict.get("spans") or []
    if not spans:
        return "", 10.0, "", False, False
    sizes = [float(s.get("size", 10.0)) for s in spans if (s.get("text") or "").strip()]
    base_size = statistics.median(sizes) if sizes else 10.0
    origins = [
        float(s["origin"][1])
        for s in spans
        if (s.get("text") or "").strip() and isinstance(s.get("origin"), (list, tuple)) and len(s["origin"]) == 2
    ]
    base_y = statistics.median(origins) if origins else None

    out_parts: List[str] = []
    bold_chars = 0
    italic_chars = 0
    total_chars = 0
    primary_font = ""

    for s in spans:
        raw_t = s.get("text") or ""
        if not raw_t:
            continue
        font = str(s.get("font") or "")
        if not primary_font and raw_t.strip():
            primary_font = font
        size = float(s.get("size", base_size))
        flags = int(s.get("flags", 0))
        if flags & 16 or "bold" in font.lower():
            bold_chars += len(raw_t.strip())
        if flags & 2 or "italic" in font.lower() or "oblique" in font.lower():
            italic_chars += len(raw_t.strip())
        total_chars += len(raw_t.strip())

        t = raw_t
        if "symbol" in font.lower():
            t = "".join(SYMBOL_FONT_MAP.get(ch, ch) for ch in t)

        stripped = t.strip()
        is_small = size <= base_size * 0.78 and len(stripped) <= 12 and bool(stripped)
        origin = s.get("origin")
        if is_small and base_y is not None and isinstance(origin, (list, tuple)) and len(origin) == 2:
            dy = float(origin[1]) - base_y
            if (flags & 1) or dy <= -base_size * 0.22:
                t = f"^{{{stripped}}}" if len(stripped) > 1 else f"^{stripped}"
            elif dy >= base_size * 0.16:
                t = f"_{{{stripped}}}" if len(stripped) > 1 else f"_{stripped}"
        out_parts.append(t)

    text = "".join(out_parts).strip()
    is_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.6
    is_italic = total_chars > 0 and (italic_chars / total_chars) >= 0.6
    return text, round(base_size, 2), primary_font, is_bold, is_italic


def _normalize_extracted_table_matrix(
    raw_rows: Sequence[Sequence[Optional[str]]],
    page_num: int,
    bbox: Sequence[float],
    source_backend: str,
) -> Optional[Dict[str, Any]]:
    """将二维单元格矩阵转为结构化表格，推断合并单元格。"""
    cleaned_rows: List[List[str]] = []
    merged_cells: List[Dict[str, Any]] = []
    max_cols = max((len(r) for r in raw_rows if r), default=0)
    if max_cols == 0:
        return None
    for r_idx, row in enumerate(raw_rows):
        padded = list(row) + [None] * (max_cols - len(row))
        out_row: List[str] = []
        for c_idx, cell in enumerate(padded):
            if cell is None:
                # 追踪垂直或水平合并来源
                if c_idx > 0 and padded[c_idx - 1] is not None:
                    merged_cells.append({
                        "row": r_idx, "col": c_idx, "merged_with": [r_idx, c_idx - 1], "direction": "horizontal"
                    })
                elif r_idx > 0:
                    merged_cells.append({
                        "row": r_idx, "col": c_idx, "merged_with": [r_idx - 1, c_idx], "direction": "vertical"
                    })
                out_row.append("")
            else:
                out_row.append(re.sub(r"\s+", " ", str(cell)).strip())
        if any(cell != "" for cell in out_row):
            cleaned_rows.append(out_row)

    if not cleaned_rows:
        return None
    return {
        "page": page_num,
        "bbox": round_bbox(bbox),
        "raw_rows": cleaned_rows,
        "merged_cells": merged_cells,
        "extraction_method": source_backend,
    }


def extract_pdf_with_fitz(pdf_path: Path) -> Dict[str, Any]:
    import fitz  # type: ignore

    doc = fitz.open(str(pdf_path))
    if doc.is_encrypted and not doc.authenticate(""):
        doc.close()
        return {
            "pages": [],
            "backend": "fitz",
            "anomalies": [{
                "code": "encrypted_pdf",
                "severity": "error",
                "page": None,
                "bbox": None,
                "message": f"PDF 文件 {pdf_path.name} 已加密且无可用空密码，无法提取内容。",
                "manual_action": "请提供解密后的 PDF 或有效访问密码。",
            }],
        }

    pages: List[Dict[str, Any]] = []
    for p_idx in range(len(doc)):
        page = doc[p_idx]
        pno = p_idx + 1
        rect = page.rect
        page_w, page_h = float(rect.width), float(rect.height)
        page_area = max(1.0, page_w * page_h)
        pdict = page.get_text("dict")
        blocks: List[Dict[str, Any]] = []
        images: List[Dict[str, Any]] = []

        for blk in pdict.get("blocks") or []:
            btype = blk.get("type", 0)
            bbox = blk.get("bbox", [0, 0, 0, 0])
            if btype == 1:
                iw = max(0.0, float(bbox[2]) - float(bbox[0]))
                ih = max(0.0, float(bbox[3]) - float(bbox[1]))
                images.append({
                    "bbox": round_bbox(bbox),
                    "coverage": round((iw * ih) / page_area, 4),
                })
                continue
            lines_out: List[str] = []
            sizes: List[float] = []
            fonts: List[str] = []
            bold_votes = 0
            italic_votes = 0
            for ln in blk.get("lines") or []:
                ltxt, lsize, lfont, lbold, litalic = _reconstruct_line_with_scripts(ln)
                if ltxt:
                    lines_out.append(ltxt)
                    sizes.append(lsize)
                    if lfont:
                        fonts.append(lfont)
                    bold_votes += int(lbold)
                    italic_votes += int(litalic)
            text = "\n".join(lines_out).strip()
            if not text:
                continue
            blocks.append({
                "page": pno,
                "bbox": round_bbox(bbox),
                "text": text,
                "font_size": round(statistics.median(sizes), 2) if sizes else 10.0,
                "font_name": collections.Counter(fonts).most_common(1)[0][0] if fonts else "",
                "is_bold": bold_votes >= max(1, len(lines_out) / 2),
                "is_italic": italic_votes >= max(1, len(lines_out) / 2),
                "extraction_method": "fitz",
            })

        fitz_tables: List[Dict[str, Any]] = []
        if hasattr(page, "find_tables"):
            try:
                finder = page.find_tables()
                for tbl in getattr(finder, "tables", []) or []:
                    mat = tbl.extract()
                    norm = _normalize_extracted_table_matrix(mat, pno, tbl.bbox, "fitz_find_tables")
                    if norm:
                        fitz_tables.append(norm)
            except Exception:
                pass

        pages.append({
            "page": pno,
            "width": round(page_w, 2),
            "height": round(page_h, 2),
            "blocks": blocks,
            "tables": fitz_tables,
            "images": images,
            "backend": "fitz",
            "bbox_available": True,
        })
    doc.close()
    return {"pages": pages, "backend": "fitz", "anomalies": []}


def enrich_tables_with_pdfplumber(pdf_path: Path, pages: List[Dict[str, Any]]) -> None:
    """若环境安装了 pdfplumber，用其提取更精细的表格替换/补充页面表格。"""
    try:
        import pdfplumber  # type: ignore
    except Exception:
        return
    try:
        with pdfplumber.open(str(pdf_path)) as pdf:
            for idx, plumber_page in enumerate(pdf.pages):
                if idx >= len(pages):
                    break
                found = plumber_page.find_tables()
                if not found:
                    continue
                extracted: List[Dict[str, Any]] = []
                for tbl in found:
                    mat = tbl.extract()
                    norm = _normalize_extracted_table_matrix(mat, idx + 1, tbl.bbox, "pdfplumber")
                    if norm:
                        extracted.append(norm)
                if extracted:
                    pages[idx]["tables"] = extracted
    except Exception:
        return


def extract_pdf_with_pdftotext(pdf_path: Path, pdftotext_bin: str) -> Dict[str, Any]:
    """优先使用 pdftotext -bbox-layout 获取带坐标 XML，否则回退纯文本模式。"""
    try:
        proc = subprocess.run(
            [pdftotext_bin, "-bbox-layout", str(pdf_path), "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
        )
        if proc.returncode == 0 and "<page" in proc.stdout:
            xml_clean = re.sub(r'\sxmlns="[^"]+"', "", proc.stdout, count=1)
            root = ET.fromstring(xml_clean)
            pages: List[Dict[str, Any]] = []
            for p_idx, page_el in enumerate(root.findall(".//page"), start=1):
                pw = float(page_el.attrib.get("width", 612.0))
                ph = float(page_el.attrib.get("height", 792.0))
                blocks: List[Dict[str, Any]] = []
                for blk_el in page_el.findall(".//block"):
                    bx0 = float(blk_el.attrib.get("xMin", 0.0))
                    by0 = float(blk_el.attrib.get("yMin", 0.0))
                    bx1 = float(blk_el.attrib.get("xMax", pw))
                    by1 = float(blk_el.attrib.get("yMax", ph))
                    lines_txt: List[str] = []
                    line_heights: List[float] = []
                    for ln_el in blk_el.findall(".//line"):
                        ly0 = float(ln_el.attrib.get("yMin", by0))
                        ly1 = float(ln_el.attrib.get("yMax", by1))
                        if ly1 > ly0:
                            line_heights.append(ly1 - ly0)
                        words = [(w.text or "").strip() for w in ln_el.findall(".//word") if (w.text or "").strip()]
                        if words:
                            lines_txt.append(" ".join(words))
                    txt = "\n".join(lines_txt).strip()
                    if not txt:
                        continue
                    est_size = round(statistics.median(line_heights) * 0.85, 2) if line_heights else 10.0
                    blocks.append({
                        "page": p_idx,
                        "bbox": round_bbox([bx0, by0, bx1, by1]),
                        "text": txt,
                        "font_size": max(6.0, est_size),
                        "font_name": "",
                        "is_bold": False,
                        "is_italic": False,
                        "extraction_method": "pdftotext_bbox",
                    })
                pages.append({
                    "page": p_idx, "width": pw, "height": ph,
                    "blocks": blocks, "tables": [], "images": [],
                    "backend": "pdftotext_bbox", "bbox_available": True,
                })
            if pages:
                return {"pages": pages, "backend": "pdftotext_bbox", "anomalies": []}
    except Exception:
        pass

    # 纯文本回退
    try:
        proc = subprocess.run(
            [pdftotext_bin, "-layout", str(pdf_path), "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
        )
        if proc.returncode == 0:
            raw_pages = proc.stdout.split("\x0c")
            pages = []
            for p_idx, ptxt in enumerate(raw_pages, start=1):
                if p_idx == len(raw_pages) and not ptxt.strip():
                    continue
                paras = [p.strip() for p in re.split(r"\n\s*\n", ptxt) if p.strip()]
                blocks = [
                    {
                        "page": p_idx,
                        "bbox": None,
                        "bbox_unavailable_reason": "pdftotext_text_fallback_no_coordinates",
                        "text": p,
                        "font_size": 10.0,
                        "font_name": "",
                        "is_bold": False,
                        "is_italic": False,
                        "extraction_method": "pdftotext_layout",
                    }
                    for p in paras
                ]
                pages.append({
                    "page": p_idx, "width": 612.0, "height": 792.0,
                    "blocks": blocks, "tables": [], "images": [],
                    "backend": "pdftotext_layout", "bbox_available": False,
                })
            return {
                "pages": pages,
                "backend": "pdftotext_layout",
                "anomalies": [{
                    "code": "backend_fallback",
                    "severity": "warning",
                    "page": None,
                    "bbox": None,
                    "message": "环境缺少 PyMuPDF/bbox 工具，退化为 pdftotext 纯文本模式，无法提供精确 bbox 坐标。",
                    "manual_action": "如需精确区块坐标与双栏版面校验，请在具备 fitz/pdfplumber 的环境中重跑。",
                }],
            }
    except Exception:
        pass
    return {"pages": [], "backend": "pdftotext_failed", "anomalies": []}


def extract_pdf_with_pypdf(pdf_path: Path) -> Dict[str, Any]:
    try:
        import pypdf as _pypdf  # type: ignore
    except Exception:
        import PyPDF2 as _pypdf  # type: ignore
    reader = _pypdf.PdfReader(str(pdf_path))
    if getattr(reader, "is_encrypted", False):
        try:
            ok = reader.decrypt("")
            if not ok:
                return {
                    "pages": [], "backend": "pypdf",
                    "anomalies": [{
                        "code": "encrypted_pdf", "severity": "error", "page": None, "bbox": None,
                        "message": f"PDF 文件 {pdf_path.name} 已加密，无法解密读取。",
                        "manual_action": "请提供未加密 PDF 或解密密码。",
                    }],
                }
        except Exception:
            return {
                "pages": [], "backend": "pypdf",
                "anomalies": [{
                    "code": "encrypted_pdf", "severity": "error", "page": None, "bbox": None,
                    "message": f"PDF 文件 {pdf_path.name} 加密读取失败。",
                    "manual_action": "请提供未加密 PDF 或解密密码。",
                }],
            }
    pages: List[Dict[str, Any]] = []
    for p_idx, page in enumerate(reader.pages, start=1):
        txt = page.extract_text() or ""
        paras = [p.strip() for p in re.split(r"\n\s*\n", txt) if p.strip()]
        mb = page.mediabox
        pw = float(mb.width) if mb else 612.0
        ph = float(mb.height) if mb else 792.0
        blocks = [
            {
                "page": p_idx,
                "bbox": None,
                "bbox_unavailable_reason": "pypdf_text_fallback_no_coordinates",
                "text": p,
                "font_size": 10.0,
                "font_name": "",
                "is_bold": False,
                "is_italic": False,
                "extraction_method": "pypdf",
            }
            for p in paras
        ]
        pages.append({
            "page": p_idx, "width": pw, "height": ph,
            "blocks": blocks, "tables": [], "images": [],
            "backend": "pypdf", "bbox_available": False,
        })
    return {
        "pages": pages,
        "backend": "pypdf",
        "anomalies": [{
            "code": "backend_fallback",
            "severity": "warning",
            "page": None,
            "bbox": None,
            "message": "使用 pypdf 纯文本回退模式，无精确 bbox 坐标与表格线解析。",
            "manual_action": "建议结合 fitz/pdfplumber 进行版面坐标核验。",
        }],
    }


def apply_ocr_for_scanned_pages(
    pages: List[Dict[str, Any]],
    pdf_path: Optional[Path],
    tools: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """检测无文字层扫描页；若有 tesseract + 渲染器则执行 OCR，否则诚实标注不可读。"""
    anomalies: List[Dict[str, Any]] = []
    tesseract_bin = tools.get("cli_tools", {}).get("tesseract")
    has_fitz = tools.get("python_packages", {}).get("fitz", False)
    pdftoppm_bin = tools.get("cli_tools", {}).get("pdftoppm")

    for page in pages:
        pno = page["page"]
        pw = float(page.get("width", 612.0))
        ph = float(page.get("height", 792.0))
        total_chars = sum(len(re.sub(r"\s+", "", b.get("text", ""))) for b in page.get("blocks", []))
        images = page.get("images") or []
        max_img_cov = max((float(img.get("coverage", 0.0)) for img in images), default=0.0)
        explicit_scan = bool(page.get("is_scanned_without_text"))
        is_suspected_scan = explicit_scan or (total_chars < 25 and (max_img_cov >= 0.30 or (len(images) > 0 and total_chars == 0)))
        if not is_suspected_scan:
            continue

        ocr_done = False
        if pdf_path and pdf_path.exists() and tesseract_bin and (has_fitz or pdftoppm_bin):
            with tempfile.TemporaryDirectory() as tmpdir:
                img_path = Path(tmpdir) / f"page_{pno}.png"
                img_w, img_h = 0, 0
                try:
                    if has_fitz:
                        import fitz  # type: ignore
                        doc = fitz.open(str(pdf_path))
                        pix = doc[pno - 1].get_pixmap(dpi=220)
                        img_w, img_h = pix.width, pix.height
                        pix.save(str(img_path))
                        doc.close()
                    elif pdftoppm_bin:
                        prefix = Path(tmpdir) / "pg"
                        subprocess.run(
                            [pdftoppm_bin, "-png", "-r", "220", "-f", str(pno), "-l", str(pno), str(pdf_path), str(prefix)],
                            check=True, capture_output=True, timeout=60,
                        )
                        cand = sorted(Path(tmpdir).glob("pg*.png"))
                        if cand:
                            img_path = cand[0]
                    if img_path.exists():
                        proc = subprocess.run(
                            [tesseract_bin, str(img_path), "stdout", "--psm", "6", "tsv"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
                        )
                        if proc.returncode == 0 and proc.stdout.strip():
                            ocr_blocks, avg_conf = _parse_tesseract_tsv(proc.stdout, pno, pw, ph, img_w, img_h)
                            if ocr_blocks:
                                page["blocks"].extend(ocr_blocks)
                                page["ocr_applied"] = True
                                page["ocr_confidence"] = round(avg_conf, 2)
                                ocr_done = True
                                if avg_conf < 65.0:
                                    anomalies.append({
                                        "code": "ocr_low_confidence",
                                        "severity": "warning",
                                        "page": pno,
                                        "bbox": [0.0, 0.0, pw, ph],
                                        "message": f"第 {pno} 页为扫描页，经 Tesseract OCR 识别但平均置信度偏低 ({avg_conf:.1f}%)。",
                                        "manual_action": f"请人工核对第 {pno} 页扫描件文字、公式与数值。",
                                    })
                except Exception:
                    ocr_done = False

        if not ocr_done:
            anomalies.append({
                "code": "scan_no_text_layer",
                "severity": "warning",
                "page": pno,
                "bbox": [0.0, 0.0, pw, ph],
                "message": f"第 {pno} 页无可用文本层（有效字符 {total_chars}，图像覆盖率 {max_img_cov:.0%}），且未获得可靠 OCR 输出，未擅自编造文字。",
                "manual_action": f"请在具备高精度 OCR（如 Tesseract/PaddleOCR）的环境重新处理或人工转录第 {pno} 页。",
            })
            page["blocks"].append({
                "page": pno,
                "bbox": round_bbox(images[0]["bbox"]) if images and images[0].get("bbox") else [0.0, 0.0, pw, ph],
                "text": f"[UNREADABLE_SCAN_PAGE p.{pno}: 无可提取文本层，需 OCR 或人工核对]",
                "font_size": 10.0,
                "font_name": "",
                "is_bold": False,
                "is_italic": False,
                "forced_type": "unreadable",
                "confidence": 0.0,
                "extraction_method": "unreadable_placeholder",
            })
    return anomalies


def _parse_tesseract_tsv(
    tsv_text: str, page_num: int, page_w: float, page_h: float, img_w: int, img_h: int
) -> Tuple[List[Dict[str, Any]], float]:
    lines = tsv_text.splitlines()
    if len(lines) < 2:
        return [], 0.0
    header = lines[0].split("\t")
    idx_map = {name: i for i, name in enumerate(header)}
    required_cols = {"block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text"}
    if not required_cols.issubset(idx_map.keys()):
        return [], 0.0

    # 若未知图片尺寸，从 level=1 (page) 行读取
    rows = [ln.split("\t") for ln in lines[1:] if ln.strip()]
    for r in rows:
        if len(r) > idx_map["height"] and r[idx_map.get("level", 0)] == "1":
            if not img_w:
                img_w = int(r[idx_map["width"]] or 0)
            if not img_h:
                img_h = int(r[idx_map["height"]] or 0)
            break
    sx = page_w / max(1, img_w or int(page_w))
    sy = page_h / max(1, img_h or int(page_h))

    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = collections.defaultdict(list)
    confs: List[float] = []
    for r in rows:
        if len(r) <= idx_map["text"]:
            continue
        word = r[idx_map["text"]].strip()
        if not word:
            continue
        try:
            conf = float(r[idx_map["conf"]])
        except ValueError:
            conf = -1.0
        if conf >= 0:
            confs.append(conf)
        x0 = float(r[idx_map["left"]]) * sx
        y0 = float(r[idx_map["top"]]) * sy
        x1 = x0 + float(r[idx_map["width"]]) * sx
        y1 = y0 + float(r[idx_map["height"]]) * sy
        key = (r[idx_map["block_num"]], r[idx_map["par_num"]])
        grouped[key].append({"line": int(r[idx_map["line_num"]]), "x0": x0, "y0": y0, "x1": x1, "y1": y1, "word": word, "conf": max(0.0, conf)})

    out_blocks: List[Dict[str, Any]] = []
    for key in sorted(grouped.keys()):
        items = grouped[key]
        by_line: Dict[int, List[Dict[str, Any]]] = collections.defaultdict(list)
        for it in items:
            by_line[it["line"]].append(it)
        text_lines = [
            " ".join(w["word"] for w in sorted(by_line[ln], key=lambda v: v["x0"]))
            for ln in sorted(by_line.keys())
        ]
        txt = "\n".join(text_lines).strip()
        if not txt:
            continue
        b_conf = statistics.mean(it["conf"] for it in items) / 100.0
        out_blocks.append({
            "page": page_num,
            "bbox": round_bbox([
                min(it["x0"] for it in items),
                min(it["y0"] for it in items),
                max(it["x1"] for it in items),
                max(it["y1"] for it in items),
            ]),
            "text": txt,
            "font_size": 10.0,
            "font_name": "OCR",
            "is_bold": False,
            "is_italic": False,
            "confidence": round(b_conf, 3),
            "extraction_method": "tesseract_ocr",
        })
    avg_conf = statistics.mean(confs) if confs else 0.0
    return out_blocks, avg_conf


# ---------------------------------------------------------------------------
# 核心确定性版面算法（全部纯 Python 实现）
# ---------------------------------------------------------------------------

def normalize_hf_signature(text: str) -> str:
    s = re.sub(r"\s+", " ", text.strip()).lower()
    s = re.sub(r"\b\d+\b", "#", s)
    s = re.sub(r"\b[ivxlcdm]{1,5}\b", "#", s)
    return s


def _extract_printed_page_number(text: str) -> Optional[int]:
    s = text.strip()
    patterns = [
        r"^[-–—\s]*(\d{1,4})[-–—\s]*$",
        r"(?:page|p\.?|第)\s*(\d{1,4})(?:\s*(?:of|/)\s*\d+|\s*页)?",
    ]
    for pat in patterns:
        m = re.search(pat, s, flags=re.IGNORECASE)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                return None
    return None


def detect_and_strip_headers_footers(
    pages: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[str], List[Dict[str, Any]]]:
    """
    识别跨页重复页眉页脚与边缘页码，将其从每页 blocks 剥离至 headers_footers，
    并检查印刷页码序列是否存在跳号/重复/倒序异常。
    """
    n_pages = len(pages)
    top_sig_pages: Dict[str, set] = collections.defaultdict(set)
    bot_sig_pages: Dict[str, set] = collections.defaultdict(set)
    candidates: List[Tuple[int, int, str, str]] = []  # (page_idx, blk_idx, zone, sig)

    for p_idx, page in enumerate(pages):
        ph = float(page.get("height", 792.0))
        for b_idx, blk in enumerate(page.get("blocks") or []):
            if blk.get("forced_type") == "unreadable":
                continue
            bbox = blk.get("bbox")
            txt = (blk.get("text") or "").strip()
            if not txt or len(txt) > 180 or not bbox:
                continue
            y0, y1 = float(bbox[1]), float(bbox[3])
            sig = normalize_hf_signature(txt)
            if y1 <= ph * 0.12 or y0 <= ph * 0.08:
                top_sig_pages[sig].add(p_idx)
                candidates.append((p_idx, b_idx, "header", sig))
            elif y0 >= ph * 0.88 or y1 >= ph * 0.92:
                bot_sig_pages[sig].add(p_idx)
                candidates.append((p_idx, b_idx, "footer", sig))

    repeated_top = {sig for sig, pset in top_sig_pages.items() if len(pset) >= 2}
    repeated_bot = {sig for sig, pset in bot_sig_pages.items() if len(pset) >= 2}

    remove_map: Dict[int, Dict[int, str]] = collections.defaultdict(dict)
    for p_idx, b_idx, zone, sig in candidates:
        page = pages[p_idx]
        ph = float(page.get("height", 792.0))
        blk = page["blocks"][b_idx]
        txt = (blk.get("text") or "").strip()
        y0, y1 = float(blk["bbox"][1]), float(blk["bbox"][3])
        is_pure_page_num = bool(
            re.match(r"^(?:[-–—\s]*\d{1,4}[-–—\s]*|(?:page|p\.?)\s*\d+(?:\s*(?:of|/)\s*\d+)?|第\s*\d+\s*页)$", txt, re.I)
        )
        is_extreme_edge = (zone == "header" and y1 <= ph * 0.085) or (zone == "footer" and y0 >= ph * 0.915)
        if (zone == "header" and sig in repeated_top) or (zone == "footer" and sig in repeated_bot):
            remove_map[p_idx][b_idx] = zone
        elif is_pure_page_num and (n_pages >= 1 and is_extreme_edge):
            remove_map[p_idx][b_idx] = zone

    headers_footers: List[Dict[str, Any]] = []
    hf_signatures: set = set()
    printed_page_nums: List[Tuple[int, int, List[float]]] = []

    for p_idx, page in enumerate(pages):
        pno = page["page"]
        to_remove = remove_map.get(p_idx, {})
        kept: List[Dict[str, Any]] = []
        for b_idx, blk in enumerate(page.get("blocks") or []):
            if b_idx in to_remove:
                zone = to_remove[b_idx]
                txt = blk.get("text", "").strip()
                sig = normalize_hf_signature(txt)
                if len(re.sub(r"[^a-z\u4e00-\u9fff]", "", sig)) >= 4:
                    hf_signatures.add(sig)
                headers_footers.append({
                    "page": pno,
                    "type": zone,
                    "bbox": blk.get("bbox"),
                    "text": txt,
                    "signature": sig,
                })
                pnum = _extract_printed_page_number(txt)
                if pnum is not None:
                    printed_page_nums.append((pno, pnum, blk.get("bbox")))
            else:
                kept.append(blk)
        page["blocks"] = kept

    # 页码序列跳号/倒序/重复检测
    anomalies: List[Dict[str, Any]] = []
    # 每页只取最后一个检测到的印刷页码代表该页
    by_page_num: Dict[int, Tuple[int, List[float]]] = {}
    for pno, val, bbox in printed_page_nums:
        by_page_num[pno] = (val, bbox)
    ordered_pnos = sorted(by_page_num.keys())
    for i in range(1, len(ordered_pnos)):
        prev_p, curr_p = ordered_pnos[i - 1], ordered_pnos[i]
        prev_val, _ = by_page_num[prev_p]
        curr_val, curr_bbox = by_page_num[curr_p]
        expected_delta = curr_p - prev_p
        actual_delta = curr_val - prev_val
        if actual_delta != expected_delta:
            anomalies.append({
                "code": "page_number_anomaly",
                "severity": "info",
                "page": curr_p,
                "bbox": curr_bbox,
                "message": f"检测到印刷页码序列不连续：物理第 {prev_p} 页印刷页码为 {prev_val}，物理第 {curr_p} 页为 {curr_val}。",
                "manual_action": "请确认原 PDF 是否存在缺页、插页或页码编排异常。",
            })

    return headers_footers, sorted(hf_signatures), anomalies


def _estimate_body_font_size(pages: Sequence[Dict[str, Any]]) -> float:
    weighted_sizes: List[float] = []
    for page in pages:
        for blk in page.get("blocks") or []:
            if blk.get("forced_type") == "unreadable":
                continue
            txt_len = len((blk.get("text") or "").strip())
            if txt_len >= 20:
                weighted_sizes.append(float(blk.get("font_size", 10.0)))
    if not weighted_sizes:
        all_sizes = [
            float(blk.get("font_size", 10.0))
            for p in pages
            for blk in (p.get("blocks") or [])
            if blk.get("font_size")
        ]
        return round(statistics.median(all_sizes), 2) if all_sizes else 10.0
    return round(statistics.median(weighted_sizes), 2)


def _find_vertical_gutter(
    blocks: List[Dict[str, Any]], content_x0: float, content_x1: float
) -> Optional[float]:
    """在当前水平带的窄块集合中寻找清晰垂直留白槽 (vertical gutter)，验证左右双栏均具内容且垂直重叠。"""
    if len(blocks) < 2:
        return None
    width = content_x1 - content_x0
    if width < 120.0:
        return None
    n_bins = max(20, int(math.ceil(width)))
    occ = [0] * n_bins
    for b in blocks:
        x0 = max(content_x0, float(b["bbox"][0]))
        x1 = min(content_x1, float(b["bbox"][2]))
        i0 = max(0, int(x0 - content_x0))
        i1 = min(n_bins - 1, int(math.ceil(x1 - content_x0)))
        for idx in range(i0, i1 + 1):
            occ[idx] += 1

    # 仅在水平带中间 [18%, 82%] 区域寻找列间空白槽
    lo = int(n_bins * 0.18)
    hi = int(n_bins * 0.82)
    best_span: Optional[Tuple[int, int]] = None
    cur_start: Optional[int] = None
    for i in range(lo, hi):
        if occ[i] == 0:
            if cur_start is None:
                cur_start = i
        else:
            if cur_start is not None:
                if best_span is None or (i - cur_start) > (best_span[1] - best_span[0]):
                    best_span = (cur_start, i)
                cur_start = None
    if cur_start is not None:
        if best_span is None or (hi - cur_start) > (best_span[1] - best_span[0]):
            best_span = (cur_start, hi)

    min_gutter = max(6.0, width * 0.015)
    if not best_span or (best_span[1] - best_span[0]) < min_gutter:
        return None

    split_x = content_x0 + (best_span[0] + best_span[1]) / 2.0
    left = [b for b in blocks if (float(b["bbox"][0]) + float(b["bbox"][2])) / 2.0 < split_x]
    right = [b for b in blocks if (float(b["bbox"][0]) + float(b["bbox"][2])) / 2.0 >= split_x]
    if not left or not right:
        return None

    # 验证左右两列垂直范围存在实质交叠（或文本长度均非孤立噪声），防止把单栏错开行误拆为双栏
    l_y0, l_y1 = min(float(b["bbox"][1]) for b in left), max(float(b["bbox"][3]) for b in left)
    r_y0, r_y1 = min(float(b["bbox"][1]) for b in right), max(float(b["bbox"][3]) for b in right)
    overlap_y = min(l_y1, r_y1) - max(l_y0, r_y0)
    min_col_h = min(max(1.0, l_y1 - l_y0), max(1.0, r_y1 - r_y0))
    if overlap_y <= 0 and not (len(left) >= 2 and len(right) >= 2):
        return None
    if overlap_y > 0 and overlap_y < min_col_h * 0.15 and len(left) == 1 and len(right) == 1:
        # 单个同行元素（如左对齐公式+右对齐公式号）不应作为分栏，应按同行排序
        if abs(l_y0 - r_y0) < 12.0 and min(len(left[0]["text"]), len(right[0]["text"])) < 15:
            return None
    return split_x


def _sort_single_column(blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """单栏内按自上而下排序，垂直高度显著重叠的同行元素按 x0 从左到右排序。"""
    if len(blocks) <= 1:
        return list(blocks)
    by_y = sorted(blocks, key=lambda b: (float(b["bbox"][1]), float(b["bbox"][0])))
    rows: List[List[Dict[str, Any]]] = []
    for blk in by_y:
        if not rows:
            rows.append([blk])
            continue
        ref = rows[-1][0]
        y0_a, y1_a = float(ref["bbox"][1]), float(ref["bbox"][3])
        y0_b, y1_b = float(blk["bbox"][1]), float(blk["bbox"][3])
        ov = min(y1_a, y1_b) - max(y0_a, y0_b)
        min_h = max(1.0, min(y1_a - y0_a, y1_b - y0_b))
        if ov > min_h * 0.5:
            rows[-1].append(blk)
        else:
            rows.append([blk])
    ordered: List[Dict[str, Any]] = []
    for r in rows:
        ordered.extend(sorted(r, key=lambda b: float(b["bbox"][0])))
    return ordered


def _recursive_xy_order(
    blocks: List[Dict[str, Any]], content_x0: float, content_x1: float, depth: int = 0
) -> Tuple[List[Dict[str, Any]], int]:
    """在局部带内递归按垂直留白槽分栏，返回 (排序后块列表, 检测到最大栏数)。"""
    if len(blocks) <= 1 or depth >= 3:
        return _sort_single_column(blocks), 1
    split_x = _find_vertical_gutter(blocks, content_x0, content_x1)
    if split_x is None:
        return _sort_single_column(blocks), 1
    left = [b for b in blocks if (float(b["bbox"][0]) + float(b["bbox"][2])) / 2.0 < split_x]
    right = [b for b in blocks if (float(b["bbox"][0]) + float(b["bbox"][2])) / 2.0 >= split_x]
    left_ord, l_cols = _recursive_xy_order(left, content_x0, split_x, depth + 1)
    right_ord, r_cols = _recursive_xy_order(right, split_x, content_x1, depth + 1)
    return left_ord + right_ord, l_cols + r_cols


def xy_cut_reading_order(
    blocks: List[Dict[str, Any]], page_w: float, page_h: float, body_font_size: float
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
    """
    核心 XY-Cut 多栏阅读顺序重建算法：
    1. 先剥离页底脚注（保持正文流连贯）；
    2. 识别跨栏通栏块（宽度 >= 有效内容宽度的 62%）切分水平带；
    3. 每个水平带内检测垂直留白槽，支持单栏/双栏/三栏按从左到右、栏内自上而下排定顺序。
    返回: (排序后的正文流块, 排序后的脚注块, 检测到的主栏数)
    """
    if not blocks:
        return [], [], 1
    # 无 bbox 的纯文本回退块直接保持原序
    if any(b.get("bbox") is None for b in blocks):
        return list(blocks), [], 1

    # 分离页底脚注与不可读占位
    footnotes: List[Dict[str, Any]] = []
    main_blocks: List[Dict[str, Any]] = []
    footnote_re = re.compile(r"^(?:[*†‡§]+|\[\d+\]|\d+\s+[A-Z\u4e00-\u9fff]|Note:|Footnote|注[:：])")
    for b in blocks:
        txt = (b.get("text") or "").strip()
        y0 = float(b["bbox"][1])
        fsize = float(b.get("font_size", body_font_size))
        is_fn = (
            b.get("forced_type") == "footnote"
            or (
                b.get("forced_type") != "unreadable"
                and y0 >= page_h * 0.78
                and fsize <= body_font_size * 0.88
                and bool(footnote_re.match(txt))
                and not re.match(r"^(?:Table|Tab\.|Figure|Fig\.|表|图)\s*\d+", txt, re.I)
            )
        )
        if is_fn:
            b_copy = dict(b)
            b_copy["forced_type"] = "footnote"
            footnotes.append(b_copy)
        else:
            main_blocks.append(b)

    if not main_blocks:
        return [], _sort_single_column(footnotes), 1

    content_x0 = min(float(b["bbox"][0]) for b in main_blocks)
    content_x1 = max(float(b["bbox"][2]) for b in main_blocks)
    content_w = max(1.0, content_x1 - content_x0)
    span_threshold = max(content_w * 0.62, page_w * 0.54)
    mid_x = (content_x0 + content_x1) / 2.0
    cross_margin = max(10.0, content_w * 0.04)

    def _has_horizontal_peer(blk: Dict[str, Any]) -> bool:
        y0_a, y1_a = float(blk["bbox"][1]), float(blk["bbox"][3])
        h_a = max(1.0, y1_a - y0_a)
        for other in main_blocks:
            if other is blk:
                continue
            y0_b, y1_b = float(other["bbox"][1]), float(other["bbox"][3])
            ov = min(y1_a, y1_b) - max(y0_a, y0_b)
            if ov > min(h_a, max(1.0, y1_b - y0_b)) * 0.35:
                return True
        return False

    spanning: List[Dict[str, Any]] = []
    narrow: List[Dict[str, Any]] = []
    for b in main_blocks:
        bx0, _, bx1, _ = [float(v) for v in b["bbox"]]
        bw = bx1 - bx0
        crosses_mid = bx0 < (mid_x - cross_margin) and bx1 > (mid_x + cross_margin)
        is_centered_title_span = (
            crosses_mid
            and bw >= content_w * 0.35
            and (float(b.get("font_size", body_font_size)) >= body_font_size * 1.15 or not _has_horizontal_peer(b))
        )
        if bw >= span_threshold or is_centered_title_span:
            spanning.append(b)
        else:
            narrow.append(b)

    spanning.sort(key=lambda b: float(b["bbox"][1]))

    # 用通栏块将窄块划分为多个垂直不重叠的水平带
    ordered: List[Dict[str, Any]] = []
    max_cols = 1
    band_top = -1e9
    for sp in spanning:
        sp_y0 = float(sp["bbox"][1])
        sp_y1 = float(sp["bbox"][3])
        band_narrow = [
            b for b in narrow
            if band_top <= (float(b["bbox"][1]) + float(b["bbox"][3])) / 2.0 < sp_y0
        ]
        if band_narrow:
            band_ord, cols = _recursive_xy_order(band_narrow, content_x0, content_x1)
            ordered.extend(band_ord)
            max_cols = max(max_cols, cols)
        ordered.append(sp)
        band_top = sp_y0 + max(1.0, (sp_y1 - sp_y0) * 0.5)

    # 最后一个通栏块下方的剩余窄块
    rem_narrow = [
        b for b in narrow
        if (float(b["bbox"][1]) + float(b["bbox"][3])) / 2.0 >= band_top
    ]
    if rem_narrow:
        band_ord, cols = _recursive_xy_order(rem_narrow, content_x0, content_x1)
        ordered.extend(band_ord)
        max_cols = max(max_cols, cols)

    # 兜底确保无块遗漏
    seen_ids = {id(b) for b in ordered}
    for b in main_blocks:
        if id(b) not in seen_ids:
            ordered.append(b)

    return ordered, _sort_single_column(footnotes), max_cols


def _detect_equation_block(text: str) -> Tuple[bool, Optional[str], Dict[str, Any]]:
    """判断是否为独立公式块，并抽取公式编号、希腊字母、数学算符与上下标特征。"""
    s = text.strip()
    if not s or len(s) > 450:
        return False, None, {}
    eq_num_m = re.search(r"\((\d+(?:\.\d+)?[a-z]?)\)\s*$", s)
    eq_num = f"({eq_num_m.group(1)})" if eq_num_m else None
    greek = sorted({ch for ch in s if ch in GREEK_CHARS})
    ops = sorted({ch for ch in s if ch in MATH_OPERATORS or ch in "=<>+-*/^_"})
    has_scripts = bool(re.search(r"[\^_]\{?[A-Za-z0-9α-ωΑ-Ω+-]+\}?", s))
    has_latex_delims = s.startswith("$$") or s.startswith("\\[") or "\\frac" in s or "\\sum" in s

    # 排除参考文献与章节标题误判
    if re.match(r"^(?:\[\d+\]|Figure|Fig\.|Table|Tab\.|图|表)\s*", s, re.I):
        return False, None, {}

    non_ws = re.sub(r"\s+", "", s)
    math_chars = sum(1 for ch in non_ws if ch in GREEK_CHARS or ch in MATH_OPERATORS or ch in "=<>+-*/^_{}()[]")
    math_ratio = math_chars / max(1, len(non_ws))
    has_eq_sign = "=" in s or "≈" in s or "≤" in s or "≥" in s or "→" in s

    is_eq = False
    if has_latex_delims:
        is_eq = True
    elif eq_num and (has_eq_sign or greek or has_scripts or math_ratio >= 0.14):
        is_eq = True
    elif has_eq_sign and (len(s) <= 180) and (len(greek) >= 1 or has_scripts or math_ratio >= 0.22):
        # 避免将普通叙述句（大量英文词）误判为独立公式
        alpha_words = re.findall(r"[A-Za-z]{4,}", s)
        if len(alpha_words) <= 4:
            is_eq = True

    info = {
        "greek_symbols": greek,
        "math_operators": [op for op in ops if op not in {"-", "/"}],
        "has_sub_or_superscript": has_scripts,
    }
    return is_eq, eq_num, info


def _parse_section_heading(
    text: str, font_size: float, is_bold: bool, body_font_size: float
) -> Tuple[bool, int, str, str]:
    """判断是否为章节标题，返回 (is_heading, level, number_label, clean_title)。"""
    single = re.sub(r"\s+", " ", text.strip())
    if not single or len(single) > 140 or single.endswith((".", "。", ";", "；")):
        return False, 0, "", ""
    if re.match(r"^(?:Table|Tab\.|Figure|Fig\.|表|图|Abstract|摘要|Keywords|关键词)\b", single, re.I):
        return False, 0, "", ""

    # 1) 数字多级编号：1. Introduction / 2.1 Experimental Setup / 2.1.3 Metrics
    m_num = re.match(r"^(\d+(?:\.\d+){0,3})\.?\s+([^\d].*)$", single)
    if m_num:
        num_str = m_num.group(1)
        title_str = m_num.group(2).strip()
        # 防止把普通短句或参考文献编号误判（要求字号>=正文或加粗或标题词数<=12）
        words = title_str.split()
        if len(words) <= 14 and (font_size >= body_font_size * 0.98 or is_bold):
            level = num_str.count(".") + 1
            return True, level, num_str, title_str

    # 2) 罗马数字编号：I. INTRODUCTION / II. METHODS
    m_rom = re.match(r"^([IVX]{1,4})\.\s+([A-Za-z\u4e00-\u9fff].*)$", single)
    if m_rom and (font_size >= body_font_size * 0.98 or is_bold) and len(single.split()) <= 12:
        return True, 1, m_rom.group(1), m_rom.group(2).strip()

    # 3) 中文章节编号：第一章 引言 / 第 2 节 方法
    m_zh = re.match(r"^(第[一二三四五六七八九十\d]+[章节部分])\s*(.+)$", single)
    if m_zh:
        lvl = 1 if "章" in m_zh.group(1) or "部分" in m_zh.group(1) else 2
        return True, lvl, m_zh.group(1), m_zh.group(2).strip()

    # 4) 标准无编号顶级标题：References / Introduction / Methods / Appendix / 参考文献
    low = single.lower().rstrip(":：")
    if low in STANDARD_SECTIONS:
        return True, 1, "", single.rstrip(":：")

    # 5) 大号加粗短行（非第一页主标题）
    if font_size >= body_font_size * 1.15 and is_bold and len(single) <= 80 and len(single.split()) <= 10:
        return True, 1, "", single

    return False, 0, "", ""


def audit_garbled_text(text: str) -> Tuple[bool, Dict[str, Any]]:
    """检测乱码字体（Replacement Char / PUA 私用区 / 未映射 CID / 控制字符）。"""
    if not text:
        return False, {}
    non_ws = re.sub(r"\s+", "", text)
    if not non_ws:
        return False, {}
    repl_cnt = non_ws.count("\ufffd")
    pua_cnt = sum(1 for ch in non_ws if 0xE000 <= ord(ch) <= 0xF8FF)
    ctrl_cnt = sum(1 for ch in text if ord(ch) < 32 and ch not in ("\n", "\r", "\t"))
    cid_matches = re.findall(r"\(cid:\d+\)", text)
    bad_ratio = (repl_cnt + pua_cnt + ctrl_cnt) / max(1, len(non_ws))
    is_garbled = (bad_ratio >= 0.12 and (repl_cnt + pua_cnt + ctrl_cnt) >= 2) or len(cid_matches) >= 2
    details = {
        "replacement_chars": repl_cnt,
        "pua_chars": pua_cnt,
        "cid_tokens": len(cid_matches),
        "bad_ratio": round(bad_ratio, 4),
    }
    return is_garbled, details


def build_document_structure(
    pages: List[Dict[str, Any]], body_font_size: float
) -> Dict[str, Any]:
    """
    对所有页面运行 XY-Cut 阅读顺序重建、文档结构分类、章节层级树、
    公式/图表题注/参考文献提取与乱码审计。
    """
    ordered_blocks: List[Dict[str, Any]] = []
    all_footnotes: List[Dict[str, Any]] = []
    sections: List[Dict[str, Any]] = []
    equations: List[Dict[str, Any]] = []
    figures: List[Dict[str, Any]] = []
    table_captions: List[Dict[str, Any]] = []
    references: List[Dict[str, Any]] = []
    anomalies: List[Dict[str, Any]] = []
    page_summaries: List[Dict[str, Any]] = []

    metadata: Dict[str, Any] = {
        "title": None,
        "authors": [],
        "affiliations": [],
        "abstract": None,
        "keywords": [],
    }

    in_references = False
    seen_first_section = False
    sec_stack: List[Dict[str, Any]] = []
    current_section_id: Optional[str] = None
    reading_order = 0
    sec_counter = 0
    eq_counter = 0
    fig_counter = 0
    ref_counter = 0

    # 先找首页顶部最大字号作为主标题候选
    first_page_max_size = 0.0
    if pages:
        for b in pages[0].get("blocks") or []:
            if b.get("forced_type") != "unreadable" and b.get("bbox"):
                if float(b["bbox"][1]) <= float(pages[0].get("height", 792.0)) * 0.35:
                    first_page_max_size = max(first_page_max_size, float(b.get("font_size", 10.0)))

    for page in pages:
        pno = page["page"]
        pw = float(page.get("width", 612.0))
        ph = float(page.get("height", 792.0))
        main_ord, page_fns, detected_cols = xy_cut_reading_order(
            page.get("blocks") or [], pw, ph, body_font_size
        )
        page_summaries.append({
            "page": pno,
            "width": pw,
            "height": ph,
            "detected_columns": detected_cols,
            "block_count": len(main_ord),
            "footnote_count": len(page_fns),
            "table_count": len(page.get("tables") or []),
            "image_count": len(page.get("images") or []),
            "backend": page.get("backend", "unknown"),
        })

        for fn_idx, fn in enumerate(page_fns, start=1):
            all_footnotes.append({
                "footnote_id": f"p{pno}_fn{fn_idx:02d}",
                "page": pno,
                "bbox": fn.get("bbox"),
                "text": (fn.get("text") or "").strip(),
            })

        for b_idx, raw_b in enumerate(main_ord, start=1):
            reading_order += 1
            block_id = f"p{pno}_b{b_idx:03d}"
            txt = (raw_b.get("text") or "").strip()
            fsize = float(raw_b.get("font_size", body_font_size))
            is_bold = bool(raw_b.get("is_bold", False))
            bbox = raw_b.get("bbox")
            conf = float(raw_b.get("confidence", 0.95 if bbox is not None else 0.70))
            issues: List[str] = []

            # 乱码审计
            is_garbled, garbled_info = audit_garbled_text(txt)
            if is_garbled:
                issues.append("garbled_font_encoding")
                conf = min(conf, 0.30)
                anomalies.append({
                    "code": "garbled_font_encoding",
                    "severity": "warning",
                    "page": pno,
                    "bbox": bbox,
                    "block_id": block_id,
                    "message": f"区块 {block_id} (p.{pno}) 检测到字体编码乱码 ({garbled_info})，保留原样未猜测替换。",
                    "manual_action": f"请核对原 PDF 第 {pno} 页 bbox={bbox} 处文字或通过渲染图人工转录。",
                })

            btype = raw_b.get("forced_type")
            if not btype:
                if (
                    pno == 1
                    and metadata["title"] is None
                    and not seen_first_section
                    and fsize >= max(body_font_size * 1.25, first_page_max_size * 0.95)
                    and len(txt) <= 260
                    and (bbox is None or float(bbox[1]) <= ph * 0.35)
                ):
                    btype = "title"
                    metadata["title"] = re.sub(r"\s+", " ", txt)
                elif re.match(r"^(?:Abstract|摘要)\b[:：.\s-]*", txt, re.I) and pno <= 2 and not seen_first_section:
                    btype = "abstract"
                    abs_clean = re.sub(r"^(?:Abstract|摘要)\b[:：.\s-]*", "", txt, flags=re.I).strip()
                    metadata["abstract"] = abs_clean or txt
                elif re.match(r"^(?:Keywords|Key\s+words|Index\s+Terms|关键词)\b[:：.\s-]*", txt, re.I) and pno <= 2:
                    btype = "keywords"
                    kw_body = re.sub(r"^(?:Keywords|Key\s+words|Index\s+Terms|关键词)\b[:：.\s-]*", "", txt, flags=re.I).strip()
                    metadata["keywords"] = [k.strip() for k in re.split(r"[,;，；·]", kw_body) if k.strip()]
                elif re.match(r"^(?:Figure|Fig\.?|图)\s*\d+", txt, re.I):
                    btype = "figure_caption"
                elif re.match(r"^(?:Table|Tab\.?|表)\s*\d+", txt, re.I):
                    btype = "table_caption"
                elif (
                    pno == 1
                    and metadata["title"] is not None
                    and metadata["abstract"] is None
                    and not seen_first_section
                    and not is_garbled
                    and len(txt) <= 160
                    and (bbox is None or float(bbox[1]) <= ph * 0.45)
                ):
                    if re.search(r"(?:University|Institute|Department|School|College|Laboratory|Lab\b|Center|Centre|大学|学院|研究所|实验室|@)", txt, re.I):
                        btype = "affiliation"
                        metadata["affiliations"].append(re.sub(r"\s+", " ", txt))
                    elif _parse_section_heading(txt, fsize, is_bold, body_font_size)[0]:
                        btype = "section_heading"
                    elif txt.rstrip().endswith((".", "。")) and len(txt.split()) > 6:
                        btype = "paragraph"
                    else:
                        btype = "author"
                        metadata["authors"].append(re.sub(r"\s+", " ", txt))
                else:
                    is_hd, lvl, num_lbl, hd_title = _parse_section_heading(txt, fsize, is_bold, body_font_size)
                    if is_hd:
                        btype = "section_heading"
                    elif in_references:
                        btype = "reference"
                    else:
                        is_eq, eq_num, eq_info = _detect_equation_block(txt)
                        btype = "equation" if is_eq else "paragraph"

            # 根据分类更新结构索引
            if btype == "section_heading":
                seen_first_section = True
                _, lvl, num_lbl, hd_title = _parse_section_heading(txt, fsize, is_bold, body_font_size)
                if lvl == 0:
                    lvl, hd_title = 1, re.sub(r"\s+", " ", txt)
                sec_counter += 1
                sec_id = f"sec_{sec_counter}"
                while sec_stack and sec_stack[-1]["level"] >= lvl:
                    sec_stack.pop()
                parent_id = sec_stack[-1]["section_id"] if sec_stack else None
                sec_entry = {
                    "section_id": sec_id,
                    "level": lvl,
                    "number": num_lbl,
                    "title": hd_title,
                    "raw_text": txt,
                    "parent_id": parent_id,
                    "block_id": block_id,
                    "page": pno,
                    "bbox": bbox,
                }
                sections.append(sec_entry)
                sec_stack.append(sec_entry)
                current_section_id = sec_id
                in_references = hd_title.strip().lower() in {"references", "bibliography", "参考文献"}

            elif btype == "figure_caption":
                fig_counter += 1
                m_f = re.match(r"^(?:Figure|Fig\.?|图)\s*(\d+[a-z]?)", txt, re.I)
                figures.append({
                    "figure_id": f"fig_{fig_counter}",
                    "label": m_f.group(0) if m_f else f"Figure {fig_counter}",
                    "caption": re.sub(r"\s+", " ", txt),
                    "block_id": block_id,
                    "page": pno,
                    "bbox": bbox,
                })

            elif btype == "table_caption":
                m_t = re.match(r"^(?:Table|Tab\.?|表)\s*(\d+[a-z]?)", txt, re.I)
                table_captions.append({
                    "label": m_t.group(0) if m_t else "",
                    "number": m_t.group(1) if m_t else "",
                    "is_continued": bool(re.search(r"(?:continued|cont\.|续表|\(续\)|（续）)", txt, re.I)),
                    "caption": re.sub(r"\s+", " ", txt),
                    "block_id": block_id,
                    "page": pno,
                    "bbox": bbox,
                })

            elif btype == "equation":
                eq_counter += 1
                _, eq_num, eq_info = _detect_equation_block(txt)
                equations.append({
                    "equation_id": f"eq_{eq_counter}",
                    "equation_number": eq_num,
                    "raw_text": txt,
                    "latex": None,
                    "symbols": eq_info,
                    "block_id": block_id,
                    "section_id": current_section_id,
                    "page": pno,
                    "bbox": bbox,
                })

            elif btype == "reference":
                # 若同一块内含多条 [1] ... \n [2] ...，按条拆分为结构化参考文献
                split_refs = re.split(r"(?m)(?=^\[\d+\]\s+)", txt)
                split_refs = [r.strip() for r in split_refs if r.strip()]
                for rtxt in split_refs:
                    ref_counter += 1
                    m_r = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s*(.*)", rtxt, flags=re.DOTALL)
                    ref_num = (m_r.group(1) or m_r.group(2)) if m_r else str(ref_counter)
                    references.append({
                        "ref_id": f"ref_{ref_counter}",
                        "index": ref_num,
                        "text": re.sub(r"\s+", " ", rtxt),
                        "block_id": block_id,
                        "page": pno,
                        "bbox": bbox,
                    })

            # 跨栏/跨页段落续接标注（仅记录关系，绝不把独立段落强行拼成一句）
            continuation_from = None
            if btype == "paragraph" and ordered_blocks:
                prev_b = ordered_blocks[-1]
                if prev_b["type"] == "paragraph" and prev_b["text"]:
                    prev_tail = prev_b["text"].rstrip()
                    curr_head = txt.lstrip()
                    if (
                        prev_tail
                        and prev_tail[-1] not in ".!?。！？:：;；"
                        and curr_head
                        and (curr_head[0].islower() or prev_tail.endswith("-"))
                    ):
                        continuation_from = prev_b["block_id"]

            block_entry: Dict[str, Any] = {
                "block_id": block_id,
                "reading_order": reading_order,
                "page": pno,
                "bbox": bbox,
                "type": btype,
                "section_id": current_section_id,
                "text": txt,
                "font_size": fsize,
                "is_bold": is_bold,
                "confidence": round(conf, 3),
                "extraction_method": raw_b.get("extraction_method", "unknown"),
                "issues": issues,
            }
            if raw_b.get("bbox_unavailable_reason"):
                block_entry["bbox_unavailable_reason"] = raw_b["bbox_unavailable_reason"]
            if continuation_from:
                block_entry["continues_from_block_id"] = continuation_from
            ordered_blocks.append(block_entry)

    return {
        "metadata": metadata,
        "sections": sections,
        "blocks": ordered_blocks,
        "footnotes": all_footnotes,
        "equations": equations,
        "figures": figures,
        "table_captions": table_captions,
        "references": references,
        "page_summaries": page_summaries,
        "anomalies": anomalies,
    }


def _render_markdown_table(headers: List[List[str]], rows: List[List[str]]) -> str:
    ncols = max(
        [len(r) for r in headers] + [len(r) for r in rows] + [0]
    )
    if ncols == 0:
        return ""

    def _esc(val: str) -> str:
        return re.sub(r"\s+", " ", str(val or "")).replace("|", "\\|").strip()

    # 若为多层表头，将各层表头按列拼接成单行兼容 Markdown 表头，同时保留结构化 headers 数组
    if headers:
        if len(headers) == 1:
            hdr_cells = [_esc(headers[0][c] if c < len(headers[0]) else "") for c in range(ncols)]
        else:
            hdr_cells = []
            for c in range(ncols):
                parts = []
                for hr in headers:
                    cell = _esc(hr[c] if c < len(hr) else "")
                    if cell and (not parts or parts[-1] != cell):
                        parts.append(cell)
                hdr_cells.append(" / ".join(parts))
    else:
        hdr_cells = [f"Col {c + 1}" for c in range(ncols)]

    lines = [
        "| " + " | ".join(hdr_cells) + " |",
        "| " + " | ".join(["---"] * ncols) + " |",
    ]
    for r in rows:
        cells = [_esc(r[c] if c < len(r) else "") for c in range(ncols)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _split_table_headers_and_rows(raw_rows: List[List[str]]) -> Tuple[List[List[str]], List[List[str]]]:
    """区分单层/多层表头与数据体行。"""
    if not raw_rows:
        return [], []
    if len(raw_rows) == 1:
        return [raw_rows[0]], []

    def _numeric_ratio(row: Sequence[str]) -> float:
        non_empty = [c.strip() for c in row if c.strip()]
        if not non_empty:
            return 0.0
        num_like = sum(1 for c in non_empty if re.match(r"^[-+]?\d+(?:\.\d+)?(?:\s*[±%])?", c))
        return num_like / len(non_empty)

    header_count = 1
    if len(raw_rows) >= 3:
        r0_empty = sum(1 for c in raw_rows[0] if not c.strip())
        if _numeric_ratio(raw_rows[0]) < 0.25 and _numeric_ratio(raw_rows[1]) < 0.25 and (
            r0_empty > 0 or _numeric_ratio(raw_rows[2]) >= 0.30
        ):
            header_count = 2
    return raw_rows[:header_count], raw_rows[header_count:]


def merge_and_normalize_tables(
    pages: List[Dict[str, Any]],
    table_captions: List[Dict[str, Any]],
    sections: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    收集各页表格，就近绑定题注，执行跨页续表自动合并与重复表头去重，
    同时检测疑似图片型表格（有表题注但同页无结构化表格且存在图像区）。
    """
    anomalies: List[Dict[str, Any]] = []
    page_dims = {p["page"]: (float(p.get("width", 612.0)), float(p.get("height", 792.0))) for p in pages}
    page_images = {p["page"]: p.get("images") or [] for p in pages}

    raw_items: List[Dict[str, Any]] = []
    for p in pages:
        pno = p["page"]
        for t in p.get("tables") or []:
            rows = t.get("raw_rows") or t.get("rows") or []
            if not rows:
                continue
            headers_in = t.get("headers")
            if headers_in and t.get("rows") is not None and "raw_rows" not in t:
                headers = headers_in
                data_rows = t.get("rows") or []
            else:
                headers, data_rows = _split_table_headers_and_rows(rows)
            raw_items.append({
                "page": pno,
                "bbox": round_bbox(t["bbox"]) if t.get("bbox") else None,
                "headers": headers,
                "rows": data_rows,
                "merged_cells": list(t.get("merged_cells") or []),
                "extraction_method": t.get("extraction_method", "unknown"),
                "caption": t.get("caption"),
                "caption_number": "",
                "is_continued_caption": False,
                "caption_block_id": None,
            })

    raw_items.sort(key=lambda x: (x["page"], float(x["bbox"][1]) if x["bbox"] else 0.0))

    # 绑定题注（同页垂直距离最近）
    used_caption_ids: set = set()
    for item in raw_items:
        if item.get("caption"):
            m_t = re.match(r"^(?:Table|Tab\.?|表)\s*(\d+[a-z]?)", item["caption"], re.I)
            item["caption_number"] = m_t.group(1) if m_t else ""
            item["is_continued_caption"] = bool(re.search(r"(?:continued|cont\.|续表|\(续\)|（续）)", item["caption"], re.I))
            continue
        pno = item["page"]
        tb = item["bbox"]
        cands = [c for c in table_captions if c["page"] == pno and c["block_id"] not in used_caption_ids]
        if not cands:
            continue
        best = min(
            cands,
            key=lambda c: abs((float(c["bbox"][3]) if c.get("bbox") else 0.0) - (float(tb[1]) if tb else 0.0)),
        )
        item["caption"] = best["caption"]
        item["caption_number"] = best["number"]
        item["is_continued_caption"] = best["is_continued"]
        item["caption_block_id"] = best["block_id"]
        used_caption_ids.add(best["block_id"])

    # 检测未匹配结构化表的题注 -> 疑似图片型表格
    for cap in table_captions:
        if cap["block_id"] in used_caption_ids or cap["is_continued"]:
            continue
        pno = cap["page"]
        imgs = page_images.get(pno) or []
        if imgs:
            anomalies.append({
                "code": "image_table_or_equation_suspected",
                "severity": "warning",
                "page": pno,
                "bbox": cap.get("bbox"),
                "block_id": cap["block_id"],
                "message": f"第 {pno} 页存在表格题注 '{cap['caption'][:60]}'，但未提取到结构化表格且同页含图像区块，疑似图片型表格。",
                "manual_action": f"请人工核查第 {pno} 页对应图像区域并转录表格数据。",
            })

    # 跨页续表合并
    merged_tables: List[Dict[str, Any]] = []
    for item in raw_items:
        ncols = max([len(r) for r in item["headers"]] + [len(r) for r in item["rows"]] + [0])
        pno = item["page"]
        _, ph = page_dims.get(pno, (612.0, 792.0))
        y0 = float(item["bbox"][1]) if item["bbox"] else 0.0

        can_merge = False
        if merged_tables:
            prev = merged_tables[-1]
            prev_last_page = prev["pages"][-1]
            _, prev_ph = page_dims.get(prev_last_page, (612.0, 792.0))
            prev_last_bbox = prev["bboxes"][-1]["bbox"] if prev["bboxes"] else None
            prev_y1 = float(prev_last_bbox[3]) if prev_last_bbox else prev_ph
            prev_ncols = prev["num_cols"]

            # 检查两表之间是否有新章节打断
            intervening_section = any(
                (s["page"] == pno and s.get("bbox") and float(s["bbox"][1]) < y0)
                for s in sections
            )
            if pno == prev_last_page + 1 and y0 <= ph * 0.42 and prev_y1 >= prev_ph * 0.50 and not intervening_section:
                same_num = bool(item["caption_number"] and item["caption_number"] == prev.get("caption_number"))
                if item["is_continued_caption"] and (same_num or not item["caption_number"]):
                    can_merge = True
                elif not item["caption"] and ncols == prev_ncols and ncols > 0:
                    can_merge = True

        if can_merge:
            prev = merged_tables[-1]
            # 去除跨页重复表头
            prev_hdr_norm = [
                [re.sub(r"\s+", " ", c).strip().lower() for c in hr] for hr in prev["headers"]
            ]
            curr_hdr_norm = [
                [re.sub(r"\s+", " ", c).strip().lower() for c in hr] for hr in item["headers"]
            ]
            rows_to_add: List[List[str]] = []
            if curr_hdr_norm != prev_hdr_norm:
                rows_to_add.extend(item["headers"])
            rows_to_add.extend(item["rows"])

            row_offset = len(prev["headers"]) + len(prev["rows"])
            for mc in item["merged_cells"]:
                mc_shifted = dict(mc)
                mc_shifted["row"] = int(mc["row"]) + row_offset
                if isinstance(mc.get("merged_with"), list) and len(mc["merged_with"]) == 2:
                    mc_shifted["merged_with"] = [int(mc["merged_with"][0]) + row_offset, int(mc["merged_with"][1])]
                prev["merged_cells"].append(mc_shifted)

            prev["rows"].extend(rows_to_add)
            prev["pages"].append(pno)
            prev["bboxes"].append({"page": pno, "bbox": item["bbox"]})
            prev["continuation_merged"] = True
            prev["num_cols"] = max(prev["num_cols"], ncols)
            prev["markdown"] = _render_markdown_table(prev["headers"], prev["rows"])
        else:
            tid = f"tbl_{len(merged_tables) + 1}"
            merged_tables.append({
                "table_id": tid,
                "caption": item["caption"],
                "caption_number": item["caption_number"],
                "caption_block_id": item["caption_block_id"],
                "pages": [pno],
                "page": pno,
                "bbox": item["bbox"],
                "bboxes": [{"page": pno, "bbox": item["bbox"]}],
                "num_cols": ncols,
                "headers": item["headers"],
                "rows": item["rows"],
                "merged_cells": item["merged_cells"],
                "continuation_merged": False,
                "extraction_method": item["extraction_method"],
                "markdown": _render_markdown_table(item["headers"], item["rows"]),
            })

    return merged_tables, anomalies


# ---------------------------------------------------------------------------
# 统一文档加载管道（真实 PDF 与 .layout.json 均走同一套算法）
# ---------------------------------------------------------------------------

def load_input_document(input_dir: Path, tools: Dict[str, Any]) -> Dict[str, Any]:
    pdfs = sorted(p for p in input_dir.rglob("*.pdf") if p.is_file())
    layouts = sorted(p for p in input_dir.rglob("*.layout.json") if p.is_file())

    if pdfs:
        pdf_path = pdfs[0]
        diag = inspect_pdf_binary(pdf_path)
        if diag.get("error"):
            return {
                "source_files": [str(p.relative_to(input_dir)) for p in pdfs],
                "primary_file": str(pdf_path.relative_to(input_dir)),
                "file_diagnostics": diag,
                "pages": [],
                "backend": "binary_diagnostic",
                "anomalies": [{
                    "code": "corrupted_pdf",
                    "severity": "error",
                    "page": None,
                    "bbox": None,
                    "message": f"PDF 文件 {pdf_path.name} 无法读取或结构损坏 ({diag['error']})。",
                    "manual_action": "请检查源文件完整性并替换为未损坏的 PDF。",
                }],
            }
        if diag.get("encrypted"):
            # 先尝试 fitz 空密码打开，若仍加密则诚实拒答
            if tools["python_packages"].get("fitz"):
                res = extract_pdf_with_fitz(pdf_path)
                if res["pages"]:
                    if tools["python_packages"].get("pdfplumber"):
                        enrich_tables_with_pdfplumber(pdf_path, res["pages"])
                    res["anomalies"].extend(apply_ocr_for_scanned_pages(res["pages"], pdf_path, tools))
                    return {
                        "source_files": [str(p.relative_to(input_dir)) for p in pdfs],
                        "primary_file": str(pdf_path.relative_to(input_dir)),
                        "file_diagnostics": diag,
                        **res,
                    }
            return {
                "source_files": [str(p.relative_to(input_dir)) for p in pdfs],
                "primary_file": str(pdf_path.relative_to(input_dir)),
                "file_diagnostics": diag,
                "pages": [],
                "backend": "binary_diagnostic",
                "anomalies": [{
                    "code": "encrypted_pdf",
                    "severity": "error",
                    "page": None,
                    "bbox": None,
                    "message": f"PDF 文件 {pdf_path.name} 检测到 /Encrypt 加密字典且未提供密码，拒绝猜测内容。",
                    "manual_action": "请提供解密后的 PDF 或密码后重新解析。",
                }],
            }

        # 按优先级调用真实 PDF 后端
        res: Dict[str, Any] = {"pages": [], "backend": "none", "anomalies": []}
        if tools["python_packages"].get("fitz"):
            try:
                res = extract_pdf_with_fitz(pdf_path)
            except Exception as exc:
                res["anomalies"].append({
                    "code": "backend_fallback", "severity": "warning", "page": None, "bbox": None,
                    "message": f"fitz 提取异常 ({exc})，尝试下一后端。",
                    "manual_action": "检查 PDF 内部对象是否规范。",
                })
        if not res["pages"] and tools["cli_tools"].get("pdftotext"):
            res = extract_pdf_with_pdftotext(pdf_path, tools["cli_tools"]["pdftotext"])
        if not res["pages"] and (tools["python_packages"].get("pypdf") or tools["python_packages"].get("PyPDF2")):
            try:
                res = extract_pdf_with_pypdf(pdf_path)
            except Exception:
                pass
        if not res["pages"]:
            res = extract_pdf_native_stdlib(pdf_path)

        if res["pages"] and tools["python_packages"].get("pdfplumber"):
            enrich_tables_with_pdfplumber(pdf_path, res["pages"])

        if res["pages"]:
            res["anomalies"].extend(apply_ocr_for_scanned_pages(res["pages"], pdf_path, tools))
        elif not any(a["code"] in REFUSAL_ANOMALY_CODES for a in res["anomalies"]):
            res["anomalies"].append({
                "code": "corrupted_pdf",
                "severity": "error",
                "page": None,
                "bbox": None,
                "message": f"未能从 {pdf_path.name} 解析出任何页面对象。",
                "manual_action": "请验证 PDF 是否损坏或需使用专用 PDF 工具修复。",
            })

        return {
            "source_files": [str(p.relative_to(input_dir)) for p in pdfs],
            "primary_file": str(pdf_path.relative_to(input_dir)),
            "file_diagnostics": diag,
            **res,
        }

    if layouts:
        lp = layouts[0]
        data, err = read_json_safe(lp)
        if err or not isinstance(data, dict) or not isinstance(data.get("pages"), list):
            return {
                "source_files": [str(p.relative_to(input_dir)) for p in layouts],
                "primary_file": str(lp.relative_to(input_dir)),
                "file_diagnostics": {"error": err or "invalid_layout_json"},
                "pages": [],
                "backend": "layout_json",
                "anomalies": [{
                    "code": "corrupted_pdf",
                    "severity": "error",
                    "page": None,
                    "bbox": None,
                    "message": f"版面输入文件 {lp.name} 解析失败 ({err or '缺少 pages 列表'})。",
                    "manual_action": "请检查输入文件格式。",
                }],
            }
        pages = copy.deepcopy(data["pages"])
        for p in pages:
            p.setdefault("backend", "layout_json")
            p.setdefault("bbox_available", True)
            p.setdefault("images", [])
            p.setdefault("tables", [])
            for b in p.get("blocks") or []:
                b.setdefault("page", p["page"])
                b.setdefault("extraction_method", "layout_json")
        ocr_anoms = apply_ocr_for_scanned_pages(pages, None, tools)
        return {
            "source_files": [str(p.relative_to(input_dir)) for p in layouts],
            "primary_file": str(lp.relative_to(input_dir)),
            "file_diagnostics": {"format": "layout_json", "pages": len(pages)},
            "pages": pages,
            "backend": "layout_json",
            "anomalies": ocr_anoms,
        }

    return {
        "source_files": [],
        "primary_file": None,
        "file_diagnostics": {"error": "missing_input_pdf"},
        "pages": [],
        "backend": "none",
        "anomalies": [{
            "code": "missing_input_pdf",
            "severity": "error",
            "page": None,
            "bbox": None,
            "message": f"输入目录 {input_dir} 未找到任何 .pdf（或 .layout.json）文档。",
            "manual_action": "请确认 /input 目录下已放置待解析的科研 PDF 文件。",
        }],
    }


# ---------------------------------------------------------------------------
# 子命令 1：prep
# ---------------------------------------------------------------------------

def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    tools = probe_tools()
    case_data, case_err = read_json_safe(input_dir / "case.json")
    task_md_path = input_dir / "task.md"
    task_text = task_md_path.read_text(encoding="utf-8", errors="replace") if task_md_path.exists() else ""
    contract_info = extract_contract_info(case_data, task_text)

    loaded = load_input_document(input_dir, tools)
    pages = loaded["pages"]
    all_anomalies: List[Dict[str, Any]] = list(loaded.get("anomalies") or [])

    headers_footers, hf_signatures, hf_anoms = detect_and_strip_headers_footers(pages)
    all_anomalies.extend(hf_anoms)

    body_font_size = _estimate_body_font_size(pages)
    struct = build_document_structure(pages, body_font_size)
    all_anomalies.extend(struct["anomalies"])

    tables, tbl_anoms = merge_and_normalize_tables(
        pages, struct["table_captions"], struct["sections"]
    )
    all_anomalies.extend(tbl_anoms)

    page_dims = {
        str(p["page"]): {"width": float(p.get("width", 612.0)), "height": float(p.get("height", 792.0))}
        for p in pages
    }

    work_index = {
        "generated_at": now_iso(),
        "case_id": contract_info["case_id"],
        "primary_file": loaded["primary_file"],
        "source_files": loaded["source_files"],
        "backend": loaded["backend"],
        "total_pages": len(pages),
        "page_dimensions": page_dims,
        "body_font_size": body_font_size,
        "metadata": struct["metadata"],
        "page_summaries": struct["page_summaries"],
        "sections": struct["sections"],
        "blocks": struct["blocks"],
        "tables": tables,
        "equations": struct["equations"],
        "figures": struct["figures"],
        "footnotes": struct["footnotes"],
        "references": struct["references"],
        "headers_footers": headers_footers,
        "hf_signatures": hf_signatures,
        "anomalies": all_anomalies,
    }

    case_brief = {
        "generated_at": now_iso(),
        "input_dir": str(input_dir),
        "case_json_error": case_err,
        "case_id": contract_info["case_id"],
        "output_contract": contract_info,
        "tool_inventory": tools,
        "file_diagnostics": loaded["file_diagnostics"],
        "primary_file": loaded["primary_file"],
        "source_files": loaded["source_files"],
        "backend": loaded["backend"],
        "stats": {
            "total_pages": len(pages),
            "blocks": len(struct["blocks"]),
            "sections": len(struct["sections"]),
            "tables": len(tables),
            "continuation_tables_merged": sum(1 for t in tables if t["continuation_merged"]),
            "equations": len(struct["equations"]),
            "figures": len(struct["figures"]),
            "footnotes": len(struct["footnotes"]),
            "references": len(struct["references"]),
            "headers_footers_stripped": len(headers_footers),
            "anomalies": len(all_anomalies),
        },
    }

    # 构建待复核重点目标清单，引导 Agent 高效聚焦
    review_targets: List[Dict[str, Any]] = []
    for a in all_anomalies:
        review_targets.append({
            "kind": "anomaly",
            "code": a["code"],
            "page": a.get("page"),
            "block_id": a.get("block_id"),
            "hint": a["message"],
        })
    for t in tables:
        if t["continuation_merged"] or t["merged_cells"]:
            review_targets.append({
                "kind": "table_check",
                "table_id": t["table_id"],
                "pages": t["pages"],
                "hint": f"跨页合并={t['continuation_merged']}, 合并单元格={len(t['merged_cells'])}",
            })
    for eq in struct["equations"]:
        review_targets.append({
            "kind": "equation_check",
            "equation_id": eq["equation_id"],
            "page": eq["page"],
            "hint": f"公式 {eq.get('equation_number') or eq['equation_id']}: {eq['raw_text'][:60]}",
        })

    draft_template = {
        "case_id": contract_info["case_id"],
        "status_override": None,
        "summary": (
            f"已完成 {loaded['primary_file'] or '无有效文件'} 的确定性解析（共 {len(pages)} 页、"
            f"{len(struct['sections'])} 个章节、{len(struct['blocks'])} 个区块、{len(tables)} 张表、"
            f"{len(struct['equations'])} 个公式；剥离 {len(headers_footers)} 条页眉页脚；"
            f"检测到 {len(all_anomalies)} 项异常）。"
        ),
        "metadata_overrides": {
            "title": None,
            "authors": None,
            "affiliations": None,
            "abstract": None,
            "keywords": None,
        },
        "block_edits": [],
        "table_edits": [],
        "equation_edits": [],
        "extra_fields": {},
        "uncertainty_notes": [],
        "change_records": [],
        "_review_targets": review_targets[:30],
    }

    # 生成高信息密度 ingest_brief.md
    brief_lines = [
        f"# 解析摄入简报（case_id: {contract_info['case_id']}）",
        "",
        f"- **主文档**：`{loaded['primary_file']}`（后端：`{loaded['backend']}`，页数：`{len(pages)}`，正文中位字号：`{body_font_size}pt`）",
        f"- **契约必填字段**：`{', '.join(contract_info['required_fields']) or '(标准结构)'}`",
        f"- **允许状态枚举**：`{', '.join(contract_info['status_enum'])}`",
        f"- **结构统计**：章节 `{len(struct['sections'])}` | 区块 `{len(struct['blocks'])}` | 表格 `{len(tables)}`（跨页合并 `{sum(1 for t in tables if t['continuation_merged'])}`）| 公式 `{len(struct['equations'])}` | 图题注 `{len(struct['figures'])}` | 脚注 `{len(struct['footnotes'])}` | 参考文献 `{len(struct['references'])}` | 已剥离页眉页脚 `{len(headers_footers)}`",
        "",
        "## 文档元数据识别",
        f"- Title: {struct['metadata'].get('title') or '(未识别)'}",
        f"- Authors: {', '.join(struct['metadata'].get('authors') or []) or '(未识别)'}",
        f"- Abstract: {(struct['metadata'].get('abstract') or '(未识别)')[:240]}",
        "",
        "## 页面栏式摘要",
    ]
    for ps in struct["page_summaries"]:
        brief_lines.append(
            f"- Page {ps['page']}: {ps['width']}x{ps['height']} | 识别栏数={ps['detected_columns']} | 区块={ps['block_count']} | 表={ps['table_count']} | 图={ps['image_count']} | 脚注={ps['footnote_count']}"
        )
    brief_lines.extend(["", "## 章节层级树"])
    if struct["sections"]:
        for s in struct["sections"]:
            indent = "  " * (s["level"] - 1)
            brief_lines.append(f"{indent}- [{s['section_id']}] {s['number']} {s['title']} (p.{s['page']}, bbox={s['bbox']})")
    else:
        brief_lines.append("- (未识别到编号或标准章节标题)")

    brief_lines.extend(["", "## 异常与高风险复核清单"])
    if all_anomalies:
        for a in all_anomalies:
            brief_lines.append(f"- **[{a['code']}]** (p.{a.get('page')}, severity={a.get('severity')}): {a['message']}")
    else:
        brief_lines.append("- 未检测到加密、损坏、扫描无文字层、乱码或页码跳号异常。")

    if task_text.strip():
        brief_lines.extend(["", "## 任务要求摘录（task.md）", task_text.strip()[:800]])

    atomic_write_json(work_dir / "case_brief.json", case_brief)
    atomic_write_json(work_dir / "work_index.json", work_index)
    atomic_write_json(work_dir / "draft.template.json", draft_template)
    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines) + "\n")

    print(json.dumps({
        "ok": True,
        "case_id": contract_info["case_id"],
        "backend": loaded["backend"],
        "stats": case_brief["stats"],
        "work_files": ["ingest_brief.md", "case_brief.json", "work_index.json", "draft.template.json"],
    }, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 子命令 2：read（分页与按条件检索）
# ---------------------------------------------------------------------------

def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    work_index, err = read_json_safe(work_dir / "work_index.json")
    if err or not isinstance(work_index, dict):
        print(json.dumps({"ok": False, "error": err or "missing_work_index"}, ensure_ascii=False))
        return 1

    if args.anomalies:
        print(json.dumps({
            "total": len(work_index.get("anomalies") or []),
            "anomalies": work_index.get("anomalies") or [],
        }, ensure_ascii=False, indent=2))
        return 0

    if args.tables:
        tbls = work_index.get("tables") or []
        if args.page is not None:
            tbls = [t for t in tbls if args.page in (t.get("pages") or [t.get("page")])]
        print(json.dumps({"total": len(tbls), "tables": tbls[args.start : args.start + args.limit]}, ensure_ascii=False, indent=2))
        return 0

    blocks = list(work_index.get("blocks") or [])
    if args.page is not None:
        blocks = [b for b in blocks if b.get("page") == args.page]
    if args.section:
        blocks = [b for b in blocks if b.get("section_id") == args.section]
    if args.type:
        blocks = [b for b in blocks if b.get("type") == args.type]
    if args.search:
        q = args.search.lower()
        blocks = [b for b in blocks if q in (b.get("text") or "").lower()]

    sliced = blocks[args.start : args.start + args.limit]
    print(json.dumps({
        "total_matched": len(blocks),
        "start": args.start,
        "returned": len(sliced),
        "items": sliced,
    }, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 子命令 3：build（合并校对 + 六大确定性硬门禁校验 + 原子导出）
# ---------------------------------------------------------------------------

LATEX_OP_TO_CHAR = {
    "\\cdot": "·", "\\times": "×", "\\pm": "±", "\\div": "÷",
    "\\leq": "≤", "\\le": "≤", "\\geq": "≥", "\\ge": "≥",
    "\\neq": "≠", "\\ne": "≠", "\\approx": "≈", "\\infty": "∞",
    "\\sum": "∑", "\\prod": "∏", "\\int": "∫", "\\partial": "∂",
    "\\nabla": "∇", "\\sqrt": "√", "\\in": "∈", "\\notin": "∉",
    "\\to": "→", "\\rightarrow": "→", "\\leftrightarrow": "↔",
}
UNICODE_SCRIPT_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉", "01234567890123456789")


def _extract_symbol_fingerprint(text: str) -> Dict[str, Any]:
    """提取公式/文本中的希腊字母、数学算符、公式编号与关键数值，用于符号保真校验。"""
    norm = text.translate(UNICODE_SCRIPT_DIGITS)
    for cmd, ch in LATEX_GREEK_TO_CHAR.items():
        norm = norm.replace(cmd, ch)
    for cmd, ch in LATEX_OP_TO_CHAR.items():
        norm = norm.replace(cmd, ch)
    greeks = sorted({ch for ch in norm if ch in GREEK_CHARS})
    math_ops = sorted({ch for ch in norm if ch in MATH_OPERATORS or ch in "=≤≥≠≈±×÷∑∏∫∂∇√"})
    eq_nums = re.findall(r"\(\d+(?:\.\d+)?[a-z]?\)\s*$", text.strip())
    numbers = re.findall(r"(?<![A-Za-z_])\d+(?:\.\d+)?", norm)
    return {
        "greeks": greeks,
        "math_ops": math_ops,
        "eq_nums": eq_nums,
        "numbers": numbers,
    }


def _check_symbol_preservation(orig_text: str, edited_text: str) -> List[str]:
    """校验校对后是否发生希腊字母、数学算符、公式编号或数值的意外丢失/篡改。"""
    orig_fp = _extract_symbol_fingerprint(orig_text)
    edit_fp = _extract_symbol_fingerprint(edited_text)
    drifts: List[str] = []

    missing_greek = set(orig_fp["greeks"]) - set(edit_fp["greeks"])
    if missing_greek:
        drifts.append(f"丢失希腊字母: {''.join(sorted(missing_greek))}")

    missing_ops = set(orig_fp["math_ops"]) - set(edit_fp["math_ops"])
    if missing_ops:
        drifts.append(f"丢失数学算符: {''.join(sorted(missing_ops))}")

    if orig_fp["eq_nums"] and orig_fp["eq_nums"] != edit_fp["eq_nums"]:
        drifts.append(f"公式编号变更或丢失: 原={orig_fp['eq_nums']} -> 改={edit_fp['eq_nums']}")

    # 对含公式或数值的数据检查关键数值集合是否篡改（仅在原文含希腊字母或数学符号或公式编号时严格校验数值）
    if orig_fp["greeks"] or orig_fp["math_ops"] or orig_fp["eq_nums"]:
        orig_cnt = collections.Counter(orig_fp["numbers"])
        edit_cnt = collections.Counter(edit_fp["numbers"])
        if orig_cnt != edit_cnt:
            drifts.append(f"公式数值集合变化: 原={orig_fp['numbers']} -> 改={edit_fp['numbers']}")

    return drifts


def _render_parsed_markdown(
    metadata: Dict[str, Any],
    blocks: List[Dict[str, Any]],
    tables: List[Dict[str, Any]],
    footnotes: List[Dict[str, Any]],
    anomalies: List[Dict[str, Any]],
) -> str:
    lines: List[str] = []
    if metadata.get("title"):
        lines.append(f"# {metadata['title']}")
        lines.append("")
    if metadata.get("authors"):
        lines.append(f"**Authors:** {'; '.join(metadata['authors'])}")
    if metadata.get("affiliations"):
        lines.append(f"**Affiliations:** {'; '.join(metadata['affiliations'])}")
    if metadata.get("authors") or metadata.get("affiliations"):
        lines.append("")

    # 按页索引表格，方便插在对应页的阅读流之后或题注附近
    tables_by_cap: Dict[str, Dict[str, Any]] = {
        t["caption_block_id"]: t for t in tables if t.get("caption_block_id")
    }
    emitted_tables: set = set()

    for blk in blocks:
        btype = blk["type"]
        if btype in ("header", "footer"):
            continue
        pno = blk["page"]
        bbox = blk.get("bbox")
        anchor = f"[p.{pno} | bbox:{bbox}]" if bbox else f"[p.{pno} | bbox:unavailable]"
        txt = blk["text"]

        if btype == "title":
            lines.append(f"<!-- {blk['block_id']} {anchor} -->")
            continue
        if btype == "section_heading":
            # 查找对应层级
            lvl = 2
            m_num = re.match(r"^(\d+(?:\.\d+)*)", txt)
            if m_num:
                lvl = min(6, m_num.group(1).count(".") + 2)
            lines.extend(["", f"{'#' * lvl} {txt}  ", f"<sub>`{blk['block_id']}` {anchor}</sub>", ""])
        elif btype == "abstract":
            lines.extend(["", f"## Abstract  ", f"{txt}  ", f"<sub>`{blk['block_id']}` {anchor}</sub>", ""])
        elif btype == "equation":
            lines.extend(["", f"```math\n{txt}\n```", f"<sub>`{blk['block_id']}` {anchor}</sub>", ""])
        elif btype == "unreadable":
            lines.extend(["", f"> **[UNREADABLE]** {txt} `{blk['block_id']}` {anchor}", ""])
        else:
            lines.extend([f"{txt}  ", f"<sub>`{blk['block_id']}` {anchor}</sub>", ""])

        if blk["block_id"] in tables_by_cap:
            tbl = tables_by_cap[blk["block_id"]]
            if tbl["table_id"] not in emitted_tables:
                emitted_tables.add(tbl["table_id"])
                lines.extend([
                    "",
                    f"**[{tbl['table_id']}]** pages={tbl['pages']} bboxes={tbl['bboxes']}",
                    tbl["markdown"],
                    "",
                ])

    # 输出未挂靠题注的表格
    for tbl in tables:
        if tbl["table_id"] not in emitted_tables:
            lines.extend([
                "",
                f"### {tbl.get('caption') or tbl['table_id']}",
                f"<sub>`{tbl['table_id']}` pages={tbl['pages']} bboxes={tbl['bboxes']}</sub>",
                "",
                tbl["markdown"],
                "",
            ])

    if footnotes:
        lines.extend(["", "---", "## Footnotes"])
        for fn in footnotes:
            lines.append(f"- `{fn['footnote_id']}` [p.{fn['page']} | bbox:{fn.get('bbox')}]: {fn['text']}")

    if anomalies:
        lines.extend(["", "---", "## Parsing Anomalies & Limitations"])
        for a in anomalies:
            lines.append(f"- **[{a['code']}]** (p.{a.get('page')}, bbox={a.get('bbox')}): {a['message']}")

    return "\n".join(lines).strip() + "\n"


def _map_dynamic_contract_fields(
    result_payload: Dict[str, Any],
    contract_info: Dict[str, Any],
    parsed_md: str,
    extra_fields: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """将标准解析产物动态映射到 case.json 中 output_contract 声明的全部必填字段。"""
    alias_lookup: Dict[str, Any] = {
        "case_id": result_payload["case_id"],
        "status": result_payload["status"],
        "summary": result_payload["summary"],
        "parsed_document": parsed_md,
        "markdown": parsed_md,
        "full_text": parsed_md,
        "document_markdown": parsed_md,
        "metadata": result_payload["document_metadata"],
        "document_metadata": result_payload["document_metadata"],
        "sections": result_payload["sections"],
        "section_tree": result_payload["sections"],
        "parsed_sections": result_payload["sections"],
        "blocks": result_payload["blocks"],
        "parsed_blocks": result_payload["blocks"],
        "chunks": result_payload["blocks"],
        "tables": result_payload["tables"],
        "extracted_tables": result_payload["tables"],
        "equations": result_payload["equations"],
        "formulas": result_payload["equations"],
        "figures": result_payload["figures"],
        "captions": result_payload["figures"],
        "references": result_payload["references"],
        "footnotes": result_payload["footnotes"],
        "headers_footers": result_payload["headers_footers"],
        "anomalies": result_payload["anomalies"],
        "issues": result_payload["anomalies"],
        "sources": result_payload["sources"],
        "evidence": result_payload["sources"],
        "provenance": result_payload["provenance_map"],
        "provenance_map": result_payload["provenance_map"],
        "anchors": result_payload["provenance_map"],
        "uncertainty": result_payload["uncertainty"],
        "limitations": result_payload["uncertainty"],
        "change_records": result_payload["change_records"],
        "artifacts": result_payload["artifacts"],
    }

    # 先合入用户通过 draft.extra_fields / --extra-fields 显式提供的值
    for k, v in extra_fields.items():
        result_payload[k] = v

    missing_required: List[str] = []
    for req_field in contract_info.get("required_fields") or []:
        if req_field in result_payload and result_payload[req_field] is not None:
            continue
        low = req_field.lower()
        if low in alias_lookup:
            result_payload[req_field] = alias_lookup[low]
        elif req_field in alias_lookup:
            result_payload[req_field] = alias_lookup[req_field]
        else:
            missing_required.append(req_field)

    return result_payload, missing_required


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = args.mode

    work_index, err_w = read_json_safe(work_dir / "work_index.json")
    case_brief, err_c = read_json_safe(work_dir / "case_brief.json")
    if err_w or not isinstance(work_index, dict) or err_c or not isinstance(case_brief, dict):
        print(json.dumps({"ok": False, "error": err_w or err_c or "missing_prep_outputs"}, ensure_ascii=False))
        return 1

    # 加载 draft 补丁
    draft_path: Optional[Path] = None
    if args.draft:
        draft_path = Path(args.draft)
    elif (work_dir / "draft.json").exists():
        draft_path = work_dir / "draft.json"
    elif (work_dir / "draft.template.json").exists():
        draft_path = work_dir / "draft.template.json"

    draft: Dict[str, Any] = {}
    if draft_path and draft_path.exists():
        loaded_d, err_d = read_json_safe(draft_path)
        if err_d or not isinstance(loaded_d, dict):
            print(json.dumps({"ok": False, "error": f"draft_read_error: {err_d}"}, ensure_ascii=False))
            return 1
        draft = loaded_d

    cli_extra: Dict[str, Any] = {}
    if args.extra_fields:
        ef_path = Path(args.extra_fields)
        if ef_path.exists():
            ef_val, _ = read_json_safe(ef_path)
            if isinstance(ef_val, dict):
                cli_extra = ef_val
        else:
            try:
                parsed = json.loads(args.extra_fields)
                if isinstance(parsed, dict):
                    cli_extra = parsed
            except Exception:
                pass

    # 深拷贝确定性解析基底
    metadata = copy.deepcopy(work_index.get("metadata") or {})
    blocks: List[Dict[str, Any]] = copy.deepcopy(work_index.get("blocks") or [])
    sections: List[Dict[str, Any]] = copy.deepcopy(work_index.get("sections") or [])
    tables: List[Dict[str, Any]] = copy.deepcopy(work_index.get("tables") or [])
    equations: List[Dict[str, Any]] = copy.deepcopy(work_index.get("equations") or [])
    figures: List[Dict[str, Any]] = copy.deepcopy(work_index.get("figures") or [])
    footnotes: List[Dict[str, Any]] = copy.deepcopy(work_index.get("footnotes") or [])
    references: List[Dict[str, Any]] = copy.deepcopy(work_index.get("references") or [])
    headers_footers: List[Dict[str, Any]] = copy.deepcopy(work_index.get("headers_footers") or [])
    hf_signatures = set(work_index.get("hf_signatures") or [])
    hf_exact_texts = {re.sub(r"\s+", " ", h.get("text", "")).strip().lower() for h in headers_footers if h.get("text")}
    anomalies: List[Dict[str, Any]] = copy.deepcopy(work_index.get("anomalies") or [])
    total_pages = int(work_index.get("total_pages") or 0)
    page_dims = work_index.get("page_dimensions") or {}
    contract_info = case_brief.get("output_contract") or {}

    block_by_id = {b["block_id"]: b for b in blocks}
    table_by_id = {t["table_id"]: t for t in tables}
    eq_by_id = {e["equation_id"]: e for e in equations}

    violations: List[Dict[str, Any]] = []
    change_records: List[Dict[str, Any]] = list(draft.get("change_records") or [])

    def _add_violation(code: str, target: str, message: str, fix: str, severity: str = "error") -> None:
        violations.append({
            "code": code,
            "severity": severity,
            "target": target,
            "message": message,
            "actionable_fix": fix,
        })

    # 1. 元数据覆写
    meta_ov = draft.get("metadata_overrides") or {}
    if isinstance(meta_ov, dict):
        for k in ("title", "authors", "affiliations", "abstract", "keywords"):
            if meta_ov.get(k) is not None:
                old_v = metadata.get(k)
                metadata[k] = meta_ov[k]
                change_records.append({
                    "target": f"metadata.{k}",
                    "action": "override",
                    "before": old_v,
                    "after": meta_ov[k],
                })

    # 2. 检查非法无来源新增区块（严禁凭空造块）
    for idx, added in enumerate(draft.get("added_blocks") or []):
        if not isinstance(added, dict) or not added.get("source_block_id") or added.get("source_block_id") not in block_by_id:
            _add_violation(
                "UNGROUNDED_CONTENT",
                f"added_blocks[{idx}]",
                "检测到无合法 source_block_id 来源锚点的新增区块，禁止凭空编造正文内容。",
                f"删除 draft.json 中 added_blocks[{idx}]，或仅通过 block_edits 校对已有 block_id。",
            )

    # 3. 合并 block_edits 并执行来源、不可读页防伪造、符号保真、页眉泄露检查
    for edit in draft.get("block_edits") or []:
        if not isinstance(edit, dict):
            continue
        bid = edit.get("block_id")
        if not bid or bid not in block_by_id:
            _add_violation(
                "UNGROUNDED_CONTENT",
                str(bid),
                f"block_edits 引用了不存在的 block_id={bid}，无法回链至原文提取结果。",
                f"检查 work_index.json 中的真实 block_id，移除无效编辑项 {bid}。",
            )
            continue
        blk = block_by_id[bid]
        orig_text = blk["text"]

        # 严禁擅自给不可读扫描页占位块填造正文
        if blk["type"] == "unreadable" and edit.get("text") and "[UNREADABLE" not in str(edit["text"]):
            _add_violation(
                "UNGROUNDED_CONTENT",
                bid,
                f"区块 {bid} (p.{blk['page']}) 为无文字层不可读扫描占位，严禁在无 OCR 证据下补写正文。",
                f"撤回对 {bid} 的正文编造，保留 unreadable 标记并在 uncertainty_notes 中说明人工接管需求。",
            )
            continue

        if "page" in edit and edit["page"] is not None:
            blk["page"] = edit["page"]
        if "bbox" in edit and edit["bbox"] is not None:
            blk["bbox"] = edit["bbox"]
        if "type" in edit and edit["type"] is not None:
            if edit["type"] not in VALID_BLOCK_TYPES:
                _add_violation(
                    "INVALID_BLOCK_TYPE",
                    bid,
                    f"区块类型 '{edit['type']}' 不在受控词表内。",
                    f"将 {bid}.type 改为合法类型之一：{sorted(VALID_BLOCK_TYPES)}。",
                )
            else:
                blk["type"] = edit["type"]
        if "section_id" in edit and edit["section_id"] is not None:
            blk["section_id"] = edit["section_id"]
        if "reading_order" in edit and edit["reading_order"] is not None:
            blk["reading_order"] = int(edit["reading_order"])

        if "text" in edit and edit["text"] is not None:
            new_text = str(edit["text"]).strip()
            # 符号与公式保真校验
            drifts = _check_symbol_preservation(orig_text, new_text)
            if drifts and (blk["type"] == "equation" or _extract_symbol_fingerprint(orig_text)["greeks"] or _extract_symbol_fingerprint(orig_text)["math_ops"]):
                _add_violation(
                    "FORMULA_SYMBOL_DRIFT",
                    bid,
                    f"校对区块 {bid} 导致公式/符号失真：{'; '.join(drifts)}。",
                    f"恢复 {bid} 中的原文希腊字母、数学算符、公式编号与数值：原文='{orig_text[:120]}'。",
                )
            blk["text"] = new_text
            change_records.append({
                "target": bid,
                "action": "edit_block_text",
                "reason": edit.get("reason") or "semantic_proofread",
                "before_preview": orig_text[:80],
                "after_preview": new_text[:80],
            })

    # 4. 合并 table_edits 并校验列数自洽
    for tedit in draft.get("table_edits") or []:
        if not isinstance(tedit, dict):
            continue
        tid = tedit.get("table_id")
        if not tid or tid not in table_by_id:
            _add_violation(
                "UNGROUNDED_CONTENT",
                str(tid),
                f"table_edits 引用了不存在的 table_id={tid}。",
                f"仅编辑 work_index.json 中真实存在的 table_id，移除 {tid}。",
            )
            continue
        tbl = table_by_id[tid]
        if tedit.get("caption") is not None:
            tbl["caption"] = str(tedit["caption"])
        if tedit.get("headers") is not None:
            tbl["headers"] = tedit["headers"]
        if tedit.get("rows") is not None:
            tbl["rows"] = tedit["rows"]
        tbl["markdown"] = _render_markdown_table(tbl["headers"], tbl["rows"])
        change_records.append({
            "target": tid,
            "action": "edit_table",
            "reason": tedit.get("reason") or "table_proofread",
        })

    # 5. 合并 equation_edits 并核验 LaTeX 与原文符号对齐
    for eedit in draft.get("equation_edits") or []:
        if not isinstance(eedit, dict):
            continue
        eid = eedit.get("equation_id")
        if not eid or eid not in eq_by_id:
            _add_violation(
                "UNGROUNDED_CONTENT",
                str(eid),
                f"equation_edits 引用了不存在的 equation_id={eid}。",
                f"移除无效 equation_id={eid}。",
            )
            continue
        eq = eq_by_id[eid]
        if eedit.get("equation_number") is not None:
            eq["equation_number"] = eedit["equation_number"]
        if eedit.get("latex") is not None:
            latex_str = str(eedit["latex"])
            drifts = _check_symbol_preservation(eq["raw_text"], latex_str + " " + (eq.get("equation_number") or ""))
            if drifts:
                _add_violation(
                    "FORMULA_SYMBOL_DRIFT",
                    eid,
                    f"公式 {eid} 的 LaTeX 对照与原文符号不一致：{'; '.join(drifts)}。",
                    f"修正 {eid}.latex 以保留原文全部希腊字母、算符与数值（原文：{eq['raw_text']}）。",
                )
            eq["latex"] = latex_str
            change_records.append({
                "target": eid,
                "action": "add_equation_latex",
                "reason": eedit.get("reason") or "equation_latex_alignment",
            })

    # 6. 全量定位锚点校验、页眉页脚泄露检测与阅读顺序/表格完整性校验
    blocks.sort(key=lambda b: (b["reading_order"], b["page"]))
    seen_orders: set = set()
    for blk in blocks:
        bid = blk["block_id"]
        pno = blk.get("page")
        if not isinstance(pno, int) or pno < 1 or (total_pages > 0 and pno > total_pages):
            _add_violation(
                "INVALID_BBOX_OR_PAGE",
                bid,
                f"区块 {bid} 的页码 page={pno} 越界（文档总页数={total_pages}）。",
                f"将 {bid}.page 修正为 1..{total_pages} 范围内的真实页码。",
            )
        pdim = page_dims.get(str(pno), {})
        bbox = blk.get("bbox")
        if bbox is None:
            if not blk.get("bbox_unavailable_reason"):
                _add_violation(
                    "MISSING_OR_INVALID_BBOX",
                    bid,
                    f"区块 {bid} 缺少 bbox 且未声明 bbox_unavailable_reason。",
                    f"补全 {bid} 的合法 [x0,y0,x1,y1] 坐标，或诚实填写 bbox_unavailable_reason。",
                )
        else:
            ok_geo, geo_msg = valid_bbox_geometry(bbox, pdim.get("width"), pdim.get("height"))
            if not ok_geo:
                _add_violation(
                    "INVALID_BBOX_OR_PAGE",
                    bid,
                    f"区块 {bid} 的 bbox 非法：{geo_msg}。",
                    f"修正 {bid}.bbox 为合法页面内坐标 [x0, y0, x1, y1]。",
                )

        if blk["reading_order"] in seen_orders:
            _add_violation(
                "READING_ORDER_CONFLICT",
                bid,
                f"区块 {bid} 存在重复的 reading_order={blk['reading_order']}。",
                "重新排列 reading_order 确保全局唯一递增。",
            )
        seen_orders.add(blk["reading_order"])

        # 页眉页脚泄露校验
        if blk["type"] not in ("header", "footer", "unreadable"):
            norm_t = re.sub(r"\s+", " ", blk["text"]).strip().lower()
            sig_t = normalize_hf_signature(blk["text"])
            leaked = False
            if norm_t in hf_exact_texts:
                leaked = True
            elif sig_t in hf_signatures:
                leaked = True
            else:
                for h_txt in hf_exact_texts:
                    if len(h_txt) >= 16 and h_txt in norm_t:
                        leaked = True
                        break
            if leaked:
                _add_violation(
                    "HEADER_FOOTER_LEAK",
                    bid,
                    f"正文区块 {bid} (p.{pno}) 混入了已识别的重复页眉/页脚内容：'{blk['text'][:80]}'。",
                    f"从 {bid} 中剔除重复页眉/页脚文本，保持页眉页脚与正文严格隔离。",
                )

    # 校验全部表格完整性
    for tbl in tables:
        tid = tbl["table_id"]
        if not tbl.get("pages") or not tbl.get("bboxes"):
            _add_violation(
                "INVALID_BBOX_OR_PAGE",
                tid,
                f"表格 {tid} 缺少 pages/bboxes 定位信息。",
                f"补全 {tid} 的页码与各页 bbox。",
            )
        all_rows = (tbl.get("headers") or []) + (tbl.get("rows") or [])
        col_lens = {len(r) for r in all_rows if r}
        if len(col_lens) > 1:
            _add_violation(
                "TABLE_INTEGRITY",
                tid,
                f"表格 {tid} 存在行列宽度不一致（检测到列数集合={sorted(col_lens)}）。",
                f"在 table_edits 中补齐 {tid} 各行单元格使其列数一致。",
            )

    # 7. 诚实状态推导与 HONEST_STATUS_GATE 校验
    has_refusal_anom = any(a.get("code") in REFUSAL_ANOMALY_CODES for a in anomalies)
    has_degrading_anom = any(a.get("code") in DEGRADING_ANOMALY_CODES for a in anomalies)
    readable_blocks = [b for b in blocks if b["type"] != "unreadable"]

    if has_refusal_anom or (total_pages == 0) or (len(readable_blocks) == 0):
        computed_canonical = "refused"
    elif has_degrading_anom or any(b["type"] == "unreadable" for b in blocks):
        computed_canonical = "partial"
    else:
        computed_canonical = "success"

    requested_override = draft.get("status_override")
    if requested_override is not None:
        req_low = str(requested_override).lower()
        claiming_success = req_low in {"success", "ok", "completed", "complete", "passed"}
        if claiming_success and computed_canonical in {"partial", "refused"}:
            _add_violation(
                "HONEST_STATUS_GATE",
                "status",
                f"文档存在未解决异常（推导状态应为 '{computed_canonical}'），禁止通过 status_override 虚报 '{requested_override}'。",
                f"将 draft.json 中的 status_override 设为 null 或 '{computed_canonical}'，并在 uncertainty_notes 说明限制。",
            )
        final_status = align_status_to_enum(str(requested_override), contract_info.get("status_enum") or [])
    else:
        final_status = align_status_to_enum(computed_canonical, contract_info.get("status_enum") or [])

    # 8. 整理 uncertainty、sources、provenance_map
    uncertainty: List[Dict[str, Any]] = []
    for a in anomalies:
        uncertainty.append({
            "code": a["code"],
            "page": a.get("page"),
            "bbox": a.get("bbox"),
            "reason": a["message"],
            "manual_action": a.get("manual_action") or "请人工复核对应页面区域。",
        })
    for note in draft.get("uncertainty_notes") or []:
        if isinstance(note, str) and note.strip():
            uncertainty.append({"code": "manual_note", "page": None, "bbox": None, "reason": note.strip()})
        elif isinstance(note, dict):
            uncertainty.append(note)

    provenance_map = [
        {
            "block_id": b["block_id"],
            "type": b["type"],
            "page": b["page"],
            "bbox": b.get("bbox"),
            "section_id": b.get("section_id"),
            "confidence": b.get("confidence"),
        }
        for b in blocks
    ]

    sources = [
        {
            "file": work_index.get("primary_file"),
            "backend": work_index.get("backend"),
            "total_pages": total_pages,
            "blocks_grounded": len(provenance_map),
            "tables_grounded": len(tables),
            "equations_grounded": len(equations),
        }
    ]

    parsed_md = _render_parsed_markdown(metadata, blocks, tables, footnotes, anomalies)

    structure_payload = {
        "case_id": contract_info.get("case_id", work_index.get("case_id")),
        "primary_file": work_index.get("primary_file"),
        "backend": work_index.get("backend"),
        "total_pages": total_pages,
        "page_dimensions": page_dims,
        "page_summaries": work_index.get("page_summaries") or [],
        "document_metadata": metadata,
        "sections": sections,
        "blocks": blocks,
        "equations": equations,
        "figures": figures,
        "footnotes": footnotes,
        "references": references,
        "headers_footers": headers_footers,
        "anomalies": anomalies,
    }

    tables_payload = {
        "case_id": contract_info.get("case_id", work_index.get("case_id")),
        "primary_file": work_index.get("primary_file"),
        "total_tables": len(tables),
        "continuation_tables_merged": sum(1 for t in tables if t.get("continuation_merged")),
        "tables": tables,
    }

    merged_extra: Dict[str, Any] = {}
    if isinstance(draft.get("extra_fields"), dict):
        merged_extra.update(draft["extra_fields"])
    merged_extra.update(cli_extra)

    result_payload: Dict[str, Any] = {
        "case_id": contract_info.get("case_id", work_index.get("case_id")),
        "status": final_status,
        "computed_status": computed_canonical,
        "mode": mode,
        "generated_at": now_iso(),
        "summary": draft.get("summary") or f"科研 PDF 解析完成，状态={final_status}。",
        "document_metadata": metadata,
        "sections": sections,
        "blocks": blocks,
        "tables": tables,
        "equations": equations,
        "figures": figures,
        "footnotes": footnotes,
        "references": references,
        "headers_footers": headers_footers,
        "anomalies": anomalies,
        "provenance_map": provenance_map,
        "sources": sources,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "artifacts": {
            "result_json": "result.json",
            "parsed_document_md": "parsed_document.md",
            "structure_json": "structure.json",
            "tables_json": "tables.json",
        },
    }

    result_payload, missing_contract = _map_dynamic_contract_fields(
        result_payload, contract_info, parsed_md, merged_extra
    )
    for mf in missing_contract:
        _add_violation(
            "MISSING_CONTRACT_FIELD",
            mf,
            f"输出契约要求的必填字段 '{mf}' 尚未填充。",
            f"在 draft.json 的 extra_fields 中为 '{mf}' 提供基于原文的真实值。",
        )

    blocking_errors = [v for v in violations if v["severity"] == "error"]
    passed = len(blocking_errors) == 0

    result_payload["validation_report"] = {
        "mode": mode,
        "passed": passed,
        "error_count": len(blocking_errors),
        "violations": violations,
    }

    actionable_fixes = [
        {"code": v["code"], "target": v["target"], "fix": v["actionable_fix"]}
        for v in blocking_errors
    ]

    # draft 模式总是原子落盘保底；final 模式仅在全部门禁通过时原子写入最终产物
    if mode == "draft" or passed:
        atomic_write_text(out_dir / "parsed_document.md", parsed_md)
        atomic_write_json(out_dir / "structure.json", structure_payload)
        atomic_write_json(out_dir / "tables.json", tables_payload)
        atomic_write_json(out_dir / "result.json", result_payload)

    summary_out = {
        "ok": passed if mode == "final" else True,
        "mode": mode,
        "status": final_status,
        "passed": passed,
        "error_count": len(blocking_errors),
        "metrics": {
            "total_pages": total_pages,
            "blocks": len(blocks),
            "sections": len(sections),
            "tables": len(tables),
            "continuation_tables_merged": sum(1 for t in tables if t.get("continuation_merged")),
            "equations": len(equations),
            "headers_footers_stripped": len(headers_footers),
            "anomalies": len(anomalies),
        },
        "actionable_fixes": actionable_fixes,
        "out_dir": str(out_dir),
    }
    print(json.dumps(summary_out, ensure_ascii=False, indent=2))
    return 0 if (mode == "draft" or passed) else 2


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Research PDF Parsing Studio (prep / read / build)")
    sub = p.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="解析 PDF 与 case.json，建立结构化工作索引")
    p_prep.add_argument("--input-dir", required=True, help="输入目录（如 /input）")
    p_prep.add_argument("--work-dir", required=True, help="工作目录（如 /app/work）")
    p_prep.set_defaults(func=cmd_prep)

    p_read = sub.add_parser("read", help="分页与条件检索已解析区块、表格或异常")
    p_read.add_argument("--work-dir", required=True, help="工作目录（如 /app/work）")
    p_read.add_argument("--page", type=int, default=None)
    p_read.add_argument("--section", type=str, default=None)
    p_read.add_argument("--type", type=str, default=None)
    p_read.add_argument("--search", type=str, default=None)
    p_read.add_argument("--tables", action="store_true")
    p_read.add_argument("--anomalies", action="store_true")
    p_read.add_argument("--start", type=int, default=0)
    p_read.add_argument("--limit", type=int, default=25)
    p_read.set_defaults(func=cmd_read)

    p_build = sub.add_parser("build", help="合并校对补丁、运行确定性门禁并原子导出交付物")
    p_build.add_argument("--work-dir", required=True, help="工作目录（如 /app/work）")
    p_build.add_argument("--out-dir", required=True, help="输出目录（如 /app/output）")
    p_build.add_argument("--draft", default=None, help="可选校对补丁 draft.json 路径")
    p_build.add_argument("--extra-fields", default=None, help="额外契约字段 JSON 字符串或文件路径")
    p_build.add_argument("--mode", choices=["draft", "final"], default="draft")
    p_build.set_defaults(func=cmd_build)

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
