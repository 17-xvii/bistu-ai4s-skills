#!/usr/bin/env python3
"""Citation & Reference Management Studio (Writing 04).

Pure Python 3.9+ stdlib deterministic engine for:
- Multi-format bibliography ingestion (BibTeX, RIS, EndNote, CNKI, JSON, plain text)
- Manuscript citation marker extraction (numeric, LaTeX \\cite, author-year, footnote)
- Explainable multi-signal deduplication + do_not_merge anti-false-merge guard
- First-appearance renumbering & bidirectional body/caption/appendix/list sync
- Deterministic GB/T 7714-2015 & APA 7th formatting + clean BibTeX export
- Grounding verification (zero-fabrication, claim-reference audit, missing-field report)
- Dynamic output_contract alignment & atomic result.json publication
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
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from xml.etree import ElementTree as ET


ALLOWED_ALIGNMENT_STATUS = {
    "supported",
    "partially_supported",
    "mismatch",
    "insufficient_metadata",
    "needs_citation",
}
ALLOWED_STYLES = {
    "gbt7714",
    "gbt7714-2015",
    "gbt7714_numeric",
    "gbt7714_author_year",
    "apa7",
    "apa",
    "numeric",
    "footnote",
}
ALLOWED_MARKER_STYLES = {"bracket", "superscript", "author_year", "footnote"}
PREPRINT_VENUES = (
    "arxiv",
    "biorxiv",
    "medrxiv",
    "chemrxiv",
    "ssrn",
    "research square",
    "preprint",
    "osf preprints",
)
REFERENCE_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\d+(?:\.\d+)*\.?\s*)?"
    r"(references|bibliography|works\s+cited|参考文献)\s*[:：]?\s*$",
    re.IGNORECASE,
)
APPENDIX_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(appendix\b|附录)",
    re.IGNORECASE,
)
CAPTION_LINE_RE = re.compile(
    r"^\s*(?:\*{0,2})(?:fig(?:ure)?\.?\s*\d+|table\s*\d+|表\s*\d+|图\s*\d+)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Basic I/O & normalization utilities
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text_safe(path: Path) -> Tuple[str, Optional[str]]:
    """Read UTF-8/GBK text safely, returning (text, warning)."""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            data = path.read_bytes()
            if b"\x00" in data[:4096]:
                return "", f"Binary/null bytes detected in {path.name}; skipped text read."
            text = data.decode(enc)
            warn = None if enc in ("utf-8-sig", "utf-8") else f"Decoded {path.name} with fallback encoding {enc}."
            return text, warn
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            return "", f"Failed to read {path.name}: {exc}"
    return "", f"Unable to decode {path.name} with supported encodings."


def extract_docx_text(path: Path) -> Tuple[str, Optional[str]]:
    """Extract paragraph text from .docx using stdlib zipfile + ElementTree."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paras: List[str] = []
        for p in root.findall(".//w:p", ns):
            texts = [t.text for t in p.findall(".//w:t", ns) if t.text]
            if texts:
                paras.append("".join(texts))
        return "\n\n".join(paras), None
    except Exception as exc:
        return "", f"Failed to parse DOCX {path.name}: {exc}"


def extract_pdf_text(path: Path) -> Tuple[str, Optional[str]]:
    """Gracefully extract text from PDF if pdftotext or pypdf is available."""
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout, None
        except Exception as exc:
            return "", f"pdftotext failed on {path.name}: {exc}"
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        joined = "\n\n".join(pages).strip()
        if joined:
            return joined, None
    except Exception:
        pass
    return "", f"PDF extraction unavailable or empty for {path.name} (no pdftotext/pypdf output)."


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def clean_latex_text(text: str) -> str:
    if not text:
        return ""
    s = text.strip()
    # Unwrap outer braces repeatedly
    while len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        depth = 0
        balanced = True
        for i, ch in enumerate(s):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and i < len(s) - 1:
                    balanced = False
                    break
        if balanced and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    s = s.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_")
    s = re.sub(r"\\['`^\"~=.uvHcdb]\{?([A-Za-z])\}?", r"\1", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"--+", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def normalize_doi(doi: Optional[str]) -> str:
    if not doi:
        return ""
    s = str(doi).strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*[:：]\s*)", "", s, flags=re.IGNORECASE)
    s = s.strip().rstrip(".,;)")
    # Verify rough DOI structure 10.xxxx/...
    m = re.search(r"(10\.\d{4,9}/[^\s,;\"'<>]+)", s)
    return m.group(1).rstrip(".").lower() if m else ""


def extract_arxiv_id(text: str) -> str:
    if not text:
        return ""
    m = re.search(r"arxiv\s*[:/]\s*(\d{4}\.\d{4,5}(?:v\d+)?)", text, re.IGNORECASE)
    if m:
        return f"arXiv:{m.group(1)}"
    m2 = re.search(r"\b(\d{4}\.\d{4,5}(?:v\d+)?)\b", text)
    if m2 and "arxiv" in text.lower():
        return f"arXiv:{m2.group(1)}"
    return ""


