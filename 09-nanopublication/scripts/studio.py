#!/usr/bin/env python3
"""Nanopublication Studio: deterministic ingest, verification, and 4-graph RDF export.

Pure Python 3.9+ standard library implementation (optional graceful fallback for
preinstalled PDF/OCR utilities). Designed for Harbor / DeepSeek Harness execution.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TOOL_NAME = "nanopublication-studio"
TOOL_VERSION = "1.0.0"

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".text", ".xml", ".nxml", ".jats",
    ".json", ".tex", ".csv", ".tsv", ".rst",
}
PDF_EXTENSIONS = {".pdf"}

BUILTIN_VOCAB: Dict[str, Any] = {
    "predicates": {
        "increases": {"uri": "http://purl.obolibrary.org/obo/RO_0002213", "opposite": "decreases"},
        "decreases": {"uri": "http://purl.obolibrary.org/obo/RO_0002212", "opposite": "increases"},
        "causes": {"uri": "http://purl.obolibrary.org/obo/RO_0002410", "opposite": "no_significant_effect_on"},
        "inhibits": {"uri": "http://purl.obolibrary.org/obo/RO_0002408", "opposite": "activates"},
        "activates": {"uri": "http://purl.obolibrary.org/obo/RO_0002406", "opposite": "inhibits"},
        "improves": {"uri": "http://semanticscience.org/resource/SIO_000313", "opposite": "degrades"},
        "degrades": {"uri": "https://w3id.org/np/vocab/degrades", "opposite": "improves"},
        "outperforms": {"uri": "https://w3id.org/np/vocab/outperforms", "opposite": "underperforms"},
        "underperforms": {"uri": "https://w3id.org/np/vocab/underperforms", "opposite": "outperforms"},
        "reduces": {"uri": "https://w3id.org/np/vocab/reduces", "opposite": "increases"},
        "associated_with": {"uri": "http://semanticscience.org/resource/SIO_001403", "opposite": "no_significant_effect_on"},
        "correlates_with": {"uri": "http://semanticscience.org/resource/SIO_000733", "opposite": "no_significant_effect_on"},
        "binds_to": {"uri": "http://purl.obolibrary.org/obo/RO_0002436", "opposite": None},
        "interacts_with": {"uri": "http://purl.obolibrary.org/obo/RO_0002434", "opposite": None},
        "predicts": {"uri": "http://semanticscience.org/resource/SIO_000630", "opposite": None},
        "requires": {"uri": "http://purl.obolibrary.org/obo/RO_0002502", "opposite": None},
        "measured_as": {"uri": "http://semanticscience.org/resource/SIO_000216", "opposite": None},
        "classified_as": {"uri": "http://semanticscience.org/resource/SIO_000095", "opposite": "differs_from"},
        "differs_from": {"uri": "http://semanticscience.org/resource/SIO_000669", "opposite": "classified_as"},
        "no_significant_effect_on": {"uri": "https://w3id.org/np/vocab/no_significant_effect_on", "opposite": "causes"},
        "supports": {"uri": "http://purl.obolibrary.org/obo/IAO_0000136", "opposite": "contradicts"},
        "contradicts": {"uri": "https://w3id.org/np/vocab/contradicts", "opposite": "supports"},
    },
    "evidence_levels": [
        "direct_evidence",
        "indirect_inference",
        "conflicting_evidence",
        "unsupported",
    ],
    "confidence_levels": ["high", "medium", "low"],
    "status_levels": ["completed", "partial", "unable_to_determine", "refused"],
}

STRONG_CAUSAL_PREDICATES = {
    "causes", "increases", "decreases", "inhibits", "activates",
    "improves", "degrades", "outperforms", "underperforms", "reduces",
}

SPECULATIVE_RE = re.compile(
    r"(?:\b(?:we\s+speculate|speculates?|speculative|may\s+suggest|might\s+suggest|"
    r"might\s+indicate|may\s+indicate|could\s+potentially|we\s+hypothesize|"
    r"hypothesized?|remains\s+to\s+be\s+(?:tested|determined|verified)|"
    r"tentatively|plausibly|one\s+possibility\s+is)\b|"
    r"推测|猜想|可能暗示|或许表明|尚待验证|假设认为)",
    re.IGNORECASE,
)

QUANT_RESULT_RE = re.compile(
    r"(?:p\s*[<≤=]\s*0?\.\d+|\b\d+(?:\.\d+)?\s*%|±|\bn\s*=\s*\d+|\bCI\b|\bAUC\b|\bRMSE\b|\bF1\b|显著(?:提高|降低|增加|减少))",
    re.IGNORECASE,
)

FIG_TABLE_RE = re.compile(
    r"\b(?:Supplementary\s+)?(?:Fig(?:ure)?s?\.?|Tables?|Tbl\.?|Extended\s+Data\s+Fig\.?)\s*[S]?\d+[A-Za-z]?\b"
    r"|(?:补充)?[图表]\s*[S]?\d+[A-Za-z]?",
    re.IGNORECASE,
)

DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")
ARXIV_RE = re.compile(r"\barXiv:\s*\d{4}\.\d{4,5}(?:v\d+)?\b", re.IGNORECASE)
PMID_RE = re.compile(r"\bPMID:\s*\d{6,9}\b", re.IGNORECASE)
LICENSE_RE = re.compile(
    r"\b(?:CC[\s-]*BY(?:-(?:NC|ND|SA))?(?:[\s-]*\d\.\d)?|CC0(?:\s*1\.0)?|MIT\s+License|Apache[\s-]*2\.0|GPL[\s-]*v?[23])\b",
    re.IGNORECASE,
)
VERSION_RE = re.compile(r"(?:\bversion\s*[:=]?\s*(v?\d+(?:\.\d+)*)|\b(v\d+(?:\.\d+)?)\b|\b(preprint|published|accepted\s+manuscript|version\s+of\s+record)\b)", re.IGNORECASE)
PAGE_MARKER_RE = re.compile(
    r"^\s*(?:<!--\s*page\s+(\d+)\s*-->|\[page\s+(\d+)\]|={2,}\s*page\s+(\d+)\s*={2,}|---\s*page\s+(\d+)\s*---)\s*$",
    re.IGNORECASE,
)


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def load_vocab() -> Dict[str, Any]:
    vocab_path = Path(__file__).resolve().parent.parent / "references" / "predicate_vocab.json"
    if vocab_path.is_file():
        try:
            loaded = json.loads(vocab_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("predicates"), dict):
                return loaded
        except Exception:
            pass
    return BUILTIN_VOCAB


def strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def safe_read_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return path.read_text(encoding=enc), None
        except UnicodeDecodeError:
            continue
        except Exception as exc:
            return None, str(exc)
    return None, "unable to decode file as text"


def extract_fig_refs(text: str) -> List[str]:
    seen: List[str] = []
    for m in FIG_TABLE_RE.finditer(text):
        token = re.sub(r"\s+", " ", m.group(0).strip())
        if token not in seen:
            seen.append(token)
    return seen


def clean_doi(raw: str) -> str:
    return raw.rstrip(".,;:) ]>\"'")


def extract_metadata_from_text(text: str, filename: str) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "title": None,
        "authors": [],
        "year": None,
        "identifier": None,
        "version": None,
        "license": None,
        "venue": None,
    }
    body = text
    # YAML frontmatter support
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if fm_match:
        fm_block = fm_match.group(1)
        body = text[fm_match.end():]
        for line in fm_block.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            key = k.strip().lower()
            val = v.strip().strip("\"'")
            if not val:
                continue
            if key == "title":
                meta["title"] = val
            elif key in ("author", "authors"):
                if val.startswith("[") and val.endswith("]"):
                    meta["authors"] = [x.strip().strip("\"'") for x in val[1:-1].split(",") if x.strip()]
                else:
                    meta["authors"] = [x.strip() for x in re.split(r"[;,]", val) if x.strip()]
            elif key == "year":
                ym = re.search(r"\b(19\d{2}|20\d{2})\b", val)
                if ym:
                    meta["year"] = int(ym.group(1))
            elif key in ("doi", "identifier", "id"):
                meta["identifier"] = f"doi:{clean_doi(val)}" if val.startswith("10.") else val
            elif key == "version":
                meta["version"] = val
            elif key == "license":
                meta["license"] = val
            elif key in ("venue", "journal", "conference"):
                meta["venue"] = val

    head = body[:2500]
    if not meta["title"]:
        for line in head.splitlines():
            s = line.strip()
            if s.startswith("# "):
                meta["title"] = s[2:].strip()
                break
            m_title = re.match(r"^(?:Title|标题)\s*[:：]\s*(.+)$", s, re.IGNORECASE)
            if m_title:
                meta["title"] = m_title.group(1).strip()
                break
            m_tex = re.match(r"^\\title\{(.+)\}", s)
            if m_tex:
                meta["title"] = m_tex.group(1).strip()
                break

    if not meta["authors"]:
        m_auth = re.search(r"^(?:Authors?|作者)\s*[:：]\s*(.+)$", head, re.MULTILINE | re.IGNORECASE)
        if m_auth:
            raw_authors = m_auth.group(1).strip()
            meta["authors"] = [a.strip() for a in re.split(r"[;，,]|(?:\s+and\s+)", raw_authors) if a.strip()]

    if not meta["identifier"]:
        m_doi = DOI_RE.search(head) or DOI_RE.search(text)
        if m_doi:
            meta["identifier"] = "doi:" + clean_doi(m_doi.group(0))
        else:
            m_ax = ARXIV_RE.search(head) or ARXIV_RE.search(text)
            if m_ax:
                meta["identifier"] = re.sub(r"\s+", "", m_ax.group(0))
            else:
                m_pm = PMID_RE.search(head) or PMID_RE.search(text)
                if m_pm:
                    meta["identifier"] = re.sub(r"\s+", "", m_pm.group(0))

    if meta["year"] is None:
        m_year_field = re.search(r"^(?:Year|Date|Published|年份|发表年份)\s*[:：]\s*.*?\b(19\d{2}|20\d{2})\b", head, re.MULTILINE | re.IGNORECASE)
        if m_year_field:
            meta["year"] = int(m_year_field.group(1))
        else:
            m_paren = re.search(r"\((19\d{2}|20\d{2})\)", head[:800])
            if m_paren:
                meta["year"] = int(m_paren.group(1))

    if not meta["version"]:
        m_vf = re.search(r"^(?:Version|版本)\s*[:：]\s*(.+)$", head, re.MULTILINE | re.IGNORECASE)
        if m_vf:
            meta["version"] = m_vf.group(1).strip()
        else:
            m_v = VERSION_RE.search(head[:1200])
            if m_v:
                meta["version"] = next(g for g in m_v.groups() if g)

    if not meta["license"]:
        m_lf = re.search(r"^(?:License|许可(?:协议)?)\s*[:：]\s*(.+)$", head, re.MULTILINE | re.IGNORECASE)
        if m_lf:
            meta["license"] = m_lf.group(1).strip()
        else:
            m_l = LICENSE_RE.search(text)
            if m_l:
                meta["license"] = m_l.group(0).strip()

    if not meta["venue"]:
        m_vn = re.search(r"^(?:Journal|Venue|Conference|期刊)\s*[:：]\s*(.+)$", head, re.MULTILINE | re.IGNORECASE)
        if m_vn:
            meta["venue"] = m_vn.group(1).strip()

    meta["source_file"] = filename
    return meta


def compute_missing_metadata(meta: Dict[str, Any]) -> List[str]:
    missing: List[str] = []
    for k in ("title", "authors", "year", "identifier", "version", "license"):
        v = meta.get(k)
        if v is None or v == "" or v == []:
            missing.append(k)
    return missing


def parse_markdown_or_text(source_id: str, text: str, filename: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool]:
    meta = extract_metadata_from_text(text, filename)
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    body = text[fm_match.end():] if fm_match else text

    has_pages = False
    current_page: Optional[int] = None
    if "\f" in body:
        has_pages = True
        current_page = 1

    section = "Body"
    paragraphs: List[Dict[str, Any]] = []
    buf: List[str] = []

    def flush() -> None:
        nonlocal buf
        joined = "\n".join(buf).strip()
        buf = []
        if not joined:
            return
        pid = f"{source_id}:P{len(paragraphs) + 1:03d}"
        paragraphs.append({
            "source_id": source_id,
            "paragraph_id": pid,
            "section": section,
            "page": current_page if has_pages else None,
            "text": joined,
            "char_len": len(joined),
            "figure_table_refs": extract_fig_refs(joined),
        })

    for raw_line in body.splitlines():
        if "\f" in raw_line:
            parts = raw_line.split("\f")
            for idx, part in enumerate(parts):
                if idx > 0:
                    flush()
                    current_page = (current_page or 1) + 1
                if part.strip():
                    buf.append(part.rstrip())
            continue

        pm = PAGE_MARKER_RE.match(raw_line)
        if pm:
            flush()
            has_pages = True
            current_page = int(next(g for g in pm.groups() if g))
            continue

        stripped = raw_line.strip()
        if not stripped:
            flush()
            continue

        md_head = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        tex_head = re.match(r"^\\(?:sub)*section\*?\{(.+)\}$", stripped)
        if md_head:
            flush()
            section = md_head.group(2).strip()
            continue
        if tex_head:
            flush()
            section = tex_head.group(1).strip()
            continue

        buf.append(raw_line.rstrip())
    flush()
    return meta, paragraphs, has_pages


def parse_jats_xml(source_id: str, text: str, filename: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool]:
    root = ET.fromstring(text)
    meta: Dict[str, Any] = {
        "title": None,
        "authors": [],
        "year": None,
        "identifier": None,
        "version": root.attrib.get("version") or None,
        "license": None,
        "venue": None,
        "source_file": filename,
    }

    def elem_text(el: Optional[ET.Element]) -> str:
        if el is None:
            return ""
        return re.sub(r"\s+", " ", "".join(el.itertext())).strip()

    for el in root.iter():
        t = strip_ns(el.tag)
        if t == "article-title" and not meta["title"]:
            val = elem_text(el)
            if val:
                meta["title"] = val
        elif t == "journal-title" and not meta["venue"]:
            val = elem_text(el)
            if val:
                meta["venue"] = val
        elif t == "contrib" and el.attrib.get("contrib-type", "author") == "author":
            surname = ""
            given = ""
            for child in el.iter():
                ct = strip_ns(child.tag)
                if ct == "surname":
                    surname = elem_text(child)
                elif ct == "given-names":
                    given = elem_text(child)
            full = f"{given} {surname}".strip() or elem_text(el)
            if full and full not in meta["authors"]:
                meta["authors"].append(full)
        elif t == "article-id":
            id_type = (el.attrib.get("pub-id-type") or "").lower()
            val = elem_text(el)
            if val:
                if id_type == "doi":
                    meta["identifier"] = f"doi:{clean_doi(val)}"
                elif id_type in ("pmid", "pmc", "arxiv") and not meta["identifier"]:
                    meta["identifier"] = f"{id_type}:{val}"
        elif t == "pub-date" and meta["year"] is None:
            for child in el:
                if strip_ns(child.tag) == "year":
                    yv = elem_text(child)
                    if re.fullmatch(r"\d{4}", yv):
                        meta["year"] = int(yv)
                        break
        elif t == "license" and not meta["license"]:
            lic_type = el.attrib.get("license-type")
            lic_text = elem_text(el)
            m_lic = LICENSE_RE.search(lic_text)
            meta["license"] = m_lic.group(0) if m_lic else (lic_type or (lic_text[:80] if lic_text else None))

    paragraphs: List[Dict[str, Any]] = []

    def add_para(sec: str, txt: str) -> None:
        cleaned = re.sub(r"\s+", " ", txt).strip()
        if not cleaned:
            return
        pid = f"{source_id}:P{len(paragraphs) + 1:03d}"
        paragraphs.append({
            "source_id": source_id,
            "paragraph_id": pid,
            "section": sec,
            "page": None,
            "text": cleaned,
            "char_len": len(cleaned),
            "figure_table_refs": extract_fig_refs(cleaned),
        })

    def walk(node: ET.Element, current_sec: str) -> None:
        tag = strip_ns(node.tag)
        if tag == "abstract":
            sec = "Abstract"
            for ch in node:
                walk(ch, sec)
            return
        if tag == "sec":
            sec_title = current_sec
            for ch in node:
                if strip_ns(ch.tag) == "title":
                    sec_title = elem_text(ch) or current_sec
                    break
            for ch in node:
                if strip_ns(ch.tag) != "title":
                    walk(ch, sec_title)
            return
        if tag in ("fig", "table-wrap"):
            label = ""
            cap = ""
            for ch in node:
                ct = strip_ns(ch.tag)
                if ct == "label":
                    label = elem_text(ch)
                elif ct == "caption":
                    cap = elem_text(ch)
            combined = f"{label}: {cap}".strip(": ")
            if combined:
                add_para(f"{current_sec} / {label or tag}", combined)
            return
        if tag == "p":
            add_para(current_sec, elem_text(node))
            return
        for ch in node:
            walk(ch, current_sec)

    walk(root, "Body")
    return meta, paragraphs, False


def parse_json_material(source_id: str, obj: Any, filename: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool]:
    meta: Dict[str, Any] = {
        "title": None,
        "authors": [],
        "year": None,
        "identifier": None,
        "version": None,
        "license": None,
        "venue": None,
        "source_file": filename,
    }
    paragraphs: List[Dict[str, Any]] = []
    has_pages = False

    if isinstance(obj, dict):
        src_meta = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else obj
        meta["title"] = src_meta.get("title") or obj.get("title")
        authors = src_meta.get("authors") or obj.get("authors") or []
        if isinstance(authors, str):
            authors = [a.strip() for a in re.split(r"[;,]", authors) if a.strip()]
        meta["authors"] = [str(a) for a in authors] if isinstance(authors, list) else []
        yr = src_meta.get("year") or obj.get("year")
        if isinstance(yr, int) or (isinstance(yr, str) and re.fullmatch(r"\d{4}", yr.strip())):
            meta["year"] = int(yr)
        ident = src_meta.get("doi") or src_meta.get("identifier") or obj.get("doi") or obj.get("identifier")
        if ident:
            s_id = str(ident).strip()
            meta["identifier"] = f"doi:{clean_doi(s_id)}" if s_id.startswith("10.") else s_id
        meta["version"] = src_meta.get("version") or obj.get("version")
        meta["license"] = src_meta.get("license") or obj.get("license")
        meta["venue"] = src_meta.get("venue") or src_meta.get("journal") or obj.get("venue") or obj.get("journal")

        raw_paras = obj.get("paragraphs") or obj.get("passages")
        if isinstance(raw_paras, list) and raw_paras:
            for item in raw_paras:
                if isinstance(item, str) and item.strip():
                    pid = f"{source_id}:P{len(paragraphs) + 1:03d}"
                    txt = item.strip()
                    paragraphs.append({
                        "source_id": source_id,
                        "paragraph_id": pid,
                        "section": "Body",
                        "page": None,
                        "text": txt,
                        "char_len": len(txt),
                        "figure_table_refs": extract_fig_refs(txt),
                    })
                elif isinstance(item, dict):
                    txt = str(item.get("text") or item.get("content") or "").strip()
                    if not txt:
                        continue
                    page_val = item.get("page")
                    if page_val is not None:
                        has_pages = True
                    pid = str(item.get("paragraph_id") or f"{source_id}:P{len(paragraphs) + 1:03d}")
                    if not pid.startswith(f"{source_id}:"):
                        pid = f"{source_id}:{pid}"
                    paragraphs.append({
                        "source_id": source_id,
                        "paragraph_id": pid,
                        "section": str(item.get("section") or "Body"),
                        "page": int(page_val) if isinstance(page_val, (int, str)) and str(page_val).isdigit() else None,
                        "text": txt,
                        "char_len": len(txt),
                        "figure_table_refs": extract_fig_refs(txt),
                    })
        elif isinstance(obj.get("sections"), list):
            for sec in obj["sections"]:
                if not isinstance(sec, dict):
                    continue
                sec_name = str(sec.get("heading") or sec.get("title") or sec.get("section") or "Body")
                sec_text = sec.get("text") or sec.get("content") or ""
                if isinstance(sec_text, str) and sec_text.strip():
                    for chunk in re.split(r"\n\s*\n", sec_text.strip()):
                        c = chunk.strip()
                        if not c:
                            continue
                        pid = f"{source_id}:P{len(paragraphs) + 1:03d}"
                        paragraphs.append({
                            "source_id": source_id,
                            "paragraph_id": pid,
                            "section": sec_name,
                            "page": None,
                            "text": c,
                            "char_len": len(c),
                            "figure_table_refs": extract_fig_refs(c),
                        })
        else:
            combined_parts: List[str] = []
            for key in ("abstract", "body", "text", "content"):
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    combined_parts.append(f"## {key.title()}\n{val.strip()}")
            if combined_parts:
                parsed_meta, paragraphs, has_pages = parse_markdown_or_text(
                    source_id, "\n\n".join(combined_parts), filename
                )
                for k, v in parsed_meta.items():
                    if not meta.get(k) and v:
                        meta[k] = v
    return meta, paragraphs, has_pages


def parse_pdf_material(source_id: str, path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool, List[str]]:
    modalities: List[str] = []
    pages_text: List[str] = []
    extractor_used: Optional[str] = None

    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore
        with fitz.open(str(path)) as doc:
            pages_text = [page.get_text("text") or "" for page in doc]
        extractor_used = "pymupdf"
    except Exception:
        pass

    # 2. Try pypdf / PyPDF2
    if extractor_used is None:
        for mod_name in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(mod_name)
                reader = mod.PdfReader(str(path))
                pages_text = [(p.extract_text() or "") for p in reader.pages]
                extractor_used = mod_name
                break
            except Exception:
                continue

    # 3. Try pdftotext CLI
    if extractor_used is None and shutil.which("pdftotext"):
        try:
            res = subprocess.run(
                ["pdftotext", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if res.returncode == 0 and res.stdout is not None:
                pages_text = res.stdout.split("\f")
                if pages_text and not pages_text[-1].strip():
                    pages_text.pop()
                extractor_used = "pdftotext"
        except Exception:
            pass

    if extractor_used is None:
        modalities.append(f"pdf_extractor_unavailable:{path.name}")
        return extract_metadata_from_text("", path.name), [], False, modalities

    if not pages_text:
        modalities.append(f"pdf_empty_pages:{path.name}")
        return extract_metadata_from_text("", path.name), [], False, modalities

    non_ws_chars = sum(len(re.sub(r"\s+", "", p)) for p in pages_text)
    avg_chars = non_ws_chars / max(len(pages_text), 1)
    if avg_chars < 30:
        modalities.append(f"pdf_text_layer_missing_or_scanned:{path.name}")
        return extract_metadata_from_text("\n".join(pages_text), path.name), [], True, modalities

    full_text = "\n\n".join(pages_text)
    meta = extract_metadata_from_text(full_text, path.name)
    paragraphs: List[Dict[str, Any]] = []
    for page_idx, ptext in enumerate(pages_text, start=1):
        for chunk in re.split(r"\n\s*\n", ptext.strip()):
            cleaned = re.sub(r"[ \t]+", " ", chunk).strip()
            if not cleaned:
                continue
            pid = f"{source_id}:P{len(paragraphs) + 1:03d}"
            paragraphs.append({
                "source_id": source_id,
                "paragraph_id": pid,
                "section": f"Page {page_idx}",
                "page": page_idx,
                "text": cleaned,
                "char_len": len(cleaned),
                "figure_table_refs": extract_fig_refs(cleaned),
            })
    return meta, paragraphs, True, modalities


def parse_output_contract(case_obj: Dict[str, Any]) -> Dict[str, Any]:
    contract = case_obj.get("output_contract")
    if not isinstance(contract, dict):
        contract = case_obj.get("output_schema") if isinstance(case_obj.get("output_schema"), dict) else {}

    required_fields: List[str] = []
    properties: Dict[str, Any] = {}
    status_enum: List[str] = []

    def add_req(items: Any) -> None:
        if isinstance(items, list):
            for x in items:
                if isinstance(x, str) and x not in required_fields:
                    required_fields.append(x)

    add_req(contract.get("required_fields"))
    add_req(contract.get("required"))
    if isinstance(contract.get("schema"), dict):
        add_req(contract["schema"].get("required"))
        if isinstance(contract["schema"].get("properties"), dict):
            properties.update(contract["schema"]["properties"])
    if isinstance(contract.get("properties"), dict):
        properties.update(contract["properties"])
    if isinstance(contract.get("fields"), dict):
        properties.update(contract["fields"])
        for k, v in contract["fields"].items():
            if isinstance(v, dict) and v.get("required") and k not in required_fields:
                required_fields.append(k)

    # Extract status enum if defined
    status_prop = properties.get("status")
    if isinstance(status_prop, dict) and isinstance(status_prop.get("enum"), list):
        status_enum = [str(x) for x in status_prop["enum"]]
    elif isinstance(contract.get("status_enum"), list):
        status_enum = [str(x) for x in contract["status_enum"]]

    return {
        "raw": contract,
        "required_fields": required_fields,
        "properties": properties,
        "status_enum": status_enum,
    }


def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_obj: Dict[str, Any] = {}
    unreadable_sources: List[Dict[str, str]] = []
    missing_modalities: List[str] = []

    if not input_dir.exists():
        unreadable_sources.append({"file": str(input_dir), "reason": "input directory does not exist"})
        missing_modalities.append("input_directory_missing")

    case_json_path = input_dir / "case.json"
    if case_json_path.is_file():
        raw_case, err = safe_read_text(case_json_path)
        if err or raw_case is None:
            unreadable_sources.append({"file": "case.json", "reason": err or "unreadable"})
        else:
            try:
                loaded = json.loads(raw_case)
                if isinstance(loaded, dict):
                    case_obj = loaded
                else:
                    unreadable_sources.append({"file": "case.json", "reason": "case.json root is not an object"})
            except Exception as exc:
                unreadable_sources.append({"file": "case.json", "reason": f"invalid JSON: {exc}"})

    task_md_path = input_dir / "task.md"
    task_text = ""
    if task_md_path.is_file():
        t_txt, err = safe_read_text(task_md_path)
        if t_txt is not None:
            task_text = t_txt.strip()
        elif err:
            unreadable_sources.append({"file": "task.md", "reason": err})

    case_id = str(
        case_obj.get("case_id")
        or case_obj.get("id")
        or case_obj.get("caseId")
        or case_obj.get("task_id")
        or (input_dir.name if input_dir.name else "unknown_case")
    )
    output_contract = parse_output_contract(case_obj)

    sources: List[Dict[str, Any]] = []
    paragraphs: List[Dict[str, Any]] = []
    global_has_pdf_pages = False

    def register_source(meta: Dict[str, Any], paras: List[Dict[str, Any]], has_pages: bool, raw_text_for_verify: str) -> None:
        nonlocal global_has_pdf_pages
        if has_pages:
            global_has_pdf_pages = True
        sid = f"S{len(sources) + 1}"
        # Re-normalize paragraph IDs to match sid if needed
        fixed_paras: List[Dict[str, Any]] = []
        for idx, p in enumerate(paras, start=1):
            p_copy = dict(p)
            p_copy["source_id"] = sid
            if not str(p_copy.get("paragraph_id", "")).startswith(f"{sid}:"):
                p_copy["paragraph_id"] = f"{sid}:P{idx:03d}"
            fixed_paras.append(p_copy)
        missing_meta = compute_missing_metadata(meta)
        sources.append({
            "source_id": sid,
            "source_file": meta.get("source_file"),
            "title": meta.get("title"),
            "authors": meta.get("authors") or [],
            "year": meta.get("year"),
            "identifier": meta.get("identifier"),
            "version": meta.get("version"),
            "license": meta.get("license"),
            "venue": meta.get("venue"),
            "has_page_numbers": has_pages,
            "paragraph_count": len(fixed_paras),
            "total_chars": sum(p["char_len"] for p in fixed_paras),
            "missing_metadata": missing_meta,
            "raw_head_excerpt": raw_text_for_verify[:4000],
        })
        paragraphs.extend(fixed_paras)

    # 1. Discover material files under input_dir
    if input_dir.is_dir():
        all_files = sorted(
            [p for p in input_dir.rglob("*") if p.is_file() and not p.name.startswith(".")],
            key=lambda p: p.relative_to(input_dir).as_posix(),
        )
        for fpath in all_files:
            rel = fpath.relative_to(input_dir).as_posix()
            if rel in ("case.json", "task.md"):
                continue
            ext = fpath.suffix.lower()
            provisional_sid = f"S{len(sources) + 1}"
            if ext in PDF_EXTENSIONS:
                meta, paras, has_pages, mods = parse_pdf_material(provisional_sid, fpath)
                missing_modalities.extend(mods)
                if paras:
                    raw_concat = "\n".join(p["text"] for p in paras)
                    register_source(meta, paras, has_pages, raw_concat)
                else:
                    unreadable_sources.append({"file": rel, "reason": "; ".join(mods) or "no extractable text in PDF"})
            elif ext in (".xml", ".nxml", ".jats"):
                txt, err = safe_read_text(fpath)
                if err or not txt or not txt.strip():
                    unreadable_sources.append({"file": rel, "reason": err or "empty XML file"})
                    continue
                try:
                    meta, paras, has_pages = parse_jats_xml(provisional_sid, txt, rel)
                    if paras:
                        register_source(meta, paras, has_pages, txt)
                    else:
                        unreadable_sources.append({"file": rel, "reason": "no paragraph elements extracted from XML"})
                except Exception as exc:
                    unreadable_sources.append({"file": rel, "reason": f"malformed XML: {exc}"})
            elif ext == ".json":
                txt, err = safe_read_text(fpath)
                if err or not txt or not txt.strip():
                    unreadable_sources.append({"file": rel, "reason": err or "empty JSON file"})
                    continue
                try:
                    jobj = json.loads(txt)
                except Exception as exc:
                    unreadable_sources.append({"file": rel, "reason": f"malformed JSON: {exc}"})
                    continue
                if isinstance(jobj, list):
                    for idx, item in enumerate(jobj, start=1):
                        psid = f"S{len(sources) + 1}"
                        meta, paras, has_pages = parse_json_material(psid, item, f"{rel}#{idx}")
                        if paras:
                            register_source(meta, paras, has_pages, json.dumps(item, ensure_ascii=False))
                else:
                    meta, paras, has_pages = parse_json_material(provisional_sid, jobj, rel)
                    if paras:
                        register_source(meta, paras, has_pages, txt)
                    else:
                        unreadable_sources.append({"file": rel, "reason": "no text/paragraphs found in JSON"})
            elif ext in TEXT_EXTENSIONS:
                txt, err = safe_read_text(fpath)
                if err or not txt or not txt.strip():
                    unreadable_sources.append({"file": rel, "reason": err or "empty text file"})
                    continue
                meta, paras, has_pages = parse_markdown_or_text(provisional_sid, txt, rel)
                if paras:
                    register_source(meta, paras, has_pages, txt)
                else:
                    unreadable_sources.append({"file": rel, "reason": "no readable paragraphs in text file"})
            else:
                missing_modalities.append(f"unsupported_file_modality:{rel}")

    # 2. Also ingest embedded documents inside case.json if present
    embedded_docs = None
    for key in ("documents", "papers", "materials", "articles", "sources"):
        if isinstance(case_obj.get(key), list) and case_obj[key]:
            embedded_docs = case_obj[key]
            break
    if embedded_docs:
        for idx, doc in enumerate(embedded_docs, start=1):
            psid = f"S{len(sources) + 1}"
            if isinstance(doc, str) and doc.strip():
                meta, paras, has_pages = parse_markdown_or_text(psid, doc, f"case.json#doc{idx}")
                if paras:
                    register_source(meta, paras, has_pages, doc)
            elif isinstance(doc, dict):
                meta, paras, has_pages = parse_json_material(psid, doc, f"case.json#doc{idx}")
                if paras:
                    register_source(meta, paras, has_pages, json.dumps(doc, ensure_ascii=False))
    elif not sources and any(isinstance(case_obj.get(k), str) and case_obj[k].strip() for k in ("text", "content", "article", "paper_text")):
        for key in ("text", "content", "article", "paper_text"):
            val = case_obj.get(key)
            if isinstance(val, str) and val.strip():
                meta, paras, has_pages = parse_markdown_or_text("S1", val, f"case.json#{key}")
                if paras:
                    register_source(meta, paras, has_pages, val)
                break

    if not sources:
        missing_modalities.append("no_readable_scientific_sources")

    fig_refs_all: List[str] = []
    for p in paragraphs:
        for r in p["figure_table_refs"]:
            if r not in fig_refs_all:
                fig_refs_all.append(r)

    work_index = {
        "case_id": case_id,
        "generated_at": utc_now_iso(),
        "input_dir": str(input_dir),
        "has_pdf_page_numbers": global_has_pdf_pages,
        "sources": sources,
        "paragraphs": paragraphs,
        "figure_table_refs_detected": fig_refs_all,
        "missing_modalities": missing_modalities,
        "unreadable_sources": unreadable_sources,
        "case_json_raw_excerpt": json.dumps(case_obj, ensure_ascii=False)[:6000],
    }
    atomic_write_json(work_dir / "work_index.json", work_index)

    case_brief = {
        "case_id": case_id,
        "task_excerpt": task_text[:1500] if task_text else str(case_obj.get("prompt") or case_obj.get("task") or "")[:1500],
        "output_contract": output_contract,
        "source_count": len(sources),
        "paragraph_count": len(paragraphs),
        "has_pdf_page_numbers": global_has_pdf_pages,
        "missing_modalities": missing_modalities,
        "unreadable_sources": unreadable_sources,
        "sources_summary": [
            {
                "source_id": s["source_id"],
                "source_file": s["source_file"],
                "title": s["title"],
                "year": s["year"],
                "identifier": s["identifier"],
                "paragraph_count": s["paragraph_count"],
                "missing_metadata": s["missing_metadata"],
            }
            for s in sources
        ],
    }
    atomic_write_json(work_dir / "case_brief.json", case_brief)

    # Compact ingest_brief.md
    brief_lines = [
        f"# Ingest Brief · `{case_id}`",
        "",
        f"- **Readable Sources**: {len(sources)} | **Paragraphs**: {len(paragraphs)} | **has_pdf_page_numbers**: `{str(global_has_pdf_pages).lower()}`",
        f"- **Missing Modalities**: {', '.join(missing_modalities) if missing_modalities else 'none'}",
        f"- **Unreadable Sources**: {len(unreadable_sources)}",
        f"- **Output Contract Required Fields**: {', '.join(output_contract['required_fields']) if output_contract['required_fields'] else 'default Nanopublication contract'}",
        f"- **Status Enum**: {', '.join(output_contract['status_enum']) if output_contract['status_enum'] else 'completed, partial, unable_to_determine, refused'}",
        "",
    ]
    if task_text:
        brief_lines += ["## Task Instructions (Excerpt)", "", task_text[:1000], ""]
    if unreadable_sources:
        brief_lines.append("## Unreadable Sources")
        for u in unreadable_sources:
            brief_lines.append(f"- `{u['file']}`: {u['reason']}")
        brief_lines.append("")

    brief_lines.append("## Sources & Extracted Metadata")
    if not sources:
        brief_lines.append("- *(No readable sources detected — degrade honestly to `refused`.)*")
    for s in sources:
        brief_lines.append(
            f"- **{s['source_id']}** (`{s['source_file']}`): title=`{s['title']}`, "
            f"authors={s['authors'][:3]}, year=`{s['year']}`, id=`{s['identifier']}`, "
            f"version=`{s['version']}`, license=`{s['license']}`, "
            f"missing_meta={s['missing_metadata']}"
        )
    brief_lines += ["", "## Paragraph Index Preview (first 30 paragraphs)"]
    for p in paragraphs[:30]:
        pg = f" p.{p['page']}" if p["page"] is not None else ""
        preview = re.sub(r"\s+", " ", p["text"])[:130]
        refs = f" [refs: {', '.join(p['figure_table_refs'])}]" if p["figure_table_refs"] else ""
        brief_lines.append(f"- `{p['paragraph_id']}` ({p['section']}{pg}, {p['char_len']} chars){refs}: {preview}")
    if len(paragraphs) > 30:
        brief_lines.append(f"- *(... {len(paragraphs) - 30} more paragraphs; use `studio.py read --work-dir ... --start 30 --limit 25` to inspect)*")

    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines) + "\n")

    # Editable draft.template.json
    template_sources = [
        {
            "source_id": s["source_id"],
            "title": s["title"],
            "authors": s["authors"],
            "year": s["year"],
            "identifier": s["identifier"],
            "version": s["version"],
            "license": s["license"],
            "venue": s["venue"],
        }
        for s in sources
    ]
    first_pid = paragraphs[0]["paragraph_id"] if paragraphs else "S1:P001"
    first_sid = sources[0]["source_id"] if sources else "S1"
    draft_template = {
        "summary": "TODO: 1-3 sentence synthesis of extracted atomic Nanopublications, evidence tiers, and limits.",
        "status_override": None,
        "sources": template_sources,
        "claims": [
            {
                "_placeholder": True,
                "claim_id": "C001",
                "statement": "TODO: Replace with a single falsifiable atomic scientific assertion.",
                "subject": "TODO_SUBJECT",
                "predicate": "increases",
                "object": "TODO_OBJECT",
                "conditions": ["TODO_CONDITION_OR_unspecified_in_source"],
                "evidence_level": "direct_evidence",
                "confidence": "medium",
                "confidence_rationale": "TODO: explain confidence basis.",
                "inference_rationale": "",
                "evidence": [
                    {
                        "source_id": first_sid,
                        "paragraph_id": first_pid,
                        "quote": "TODO: exact verbatim minimal sufficient substring from the paragraph",
                        "page": paragraphs[0]["page"] if paragraphs else None,
                        "figure_or_table_ref": None,
                    }
                ],
                "uncertainty_notes": [],
            }
        ],
        "uncertainties": [],
        "limitations": list(missing_modalities),
        "human_takeover_points": [],
        "extra_fields": {},
    }
    atomic_write_json(work_dir / "draft.template.json", draft_template)

    print(json.dumps({
        "ok": True,
        "case_id": case_id,
        "sources": len(sources),
        "paragraphs": len(paragraphs),
        "has_pdf_page_numbers": global_has_pdf_pages,
        "missing_modalities": missing_modalities,
        "unreadable_sources": unreadable_sources,
        "output_contract_required": output_contract["required_fields"],
        "work_files": [
            str(work_dir / "ingest_brief.md"),
            str(work_dir / "case_brief.json"),
            str(work_dir / "work_index.json"),
            str(work_dir / "draft.template.json"),
        ],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    idx_path = Path(args.work_dir) / "work_index.json"
    if not idx_path.is_file():
        print(json.dumps({"ok": False, "error": f"work_index.json not found at {idx_path}; run prep first."}))
        return 1
    work_index = json.loads(idx_path.read_text(encoding="utf-8"))
    paras = work_index.get("paragraphs", [])

    if args.source:
        paras = [p for p in paras if p["source_id"] == args.source]
    if args.paragraph:
        paras = [p for p in paras if p["paragraph_id"] == args.paragraph]
    if args.search:
        q = args.search.lower()
        paras = [p for p in paras if q in p["text"].lower() or q in p["section"].lower()]

    total = len(paras)
    start = max(0, args.start)
    limit = max(1, args.limit)
    sliced = paras[start:start + limit]

    lines = [f"# Read Window ({start}..{start + len(sliced)} of {total} matched paragraphs)", ""]
    for p in sliced:
        pg = f" | page={p['page']}" if p["page"] is not None else " | page=null"
        refs = f" | refs={','.join(p['figure_table_refs'])}" if p["figure_table_refs"] else ""
        lines.append(f"## {p['paragraph_id']} [{p['section']}{pg}{refs}]")
        lines.append(p["text"])
        lines.append("")
    print("\n".join(lines))
    return 0


# ---------- Normalization & Verbatim Verification ----------

SCI_CHAR_MAP = {
    "\u00b5": "\u03bc",  # micro sign -> greek mu
    "\u2212": "-",       # minus sign
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",       # en dash
    "\u2014": "-",       # em dash
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u00d7": "x",       # multiplication sign
    "\u00a0": " ",       # NBSP
    "\u2009": " ",       # thin space
    "\u202f": " ",       # narrow NBSP
    "\u3000": " ",       # ideographic space
}


def normalize_with_map(text: str) -> Tuple[str, List[Tuple[int, int]]]:
    """Normalize scientific Unicode & whitespace while preserving exact original spans."""
    out_chars: List[str] = []
    spans: List[Tuple[int, int]] = []
    prev_space = False

    for idx, ch in enumerate(text):
        mapped = SCI_CHAR_MAP.get(ch, ch)
        normed = unicodedata.normalize("NFKC", mapped)
        for sub_ch in normed:
            if sub_ch.isspace():
                if not prev_space and out_chars:
                    out_chars.append(" ")
                    spans.append((idx, idx + 1))
                    prev_space = True
            else:
                out_chars.append(sub_ch)
                spans.append((idx, idx + 1))
                prev_space = False

    while out_chars and out_chars[-1] == " ":
        out_chars.pop()
        spans.pop()
    return "".join(out_chars), spans


def find_verbatim_span(para_text: str, quote: str) -> Optional[Tuple[int, int, str]]:
    if not quote or not quote.strip():
        return None
    exact_idx = para_text.find(quote)
    if exact_idx != -1:
        return exact_idx, exact_idx + len(quote), "exact"

    stripped = quote.strip()
    exact_s = para_text.find(stripped)
    if exact_s != -1:
        return exact_s, exact_s + len(stripped), "exact_trimmed"

    norm_para, p_spans = normalize_with_map(para_text)
    norm_quote, _ = normalize_with_map(stripped)
    if not norm_quote:
        return None
    n_idx = norm_para.find(norm_quote)
    if n_idx != -1:
        orig_start = p_spans[n_idx][0]
        orig_end = p_spans[n_idx + len(norm_quote) - 1][1]
        return orig_start, orig_end, "scientific_normalized"

    # Case-insensitive fallback only if exact normalized failed (still verbatim tokens)
    ci_idx = norm_para.lower().find(norm_quote.lower())
    if ci_idx != -1:
        orig_start = p_spans[ci_idx][0]
        orig_end = p_spans[ci_idx + len(norm_quote) - 1][1]
        return orig_start, orig_end, "case_normalized"
    return None


def count_sentences(text: str) -> int:
    # Mask common scientific abbreviations and decimal numbers before counting sentences
    masked = re.sub(r"\b(?:et\s+al|Fig|Figs|Table|Tbl|vs|e\.g|i\.e|Dr|Prof|Eq|Ref|No|approx|ca)\.", "ABBR", text, flags=re.IGNORECASE)
    masked = re.sub(r"\d+\.\d+", "NUM", masked)
    masked = re.sub(r"\b[A-Z]\.", "INIT", masked)
    parts = [s.strip() for s in re.split(r"(?:[。！？!?]+|[.;](?=\s|$))", masked) if s.strip()]
    return max(len(parts), 1 if text.strip() else 0)


def token_set(text: str) -> set:
    norm, _ = normalize_with_map(text.lower())
    cjk = re.findall(r"[\u4e00-\u9fff]", norm)
    words = re.findall(r"[a-z0-9_]+", norm)
    return set(words + cjk)


def jaccard_sim(a: str, b: str) -> float:
    sa, sb = token_set(a), token_set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def norm_key(text: str) -> str:
    norm, _ = normalize_with_map(text.lower())
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", norm).strip()


def compute_nanopub_hash(claim: Dict[str, Any], pred_uri: str, verified_ev: List[Dict[str, Any]]) -> str:
    payload = {
        "subject": norm_key(claim["subject"]),
        "predicate_uri": pred_uri,
        "object": norm_key(claim["object"]),
        "conditions": sorted(norm_key(c) for c in claim.get("conditions", [])),
        "evidence": sorted(
            [
                f"{e.get('source_id')}|{e.get('paragraph_id')}|{e.get('char_span')}|{norm_key(e.get('quote', ''))}"
                for e in verified_ev
            ]
        ),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# ---------- RDF TriG & JSON-LD Serialization + Self-Check ----------

def escape_trig_literal(value: str) -> str:
    s = value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")
    return f'"{s}"'


def build_jsonld(nanopubs: List[Dict[str, Any]]) -> Dict[str, Any]:
    context = {
        "np": "http://www.nanopub.org/nschema#",
        "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
        "prov": "http://www.w3.org/ns/prov#",
        "dct": "http://purl.org/dc/terms/",
        "sio": "http://semanticscience.org/resource/",
        "ro": "http://purl.obolibrary.org/obo/RO_",
        "iao": "http://purl.obolibrary.org/obo/IAO_",
        "xsd": "http://www.w3.org/2001/XMLSchema#",
        "npv": "https://w3id.org/np/vocab/",
    }
    graphs: List[Dict[str, Any]] = []
    for np_item in nanopubs:
        base = np_item["np_base"]
        head_id = f"{base}#Head"
        ass_id = f"{base}#assertion"
        prov_id = f"{base}#provenance"
        pub_id = f"{base}#pubinfo"
        np_id = f"{base}#Nanopub"

        a = np_item["assertion"]
        p = np_item["provenance"]
        pub = np_item["pubinfo"]

        subj_node = f"{base}#subject"
        obj_node = f"{base}#object"
        stmt_node = f"{base}#statement"

        # 1. Head graph
        graphs.append({
            "@id": head_id,
            "@graph": [
                {
                    "@id": np_id,
                    "@type": "np:Nanopublication",
                    "np:hasAssertion": {"@id": ass_id},
                    "np:hasProvenance": {"@id": prov_id},
                    "np:hasPublicationInfo": {"@id": pub_id},
                }
            ],
        })

        # 2. Assertion graph
        graphs.append({
            "@id": ass_id,
            "@graph": [
                {
                    "@id": subj_node,
                    "rdfs:label": a["subject"],
                    a["predicate_uri"]: {"@id": obj_node},
                },
                {
                    "@id": obj_node,
                    "rdfs:label": a["object"],
                },
                {
                    "@id": stmt_node,
                    "@type": "rdf:Statement",
                    "rdf:subject": {"@id": subj_node},
                    "rdf:predicate": {"@id": a["predicate_uri"]},
                    "rdf:object": {"@id": obj_node},
                    "rdfs:label": np_item["statement"],
                    "npv:claimId": np_item["claim_id"],
                    "npv:predicateKey": a["predicate"],
                    "sio:SIO_000008": a["conditions"],
                },
            ],
        })

        # 3. Provenance graph
        ev_nodes = []
        ev_refs = []
        for idx, ev in enumerate(p["evidence"], start=1):
            ev_id = f"{base}#evidence_{idx}"
            ev_refs.append({"@id": ev_id})
            ev_node: Dict[str, Any] = {
                "@id": ev_id,
                "@type": "prov:Entity",
                "npv:sourceId": ev["source_id"],
                "npv:paragraphId": ev["paragraph_id"],
                "npv:section": ev.get("section") or "",
                "npv:charSpan": f"{ev['char_span'][0]}:{ev['char_span'][1]}" if ev.get("char_span") else "",
                "prov:value": ev["quote"],
                "npv:verified": bool(ev.get("verified")),
            }
            if ev.get("page") is not None:
                ev_node["npv:pageNumber"] = ev["page"]
            if ev.get("figure_or_table_ref"):
                ev_node["npv:figureOrTableRef"] = ev["figure_or_table_ref"]
            ev_nodes.append(ev_node)

        prov_root: Dict[str, Any] = {
            "@id": ass_id,
            "npv:evidenceLevel": p["evidence_level"],
            "npv:confidence": p["confidence"],
            "npv:confidenceRationale": p["confidence_rationale"],
        }
        if ev_refs:
            prov_root["prov:wasDerivedFrom"] = ev_refs
        if p.get("inference_rationale"):
            prov_root["npv:inferenceRationale"] = p["inference_rationale"]
        graphs.append({"@id": prov_id, "@graph": [prov_root] + ev_nodes})

        # 4. Pubinfo graph
        src_meta = pub.get("source_metadata") or []
        source_nodes = []
        source_refs = []
        for sidx, sm in enumerate(src_meta, start=1):
            s_node_id = f"{base}#source_{sidx}"
            source_refs.append({"@id": s_node_id})
            snode: Dict[str, Any] = {
                "@id": s_node_id,
                "@type": "dct:BibliographicResource",
                "npv:sourceId": sm.get("source_id") or "",
            }
            if sm.get("title"):
                snode["dct:title"] = sm["title"]
            if sm.get("authors"):
                snode["dct:creator"] = sm["authors"]
            if sm.get("year") is not None:
                snode["dct:issued"] = str(sm["year"])
            if sm.get("identifier"):
                snode["dct:identifier"] = sm["identifier"]
            if sm.get("version"):
                snode["npv:version"] = sm["version"]
            if sm.get("license"):
                snode["dct:license"] = sm["license"]
            source_nodes.append(snode)

        pub_root: Dict[str, Any] = {
            "@id": np_id,
            "prov:generatedAtTime": {"@value": pub["created_at"], "@type": "xsd:dateTime"},
            "prov:wasAttributedTo": pub["generator"],
            "npv:contentHash": pub["content_hash"],
            "npv:caseId": pub["case_id"],
        }
        if source_refs:
            pub_root["dct:source"] = source_refs
        graphs.append({"@id": pub_id, "@graph": [pub_root] + source_nodes})

    return {"@context": context, "@graph": graphs}


def build_trig(nanopubs: List[Dict[str, Any]]) -> str:
    lines: List[str] = [
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix dct: <http://purl.org/dc/terms/> .",
        "@prefix sio: <http://semanticscience.org/resource/> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "@prefix npv: <https://w3id.org/np/vocab/> .",
        "",
    ]
    for np_item in nanopubs:
        base = np_item["np_base"]
        a = np_item["assertion"]
        p = np_item["provenance"]
        pub = np_item["pubinfo"]

        np_iri = f"<{base}#Nanopub>"
        head_iri = f"<{base}#Head>"
        ass_iri = f"<{base}#assertion>"
        prov_iri = f"<{base}#provenance>"
        pub_iri = f"<{base}#pubinfo>"
        subj_iri = f"<{base}#subject>"
        obj_iri = f"<{base}#object>"
        stmt_iri = f"<{base}#statement>"
        pred_iri = f"<{a['predicate_uri']}>"

        # 1. Head
        lines += [
            f"{head_iri} {{",
            f"  {np_iri} a np:Nanopublication ;",
            f"    np:hasAssertion {ass_iri} ;",
            f"    np:hasProvenance {prov_iri} ;",
            f"    np:hasPublicationInfo {pub_iri} .",
            "}",
            "",
        ]

        # 2. Assertion
        cond_lits = ", ".join(escape_trig_literal(c) for c in a["conditions"]) if a["conditions"] else escape_trig_literal("unspecified_in_source")
        lines += [
            f"{ass_iri} {{",
            f"  {subj_iri} rdfs:label {escape_trig_literal(a['subject'])} ;",
            f"    {pred_iri} {obj_iri} .",
            f"  {obj_iri} rdfs:label {escape_trig_literal(a['object'])} .",
            f"  {stmt_iri} a rdf:Statement ;",
            f"    rdf:subject {subj_iri} ;",
            f"    rdf:predicate {pred_iri} ;",
            f"    rdf:object {obj_iri} ;",
            f"    rdfs:label {escape_trig_literal(np_item['statement'])} ;",
            f"    npv:claimId {escape_trig_literal(np_item['claim_id'])} ;",
            f"    npv:predicateKey {escape_trig_literal(a['predicate'])} ;",
            f"    sio:SIO_000008 {cond_lits} .",
            "}",
            "",
        ]

        # 3. Provenance
        lines.append(f"{prov_iri} {{")
        prov_props = [
            f"npv:evidenceLevel {escape_trig_literal(p['evidence_level'])}",
            f"npv:confidence {escape_trig_literal(p['confidence'])}",
            f"npv:confidenceRationale {escape_trig_literal(p['confidence_rationale'])}",
        ]
        if p.get("inference_rationale"):
            prov_props.append(f"npv:inferenceRationale {escape_trig_literal(p['inference_rationale'])}")
        ev_iris = [f"<{base}#evidence_{idx}>" for idx in range(1, len(p["evidence"]) + 1)]
        if ev_iris:
            prov_props.append(f"prov:wasDerivedFrom {', '.join(ev_iris)}")
        lines.append(f"  {ass_iri} " + " ;\n    ".join(prov_props) + " .")

        for idx, ev in enumerate(p["evidence"], start=1):
            ev_iri = f"<{base}#evidence_{idx}>"
            eprops = [
                "a prov:Entity",
                f"npv:sourceId {escape_trig_literal(ev['source_id'])}",
                f"npv:paragraphId {escape_trig_literal(ev['paragraph_id'])}",
                f"npv:section {escape_trig_literal(ev.get('section') or '')}",
                f"prov:value {escape_trig_literal(ev['quote'])}",
                f"npv:verified {'true' if ev.get('verified') else 'false'}",
            ]
            if ev.get("char_span"):
                span_str = f"{ev['char_span'][0]}:{ev['char_span'][1]}"
                eprops.append(f"npv:charSpan {escape_trig_literal(span_str)}")
            if ev.get("page") is not None:
                eprops.append(f"npv:pageNumber {int(ev['page'])}")
            if ev.get("figure_or_table_ref"):
                eprops.append(f"npv:figureOrTableRef {escape_trig_literal(str(ev['figure_or_table_ref']))}")
            lines.append(f"  {ev_iri} " + " ;\n    ".join(eprops) + " .")
        lines += ["}", ""]

        # 4. Pubinfo
        lines.append(f"{pub_iri} {{")
        src_meta = pub.get("source_metadata") or []
        src_iris = [f"<{base}#source_{i}>" for i in range(1, len(src_meta) + 1)]
        pub_props = [
            f'prov:generatedAtTime {escape_trig_literal(pub["created_at"])}^^xsd:dateTime',
            f"prov:wasAttributedTo {escape_trig_literal(pub['generator'])}",
            f"npv:contentHash {escape_trig_literal(pub['content_hash'])}",
            f"npv:caseId {escape_trig_literal(pub['case_id'])}",
        ]
        if src_iris:
            pub_props.append(f"dct:source {', '.join(src_iris)}")
        lines.append(f"  {np_iri} " + " ;\n    ".join(pub_props) + " .")

        for sidx, sm in enumerate(src_meta, start=1):
            s_iri = f"<{base}#source_{sidx}>"
            sprops = [
                "a dct:BibliographicResource",
                f"npv:sourceId {escape_trig_literal(str(sm.get('source_id') or ''))}",
            ]
            if sm.get("title"):
                sprops.append(f"dct:title {escape_trig_literal(str(sm['title']))}")
            if sm.get("authors"):
                auth_lits = ", ".join(escape_trig_literal(str(x)) for x in sm["authors"])
                sprops.append(f"dct:creator {auth_lits}")
            if sm.get("year") is not None:
                sprops.append(f"dct:issued {escape_trig_literal(str(sm['year']))}")
            if sm.get("identifier"):
                sprops.append(f"dct:identifier {escape_trig_literal(str(sm['identifier']))}")
            if sm.get("version"):
                sprops.append(f"npv:version {escape_trig_literal(str(sm['version']))}")
            if sm.get("license"):
                sprops.append(f"dct:license {escape_trig_literal(str(sm['license']))}")
            lines.append(f"  {s_iri} " + " ;\n    ".join(sprops) + " .")
        lines += ["}", ""]

    return "\n".join(lines).rstrip() + "\n"


def validate_trig_syntax(trig_text: str, expected_np_count: int) -> Tuple[bool, List[str]]:
    errors: List[str] = []
    declared_prefixes = set(re.findall(r"^@prefix\s+([A-Za-z][A-Za-z0-9_-]*):\s+<[^>\s]+>\s*\.$", trig_text, re.MULTILINE))
    required_prefixes = {"np", "rdf", "rdfs", "prov", "dct", "sio", "xsd", "npv"}
    missing_pref = sorted(required_prefixes - declared_prefixes)
    if missing_pref:
        errors.append(f"Missing @prefix declarations: {', '.join(missing_pref)}")

    # Lexical balance scan: quotes, IRIs, and braces
    in_str = False
    escape = False
    in_iri = False
    brace_depth = 0
    graph_blocks = 0

    for idx, ch in enumerate(trig_text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            elif ch in ("\n", "\r"):
                errors.append(f"Unescaped raw newline inside string literal at char {idx}")
                break
        elif in_iri:
            if ch == ">":
                in_iri = False
            elif ch.isspace():
                errors.append(f"Whitespace inside IRI at char {idx}")
                break
        else:
            if ch == '"':
                in_str = True
            elif ch == "<":
                in_iri = True
            elif ch == "{":
                brace_depth += 1
                if brace_depth > 1:
                    errors.append(f"Illegal nested named graph brace at char {idx}")
                graph_blocks += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    errors.append(f"Unmatched closing brace at char {idx}")
                    break

    if in_str:
        errors.append("Unclosed string literal in TriG output")
    if in_iri:
        errors.append("Unclosed IRI <...> in TriG output")
    if brace_depth != 0:
        errors.append(f"Unbalanced braces in TriG output (final depth={brace_depth})")

    expected_graphs = expected_np_count * 4
    if graph_blocks != expected_graphs:
        errors.append(f"Expected {expected_graphs} named graphs (4 per Nanopub), found {graph_blocks}")

    for suffix in ("#Head>", "#assertion>", "#provenance>", "#pubinfo>"):
        cnt = len(re.findall(re.escape(suffix) + r"\s*\{", trig_text))
        if cnt != expected_np_count:
            errors.append(f"Graph suffix {suffix} count={cnt}, expected {expected_np_count}")

    return len(errors) == 0, errors


# ---------- Dynamic output_contract Alignment & Report ----------

def map_status_to_contract(internal_status: str, status_enum: List[str]) -> str:
    if not status_enum:
        return internal_status
    if internal_status in status_enum:
        return internal_status
    alias_map = {
        "completed": ["success", "succeeded", "complete", "ok", "done", "passed"],
        "partial": ["partially_completed", "incomplete", "warning", "degraded"],
        "unable_to_determine": ["undetermined", "unknown", "inconclusive", "cannot_determine", "partial"],
        "refused": ["rejected", "failed", "error", "unanswerable", "unable_to_determine"],
    }
    for cand in alias_map.get(internal_status, []):
        for allowed in status_enum:
            if allowed.lower() == cand.lower():
                return allowed
    return status_enum[0]


def render_report_md(result: Dict[str, Any]) -> str:
    lines = [
        f"# Nanopublication Report · `{result['case_id']}`",
        "",
        f"- **Status**: `{result['status']}` ({result['status_reason']})",
        f"- **Total Nanopublications**: {len(result['nanopublications'])}",
        f"- **Artifacts**: `nanopubs.jsonld`, `nanopubs.trig`, `result.json`",
        "",
        "## Executive Summary",
        "",
        result.get("summary") or "(none)",
        "",
        "## Sources & Metadata",
        "",
    ]
    if not result["sources"]:
        lines.append("- *(No readable sources)*")
    for s in result["sources"]:
        lines.append(
            f"- **{s['source_id']}**: {s.get('title') or '(untitled)'} | "
            f"Authors: {', '.join(s.get('authors') or []) or 'unspecified'} | "
            f"Year: {s.get('year') or 'unspecified'} | ID: {s.get('identifier') or 'unspecified'} | "
            f"Version: {s.get('version') or 'unspecified'} | License: {s.get('license') or 'unspecified'}"
        )

    lines += ["", "## Atomic Nanopublications", ""]
    if not result["nanopublications"]:
        lines.append("- *(No verified Nanopublications emitted.)*")
    for np_item in result["nanopublications"]:
        a = np_item["assertion"]
        p = np_item["provenance"]
        lines += [
            f"### {np_item['claim_id']} · `{np_item['np_uri']}`",
            f"- **Assertion**: {np_item['statement']}",
            f"- **Triple**: `({a['subject']}) --[{a['predicate']}]--> ({a['object']})`",
            f"- **Conditions**: {'; '.join(a['conditions'])}",
            f"- **Evidence Level / Confidence**: `{p['evidence_level']}` / `{p['confidence']}` — {p['confidence_rationale']}",
        ]
        if p.get("inference_rationale"):
            lines.append(f"- **Inference / Conflict Rationale**: {p['inference_rationale']}")
        for ev in p["evidence"]:
            pg = f", p.{ev['page']}" if ev.get("page") is not None else ""
            span = f" chars {ev['char_span'][0]}..{ev['char_span'][1]}" if ev.get("char_span") else ""
            fref = f", ref={ev['figure_or_table_ref']}" if ev.get("figure_or_table_ref") else ""
            lines.append(f"- **Evidence (`{ev['paragraph_id']}`{pg}{span}{fref})**: \"{ev['quote']}\"")
        lines.append("")

    if result.get("uncertainties"):
        lines += ["## Uncertainties & Open Boundaries", ""]
        for u in result["uncertainties"]:
            lines.append(f"- {u}")
        lines.append("")

    if result.get("limitations"):
        lines += ["## Material Limitations", ""]
        for lim in result["limitations"]:
            lines.append(f"- {lim}")
        lines.append("")

    if result.get("human_takeover_points"):
        lines += ["## Human Takeover Points", ""]
        for h in result["human_takeover_points"]:
            lines.append(f"- {h}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = args.mode

    idx_path = work_dir / "work_index.json"
    brief_path = work_dir / "case_brief.json"
    if not idx_path.is_file() or not brief_path.is_file():
        print(json.dumps({"ok": False, "error": "work_index.json or case_brief.json missing; run prep first."}))
        return 1

    work_index = json.loads(idx_path.read_text(encoding="utf-8"))
    case_brief = json.loads(brief_path.read_text(encoding="utf-8"))
    vocab = load_vocab()
    pred_map: Dict[str, Any] = vocab["predicates"]
    valid_ev_levels = set(vocab.get("evidence_levels", BUILTIN_VOCAB["evidence_levels"]))
    valid_conf_levels = set(vocab.get("confidence_levels", BUILTIN_VOCAB["confidence_levels"]))

    draft_path = Path(args.draft) if args.draft else (work_dir / "draft.json")
    draft: Dict[str, Any] = {}
    draft_missing = False
    if draft_path.is_file():
        try:
            draft = json.loads(draft_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(json.dumps({"ok": False, "error": f"Invalid JSON in draft {draft_path}: {exc}"}))
            return 2
    else:
        draft_missing = True

    extra_fields: Dict[str, Any] = {}
    if isinstance(draft.get("extra_fields"), dict):
        extra_fields.update(draft["extra_fields"])
    if args.extra_fields:
        ef_path = Path(args.extra_fields)
        if ef_path.is_file():
            loaded_ef = json.loads(ef_path.read_text(encoding="utf-8"))
            if isinstance(loaded_ef, dict):
                extra_fields.update(loaded_ef)

    sources_by_id: Dict[str, Dict[str, Any]] = {s["source_id"]: dict(s) for s in work_index.get("sources", [])}
    paras_by_id: Dict[str, Dict[str, Any]] = {p["paragraph_id"]: p for p in work_index.get("paragraphs", [])}
    paras_by_source: Dict[str, List[Dict[str, Any]]] = {}
    for p in work_index.get("paragraphs", []):
        paras_by_source.setdefault(p["source_id"], []).append(p)

    # Full corpus per source for metadata verification
    source_corpus: Dict[str, str] = {}
    case_excerpt = work_index.get("case_json_raw_excerpt", "")
    for sid, sdata in sources_by_id.items():
        all_p_text = "\n".join(p["text"] for p in paras_by_source.get(sid, []))
        source_corpus[sid] = "\n".join([sdata.get("raw_head_excerpt", ""), all_p_text, case_excerpt])

    issues: List[Dict[str, Any]] = []
    change_log: List[str] = []

    def add_issue(severity: str, code: str, message: str, suggestion: str, claim_id: Optional[str] = None) -> None:
        issues.append({
            "severity": severity,
            "code": code,
            "claim_id": claim_id,
            "message": message,
            "suggestion": suggestion,
        })

    # Merge & verify source metadata against actual material
    merged_sources: Dict[str, Dict[str, Any]] = {}
    for sid, sdata in sources_by_id.items():
        merged_sources[sid] = {
            "source_id": sid,
            "source_file": sdata.get("source_file"),
            "title": sdata.get("title"),
            "authors": list(sdata.get("authors") or []),
            "year": sdata.get("year"),
            "identifier": sdata.get("identifier"),
            "version": sdata.get("version"),
            "license": sdata.get("license"),
            "venue": sdata.get("venue"),
            "has_page_numbers": sdata.get("has_page_numbers", False),
            "missing_metadata": list(sdata.get("missing_metadata") or []),
        }

    for ds in draft.get("sources", []) if isinstance(draft.get("sources"), list) else []:
        if not isinstance(ds, dict):
            continue
        sid = str(ds.get("source_id") or "")
        if sid not in merged_sources:
            add_issue(
                "error",
                "UNKNOWN_SOURCE_METADATA",
                f"Draft sources entry references non-existent source_id '{sid}'.",
                f"Use valid source_ids from work_index.json: {sorted(merged_sources.keys())}.",
            )
            continue
        corpus = source_corpus.get(sid, "")
        target = merged_sources[sid]
        for fld in ("title", "authors", "year", "identifier", "version", "license", "venue"):
            val = ds.get(fld)
            if val is None or val == "" or val == []:
                continue
            if fld == "identifier":
                raw_id = re.sub(r"^(?:doi:|https?://doi\.org/|arxiv:|pmid:)", "", str(val).strip(), flags=re.IGNORECASE)
                if raw_id and raw_id.lower() not in corpus.lower():
                    add_issue(
                        "error",
                        "METADATA_UNVERIFIED",
                        f"Source '{sid}' identifier '{val}' cannot be found in source material or case.json.",
                        "Remove fabricated DOI/identifier and set it to null if absent from input material.",
                    )
                    continue
            if fld == "year":
                y_str = str(val).strip()
                if y_str and y_str not in corpus:
                    add_issue(
                        "error",
                        "METADATA_UNVERIFIED",
                        f"Source '{sid}' publication year '{val}' is not grounded in input material.",
                        "Set year to null if publication year is not reported in the source.",
                    )
                    continue
            if target.get(fld) != val:
                target[fld] = val
        target["missing_metadata"] = compute_missing_metadata(target)

    # Check readable source availability (graceful degradation path)
    no_readable_sources = len(sources_by_id) == 0 or len(paras_by_id) == 0
    raw_claims = draft.get("claims") if isinstance(draft.get("claims"), list) else []

    if no_readable_sources:
        if raw_claims:
            add_issue(
                "error",
                "CLAIMS_WITHOUT_READABLE_SOURCES",
                "No readable source paragraphs exist, yet draft contains claims.",
                "Clear claims list and degrade honestly to refused.",
            )
    elif draft_missing:
        add_issue(
            "error",
            "DRAFT_MISSING",
            f"Draft JSON not found at {draft_path}.",
            f"Copy and populate {work_dir / 'draft.template.json'} into {draft_path}.",
        )
    elif not raw_claims and draft.get("status_override") not in ("refused", "unable_to_determine"):
        add_issue(
            "error",
            "NO_CLAIMS_EXTRACTED",
            "Readable sources exist, but draft contains zero claims without refusal/unable_to_determine justification.",
            "Extract atomic assertions or explicitly set status_override='unable_to_determine' with rationale.",
        )

    # Validate claims
    built_nanopubs: List[Dict[str, Any]] = []
    seen_claim_ids: set = set()
    signature_map: Dict[str, str] = {}
    validated_for_conflict: List[Dict[str, Any]] = []
    created_at = utc_now_iso()

    for idx, c in enumerate(raw_claims, start=1):
        if not isinstance(c, dict):
            add_issue("error", "INVALID_CLAIM_OBJECT", f"Claim #{idx} is not a JSON object.", "Provide structured claim objects.")
            continue
        cid = str(c.get("claim_id") or f"C{idx:03d}").strip()
        if cid in seen_claim_ids:
            add_issue("error", "DUPLICATE_CLAIM_ID", f"Duplicate claim_id '{cid}'.", "Assign unique claim_id per assertion.", cid)
        seen_claim_ids.add(cid)

        # Placeholder check
        joined_check = " ".join(str(c.get(k) or "") for k in ("statement", "subject", "object", "confidence_rationale"))
        if c.get("_placeholder") or "TODO" in joined_check or "REPLACE_ME" in joined_check:
            add_issue(
                "error",
                "PLACEHOLDER_NOT_REPLACED",
                f"Claim '{cid}' still contains template placeholder text.",
                "Replace placeholder with actual extracted scientific assertion and remove '_placeholder'.",
                cid,
            )

        stmt = str(c.get("statement") or "").strip()
        subj = str(c.get("subject") or "").strip()
        pred = str(c.get("predicate") or "").strip()
        obj = str(c.get("object") or "").strip()
        conds_raw = c.get("conditions")
        conds = [str(x).strip() for x in conds_raw if str(x).strip()] if isinstance(conds_raw, list) else []

        if not stmt:
            add_issue("error", "EMPTY_STATEMENT", f"Claim '{cid}' has an empty statement.", "Write a single falsifiable scientific assertion.", cid)
        if not subj or not obj:
            add_issue("error", "INCOMPLETE_TRIPLE", f"Claim '{cid}' must have non-empty subject and object.", "Fill both subject and object entities.", cid)
        elif norm_key(subj) == norm_key(obj):
            add_issue("error", "SELF_REFERENTIAL_TRIPLE", f"Claim '{cid}' subject equals object ('{subj}').", "Distinguish subject entity from object entity or measured outcome.", cid)

        if pred not in pred_map:
            add_issue(
                "error",
                "INVALID_PREDICATE",
                f"Claim '{cid}' uses uncontrolled predicate '{pred}'.",
                f"Map predicate to one of: {', '.join(sorted(pred_map.keys()))}.",
                cid,
            )
            pred_uri = f"https://w3id.org/np/vocab/uncontrolled/{re.sub(r'[^A-Za-z0-9_]+', '_', pred or 'unknown')}"
        else:
            pred_uri = pred_map[pred]["uri"]

        if not conds:
            add_issue(
                "error",
                "MISSING_CONDITIONS",
                f"Claim '{cid}' is missing qualifying conditions.",
                "Preserve experimental/scope conditions, or explicitly set conditions=['unspecified_in_source'].",
                cid,
            )

        # 1. Atomicity Guard (Anti-Paragraph-Dump)
        if stmt:
            cjk_cnt = len(re.findall(r"[\u4e00-\u9fff]", stmt))
            is_cjk = (cjk_cnt / max(len(stmt), 1)) > 0.25
            sent_cnt = count_sentences(stmt)
            word_cnt = len(re.findall(r"\S+", stmt))
            if sent_cnt >= 3:
                add_issue(
                    "error",
                    "ASSERTION_TOO_BROAD",
                    f"Claim '{cid}' packs {sent_cnt} sentences into a single assertion (length={len(stmt)}).",
                    "Split multi-sentence summary into separate atomic falsifiable assertions.",
                    cid,
                )
            elif is_cjk and (len(stmt) > 160 or (sent_cnt >= 2 and len(stmt) > 100)):
                add_issue(
                    "error",
                    "ASSERTION_TOO_BROAD",
                    f"Claim '{cid}' Chinese statement is overly broad ({len(stmt)} chars, {sent_cnt} sentences).",
                    "Split compound conclusions into concise single-fact assertions (<=160 chars, 1 sentence).",
                    cid,
                )
            elif (not is_cjk) and (len(stmt) > 320 or word_cnt > 55 or (sent_cnt >= 2 and len(stmt) > 180)):
                add_issue(
                    "error",
                    "ASSERTION_TOO_BROAD",
                    f"Claim '{cid}' English statement is overly broad ({len(stmt)} chars, {word_cnt} words, {sent_cnt} sentences).",
                    "Split into independent atomic assertions (1 sentence, <=320 chars / <=55 words).",
                    cid,
                )

        ev_level = str(c.get("evidence_level") or "").strip()
        conf = str(c.get("confidence") or "").strip()
        conf_rat = str(c.get("confidence_rationale") or "").strip()
        inf_rat = str(c.get("inference_rationale") or "").strip()

        if ev_level not in valid_ev_levels:
            add_issue(
                "error",
                "INVALID_EVIDENCE_LEVEL",
                f"Claim '{cid}' has invalid evidence_level '{ev_level}'.",
                f"Use one of: {', '.join(sorted(valid_ev_levels))}.",
                cid,
            )
        if conf not in valid_conf_levels:
            add_issue(
                "error",
                "INVALID_CONFIDENCE",
                f"Claim '{cid}' has invalid confidence '{conf}'.",
                f"Use one of: {', '.join(sorted(valid_conf_levels))}.",
                cid,
            )
        if not conf_rat:
            add_issue(
                "error",
                "MISSING_CONFIDENCE_RATIONALE",
                f"Claim '{cid}' is missing confidence_rationale.",
                "Explain why confidence is high/medium/low based on sample size, stats, or inference gap.",
                cid,
            )

        if ev_level == "indirect_inference":
            if not inf_rat:
                add_issue(
                    "error",
                    "MISSING_INFERENCE_RATIONALE",
                    f"Claim '{cid}' is marked indirect_inference without inference_rationale.",
                    "Document the explicit reasoning chain linking evidence spans to the inferred claim.",
                    cid,
                )
            if conf == "high":
                add_issue(
                    "error",
                    "INFERENCE_CONFIDENCE_TOO_HIGH",
                    f"Claim '{cid}' is indirect_inference but claims 'high' confidence.",
                    "Cap indirect_inference confidence at 'medium' or 'low'.",
                    cid,
                )

        ev_list_raw = c.get("evidence") if isinstance(c.get("evidence"), list) else []
        if ev_level != "unsupported" and not ev_list_raw:
            add_issue(
                "error",
                "MISSING_EVIDENCE",
                f"Claim '{cid}' ({ev_level}) has no bound evidence spans.",
                "Bind at least one verbatim minimal sufficient quote, or mark evidence_level='unsupported'.",
                cid,
            )
        if ev_level == "conflicting_evidence" and len(ev_list_raw) < 2 and not inf_rat:
            add_issue(
                "error",
                "INCOMPLETE_CONFLICT_RECORD",
                f"Claim '{cid}' is conflicting_evidence but lacks >=2 evidence spans or conflict explanation.",
                "Bind both conflicting evidence passages or explain the conflict in inference_rationale.",
                cid,
            )

        # 2. Verbatim Evidence Anchor & Page Guard
        verified_ev: List[Dict[str, Any]] = []
        used_source_ids: List[str] = []
        for eidx, ev in enumerate(ev_list_raw, start=1):
            if not isinstance(ev, dict):
                add_issue("error", "INVALID_EVIDENCE_ITEM", f"Claim '{cid}' evidence #{eidx} is not an object.", "Use structured evidence objects.", cid)
                continue
            esid = str(ev.get("source_id") or "").strip()
            epid = str(ev.get("paragraph_id") or "").strip()
            quote = str(ev.get("quote") or "").strip()
            epage = ev.get("page")
            fref = ev.get("figure_or_table_ref")

            if esid not in sources_by_id:
                add_issue(
                    "error",
                    "UNKNOWN_SOURCE_ID",
                    f"Claim '{cid}' evidence #{eidx} references unknown source_id '{esid}'.",
                    f"Valid source_ids: {sorted(sources_by_id.keys())}.",
                    cid,
                )
                continue
            if esid not in used_source_ids:
                used_source_ids.append(esid)

            para = paras_by_id.get(epid)
            if para is None or para["source_id"] != esid:
                # Reverse lookup if quote exists anywhere
                found_alt = None
                if quote:
                    for cand in paras_by_source.get(esid, []) + work_index.get("paragraphs", []):
                        m_alt = find_verbatim_span(cand["text"], quote)
                        if m_alt:
                            found_alt = (cand, m_alt)
                            break
                if found_alt:
                    cand_p, (as_, ae_, _) = found_alt
                    add_issue(
                        "error",
                        "EVIDENCE_PARAGRAPH_MISMATCH",
                        f"Claim '{cid}' evidence #{eidx} paragraph_id '{epid}' is invalid, but quote matched in '{cand_p['paragraph_id']}' chars [{as_}, {ae_}].",
                        f"Update source_id='{cand_p['source_id']}' and paragraph_id='{cand_p['paragraph_id']}'.",
                        cid,
                    )
                else:
                    add_issue(
                        "error",
                        "UNKNOWN_PARAGRAPH_ID",
                        f"Claim '{cid}' evidence #{eidx} references unknown paragraph_id '{epid}' for source '{esid}'.",
                        "Use exact paragraph_id from ingest_brief.md / studio.py read.",
                        cid,
                    )
                continue

            # Page number fabrication guard
            true_page = para.get("page")
            resolved_page = true_page
            if true_page is None:
                if epage is not None and str(epage).strip() != "":
                    add_issue(
                        "error",
                        "FABRICATED_PAGE_NUMBER",
                        f"Claim '{cid}' evidence #{eidx} declares page='{epage}', but source '{esid}' has no PDF/explicit page numbers.",
                        "Set page to null when input has no physical page numbering.",
                        cid,
                    )
            else:
                if epage is not None and str(epage).strip() != "":
                    try:
                        if int(epage) != int(true_page):
                            add_issue(
                                "error",
                                "EVIDENCE_PAGE_MISMATCH",
                                f"Claim '{cid}' evidence #{eidx} declares page={epage}, but '{epid}' is on page {true_page}.",
                                f"Change page to {true_page}.",
                                cid,
                            )
                    except ValueError:
                        add_issue("error", "EVIDENCE_PAGE_MISMATCH", f"Non-integer page '{epage}'.", f"Set page to {true_page}.", cid)
                else:
                    change_log.append(f"Auto-backfilled verified page={true_page} for {cid} ({epid}).")

            # Verbatim substring check + reverse lookup
            span_res = find_verbatim_span(para["text"], quote)
            if span_res is None:
                found_other = None
                for cand in paras_by_source.get(esid, []) + work_index.get("paragraphs", []):
                    if cand["paragraph_id"] == epid:
                        continue
                    m_other = find_verbatim_span(cand["text"], quote)
                    if m_other:
                        found_other = (cand, m_other)
                        break
                if found_other:
                    cand_p, (os_, oe_, _) = found_other
                    add_issue(
                        "error",
                        "EVIDENCE_PARAGRAPH_MISMATCH",
                        f"Claim '{cid}' quote not in '{epid}', but found verbatim in '{cand_p['paragraph_id']}' chars [{os_}, {oe_}].",
                        f"Fix source_id='{cand_p['source_id']}', paragraph_id='{cand_p['paragraph_id']}'.",
                        cid,
                    )
                else:
                    add_issue(
                        "error",
                        "EVIDENCE_QUOTE_NOT_FOUND",
                        f"Claim '{cid}' quote is not a verbatim substring of '{epid}' or any source paragraph.",
                        "Copy the exact verbatim minimal sufficient substring from studio.py read without paraphrasing.",
                        cid,
                    )
                verified_ev.append({
                    "source_id": esid,
                    "paragraph_id": epid,
                    "section": para["section"],
                    "page": resolved_page,
                    "char_span": None,
                    "quote": quote,
                    "figure_or_table_ref": fref,
                    "verified": False,
                    "match_type": "unmatched",
                })
                continue

            c_start, c_end, m_type = span_res
            exact_sub = para["text"][c_start:c_end]
            change_log.append(f"Verified verbatim span {epid}[{c_start}:{c_end}] ({m_type}) for {cid}.")

            # Anti-paragraph-dump statement check against source paragraph
            if stmt and para["char_len"] >= 180 and count_sentences(para["text"]) >= 2:
                if jaccard_sim(stmt, para["text"]) >= 0.85 and len(stmt) >= 0.8 * para["char_len"]:
                    add_issue(
                        "error",
                        "ASSERTION_PARAGRAPH_DUMP",
                        f"Claim '{cid}' statement copies almost the entire multi-sentence paragraph '{epid}'.",
                        "Decompose paragraph into distinct single-claim atomic assertions.",
                        cid,
                    )

            # Minimal sufficient evidence length guard
            para_sents = count_sentences(para["text"])
            coverage = (c_end - c_start) / max(para["char_len"], 1)
            if (c_end - c_start) > 900 and coverage > 0.95 and para_sents >= 3:
                add_issue(
                    "error",
                    "EVIDENCE_NOT_MINIMAL",
                    f"Claim '{cid}' quote copies an entire {c_end - c_start}-char paragraph ({para_sents} sentences).",
                    "Trim quote to the minimal sufficient sentence/clause supporting the assertion.",
                    cid,
                )
            elif (c_end - c_start) > 550 and coverage > 0.90 and para_sents >= 3:
                add_issue(
                    "warning",
                    "EVIDENCE_VERBOSE",
                    f"Claim '{cid}' quote is lengthy ({c_end - c_start} chars); verify if a shorter minimal span suffices.",
                    "Consider narrowing quote to the exact supporting clause.",
                    cid,
                )

            # Direct evidence vs speculative hedging guard
            if ev_level == "direct_evidence" and pred in STRONG_CAUSAL_PREDICATES:
                if SPECULATIVE_RE.search(exact_sub) and not QUANT_RESULT_RE.search(exact_sub):
                    add_issue(
                        "error",
                        "OVERCONFIDENT_DIRECT_EVIDENCE",
                        f"Claim '{cid}' marks speculative passage as 'direct_evidence' with strong predicate '{pred}'.",
                        "Downgrade evidence_level to 'indirect_inference' (with inference_rationale) or cite direct experimental data.",
                        cid,
                    )

            # Figure/table reference consistency check
            if fref:
                fref_str = str(fref).strip()
                if fref_str.lower() not in para["text"].lower():
                    add_issue(
                        "warning",
                        "FIGURE_REF_NOT_IN_PARAGRAPH",
                        f"Claim '{cid}' cites figure_or_table_ref='{fref_str}' not explicitly mentioned in '{epid}'.",
                        "Verify cross-figure reference and record visual inspection need in human_takeover_points.",
                        cid,
                    )

            verified_ev.append({
                "source_id": esid,
                "paragraph_id": epid,
                "section": para["section"],
                "page": resolved_page,
                "char_span": [c_start, c_end],
                "quote": exact_sub,
                "figure_or_table_ref": fref,
                "verified": True,
                "match_type": m_type,
            })

        # 3. Duplicate & Polarity-Conflict Detection
        sig = f"{norm_key(subj)}|{pred}|{norm_key(obj)}|{'|'.join(sorted(norm_key(x) for x in conds))}"
        if subj and obj and pred:
            if sig in signature_map:
                add_issue(
                    "error",
                    "DUPLICATE_ASSERTION",
                    f"Claim '{cid}' duplicates '{signature_map[sig]}' (same subject, predicate, object, conditions).",
                    f"Merge '{cid}' into '{signature_map[sig]}' and attach multiple evidence spans to one Nanopublication.",
                    cid,
                )
            else:
                for prev in validated_for_conflict:
                    if prev["predicate"] == pred and jaccard_sim(stmt, prev["statement"]) >= 0.85:
                        add_issue(
                            "error",
                            "DUPLICATE_ASSERTION",
                            f"Claim '{cid}' is near-identical to '{prev['claim_id']}' (Jaccard >= 0.85, same predicate '{pred}').",
                            f"Deduplicate and merge supporting quotes under '{prev['claim_id']}'.",
                            cid,
                        )
                        break
                signature_map[sig] = cid

            # Opposite-predicate conflict detection
            opp_pred = pred_map.get(pred, {}).get("opposite")
            if opp_pred:
                for prev in validated_for_conflict:
                    same_pair = (
                        norm_key(prev["subject"]) == norm_key(subj)
                        and norm_key(prev["object"]) == norm_key(obj)
                    )
                    if same_pair and prev["predicate"] == opp_pred:
                        cond_overlap = jaccard_sim(" ".join(prev["conditions"]), " ".join(conds))
                        if cond_overlap >= 0.5 and ev_level != "conflicting_evidence" and prev["evidence_level"] != "conflicting_evidence":
                            add_issue(
                                "warning",
                                "POTENTIAL_CLAIM_CONFLICT",
                                f"Claim '{cid}' ({pred}) conflicts with '{prev['claim_id']}' ({opp_pred}) on same entities under overlapping conditions.",
                                "Mark evidence_level='conflicting_evidence' or explicitly differentiate qualifying conditions.",
                                cid,
                            )

        validated_for_conflict.append({
            "claim_id": cid,
            "statement": stmt,
            "subject": subj,
            "predicate": pred,
            "object": obj,
            "conditions": conds,
            "evidence_level": ev_level,
        })

        # Build Nanopublication object
        content_hash = compute_nanopub_hash(
            {"subject": subj, "object": obj, "conditions": conds},
            pred_uri,
            verified_ev,
        )
        np_base = f"https://w3id.org/np/local/{content_hash}/"
        src_meta_list = [merged_sources[sid] for sid in used_source_ids if sid in merged_sources]

        built_nanopubs.append({
            "claim_id": cid,
            "np_base": np_base,
            "np_uri": f"{np_base}#Nanopub",
            "graphs": {
                "head": f"{np_base}#Head",
                "assertion": f"{np_base}#assertion",
                "provenance": f"{np_base}#provenance",
                "pubinfo": f"{np_base}#pubinfo",
            },
            "statement": stmt,
            "assertion": {
                "subject": subj,
                "predicate": pred,
                "predicate_uri": pred_uri,
                "object": obj,
                "conditions": conds if conds else ["unspecified_in_source"],
            },
            "provenance": {
                "evidence_level": ev_level,
                "confidence": conf,
                "confidence_rationale": conf_rat,
                "inference_rationale": inf_rat,
                "evidence": verified_ev,
            },
            "pubinfo": {
                "case_id": case_brief["case_id"],
                "content_hash": content_hash,
                "created_at": created_at,
                "generator": f"{TOOL_NAME}/{TOOL_VERSION}",
                "source_metadata": src_meta_list,
            },
            "uncertainty_notes": c.get("uncertainty_notes") if isinstance(c.get("uncertainty_notes"), list) else [],
        })

    # 4. Serialize JSON-LD & TriG and verify syntax
    jsonld_obj = build_jsonld(built_nanopubs)
    # Round-trip JSON-LD check
    jsonld_text = json.dumps(jsonld_obj, ensure_ascii=False, indent=2) + "\n"
    json.loads(jsonld_text)

    trig_text = build_trig(built_nanopubs)
    trig_ok, trig_errors = validate_trig_syntax(trig_text, len(built_nanopubs))
    if not trig_ok:
        for te in trig_errors:
            add_issue("error", "TRIG_SYNTAX_ERROR", te, "Inspect special characters or IRIs in draft assertions.")

    # Collect uncertainties, limitations, human takeover points
    uncertainties: List[str] = [str(x) for x in (draft.get("uncertainties") or []) if str(x).strip()]
    limitations: List[str] = [str(x) for x in (draft.get("limitations") or []) if str(x).strip()]
    takeover: List[str] = [str(x) for x in (draft.get("human_takeover_points") or []) if str(x).strip()]

    for mm in work_index.get("missing_modalities", []):
        msg = f"Missing input modality: {mm}"
        if msg not in limitations:
            limitations.append(msg)
    for us in work_index.get("unreadable_sources", []):
        msg = f"Unreadable source '{us['file']}': {us['reason']}"
        if msg not in limitations:
            limitations.append(msg)
        ht = f"Inspect or OCR unreadable input '{us['file']}'"
        if ht not in takeover:
            takeover.append(ht)
    for s in merged_sources.values():
        if s["missing_metadata"]:
            u_msg = f"Source {s['source_id']} missing metadata fields in input: {', '.join(s['missing_metadata'])}"
            if u_msg not in uncertainties:
                uncertainties.append(u_msg)
    for iss in issues:
        if iss["code"] in ("POTENTIAL_CLAIM_CONFLICT", "FIGURE_REF_NOT_IN_PARAGRAPH"):
            if iss["message"] not in uncertainties:
                uncertainties.append(iss["message"])
            ht = f"Review {iss['claim_id']}: {iss['message']}"
            if ht not in takeover:
                takeover.append(ht)

    error_issues = [i for i in issues if i["severity"] == "error"]
    warning_issues = [i for i in issues if i["severity"] == "warning"]

    # Determine honest internal status
    status_override = draft.get("status_override")
    if no_readable_sources:
        internal_status = "refused"
        status_reason = "No readable scientific source text available in input directory (empty, corrupted, or scanned without text layer)."
    elif status_override in ("refused", "unable_to_determine", "partial"):
        internal_status = status_override
        status_reason = f"Explicitly degraded to '{status_override}' based on source boundaries."
    elif error_issues:
        internal_status = "partial"
        status_reason = f"{len(error_issues)} verification gate error(s) pending resolution."
    elif built_nanopubs and all(n["provenance"]["evidence_level"] == "unsupported" for n in built_nanopubs):
        internal_status = "unable_to_determine"
        status_reason = "All target assertions lack supporting evidence in the provided material."
    elif work_index.get("unreadable_sources") or work_index.get("missing_modalities"):
        internal_status = "partial"
        status_reason = "Extracted verified Nanopublications from readable sources, but some input files/modalities were unreadable."
    else:
        internal_status = "completed"
        status_reason = f"All {len(built_nanopubs)} atomic Nanopublications passed verbatim, metadata, and 4-graph RDF validation."

    contract = case_brief.get("output_contract", {})
    status_enum = contract.get("status_enum", [])
    final_status = map_status_to_contract(internal_status, status_enum)

    # Evidence tier breakdown
    tier_counts: Dict[str, int] = {}
    verified_quotes = 0
    total_quotes = 0
    for np_item in built_nanopubs:
        lv = np_item["provenance"]["evidence_level"] or "unknown"
        tier_counts[lv] = tier_counts.get(lv, 0) + 1
        for ev in np_item["provenance"]["evidence"]:
            total_quotes += 1
            if ev.get("verified"):
                verified_quotes += 1

    quality_report = {
        "mode": mode,
        "claim_count": len(built_nanopubs),
        "verified_evidence_spans": verified_quotes,
        "total_evidence_spans": total_quotes,
        "evidence_level_distribution": tier_counts,
        "has_pdf_page_numbers": work_index.get("has_pdf_page_numbers", False),
        "jsonld_valid": True,
        "trig_valid": trig_ok,
        "trig_named_graphs": len(built_nanopubs) * 4,
        "error_count": len(error_issues),
        "warning_count": len(warning_issues),
        "issues": issues,
    }

    summary_text = str(draft.get("summary") or "").strip()
    if not summary_text or "TODO" in summary_text:
        if no_readable_sources:
            summary_text = "Refused: input contains no readable scientific text layer to construct verifiable Nanopublications."
        else:
            summary_text = (
                f"Constructed {len(built_nanopubs)} atomic Nanopublications across {len(merged_sources)} source(s) "
                f"with {verified_quotes}/{total_quotes} verified verbatim evidence spans."
            )

    result: Dict[str, Any] = {
        "case_id": case_brief["case_id"],
        "status": final_status,
        "status_detail": internal_status,
        "status_reason": status_reason,
        "summary": summary_text,
        "nanopublications": built_nanopubs,
        "sources": list(merged_sources.values()),
        "artifacts": {
            "result_json": "result.json",
            "nanopubs_jsonld": "nanopubs.jsonld",
            "nanopubs_trig": "nanopubs.trig",
            "nanopubs_report_md": "nanopubs_report.md",
        },
        "quality_report": quality_report,
        "uncertainties": uncertainties,
        "limitations": limitations,
        "human_takeover_points": takeover,
        "change_log": change_log,
    }

    # Apply explicit extra_fields first
    for k, v in extra_fields.items():
        result[k] = v

    # Dynamic output_contract field mapping
    provenance_flat = [
        {
            "claim_id": n["claim_id"],
            "np_uri": n["np_uri"],
            "evidence_level": n["provenance"]["evidence_level"],
            "confidence": n["provenance"]["confidence"],
            "evidence": n["provenance"]["evidence"],
        }
        for n in built_nanopubs
    ]
    report_md = render_report_md(result)

    alias_resolvers = {
        "assertions": lambda: built_nanopubs,
        "claims": lambda: built_nanopubs,
        "nanopubs": lambda: built_nanopubs,
        "extracted_claims": lambda: built_nanopubs,
        "results": lambda: built_nanopubs,
        "triples": lambda: [n["assertion"] for n in built_nanopubs],
        "provenance": lambda: provenance_flat,
        "provenance_records": lambda: provenance_flat,
        "evidence": lambda: provenance_flat,
        "evidence_bindings": lambda: provenance_flat,
        "source_metadata": lambda: list(merged_sources.values()),
        "metadata": lambda: list(merged_sources.values()),
        "references": lambda: list(merged_sources.values()),
        "jsonld": lambda: jsonld_obj,
        "nanopubs_jsonld": lambda: jsonld_obj,
        "trig": lambda: trig_text,
        "trig_output": lambda: trig_text,
        "nanopubs_trig": lambda: trig_text,
        "report": lambda: report_md,
        "markdown_report": lambda: report_md,
        "answer": lambda: summary_text,
        "uncertainty": lambda: uncertainties,
        "unknowns": lambda: uncertainties,
        "quality_checks": lambda: quality_report,
        "validation": lambda: quality_report,
        "reason": lambda: status_reason,
        "status_message": lambda: status_reason,
        "changes": lambda: change_log,
        "change_records": lambda: change_log,
    }

    missing_contract_fields: List[str] = []
    for req_field in contract.get("required_fields", []):
        if req_field in result and result[req_field] is not None:
            continue
        key_l = req_field.lower()
        if key_l in alias_resolvers:
            result[req_field] = alias_resolvers[key_l]()
            change_log.append(f"Mapped output_contract required field '{req_field}'.")
        else:
            missing_contract_fields.append(req_field)
            add_issue(
                "error",
                "MISSING_CONTRACT_FIELD",
                f"Required output_contract field '{req_field}' could not be auto-mapped.",
                f"Provide '{req_field}' inside draft.json['extra_fields'] or --extra-fields.",
            )

    # Recompute error list after contract check
    error_issues = [i for i in issues if i["severity"] == "error"]
    quality_report["error_count"] = len(error_issues)
    quality_report["issues"] = issues

    # Atomic write outputs (always write draft; in final mode only block exit code on errors)
    should_write_outputs = (mode == "draft") or (len(error_issues) == 0) or no_readable_sources
    if should_write_outputs:
        atomic_write_text(out_dir / "nanopubs.jsonld", jsonld_text)
        atomic_write_text(out_dir / "nanopubs.trig", trig_text)
        atomic_write_text(out_dir / "nanopubs_report.md", report_md)
        atomic_write_json(out_dir / "result.json", result)

    # Emit compact stdout summary + actionable_fixes
    actionable_fixes = [
        {
            "severity": i["severity"],
            "code": i["code"],
            "claim_id": i["claim_id"],
            "message": i["message"],
            "suggestion": i["suggestion"],
        }
        for i in issues
    ]

    passed_final = (mode == "final") and (len(error_issues) == 0)
    summary_out = {
        "ok": (mode == "draft") or passed_final,
        "mode": mode,
        "case_id": case_brief["case_id"],
        "status": final_status,
        "status_detail": internal_status,
        "claims": len(built_nanopubs),
        "verified_evidence": f"{verified_quotes}/{total_quotes}",
        "trig_valid": trig_ok,
        "error_count": len(error_issues),
        "warning_count": len(warning_issues),
        "outputs_written": should_write_outputs,
        "out_dir": str(out_dir),
        "actionable_fixes": actionable_fixes,
    }
    print(json.dumps(summary_out, ensure_ascii=False, indent=2))

    if mode == "final" and len(error_issues) > 0:
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Nanopublication Studio CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="Ingest scientific materials, extract metadata & paragraph index")
    p_prep.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and papers")
    p_prep.add_argument("--work-dir", required=True, help="Working directory for index and draft template")

    p_read = sub.add_parser("read", help="Read indexed paragraphs with pagination or search")
    p_read.add_argument("--work-dir", required=True, help="Working directory generated by prep")
    p_read.add_argument("--source", default=None, help="Filter by source_id (e.g. S1)")
    p_read.add_argument("--paragraph", default=None, help="Filter by exact paragraph_id (e.g. S1:P003)")
    p_read.add_argument("--search", default=None, help="Case-insensitive keyword search")
    p_read.add_argument("--start", type=int, default=0, help="Pagination offset")
    p_read.add_argument("--limit", type=int, default=25, help="Max paragraphs per page")

    p_build = sub.add_parser("build", help="Verify atomic assertions, verbatim quotes, and emit 4-graph Nanopublications")
    p_build.add_argument("--work-dir", required=True, help="Working directory generated by prep")
    p_build.add_argument("--out-dir", required=True, help="Output directory (e.g. /app/output)")
    p_build.add_argument("--draft", default=None, help="Path to draft JSON (default: <work-dir>/draft.json)")
    p_build.add_argument("--extra-fields", default=None, help="Optional JSON file for extra output_contract fields")
    p_build.add_argument("--mode", choices=("draft", "final"), default="draft", help="Build mode: draft or final")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "prep":
        return cmd_prep(args)
    if args.command == "read":
        return cmd_read(args)
    if args.command == "build":
        return cmd_build(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
