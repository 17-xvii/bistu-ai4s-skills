#!/usr/bin/env python3
"""Paper Summaries & Structured Notes Studio (Reading 10).

Deterministic ingestion, structural outline alignment, paper-card validation,
knowledge-item deduplication/triage, verbatim provenance verification, and
atomic output-contract packaging using Python 3.9+ standard library (with
graceful optional PDF/OCR tool probing).
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Controlled Vocabularies & Constants
# ---------------------------------------------------------------------------

PAPER_CARD_FIELDS = (
    "research_question",
    "data_and_samples",
    "methods_and_preconditions",
    "main_findings",
    "conclusions",
    "limitations_and_unreported",
)

FIELD_LABELS_ZH = {
    "research_question": "研究问题",
    "data_and_samples": "数据/样本",
    "methods_and_preconditions": "方法与前提条件",
    "main_findings": "主要发现",
    "conclusions": "结论",
    "limitations_and_unreported": "局限与未报告",
}

ALLOWED_ITEM_TYPES = {
    "concept",
    "variable",
    "method",
    "precondition",
    "finding",
    "conclusion",
    "limitation",
}

ALLOWED_VERIFICATION_TIERS = {
    "machine_verifiable",
    "human_review_required",
}

ALLOWED_FIELD_STATUS = {
    "reported",
    "partially_reported",
    "not_reported",
    "uncertain",
}

BACK_MATTER_HEADINGS = (
    "acknowledgment",
    "acknowledgement",
    "funding",
    "grant",
    "author contribution",
    "authors' contribution",
    "credit authorship",
    "conflict of interest",
    "conflicts of interest",
    "competing interest",
    "declaration of competing",
    "ethics statement",
    "ethical approval",
    "institutional review",
    "data availability",
    "code availability",
    "availability of data",
    "reference",
    "bibliography",
    "works cited",
    "publisher's note",
    "open access",
    "致谢",
    "鸣谢",
    "基金资助",
    "资金支持",
    "作者贡献",
    "利益冲突",
    "伦理声明",
    "数据可用性",
    "参考文献",
    "版权声明",
)

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".text", ".rst", ".tex"}
XML_EXTENSIONS = {".xml", ".nxml", ".jats"}
JSON_EXTENSIONS = {".json"}
PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".tif", ".tiff", ".bmp"}
TABLE_EXTENSIONS = {".csv", ".tsv"}

PAGE_CLAIM_RE = re.compile(
    r"(?i)(?:\bpp?\.\s*\d+|\bpages?\s*\d+|第\s*\d+\s*页)"
)

MODALITY_REF_RE = re.compile(
    r"(?i)\b(Fig(?:ure)?\.?\s*\d+[A-Za-z]?|Table\s*\d+[A-Za-z]?|Supplementary\s+(?:Table|Fig(?:ure)?|Note|File|Material|Information)\s*[A-Za-z0-9\-]*|Appendix\s+[A-Z0-9]+)"
    r"|(图\s*\d+[A-Za-z]?|表\s*\d+[A-Za-z]?|补充材料|附录\s*[A-Z0-9一二三四五]*)"
)

STATUS_CANONICAL_SYNONYMS = {
    "success": ["success", "succeeded", "completed", "complete", "ok", "passed", "done", "valid"],
    "partial": ["partial", "partial_success", "partially_completed", "incomplete", "degraded", "warning"],
    "unverifiable": ["unverifiable", "cannot_determine", "undetermined", "uncertain", "insufficient_evidence", "partial"],
    "refused": ["refused", "rejected", "declined", "aborted", "failed", "error", "unreadable"],
}


# ---------------------------------------------------------------------------
# Low-level IO Helpers
# ---------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text_utf8(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not path.exists():
        return None, f"File not found: {path}"
    try:
        return json.loads(read_text_utf8(path)), None
    except Exception as exc:
        return None, f"Invalid JSON in {path.name}: {exc}"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, str(path))
    except Exception:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


# ---------------------------------------------------------------------------
# Scientific Unicode Normalization & Exact Span Mapping
# ---------------------------------------------------------------------------

_CHAR_REPLACE_BASE = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u2032": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u2033": '"',
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
    "\u00ad": "",
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\ufeff": "",
    "\u00a0": " ",
    "\u2009": " ",
    "\u202f": " ",
    "\u3000": " ",
    "\u00d7": "×",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u00b1": "+/-",
    "\u2248": "~=",
}

_SCIENTIFIC_LOOSE_REPLACE = {
    "×": "x",
    "∗": "*",
    "·": ".",
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "δ": "delta",
    "ε": "epsilon",
    "μ": "mu",
    "µ": "mu",
    "σ": "sigma",
    "τ": "tau",
    "λ": "lambda",
    "η": "eta",
    "θ": "theta",
    "ρ": "rho",
    "ω": "omega",
    "Δ": "delta",
    "Σ": "sigma",
    "Ω": "omega",
}


def normalize_with_map(raw: str, loose: bool = False) -> Tuple[str, List[Tuple[int, int]]]:
    """Normalize text while retaining exact (raw_start, raw_end) span per emitted char."""
    out_chars: List[str] = []
    out_spans: List[Tuple[int, int]] = []
    prev_space = True

    for idx, ch in enumerate(raw):
        mapped = _CHAR_REPLACE_BASE.get(ch)
        if mapped is None:
            mapped = unicodedata.normalize("NFKC", ch)
        if loose:
            buf = []
            for sub in mapped:
                buf.append(_SCIENTIFIC_LOOSE_REPLACE.get(sub, sub))
            mapped = "".join(buf)

        if not mapped:
            continue

        for sub in mapped:
            if sub.isspace():
                if not prev_space:
                    out_chars.append(" ")
                    out_spans.append((idx, idx + 1))
                    prev_space = True
            else:
                out_chars.append(sub.lower() if loose else sub)
                out_spans.append((idx, idx + 1))
                prev_space = False

    if out_chars and out_chars[-1] == " ":
        out_chars.pop()
        out_spans.pop()

    return "".join(out_chars), out_spans


def normalize_for_key(text: str) -> str:
    norm, _ = normalize_with_map(text or "", loose=True)
    norm = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", norm)
    return re.sub(r"\s+", " ", norm).strip()


def find_quote_span(paragraph_text: str, quote: str) -> Optional[Tuple[List[int], str, str]]:
    """Locate quote inside paragraph_text, returning ([start, end], matched_verbatim, match_mode)."""
    if not paragraph_text or not quote:
        return None
    q_stripped = quote.strip()
    if len(q_stripped) < 4:
        return None

    # Tier 1: Exact raw substring
    pos = paragraph_text.find(q_stripped)
    if pos != -1:
        end = pos + len(q_stripped)
        return [pos, end], paragraph_text[pos:end], "exact"

    # Tier 2: Unicode/whitespace scientific normalization (case-sensitive)
    p_norm, p_map = normalize_with_map(paragraph_text, loose=False)
    q_norm, _ = normalize_with_map(q_stripped, loose=False)
    if q_norm:
        pos = p_norm.find(q_norm)
        if pos != -1:
            raw_start = p_map[pos][0]
            raw_end = p_map[pos + len(q_norm) - 1][1]
            return [raw_start, raw_end], paragraph_text[raw_start:raw_end], "unicode_normalized"

    # Tier 3: Scientific loose normalization (case-insensitive + Greek/operator equivalence)
    p_loose, p_lmap = normalize_with_map(paragraph_text, loose=True)
    q_loose, _ = normalize_with_map(q_stripped, loose=True)
    if q_loose and len(q_loose) >= 4:
        pos = p_loose.find(q_loose)
        if pos != -1:
            raw_start = p_lmap[pos][0]
            raw_end = p_lmap[pos + len(q_loose) - 1][1]
            return [raw_start, raw_end], paragraph_text[raw_start:raw_end], "scientific_normalized"

    return None


# ---------------------------------------------------------------------------
# Contract Discovery & Dynamic Status Mapping
# ---------------------------------------------------------------------------


def extract_contract_spec(case_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    spec: Dict[str, Any] = {
        "case_id": "unknown-case",
        "required_fields": [],
        "field_types": {},
        "status_enum": [],
        "raw_contract": {},
    }
    if not isinstance(case_data, dict):
        return spec

    for k in ("case_id", "id", "task_id", "caseId"):
        val = case_data.get(k)
        if isinstance(val, str) and val.strip():
            spec["case_id"] = val.strip()
            break

    contract = case_data.get("output_contract")
    if not isinstance(contract, dict):
        contract = case_data.get("output_schema") or case_data.get("contract") or {}
    if not isinstance(contract, dict):
        return spec

    spec["raw_contract"] = contract
    req_fields: List[str] = []
    field_types: Dict[str, str] = {}
    status_enum: List[str] = []

    if isinstance(contract.get("required_fields"), list):
        req_fields.extend(str(x) for x in contract["required_fields"] if isinstance(x, str))
    if isinstance(contract.get("required"), list):
        req_fields.extend(str(x) for x in contract["required"] if isinstance(x, str))

    props = contract.get("properties")
    if not isinstance(props, dict) and isinstance(contract.get("schema"), dict):
        schema_obj = contract["schema"]
        if isinstance(schema_obj.get("required"), list):
            req_fields.extend(str(x) for x in schema_obj["required"] if isinstance(x, str))
        props = schema_obj.get("properties")
    if not isinstance(props, dict) and isinstance(contract.get("fields"), dict):
        props = contract["fields"]

    if isinstance(props, dict):
        for fname, fmeta in props.items():
            if isinstance(fmeta, dict):
                ftype = fmeta.get("type")
                if isinstance(ftype, str):
                    field_types[fname] = ftype
                elif isinstance(ftype, list) and ftype:
                    field_types[fname] = str(ftype[0])
                if fname.lower() in ("status", "run_status", "execution_status"):
                    if isinstance(fmeta.get("enum"), list):
                        status_enum = [str(x) for x in fmeta["enum"]]
                if fmeta.get("required") is True and fname not in req_fields:
                    req_fields.append(fname)

    for ek in ("status_enum", "status_values", "allowed_statuses"):
        if isinstance(contract.get(ek), list) and not status_enum:
            status_enum = [str(x) for x in contract[ek]]

    # Deduplicate preserving order
    seen = set()
    dedup_req = []
    for f in req_fields:
        if f not in seen:
            seen.add(f)
            dedup_req.append(f)

    spec["required_fields"] = dedup_req
    spec["field_types"] = field_types
    spec["status_enum"] = status_enum
    return spec


def map_status_to_enum(canonical_status: str, status_enum: Sequence[str]) -> str:
    if not status_enum:
        return canonical_status
    lower_map = {s.lower(): s for s in status_enum}
    if canonical_status.lower() in lower_map:
        return lower_map[canonical_status.lower()]
    for cand in STATUS_CANONICAL_SYNONYMS.get(canonical_status, []):
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    # Fallback order: partial if present, else last enum item
    for fb in ("partial", "failed", "error"):
        if fb in lower_map:
            return lower_map[fb]
    return status_enum[0]


# ---------------------------------------------------------------------------
# Heading & Back-Matter Classification
# ---------------------------------------------------------------------------


def is_back_matter_heading(title: str) -> bool:
    t = normalize_for_key(title)
    if not t:
        return False
    # Strip leading section numbers like "7 " or "6.2 "
    t_clean = re.sub(r"^(?:\d+(?:\.\d+)*|[ivxlcdm]+)\s+", "", t).strip()
    for kw in BACK_MATTER_HEADINGS:
        if t_clean == kw or t_clean.startswith(kw + " ") or kw in t_clean:
            return True
    return False


def split_paragraphs_clean(text: str) -> List[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n+", text)
    out: List[str] = []
    for blk in blocks:
        cleaned = re.sub(r"[ \t]*\n[ \t]*", " ", blk).strip()
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        if cleaned:
            out.append(cleaned)
    return out


# ---------------------------------------------------------------------------
# Document Parsers (Markdown/TXT/TeX, JATS XML, JSON, Optional PDF)
# ---------------------------------------------------------------------------

MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
TEX_HEADING_RE = re.compile(r"^\\(section|subsection|subsubsection)\*?\{(.+?)\}")
NUM_HEADING_RE = re.compile(
    r"^(?:(\d+(?:\.\d+){0,3})[\.\)\s]+([A-Z\u4e00-\u9fff][^\n]{1,100})"
    r"|(Abstract|Introduction|Background|Related Work|Methods?|Materials and Methods|Experimental(?: Setup| Design)?|Results?|Results and Discussion|Discussion|Limitations?|Conclusion(?:s)?|References|Acknowledgments?|Acknowledgements?|Funding|Author Contributions?|Conflicts? of Interest|Competing Interests?|Data Availability|Appendix[^\n]{0,40})"
    r"|(摘要|引言|背景|相关工作|方法|材料与方法|实验设计|实验设置|结果|结果与讨论|讨论|局限性?|结论|致谢|参考文献|附录[^\n]{0,30}))\s*:?$",
    re.IGNORECASE,
)


def detect_heading(line: str) -> Optional[Tuple[int, str]]:
    s = line.strip()
    if not s or len(s) > 140:
        return None
    m = MD_HEADING_RE.match(s)
    if m:
        return len(m.group(1)), m.group(2).strip()
    m = TEX_HEADING_RE.match(s)
    if m:
        lvl = {"section": 2, "subsection": 3, "subsubsection": 4}[m.group(1)]
        return lvl, m.group(2).strip()
    if s.endswith((".", "。", ";", "；")) and len(s) > 60:
        return None
    m = NUM_HEADING_RE.match(s)
    if m:
        if m.group(1) and m.group(2):
            num_part = m.group(1)
            title_part = m.group(2).strip()
            # Avoid matching sentences like "2024 showed that..."
            if len(num_part) == 4 and num_part.isdigit() and int(num_part) >= 1900:
                return None
            if len(title_part.split()) > 16:
                return None
            lvl = 2 + num_part.count(".")
            return min(lvl, 5), f"{num_part} {title_part}"
        grp = m.group(3) or m.group(4)
        if grp:
            return 2, grp.strip()
    return None


def parse_markdown_or_text(
    source_id: str,
    rel_path: str,
    raw_text: str,
    page_segments: Optional[List[Tuple[int, str]]] = None,
) -> Dict[str, Any]:
    """Parse Markdown, plain text, LaTeX, or page-segmented PDF text into outline + paragraphs."""
    sections: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    title: Optional[str] = None

    current_sec_id = f"{source_id}-SEC00"
    current_sec_title = "Preamble / Opening"
    current_sec_level = 1
    current_sec_order = 0
    current_is_back = False
    sec_counter = 0
    para_counter = 0

    def ensure_section(sec_title: str, level: int) -> None:
        nonlocal current_sec_id, current_sec_title, current_sec_level, current_sec_order, current_is_back, sec_counter
        sec_counter += 1
        current_sec_id = f"{source_id}-SEC{sec_counter:02d}"
        current_sec_title = sec_title
        current_sec_level = level
        current_sec_order = sec_counter
        current_is_back = is_back_matter_heading(sec_title)
        sections.append(
            {
                "section_id": current_sec_id,
                "title": sec_title,
                "level": level,
                "order": sec_counter,
                "location_type": "back_matter" if current_is_back else (
                    "abstract" if normalize_for_key(sec_title) in ("abstract", "摘要") else "body"
                ),
                "is_core_argument": not current_is_back,
                "paragraph_ids": [],
            }
        )

    def add_paragraph(text: str, page_num: Optional[int]) -> None:
        nonlocal para_counter
        clean = text.strip()
        if not clean:
            return
        if not sections:
            ensure_section("Main Text", 2)
        para_counter += 1
        pid = f"{source_id}-P{para_counter:03d}"
        loc_type = sections[-1]["location_type"]
        if re.match(r"^(?:Fig(?:ure)?\.?\s*\d+|图\s*\d+)[\.:\s]", clean, re.IGNORECASE):
            loc_type = "figure_caption"
        elif re.match(r"^(?:Table\s*\d+|表\s*\d+)[\.:\s]", clean, re.IGNORECASE):
            loc_type = "table_caption"
        paragraphs.append(
            {
                "source_id": source_id,
                "source_file": rel_path,
                "paragraph_id": pid,
                "section_id": current_sec_id,
                "section_title": current_sec_title,
                "section_order": current_sec_order,
                "location_type": loc_type,
                "page_number": page_num,
                "char_count": len(clean),
                "text": clean,
            }
        )
        sections[-1]["paragraph_ids"].append(pid)

    segments = page_segments if page_segments is not None else [(None, raw_text)]
    for page_num, seg_text in segments:
        lines = seg_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        buf: List[str] = []

        def flush_buf() -> None:
            if not buf:
                return
            joined = re.sub(r"[ \t]{2,}", " ", " ".join(x.strip() for x in buf if x.strip())).strip()
            buf.clear()
            if joined:
                add_paragraph(joined, page_num)

        for line in lines:
            stripped = line.strip()
            if not stripped:
                flush_buf()
                continue
            hd = detect_heading(stripped)
            if hd:
                flush_buf()
                lvl, htitle = hd
                if lvl == 1 and title is None and not paragraphs:
                    title = htitle
                else:
                    ensure_section(htitle, lvl)
            else:
                buf.append(stripped)
        flush_buf()

    if title is None:
        title = sections[0]["title"] if sections else Path(rel_path).stem

    # Filter empty synthetic sections except keeping structure info
    non_empty_sections = [s for s in sections if s["paragraph_ids"]]
    for idx, sec in enumerate(non_empty_sections, start=1):
        sec["order"] = idx
        for pid in sec["paragraph_ids"]:
            for p in paragraphs:
                if p["paragraph_id"] == pid:
                    p["section_order"] = idx
                    break

    return {
        "source_id": source_id,
        "source_file": rel_path,
        "title": title,
        "format": "pdf" if page_segments is not None else Path(rel_path).suffix.lstrip(".").lower() or "txt",
        "has_pdf_page_numbers": page_segments is not None,
        "section_outline": non_empty_sections,
        "paragraphs": paragraphs,
    }


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _itertext_clean(elem: ET.Element) -> str:
    txt = "".join(elem.itertext())
    return re.sub(r"\s+", " ", txt).strip()


def parse_jats_xml(source_id: str, rel_path: str, raw_text: str) -> Dict[str, Any]:
    root = ET.fromstring(raw_text)
    sections: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    sec_counter = 0
    para_counter = 0
    title = Path(rel_path).stem

    for elem in root.iter():
        if _strip_ns(elem.tag) == "article-title":
            cand = _itertext_clean(elem)
            if cand:
                title = cand
                break

    def add_section(sec_title: str, level: int, loc_type: str) -> Dict[str, Any]:
        nonlocal sec_counter
        sec_counter += 1
        is_back = loc_type == "back_matter" or is_back_matter_heading(sec_title)
        sec = {
            "section_id": f"{source_id}-SEC{sec_counter:02d}",
            "title": sec_title,
            "level": level,
            "order": sec_counter,
            "location_type": "back_matter" if is_back else loc_type,
            "is_core_argument": not is_back,
            "paragraph_ids": [],
        }
        sections.append(sec)
        return sec

    def add_para(sec: Dict[str, Any], text: str, loc_override: Optional[str] = None) -> None:
        nonlocal para_counter
        clean = text.strip()
        if not clean:
            return
        para_counter += 1
        pid = f"{source_id}-P{para_counter:03d}"
        paragraphs.append(
            {
                "source_id": source_id,
                "source_file": rel_path,
                "paragraph_id": pid,
                "section_id": sec["section_id"],
                "section_title": sec["title"],
                "section_order": sec["order"],
                "location_type": loc_override or sec["location_type"],
                "page_number": None,
                "char_count": len(clean),
                "text": clean,
            }
        )
        sec["paragraph_ids"].append(pid)

    def walk_sec(sec_elem: ET.Element, level: int, default_loc: str) -> None:
        stitle = "Untitled Section"
        for child in sec_elem:
            if _strip_ns(child.tag) == "title":
                stitle = _itertext_clean(child) or stitle
                break
        sec_obj = add_section(stitle, level, default_loc)
        for child in sec_elem:
            ctag = _strip_ns(child.tag)
            if ctag == "p":
                add_para(sec_obj, _itertext_clean(child))
            elif ctag == "fig":
                add_para(sec_obj, _itertext_clean(child), loc_override="figure_caption")
            elif ctag == "table-wrap":
                add_para(sec_obj, _itertext_clean(child), loc_override="table_caption")
            elif ctag == "sec":
                walk_sec(child, level + 1, default_loc)

    # Abstract
    for elem in root.iter():
        if _strip_ns(elem.tag) == "abstract":
            abs_sec = add_section("Abstract", 2, "abstract")
            p_found = False
            for child in elem.iter():
                if _strip_ns(child.tag) == "p":
                    add_para(abs_sec, _itertext_clean(child), loc_override="abstract")
                    p_found = True
            if not p_found:
                add_para(abs_sec, _itertext_clean(elem), loc_override="abstract")
            break

    # Body
    body_elem = None
    for elem in root.iter():
        if _strip_ns(elem.tag) == "body":
            body_elem = elem
            break
    if body_elem is not None:
        orphan_sec = None
        for child in body_elem:
            ctag = _strip_ns(child.tag)
            if ctag == "sec":
                walk_sec(child, 2, "body")
            elif ctag == "p":
                if orphan_sec is None:
                    orphan_sec = add_section("Body", 2, "body")
                add_para(orphan_sec, _itertext_clean(child))

    # Back matter
    for elem in root.iter():
        if _strip_ns(elem.tag) == "back":
            for child in elem:
                ctag = _strip_ns(child.tag)
                if ctag in ("ack", "notes", "fn-group", "ref-list", "sec"):
                    sec_name = ctag.replace("-", " ").title()
                    for sub in child:
                        if _strip_ns(sub.tag) == "title":
                            sec_name = _itertext_clean(sub) or sec_name
                            break
                    bsec = add_section(sec_name, 2, "back_matter")
                    add_para(bsec, _itertext_clean(child), loc_override="back_matter")
            break

    non_empty = [s for s in sections if s["paragraph_ids"]]
    for idx, sec in enumerate(non_empty, start=1):
        sec["order"] = idx
        for pid in sec["paragraph_ids"]:
            for p in paragraphs:
                if p["paragraph_id"] == pid:
                    p["section_order"] = idx
                    break

    return {
        "source_id": source_id,
        "source_file": rel_path,
        "title": title,
        "format": "jats_xml",
        "has_pdf_page_numbers": False,
        "section_outline": non_empty,
        "paragraphs": paragraphs,
    }


def parse_json_paper(source_id: str, rel_path: str, data: Dict[str, Any]) -> Dict[str, Any]:
    title = str(data.get("title") or data.get("paper_title") or Path(rel_path).stem).strip()
    sections: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    sec_counter = 0
    para_counter = 0
    has_pages = False

    def add_section(sec_title: str, level: int = 2, loc_type: str = "body") -> Dict[str, Any]:
        nonlocal sec_counter
        sec_counter += 1
        is_back = loc_type == "back_matter" or is_back_matter_heading(sec_title)
        sec = {
            "section_id": f"{source_id}-SEC{sec_counter:02d}",
            "title": sec_title,
            "level": level,
            "order": sec_counter,
            "location_type": "back_matter" if is_back else loc_type,
            "is_core_argument": not is_back,
            "paragraph_ids": [],
        }
        sections.append(sec)
        return sec

    def add_para(sec: Dict[str, Any], text: str, page_num: Optional[int] = None) -> None:
        nonlocal para_counter, has_pages
        clean = re.sub(r"\s+", " ", str(text or "")).strip()
        if not clean:
            return
        if isinstance(page_num, int) and page_num > 0:
            has_pages = True
        else:
            page_num = None
        para_counter += 1
        pid = f"{source_id}-P{para_counter:03d}"
        paragraphs.append(
            {
                "source_id": source_id,
                "source_file": rel_path,
                "paragraph_id": pid,
                "section_id": sec["section_id"],
                "section_title": sec["title"],
                "section_order": sec["order"],
                "location_type": sec["location_type"],
                "page_number": page_num,
                "char_count": len(clean),
                "text": clean,
            }
        )
        sec["paragraph_ids"].append(pid)

    if data.get("abstract"):
        abs_sec = add_section("Abstract", 2, "abstract")
        if isinstance(data["abstract"], list):
            for item in data["abstract"]:
                add_para(abs_sec, item if isinstance(item, str) else item.get("text", ""))
        else:
            for blk in split_paragraphs_clean(str(data["abstract"])):
                add_para(abs_sec, blk)

    if isinstance(data.get("sections"), list):
        for s_item in data["sections"]:
            if not isinstance(s_item, dict):
                continue
            stitle = str(s_item.get("title") or s_item.get("heading") or s_item.get("name") or "Section").strip()
            slevel = int(s_item.get("level") or 2)
            sec_obj = add_section(stitle, slevel, "body")
            if isinstance(s_item.get("paragraphs"), list):
                for p in s_item["paragraphs"]:
                    if isinstance(p, dict):
                        add_para(sec_obj, p.get("text", ""), p.get("page") or p.get("page_number"))
                    else:
                        add_para(sec_obj, str(p))
            elif s_item.get("text") or s_item.get("content"):
                raw_sec = str(s_item.get("text") or s_item.get("content"))
                for blk in split_paragraphs_clean(raw_sec):
                    add_para(sec_obj, blk, s_item.get("page") or s_item.get("page_number"))
    elif isinstance(data.get("body_text"), list) or isinstance(data.get("paragraphs"), list):
        items = data.get("body_text") or data.get("paragraphs")
        sec_map: Dict[str, Dict[str, Any]] = {}
        for p in items:
            if isinstance(p, dict):
                stitle = str(p.get("section") or p.get("section_title") or "Main Text").strip()
                if stitle not in sec_map:
                    sec_map[stitle] = add_section(stitle, 2, "body")
                add_para(sec_map[stitle], p.get("text", ""), p.get("page") or p.get("page_number"))
            elif isinstance(p, str):
                if "Main Text" not in sec_map:
                    sec_map["Main Text"] = add_section("Main Text", 2, "body")
                add_para(sec_map["Main Text"], p)
    elif isinstance(data.get("text") or data.get("content"), str):
        parsed = parse_markdown_or_text(source_id, rel_path, str(data.get("text") or data.get("content")))
        parsed["title"] = title
        parsed["format"] = "json_text"
        return parsed

    non_empty = [s for s in sections if s["paragraph_ids"]]
    for idx, sec in enumerate(non_empty, start=1):
        sec["order"] = idx
        for pid in sec["paragraph_ids"]:
            for p in paragraphs:
                if p["paragraph_id"] == pid:
                    p["section_order"] = idx
                    break

    return {
        "source_id": source_id,
        "source_file": rel_path,
        "title": title,
        "format": "json_structured",
        "has_pdf_page_numbers": has_pages,
        "section_outline": non_empty,
        "paragraphs": paragraphs,
    }


def extract_pdf_graceful(pdf_path: Path) -> Tuple[Optional[List[Tuple[int, str]]], List[Dict[str, Any]], str]:
    """Extract per-page text from PDF with graceful fallback and honest issue detection."""
    issues: List[Dict[str, Any]] = []
    pages: Optional[List[Tuple[int, str]]] = None
    backend = "none"

    # Quick signature check
    try:
        head = pdf_path.read_bytes()[:1024]
    except Exception as exc:
        issues.append({"code": "unreadable_file", "detail": f"Cannot read PDF bytes: {exc}"})
        return None, issues, backend

    if b"%PDF" not in head:
        issues.append({"code": "corrupted_pdf", "detail": "File does not contain valid %PDF header."})
        return None, issues, backend

    if b"/Encrypt" in pdf_path.read_bytes()[:65536]:
        issues.append(
            {
                "code": "encrypted_pdf",
                "detail": "PDF appears encrypted or permission-restricted; cannot extract without credentials.",
            }
        )

    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        if getattr(doc, "is_encrypted", False):
            issues.append({"code": "encrypted_pdf", "detail": "PDF is encrypted (PyMuPDF)."})
            doc.close()
            return None, issues, "pymupdf"
        pages = []
        two_col_hits = 0
        for idx, page in enumerate(doc, start=1):
            blocks = page.get_text("blocks")
            w = page.rect.width or 1.0
            left_cnt = sum(1 for b in blocks if b[2] < w * 0.52 and str(b[4]).strip())
            right_cnt = sum(1 for b in blocks if b[0] > w * 0.48 and str(b[4]).strip())
            if left_cnt >= 3 and right_cnt >= 3:
                two_col_hits += 1
            pages.append((idx, page.get_text("text") or ""))
        doc.close()
        backend = "pymupdf"
        if two_col_hits >= max(1, len(pages) // 2):
            issues.append(
                {
                    "code": "two_column_layout_detected",
                    "detail": f"Detected likely two-column layout on {two_col_hits}/{len(pages)} pages; verify reading order manually if sentences break mid-line.",
                }
            )
    except ImportError:
        pass
    except Exception as exc:
        issues.append({"code": "pdf_backend_error", "detail": f"PyMuPDF failed: {exc}"})

    # 2. Try pypdf / PyPDF2
    if pages is None:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(pdf_path))
                if getattr(reader, "is_encrypted", False):
                    issues.append({"code": "encrypted_pdf", "detail": f"PDF is encrypted ({mod_name})."})
                    return None, issues, mod_name
                pages = []
                for idx, page in enumerate(reader.pages, start=1):
                    pages.append((idx, page.extract_text() or ""))
                backend = mod_name
                break
            except ImportError:
                continue
            except Exception as exc:
                issues.append({"code": "pdf_backend_error", "detail": f"{mod_name} failed: {exc}"})

    # 3. Try pdftotext CLI
    if pages is None and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode == 0:
                raw_pages = proc.stdout.split("\f")
                if raw_pages and not raw_pages[-1].strip():
                    raw_pages.pop()
                pages = [(i + 1, p) for i, p in enumerate(raw_pages)]
                backend = "pdftotext"
            else:
                stderr = (proc.stderr or "").strip()
                if "password" in stderr.lower() or "encrypt" in stderr.lower():
                    issues.append({"code": "encrypted_pdf", "detail": stderr})
                else:
                    issues.append({"code": "pdf_backend_error", "detail": f"pdftotext rc={proc.returncode}: {stderr[:200]}"})
        except Exception as exc:
            issues.append({"code": "pdf_backend_error", "detail": f"pdftotext failed: {exc}"})

    if pages is None:
        if not any(i["code"] == "encrypted_pdf" for i in issues):
            issues.append(
                {
                    "code": "pdf_extractor_unavailable",
                    "detail": "No PDF text extraction library (PyMuPDF/pypdf/pdftotext) succeeded in this environment.",
                }
            )
        return None, issues, backend

    total_chars = sum(len(t.strip()) for _, t in pages)
    avg_chars = total_chars / max(1, len(pages))
    if avg_chars < 40:
        has_ocr = bool(shutil.which("tesseract") and shutil.which("pdftoppm"))
        issues.append(
            {
                "code": "scanned_or_low_text_pdf",
                "detail": f"Extracted only {total_chars} chars across {len(pages)} page(s) (avg {avg_chars:.1f}/page). "
                + ("OCR tools detected; manual OCR pass recommended." if has_ocr else "No OCR pipeline available; treat as scanned PDF and degrade honestly."),
            }
        )
    return pages, issues, backend


# ---------------------------------------------------------------------------
# Modality & Reference Probing
# ---------------------------------------------------------------------------


def detect_missing_modalities(
    sources: List[Dict[str, Any]],
    image_files: List[str],
    table_files: List[str],
) -> List[Dict[str, Any]]:
    missing: List[Dict[str, Any]] = []
    for src in sources:
        refs_by_kind: Dict[str, List[str]] = defaultdict(list)
        seen = set()
        for p in src["paragraphs"]:
            for m in MODALITY_REF_RE.finditer(p["text"]):
                token = re.sub(r"\s+", " ", m.group(0).strip())
                key = token.lower()
                if key in seen:
                    continue
                seen.add(key)
                if re.match(r"(?i)^(?:fig|图)", token):
                    refs_by_kind["figure_pixels"].append(token)
                elif re.match(r"(?i)^(?:table|表)", token):
                    refs_by_kind["table_data"].append(token)
                else:
                    refs_by_kind["supplementary_or_appendix"].append(token)

        if refs_by_kind["figure_pixels"] and not image_files:
            missing.append(
                {
                    "source_id": src["source_id"],
                    "modality": "figure_pixels",
                    "referenced_items": refs_by_kind["figure_pixels"][:15],
                    "detail": "Text references figures, but no standalone figure image files were provided. Report only numbers explicitly written in text/captions and flag visual readings for human_review_required.",
                }
            )
        if refs_by_kind["table_data"] and not table_files:
            has_table_caption = any(p["location_type"] == "table_caption" for p in src["paragraphs"])
            if not has_table_caption:
                missing.append(
                    {
                        "source_id": src["source_id"],
                        "modality": "table_data",
                        "referenced_items": refs_by_kind["table_data"][:15],
                        "detail": "Text references tables without separate CSV/TSV or parsed table captions; verify exact cell values only from explicit prose.",
                    }
                )
        if refs_by_kind["supplementary_or_appendix"]:
            missing.append(
                {
                    "source_id": src["source_id"],
                    "modality": "supplementary_or_appendix",
                    "referenced_items": refs_by_kind["supplementary_or_appendix"][:15],
                    "detail": "Text cites supplementary/appendix materials that may reside outside the provided bundle; mark unprovided items as not_reported.",
                }
            )
    return missing


# ---------------------------------------------------------------------------
# PREP Subcommand
# ---------------------------------------------------------------------------


def discover_material_files(input_dir: Path) -> Tuple[List[Path], List[str], List[str]]:
    docs: List[Path] = []
    images: List[str] = []
    tables: List[str] = []
    skip_names = {"case.json", "task.md", "task.txt", "readme.md"}

    for path in sorted(input_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(input_dir).as_posix()
        if path.name.lower() in skip_names and path.parent == input_dir:
            continue
        ext = path.suffix.lower()
        if ext in IMAGE_EXTENSIONS:
            images.append(rel)
        elif ext in TABLE_EXTENSIONS:
            tables.append(rel)
        elif ext in TEXT_EXTENSIONS | XML_EXTENSIONS | JSON_EXTENSIONS | PDF_EXTENSIONS:
            docs.append(path)
    return docs, images, tables


def make_draft_template(case_brief: Dict[str, Any]) -> Dict[str, Any]:
    papers_tpl: List[Dict[str, Any]] = []
    for src in case_brief["sources"]:
        core_secs = [s for s in src["section_outline"] if s["is_core_argument"]]
        sec_tpl = []
        for idx, sec in enumerate(core_secs):
            first_pid = sec["paragraph_ids"][0] if sec["paragraph_ids"] else ""
            sec_tpl.append(
                {
                    "section_id": sec["section_id"],
                    "section_title": sec["title"],
                    "section_order": sec["order"],
                    "argument_role": "context" if idx == 0 else "progression",
                    "transition_from_prev": None if idx == 0 else "TODO: Explain how this section builds on the previous section.",
                    "purpose": "TODO: Concise purpose of this section grounded in source.",
                    "key_points": ["TODO: Core claim/method/result from this section."],
                    "evidence": [
                        {
                            "source_id": src["source_id"],
                            "paragraph_id": first_pid,
                            "quote": "TODO: Verbatim substring copied from the indexed paragraph.",
                            "page_number": None,
                        }
                    ],
                }
            )
        card_tpl: Dict[str, Any] = {}
        for f in PAPER_CARD_FIELDS:
            entry: Dict[str, Any] = {
                "status": "reported",
                "summary": f"TODO: Fill {FIELD_LABELS_ZH[f]} grounded in source.",
                "verification_tier": "machine_verifiable",
                "evidence": [],
            }
            if f == "methods_and_preconditions":
                entry["method"] = "TODO: Core method/protocol/model."
                entry["preconditions"] = [
                    "TODO: Explicit precondition or scope boundary under which the conclusion holds (or mark not_reported)."
                ]
            card_tpl[f] = entry

        papers_tpl.append(
            {
                "source_id": src["source_id"],
                "title": src["title"],
                "section_summaries": sec_tpl,
                "paper_card": card_tpl,
            }
        )

    return {
        "case_id": case_brief["case_id"],
        "status_override": None,
        "papers": papers_tpl,
        "terminology_glossary": [
            {
                "canonical_term": "TODO: Full canonical term",
                "abbreviations": ["TODO"],
                "aliases": [],
                "definition": "TODO: Definition from source",
                "evidence": [],
            }
        ],
        "knowledge_items": [
            {
                "item_id": "K001",
                "source_id": case_brief["sources"][0]["source_id"] if case_brief["sources"] else "S1",
                "item_type": "finding",
                "canonical_term": "TODO: Normalized concept/variable/method key",
                "aliases": [],
                "statement": "TODO: Atomic retrievable note with conditions/values.",
                "tags": ["TODO"],
                "verification_tier": "machine_verifiable",
                "review_reason": None,
                "evidence": [],
            }
        ],
        "unreported_and_uncertainties": [],
        "extra_contract_fields": {},
    }


def render_ingest_brief_md(case_brief: Dict[str, Any], task_text: str) -> str:
    lines = [
        f"# Ingest Brief — `{case_brief['case_id']}`",
        "",
        f"- Generated: `{case_brief['generated_at']}`",
        f"- Sources parsed: `{len(case_brief['sources'])}` | Total paragraphs: `{case_brief['total_paragraphs']}`",
        f"- Has real PDF page numbers: `{case_brief['has_pdf_page_numbers']}`",
        f"- Recommended baseline status: `{case_brief['recommended_status']}`",
    ]
    contract = case_brief["output_contract"]
    if contract["required_fields"]:
        lines.append(f"- Contract required fields: `{', '.join(contract['required_fields'])}`")
    if contract["status_enum"]:
        lines.append(f"- Contract status enum: `{', '.join(contract['status_enum'])}`")
    if task_text.strip():
        snippet = re.sub(r"\s+", " ", task_text.strip())[:600]
        lines.extend(["", "## Task Summary", snippet])

    if case_brief["input_issues"]:
        lines.extend(["", "## Input Issues & Degradation Alerts"])
        for iss in case_brief["input_issues"]:
            lines.append(f"- **[{iss['code']}]** (`{iss.get('source_file', 'input')}`): {iss['detail']}")

    if case_brief["missing_modalities"]:
        lines.extend(["", "## Missing Modalities Detected"])
        for mm in case_brief["missing_modalities"]:
            items = ", ".join(mm["referenced_items"][:8])
            lines.append(f"- `{mm['source_id']}` missing `{mm['modality']}` (referenced: {items}): {mm['detail']}")

    lines.extend(["", "## Source Section Outlines"])
    for src in case_brief["sources"]:
        lines.append(
            f"### `{src['source_id']}` — {src['title']} (`{src['source_file']}`, format=`{src['format']}`, pdf_pages=`{src['has_pdf_page_numbers']}`, paragraphs=`{src['paragraph_count']}`)"
        )
        for sec in src["section_outline"]:
            tag = "CORE" if sec["is_core_argument"] else "BACK_MATTER"
            pids = sec["paragraph_ids"]
            prange = f"{pids[0]}..{pids[-1]}" if len(pids) > 1 else (pids[0] if pids else "empty")
            lines.append(
                f"  {sec['order']}. [{tag}] `{sec['section_id']}` **{sec['title']}** (loc=`{sec['location_type']}`, paras={len(pids)}: `{prange}`)"
            )
    lines.append("")
    return "\n".join(lines)


def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    input_issues: List[Dict[str, Any]] = []
    if not input_dir.exists():
        input_issues.append({"code": "missing_input_dir", "source_file": str(input_dir), "detail": "Input directory does not exist."})

    case_data, case_err = load_json_safe(input_dir / "case.json")
    if case_err and (input_dir / "case.json").exists():
        input_issues.append({"code": "invalid_case_json", "source_file": "case.json", "detail": case_err})
    contract_spec = extract_contract_spec(case_data if isinstance(case_data, dict) else None)

    task_text = ""
    for tname in ("task.md", "task.txt"):
        tpath = input_dir / tname
        if tpath.exists():
            task_text = read_text_utf8(tpath)
            break

    docs, image_files, table_files = discover_material_files(input_dir) if input_dir.exists() else ([], [], [])

    # Also support papers embedded directly in case.json when no separate paper files exist
    embedded_papers: List[Tuple[str, Dict[str, Any]]] = []
    if not docs and isinstance(case_data, dict):
        if isinstance(case_data.get("papers"), list):
            for idx, pobj in enumerate(case_data["papers"], start=1):
                if isinstance(pobj, dict):
                    embedded_papers.append((f"case.json#papers[{idx-1}]", pobj))
        elif isinstance(case_data.get("paper"), dict):
            embedded_papers.append(("case.json#paper", case_data["paper"]))
        elif isinstance(case_data.get("document_text") or case_data.get("text"), str):
            embedded_papers.append(("case.json#text", {"title": case_data.get("title") or contract_spec["case_id"], "text": case_data.get("document_text") or case_data.get("text")}))

    parsed_sources: List[Dict[str, Any]] = []
    all_paragraphs: List[Dict[str, Any]] = []
    src_idx = 0

    for doc_path in docs:
        rel = doc_path.relative_to(input_dir).as_posix()
        ext = doc_path.suffix.lower()
        src_idx += 1
        sid = f"S{src_idx}"

        if doc_path.stat().st_size == 0:
            input_issues.append({"code": "empty_file", "source_file": rel, "detail": "Source file is 0 bytes."})
            continue

        if ext in PDF_EXTENSIONS:
            pages, pdf_issues, backend = extract_pdf_graceful(doc_path)
            for iss in pdf_issues:
                iss["source_file"] = rel
                input_issues.append(iss)
            if pages is None:
                continue
            parsed = parse_markdown_or_text(sid, rel, "", page_segments=pages)
            parsed["pdf_backend"] = backend
            parsed_sources.append(parsed)
        elif ext in XML_EXTENSIONS:
            try:
                parsed = parse_jats_xml(sid, rel, read_text_utf8(doc_path))
                parsed_sources.append(parsed)
            except Exception as exc:
                input_issues.append({"code": "xml_parse_error", "source_file": rel, "detail": f"XML parse error: {exc}"})
        elif ext in JSON_EXTENSIONS:
            jdata, jerr = load_json_safe(doc_path)
            if jerr or jdata is None:
                input_issues.append({"code": "json_parse_error", "source_file": rel, "detail": jerr or "Empty JSON"})
                continue
            if isinstance(jdata, list):
                src_idx -= 1
                for item_i, item in enumerate(jdata, start=1):
                    if isinstance(item, dict):
                        src_idx += 1
                        parsed_sources.append(parse_json_paper(f"S{src_idx}", f"{rel}[{item_i-1}]", item))
            elif isinstance(jdata, dict) and isinstance(jdata.get("papers"), list):
                src_idx -= 1
                for item_i, item in enumerate(jdata["papers"], start=1):
                    if isinstance(item, dict):
                        src_idx += 1
                        parsed_sources.append(parse_json_paper(f"S{src_idx}", f"{rel}#papers[{item_i-1}]", item))
            elif isinstance(jdata, dict):
                parsed_sources.append(parse_json_paper(sid, rel, jdata))
            else:
                input_issues.append({"code": "unsupported_json_structure", "source_file": rel, "detail": "JSON root is not object/list."})
        else:
            raw_txt = read_text_utf8(doc_path)
            if not raw_txt.strip():
                input_issues.append({"code": "empty_file", "source_file": rel, "detail": "Text file contains only whitespace."})
                continue
            parsed = parse_markdown_or_text(sid, rel, raw_txt)
            parsed_sources.append(parsed)

    for rel, pobj in embedded_papers:
        src_idx += 1
        parsed_sources.append(parse_json_paper(f"S{src_idx}", rel, pobj))

    # Drop sources with 0 extracted paragraphs while logging issue
    usable_sources: List[Dict[str, Any]] = []
    for src in parsed_sources:
        if not src["paragraphs"]:
            input_issues.append(
                {
                    "code": "no_extractable_text",
                    "source_file": src["source_file"],
                    "detail": "Document yielded zero readable text paragraphs.",
                }
            )
            continue
        usable_sources.append(src)
        all_paragraphs.extend(src["paragraphs"])

    if not usable_sources:
        input_issues.append(
            {
                "code": "no_readable_sources",
                "source_file": str(input_dir.name),
                "detail": "No readable scientific paper material was extracted from input directory.",
            }
        )

    missing_modalities = detect_missing_modalities(usable_sources, image_files, table_files)
    has_any_pdf_pages = any(s["has_pdf_page_numbers"] for s in usable_sources)

    fatal_codes = {"no_readable_sources", "encrypted_pdf", "corrupted_pdf", "missing_input_dir"}
    degrade_codes = {"scanned_or_low_text_pdf", "two_column_layout_detected", "pdf_extractor_unavailable"}
    issue_codes = {i["code"] for i in input_issues}

    if not usable_sources:
        rec_status = "refused" if (issue_codes & fatal_codes) else "unverifiable"
    elif issue_codes & degrade_codes:
        rec_status = "partial"
    else:
        rec_status = "success"

    brief_sources = [
        {
            "source_id": s["source_id"],
            "source_file": s["source_file"],
            "title": s["title"],
            "format": s["format"],
            "has_pdf_page_numbers": s["has_pdf_page_numbers"],
            "paragraph_count": len(s["paragraphs"]),
            "core_section_count": sum(1 for sec in s["section_outline"] if sec["is_core_argument"]),
            "back_matter_section_count": sum(1 for sec in s["section_outline"] if not sec["is_core_argument"]),
            "section_outline": s["section_outline"],
        }
        for s in usable_sources
    ]

    case_brief = {
        "case_id": contract_spec["case_id"],
        "generated_at": utc_now(),
        "input_dir": str(input_dir),
        "task_md_present": bool(task_text.strip()),
        "output_contract": contract_spec,
        "sources": brief_sources,
        "total_paragraphs": len(all_paragraphs),
        "has_pdf_page_numbers": has_any_pdf_pages,
        "image_files": image_files,
        "table_files": table_files,
        "missing_modalities": missing_modalities,
        "input_issues": input_issues,
        "recommended_status": rec_status,
    }

    work_index = {
        "case_id": contract_spec["case_id"],
        "sources": {s["source_id"]: {k: v for k, v in s.items() if k != "paragraphs"} for s in usable_sources},
        "paragraphs": all_paragraphs,
    }

    atomic_write_json(work_dir / "case_brief.json", case_brief)
    atomic_write_json(work_dir / "work_index.json", work_index)
    atomic_write_text(work_dir / "ingest_brief.md", render_ingest_brief_md(case_brief, task_text))
    atomic_write_json(work_dir / "draft.template.json", make_draft_template(case_brief))

    print(
        json.dumps(
            {
                "ok": True,
                "case_id": case_brief["case_id"],
                "sources": len(usable_sources),
                "paragraphs": len(all_paragraphs),
                "has_pdf_page_numbers": has_any_pdf_pages,
                "missing_modalities": len(missing_modalities),
                "input_issues": [i["code"] for i in input_issues],
                "recommended_status": rec_status,
                "next_step": f"Read {work_dir / 'ingest_brief.md'} and use `studio.py read` if long; edit draft JSON and run `studio.py build`.",
            },
            ensure_ascii=False,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# READ Subcommand (Paginated / Filtered Inspection)
# ---------------------------------------------------------------------------


def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    idx_data, err = load_json_safe(work_dir / "work_index.json")
    if err or not isinstance(idx_data, dict):
        print(json.dumps({"ok": False, "error": err or "Missing work_index.json"}, ensure_ascii=False))
        return 1

    paras = idx_data.get("paragraphs", [])
    filtered = []
    search_re = re.compile(args.search, re.IGNORECASE) if args.search else None

    for p in paras:
        if args.source and p.get("source_id") != args.source:
            continue
        if args.section and args.section.lower() not in (
            str(p.get("section_id", "")).lower(),
            str(p.get("section_title", "")).lower(),
        ) and args.section.lower() not in str(p.get("section_title", "")).lower():
            continue
        if args.location_type and p.get("location_type") != args.location_type:
            continue
        if search_re and not search_re.search(p.get("text", "")):
            continue
        filtered.append(p)

    start = max(0, args.start)
    limit = max(1, args.limit)
    page_slice = filtered[start : start + limit]

    out_items = []
    used_chars = 0
    truncated_by_chars = False
    for p in page_slice:
        txt = p["text"]
        if used_chars + len(txt) > args.max_chars and out_items:
            truncated_by_chars = True
            break
        used_chars += len(txt)
        out_items.append(
            {
                "paragraph_id": p["paragraph_id"],
                "source_id": p["source_id"],
                "section_id": p["section_id"],
                "section_title": p["section_title"],
                "location_type": p["location_type"],
                "page_number": p["page_number"],
                "text": txt,
            }
        )

    payload = {
        "total_matched": len(filtered),
        "start": start,
        "returned": len(out_items),
        "has_more": (start + len(out_items)) < len(filtered),
        "truncated_by_chars": truncated_by_chars,
        "paragraphs": out_items,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# BUILD Subcommand: Deterministic Validators & Exporters
# ---------------------------------------------------------------------------


class AnchorVerifier:
    def __init__(self, work_index: Dict[str, Any]) -> None:
        self.sources: Dict[str, Dict[str, Any]] = work_index.get("sources", {})
        self.paragraphs: List[Dict[str, Any]] = work_index.get("paragraphs", [])
        self.by_pid: Dict[str, Dict[str, Any]] = {p["paragraph_id"]: p for p in self.paragraphs}
        self.by_source: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for p in self.paragraphs:
            self.by_source[p["source_id"]].append(p)

        self.stats = {
            "total": 0,
            "verified": 0,
            "reanchored": 0,
            "failed": 0,
            "fabricated_page_blocked": 0,
            "page_mismatch_fixed": 0,
        }
        self.verified_flat: List[Dict[str, Any]] = []
        self.blockers: List[Dict[str, Any]] = []
        self.warnings: List[Dict[str, Any]] = []
        self.change_log: List[Dict[str, Any]] = []

    def verify_anchor(
        self,
        anchor: Dict[str, Any],
        default_source_id: str,
        owner_path: str,
    ) -> Dict[str, Any]:
        self.stats["total"] += 1
        rec = dict(anchor) if isinstance(anchor, dict) else {}
        sid = str(rec.get("source_id") or default_source_id or "").strip()
        if not sid and len(self.sources) == 1:
            sid = next(iter(self.sources.keys()))
        rec["source_id"] = sid

        src_meta = self.sources.get(sid)
        if not src_meta:
            self.stats["failed"] += 1
            self.blockers.append(
                {
                    "code": "UNKNOWN_SOURCE_ID",
                    "path": owner_path,
                    "message": f"Unknown source_id '{sid}'.",
                    "fix": f"Set source_id to one of {sorted(self.sources.keys())}.",
                }
            )
            rec["verification_status"] = "failed"
            return rec

        has_pdf_pages = bool(src_meta.get("has_pdf_page_numbers"))
        claimed_page = rec.get("page_number")
        locator_note = str(rec.get("locator_note") or "")

        # Hard block fabricated page numbers when input has no real PDF pages
        if not has_pdf_pages:
            bad_page = claimed_page not in (None, "", 0, False)
            bad_note = bool(PAGE_CLAIM_RE.search(locator_note))
            if bad_page or bad_note:
                self.stats["fabricated_page_blocked"] += 1
                self.stats["failed"] += 1
                self.blockers.append(
                    {
                        "code": "FABRICATED_PAGE_NUMBER",
                        "path": owner_path,
                        "message": f"Source '{sid}' has no real PDF page numbers (format={src_meta.get('format')}), but anchor claimed page_number={claimed_page!r} / locator_note={locator_note!r}.",
                        "fix": "Remove fabricated page_number (set to null) and use section_id + paragraph_id + verbatim quote instead.",
                    }
                )
                rec["verification_status"] = "blocked_fabricated_page"
                return rec

        quote = str(rec.get("quote") or "").strip()
        if len(quote) < 4 or quote.startswith("TODO:"):
            self.stats["failed"] += 1
            self.blockers.append(
                {
                    "code": "MISSING_OR_PLACEHOLDER_QUOTE",
                    "path": owner_path,
                    "message": "Evidence anchor is missing a valid verbatim quote (>=4 chars, no TODO placeholder).",
                    "fix": "Copy an exact verbatim substring from the source paragraph into `quote`.",
                }
            )
            rec["verification_status"] = "failed"
            return rec

        pid = str(rec.get("paragraph_id") or "").strip()
        target_para = self.by_pid.get(pid)
        match_res = None
        reanchored = False

        if target_para and target_para["source_id"] == sid:
            match_res = find_quote_span(target_para["text"], quote)

        if match_res is None:
            # Auto reverse-lookup across all paragraphs in this source
            hits: List[Tuple[Dict[str, Any], Tuple[List[int], str, str]]] = []
            for cand_p in self.by_source.get(sid, []):
                m = find_quote_span(cand_p["text"], quote)
                if m is not None:
                    hits.append((cand_p, m))
            if len(hits) == 1:
                target_para, match_res = hits[0]
                reanchored = True
            elif len(hits) > 1:
                # Prefer same section if original paragraph existed
                orig_sec = target_para["section_id"] if target_para else rec.get("section_id")
                same_sec = [h for h in hits if h[0]["section_id"] == orig_sec]
                if len(same_sec) == 1:
                    target_para, match_res = same_sec[0]
                    reanchored = True
                else:
                    # Pick earliest hit but warn about ambiguity
                    target_para, match_res = hits[0]
                    reanchored = True
                    self.warnings.append(
                        {
                            "code": "AMBIGUOUS_REANCHOR",
                            "path": owner_path,
                            "message": f"Quote matched {len(hits)} paragraphs in {sid}; selected {target_para['paragraph_id']}. Provide a longer quote for uniqueness.",
                        }
                    )

        if match_res is None or target_para is None:
            self.stats["failed"] += 1
            self.blockers.append(
                {
                    "code": "UNVERIFIED_QUOTE",
                    "path": owner_path,
                    "message": f"Quote not found verbatim in source '{sid}' (claimed paragraph_id={pid!r}): {quote[:90]!r}",
                    "fix": f"Run `studio.py read --source {sid} --search ...` and copy an exact verbatim quote.",
                }
            )
            rec["verification_status"] = "unverified"
            return rec

        span, matched_verbatim, match_mode = match_res
        if reanchored:
            self.stats["reanchored"] += 1
            old_pid = pid or "<missing>"
            self.change_log.append(
                {
                    "type": "reanchored_paragraph_id",
                    "path": owner_path,
                    "from_paragraph_id": old_pid,
                    "to_paragraph_id": target_para["paragraph_id"],
                    "section_id": target_para["section_id"],
                }
            )
            match_mode = f"{match_mode}+reanchored"

        rec["paragraph_id"] = target_para["paragraph_id"]
        rec["section_id"] = target_para["section_id"]
        rec["section_title"] = target_para["section_title"]
        rec["location_type"] = target_para["location_type"]
        rec["char_span"] = span
        rec["matched_verbatim"] = matched_verbatim
        rec["match_mode"] = match_mode

        real_page = target_para.get("page_number")
        if has_pdf_pages:
            if claimed_page is not None and real_page is not None and str(claimed_page) != str(real_page):
                self.stats["page_mismatch_fixed"] += 1
                self.change_log.append(
                    {
                        "type": "corrected_pdf_page_number",
                        "path": owner_path,
                        "from_page": claimed_page,
                        "to_page": real_page,
                        "paragraph_id": target_para["paragraph_id"],
                    }
                )
            rec["page_number"] = real_page
        else:
            rec["page_number"] = None

        rec["verification_status"] = "verified"
        self.stats["verified"] += 1
        self.verified_flat.append(
            {
                "owner": owner_path,
                "source_id": sid,
                "section_id": rec["section_id"],
                "section_title": rec["section_title"],
                "paragraph_id": rec["paragraph_id"],
                "page_number": rec["page_number"],
                "char_span": rec["char_span"],
                "quote": matched_verbatim,
                "match_mode": match_mode,
            }
        )
        return rec


def tokenize_for_similarity(text: str) -> set:
    norm = normalize_for_key(text)
    if not norm:
        return set()
    # Combine word tokens and CJK character bigrams so both English & Chinese work accurately
    tokens = set(re.findall(r"[a-z0-9]{2,}", norm))
    cjk = re.findall(r"[\u4e00-\u9fff]+", norm)
    for chunk in cjk:
        if len(chunk) == 1:
            tokens.add(chunk)
        else:
            for i in range(len(chunk) - 1):
                tokens.add(chunk[i : i + 2])
    return tokens


def jaccard_sim(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def validate_and_enrich_draft(
    draft: Dict[str, Any],
    case_brief: Dict[str, Any],
    work_index: Dict[str, Any],
) -> Dict[str, Any]:
    verifier = AnchorVerifier(work_index)
    blockers = verifier.blockers
    warnings = verifier.warnings
    change_log = verifier.change_log
    sources_map = work_index.get("sources", {})
    missing_mod_by_src = defaultdict(list)
    for mm in case_brief.get("missing_modalities", []):
        missing_mod_by_src[mm["source_id"]].append(mm)

    has_any_pdf_pages = bool(case_brief.get("has_pdf_page_numbers"))

    # ------------------------------------------------------------------
    # 1. Section Summaries (Structure Alignment & Argument Transitions)
    # ------------------------------------------------------------------
    papers_in = draft.get("papers")
    if not isinstance(papers_in, list):
        papers_in = []
    papers_by_sid = {
        str(p.get("source_id") or "").strip(): p for p in papers_in if isinstance(p, dict)
    }

    normalized_papers: List[Dict[str, Any]] = []
    structure_audit: Dict[str, Any] = {}
    paper_cards_out: List[Dict[str, Any]] = []

    for sid, src_meta in sources_map.items():
        p_draft = papers_by_sid.get(sid)
        if p_draft is None:
            blockers.append(
                {
                    "code": "MISSING_PAPER_ENTRY",
                    "path": f"papers[{sid}]",
                    "message": f"Draft is missing paper entry for source '{sid}' ({src_meta['title']}).",
                    "fix": f"Add paper object with section_summaries and paper_card for source_id='{sid}'.",
                }
            )
            continue

        core_secs = [s for s in src_meta["section_outline"] if s["is_core_argument"]]
        core_by_id = {s["section_id"]: s for s in core_secs}
        core_by_norm_title = {normalize_for_key(s["title"]): s for s in core_secs}

        sec_summaries_in = p_draft.get("section_summaries")
        if not isinstance(sec_summaries_in, list):
            sec_summaries_in = []

        matched_orders: List[int] = []
        covered_sec_ids = set()
        norm_sec_summaries: List[Dict[str, Any]] = []
        transitions_missing = 0

        for idx, s_sum in enumerate(sec_summaries_in):
            if not isinstance(s_sum, dict):
                continue
            s_path = f"papers[{sid}].section_summaries[{idx}]"
            sec_id = str(s_sum.get("section_id") or "").strip()
            sec_title = str(s_sum.get("section_title") or "").strip()

            matched_sec = core_by_id.get(sec_id)
            if matched_sec is None and sec_title:
                matched_sec = core_by_norm_title.get(normalize_for_key(sec_title))
                if matched_sec is not None:
                    change_log.append(
                        {
                            "type": "aligned_section_id",
                            "path": s_path,
                            "from_section_id": sec_id or "<missing>",
                            "to_section_id": matched_sec["section_id"],
                        }
                    )

            if matched_sec is None:
                blockers.append(
                    {
                        "code": "SECTION_NOT_IN_OUTLINE",
                        "path": s_path,
                        "message": f"Section '{sec_id or sec_title}' does not match native core section outline of {sid}. Avoid generic summary templates.",
                        "fix": f"Align section_id/section_title to native outline: {[s['section_id'] + ':' + s['title'] for s in core_secs]}.",
                    }
                )
                continue

            covered_sec_ids.add(matched_sec["section_id"])
            matched_orders.append(matched_sec["order"])

            purpose = str(s_sum.get("purpose") or "").strip()
            if not purpose or purpose.startswith("TODO:"):
                blockers.append(
                    {
                        "code": "EMPTY_SECTION_PURPOSE",
                        "path": f"{s_path}.purpose",
                        "message": f"Section '{matched_sec['title']}' has empty/placeholder purpose.",
                        "fix": "Write a concise purpose grounded in the section text.",
                    }
                )

            key_points = [str(k).strip() for k in (s_sum.get("key_points") or []) if str(k).strip() and not str(k).strip().startswith("TODO:")]
            if not key_points:
                blockers.append(
                    {
                        "code": "EMPTY_SECTION_KEY_POINTS",
                        "path": f"{s_path}.key_points",
                        "message": f"Section '{matched_sec['title']}' must contain at least one grounded key point.",
                        "fix": "Add factual key_points supported by evidence.",
                    }
                )

            # Check fake page claims inside prose when no PDF pages exist
            if not has_any_pdf_pages:
                prose_blob = " ".join([purpose, str(s_sum.get("transition_from_prev") or "")] + key_points)
                if PAGE_CLAIM_RE.search(prose_blob):
                    verifier.stats["fabricated_page_blocked"] += 1
                    blockers.append(
                        {
                            "code": "FABRICATED_PAGE_NUMBER",
                            "path": s_path,
                            "message": f"Section summary prose mentions a page number, but source '{sid}' has no real PDF pages.",
                            "fix": "Remove page number claims from section summary text.",
                        }
                    )

            transition = s_sum.get("transition_from_prev")
            if idx > 0 and (not isinstance(transition, str) or not transition.strip() or transition.strip().startswith("TODO:")):
                transitions_missing += 1
                blockers.append(
                    {
                        "code": "MISSING_SECTION_TRANSITION",
                        "path": f"{s_path}.transition_from_prev",
                        "message": f"Non-opening section '{matched_sec['title']}' is missing `transition_from_prev` explaining argument continuity.",
                        "fix": "Describe how this section follows from or builds upon the previous section.",
                    }
                )

            ev_in = s_sum.get("evidence") or []
            if not isinstance(ev_in, list) or not ev_in:
                blockers.append(
                    {
                        "code": "MISSING_SECTION_EVIDENCE",
                        "path": f"{s_path}.evidence",
                        "message": f"Section '{matched_sec['title']}' has no verbatim evidence anchor.",
                        "fix": "Attach at least one evidence anchor with paragraph_id and verbatim quote.",
                    }
                )
                ev_verified = []
            else:
                ev_verified = [
                    verifier.verify_anchor(ev, sid, f"{s_path}.evidence[{ei}]")
                    for ei, ev in enumerate(ev_in)
                ]

            norm_sec_summaries.append(
                {
                    "section_id": matched_sec["section_id"],
                    "section_title": matched_sec["title"],
                    "section_order": matched_sec["order"],
                    "argument_role": str(s_sum.get("argument_role") or ("opening" if idx == 0 else "progression")),
                    "transition_from_prev": None if idx == 0 else str(transition or "").strip(),
                    "purpose": purpose,
                    "key_points": key_points,
                    "evidence": ev_verified,
                }
            )

        # Check section order preservation (strictly increasing native order)
        order_preserved = all(a < b for a, b in zip(matched_orders, matched_orders[1:]))
        if not order_preserved and matched_orders:
            blockers.append(
                {
                    "code": "SECTION_ORDER_MISMATCH",
                    "path": f"papers[{sid}].section_summaries",
                    "message": f"Section summary order {matched_orders} does not strictly follow native paper section order.",
                    "fix": "Reorder section_summaries to follow the paper's native section sequence.",
                }
            )

        missing_core = [s for s in core_secs if s["section_id"] not in covered_sec_ids]
        if missing_core:
            blockers.append(
                {
                    "code": "MISSING_CORE_SECTIONS",
                    "path": f"papers[{sid}].section_summaries",
                    "message": f"Missing {len(missing_core)} native core section(s): {[s['section_id'] + ':' + s['title'] for s in missing_core]}",
                    "fix": "Add section_summaries entries for all core sections in native order.",
                }
            )

        structure_audit[sid] = {
            "native_core_sections": len(core_secs),
            "covered_core_sections": len(covered_sec_ids),
            "coverage_ratio": round(len(covered_sec_ids) / max(1, len(core_secs)), 4),
            "order_preserved": order_preserved,
            "transitions_missing": transitions_missing,
        }

        # ------------------------------------------------------------------
        # 2. Unified Paper Card (6 Mandatory Fields + Explicit Preconditions)
        # ------------------------------------------------------------------
        card_in = p_draft.get("paper_card")
        if not isinstance(card_in, dict):
            card_in = {}
        card_out: Dict[str, Any] = {
            "source_id": sid,
            "title": str(p_draft.get("title") or src_meta["title"]),
            "fields": {},
        }
        for fname in PAPER_CARD_FIELDS:
            fpath = f"papers[{sid}].paper_card.{fname}"
            fobj = card_in.get(fname)
            if not isinstance(fobj, dict):
                blockers.append(
                    {
                        "code": "MISSING_PAPER_CARD_FIELD",
                        "path": fpath,
                        "message": f"Paper card for '{sid}' is missing required field '{fname}' ({FIELD_LABELS_ZH[fname]}).",
                        "fix": f"Populate '{fname}' with status, summary, verification_tier, and evidence.",
                    }
                )
                continue

            fstatus = str(fobj.get("status") or "reported").strip().lower()
            if fstatus not in ALLOWED_FIELD_STATUS:
                fstatus = "reported"

            fsummary = str(fobj.get("summary") or "").strip()
            if not fsummary or fsummary.startswith("TODO:"):
                blockers.append(
                    {
                        "code": "EMPTY_PAPER_CARD_SUMMARY",
                        "path": f"{fpath}.summary",
                        "message": f"Paper card field '{fname}' has empty or TODO summary.",
                        "fix": "Provide factual summary or explicitly document why it is not_reported.",
                    }
                )

            if not has_any_pdf_pages and PAGE_CLAIM_RE.search(fsummary):
                verifier.stats["fabricated_page_blocked"] += 1
                blockers.append(
                    {
                        "code": "FABRICATED_PAGE_NUMBER",
                        "path": f"{fpath}.summary",
                        "message": f"Paper card '{fname}' mentions a page number without PDF page numbers.",
                        "fix": "Remove page claims from summary text.",
                    }
                )

            vtier = str(fobj.get("verification_tier") or "machine_verifiable").strip()
            if vtier not in ALLOWED_VERIFICATION_TIERS:
                vtier = "human_review_required"

            ev_in = fobj.get("evidence") or []
            ev_verified = [
                verifier.verify_anchor(ev, sid, f"{fpath}.evidence[{ei}]")
                for ei, ev in enumerate(ev_in)
                if isinstance(ev, dict)
            ]
            if fstatus in ("reported", "partially_reported") and not ev_verified:
                blockers.append(
                    {
                        "code": "MISSING_CARD_EVIDENCE",
                        "path": f"{fpath}.evidence",
                        "message": f"Reported paper card field '{fname}' must carry at least one verbatim evidence anchor.",
                        "fix": "Add verbatim evidence anchor pointing to the supporting paragraph.",
                    }
                )

            clean_field: Dict[str, Any] = {
                "label_zh": FIELD_LABELS_ZH[fname],
                "status": fstatus,
                "summary": fsummary,
                "verification_tier": vtier,
                "review_reason": fobj.get("review_reason"),
                "evidence": ev_verified,
            }
            if fname == "methods_and_preconditions":
                method_txt = str(fobj.get("method") or "").strip()
                preconds = fobj.get("preconditions")
                if not isinstance(preconds, list):
                    preconds = [str(preconds)] if preconds else []
                preconds = [str(x).strip() for x in preconds if str(x).strip() and not str(x).strip().startswith("TODO:")]
                if fstatus != "not_reported" and not preconds:
                    blockers.append(
                        {
                            "code": "MISSING_METHOD_PRECONDITIONS",
                            "path": f"{fpath}.preconditions",
                            "message": "methods_and_preconditions must explicitly list preconditions/scope boundaries under which conclusions hold (or explicitly state 'Not reported in source').",
                            "fix": "Add non-empty `preconditions` list grounded in the paper.",
                        }
                    )
                clean_field["method"] = method_txt or fsummary
                clean_field["preconditions"] = preconds

            card_out["fields"][fname] = clean_field

        paper_cards_out.append(card_out)
        normalized_papers.append(
            {
                "source_id": sid,
                "title": card_out["title"],
                "section_summaries": norm_sec_summaries,
                "paper_card": card_out["fields"],
            }
        )

    # ------------------------------------------------------------------
    # 3. Terminology Glossary Normalization & Knowledge Items Dedup/Triage
    # ------------------------------------------------------------------
    glossary_in = draft.get("terminology_glossary") or []
    alias_to_canonical: Dict[str, str] = {}
    abbrev_conflicts: Dict[str, set] = defaultdict(set)
    glossary_out: List[Dict[str, Any]] = []

    for gi, gitem in enumerate(glossary_in if isinstance(glossary_in, list) else []):
        if not isinstance(gitem, dict):
            continue
        cterm = str(gitem.get("canonical_term") or "").strip()
        if not cterm or cterm.startswith("TODO:"):
            continue
        abbrevs = [str(a).strip() for a in (gitem.get("abbreviations") or []) if str(a).strip() and not str(a).strip().startswith("TODO")]
        aliases = [str(a).strip() for a in (gitem.get("aliases") or []) if str(a).strip() and not str(a).strip().startswith("TODO")]
        ev_verified = [
            verifier.verify_anchor(ev, str(gitem.get("source_id") or ""), f"terminology_glossary[{gi}].evidence[{ei}]")
            for ei, ev in enumerate(gitem.get("evidence") or [])
            if isinstance(ev, dict)
        ]
        norm_c = normalize_for_key(cterm)
        alias_to_canonical[norm_c] = cterm
        for tok in abbrevs + aliases:
            ntok = normalize_for_key(tok)
            if not ntok:
                continue
            abbrev_conflicts[ntok].add(cterm)
            alias_to_canonical[ntok] = cterm

        glossary_out.append(
            {
                "canonical_term": cterm,
                "abbreviations": abbrevs,
                "aliases": aliases,
                "definition": str(gitem.get("definition") or "").strip(),
                "evidence": ev_verified,
            }
        )

    for abbr_key, terms in abbrev_conflicts.items():
        if len(terms) > 1:
            blockers.append(
                {
                    "code": "TERMINOLOGY_ABBREVIATION_CONFLICT",
                    "path": "terminology_glossary",
                    "message": f"Abbreviation/alias '{abbr_key}' maps to conflicting canonical terms: {sorted(terms)}.",
                    "fix": "Disambiguate the abbreviation or merge duplicate glossary entries.",
                }
            )

    kitems_in = draft.get("knowledge_items") or []
    if not isinstance(kitems_in, list) or not kitems_in:
        blockers.append(
            {
                "code": "EMPTY_KNOWLEDGE_ITEMS",
                "path": "knowledge_items",
                "message": "No retrievable knowledge_items provided.",
                "fix": "Extract atomic, anchored knowledge_items covering key concepts, variables, methods, preconditions, findings, and limitations.",
            }
        )
        kitems_in = []

    kitems_out: List[Dict[str, Any]] = []
    seen_exact_keys: Dict[Tuple[str, str, str], str] = {}
    human_review_queue: List[Dict[str, Any]] = []

    for ki, kitem in enumerate(kitems_in):
        if not isinstance(kitem, dict):
            continue
        kpath = f"knowledge_items[{ki}]"
        kid = str(kitem.get("item_id") or f"K{ki+1:03d}").strip()
        sid = str(kitem.get("source_id") or (next(iter(sources_map.keys())) if len(sources_map) == 1 else "")).strip()
        itype = str(kitem.get("item_type") or "").strip().lower()
        if itype not in ALLOWED_ITEM_TYPES:
            blockers.append(
                {
                    "code": "INVALID_ITEM_TYPE",
                    "path": f"{kpath}.item_type",
                    "message": f"Invalid item_type '{itype}' on {kid}. Allowed: {sorted(ALLOWED_ITEM_TYPES)}.",
                    "fix": "Use a controlled item_type value.",
                }
            )
            continue

        raw_term = str(kitem.get("canonical_term") or "").strip()
        stmt = str(kitem.get("statement") or "").strip()
        if not raw_term or raw_term.startswith("TODO:") or not stmt or stmt.startswith("TODO:"):
            blockers.append(
                {
                    "code": "INCOMPLETE_KNOWLEDGE_ITEM",
                    "path": kpath,
                    "message": f"Knowledge item {kid} has empty or TODO canonical_term/statement.",
                    "fix": "Fill canonical_term and atomic statement.",
                }
            )
            continue

        if not has_any_pdf_pages and PAGE_CLAIM_RE.search(stmt):
            verifier.stats["fabricated_page_blocked"] += 1
            blockers.append(
                {
                    "code": "FABRICATED_PAGE_NUMBER",
                    "path": f"{kpath}.statement",
                    "message": f"Knowledge item {kid} mentions a page number without PDF page numbers.",
                    "fix": "Remove page claim from statement.",
                }
            )

        # Normalize canonical_term via glossary alias table
        norm_term_key = normalize_for_key(raw_term)
        resolved_term = alias_to_canonical.get(norm_term_key, raw_term)
        aliases = [str(a).strip() for a in (kitem.get("aliases") or []) if str(a).strip()]
        if resolved_term != raw_term:
            if raw_term not in aliases:
                aliases.append(raw_term)
            change_log.append(
                {
                    "type": "normalized_canonical_term",
                    "path": f"{kpath}.canonical_term",
                    "item_id": kid,
                    "from_term": raw_term,
                    "to_term": resolved_term,
                }
            )

        vtier = str(kitem.get("verification_tier") or "").strip()
        if vtier not in ALLOWED_VERIFICATION_TIERS:
            blockers.append(
                {
                    "code": "INVALID_VERIFICATION_TIER",
                    "path": f"{kpath}.verification_tier",
                    "message": f"Knowledge item {kid} has invalid verification_tier '{vtier}'.",
                    "fix": "Set verification_tier to 'machine_verifiable' or 'human_review_required'.",
                }
            )
            vtier = "human_review_required"

        review_reason = str(kitem.get("review_reason") or "").strip() or None
        if vtier == "human_review_required" and not review_reason:
            blockers.append(
                {
                    "code": "MISSING_HUMAN_REVIEW_REASON",
                    "path": f"{kpath}.review_reason",
                    "message": f"Knowledge item {kid} is marked human_review_required but lacks `review_reason`.",
                    "fix": "Explain why human confirmation is required and where to inspect.",
                }
            )

        # Warn if item references a missing modality yet claims machine_verifiable
        if vtier == "machine_verifiable" and sid in missing_mod_by_src:
            if re.search(r"(?i)\b(?:curve|plot|heatmap|visually|figure\s*\d+\s*shows|图\s*\d+\s*显示|趋势图)", stmt):
                warnings.append(
                    {
                        "code": "VISUAL_CLAIM_NEEDS_HUMAN_REVIEW",
                        "path": kpath,
                        "message": f"Item {kid} references figure visuals while figure_pixels are missing; consider marking human_review_required.",
                    }
                )

        ev_in = kitem.get("evidence") or []
        ev_verified = [
            verifier.verify_anchor(ev, sid, f"{kpath}.evidence[{ei}]")
            for ei, ev in enumerate(ev_in)
            if isinstance(ev, dict)
        ]
        if not ev_verified:
            blockers.append(
                {
                    "code": "MISSING_KNOWLEDGE_ITEM_EVIDENCE",
                    "path": f"{kpath}.evidence",
                    "message": f"Knowledge item {kid} has no verbatim evidence anchor.",
                    "fix": "Attach at least one verbatim evidence anchor.",
                }
            )

        # Duplicate detection: exact key (source_id, item_type, norm_resolved_term) & near-duplicate statement
        dedup_key = (sid, itype, normalize_for_key(resolved_term))
        stmt_tokens = tokenize_for_similarity(stmt)
        dup_detected = False

        if dedup_key in seen_exact_keys:
            prev_id = seen_exact_keys[dedup_key]
            # Check if same item_type & canonical_term already exists
            prev_obj = next((x for x in kitems_out if x["item_id"] == prev_id), None)
            sim = jaccard_sim(stmt_tokens, tokenize_for_similarity(prev_obj["statement"])) if prev_obj else 1.0
            seq_ratio = difflib.SequenceMatcher(None, normalize_for_key(stmt), normalize_for_key(prev_obj["statement"])).ratio() if prev_obj else 1.0
            if sim >= 0.55 or seq_ratio >= 0.65:
                dup_detected = True
                blockers.append(
                    {
                        "code": "DUPLICATE_KNOWLEDGE_ITEM",
                        "path": kpath,
                        "message": f"Knowledge item {kid} duplicates {prev_id} on normalized key ({sid}, {itype}, '{resolved_term}') (sim={max(sim, seq_ratio):.2f}).",
                        "fix": f"Merge {kid} into {prev_id} and keep aliases consolidated.",
                    }
                )
            elif not kitem.get("conflict_or_distinction_note"):
                warnings.append(
                    {
                        "code": "POTENTIAL_CONFLICT_OR_OVERLAP",
                        "path": kpath,
                        "message": f"Knowledge item {kid} shares key ({sid}, {itype}, '{resolved_term}') with {prev_id} with differing statement; verify no contradiction.",
                    }
                )
        else:
            # Also scan near-duplicate statements within same source even if canonical_term differs
            for prev_obj in kitems_out:
                if prev_obj["source_id"] == sid and prev_obj["item_type"] == itype:
                    sim = jaccard_sim(stmt_tokens, tokenize_for_similarity(prev_obj["statement"]))
                    if sim >= 0.85:
                        dup_detected = True
                        blockers.append(
                            {
                                "code": "NEAR_DUPLICATE_KNOWLEDGE_ITEM",
                                "path": kpath,
                                "message": f"Knowledge item {kid} is near-duplicate of {prev_obj['item_id']} (Jaccard={sim:.2f}).",
                                "fix": f"Deduplicate {kid} and {prev_obj['item_id']} into a single canonical entry.",
                            }
                        )
                        break

        seen_exact_keys.setdefault(dedup_key, kid)
        tags = sorted({str(t).strip().lower() for t in (kitem.get("tags") or []) if str(t).strip() and str(t).strip().lower() != "todo"})
        out_entry = {
            "item_id": kid,
            "source_id": sid,
            "item_type": itype,
            "canonical_term": resolved_term,
            "aliases": sorted(set(aliases)),
            "statement": stmt,
            "tags": tags,
            "verification_tier": vtier,
            "review_reason": review_reason,
            "duplicate_flagged": dup_detected,
            "evidence": ev_verified,
        }
        kitems_out.append(out_entry)
        if vtier == "human_review_required":
            human_review_queue.append(
                {
                    "item_id": kid,
                    "source_id": sid,
                    "canonical_term": resolved_term,
                    "review_reason": review_reason,
                    "anchors": [
                        {
                            "paragraph_id": e.get("paragraph_id"),
                            "section_title": e.get("section_title"),
                            "page_number": e.get("page_number"),
                        }
                        for e in ev_verified
                    ],
                }
            )

    # Also add any human_review_required paper card fields to human_review_queue
    for card in paper_cards_out:
        for fname, fval in card["fields"].items():
            if fval.get("verification_tier") == "human_review_required" or fval.get("status") in ("not_reported", "uncertain"):
                human_review_queue.append(
                    {
                        "item_id": f"{card['source_id']}.paper_card.{fname}",
                        "source_id": card["source_id"],
                        "canonical_term": fval["label_zh"],
                        "review_reason": fval.get("review_reason") or f"Field status={fval.get('status')}; confirm against full source/supplementary material.",
                        "anchors": [
                            {"paragraph_id": e.get("paragraph_id"), "section_title": e.get("section_title")}
                            for e in fval.get("evidence", [])
                        ],
                    }
                )

    # Cross-paper comparison matrix (useful both for single and multi-paper cases)
    cross_comparison = {
        "fields": list(PAPER_CARD_FIELDS),
        "rows": [
            {
                "source_id": c["source_id"],
                "title": c["title"],
                **{
                    f: {
                        "status": c["fields"].get(f, {}).get("status", "missing"),
                        "summary": c["fields"].get(f, {}).get("summary", ""),
                        **(
                            {"preconditions": c["fields"].get(f, {}).get("preconditions", [])}
                            if f == "methods_and_preconditions"
                            else {}
                        ),
                    }
                    for f in PAPER_CARD_FIELDS
                },
            }
            for c in paper_cards_out
        ],
    }

    # Uncertainties & Unreported consolidation
    uncertainties: List[Dict[str, Any]] = []
    for u in draft.get("unreported_and_uncertainties") or []:
        if isinstance(u, dict):
            uncertainties.append(u)
        elif isinstance(u, str) and u.strip():
            uncertainties.append({"type": "note", "detail": u.strip()})
    for mm in case_brief.get("missing_modalities", []):
        uncertainties.append(
            {
                "type": "missing_modality",
                "source_id": mm["source_id"],
                "modality": mm["modality"],
                "detail": mm["detail"],
            }
        )
    for iss in case_brief.get("input_issues", []):
        uncertainties.append(
            {
                "type": "input_issue",
                "code": iss["code"],
                "source_file": iss.get("source_file"),
                "detail": iss["detail"],
            }
        )

    total_anchors = verifier.stats["total"]
    ver_rate = round(verifier.stats["verified"] / total_anchors, 4) if total_anchors else 0.0
    anchor_audit = {**verifier.stats, "verification_rate": ver_rate}

    triage_counts = Counter(k["verification_tier"] for k in kitems_out)

    return {
        "papers": normalized_papers,
        "paper_cards": paper_cards_out,
        "cross_paper_comparison": cross_comparison,
        "terminology_glossary": glossary_out,
        "knowledge_items": kitems_out,
        "triage_summary": {
            "machine_verifiable_count": triage_counts.get("machine_verifiable", 0),
            "human_review_required_count": triage_counts.get("human_review_required", 0),
            "human_review_queue": human_review_queue,
        },
        "structure_audit": structure_audit,
        "anchor_audit": anchor_audit,
        "verified_evidence": verifier.verified_flat,
        "uncertainties": uncertainties,
        "change_log": change_log,
        "blockers": blockers,
        "warnings": warnings,
    }


def render_structured_notes_md(
    case_id: str,
    status: str,
    status_reason: str,
    validated: Dict[str, Any],
    case_brief: Dict[str, Any],
) -> str:
    lines = [
        f"# Structured Literature Notes — `{case_id}`",
        "",
        f"- **Run Status**: `{status}` — {status_reason}",
        f"- **Anchor Verification**: `{validated['anchor_audit']['verified']}/{validated['anchor_audit']['total']}` verified (`{validated['anchor_audit']['verification_rate']*100:.1f}%`), auto-reanchored=`{validated['anchor_audit']['reanchored']}`, fabricated-page-blocked=`{validated['anchor_audit']['fabricated_page_blocked']}`",
        f"- **Knowledge Triage**: machine-verifiable=`{validated['triage_summary']['machine_verifiable_count']}`, human-review-required=`{validated['triage_summary']['human_review_required_count']}`",
        f"- **PDF Real Page Numbers Available**: `{case_brief.get('has_pdf_page_numbers', False)}`",
        "",
    ]

    for p in validated["papers"]:
        sid = p["source_id"]
        lines.extend([f"## Paper `{sid}`: {p['title']}", ""])
        lines.append("### 1. Unified Paper Card (论文卡片)")
        lines.append("")
        lines.append("| 字段 | 状态 | 复核层级 | 核心内容与前提条件 | 原文锚点 |")
        lines.append("|---|---|---|---|---|")
        for fname in PAPER_CARD_FIELDS:
            fval = p["paper_card"].get(fname)
            if not fval:
                lines.append(f"| {FIELD_LABELS_ZH[fname]} | missing | human_review_required | 未提供 | - |")
                continue
            body = fval["summary"].replace("|", "\\|").replace("\n", " ")
            if fname == "methods_and_preconditions" and fval.get("preconditions"):
                pre = "; ".join(fval["preconditions"]).replace("|", "\\|")
                body += f" **前提条件**: {pre}"
            anchors = ", ".join(
                f"`{e.get('paragraph_id')}`"
                + (f" (p.{e['page_number']})" if e.get("page_number") else "")
                + (f" [{e['char_span'][0]}:{e['char_span'][1]}]" if e.get("char_span") else "")
                for e in fval.get("evidence", [])
            ) or "-"
            tier_tag = "机器可核验" if fval["verification_tier"] == "machine_verifiable" else "需人工确认"
            lines.append(f"| {fval['label_zh']} | `{fval['status']}` | {tier_tag} | {body} | {anchors} |")

        lines.extend(["", "### 2. Native Section Summaries (按论文原生章节与论证顺序)", ""])
        for sec in p["section_summaries"]:
            lines.append(f"#### {sec['section_order']}. {sec['section_title']} (`{sec['section_id']}` · `{sec['argument_role']}`)")
            if sec.get("transition_from_prev"):
                lines.append(f"- **论证承接**: {sec['transition_from_prev']}")
            lines.append(f"- **章节目的**: {sec['purpose']}")
            for kp in sec["key_points"]:
                lines.append(f"  - {kp}")
            for ev in sec.get("evidence", []):
                pstr = f", p.{ev['page_number']}" if ev.get("page_number") else ""
                span = f", span={ev['char_span']}" if ev.get("char_span") else ""
                lines.append(f"  - **依据** (`{ev.get('paragraph_id')}`{pstr}{span}): \"{ev.get('matched_verbatim') or ev.get('quote')}\"")
            lines.append("")

    if validated["terminology_glossary"]:
        lines.extend(["## Terminology & Abbreviation Glossary (术语与缩写规范表)", ""])
        lines.append("| 规范术语 | 缩写 | 别名 | 定义 |")
        lines.append("|---|---|---|---|")
        for g in validated["terminology_glossary"]:
            lines.append(
                f"| {g['canonical_term']} | {', '.join(g['abbreviations']) or '-'} | {', '.join(g['aliases']) or '-'} | {g['definition'].replace('|', '\\|')} |"
            )
        lines.append("")

    if validated["knowledge_items"]:
        lines.extend(["## Retrievable Knowledge Items (可检索知识点条目)", ""])
        lines.append("| ID | 来源 | 类型 | 规范词条 | 复核层级 | 知识点陈述 | 锚点 |")
        lines.append("|---|---|---|---|---|---|---|")
        for k in validated["knowledge_items"]:
            tier_tag = "机器可核验" if k["verification_tier"] == "machine_verifiable" else "需人工确认"
            anchors = ", ".join(
                f"`{e.get('paragraph_id')}`" + (f" (p.{e['page_number']})" if e.get("page_number") else "")
                for e in k.get("evidence", [])
            ) or "-"
            stmt_clean = k["statement"].replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| `{k['item_id']}` | `{k['source_id']}` | `{k['item_type']}` | {k['canonical_term']} | {tier_tag} | {stmt_clean} | {anchors} |"
            )
        lines.append("")

    if validated["triage_summary"]["human_review_queue"]:
        lines.extend(["## Human Review & Takeover Queue (需人工确认与接管清单)", ""])
        for h in validated["triage_summary"]["human_review_queue"]:
            lines.append(f"- `{h['item_id']}` ({h['canonical_term']}): {h['review_reason']}")
        lines.append("")

    if validated["uncertainties"]:
        lines.extend(["## Unreported Items, Missing Modalities & Uncertainties", ""])
        for u in validated["uncertainties"]:
            lines.append(f"- **[{u.get('type', 'uncertainty')}]** {u.get('detail') or json.dumps(u, ensure_ascii=False)}")
        lines.append("")

    return "\n".join(lines)


def build_result_with_contract(
    case_brief: Dict[str, Any],
    validated: Dict[str, Any],
    notes_md: str,
    canonical_status: str,
    status_reason: str,
    extra_fields: Dict[str, Any],
    out_artifacts: Dict[str, str],
) -> Tuple[Dict[str, Any], List[str]]:
    contract = case_brief["output_contract"]
    mapped_status = map_status_to_enum(canonical_status, contract.get("status_enum") or [])

    sources_summary = [
        {
            "source_id": s["source_id"],
            "source_file": s["source_file"],
            "title": s["title"],
            "format": s["format"],
            "has_pdf_page_numbers": s["has_pdf_page_numbers"],
            "paragraph_count": s["paragraph_count"],
        }
        for s in case_brief.get("sources", [])
    ]

    single_card = validated["paper_cards"][0] if len(validated["paper_cards"]) == 1 else validated["paper_cards"]
    all_sec_summaries = [
        {"source_id": p["source_id"], "title": p["title"], "sections": p["section_summaries"]}
        for p in validated["papers"]
    ]

    result: Dict[str, Any] = {
        "case_id": case_brief["case_id"],
        "status": mapped_status,
        "canonical_status": canonical_status,
        "status_reason": status_reason,
        "generated_at": utc_now(),
        "sources": sources_summary,
        "papers": validated["papers"],
        "section_summaries": all_sec_summaries,
        "paper_cards": validated["paper_cards"],
        "cross_paper_comparison": validated["cross_paper_comparison"],
        "terminology_glossary": validated["terminology_glossary"],
        "knowledge_items": validated["knowledge_items"],
        "evidence": validated["verified_evidence"],
        "evidence_audit": {
            "structure": validated["structure_audit"],
            "anchors": validated["anchor_audit"],
            "triage": {
                "machine_verifiable_count": validated["triage_summary"]["machine_verifiable_count"],
                "human_review_required_count": validated["triage_summary"]["human_review_required_count"],
            },
        },
        "uncertainties": validated["uncertainties"],
        "manual_takeover_points": validated["triage_summary"]["human_review_queue"],
        "change_log": validated["change_log"],
        "artifacts": out_artifacts,
    }

    # Semantic alias resolution for dynamic output_contract required_fields
    alias_resolvers: Dict[str, Any] = {
        "case_id": case_brief["case_id"],
        "id": case_brief["case_id"],
        "task_id": case_brief["case_id"],
        "status": mapped_status,
        "run_status": mapped_status,
        "execution_status": mapped_status,
        "status_reason": status_reason,
        "reason": status_reason,
        "summary": notes_md,
        "structured_notes": notes_md,
        "notes": notes_md,
        "report": notes_md,
        "markdown": notes_md,
        "paper_card": single_card,
        "paper_cards": validated["paper_cards"],
        "structured_card": single_card,
        "section_summaries": all_sec_summaries,
        "sections": all_sec_summaries,
        "chapter_summaries": all_sec_summaries,
        "knowledge_items": validated["knowledge_items"],
        "knowledge_points": validated["knowledge_items"],
        "retrievable_notes": validated["knowledge_items"],
        "terminology": validated["terminology_glossary"],
        "glossary": validated["terminology_glossary"],
        "terminology_glossary": validated["terminology_glossary"],
        "comparison": validated["cross_paper_comparison"],
        "cross_paper_comparison": validated["cross_paper_comparison"],
        "sources": sources_summary,
        "evidence": validated["verified_evidence"],
        "citations": validated["verified_evidence"],
        "provenance": validated["verified_evidence"],
        "anchors": validated["verified_evidence"],
        "uncertainty": validated["uncertainties"],
        "uncertainties": validated["uncertainties"],
        "unreported": validated["uncertainties"],
        "limitations": validated["uncertainties"],
        "change_log": validated["change_log"],
        "changes": validated["change_log"],
        "audit": result["evidence_audit"],
        "manual_takeover": validated["triage_summary"]["human_review_queue"],
        "human_review": validated["triage_summary"]["human_review_queue"],
        "answer": {
            "paper_cards": validated["paper_cards"],
            "section_summaries": all_sec_summaries,
            "knowledge_items": validated["knowledge_items"],
        },
        "result": {
            "paper_cards": validated["paper_cards"],
            "section_summaries": all_sec_summaries,
            "knowledge_items": validated["knowledge_items"],
        },
    }

    # Merge explicit extra_fields first
    for ek, ev in extra_fields.items():
        result[ek] = ev

    unresolved_required: List[str] = []
    field_types = contract.get("field_types") or {}
    for req in contract.get("required_fields") or []:
        if req in result and result[req] is not None:
            continue
        key_l = req.lower()
        if key_l in alias_resolvers:
            val = alias_resolvers[key_l]
            expected_t = field_types.get(req)
            if expected_t == "string" and not isinstance(val, str):
                val = json.dumps(val, ensure_ascii=False)
            elif expected_t == "array" and not isinstance(val, list):
                val = [val]
            elif expected_t == "object" and isinstance(val, list):
                val = val[0] if len(val) == 1 and isinstance(val[0], dict) else {"items": val}
            result[req] = val
        else:
            expected_t = field_types.get(req)
            if expected_t == "array":
                result[req] = []
            elif expected_t == "object":
                result[req] = {}
            elif expected_t == "boolean":
                result[req] = canonical_status == "success"
            elif expected_t in ("integer", "number"):
                result[req] = 0
            else:
                result[req] = status_reason
            unresolved_required.append(req)

    return result, unresolved_required


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    case_brief, brief_err = load_json_safe(work_dir / "case_brief.json")
    work_index, idx_err = load_json_safe(work_dir / "work_index.json")
    if brief_err or idx_err or not isinstance(case_brief, dict) or not isinstance(work_index, dict):
        print(json.dumps({"ok": False, "error": brief_err or idx_err or "Run `prep` first."}, ensure_ascii=False))
        return 1

    extra_fields: Dict[str, Any] = {}
    if args.extra_fields:
        ef_path = Path(args.extra_fields)
        if ef_path.exists():
            ef_data, _ = load_json_safe(ef_path)
            if isinstance(ef_data, dict):
                extra_fields.update(ef_data)
        else:
            try:
                parsed_ef = json.loads(args.extra_fields)
                if isinstance(parsed_ef, dict):
                    extra_fields.update(parsed_ef)
            except Exception:
                pass

    # Handle unreadable / empty inputs gracefully without needing a full draft
    if not case_brief.get("sources"):
        canonical_status = case_brief.get("recommended_status") or "refused"
        if canonical_status not in ("refused", "unverifiable"):
            canonical_status = "refused"
        issue_desc = "; ".join(i["detail"] for i in case_brief.get("input_issues", [])) or "No readable input sources."
        empty_validated = {
            "papers": [],
            "paper_cards": [],
            "cross_paper_comparison": {"fields": list(PAPER_CARD_FIELDS), "rows": []},
            "terminology_glossary": [],
            "knowledge_items": [],
            "triage_summary": {
                "machine_verifiable_count": 0,
                "human_review_required_count": 0,
                "human_review_queue": [
                    {
                        "item_id": "INPUT_BLOCKER",
                        "source_id": "input",
                        "canonical_term": "Readable Source Required",
                        "review_reason": issue_desc,
                        "anchors": [],
                    }
                ],
            },
            "structure_audit": {},
            "anchor_audit": {"total": 0, "verified": 0, "reanchored": 0, "failed": 0, "fabricated_page_blocked": 0, "page_mismatch_fixed": 0, "verification_rate": 0.0},
            "verified_evidence": [],
            "uncertainties": [{"type": "input_issue", **i} for i in case_brief.get("input_issues", [])],
            "change_log": [],
            "blockers": [],
            "warnings": [],
        }
        notes_md = render_structured_notes_md(case_brief["case_id"], canonical_status, issue_desc, empty_validated, case_brief)
        artifacts = {
            "result_json": "result.json",
            "structured_notes_md": "structured_notes.md",
            "paper_card_json": "paper_card.json",
            "knowledge_items_json": "knowledge_items.json",
        }
        result_obj, _ = build_result_with_contract(case_brief, empty_validated, notes_md, canonical_status, issue_desc, extra_fields, artifacts)
        atomic_write_text(out_dir / "structured_notes.md", notes_md)
        atomic_write_json(out_dir / "paper_card.json", {"case_id": case_brief["case_id"], "status": result_obj["status"], "paper_cards": []})
        atomic_write_json(out_dir / "knowledge_items.json", {"case_id": case_brief["case_id"], "status": result_obj["status"], "items": [], "human_review_queue": empty_validated["triage_summary"]["human_review_queue"]})
        atomic_write_json(out_dir / "result.json", result_obj)
        print(json.dumps({"ok": True, "mode": args.mode, "status": result_obj["status"], "canonical_status": canonical_status, "reason": issue_desc, "actionable_fixes": []}, ensure_ascii=False))
        return 0

    draft_path = Path(args.draft).resolve() if args.draft else (work_dir / "draft.json")
    draft_data, draft_err = load_json_safe(draft_path)
    if draft_err or not isinstance(draft_data, dict):
        print(json.dumps({"ok": False, "error": draft_err or f"Draft file unreadable: {draft_path}"}, ensure_ascii=False))
        return 1

    if isinstance(draft_data.get("extra_contract_fields"), dict):
        merged_extra = dict(draft_data["extra_contract_fields"])
        merged_extra.update(extra_fields)
        extra_fields = merged_extra

    validated = validate_and_enrich_draft(draft_data, case_brief, work_index)
    blockers = validated["blockers"]

    # Determine honest canonical status
    rec_base = case_brief.get("recommended_status", "success")
    override = draft_data.get("status_override")
    if args.mode == "draft":
        canonical_status = "partial"
        status_reason = f"Early draft checkpoint saved ({len(blockers)} blocker(s) remaining before finalization)."
    elif blockers:
        canonical_status = "partial"
        status_reason = f"Final build degraded to partial because {len(blockers)} verification blocker(s) remain unresolved."
    elif override in ("partial", "unverifiable", "refused"):
        canonical_status = override
        status_reason = str(draft_data.get("status_reason") or f"Explicitly marked {override} due to source boundary conditions.")
    elif rec_base == "partial":
        canonical_status = "partial"
        status_reason = "Completed with verified anchors, but source quality constraints (e.g., scanned/two-column PDF) require manual confirmation."
    else:
        canonical_status = "success"
        status_reason = "All native sections aligned, 6-field paper card complete with preconditions, knowledge items deduplicated, and 100% anchors verified verbatim."

    artifacts = {
        "result_json": "result.json",
        "structured_notes_md": "structured_notes.md",
        "paper_card_json": "paper_card.json",
        "knowledge_items_json": "knowledge_items.json",
    }

    notes_md = render_structured_notes_md(case_brief["case_id"], canonical_status, status_reason, validated, case_brief)
    result_obj, unresolved_req = build_result_with_contract(
        case_brief, validated, notes_md, canonical_status, status_reason, extra_fields, artifacts
    )

    if unresolved_req:
        validated["warnings"].append(
            {
                "code": "UNMAPPED_CONTRACT_FIELDS",
                "path": "output_contract",
                "message": f"Contract required fields not semantically mapped (auto-defaulted): {unresolved_req}. Pass via --extra-fields or draft.extra_contract_fields.",
            }
        )

    # Build indexed knowledge store
    idx_by_type: Dict[str, List[str]] = defaultdict(list)
    idx_by_tag: Dict[str, List[str]] = defaultdict(list)
    for k in validated["knowledge_items"]:
        idx_by_type[k["item_type"]].append(k["item_id"])
        for t in k["tags"]:
            idx_by_tag[t].append(k["item_id"])

    # Atomic writes of all deliverables
    atomic_write_text(out_dir / "structured_notes.md", notes_md)
    atomic_write_json(
        out_dir / "paper_card.json",
        {
            "case_id": case_brief["case_id"],
            "status": result_obj["status"],
            "paper_cards": validated["paper_cards"],
            "cross_paper_comparison": validated["cross_paper_comparison"],
        },
    )
    atomic_write_json(
        out_dir / "knowledge_items.json",
        {
            "case_id": case_brief["case_id"],
            "status": result_obj["status"],
            "terminology_glossary": validated["terminology_glossary"],
            "items": validated["knowledge_items"],
            "index_by_type": dict(idx_by_type),
            "index_by_tag": dict(idx_by_tag),
            "human_review_queue": validated["triage_summary"]["human_review_queue"],
        },
    )
    atomic_write_json(out_dir / "result.json", result_obj)

    actionable_fixes = [
        f"[{b['code']}] {b['path']}: {b['message']} -> FIX: {b['fix']}"
        for b in blockers[:20]
    ]
    if len(blockers) > 20:
        actionable_fixes.append(f"... and {len(blockers) - 20} more blocker(s) in build_report.json")

    report = {
        "mode": args.mode,
        "validation_passed": len(blockers) == 0,
        "status": result_obj["status"],
        "canonical_status": canonical_status,
        "status_reason": status_reason,
        "structure_audit": validated["structure_audit"],
        "anchor_audit": validated["anchor_audit"],
        "triage_counts": {
            "machine_verifiable": validated["triage_summary"]["machine_verifiable_count"],
            "human_review_required": validated["triage_summary"]["human_review_required_count"],
        },
        "blocker_count": len(blockers),
        "warning_count": len(validated["warnings"]),
        "change_log_count": len(validated["change_log"]),
        "actionable_fixes": actionable_fixes,
        "warnings": validated["warnings"][:15],
        "output_dir": str(out_dir),
    }
    atomic_write_json(work_dir / "build_report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))

    # In final mode, return exit code 2 if verification blockers exist so agent iterates
    if args.mode == "final" and blockers:
        return 2
    return 0


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reading 10 Studio: Paper Summaries & Structured Notes deterministic pipeline."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prep", help="Ingest input papers, extract native outline & paragraph index.")
    p_prep.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and papers.")
    p_prep.add_argument("--work-dir", required=True, help="Working directory for brief, index, and draft template.")

    p_read = sub.add_parser("read", help="Paginated/filtered inspection of indexed paragraphs.")
    p_read.add_argument("--work-dir", required=True, help="Working directory created by `prep`.")
    p_read.add_argument("--source", default=None, help="Filter by source_id (e.g. S1).")
    p_read.add_argument("--section", default=None, help="Filter by section_id or section_title substring.")
    p_read.add_argument("--location-type", default=None, help="Filter by location_type (abstract/body/back_matter/etc).")
    p_read.add_argument("--search", default=None, help="Case-insensitive regex search over paragraph text.")
    p_read.add_argument("--start", type=int, default=0, help="Start offset (default: 0).")
    p_read.add_argument("--limit", type=int, default=25, help="Max paragraphs to return (default: 25).")
    p_read.add_argument("--max-chars", type=int, default=12000, help="Character budget cap per call (default: 12000).")

    p_build = sub.add_parser("build", help="Verify draft deterministically and emit structured artifacts + result.json.")
    p_build.add_argument("--work-dir", required=True, help="Working directory created by `prep`.")
    p_build.add_argument("--out-dir", required=True, help="Output directory (e.g. /app/output).")
    p_build.add_argument("--draft", default=None, help="Path to filled draft JSON (default: <work-dir>/draft.json).")
    p_build.add_argument("--extra-fields", default=None, help="Optional JSON file or JSON string for extra contract fields.")
    p_build.add_argument("--mode", choices=("draft", "final"), default="final", help="draft=early checkpoint; final=strict gate.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "prep":
        return cmd_prep(args)
    if args.cmd == "read":
        return cmd_read(args)
    if args.cmd == "build":
        return cmd_build(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