def normalize_title(title: Optional[str]) -> str:
    if not title:
        return ""
    s = clean_latex_text(str(title)).lower()
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def title_similarity(t1: str, t2: str) -> float:
    n1 = normalize_title(t1)
    n2 = normalize_title(t2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    seq_ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
    if has_cjk(n1) or has_cjk(n2):
        c1 = re.sub(r"\s+", "", n1)
        c2 = re.sub(r"\s+", "", n2)
        bg1 = {c1[i : i + 2] for i in range(max(1, len(c1) - 1))}
        bg2 = {c2[i : i + 2] for i in range(max(1, len(c2) - 1))}
        jacc = len(bg1 & bg2) / max(1, len(bg1 | bg2))
    else:
        tok1 = set(n1.split())
        tok2 = set(n2.split())
        jacc = len(tok1 & tok2) / max(1, len(tok1 | tok2))
    return round(0.55 * seq_ratio + 0.45 * jacc, 4)


def parse_author_name(raw: str) -> Dict[str, str]:
    """Parse single author string into normalized family/given representation."""
    s = clean_latex_text(raw).strip(" ,.;")
    if not s:
        return {"raw": "", "family": "", "given": "", "norm_key": "", "family_key": "", "is_cjk": False}
    if has_cjk(s):
        compact = re.sub(r"\s+", "", s)
        return {
            "raw": compact,
            "family": compact,
            "given": "",
            "norm_key": compact.lower(),
            "family_key": compact.lower(),
            "is_cjk": True,
        }
    if "," in s:
        parts = [p.strip() for p in s.split(",", 1)]
        family = parts[0]
        given = parts[1] if len(parts) > 1 else ""
    else:
        tokens = s.split()
        if len(tokens) == 1:
            family, given = tokens[0], ""
        elif len(tokens) == 2 and len(tokens[1].replace(".", "")) <= 3 and tokens[1].replace(".", "").isupper():
            # e.g. "SMITH J A" or "Zhang W"
            family, given = tokens[0], tokens[1]
        else:
            family, given = tokens[-1], " ".join(tokens[:-1])
    norm_family = re.sub(r"[^a-z0-9]", "", family.lower())
    initials = "".join(t[0].lower() for t in re.split(r"[\s.-]+", given) if t and t[0].isalpha())
    norm_key = f"{norm_family}_{initials[:1]}" if initials else norm_family
    return {
        "raw": s,
        "family": family,
        "given": given,
        "norm_key": norm_key,
        "family_key": norm_family,
        "is_cjk": False,
    }


def split_authors(raw_authors: Any) -> List[str]:
    if not raw_authors:
        return []
    if isinstance(raw_authors, list):
        out: List[str] = []
        for item in raw_authors:
            if isinstance(item, dict):
                name = item.get("name") or f"{item.get('family', '')}, {item.get('given', '')}".strip(", ")
                if name:
                    out.append(clean_latex_text(name))
            elif item:
                out.extend(split_authors(str(item)))
        return [a for a in out if a and a.lower() not in {"et al", "et al.", "等", "others"}]
    s = clean_latex_text(str(raw_authors))
    if not s:
        return []
    # BibTeX uses " and "
    if re.search(r"\s+and\s+", s, re.IGNORECASE):
        parts = re.split(r"\s+and\s+", s, flags=re.IGNORECASE)
    elif ";" in s or "；" in s:
        parts = re.split(r"[;；]+", s)
    elif "、" in s:
        parts = s.split("、")
    elif has_cjk(s) and ("," in s or "，" in s):
        parts = re.split(r"[,，]+", s)
    else:
        # Distinguish "Smith, J., & Lee, K." vs "John Smith, Jane Lee"
        if "&" in s:
            s = re.sub(r",?\s*&\s*", "; ", s)
            parts = [p.strip() for p in s.split(";")]
        elif s.count(",") >= 2:
            # Check if "Family, Initials, Family2, Initials2"
            chunks = [c.strip() for c in s.split(",") if c.strip()]
            if all(len(chunks[i].replace(".", "").replace(" ", "")) <= 4 for i in range(1, len(chunks), 2)):
                parts = []
                for i in range(0, len(chunks), 2):
                    if i + 1 < len(chunks):
                        parts.append(f"{chunks[i]}, {chunks[i+1]}")
                    else:
                        parts.append(chunks[i])
            else:
                parts = chunks
        else:
            parts = [s]
    cleaned: List[str] = []
    for p in parts:
        p = p.strip(" ,;.")
        p = re.sub(r"^(?:and|&)\s+", "", p, flags=re.IGNORECASE).strip()
        if p and p.lower() not in {"et al", "et al.", "等", "others"}:
            cleaned.append(p)
    return cleaned


def extract_year(raw: Any) -> str:
    if raw is None:
        return ""
    m = re.search(r"\b(19\d{2}|20\d{2})\b", str(raw))
    return m.group(1) if m else ""


def infer_entry_type(raw_type: str, venue: str, title: str, url: str, note: str, doi: str) -> str:
    rt = (raw_type or "").lower().strip()
    combined = f"{venue} {url} {note} {doi}".lower()
    if any(pv in combined for pv in PREPRINT_VENUES) and rt in {"", "misc", "unpublished", "preprint", "gen", "elec", "eb/ol", "article"}:
        # Only mark as preprint if venue itself looks like preprint or no formal journal
        if not venue or any(pv in venue.lower() for pv in PREPRINT_VENUES):
            return "preprint"
    if rt in {"article", "jour", "journal", "j"}:
        return "article"
    if rt in {"inproceedings", "conference", "conf", "cpaper", "c", "proceedings"}:
        return "inproceedings"
    if rt in {"book", "m", "monograph"}:
        return "book"
    if rt in {"phdthesis", "mastersthesis", "thesis", "thes", "d"}:
        return "thesis"
    if rt in {"techreport", "report", "rprt", "r"}:
        return "report"
    if rt in {"misc", "online", "elec", "eb/ol", "webpage"}:
        return "preprint" if any(pv in combined for pv in PREPRINT_VENUES) else "online"
    if "[j]" in title.lower():
        return "article"
    if "[c]" in title.lower():
        return "inproceedings"
    if "[m]" in title.lower():
        return "book"
    if "[d]" in title.lower():
        return "thesis"
    if any(k in (venue or "").lower() for k in ("proceedings", "conference", "symposium", "workshop", "neurips", "icml", "iclr", "acl", "emnlp", "cvpr", "aaai")):
        return "inproceedings"
    return "article" if venue else "misc"


def make_record(
    source_file: str,
    source_format: str,
    local_index: int,
    raw_key: str,
    entry_type: str,
    title: str,
    authors: List[str],
    year: str,
    venue: str = "",
    volume: str = "",
    issue: str = "",
    pages: str = "",
    doi: str = "",
    url: str = "",
    publisher: str = "",
    abstract: str = "",
    note: str = "",
    raw_text: str = "",
) -> Dict[str, Any]:
    clean_title = clean_latex_text(title)
    # Strip trailing GB/T type marker like [J] from title if present
    clean_title = re.sub(r"\s*\[(?:J|C|M|D|R|EB/OL|J/OL|N|S|P)\]\s*$", "", clean_title, flags=re.IGNORECASE).strip(" .")
    norm_doi = normalize_doi(doi)
    if not norm_doi and url:
        norm_doi = normalize_doi(url)
    if not norm_doi and raw_text:
        norm_doi = normalize_doi(raw_text)
    clean_venue = clean_latex_text(venue).strip(" .")
    norm_type = infer_entry_type(entry_type, clean_venue, title, url, note, norm_doi)
    arxiv_id = extract_arxiv_id(f"{clean_venue} {url} {note} {raw_text} {norm_doi}")
    parsed_authors = [parse_author_name(a) for a in authors if a and a.strip()]
    rec_id = f"src_{Path(source_file).stem}_{local_index:03d}"
    return {
        "record_id": rec_id,
        "source_file": source_file,
        "source_format": source_format,
        "original_key": raw_key.strip() if raw_key else "",
        "entry_type": norm_type,
        "title": clean_title,
        "authors": [a["raw"] for a in parsed_authors],
        "authors_parsed": parsed_authors,
        "year": extract_year(year),
        "venue": clean_venue,
        "volume": clean_latex_text(volume),
        "issue": clean_latex_text(issue),
        "pages": re.sub(r"--+", "-", clean_latex_text(pages)),
        "doi": norm_doi,
        "url": url.strip() if url else "",
        "publisher": clean_latex_text(publisher),
        "abstract": clean_latex_text(abstract),
        "note": clean_latex_text(note),
        "preprint_id": arxiv_id,
        "raw_text": raw_text[:600],
    }


# ---------------------------------------------------------------------------
# Multi-format bibliography parsers
# ---------------------------------------------------------------------------


def parse_bibtex(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    # Strip line comments outside strings roughly
    pos = 0
    n = len(text)
    idx = 0
    while pos < n:
        at = text.find("@", pos)
        if at == -1:
            break
        m = re.match(r"@([A-Za-z]+)\s*([{(])", text[at:])
        if not m:
            pos = at + 1
            continue
        etype = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        start_body = at + m.end()
        if etype in {"comment", "preamble", "string"}:
            # Skip balanced block
            depth = 1
            i = start_body
            while i < n and depth > 0:
                if text[i] == open_ch:
                    depth += 1
                elif text[i] == close_ch:
                    depth -= 1
                i += 1
            pos = i
            continue
        depth = 1
        i = start_body
        in_quote = False
        while i < n and depth > 0:
            ch = text[i]
            if ch == '"' and (i == 0 or text[i - 1] != "\\"):
                in_quote = not in_quote
            elif not in_quote:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
            i += 1
        if depth != 0:
            warnings.append(f"Truncated/unclosed BibTeX entry near offset {at} in {source_file}.")
            body = text[start_body:]
            pos = n
        else:
            body = text[start_body : i - 1]
            pos = i
        comma = body.find(",")
        if comma == -1:
            warnings.append(f"Malformed BibTeX entry without comma in {source_file}: {body[:60]!r}")
            continue
        key = body[:comma].strip()
        fields_str = body[comma + 1 :]
        fields: Dict[str, str] = {}
        fp = 0
        fn = len(fields_str)
        while fp < fn:
            while fp < fn and fields_str[fp] in " \t\r\n,":
                fp += 1
            if fp >= fn:
                break
            fm = re.match(r"([A-Za-z0-9_:-]+)\s*=\s*", fields_str[fp:])
            if not fm:
                # Skip to next comma or newline
                nxt = fields_str.find("\n", fp)
                fp = nxt + 1 if nxt != -1 else fn
                continue
            fname = fm.group(1).lower()
            fp += fm.end()
            if fp >= fn:
                break
            val_parts: List[str] = []
            while fp < fn:
                while fp < fn and fields_str[fp] in " \t\r\n":
                    fp += 1
                if fp >= fn:
                    break
                ch = fields_str[fp]
                if ch == "{":
                    d = 1
                    j = fp + 1
                    while j < fn and d > 0:
                        if fields_str[j] == "{":
                            d += 1
                        elif fields_str[j] == "}":
                            d -= 1
                        j += 1
                    val_parts.append(fields_str[fp + 1 : j - 1 if d == 0 else j])
                    fp = j
                elif ch == '"':
                    j = fp + 1
                    while j < fn:
                        if fields_str[j] == '"' and fields_str[j - 1] != "\\":
                            break
                        j += 1
                    val_parts.append(fields_str[fp + 1 : j])
                    fp = j + 1
                else:
                    j = fp
                    while j < fn and fields_str[j] not in ",\r\n#":
                        j += 1
                    val_parts.append(fields_str[fp:j].strip())
                    fp = j
                while fp < fn and fields_str[fp] in " \t\r\n":
                    fp += 1
                if fp < fn and fields_str[fp] == "#":
                    fp += 1
                    continue
                break
            fields[fname] = " ".join(p for p in val_parts if p).strip()
        if not fields.get("title") and not fields.get("author"):
            warnings.append(f"BibTeX entry '{key}' in {source_file} missing both title and author; skipped.")
            continue
        idx += 1
        venue = fields.get("journal") or fields.get("booktitle") or fields.get("howpublished") or fields.get("school") or fields.get("institution") or ""
        if not venue and fields.get("eprint"):
            venue = f"{fields.get('archiveprefix', 'arXiv')}:{fields['eprint']}"
        note = fields.get("note", "")
        if fields.get("eprint") and fields["eprint"] not in note:
            note = f"{note} arXiv:{fields['eprint']}".strip()
        records.append(
            make_record(
                source_file=source_file,
                source_format="bibtex",
                local_index=idx,
                raw_key=key,
                entry_type=etype,
                title=fields.get("title", ""),
                authors=split_authors(fields.get("author", "")),
                year=fields.get("year", ""),
                venue=venue,
                volume=fields.get("volume", ""),
                issue=fields.get("number") or fields.get("issue", ""),
                pages=fields.get("pages", ""),
                doi=fields.get("doi", ""),
                url=fields.get("url", ""),
                publisher=fields.get("publisher", ""),
                abstract=fields.get("abstract", ""),
                note=note,
                raw_text=text[at:pos][:500],
            )
        )
    return records, warnings


def parse_ris(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    current: Dict[str, List[str]] = {}
    last_tag: Optional[str] = None
    idx = 0

    def flush() -> None:
        nonlocal idx, current
        if not current:
            return
        title = " ".join(current.get("TI") or current.get("T1") or current.get("CT") or [])
        authors = current.get("AU", []) + current.get("A1", [])
        if not title and not authors:
            current = {}
            return
        idx += 1
        sp = (current.get("SP") or [""])[0]
        ep = (current.get("EP") or [""])[0]
        pages = f"{sp}-{ep}" if sp and ep else sp
        venue = (current.get("JF") or current.get("JO") or current.get("T2") or current.get("JA") or [""])[0]
        year = (current.get("PY") or current.get("Y1") or current.get("DA") or [""])[0]
        doi = (current.get("DO") or [""])[0]
        url = (current.get("UR") or [""])[0]
        key = (current.get("ID") or current.get("AN") or [f"ris_{idx}"])[0]
        records.append(
            make_record(
                source_file=source_file,
                source_format="ris",
                local_index=idx,
                raw_key=key,
                entry_type=(current.get("TY") or ["JOUR"])[0],
                title=title,
                authors=split_authors(authors),
                year=year,
                venue=venue,
                volume=(current.get("VL") or [""])[0],
                issue=(current.get("IS") or [""])[0],
                pages=pages,
                doi=doi,
                url=url,
                publisher=(current.get("PB") or [""])[0],
                abstract=" ".join(current.get("AB") or current.get("N2") or []),
                note=" ".join(current.get("N1") or []),
            )
        )
        current = {}

    for line in text.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "ER":
                flush()
                last_tag = None
                continue
            if tag == "TY" and current:
                flush()
            current.setdefault(tag, []).append(val)
            last_tag = tag
        elif last_tag and line.strip():
            current[last_tag][-1] = f"{current[last_tag][-1]} {line.strip()}".strip()
    flush()
    return records, warnings


def parse_endnote_or_cnki(text: str, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    idx = 0
    if re.search(r"^%[0ATJDVNP]", text, re.MULTILINE):
        current: Dict[str, List[str]] = {}
        for line in text.splitlines() + [""]:
            m = re.match(r"^%([A-Za-z0-9])\s+(.*)$", line.strip())
            if m:
                current.setdefault(m.group(1), []).append(m.group(2).strip())
            elif not line.strip() and current:
                title = " ".join(current.get("T", []))
                authors = current.get("A", [])
                if title or authors:
                    idx += 1
                    records.append(
                        make_record(
                            source_file=source_file,
                            source_format="endnote",
                            local_index=idx,
                            raw_key=(current.get("F") or [f"enw_{idx}"])[0],
                            entry_type=(current.get("0") or ["article"])[0],
                            title=title,
                            authors=split_authors(authors),
                            year=(current.get("D") or [""])[0],
                            venue=(current.get("J") or current.get("B") or [""])[0],
                            volume=(current.get("V") or [""])[0],
                            issue=(current.get("N") or [""])[0],
                            pages=(current.get("P") or [""])[0],
                            doi=(current.get("R") or [""])[0],
                            url=(current.get("U") or [""])[0],
                            abstract=" ".join(current.get("X", [])),
                        )
                    )
                current = {}
        return records, warnings

    # CNKI NoteFirst / RefWorks-like text blocks ("Title-题名:" etc.)
    if re.search(r"(?:Title-题名|Author-作者|Source-文献来源)\s*[:：]", text):
        blocks = re.split(r"\n\s*\n+", text.strip())
        for blk in blocks:
            kv: Dict[str, str] = {}
            for line in blk.splitlines():
                m = re.match(r"^([^:：]+)\s*[:：]\s*(.+)$", line.strip())
                if m:
                    kv[m.group(1).strip().lower()] = m.group(2).strip()
            title = kv.get("title-题名") or kv.get("题名") or kv.get("title") or ""
            authors = kv.get("author-作者") or kv.get("作者") or kv.get("author") or ""
            if not title and not authors:
                continue
            idx += 1
            records.append(
                make_record(
                    source_file=source_file,
                    source_format="cnki",
                    local_index=idx,
                    raw_key=f"cnki_{idx}",
                    entry_type=kv.get("srctype-文献类型", "article"),
                    title=title,
                    authors=split_authors(authors),
                    year=kv.get("year-年") or kv.get("年") or kv.get("year") or "",
                    venue=kv.get("source-文献来源") or kv.get("文献来源") or kv.get("journal") or "",
                    volume=kv.get("volume-卷") or kv.get("卷") or "",
                    issue=kv.get("period-期") or kv.get("期") or "",
                    pages=kv.get("pagecount-页码") or kv.get("页码") or kv.get("pages") or "",
                    doi=kv.get("doi") or "",
                    abstract=kv.get("summary-摘要") or kv.get("摘要") or "",
                )
            )
    return records, warnings


def parse_json_bib(data: Any, source_file: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    items: List[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for k in ("references", "bibliography", "entries", "items", "records", "literature", "papers"):
            if isinstance(data.get(k), list):
                items = data[k]
                break
    idx = 0
    for item in items:
        if isinstance(item, str):
            sub, sub_w = parse_plain_reference_list(item, source_file, start_index=idx)
            records.extend(sub)
            warnings.extend(sub_w)
            idx += len(sub)
            continue
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("TI") or "")
        authors = split_authors(item.get("authors") or item.get("author") or item.get("AU") or [])
        if not title and not authors:
            continue
        idx += 1
        key = str(item.get("id") or item.get("key") or item.get("cite_key") or item.get("ref_id") or f"json_{idx}")
        records.append(
            make_record(
                source_file=source_file,
                source_format="json",
                local_index=idx,
                raw_key=key,
                entry_type=str(item.get("type") or item.get("entry_type") or ""),
                title=title,
                authors=authors,
                year=str(item.get("year") or item.get("issued") or item.get("date") or ""),
                venue=str(item.get("journal") or item.get("venue") or item.get("booktitle") or item.get("container-title") or ""),
                volume=str(item.get("volume") or ""),
                issue=str(item.get("issue") or item.get("number") or ""),
                pages=str(item.get("pages") or item.get("page") or ""),
                doi=str(item.get("doi") or item.get("DOI") or ""),
                url=str(item.get("url") or item.get("URL") or ""),
                publisher=str(item.get("publisher") or ""),
                abstract=str(item.get("abstract") or ""),
                note=str(item.get("note") or ""),
                raw_text=json.dumps(item, ensure_ascii=False)[:500],
            )
        )
    return records, warnings


def parse_plain_reference_list(text: str, source_file: str, start_index: int = 0) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse numbered or line-by-line plain-text reference entries."""
    records: List[Dict[str, Any]] = []
    warnings: List[str] = []
    idx = start_index
    # Split into logical entries
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    entries: List[Tuple[str, str]] = []
    for ln in lines:
        if REFERENCE_HEADING_RE.match(ln):
            continue
        m_num = re.match(r"^(?:\[(\d+)\]|(\d+)\.|(\d+)\))\s+(.+)$", ln)
        if m_num:
            num_key = m_num.group(1) or m_num.group(2) or m_num.group(3)
            entries.append((num_key, m_num.group(4).strip()))
        elif entries and not re.search(r"\b(19|20)\d{2}\b", ln) and len(ln) < 120:
            # Continuation line
            prev_k, prev_v = entries[-1]
            entries[-1] = (prev_k, f"{prev_v} {ln}")
        elif re.search(r"\b(19|20)\d{2}\b", ln) and len(ln) >= 20:
            entries.append((str(len(entries) + 1), ln))

    for num_key, body in entries:
        doi = normalize_doi(body)
        url_m = re.search(r"https?://\S+", body)
        url = url_m.group(0).rstrip(".,)") if url_m else ""
        body_clean = re.sub(r"(?:https?://(?:dx\.)?doi\.org/|doi\s*[:：]\s*)10\.\d{4,9}/\S+", "", body, flags=re.IGNORECASE).strip()
        year = extract_year(body_clean)

        # Pattern 1: GB/T 7714 style: Authors. Title[J]. Journal, Year, Vol(Issue): Pages.
        m_gb = re.match(
            r"^(?P<authors>.+?)\.\s*(?P<title>.+?)\s*\[(?P<type>[A-Za-z/]+)\]\.\s*(?P<rest>.+)$",
            body_clean,
        )
        if m_gb:
            authors = split_authors(m_gb.group("authors"))
            title = m_gb.group("title").strip()
            etype = m_gb.group("type")
            rest = m_gb.group("rest").strip()
            venue = rest.split(",")[0].strip() if "," in rest else rest.split(".")[0].strip()
            vol, iss, pages = "", "", ""
            m_vip = re.search(r",\s*(?:19|20)\d{2}\s*,\s*(\d+)(?:\(([^)]+)\))?\s*[:：]\s*([0-9eE]+[-–—][0-9eE]+|\d+)", rest)
            if m_vip:
                vol, iss, pages = m_vip.group(1) or "", m_vip.group(2) or "", (m_vip.group(3) or "").replace("–", "-").replace("—", "-")
            else:
                m_p = re.search(r"[:：]\s*(\d+[-–—]\d+|\d+)\b", rest)
                if m_p:
                    pages = m_p.group(1).replace("–", "-").replace("—", "-")
            idx += 1
            records.append(
                make_record(
                    source_file=source_file,
                    source_format="plain_text",
                    local_index=idx,
                    raw_key=num_key,
                    entry_type=etype,
                    title=title,
                    authors=authors,
                    year=year,
                    venue=venue,
                    volume=vol,
                    issue=iss,
                    pages=pages,
                    doi=doi,
                    url=url,
                    raw_text=body,
                )
            )
            continue

        # Pattern 2: APA style: Authors (2024). Title. Journal, Vol(Issue), Pages.
        m_apa = re.match(r"^(?P<authors>.+?)\s*\((?P<year>(?:19|20)\d{2}[a-z]?)\)\.\s*(?P<rest>.+)$", body_clean)
        if m_apa:
            authors = split_authors(m_apa.group("authors"))
            year = extract_year(m_apa.group("year"))
            rest = m_apa.group("rest")
            parts = [p.strip() for p in re.split(r"\.\s+", rest, maxsplit=1)]
            title = parts[0]
            tail = parts[1] if len(parts) > 1 else ""
            venue = tail.split(",")[0].strip("*_ ") if tail else ""
            vol, iss, pages = "", "", ""
            m_v = re.search(r",\s*\*?(\d+)\*?(?:\(([^)]+)\))?(?:,\s*([0-9eE]+[-–—][0-9eE]+|\d+))?", tail)
            if m_v:
                vol, iss, pages = m_v.group(1) or "", m_v.group(2) or "", (m_v.group(3) or "").replace("–", "-")
            idx += 1
            records.append(
                make_record(
                    source_file=source_file,
                    source_format="plain_text",
                    local_index=idx,
                    raw_key=num_key,
                    entry_type="article",
                    title=title,
                    authors=authors,
                    year=year,
                    venue=venue,
                    volume=vol,
                    issue=iss,
                    pages=pages,
                    doi=doi,
                    url=url,
                    raw_text=body,
                )
            )
            continue

        # Pattern 3: Generic "Authors. Title. Venue, Year..."
        parts = [p.strip() for p in re.split(r"\.\s+", body_clean) if p.strip()]
        if len(parts) >= 2:
            idx += 1
            authors = split_authors(parts[0])
            title = parts[1]
            tail = ". ".join(parts[2:])
            venue = tail.split(",")[0].strip() if tail else ""
            pages = ""
            m_p = re.search(r"(?:pp\.?|[:：])\s*(\d+[-–—]\d+)", tail, re.IGNORECASE)
            if m_p:
                pages = m_p.group(1).replace("–", "-")
            records.append(
                make_record(
                    source_file=source_file,
                    source_format="plain_text",
                    local_index=idx,
                    raw_key=num_key,
                    entry_type="article",
                    title=title,
                    authors=authors,
                    year=year,
                    venue=venue,
                    pages=pages,
                    doi=doi,
                    url=url,
                    raw_text=body,
                )
            )
        else:
            warnings.append(f"Unparsed plain reference line in {source_file}: {body[:80]}")
    return records, warnings


# ---------------------------------------------------------------------------
# Deduplication & do_not_merge engine
# ---------------------------------------------------------------------------


def author_overlap(rec_a: Dict[str, Any], rec_b: Dict[str, Any]) -> Tuple[float, List[str], bool]:
    """Return (overlap_ratio, shared_family_names, same_first_author)."""
    pa = rec_a.get("authors_parsed") or []
    pb = rec_b.get("authors_parsed") or []
    if not pa or not pb:
        return 0.0, [], False
    fa = [a.get("family_key") or a.get("norm_key") for a in pa if a.get("family_key") or a.get("norm_key")]
    fb = [b.get("family_key") or b.get("norm_key") for b in pb if b.get("family_key") or b.get("norm_key")]
    if not fa or not fb:
        return 0.0, [], False
    sa, sb = set(fa), set(fb)
    shared = sorted(sa & sb)
    ratio = len(shared) / max(1, min(len(sa), len(sb)))
    same_first = fa[0] == fb[0]
    return round(ratio, 4), shared, same_first


def record_quality_score(rec: Dict[str, Any]) -> int:
    score = 0
    if rec["entry_type"] in {"article", "inproceedings", "book"}:
        score += 30
    elif rec["entry_type"] == "preprint":
        score += 5
    if rec.get("doi"):
        score += 20
        if "arxiv" not in rec["doi"]:
            score += 8
    if rec.get("venue"):
        score += 10
    if rec.get("year"):
        score += 8
    if rec.get("volume"):
        score += 5
    if rec.get("issue"):
        score += 3
    if rec.get("pages"):
        score += 6
    if rec.get("abstract"):
        score += 6
    if rec.get("authors"):
        score += min(6, len(rec["authors"]) * 2)
    return score


def deduplicate_records(
    records: List[Dict[str, Any]],
    manual_merges: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Deterministic multi-signal deduplication with explainable reasons & do_not_merge guard."""
    n = len(records)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    pair_reasons: Dict[Tuple[int, int], Dict[str, Any]] = {}
    do_not_merge: List[Dict[str, Any]] = []
    do_not_merge_pairs: Set[Tuple[str, str]] = set()

    for i in range(n):
        for j in range(i + 1, n):
            ra, rb = records[i], records[j]
            doi_a, doi_b = ra.get("doi", ""), rb.get("doi", "")
            sim = title_similarity(ra.get("title", ""), rb.get("title", ""))
            ov, shared_authors, same_first = author_overlap(ra, rb)
            ya, yb = ra.get("year", ""), rb.get("year", "")
            year_diff = abs(int(ya) - int(yb)) if (ya.isdigit() and yb.isdigit()) else None

            # Case 1: Exact normalized DOI match
            if doi_a and doi_b and doi_a == doi_b:
                union(i, j)
                pair_reasons[(i, j)] = {
                    "pair": [ra["record_id"], rb["record_id"]],
                    "rule": "exact_doi_match",
                    "doi": doi_a,
                    "title_similarity": sim,
                    "author_overlap": ov,
                    "explanation": f"Identical normalized DOI ({doi_a}).",
                }
                continue

            # Case 2: Both have DIFFERENT non-empty DOIs -> never auto-merge
            distinct_dois = bool(doi_a and doi_b and doi_a != doi_b)
            # Exception: arXiv DOI (10.48550/arxiv...) vs publisher DOI with nearly identical title & authors
            arxiv_vs_pub = (
                distinct_dois
                and (("10.48550/arxiv" in doi_a) != ("10.48550/arxiv" in doi_b))
                and sim >= 0.85
                and (ov >= 0.5 or same_first)
            )
            if distinct_dois and not arxiv_vs_pub:
                if same_first or ov >= 0.5 or sim >= 0.5:
                    key_pair = tuple(sorted([ra["record_id"], rb["record_id"]]))
                    do_not_merge_pairs.add(key_pair)
                    do_not_merge.append(
                        {
                            "record_ids": [ra["record_id"], rb["record_id"]],
                            "titles": [ra["title"], rb["title"]],
                            "years": [ya, yb],
                            "dois": [doi_a, doi_b],
                            "shared_authors": shared_authors,
                            "title_similarity": sim,
                            "reason": "distinct_dois_different_publications",
                            "explanation": f"Shared author(s) {shared_authors} but distinct DOIs ({doi_a} vs {doi_b}); must NOT merge.",
                        }
                    )
                continue

            # Case 3: Preprint vs Published version
            is_preprint_pair = (ra["entry_type"] == "preprint") != (rb["entry_type"] == "preprint")
            if (is_preprint_pair or arxiv_vs_pub) and sim >= 0.82 and (ov >= 0.5 or same_first) and (year_diff is None or year_diff <= 3):
                union(i, j)
                pair_reasons[(i, j)] = {
                    "pair": [ra["record_id"], rb["record_id"]],
                    "rule": "preprint_to_published_match",
                    "title_similarity": sim,
                    "author_overlap": ov,
                    "explanation": f"Preprint and published edition match (title_sim={sim}, author_overlap={ov}); retain published version metadata and preserve preprint trace.",
                }
                continue

            # Case 4: Normalized title + author + year match
            if sim >= 0.88 and (ov >= 0.5 or same_first or (not ra["authors"] or not rb["authors"])) and (year_diff is None or year_diff <= 1):
                union(i, j)
                pair_reasons[(i, j)] = {
                    "pair": [ra["record_id"], rb["record_id"]],
                    "rule": "normalized_title_author_year_match",
                    "title_similarity": sim,
                    "author_overlap": ov,
                    "explanation": f"High normalized title similarity ({sim}) with compatible authors (overlap={ov}) and year ({ya or '?'} vs {yb or '?'}).",
                }
                continue

            # Case 5: Anti-false-merge guard: same author(s) but clearly different papers
            if (same_first or ov >= 0.5) and sim < 0.78:
                key_pair = tuple(sorted([ra["record_id"], rb["record_id"]]))
                if key_pair not in do_not_merge_pairs:
                    do_not_merge_pairs.add(key_pair)
                    reason = "same_author_different_title_and_year" if (year_diff and year_diff > 0) else "same_author_different_title"
                    do_not_merge.append(
                        {
                            "record_ids": [ra["record_id"], rb["record_id"]],
                            "titles": [ra["title"], rb["title"]],
                            "years": [ya, yb],
                            "dois": [doi_a, doi_b],
                            "shared_authors": shared_authors,
                            "title_similarity": sim,
                            "reason": reason,
                            "explanation": f"Same author(s) {shared_authors} with low title similarity ({sim}); distinct works, do NOT merge.",
                        }
                    )

    # Apply agent-confirmed manual merges (e.g. bilingual Chinese/English versions) with safety checks
    erroneous_merges: List[Dict[str, Any]] = []
    rec_id_to_idx = {r["record_id"]: idx for idx, r in enumerate(records)}
    orig_key_to_idxs: Dict[str, List[int]] = {}
    for idx, r in enumerate(records):
        if r.get("original_key"):
            orig_key_to_idxs.setdefault(r["original_key"], []).append(idx)

    for mm in manual_merges or []:
        ids = mm.get("record_ids") or []
        basis = str(mm.get("reason") or mm.get("basis") or "").strip()
        resolved_idxs: List[int] = []
        for token in ids:
            if token in rec_id_to_idx:
                resolved_idxs.append(rec_id_to_idx[token])
            elif token in orig_key_to_idxs:
                resolved_idxs.extend(orig_key_to_idxs[token])
        resolved_idxs = sorted(set(resolved_idxs))
        if len(resolved_idxs) < 2:
            continue
        # Validate every pair against do_not_merge guard
        blocked = False
        for a_pos in range(len(resolved_idxs)):
            for b_pos in range(a_pos + 1, len(resolved_idxs)):
                ia, ib = resolved_idxs[a_pos], resolved_idxs[b_pos]
                ra, rb = records[ia], records[ib]
                key_pair = tuple(sorted([ra["record_id"], rb["record_id"]]))
                same_doi = bool(ra["doi"] and rb["doi"] and ra["doi"] == rb["doi"])
                bilingual_pair = has_cjk(ra["title"]) != has_cjk(rb["title"])
                if key_pair in do_not_merge_pairs and not same_doi:
                    # Allow only if genuinely bilingual edition with explicit bilingual justification & non-conflicting DOIs
                    distinct_non_arxiv_doi = bool(
                        ra["doi"] and rb["doi"] and ra["doi"] != rb["doi"]
                        and "10.48550/arxiv" not in ra["doi"]
                        and "10.48550/arxiv" not in rb["doi"]
                    )
                    if distinct_non_arxiv_doi or not (bilingual_pair and ("bilingual" in basis.lower() or "中英文" in basis or "双语" in basis)):
                        blocked = True
                        erroneous_merges.append(
                            {
                                "record_ids": [ra["record_id"], rb["record_id"]],
                                "titles": [ra["title"], rb["title"]],
                                "reason": "Attempted manual merge violates do_not_merge anti-false-merge guard (same author, distinct works or conflicting DOIs).",
                                "submitted_basis": basis,
                            }
                        )
        if not blocked:
            first = resolved_idxs[0]
            for other in resolved_idxs[1:]:
                union(first, other)
                pair_reasons[(min(first, other), max(first, other))] = {
                    "pair": [records[first]["record_id"], records[other]["record_id"]],
                    "rule": "agent_verified_manual_merge",
                    "explanation": basis or "Verified manual duplicate merge.",
                }

    # Build canonical entries
    clusters: Dict[int, List[int]] = OrderedDict()
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)

    canonical_entries: List[Dict[str, Any]] = []
    merged_groups: List[Dict[str, Any]] = []
    key_to_canonical: Dict[str, str] = {}
    used_cids: Set[str] = set()

    for c_idx, member_idxs in enumerate(clusters.values(), start=1):
        members = [records[i] for i in member_idxs]
        # Pick highest quality record as primary
        members_sorted = sorted(members, key=lambda r: (-record_quality_score(r), r["record_id"]))
        primary = dict(members_sorted[0])
        # Build stable human-friendly canonical_id
        first_fam = ""
        if primary["authors_parsed"]:
            first_fam = primary["authors_parsed"][0].get("family_key") or primary["authors_parsed"][0].get("norm_key") or ""
        first_fam_ascii = re.sub(r"[^a-z0-9]", "", first_fam.lower())
        base_cid = f"{first_fam_ascii or 'ref'}{primary['year'] or 'nd'}"
        cid = base_cid
        suffix_ord = ord("a")
        while cid in used_cids:
            cid = f"{base_cid}_{chr(suffix_ord)}"
            suffix_ord += 1
        used_cids.add(cid)

        # Safely backfill missing fields from merged duplicates (never fabricate)
        field_sources: Dict[str, str] = {}
        for f in ("title", "venue", "year", "volume", "issue", "pages", "doi", "url", "publisher", "abstract", "note"):
            if primary.get(f):
                field_sources[f] = primary["record_id"]
            else:
                for m in members_sorted[1:]:
                    if m.get(f):
                        primary[f] = m[f]
                        field_sources[f] = m["record_id"]
                        break
        if not primary.get("authors"):
            for m in members_sorted[1:]:
                if m.get("authors"):
                    primary["authors"] = m["authors"]
                    primary["authors_parsed"] = m["authors_parsed"]
                    field_sources["authors"] = m["record_id"]
                    break
        else:
            field_sources["authors"] = primary["record_id"]

        alt_titles = []
        preprint_ids = []
        aliases: List[str] = []
        source_record_ids = []
        for m in members_sorted:
            source_record_ids.append(m["record_id"])
            if m.get("title") and m["title"] != primary["title"] and m["title"] not in alt_titles:
                alt_titles.append(m["title"])
            if m.get("preprint_id") and m["preprint_id"] not in preprint_ids:
                preprint_ids.append(m["preprint_id"])
            for alias in (m["record_id"], m.get("original_key", "")):
                if alias and alias not in aliases:
                    aliases.append(alias)
                    key_to_canonical.setdefault(alias, cid)
            if m.get("doi"):
                key_to_canonical.setdefault(m["doi"], cid)

        missing_fields = audit_missing_fields(primary)
        entry = {
            "canonical_id": cid,
            "entry_type": primary["entry_type"],
            "title": primary["title"],
            "alt_titles": alt_titles,
            "authors": primary["authors"],
            "authors_parsed": primary["authors_parsed"],
            "year": primary["year"],
            "venue": primary["venue"],
            "volume": primary["volume"],
            "issue": primary["issue"],
            "pages": primary["pages"],
            "doi": primary["doi"],
            "url": primary["url"],
            "publisher": primary["publisher"],
            "abstract": primary["abstract"],
            "note": primary["note"],
            "preprint_ids": preprint_ids,
            "source_record_ids": source_record_ids,
            "aliases": aliases,
            "field_sources": field_sources,
            "missing_fields": missing_fields,
        }
        canonical_entries.append(entry)

        if len(member_idxs) > 1:
            reasons = []
            for a_p in range(len(member_idxs)):
                for b_p in range(a_p + 1, len(member_idxs)):
                    pair_k = (min(member_idxs[a_p], member_idxs[b_p]), max(member_idxs[a_p], member_idxs[b_p]))
                    if pair_k in pair_reasons:
                        reasons.append(pair_reasons[pair_k])
            merged_groups.append(
                {
                    "canonical_id": cid,
                    "kept_record_id": primary["record_id"],
                    "merged_record_ids": source_record_ids,
                    "canonical_title": primary["title"],
                    "alt_titles": alt_titles,
                    "preprint_ids": preprint_ids,
                    "merge_evidence": reasons,
                }
            )

    return {
        "canonical_entries": canonical_entries,
        "merged_groups": merged_groups,
        "do_not_merge": do_not_merge,
        "erroneous_merges": erroneous_merges,
        "key_to_canonical": key_to_canonical,
    }


def audit_missing_fields(entry: Dict[str, Any]) -> List[str]:
    missing: List[str] = []
    if not entry.get("authors"):
        missing.append("authors")
    if not entry.get("title"):
        missing.append("title")
    if not entry.get("year"):
        missing.append("year")
    etype = entry.get("entry_type", "article")
    if etype == "article":
        if not entry.get("venue"):
            missing.append("journal")
        if not entry.get("volume"):
            missing.append("volume")
        if not entry.get("pages"):
            missing.append("pages")
        if not entry.get("doi"):
            missing.append("doi")
    elif etype == "inproceedings":
        if not entry.get("venue"):
            missing.append("booktitle")
        if not entry.get("pages"):
            missing.append("pages")
        if not entry.get("doi"):
            missing.append("doi")
    elif etype == "book":
        if not entry.get("publisher"):
            missing.append("publisher")
    elif etype == "preprint":
        if not entry.get("doi") and not entry.get("preprint_ids") and not entry.get("preprint_id") and not entry.get("url"):
            missing.append("doi_or_preprint_id")
    return missing


# ---------------------------------------------------------------------------
# Manuscript parsing & citation marker extraction
# ---------------------------------------------------------------------------


def split_manuscript_sections(text: str) -> Tuple[str, str, int]:
    """Split manuscript into (body_text, existing_references_text, ref_heading_line_idx)."""
    lines = text.splitlines()
    ref_idx = -1
    for i, ln in enumerate(lines):
        if REFERENCE_HEADING_RE.match(ln):
            ref_idx = i
            break
    if ref_idx == -1:
        return text, "", -1
    body = "\n".join(lines[:ref_idx]).rstrip()
    refs = "\n".join(lines[ref_idx:]).strip()
    return body, refs, ref_idx


def expand_numeric_group(spec: str) -> List[str]:
    tokens: List[str] = []
    for part in re.split(r"[,，;；\s]+", spec.strip()):
        part = part.strip()
        if not part:
            continue
        m_rng = re.match(r"^(\d+)\s*[-–—~]\s*(\d+)$", part)
        if m_rng:
            a, b = int(m_rng.group(1)), int(m_rng.group(2))
            if a <= b and (b - a) <= 50:
                tokens.extend(str(x) for x in range(a, b + 1))
            else:
                tokens.extend([str(a), str(b)])
        elif part.isdigit():
            tokens.append(part)
    return tokens


# Combined regex for manuscript citation markers
CITATION_MARKER_RE = re.compile(
    r"(?P<canonical>\[@[A-Za-z0-9_.:;-]+(?:\s*;\s*@[A-Za-z0-9_.:;-]+)*\])"
    r"|(?P<latex>\\cite(?:p|t|alp|alt|author|year)?\*?(?:\[[^\]]*\])*\{([^}]+)\})"
    r"|(?P<footnote>\[\^([A-Za-z0-9_-]+)\])"
    r"|(?P<sup_num>\^\[(\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,，]\s*\d+(?:\s*[-–—]\s*\d+)?)*)\]\^)"
    r"|(?P<num>\[(\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,，]\s*\d+(?:\s*[-–—]\s*\d+)?)*)\])"
    r"|(?P<ay>[（(]([^()（）]{2,120}?(?:19|20)\d{2}[a-z]?(?:\s*[;；]\s*[^()（）]{2,120}?(?:19|20)\d{2}[a-z]?)*)[）)])"
)


def looks_like_author_year_inner(inner: str) -> bool:
    """Distinguish real (Author, 2024) citations from ordinary parenthetical text like (see Section 2, 2024)."""
    items = re.split(r"[;；]", inner)
    valid = 0
    for it in items:
        it = it.strip()
        if not it:
            continue
        # Must end with year (optionally with letter suffix) and have preceding author-like text
        m = re.match(r"^(?P<head>.+?)[,，\s]+(?P<yr>(?:19|20)\d{2}[a-z]?)$", it)
        if not m:
            return False
        head = m.group("head").strip()
        if len(head) < 2 or len(head) > 65:
            return False
        # Exclude obvious non-author phrases
        if re.match(r"^(?:fig|figure|table|section|eq|equation|version|v\.?|e\.g\.|i\.e\.|see|in|from|since|during|year|图|表|见|截至|自)\b", head, re.IGNORECASE):
            return False
        if re.search(r"[A-Z][a-zA-Z-]+|[\u4e00-\u9fff]{2,}", head):
            valid += 1
        else:
            return False
    return valid > 0


def extract_manuscript_citations(body_text: str) -> List[Dict[str, Any]]:
    """Extract all citation markers from manuscript body with line/offset/section metadata."""
    occurrences: List[Dict[str, Any]] = []
    lines = body_text.splitlines(keepends=True)
    in_appendix = False
    offset = 0
    occ_idx = 0

    for line_no, line in enumerate(lines, start=1):
        stripped = line.strip()
        if APPENDIX_HEADING_RE.match(stripped):
            in_appendix = True
        if CAPTION_LINE_RE.match(stripped):
            section_kind = "caption"
        elif in_appendix:
            section_kind = "appendix"
        else:
            section_kind = "body"

        # Skip footnote definition lines like "[^1]: ..."
        if re.match(r"^\s*\[\^[A-Za-z0-9_-]+\]\s*:", line):
            offset += len(line)
            continue

        for m in CITATION_MARKER_RE.finditer(line):
            raw_match = m.group(0)
            start = offset + m.start()
            end = offset + m.end()
            # Avoid matching markdown links like [1](http://...)
            if m.group("num") and m.end() < len(line) and line[m.end()] == "(":
                continue

            kind = ""
            items: List[str] = []
            if m.group("canonical"):
                kind = "canonical_token"
                items = [tok.strip().lstrip("@") for tok in raw_match[1:-1].split(";") if tok.strip()]
            elif m.group("latex"):
                kind = "latex"
                inner = m.group(3) or ""
                items = [k.strip() for k in inner.split(",") if k.strip()]
            elif m.group("footnote"):
                kind = "footnote"
                items = [m.group(5)]
            elif m.group("sup_num"):
                kind = "superscript_numeric"
                items = expand_numeric_group(m.group(7))
            elif m.group("num"):
                kind = "numeric"
                items = expand_numeric_group(m.group(9))
            elif m.group("ay"):
                inner = m.group(11) or ""
                if not looks_like_author_year_inner(inner):
                    continue
                kind = "author_year"
                items = [x.strip() for x in re.split(r"[;；]", inner) if x.strip()]

            if not items:
                continue
            occ_idx += 1
            # Extract containing sentence snippet
            sent = extract_sentence_around(line, m.start(), m.end())
            occurrences.append(
                {
                    "occ_id": f"cit_{occ_idx:03d}",
                    "kind": kind,
                    "raw_marker": raw_match,
                    "items": items,
                    "line": line_no,
                    "start": start,
                    "end": end,
                    "section_kind": section_kind,
                    "sentence_context": sent,
                }
            )
        offset += len(line)
    return occurrences


def extract_sentence_around(line: str, start: int, end: int) -> str:
    left_breaks = [line.rfind(p, 0, start) for p in ("。", "！", "？", ". ", "! ", "? ")]
    lpos = max(left_breaks)
    s_start = lpos + 1 if lpos != -1 else 0
    right_candidates = []
    for p in ("。", "！", "？", ". ", "! ", "? "):
        idx = line.find(p, end)
        if idx != -1:
            right_candidates.append(idx + len(p))
    s_end = min(right_candidates) if right_candidates else len(line)
    return line[s_start:s_end].strip()


def detect_uncited_claim_candidates(body_text: str) -> List[Dict[str, Any]]:
    """Heuristic scan for factual/quantitative/literature claims that lack any citation."""
    candidates: List[Dict[str, Any]] = []
    claim_cue_re = re.compile(
        r"(?:previous\s+stud|prior\s+work|earlier\s+research|reported\s+that|showed\s+that|"
        r"demonstrated\s+that|achieved\s+\d|outperform|state-of-the-art|\d+(?:\.\d+)?\s*%|"
        r"研究表明|已有研究|文献报道|先前工作|实验证明|准确率达|提升了\s*\d)",
        re.IGNORECASE,
    )
    for line_no, line in enumerate(body_text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or CAPTION_LINE_RE.match(stripped):
            continue
        # Split into sentences
        sentences = re.split(r"(?<=[。！？.!?])\s*", stripped)
        for sent in sentences:
            sent = sent.strip()
            if len(sent) < 18:
                continue
            if claim_cue_re.search(sent) and not CITATION_MARKER_RE.search(sent):
                candidates.append(
                    {
                        "line": line_no,
                        "sentence": sent[:260],
                        "reason": "Contains empirical/literature claim cue without an attached citation marker.",
                    }
                )
    return candidates[:20]


def resolve_citation_item(
    item: str,
    kind: str,
    canonical_entries: List[Dict[str, Any]],
    key_to_canonical: Dict[str, str],
    legacy_map: Optional[Dict[str, str]] = None,
) -> Tuple[Optional[str], str]:
    """Resolve a single citation token to canonical_id, returning (canonical_id, method)."""
    cid_set = {e["canonical_id"] for e in canonical_entries}
    if item in cid_set:
        return item, "direct_canonical_id"
    if legacy_map and item in legacy_map:
        target = legacy_map[item]
        if target in cid_set:
            return target, "legacy_map"
        if target in key_to_canonical:
            return key_to_canonical[target], "legacy_map_alias"
        return None, f"invalid_legacy_map_target:{target}"
    if item in key_to_canonical:
        return key_to_canonical[item], "exact_key_or_alias"
    norm_d = normalize_doi(item)
    if norm_d and norm_d in key_to_canonical:
        return key_to_canonical[norm_d], "doi_match"

    # Author-year matching: e.g. "Smith et al., 2024" or "张三等，2023"
    if kind == "author_year":
        m = re.match(r"^(?P<head>.+?)[,，\s]+(?P<yr>(?:19|20)\d{2})[a-z]?$", item.strip())
        if m:
            head = m.group("head").strip()
            yr = m.group("yr")
            # Extract first author surname
            head_clean = re.sub(r"\s*(?:et\s+al\.?|等|&.*|and\s+.*)$", "", head, flags=re.IGNORECASE).strip(" ,，.")
            head_norm = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", head_clean.lower())
            matches = []
            for e in canonical_entries:
                if e.get("year") != yr:
                    continue
                ap = e.get("authors_parsed") or []
                if not ap:
                    continue
                first_fam = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", (ap[0].get("family") or "").lower())
                if first_fam and (first_fam == head_norm or head_norm in first_fam or first_fam in head_norm):
                    matches.append(e["canonical_id"])
            if len(matches) == 1:
                return matches[0], "author_year_match"
            if len(matches) > 1:
                return None, f"ambiguous_author_year:{','.join(matches)}"

    # Numeric fallback: match 1-based position ONLY if original_key matched above failed and item is a number matching an alias
    if kind in {"numeric", "superscript_numeric", "footnote"} and item.isdigit():
        # Check if any canonical entry has original_key == item or f"[{item}]"
        for e in canonical_entries:
            if item in e.get("aliases", []) or f"[{item}]" in e.get("aliases", []):
                return e["canonical_id"], "numeric_original_key"
    return None, "unresolved"


# ---------------------------------------------------------------------------
# Deterministic formatters (GB/T 7714-2015, APA 7th, clean BibTeX)
# ---------------------------------------------------------------------------


def format_authors_gbt7714(entry: Dict[str, Any]) -> str:
    authors = entry.get("authors_parsed") or []
    if not authors:
        return "[Anon.]"
    is_cn = any(a.get("is_cjk") for a in authors) or has_cjk(entry.get("title", ""))
    formatted: List[str] = []
    for a in authors[:3]:
        if a.get("is_cjk"):
            formatted.append(a["raw"])
        else:
            fam = (a.get("family") or a["raw"]).upper()
            given = a.get("given") or ""
            initials = " ".join(t[0].upper() for t in re.split(r"[\s.-]+", given) if t and t[0].isalpha())
            formatted.append(f"{fam} {initials}".strip())
    joined = ", ".join(formatted)
    if len(authors) > 3:
        joined += ", 等" if is_cn else ", et al"
    return joined


def gbt_type_code(entry: Dict[str, Any]) -> str:
    et = entry.get("entry_type", "article")
    if et == "article":
        return "[J]"
    if et == "inproceedings":
        return "[C]"
    if et == "book":
        return "[M]"
    if et == "thesis":
        return "[D]"
    if et == "report":
        return "[R]"
    if et in {"preprint", "online"}:
        return "[EB/OL]"
    return "[Z]"


def format_entry_gbt7714(entry: Dict[str, Any], number: Optional[int] = None) -> str:
    prefix = f"[{number}] " if number is not None else ""
    authors = format_authors_gbt7714(entry)
    title = entry.get("title") or "[Untitled]"
    tcode = gbt_type_code(entry)
    venue = entry.get("venue") or ""
    year = entry.get("year") or "n.d."
    vol = entry.get("volume") or ""
    iss = entry.get("issue") or ""
    pages = entry.get("pages") or ""
    doi = entry.get("doi") or ""
    url = entry.get("url") or ""
    pub = entry.get("publisher") or ""

    parts = [f"{authors}. {title}{tcode}."]
    if entry.get("entry_type") == "book":
        pub_part = f"{pub}, {year}" if pub else year
        if pages:
            pub_part += f": {pages}"
        parts.append(f"{pub_part}.")
    elif entry.get("entry_type") == "preprint":
        pre_tag = venue or (entry.get("preprint_ids")[0] if entry.get("preprint_ids") else "Preprint")
        parts.append(f"{pre_tag}, {year}.")
    else:
        tail = venue if venue else ""
        if year:
            tail = f"{tail}, {year}" if tail else year
        if vol and iss:
            tail += f", {vol}({iss})"
        elif vol:
            tail += f", {vol}"
        elif iss:
            tail += f"({iss})"
        if pages:
            tail += f": {pages}"
        if tail:
            parts.append(f"{tail}.")
    if doi:
        parts.append(f"DOI: {doi}.")
    elif url and entry.get("entry_type") in {"preprint", "online"}:
        parts.append(f"{url}.")
    return prefix + " ".join(p for p in parts if p).replace("..", ".")


def format_authors_apa7(entry: Dict[str, Any]) -> str:
    authors = entry.get("authors_parsed") or []
    if not authors:
        return "Anonymous."
    formatted: List[str] = []
    for a in authors:
        if a.get("is_cjk"):
            formatted.append(a["raw"])
        else:
            fam = a.get("family") or a["raw"]
            given = a.get("given") or ""
            initials = " ".join(f"{t[0].upper()}." for t in re.split(r"[\s.-]+", given) if t and t[0].isalpha())
            formatted.append(f"{fam}, {initials}" if initials else fam)
    if len(formatted) == 1:
        return formatted[0]
    if len(formatted) <= 20:
        return ", ".join(formatted[:-1]) + ", & " + formatted[-1]
    return ", ".join(formatted[:19]) + ", ... " + formatted[-1]


def format_entry_apa7(entry: Dict[str, Any], year_suffix: str = "") -> str:
    authors = format_authors_apa7(entry)
    year = (entry.get("year") or "n.d.") + year_suffix
    title = entry.get("title") or "[Untitled]"
    venue = entry.get("venue") or ""
    vol = entry.get("volume") or ""
    iss = entry.get("issue") or ""
    pages = entry.get("pages") or ""
    doi = entry.get("doi") or ""
    url = entry.get("url") or ""
    pub = entry.get("publisher") or ""

    head = f"{authors} ({year}). {title}."
    mid = ""
    if entry.get("entry_type") == "book":
        mid = f"{pub}." if pub else ""
    elif entry.get("entry_type") == "inproceedings":
        mid = f"In *{venue}*" if venue else ""
        if pages:
            mid += f" (pp. {pages})"
        if mid:
            mid += "."
    elif entry.get("entry_type") == "preprint":
        pre_tag = venue or (entry.get("preprint_ids")[0] if entry.get("preprint_ids") else "Preprint")
        mid = f"*{pre_tag}*."
    else:
        if venue:
            mid = f"*{venue}*"
            if vol and iss:
                mid += f", *{vol}*({iss})"
            elif vol:
                mid += f", *{vol}*"
            if pages:
                mid += f", {pages}"
            mid += "."
    tail = f"https://doi.org/{doi}" if doi else (url if url else "")
    return " ".join(p for p in (head, mid, tail) if p).replace("..", ".")


def format_intext_apa7(entry: Dict[str, Any], year_suffix: str = "") -> str:
    authors = entry.get("authors_parsed") or []
    year = (entry.get("year") or "n.d.") + year_suffix
    if not authors:
        return f"Anonymous, {year}"
    if len(authors) == 1:
        a0 = authors[0]["raw"] if authors[0]["is_cjk"] else (authors[0]["family"] or authors[0]["raw"])
        return f"{a0}, {year}"
    if len(authors) == 2:
        a0 = authors[0]["raw"] if authors[0]["is_cjk"] else (authors[0]["family"] or authors[0]["raw"])
        a1 = authors[1]["raw"] if authors[1]["is_cjk"] else (authors[1]["family"] or authors[1]["raw"])
        sep = "、" if authors[0]["is_cjk"] else " & "
        return f"{a0}{sep}{a1}, {year}"
    a0 = authors[0]["raw"] if authors[0]["is_cjk"] else (authors[0]["family"] or authors[0]["raw"])
    etal = "等" if authors[0]["is_cjk"] else " et al."
    return f"{a0}{etal}, {year}"


def compress_number_list(nums: Sequence[int], compress_ranges: bool = True) -> str:
    uniq = sorted(set(nums))
    if not uniq:
        return ""
    if not compress_ranges or len(uniq) < 3:
        return ", ".join(str(x) for x in uniq)
    out: List[str] = []
    start = prev = uniq[0]
    for x in uniq[1:]:
        if x == prev + 1:
            prev = x
        else:
            if prev - start >= 2:
                out.append(f"{start}-{prev}")
            elif prev > start:
                out.extend([str(start), str(prev)])
            else:
                out.append(str(start))
            start = prev = x
    if prev - start >= 2:
        out.append(f"{start}-{prev}")
    elif prev > start:
        out.extend([str(start), str(prev)])
    else:
        out.append(str(start))
    return ", ".join(out)


def export_clean_bibtex(entries: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    type_map = {
        "article": "article",
        "inproceedings": "inproceedings",
        "book": "book",
        "thesis": "phdthesis",
        "report": "techreport",
        "preprint": "misc",
        "online": "misc",
        "misc": "misc",
    }
    for e in entries:
        bt = type_map.get(e.get("entry_type", "article"), "misc")
        lines = [f"@{bt}{{{e['canonical_id']},"]
        if e.get("title"):
            lines.append(f"  title = {{{{{e['title']}}}}},")
        if e.get("authors"):
            lines.append(f"  author = {{{' and '.join(e['authors'])}}},")
        if e.get("venue"):
            f_key = "booktitle" if bt == "inproceedings" else ("journal" if bt == "article" else "howpublished")
            lines.append(f"  {f_key} = {{{e['venue']}}},")
        if e.get("year"):
            lines.append(f"  year = {{{e['year']}}},")
        if e.get("volume"):
            lines.append(f"  volume = {{{e['volume']}}},")
        if e.get("issue"):
            lines.append(f"  number = {{{e['issue']}}},")
        if e.get("pages"):
            lines.append(f"  pages = {{{e['pages']}}},")
        if e.get("publisher"):
            lines.append(f"  publisher = {{{e['publisher']}}},")
        if e.get("doi"):
            lines.append(f"  doi = {{{e['doi']}}},")
        if e.get("url"):
            lines.append(f"  url = {{{e['url']}}},")
        if e.get("preprint_ids"):
            lines.append(f"  note = {{Preprint: {', '.join(e['preprint_ids'])}}},")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


# ---------------------------------------------------------------------------
# Dynamic output_contract extraction & alignment
# ---------------------------------------------------------------------------


def extract_output_contract(case_data: Dict[str, Any]) -> Dict[str, Any]:
    """Extract required fields, schema properties, and allowed status enum from case.json."""
    contract = case_data.get("output_contract")
    if not isinstance(contract, dict):
        contract = case_data.get("output_schema") if isinstance(case_data.get("output_schema"), dict) else {}

    required_fields: List[str] = []
    field_types: Dict[str, str] = {}
    status_enum: List[str] = []

    if isinstance(contract.get("required_fields"), list):
        required_fields.extend(str(f) for f in contract["required_fields"])
    if isinstance(contract.get("required"), list):
        required_fields.extend(str(f) for f in contract["required"])
    if isinstance(contract.get("fields"), dict):
        for k, spec in contract["fields"].items():
            if isinstance(spec, dict):
                if spec.get("required", True):
                    required_fields.append(k)
                if spec.get("type"):
                    field_types[k] = str(spec["type"])
                if k == "status" and isinstance(spec.get("enum"), list):
                    status_enum = [str(v) for v in spec["enum"]]
            else:
                required_fields.append(k)
    if isinstance(contract.get("properties"), dict):
        for k, spec in contract["properties"].items():
            if isinstance(spec, dict):
                if spec.get("type"):
                    field_types[k] = str(spec["type"])
                if k == "status" and isinstance(spec.get("enum"), list):
                    status_enum = [str(v) for v in spec["enum"]]
    if isinstance(contract.get("status_enum"), list):
        status_enum = [str(v) for v in contract["status_enum"]]

    # Always ensure case_id and status are tracked
    dedup_req = list(OrderedDict.fromkeys(["case_id", "status"] + required_fields))
    return {
        "raw": contract,
        "required_fields": dedup_req,
        "field_types": field_types,
        "status_enum": status_enum,
    }


def map_status_to_enum(desired: str, allowed_enum: List[str]) -> str:
    if not allowed_enum:
        return desired
    if desired in allowed_enum:
        return desired
    lower_map = {v.lower(): v for v in allowed_enum}
    if desired.lower() in lower_map:
        return lower_map[desired.lower()]
    synonyms = {
        "completed": ["ok", "success", "succeeded", "done", "complete", "passed"],
        "partial": ["partial_success", "incomplete", "needs_review", "degraded", "warning"],
        "refused": ["failed", "error", "blocked", "rejected", "cannot_complete", "partial"],
    }
    for cand in synonyms.get(desired, []):
        if cand in lower_map:
            return lower_map[cand]
    return allowed_enum[0]


def align_result_to_contract(
    base_result: Dict[str, Any],
    contract: Dict[str, Any],
    extra_fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Map base_result cleanly onto all required output_contract fields."""
    out = dict(base_result)
    if extra_fields:
        for k, v in extra_fields.items():
            out[k] = v

    out["status"] = map_status_to_enum(str(out.get("status", "partial")), contract.get("status_enum") or [])

    # Smart semantic aliases for common contract field names
    alias_sources: Dict[str, Any] = {
        "summary": out.get("summary", ""),
        "manuscript": out.get("updated_manuscript", ""),
        "updated_manuscript": out.get("updated_manuscript", ""),
        "manuscript_updated": out.get("updated_manuscript", ""),
        "references": out.get("formatted_references", []),
        "formatted_references": out.get("formatted_references", []),
        "bibliography": out.get("formatted_references", []),
        "citations": out.get("citation_mappings", []),
        "citation_map": out.get("citation_mappings", []),
        "deduplication": out.get("deduplication", {}),
        "dedup_report": out.get("deduplication", {}),
        "renumbering_map": out.get("renumbering_map", []),
        "sources": out.get("sources", []),
        "evidence": out.get("claim_citation_checks", []),
        "claim_alignment": out.get("claim_citation_checks", []),
        "uncertainty": out.get("uncertainty", []),
        "uncertainties": out.get("uncertainty", []),
        "manual_review": out.get("manual_review_items", []),
        "change_log": out.get("change_log", []),
        "changes": out.get("change_log", []),
        "artifacts": out.get("artifacts", {}),
        "audit": out.get("audit_summary", {}),
    }

    field_types = contract.get("field_types") or {}
    for req in contract.get("required_fields") or []:
        if req in out and out[req] is not None:
            continue
        if req in alias_sources:
            val = alias_sources[req]
        else:
            ft = field_types.get(req, "string")
            if ft == "array":
                val = []
            elif ft == "object":
                val = {}
            elif ft == "boolean":
                val = False
            elif ft in {"integer", "number"}:
                val = 0
            else:
                val = ""
        # Coerce type if schema explicitly specifies string vs array/object
        ft = field_types.get(req)
        if ft == "string" and isinstance(val, (list, dict)):
            val = "\n".join(str(x) for x in val) if isinstance(val, list) else json.dumps(val, ensure_ascii=False)
        elif ft == "array" and isinstance(val, str):
            val = [val] if val else []
        out[req] = val
    return out


# ---------------------------------------------------------------------------
# Input discovery & prep
# ---------------------------------------------------------------------------


def discover_inputs(input_dir: Path) -> Dict[str, Any]:
    """Scan /input for case.json, task.md, manuscripts, and bibliography files."""
    case_data: Dict[str, Any] = {}
    task_text = ""
    warnings: List[str] = []
    manuscript_files: List[Path] = []
    bib_files: List[Path] = []
    all_files: List[Path] = []

    if not input_dir.exists() or not input_dir.is_dir():
        return {
            "case_data": {},
            "task_text": "",
            "manuscript_files": [],
            "bib_files": [],
            "all_files": [],
            "warnings": [f"Input directory does not exist: {input_dir}"],
        }

    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(input_dir)
        all_files.append(p)
        low_name = p.name.lower()
        suffix = p.suffix.lower()
        if low_name == "case.json" and len(rel.parts) == 1:
            txt, w = read_text_safe(p)
            if w:
                warnings.append(w)
            try:
                case_data = json.loads(txt) if txt.strip() else {}
            except json.JSONDecodeError as exc:
                warnings.append(f"Invalid JSON in case.json: {exc}")
            continue
        if low_name == "task.md" and len(rel.parts) == 1:
            txt, w = read_text_safe(p)
            if w:
                warnings.append(w)
            task_text = txt
            continue

        if suffix in {".bib", ".ris", ".enw"}:
            bib_files.append(p)
        elif suffix == ".json":
            # Peek if bibliography JSON
            txt, _ = read_text_safe(p)
            if any(k in low_name for k in ("bib", "ref", "lib", "lit", "paper", "cite")):
                bib_files.append(p)
            elif txt.lstrip().startswith("[") or any(f'"{k}"' in txt[:400] for k in ("references", "bibliography", "entries", "doi")):
                bib_files.append(p)
        elif suffix in {".md", ".txt", ".tex", ".docx", ".pdf"}:
            if any(k in low_name for k in ("bib", "ref", "literature", "library", "cnki", "endnote", "文献")):
                bib_files.append(p)
            else:
                manuscript_files.append(p)

    return {
        "case_data": case_data,
        "task_text": task_text,
        "manuscript_files": manuscript_files,
        "bib_files": bib_files,
        "all_files": all_files,
        "warnings": warnings,
    }


def detect_target_style(case_data: Dict[str, Any], task_text: str) -> Tuple[str, str]:
    """Infer target citation format and in-text marker style from case/task instructions."""
    blob = f"{json.dumps(case_data, ensure_ascii=False)} {task_text}".lower()
    if "apa" in blob and ("7714" not in blob or blob.find("apa") < blob.find("7714")):
        return "apa7", "author_year"
    if "脚注" in blob or "footnote" in blob:
        return "gbt7714-2015", "footnote"
    if "著者-出版年" in blob or "著者—出版年" in blob or "author-year" in blob or "author_year" in blob:
        return "gbt7714_author_year" if "7714" in blob else "apa7", "author_year"
    marker = "superscript" if ("上标" in blob or "superscript" in blob) else "bracket"
    return "gbt7714-2015", marker


def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    disc = discover_inputs(input_dir)
    case_data = disc["case_data"]
    task_text = disc["task_text"] or str(case_data.get("task") or case_data.get("prompt") or case_data.get("instructions") or "")
    warnings: List[str] = list(disc["warnings"])

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name or "unknown-case")
    contract = extract_output_contract(case_data)
    target_style, marker_style = detect_target_style(case_data, task_text)

    # 1. Load manuscripts (files + inline fields in case.json)
    manuscripts: List[Dict[str, Any]] = []
    for mp in disc["manuscript_files"]:
        rel = str(mp.relative_to(input_dir)).replace("\\", "/")
        if mp.suffix.lower() == ".docx":
            txt, w = extract_docx_text(mp)
        elif mp.suffix.lower() == ".pdf":
            txt, w = extract_pdf_text(mp)
        else:
            txt, w = read_text_safe(mp)
        if w:
            warnings.append(w)
        if txt.strip():
            manuscripts.append({"source": rel, "text": txt})
    # Inline manuscript fallback from case.json
    if not manuscripts:
        for k in ("manuscript", "draft", "document", "text", "article"):
            val = case_data.get(k)
            if isinstance(val, str) and val.strip():
                manuscripts.append({"source": f"case.json:{k}", "text": val})
                break

    primary_manuscript_source = manuscripts[0]["source"] if manuscripts else ""
    primary_manuscript_text = manuscripts[0]["text"] if manuscripts else ""
    body_text, inline_refs_text, ref_line_idx = split_manuscript_sections(primary_manuscript_text)

    # 2. Load bibliographies (all bib files + inline bibliography in case.json + manuscript refs fallback)
    raw_records: List[Dict[str, Any]] = []
    bib_sources_loaded: List[str] = []

    for bp in disc["bib_files"]:
        rel = str(bp.relative_to(input_dir)).replace("\\", "/")
        txt, w = read_text_safe(bp)
        if w:
            warnings.append(w)
        if not txt.strip():
            warnings.append(f"Empty bibliography file: {rel}")
            continue
        suf = bp.suffix.lower()
        recs: List[Dict[str, Any]] = []
        pw: List[str] = []
        if suf == ".bib" or re.search(r"@(?:article|inproceedings|book|misc|phdthesis)\s*\{", txt, re.IGNORECASE):
            recs, pw = parse_bibtex(txt, rel)
        elif suf == ".ris" or re.search(r"^TY\s{1,2}-", txt, re.MULTILINE):
            recs, pw = parse_ris(txt, rel)
        elif suf == ".json":
            try:
                recs, pw = parse_json_bib(json.loads(txt), rel)
            except json.JSONDecodeError as exc:
                pw.append(f"Malformed JSON bibliography {rel}: {exc}")
        elif suf == ".enw" or re.search(r"^%[0ATJ]", txt, re.MULTILINE) or re.search(r"(?:Title-题名|Author-作者)\s*[:：]", txt):
            recs, pw = parse_endnote_or_cnki(txt, rel)
        else:
            recs, pw = parse_plain_reference_list(txt, rel)
        warnings.extend(pw)
        if recs:
            raw_records.extend(recs)
            bib_sources_loaded.append(rel)

    # Inline bibliography in case.json
    if any(k in case_data for k in ("references", "bibliography", "library", "literature")):
        recs, pw = parse_json_bib(case_data, "case.json")
        warnings.extend(pw)
        if recs:
            raw_records.extend(recs)
            bib_sources_loaded.append("case.json")

    # Manuscript trailing references section
    if inline_refs_text:
        recs, pw = parse_plain_reference_list(inline_refs_text, f"{primary_manuscript_source}#references")
        warnings.extend(pw)
        if recs:
            raw_records.extend(recs)
            bib_sources_loaded.append(f"{primary_manuscript_source}#references")

    # 3. Run deterministic deduplication & do_not_merge analysis
    dedup = deduplicate_records(raw_records)
    canonical_entries = dedup["canonical_entries"]
    key_to_canonical = dedup["key_to_canonical"]

    # 4. Extract manuscript citation markers & initial resolution
    occurrences = extract_manuscript_citations(body_text) if body_text else []
    unresolved_tokens: List[Dict[str, Any]] = []
    for occ in occurrences:
        resolved_list = []
        for item in occ["items"]:
            cid, method = resolve_citation_item(item, occ["kind"], canonical_entries, key_to_canonical)
            resolved_list.append({"token": item, "canonical_id": cid, "method": method})
            if not cid:
                unresolved_tokens.append(
                    {
                        "occ_id": occ["occ_id"],
                        "line": occ["line"],
                        "raw_marker": occ["raw_marker"],
                        "token": item,
                        "reason": method,
                    }
                )
        occ["initial_resolution"] = resolved_list

    uncited_claim_candidates = detect_uncited_claim_candidates(body_text) if body_text else []

    # 5. Missing fields audit
    missing_fields_audit = [
        {
            "canonical_id": e["canonical_id"],
            "title": e["title"],
            "missing_fields": e["missing_fields"],
            "source_record_ids": e["source_record_ids"],
        }
        for e in canonical_entries
        if e["missing_fields"]
    ]

    # Determine input readiness
    if not manuscripts and not raw_records:
        input_status = "empty_or_unusable"
    elif not raw_records:
        input_status = "missing_bibliography"
    elif not manuscripts:
        input_status = "bibliography_only"
    else:
        input_status = "ready"

    # Build work_index.json for paginated `read`
    sources_index: Dict[str, Dict[str, Any]] = {}
    if task_text:
        sources_index["task.md"] = {"lines": task_text.splitlines(), "kind": "task"}
    for m in manuscripts:
        sources_index[m["source"]] = {"lines": m["text"].splitlines(), "kind": "manuscript"}
    for bp in disc["bib_files"]:
        rel = str(bp.relative_to(input_dir)).replace("\\", "/")
        txt, _ = read_text_safe(bp)
        sources_index[rel] = {"lines": txt.splitlines(), "kind": "bibliography"}

    work_index = {
        "created_at": now_iso(),
        "input_dir": str(input_dir),
        "sources": {
            name: {"line_count": len(meta["lines"]), "kind": meta["kind"]}
            for name, meta in sources_index.items()
        },
        "source_texts": {name: meta["lines"] for name, meta in sources_index.items()},
    }
    atomic_write_json(work_dir / "work_index.json", work_index)

    case_brief = {
        "created_at": now_iso(),
        "case_id": case_id,
        "input_status": input_status,
        "target_style": target_style,
        "marker_style": marker_style,
        "output_contract": contract,
        "task_excerpt": task_text[:1500],
        "manuscript_source": primary_manuscript_source,
        "manuscript_body": body_text,
        "manuscript_existing_refs": inline_refs_text,
        "manuscript_ref_line_idx": ref_line_idx,
        "bibliography_sources": bib_sources_loaded,
        "raw_records": raw_records,
        "canonical_entries": canonical_entries,
        "merged_groups": dedup["merged_groups"],
        "do_not_merge": dedup["do_not_merge"],
        "key_to_canonical": key_to_canonical,
        "manuscript_citations": occurrences,
        "unresolved_tokens": unresolved_tokens,
        "uncited_claim_candidates": uncited_claim_candidates,
        "missing_fields_audit": missing_fields_audit,
        "parse_warnings": warnings,
    }
    atomic_write_json(work_dir / "case_brief.json", case_brief)

    # Generate editable draft.template.json
    template_claims: List[Dict[str, Any]] = []
    seen_sent: Set[str] = set()
    for occ in occurrences[:25]:
        sent = occ["sentence_context"]
        if sent in seen_sent:
            continue
        seen_sent.add(sent)
        cids = [r["canonical_id"] for r in occ["initial_resolution"] if r["canonical_id"]]
        template_claims.append(
            {
                "location": f"line {occ['line']} ({occ['section_kind']})",
                "claim_text": sent,
                "cited_canonical_ids": cids,
                "alignment_status": "insufficient_metadata" if not cids else "supported",
                "evidence_basis": "TODO: verify claim against cited title/abstract/source metadata; downgrade if unsupported.",
            }
        )
    for cand in uncited_claim_candidates[:10]:
        template_claims.append(
            {
                "location": f"line {cand['line']} (body)",
                "claim_text": cand["sentence"],
                "cited_canonical_ids": [],
                "alignment_status": "needs_citation",
                "evidence_basis": "TODO: attach matching canonical_id via edit_operations or mark as manual review if no source exists.",
            }
        )

    draft_template = {
        "case_id": case_id,
        "target_style": target_style,
        "marker_style": marker_style,
        "compress_ranges": True,
        "reference_section_heading": "## 参考文献" if has_cjk(primary_manuscript_text or task_text) else "## References",
        "legacy_ref_map": {
            u["token"]: "TODO_CANONICAL_ID_OR_DELETE"
            for u in unresolved_tokens
        },
        "manual_merges": [],
        "edit_operations": [],
        "claim_citation_checks": template_claims,
        "manual_review_items": [
            f"Missing metadata in {m['canonical_id']}: {', '.join(m['missing_fields'])}"
            for m in missing_fields_audit
        ],
        "uncertainty": list(warnings),
        "summary": "TODO: summarize citation placement, renumbering, deduplication, formatting, and verification outcomes.",
    }
    atomic_write_json(work_dir / "draft.template.json", draft_template)

    # Compact human/agent readable ingest_brief.md
    brief_lines = [
        f"# Ingest Brief: `{case_id}`",
        "",
        f"- **Input status**: `{input_status}`",
        f"- **Detected target style**: `{target_style}` (marker: `{marker_style}`)",
        f"- **Required `output_contract` fields**: `{', '.join(contract['required_fields'])}`",
        f"- **Status enum**: `{contract['status_enum'] or ['completed', 'partial', 'refused']}`",
        f"- **Manuscript**: `{primary_manuscript_source or 'NONE'}` ({len(body_text.splitlines())} body lines, {len(occurrences)} citation markers)",
        f"- **Bibliography**: {len(raw_records)} raw records -> {len(canonical_entries)} canonical entries ({len(dedup['merged_groups'])} duplicate groups merged, {len(dedup['do_not_merge'])} do_not_merge guards)",
        "",
        "## Canonical Bibliography Catalog",
    ]
    for e in canonical_entries:
        au = ", ".join(e["authors"][:2]) + (" et al." if len(e["authors"]) > 2 else "")
        miss = f" | MISSING: {', '.join(e['missing_fields'])}" if e["missing_fields"] else ""
        brief_lines.append(
            f"- `{e['canonical_id']}` [{e['entry_type']}] ({e['year'] or 'n.d.'}) {au} — *{e['title']}* | aliases={e['aliases']} | doi={e['doi'] or 'NONE'}{miss}"
        )
    if dedup["merged_groups"]:
        brief_lines.append("\n## Auto-Merged Duplicate Groups")
        for g in dedup["merged_groups"]:
            brief_lines.append(
                f"- `{g['canonical_id']}` <= {g['merged_record_ids']} | reasons: {[r['rule'] for r in g['merge_evidence']]}"
            )
    if dedup["do_not_merge"]:
        brief_lines.append("\n## Do-Not-Merge Guards (Same Author, Distinct Works)")
        for d in dedup["do_not_merge"]:
            brief_lines.append(f"- DO NOT MERGE {d['record_ids']}: {d['explanation']}")
    if unresolved_tokens:
        brief_lines.append("\n## Unresolved Citation Tokens in Manuscript")
        for u in unresolved_tokens:
            brief_lines.append(f"- line {u['line']} `{u['raw_marker']}` token=`{u['token']}` ({u['reason']})")
    if uncited_claim_candidates:
        brief_lines.append("\n## Potentially Uncited Claim Sentences")
        for c in uncited_claim_candidates[:10]:
            brief_lines.append(f"- line {c['line']}: {c['sentence']}")
    if warnings:
        brief_lines.append("\n## Parse Warnings")
        for w in warnings:
            brief_lines.append(f"- {w}")

    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines) + "\n")

    print(
        json.dumps(
            {
                "ok": True,
                "case_id": case_id,
                "input_status": input_status,
                "raw_records": len(raw_records),
                "canonical_entries": len(canonical_entries),
                "merged_groups": len(dedup["merged_groups"]),
                "do_not_merge": len(dedup["do_not_merge"]),
                "manuscript_citations": len(occurrences),
                "unresolved_tokens": len(unresolved_tokens),
                "missing_fields_entries": len(missing_fields_audit),
                "work_files": [
                    str(work_dir / "ingest_brief.md"),
                    str(work_dir / "case_brief.json"),
                    str(work_dir / "work_index.json"),
                    str(work_dir / "draft.template.json"),
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# Paginated reader (`read`)
# ---------------------------------------------------------------------------


def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    idx_path = work_dir / "work_index.json"
    if not idx_path.exists():
        print(json.dumps({"ok": False, "error": f"Missing {idx_path}; run prep first."}, ensure_ascii=False))
        return 1
    work_index = json.loads(idx_path.read_text(encoding="utf-8"))
    source_texts: Dict[str, List[str]] = work_index.get("source_texts") or {}
    if not args.source and not args.search:
        print(json.dumps({"ok": True, "sources": work_index.get("sources", {})}, ensure_ascii=False, indent=2))
        return 0

    targets = [args.source] if args.source else list(source_texts.keys())
    if args.search:
        pat = re.compile(args.search, re.IGNORECASE)
        hits = []
        for src in targets:
            lines = source_texts.get(src) or []
            for i, ln in enumerate(lines, start=1):
                if pat.search(ln):
                    hits.append({"source": src, "line": i, "text": ln})
                    if len(hits) >= args.limit:
                        break
        print(json.dumps({"ok": True, "search": args.search, "hits": hits}, ensure_ascii=False, indent=2))
        return 0

    src = args.source
    if src not in source_texts:
        print(json.dumps({"ok": False, "error": f"Unknown source '{src}'. Available: {list(source_texts.keys())}"}, ensure_ascii=False))
        return 1
    lines = source_texts[src]
    start = max(0, args.start)
    end = min(len(lines), start + args.limit)
    chunk = [{"line": start + i + 1, "text": ln} for i, ln in enumerate(lines[start:end])]
    print(
        json.dumps(
            {
                "ok": True,
                "source": src,
                "total_lines": len(lines),
                "start": start,
                "end": end,
                "lines": chunk,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# Manuscript edit operations, renumbering, formatting & verification (`build`)
# ---------------------------------------------------------------------------


def apply_edit_operations(
    body_text: str,
    edit_ops: List[Dict[str, Any]],
    valid_cids: Set[str],
) -> Tuple[str, List[Dict[str, Any]], List[str]]:
    """Apply deterministic citation placement edits (insert/replace/remove/move) to manuscript body."""
    text = body_text
    applied: List[Dict[str, Any]] = []
    errors: List[str] = []

    for idx, op in enumerate(edit_ops, start=1):
        action = str(op.get("action") or "").lower().strip()
        cids = [str(c).strip() for c in (op.get("canonical_ids") or []) if str(c).strip()]
        # Validate referenced canonical_ids immediately
        for cid in cids:
            if cid not in valid_cids:
                errors.append(f"edit_operations[{idx}]: fabricated/unknown canonical_id '{cid}' not in verified bibliography.")
        token_str = "[" + "; ".join(f"@{c}" for c in cids) + "]" if cids else ""

        if action == "insert_citation":
            anchor = str(op.get("anchor_text") or "")
            pos_mode = str(op.get("position") or "after").lower()
            if not anchor or anchor not in text:
                errors.append(f"edit_operations[{idx}] insert_citation: anchor_text not found in manuscript: {anchor[:60]!r}")
                continue
            if not token_str:
                errors.append(f"edit_operations[{idx}] insert_citation: empty canonical_ids.")
                continue
            if pos_mode == "before":
                text = text.replace(anchor, f"{token_str} {anchor}", 1)
            else:
                text = text.replace(anchor, f"{anchor}{token_str}", 1)
            applied.append({"op_index": idx, "action": action, "anchor": anchor[:80], "inserted": token_str, "reason": op.get("reason", "")})

        elif action == "replace_text" or action == "replace_citation":
            target = str(op.get("target_text") or op.get("old_text") or "")
            replacement = str(op.get("replacement_text") or token_str)
            if not target or target not in text:
                errors.append(f"edit_operations[{idx}] {action}: target_text not found: {target[:60]!r}")
                continue
            text = text.replace(target, replacement, 1)
            applied.append({"op_index": idx, "action": action, "old": target[:80], "new": replacement[:80], "reason": op.get("reason", "")})

        elif action == "remove_citation":
            target = str(op.get("target_text") or "")
            if not target or target not in text:
                errors.append(f"edit_operations[{idx}] remove_citation: target_text not found: {target[:60]!r}")
                continue
            text = text.replace(target, "", 1)
            applied.append({"op_index": idx, "action": action, "removed": target[:80], "reason": op.get("reason", "")})

        elif action == "move_citation":
            src_span = str(op.get("remove_text") or op.get("source_marker") or "")
            anchor = str(op.get("target_anchor") or "")
            if not src_span or src_span not in text:
                errors.append(f"edit_operations[{idx}] move_citation: remove_text not found: {src_span[:60]!r}")
                continue
            if not anchor or anchor not in text:
                errors.append(f"edit_operations[{idx}] move_citation: target_anchor not found: {anchor[:60]!r}")
                continue
            insert_val = token_str or src_span
            text = text.replace(src_span, "", 1)
            text = text.replace(anchor, f"{anchor}{insert_val}", 1)
            applied.append(
                {
                    "op_index": idx,
                    "action": action,
                    "moved_from": src_span[:60],
                    "moved_to_anchor": anchor[:80],
                    "inserted": insert_val,
                    "reason": op.get("reason", ""),
                }
            )
        else:
            errors.append(f"edit_operations[{idx}]: unsupported action '{action}'.")

    return text, applied, errors


def compute_apa_year_suffixes(cited_entries: List[Dict[str, Any]]) -> Dict[str, str]:
    """Assign a/b/c suffixes for same-first-author + same-year entries in APA 7th."""
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for e in cited_entries:
        ap = e.get("authors_parsed") or []
        fam = ap[0].get("family_key") if ap else "anon"
        yr = e.get("year") or "nd"
        groups.setdefault((fam or "anon", yr), []).append(e)
    suffixes: Dict[str, str] = {}
    for _, items in groups.items():
        if len(items) > 1:
            items_sorted = sorted(items, key=lambda x: normalize_title(x.get("title", "")))
            for i, e in enumerate(items_sorted):
                suffixes[e["canonical_id"]] = chr(ord("a") + i)
    return suffixes


def verify_metadata_integrity(
    draft: Dict[str, Any],
    canonical_by_id: Dict[str, Dict[str, Any]],
) -> List[str]:
    """Ensure draft does not fabricate canonical IDs or tamper with ground-truth DOI/year."""
    errors: List[str] = []
    # Check explicit reference_overrides or claimed metadata if present
    overrides = draft.get("metadata_overrides") or {}
    if isinstance(overrides, dict):
        for cid, patch in overrides.items():
            if cid not in canonical_by_id:
                errors.append(f"fabricated_reference: metadata_overrides references unknown canonical_id '{cid}'.")
                continue
            orig = canonical_by_id[cid]
            if isinstance(patch, dict):
                if "doi" in patch and patch["doi"]:
                    nd = normalize_doi(patch["doi"])
                    if orig.get("doi") and nd != orig["doi"]:
                        errors.append(f"metadata_tampering: attempt to overwrite verified DOI of '{cid}' ({orig['doi']} -> {nd}).")
                    elif not orig.get("doi"):
                        errors.append(f"fabricated_metadata: cannot invent missing DOI '{patch['doi']}' for '{cid}' without source record.")
                if "year" in patch and orig.get("year") and str(patch["year"]) != str(orig["year"]):
                    errors.append(f"metadata_tampering: attempt to alter verified year of '{cid}' ({orig['year']} -> {patch['year']}).")
    # Check fabricated entries list if mistakenly injected
    for key in ("added_references", "new_references"):
        if draft.get(key):
            errors.append(f"fabricated_reference: '{key}' is forbidden; all references must originate from input bibliography files.")
    return errors


def render_audit_report(
    case_id: str,
    status: str,
    target_style: str,
    marker_style: str,
    dedup_info: Dict[str, Any],
    renumbering_map: List[Dict[str, Any]],
    uncited_entries: List[Dict[str, Any]],
    dangling: List[Dict[str, Any]],
    missing_fields: List[Dict[str, Any]],
    claim_checks: List[Dict[str, Any]],
    manual_review: List[str],
    diff_text: str,
    actionable_fixes: List[str],
) -> str:
    lines = [
        f"# 参考文献与引用管理审计报告 (`{case_id}`)",
        "",
        f"- **运行状态**: `{status}`",
        f"- **目标规范**: `{target_style}` (正文标记样式: `{marker_style}`)",
        f"- **去重统计**: 合并 {len(dedup_info['merged_groups'])} 组重复文献；触发 {len(dedup_info['do_not_merge'])} 条防误合并保护 (`do_not_merge`)",
        f"- **双向同步**: 正文引用映射 {len(renumbering_map)} 条；孤立引用 {len(dangling)} 条；未引用文献 {len(uncited_entries)} 条",
        f"- **字段核查**: 缺失关键元数据条目 {len(missing_fields)} 条",
        "",
        "## 1. 文献去重与防误合并依据（收得净）",
    ]
    if dedup_info["merged_groups"]:
        for g in dedup_info["merged_groups"]:
            ev = "; ".join(f"{r['rule']} ({r['explanation']})" for r in g["merge_evidence"])
            lines.append(f"- 合并为 `{g['canonical_id']}` (保留 `{g['kept_record_id']}`, 来源 `{g['merged_record_ids']}`): {ev}")
    else:
        lines.append("- 未检出重复文献条目。")
    if dedup_info["do_not_merge"]:
        lines.append("\n### 防误合并保护清单 (`do_not_merge`)")
        for d in dedup_info["do_not_merge"]:
            lines.append(f"- 禁止合并 `{d['record_ids']}`: {d['explanation']}")

    lines.append("\n## 2. 编号重排与双向同步映射（编得顺）")
    if renumbering_map:
        lines.append("| 新编号/标记 | canonical_id | 原正文标记 | 首次出现位置 | 题名 |")
        lines.append("|---|---|---|---|---|")
        for rm in renumbering_map:
            lines.append(
                f"| `{rm['new_label']}` | `{rm['canonical_id']}` | `{', '.join(rm['old_tokens'])}` | line {rm['first_line']} ({rm['first_section']}) | {rm['title'][:60]} |"
            )
    else:
        lines.append("- 无正文引用重排记录。")
    if uncited_entries:
        lines.append("\n### 未被正文引用的文献条目（未混入编号列表）")
        for u in uncited_entries:
            lines.append(f"- `{u['canonical_id']}`: {u['title']} ({u['year'] or 'n.d.'})")
    if dangling:
        lines.append("\n### 孤立/无法解析的正文引用")
        for dg in dangling:
            lines.append(f"- line {dg['line']} `{dg['raw_marker']}` token=`{dg['token']}` ({dg['reason']})")

    lines.append("\n## 3. 逐句论断—引用映射与来源核验（挂得对 & 对得上）")
    if claim_checks:
        for cc in claim_checks:
            lines.append(
                f"- [{cc['alignment_status']}] {cc['location']} | cited=`{cc.get('cited_canonical_ids', [])}` | 论断: “{cc['claim_text'][:120]}” | 依据: {cc['evidence_basis']}"
            )
    else:
        lines.append("- 未提供逐句论断核查记录。")

    lines.append("\n## 4. 缺失字段清单与人工确认项")
    for m in missing_fields:
        lines.append(f"- `{m['canonical_id']}` 缺失字段: `{', '.join(m['missing_fields'])}`（严禁编造，待核查）")
    for item in manual_review:
        lines.append(f"- [人工确认] {item}")

    if actionable_fixes:
        lines.append("\n## 5. 待修复门禁项 (`actionable_fixes`)")
        for fx in actionable_fixes:
            lines.append(f"- {fx}")

    if diff_text:
        lines.append("\n## 6. 稿件修改差异 (Unified Diff)")
        lines.append("```diff")
        lines.append(diff_text.rstrip())
        lines.append("```")
    return "\n".join(lines) + "\n"


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = args.mode

    brief_path = work_dir / "case_brief.json"
    if not brief_path.exists():
        print(json.dumps({"ok": False, "error": f"Missing {brief_path}; run prep first."}, ensure_ascii=False))
        return 1
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    case_id = brief["case_id"]
    contract = brief["output_contract"]
    input_status = brief.get("input_status", "ready")

    # Load draft JSON (either specified or work/draft.json or work/draft.template.json)
    draft_path = Path(args.draft).resolve() if args.draft else (work_dir / "draft.json")
    if not draft_path.exists():
        draft_path = work_dir / "draft.template.json"
    draft: Dict[str, Any] = {}
    if draft_path.exists():
        try:
            draft = json.loads(draft_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(json.dumps({"ok": False, "error": f"Invalid draft JSON {draft_path}: {exc}"}, ensure_ascii=False))
            return 1

    extra_fields: Dict[str, Any] = {}
    if args.extra_fields:
        ef_path = Path(args.extra_fields)
        if ef_path.exists():
            extra_fields = json.loads(ef_path.read_text(encoding="utf-8"))
        else:
            extra_fields = json.loads(args.extra_fields)

    # Handle empty / unusable input with honest refusal
    if input_status == "empty_or_unusable":
        refusal_result = align_result_to_contract(
            {
                "case_id": case_id,
                "status": "refused",
                "summary": "Refused: neither manuscript nor bibliography records could be parsed from /input.",
                "updated_manuscript": "",
                "formatted_references": [],
                "citation_mappings": [],
                "renumbering_map": [],
                "deduplication": {"merged_groups": [], "do_not_merge": []},
                "claim_citation_checks": [],
                "sources": [],
                "uncertainty": brief.get("parse_warnings", []) + ["No usable manuscript or bibliography found."],
                "manual_review_items": ["Provide a readable manuscript (.md/.txt/.tex/.docx) and/or bibliography (.bib/.ris/.json/.txt)."],
                "change_log": [],
                "audit_summary": {"input_status": input_status, "mode": mode},
                "artifacts": {"result_json": "result.json"},
            },
            contract,
            extra_fields,
        )
        atomic_write_json(out_dir / "result.json", refusal_result)
        print(json.dumps({"ok": True, "status": refusal_result["status"], "reason": "empty_or_unusable", "result_path": str(out_dir / "result.json")}, ensure_ascii=False, indent=2))
        return 0

    # Re-run deduplication incorporating any manual_merges from draft (enforcing do_not_merge guard!)
    raw_records = brief.get("raw_records") or []
    dedup = deduplicate_records(raw_records, manual_merges=draft.get("manual_merges"))
    canonical_entries = dedup["canonical_entries"]
    canonical_by_id = {e["canonical_id"]: e for e in canonical_entries}
    key_to_canonical = dedup["key_to_canonical"]

    actionable_fixes: List[str] = []
    hard_errors: List[str] = []

    # Guard 1: Erroneous merge violating do_not_merge
    for em in dedup["erroneous_merges"]:
        msg = f"erroneous_merge_detected: {em['record_ids']} — {em['reason']}"
        hard_errors.append(msg)
        actionable_fixes.append(msg)

    # Guard 2: Zero-fabrication & metadata integrity
    for err in verify_metadata_integrity(draft, canonical_by_id):
        hard_errors.append(err)
        actionable_fixes.append(err)

    target_style = str(draft.get("target_style") or brief.get("target_style") or "gbt7714-2015").lower()
    if target_style not in ALLOWED_STYLES:
        hard_errors.append(f"Unsupported target_style '{target_style}'; allowed: {sorted(ALLOWED_STYLES)}")
        target_style = "gbt7714-2015"
    marker_style = str(draft.get("marker_style") or brief.get("marker_style") or "bracket").lower()
    if target_style in {"apa7", "apa", "gbt7714_author_year"}:
        marker_style = "author_year"
    elif target_style == "footnote":
        marker_style = "footnote"
    if marker_style not in ALLOWED_MARKER_STYLES:
        marker_style = "bracket"
    compress_ranges = bool(draft.get("compress_ranges", True))
    ref_heading = str(draft.get("reference_section_heading") or ("## 参考文献" if has_cjk(brief.get("manuscript_body", "")) else "## References"))

    # Apply manuscript edit_operations
    orig_body = brief.get("manuscript_body") or ""
    if isinstance(draft.get("manuscript_body_override"), str) and draft["manuscript_body_override"].strip():
        working_body = draft["manuscript_body_override"]
        applied_edits = [{"op_index": 0, "action": "manuscript_body_override", "reason": "Full body override from draft."}]
        edit_errors: List[str] = []
    else:
        working_body, applied_edits, edit_errors = apply_edit_operations(
            orig_body, draft.get("edit_operations") or [], set(canonical_by_id.keys())
        )
    for err in edit_errors:
        hard_errors.append(err)
        actionable_fixes.append(err)

    # Validate legacy_ref_map values against real canonical IDs
    legacy_map: Dict[str, str] = {}
    for k, v in (draft.get("legacy_ref_map") or {}).items():
        sv = str(v).strip()
        if not sv or sv.startswith("TODO"):
            continue
        if sv not in canonical_by_id and sv not in key_to_canonical:
            msg = f"fabricated_reference: legacy_ref_map['{k}'] -> '{sv}' does not exist in bibliography."
            hard_errors.append(msg)
            actionable_fixes.append(msg)
        else:
            legacy_map[str(k)] = sv

    # Scan citation markers in working_body & resolve to canonical IDs
    occurrences = extract_manuscript_citations(working_body) if working_body else []
    dangling_citations: List[Dict[str, Any]] = []
    cited_order: List[str] = []
    first_seen_meta: Dict[str, Dict[str, Any]] = {}
    old_tokens_by_cid: Dict[str, List[str]] = {}
    resolved_occurrences: List[Tuple[Dict[str, Any], List[str]]] = []

    for occ in occurrences:
        cids_for_occ: List[str] = []
        for item in occ["items"]:
            cid, method = resolve_citation_item(item, occ["kind"], canonical_entries, key_to_canonical, legacy_map)
            if not cid:
                dangling_citations.append(
                    {
                        "occ_id": occ["occ_id"],
                        "line": occ["line"],
                        "section_kind": occ["section_kind"],
                        "raw_marker": occ["raw_marker"],
                        "token": item,
                        "reason": method,
                    }
                )
            else:
                if cid not in cids_for_occ:
                    cids_for_occ.append(cid)
                if cid not in cited_order:
                    cited_order.append(cid)
                    first_seen_meta[cid] = {
                        "line": occ["line"],
                        "section": occ["section_kind"],
                    }
                old_tokens_by_cid.setdefault(cid, [])
                if item not in old_tokens_by_cid[cid]:
                    old_tokens_by_cid[cid].append(item)
        resolved_occurrences.append((occ, cids_for_occ))

    for dg in dangling_citations:
        msg = f"dangling_citation: line {dg['line']} ({dg['section_kind']}) {dg['raw_marker']} token='{dg['token']}' unresolved ({dg['reason']})."
        hard_errors.append(msg)
        actionable_fixes.append(msg)

    # Determine ordering & labels for cited references
    renumbering_map: List[Dict[str, Any]] = []
    formatted_references: List[str] = []
    cited_entries_ordered: List[Dict[str, Any]] = []
    uncited_entries: List[Dict[str, Any]] = []
    cid_to_num: Dict[str, int] = {}
    apa_suffixes: Dict[str, str] = {}

    if not working_body and canonical_entries:
        # Bibliography-only task: format all canonical entries cleanly
        cited_entries_ordered = list(canonical_entries)
        if target_style in {"apa7", "apa", "gbt7714_author_year"}:
            cited_entries_ordered.sort(
                key=lambda e: (
                    ((e["authors_parsed"][0].get("family_key") or e["authors_parsed"][0].get("norm_key") or "zzz") if e.get("authors_parsed") else "zzz"),
                    e.get("year") or "9999",
                    normalize_title(e.get("title", "")),
                )
            )
            apa_suffixes = compute_apa_year_suffixes(cited_entries_ordered)
            for e in cited_entries_ordered:
                suf = apa_suffixes.get(e["canonical_id"], "")
                formatted_references.append(
                    format_entry_apa7(e, suf) if target_style in {"apa7", "apa"} else format_entry_gbt7714(e, None)
                )
        else:
            for num, e in enumerate(cited_entries_ordered, start=1):
                cid_to_num[e["canonical_id"]] = num
                formatted_references.append(format_entry_gbt7714(e, num))
    else:
        cited_set = set(cited_order)
        uncited_entries = [e for e in canonical_entries if e["canonical_id"] not in cited_set]
        if marker_style == "author_year":
            cited_entries_ordered = [canonical_by_id[cid] for cid in cited_order]
            cited_entries_ordered.sort(
                key=lambda e: (
                    ((e["authors_parsed"][0].get("family_key") or e["authors_parsed"][0].get("norm_key") or "zzz") if e.get("authors_parsed") else "zzz"),
                    e.get("year") or "9999",
                    normalize_title(e.get("title", "")),
                )
            )
            apa_suffixes = compute_apa_year_suffixes(cited_entries_ordered)
            for e in cited_entries_ordered:
                cid = e["canonical_id"]
                suf = apa_suffixes.get(cid, "")
                label = f"({format_intext_apa7(e, suf)})"
                formatted_references.append(
                    format_entry_apa7(e, suf) if target_style in {"apa7", "apa"} else format_entry_gbt7714(e, None)
                )
                renumbering_map.append(
                    {
                        "canonical_id": cid,
                        "new_number": None,
                        "new_label": label,
                        "old_tokens": old_tokens_by_cid.get(cid, []),
                        "first_line": first_seen_meta[cid]["line"],
                        "first_section": first_seen_meta[cid]["section"],
                        "title": e["title"],
                        "source_record_ids": e["source_record_ids"],
                    }
                )
        else:
            for num, cid in enumerate(cited_order, start=1):
                cid_to_num[cid] = num
                e = canonical_by_id[cid]
                cited_entries_ordered.append(e)
                if marker_style == "footnote":
                    label = f"[^{num}]"
                    formatted_references.append(f"[^{num}]: {format_entry_gbt7714(e, None)}")
                else:
                    label = f"^[{num}]^" if marker_style == "superscript" else f"[{num}]"
                    formatted_references.append(format_entry_gbt7714(e, num))
                renumbering_map.append(
                    {
                        "canonical_id": cid,
                        "new_number": num,
                        "new_label": label,
                        "old_tokens": old_tokens_by_cid.get(cid, []),
                        "first_line": first_seen_meta[cid]["line"],
                        "first_section": first_seen_meta[cid]["section"],
                        "title": e["title"],
                        "source_record_ids": e["source_record_ids"],
                    }
                )

    # Rewrite manuscript body citation markers deterministically from back to front
    updated_body = working_body
    citation_change_records: List[Dict[str, Any]] = []
    if working_body:
        for occ, cids in reversed(resolved_occurrences):
            if not cids:
                continue
            if marker_style == "author_year":
                inner = "; ".join(
                    format_intext_apa7(canonical_by_id[c], apa_suffixes.get(c, ""))
                    for c in cids
                )
                new_marker = f"({inner})"
            elif marker_style == "footnote":
                nums = sorted({cid_to_num[c] for c in cids})
                new_marker = "".join(f"[^{n}]" for n in nums)
            else:
                nums = [cid_to_num[c] for c in cids]
                num_str = compress_number_list(nums, compress_ranges=compress_ranges)
                new_marker = f"^[{num_str}]^" if marker_style == "superscript" else f"[{num_str}]"

            if new_marker != occ["raw_marker"]:
                updated_body = updated_body[: occ["start"]] + new_marker + updated_body[occ["end"] :]
                citation_change_records.append(
                    {
                        "occ_id": occ["occ_id"],
                        "line": occ["line"],
                        "section_kind": occ["section_kind"],
                        "old_marker": occ["raw_marker"],
                        "new_marker": new_marker,
                        "canonical_ids": cids,
                    }
                )
        citation_change_records.reverse()

    # Verify numbering continuity 1..N for numeric/footnote mode
    if marker_style in {"bracket", "superscript", "footnote"} and cid_to_num:
        expected = list(range(1, len(cid_to_num) + 1))
        actual = sorted(cid_to_num.values())
        if actual != expected:
            msg = f"numbering_discontinuity: expected 1..{len(cid_to_num)}, got {actual}."
            hard_errors.append(msg)
            actionable_fixes.append(msg)

    # Assemble updated manuscript with synchronized references section
    if updated_body:
        ref_block = f"\n\n{ref_heading}\n\n" + "\n".join(formatted_references) if formatted_references else ""
        updated_manuscript = updated_body.rstrip() + ref_block + "\n"
    else:
        updated_manuscript = ""

    # Validate claim_citation_checks
    claim_checks = draft.get("claim_citation_checks") or []
    verified_claim_checks: List[Dict[str, Any]] = []
    cited_set_final = set(cited_order)
    for idx, cc in enumerate(claim_checks, start=1):
        if not isinstance(cc, dict):
            continue
        c_status = str(cc.get("alignment_status") or "").strip()
        cids = [str(c).strip() for c in (cc.get("cited_canonical_ids") or []) if str(c).strip()]
        basis = str(cc.get("evidence_basis") or "").strip()
        claim_text = str(cc.get("claim_text") or "").strip()
        loc = str(cc.get("location") or f"claim_{idx}")
        if c_status not in ALLOWED_ALIGNMENT_STATUS:
            msg = f"claim_citation_checks[{idx}]: invalid alignment_status '{c_status}'."
            hard_errors.append(msg)
            actionable_fixes.append(msg)
        for cid in cids:
            if cid not in canonical_by_id:
                msg = f"fabricated_reference: claim_citation_checks[{idx}] cites unknown canonical_id '{cid}'."
                hard_errors.append(msg)
                actionable_fixes.append(msg)
            elif working_body and cid not in cited_set_final:
                msg = f"unlinked_claim_citation: claim_citation_checks[{idx}] cites '{cid}' which is absent from updated manuscript."
                actionable_fixes.append(msg)
        if not basis or basis.startswith("TODO"):
            msg = f"claim_citation_checks[{idx}]: missing verified evidence_basis (still TODO or empty)."
            if mode == "final":
                hard_errors.append(msg)
            actionable_fixes.append(msg)
        verified_claim_checks.append(
            {
                "location": loc,
                "claim_text": claim_text,
                "cited_canonical_ids": cids,
                "alignment_status": c_status,
                "evidence_basis": basis,
            }
        )

    if working_body and not verified_claim_checks and mode == "final":
        msg = "missing_claim_alignment: final mode requires non-empty claim_citation_checks proving claim-reference grounding."
        hard_errors.append(msg)
        actionable_fixes.append(msg)

    # Check summary not left as TODO in final mode
    summary = str(draft.get("summary") or "").strip()
    if (not summary or summary.startswith("TODO")) and mode == "final":
        summary = (
            f"Processed {len(raw_records)} raw records into {len(canonical_entries)} canonical entries "
            f"({len(dedup['merged_groups'])} duplicate groups merged, {len(dedup['do_not_merge'])} do_not_merge guards); "
            f"synchronized {len(cited_entries_ordered)} citations in {target_style} format."
        )

    # Collect missing fields, manual reviews & uncertainty
    missing_fields_audit = [
        {
            "canonical_id": e["canonical_id"],
            "title": e["title"],
            "missing_fields": e["missing_fields"],
            "source_record_ids": e["source_record_ids"],
        }
        for e in canonical_entries
        if e["missing_fields"]
    ]
    manual_review_items: List[str] = list(OrderedDict.fromkeys(
        [str(x) for x in (draft.get("manual_review_items") or []) if str(x).strip()]
        + [f"Missing metadata in {m['canonical_id']}: {', '.join(m['missing_fields'])}" for m in missing_fields_audit]
        + [
            f"Claim alignment '{cc['alignment_status']}' at {cc['location']}: {cc['claim_text'][:80]}"
            for cc in verified_claim_checks
            if cc["alignment_status"] in {"mismatch", "insufficient_metadata", "needs_citation"}
        ]
    ))
    uncertainty: List[str] = list(OrderedDict.fromkeys(
        list(brief.get("parse_warnings") or [])
        + [str(x) for x in (draft.get("uncertainty") or []) if str(x).strip()]
        + ([f"{len(uncited_entries)} bibliography entries were not cited in manuscript and excluded from numbered list."] if uncited_entries else [])
    ))

    # Compute unified diff between original manuscript and updated manuscript
    orig_full = (orig_body.rstrip() + ("\n\n" + brief["manuscript_existing_refs"] if brief.get("manuscript_existing_refs") else "") + "\n") if orig_body else ""
    diff_lines = list(
        difflib.unified_diff(
            orig_full.splitlines(keepends=True),
            updated_manuscript.splitlines(keepends=True),
            fromfile=brief.get("manuscript_source") or "manuscript_original.md",
            tofile="manuscript_updated.md",
            n=2,
        )
    )
    diff_text = "".join(diff_lines)

    # Determine final status honestly
    if input_status == "missing_bibliography":
        computed_status = "partial"
        uncertainty.append("No bibliography records were found in input; manuscript citations remain unresolved.")
    elif hard_errors:
        computed_status = "partial"
    elif mode == "draft":
        computed_status = "partial"
    else:
        computed_status = "completed"

    # Write editable human-readable artifacts
    artifacts_manifest: Dict[str, str] = {"result_json": "result.json"}
    if updated_manuscript:
        atomic_write_text(out_dir / "manuscript_updated.md", updated_manuscript)
        artifacts_manifest["manuscript_updated"] = "manuscript_updated.md"

    ref_md_lines = [
        f"# Formatted References (`{target_style}`)",
        "",
        *formatted_references,
    ]
    if uncited_entries:
        ref_md_lines.extend(["", "## Uncited Bibliography Entries (Excluded from Cited List)", ""])
        for u in uncited_entries:
            ref_md_lines.append(f"- `{u['canonical_id']}`: {format_entry_gbt7714(u, None)}")
    atomic_write_text(out_dir / "references_formatted.md", "\n".join(ref_md_lines) + "\n")
    artifacts_manifest["references_formatted"] = "references_formatted.md"

    atomic_write_text(out_dir / "references_clean.bib", export_clean_bibtex(cited_entries_ordered or canonical_entries))
    artifacts_manifest["references_clean_bib"] = "references_clean.bib"

    dedup_and_audit = {
        "case_id": case_id,
        "mode": mode,
        "status": computed_status,
        "target_style": target_style,
        "marker_style": marker_style,
        "deduplication": {
            "raw_record_count": len(raw_records),
            "canonical_count": len(canonical_entries),
            "merged_groups": dedup["merged_groups"],
            "do_not_merge": dedup["do_not_merge"],
            "erroneous_merges": dedup["erroneous_merges"],
        },
        "renumbering_map": renumbering_map,
        "citation_changes": citation_change_records,
        "applied_edits": applied_edits,
        "dangling_citations": dangling_citations,
        "uncited_entries": [
            {"canonical_id": u["canonical_id"], "title": u["title"], "year": u["year"], "source_record_ids": u["source_record_ids"]}
            for u in uncited_entries
        ],
        "missing_fields_audit": missing_fields_audit,
        "claim_citation_checks": verified_claim_checks,
        "hard_errors": hard_errors,
        "actionable_fixes": actionable_fixes,
        "manuscript_diff": diff_text,
    }
    atomic_write_json(out_dir / "dedup_and_audit.json", dedup_and_audit)
    artifacts_manifest["dedup_and_audit"] = "dedup_and_audit.json"

    audit_md = render_audit_report(
        case_id=case_id,
        status=computed_status,
        target_style=target_style,
        marker_style=marker_style,
        dedup_info=dedup,
        renumbering_map=renumbering_map,
        uncited_entries=uncited_entries,
        dangling=dangling_citations,
        missing_fields=missing_fields_audit,
        claim_checks=verified_claim_checks,
        manual_review=manual_review_items,
        diff_text=diff_text,
        actionable_fixes=actionable_fixes,
    )
    atomic_write_text(out_dir / "audit_report.md", audit_md)
    artifacts_manifest["audit_report"] = "audit_report.md"

    # Build atomic result.json dynamically aligned to output_contract
    sources_list = list(OrderedDict.fromkeys(
        ([brief["manuscript_source"]] if brief.get("manuscript_source") else [])
        + list(brief.get("bibliography_sources") or [])
    ))
    change_log = applied_edits + citation_change_records

    base_result = {
        "case_id": case_id,
        "status": computed_status,
        "summary": summary,
        "target_style": target_style,
        "marker_style": marker_style,
        "updated_manuscript": updated_manuscript,
        "formatted_references": formatted_references,
        "renumbering_map": renumbering_map,
        "citation_mappings": citation_change_records,
        "deduplication": dedup_and_audit["deduplication"],
        "claim_citation_checks": verified_claim_checks,
        "missing_fields_audit": missing_fields_audit,
        "uncited_entries": dedup_and_audit["uncited_entries"],
        "dangling_citations": dangling_citations,
        "sources": sources_list,
        "change_log": change_log,
        "manual_review_items": manual_review_items,
        "uncertainty": uncertainty,
        "audit_summary": {
            "mode": mode,
            "raw_records": len(raw_records),
            "canonical_entries": len(canonical_entries),
            "cited_entries": len(cited_entries_ordered),
            "uncited_entries": len(uncited_entries),
            "merged_groups": len(dedup["merged_groups"]),
            "do_not_merge_guards": len(dedup["do_not_merge"]),
            "dangling_citations": len(dangling_citations),
            "hard_errors": len(hard_errors),
        },
        "artifacts": artifacts_manifest,
    }
    final_result = align_result_to_contract(base_result, contract, extra_fields)
    atomic_write_json(out_dir / "result.json", final_result)

    gate_passed = (len(hard_errors) == 0) if mode == "final" else True
    report = {
        "ok": gate_passed,
        "mode": mode,
        "status": final_result["status"],
        "result_path": str(out_dir / "result.json"),
        "artifacts": artifacts_manifest,
        "counts": base_result["audit_summary"],
        "actionable_fixes": actionable_fixes,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if gate_passed else 2


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Citation & Reference Management Studio (Writing 04)")
    sub = p.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="Parse inputs, deduplicate bibliography, audit citations, and emit draft template.")
    p_prep.add_argument("--input-dir", default="/input", help="Input directory containing case.json, task.md, manuscript, bibliography.")
    p_prep.add_argument("--work-dir", default="/app/work", help="Working directory for intermediate artifacts.")
    p_prep.set_defaults(func=cmd_prep)

    p_read = sub.add_parser("read", help="Paginated or regex-search reader over ingested sources.")
    p_read.add_argument("--work-dir", default="/app/work")
    p_read.add_argument("--source", default="", help="Source key from work_index.json.")
    p_read.add_argument("--search", default="", help="Regex search pattern.")
    p_read.add_argument("--start", type=int, default=0)
    p_read.add_argument("--limit", type=int, default=40)
    p_read.set_defaults(func=cmd_read)

    p_build = sub.add_parser("build", help="Apply edits, renumber, format, verify, and publish atomic deliverables.")
    p_build.add_argument("--work-dir", default="/app/work")
    p_build.add_argument("--out-dir", default="/app/output")
    p_build.add_argument("--draft", default="", help="Path to edited draft JSON (defaults to <work-dir>/draft.json).")
    p_build.add_argument("--extra-fields", default="", help="Optional JSON path or inline JSON string for extra contract fields.")
    p_build.add_argument("--mode", choices=["draft", "final"], default="draft")
    p_build.set_defaults(func=cmd_build)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
