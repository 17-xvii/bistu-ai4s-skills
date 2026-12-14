#!/usr/bin/env python3
"""写作08｜引言与相关工作写作（intro-related-work-studio）确定性准备与核验构建工具。

仅使用 Python 3.9+ 标准库实现核心功能；若输入包含 PDF 文件，则按需尝试调用预装的
pdftotext / pypdf / fitz，缺失时诚实降级记录到 uncertainty，绝不编造内容。
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

VERSION = "1.0.0"

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".json", ".jsonl", ".bib", ".ris",
    ".csv", ".tsv", ".tex", ".yaml", ".yml", ".xml", ".html", ".htm", ".rst",
}
PDF_EXTENSIONS = {".pdf"}

TASK_FILENAME_HINTS = (
    "task", "prompt", "instruction", "rubric", "requirement", "guideline",
    "contract", "spec", "case", "brief",
)
LIT_FILENAME_HINTS = (
    "ref", "bib", "lit", "related", "prior", "citation", "paper_list",
    "papers", "corpus", "reading", "survey", "library", "bibliography",
    "external", "literature", "scholar",
)
SELF_FILENAME_HINTS = (
    "our", "self", "manuscript", "method", "experiment", "result",
    "ablation", "draft", "body", "table", "figure", "caption",
    "finding", "approach", "eval", "paper_draft", "own", "study",
)

SELF_SECTION_HINTS = re.compile(
    r"(?:^|\b)(our\s+(?:method|approach|work|model|framework|experiment|results?)|"
    r"methodology|methods?|experiments?|experimental\s+results?|evaluation|ablation|"
    r"tables?\s+and\s+figures?|main\s+results?|本文方法|本文工作|研究方法|实验设置|"
    r"实验结果|消融实验|主要结果|图表|定量结果)(?:\b|$)",
    re.IGNORECASE,
)
LIT_SECTION_HINTS = re.compile(
    r"(?:^|\b)(references?|bibliography|related\s+literature|literature\s+(?:pool|list|notes|bank|summary)|"
    r"prior\s+work|candidate\s+citations?|external\s+papers?|参考文献|文献库|待引文献|"
    r"相关文献|已有研究|外部文献|文献摘要)(?:\b|$)",
    re.IGNORECASE,
)

# 空转套话检测规则（中英文）
CLICHE_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("zh_widespread_attention", re.compile(r"近年来[^。！？\n]{0,28}(?:受到|引起|获得)[^。！？\n]{0,12}(?:广泛关注|高度重视|越来越多.{0,4}关注)")),
    ("zh_rapid_development", re.compile(r"随着[^。！？\n]{0,24}(?:快速发展|飞速发展|迅猛发展|不断发展|日益普及)")),
    ("zh_hot_topic", re.compile(r"(?:已成为|已经成为)[^。！？\n]{0,16}(?:研究热点|热门领域|热门话题|关注焦点)")),
    ("zh_important_role", re.compile(r"(?:扮演着|发挥着)越来越重要的作用")),
    ("en_increasing_attention", re.compile(r"\bin recent years,?\s+[^.!?\n]{0,50}\b(?:has|have)\s+(?:attracted|drawn|gained|received)\s+(?:increasing|widespread|growing|considerable|significant)\s+attention", re.IGNORECASE)),
    ("en_rapid_development", re.compile(r"\bwith the rapid development of\b", re.IGNORECASE)),
    ("en_important_role", re.compile(r"\bplays?\s+an\s+increasingly\s+important\s+role\b", re.IGNORECASE)),
    ("en_hot_topic", re.compile(r"\bhas\s+become\s+a\s+hot\s+(?:research\s+)?topic\b", re.IGNORECASE)),
]

COMPARATIVE_MARKERS_RE = re.compile(
    r"(?:相比之下|相较于|相比于|不同于|与[^，。；\n]{1,18}不同|然而|但是|不过|局限在于|"
    r"不足之处|共同局限|共同缺陷|权衡|取舍|适用条件|相比|对照|另一方面|"
    r"\bin contrast\b|\bwhereas\b|\bunlike\b|\bcompared (?:with|to)\b|"
    r"\bhowever\b|\btrade-?offs?\b|\blimitations?\b|\bsuffers? from\b|"
    r"\bconversely\b|\bon the other hand\b|\bby comparison\b|\bwhile\b)",
    re.IGNORECASE,
)

CHRONO_SENTENCE_RE = re.compile(
    r"(?:(?:在\s*)?(19\d{2}|20\d{2})\s*年[^。！？\n]{0,30}(?:提出|设计|构建|引入|采用|使用|发表)|"
    r"[A-Z][A-Za-z\-]+(?:\s+et\s+al\.|\s+(?:and|&)\s+[A-Z][A-Za-z\-]+)?\s*\((19\d{2}|20\d{2})\)\s+"
    r"(?:[a-z]+\s+){0,2}(?:proposed|introduced|presented|developed|designed|built|used|applied|studied))",
    re.IGNORECASE,
)

NON_AUTHOR_EN_WORDS = {
    "in", "since", "from", "by", "as", "for", "table", "figure", "section",
    "model", "method", "dataset", "benchmark", "version", "release", "year",
    "years", "circa", "around", "about", "until", "after", "before", "during",
    "phase", "stage", "step", "case", "study", "report", "survey", "paper",
}

NON_CITATION_BRACKET_RE = re.compile(
    r"^(?:fig(?:ure)?\.?\s*\d+|tab(?:le)?\.?\s*\d+|eq(?:uation)?\.?\s*\d+|sec(?:tion)?\.?\s*\d+|"
    r"表\s*\d+|图\s*\d+|公式\s*\d+|todo|tbd|illustrative.*|author[_ ]judgment|evidence|gap[-_]?\d+|"
    r"c\d+|g\d+|self[-_]?\d+.*|lit[-_]?\d+.*|note|warning|ref|citation needed)$",
    re.IGNORECASE,
)

VALID_CLAIM_TYPES = {"evidence_backed", "literature_derived", "author_judgment"}


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(content, encoding="utf-8", newline="\n")
    os.replace(tmp_path, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def read_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, f"Failed to parse JSON {path.name}: {exc}"


def normalize_for_match(text: str) -> str:
    """规范化空白与常见中英文标点，供逐字子串锚点核验使用。"""
    s = text.strip()
    trans = str.maketrans({
        "“": '"', "”": '"', "‘": "'", "’": "'",
        "—": "-", "–": "-", "－": "-", "−": "-",
        "，": ",", "。": ".", "：": ":", "；": ";",
        "（": "(", "）": ")", "【": "[", "】": "]",
        "\u00a0": " ", "\u3000": " ",
    })
    s = s.translate(trans)
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def extract_pdf_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """优雅尝试提取 PDF 文本；缺失工具时不报错崩溃，返回清晰降级说明。"""
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(path), "-"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout, None
        except Exception as exc:
            return None, f"pdftotext failed on {path.name}: {exc}"

    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        joined = "\n\n".join(p.strip() for p in pages if p.strip())
        if joined:
            return joined, None
    except Exception:
        pass

    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        pages = [page.get_text("text") for page in doc]
        joined = "\n\n".join(p.strip() for p in pages if p.strip())
        if joined:
            return joined, None
    except Exception:
        pass

    return None, (
        f"PDF file {path.name} could not be parsed because neither pdftotext nor pypdf/PyMuPDF "
        "produced extractable text (may be scanned PDF or missing PDF extractor)."
    )


def classify_filename(rel_path: str) -> Optional[str]:
    lower = rel_path.lower()
    name = Path(lower).name
    ext = Path(lower).suffix
    if ext in {".bib", ".ris"}:
        return "external_literature"
    if any(tok in name for tok in LIT_FILENAME_HINTS):
        return "external_literature"
    if any(tok in name for tok in SELF_FILENAME_HINTS):
        return "self_manuscript"
    if any(tok in name for tok in TASK_FILENAME_HINTS):
        return "task_spec"
    return None


def classify_text_content(text: str) -> str:
    lit_score = 0
    self_score = 0
    if re.search(r"@\w+\s*\{[^,]+,", text):
        lit_score += 5
    if LIT_SECTION_HINTS.search(text):
        lit_score += 2
    if re.search(r"\bdoi\s*[:=]\s*10\.\d{4,}", text, re.IGNORECASE):
        lit_score += 2
    if len(re.findall(r"(?:^|\n)\s*(?:\[\d+\]|\[@[\w\-:]+\]|\d+\.\s+[A-Z\u4e00-\u9fff])", text)) >= 2:
        lit_score += 3

    if SELF_SECTION_HINTS.search(text):
        self_score += 3
    if re.search(r"(?:本文提出|我们提出|我们的模型|我们的方法|消融实验|表\s*\d+|图\s*\d+|our\s+(?:method|model|framework|approach|experiments?)|we\s+propose|table\s*\d+|fig(?:ure)?\.?\s*\d+)", text, re.IGNORECASE):
        self_score += 3

    if lit_score > self_score and lit_score >= 2:
        return "external_literature"
    return "self_manuscript"


def extract_first_author_surname(authors: Sequence[str]) -> str:
    if not authors:
        return ""
    first = str(authors[0]).strip()
    if not first:
        return ""
    first = re.sub(r"\s+et\s+al\.?$", "", first, flags=re.IGNORECASE).strip()
    first = re.sub(r"等$", "", first).strip()
    if "," in first:
        return first.split(",", 1)[0].strip()
    # 纯中文姓名直接返回全名，检索时同时兼容首字姓氏
    if re.fullmatch(r"[\u4e00-\u9fff·]{2,6}", first):
        return first
    parts = first.split()
    return parts[-1].strip(".") if parts else first


def split_authors_string(raw: str) -> List[str]:
    cleaned = re.sub(r"[\{\}]", "", raw or "").strip()
    if not cleaned:
        return []
    if re.search(r"\s+and\s+", cleaned, re.IGNORECASE):
        parts = re.split(r"\s+and\s+", cleaned, flags=re.IGNORECASE)
    elif ";" in cleaned:
        parts = cleaned.split(";")
    elif "、" in cleaned:
        parts = cleaned.split("、")
    else:
        # 处理 "Smith, J., Lee, K." 或单个作者 "Smith, J."
        if cleaned.count(",") >= 2 and re.search(r",\s*[A-Z]\.", cleaned):
            parts = re.split(r"(?<=\.)\s*,\s*", cleaned)
        elif "," in cleaned and not re.search(r",\s*[A-Z]\.?$", cleaned):
            # 可能是 "Zhang, Wang, Li"
            tokens = [p.strip() for p in cleaned.split(",") if p.strip()]
            if all(" " not in t for t in tokens):
                parts = tokens
            else:
                parts = [cleaned]
        else:
            parts = [cleaned]
    return [p.strip() for p in parts if p.strip()]


def build_citation_aliases(entry: Dict[str, Any], index_num: int) -> List[str]:
    aliases: List[str] = []
    key = entry.get("citation_key", "")
    if key:
        aliases.extend([key, f"@{key}", f"[@{key}]", f"[{key}]"])
    aliases.append(f"[{index_num}]")
    surname = entry.get("first_author_surname", "")
    year = str(entry.get("year", "")).strip()
    if surname and year:
        aliases.append(f"{surname} ({year})")
        aliases.append(f"({surname}, {year})")
        aliases.append(f"{surname} et al. ({year})")
        aliases.append(f"({surname} et al., {year})")
        aliases.append(f"{surname}等 ({year})")
        aliases.append(f"({surname}等, {year})")
    return list(dict.fromkeys(aliases))


def parse_bibtex_entries(text: str, source_id: str, rel_path: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    i = 0
    n = len(text)
    idx = 0
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        m = re.match(r"@(\w+)\s*\{", text[at:])
        if not m:
            i = at + 1
            continue
        entry_type = m.group(1).lower()
        if entry_type in {"comment", "preamble", "string"}:
            i = at + m.end()
            continue
        start_body = at + m.end()
        depth = 1
        j = start_body
        while j < n and depth > 0:
            ch = text[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            j += 1
        raw_block = text[at:j]
        body = text[start_body : j - 1].strip()
        i = j
        if "," not in body:
            continue
        cite_key, fields_str = body.split(",", 1)
        cite_key = cite_key.strip()
        fields: Dict[str, str] = {}
        k = 0
        fn = len(fields_str)
        while k < fn:
            while k < fn and fields_str[k] in " \t\r\n,":
                k += 1
            if k >= fn:
                break
            fm = re.match(r"([A-Za-z_][\w\-]*)\s*=\s*", fields_str[k:])
            if not fm:
                break
            fname = fm.group(1).lower()
            k += fm.end()
            if k >= fn:
                break
            if fields_str[k] == "{":
                d = 1
                vstart = k + 1
                k += 1
                while k < fn and d > 0:
                    if fields_str[k] == "{":
                        d += 1
                    elif fields_str[k] == "}":
                        d -= 1
                    k += 1
                val = fields_str[vstart : k - 1]
            elif fields_str[k] == '"':
                vstart = k + 1
                k += 1
                while k < fn:
                    if fields_str[k] == '"' and fields_str[k - 1] != "\\":
                        break
                    k += 1
                val = fields_str[vstart:k]
                k += 1
            else:
                vstart = k
                while k < fn and fields_str[k] not in ",\r\n":
                    k += 1
                val = fields_str[vstart:k]
            fields[fname] = re.sub(r"\s+", " ", val.replace("{", "").replace("}", "")).strip()

        idx += 1
        authors = split_authors_string(fields.get("author", ""))
        year_m = re.search(r"(19\d{2}|20\d{2})", fields.get("year", ""))
        year = year_m.group(1) if year_m else ""
        entry = {
            "citation_key": cite_key,
            "ref_number": idx,
            "source_id": source_id,
            "paragraph_id": f"{source_id}:R{idx:03d}",
            "source_path": rel_path,
            "entry_type": entry_type,
            "authors": authors,
            "first_author_surname": extract_first_author_surname(authors),
            "year": year,
            "title": fields.get("title", ""),
            "venue": fields.get("journal") or fields.get("booktitle") or fields.get("venue") or fields.get("publisher") or "",
            "doi": fields.get("doi", ""),
            "abstract": fields.get("abstract", ""),
            "key_findings": fields.get("findings") or fields.get("summary") or "",
            "limitations": fields.get("limitations") or fields.get("note") or "",
            "raw_text": raw_block.strip(),
        }
        entry["citation_aliases"] = build_citation_aliases(entry, idx)
        entries.append(entry)
    return entries


def parse_structured_lit_items(items: Sequence[Any], source_id: str, rel_path: str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            parsed = parse_text_literature_entries(item, source_id, rel_path, start_idx=idx)
            entries.extend(parsed)
            continue
        if not isinstance(item, dict):
            continue
        raw_authors = item.get("authors") or item.get("author") or []
        if isinstance(raw_authors, str):
            authors = split_authors_string(raw_authors)
        elif isinstance(raw_authors, list):
            authors = [str(a).strip() for a in raw_authors if str(a).strip()]
        else:
            authors = []
        year_m = re.search(r"(19\d{2}|20\d{2})", str(item.get("year") or item.get("date") or ""))
        year = year_m.group(1) if year_m else ""
        surname = extract_first_author_surname(authors)
        cite_key = str(
            item.get("citation_key") or item.get("cite_key") or item.get("bibtex_key")
            or item.get("key") or item.get("id") or ""
        ).strip()
        if not cite_key:
            slug = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "", surname or f"ref{idx}").lower()
            cite_key = f"{slug}{year}" if year else f"{slug}_{idx}"
        entry = {
            "citation_key": cite_key,
            "ref_number": int(item.get("ref_number") or idx),
            "source_id": source_id,
            "paragraph_id": f"{source_id}:R{idx:03d}",
            "source_path": rel_path,
            "entry_type": str(item.get("type") or "article"),
            "authors": authors,
            "first_author_surname": surname,
            "year": year,
            "title": str(item.get("title") or "").strip(),
            "venue": str(item.get("venue") or item.get("journal") or item.get("booktitle") or item.get("conference") or "").strip(),
            "doi": str(item.get("doi") or "").strip(),
            "abstract": str(item.get("abstract") or item.get("summary") or "").strip(),
            "key_findings": str(item.get("key_findings") or item.get("findings") or item.get("conclusion") or "").strip(),
            "limitations": str(item.get("limitations") or item.get("limitation") or item.get("notes") or "").strip(),
            "raw_text": json.dumps(item, ensure_ascii=False),
        }
        entry["citation_aliases"] = build_citation_aliases(entry, entry["ref_number"])
        entries.append(entry)
    return entries


def parse_text_literature_entries(
    text: str, source_id: str, rel_path: str, start_idx: int = 1
) -> List[Dict[str, Any]]:
    """从 Markdown / 纯文本参考文献列表或文献笔记中抽取条目。"""
    # 若内含 BibTeX 块，优先走 BibTeX 解析
    if re.search(r"@\w+\s*\{[^,]+,", text):
        bib_entries = parse_bibtex_entries(text, source_id, rel_path)
        if bib_entries:
            return bib_entries

    blocks: List[str] = []
    # 尝试按 Markdown 二/三级标题切分单篇文献笔记
    heading_chunks = re.split(r"(?m)(?=^#{2,4}\s+)", text.strip())
    heading_chunks = [c.strip() for c in heading_chunks if c.strip()]
    if len(heading_chunks) >= 2 and sum(1 for c in heading_chunks if re.search(r"(19\d{2}|20\d{2})", c)) >= 2:
        blocks = heading_chunks
    else:
        # 尝试按编号或列表条目切分
        line_chunks = re.split(r"(?m)(?=^(?:\[\d+\]|\[@?[\w\-:]+\]|\d+\.\s+|-\s+(?:\[@?[\w\-:]+\]|[\*\[])))", text.strip())
        line_chunks = [c.strip() for c in line_chunks if len(c.strip()) > 15]
        if line_chunks:
            blocks = line_chunks
        else:
            blocks = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if len(p.strip()) > 15]

    entries: List[Dict[str, Any]] = []
    idx = start_idx - 1
    for blk in blocks:
        # 跳过纯章节大标题而无具体文献内容的段落
        if blk.startswith("#") and "\n" not in blk and not re.search(r"(19\d{2}|20\d{2})", blk):
            continue
        year_m = re.search(r"(19\d{2}|20\d{2})", blk)
        if not year_m and not re.search(r"\[@?[\w\-:]+\]|doi\s*:", blk, re.IGNORECASE):
            continue
        idx += 1
        year = year_m.group(1) if year_m else ""
        # 提取显式 key
        key_m = re.search(r"\[@([A-Za-z0-9_\-:]+)\]|key\s*[:：]\s*([A-Za-z0-9_\-:]+)|\[([A-Za-z][A-Za-z0-9_\-:]{2,})\]", blk, re.IGNORECASE)
        explicit_key = next((g for g in key_m.groups() if g), "") if key_m else ""
        num_m = re.match(r"^(?:#{2,4}\s+)?(?:\[(\d+)\]|(\d+)\.)", blk)
        ref_num = int(num_m.group(1) or num_m.group(2)) if num_m else idx

        # 尝试提取作者、标题、期刊、局限
        authors: List[str] = []
        author_line = re.search(r"(?:authors?|作者)\s*[:：]\s*(.+)", blk, re.IGNORECASE)
        if author_line:
            authors = split_authors_string(author_line.group(1).strip())
        else:
            first_line = blk.splitlines()[0]
            cleaned = re.sub(r"^(?:#{2,4}\s+|-\s+|\[\d+\]\s*|\d+\.\s*|\[@?[\w\-:]+\]\s*)", "", first_line).strip()
            pre_year = cleaned.split(f"({year})")[0] if year and f"({year})" in cleaned else cleaned.split(".")[0]
            if 1 <= len(pre_year) <= 90:
                authors = split_authors_string(pre_year.strip(" -—–:,，。"))

        surname = extract_first_author_surname(authors)
        if not explicit_key:
            slug = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", "", surname or f"ref{ref_num}").lower()
            explicit_key = f"{slug}{year}" if year else f"ref{ref_num}"

        title_m = re.search(r"(?:title|标题)\s*[:：]\s*(.+)", blk, re.IGNORECASE)
        venue_m = re.search(r"(?:venue|journal|conference|期刊|会议|来源)\s*[:：]\s*(.+)", blk, re.IGNORECASE)
        doi_m = re.search(r"(10\.\d{4,9}/[^\s,;]+)", blk, re.IGNORECASE)
        lim_m = re.search(r"(?:limitations?|局限|不足)\s*[:：]\s*(.+)", blk, re.IGNORECASE)
        find_m = re.search(r"(?:findings?|conclusion|核心结论|主要发现|方法)\s*[:：]\s*(.+)", blk, re.IGNORECASE)

        entry = {
            "citation_key": explicit_key,
            "ref_number": ref_num,
            "source_id": source_id,
            "paragraph_id": f"{source_id}:R{idx:03d}",
            "source_path": rel_path,
            "entry_type": "text_entry",
            "authors": authors,
            "first_author_surname": surname,
            "year": year,
            "title": title_m.group(1).strip() if title_m else blk.splitlines()[0][:140].strip(),
            "venue": venue_m.group(1).strip() if venue_m else "",
            "doi": doi_m.group(1).rstrip(".") if doi_m else "",
            "abstract": blk[:500].strip(),
            "key_findings": find_m.group(1).strip() if find_m else "",
            "limitations": lim_m.group(1).strip() if lim_m else "",
            "raw_text": blk.strip(),
        }
        entry["citation_aliases"] = build_citation_aliases(entry, ref_num)
        entries.append(entry)
    return entries


def split_self_paragraphs(text: str, source_id: str, rel_path: str) -> List[Dict[str, Any]]:
    """把本文自身底稿切分为带稳定 paragraph_id、section_hint 与数字/图表线索的证据段落。"""
    paragraphs: List[Dict[str, Any]] = []
    current_heading = "general"
    raw_blocks = re.split(r"\n\s*\n", text.strip())
    p_idx = 0
    for blk in raw_blocks:
        blk = blk.strip()
        if not blk:
            continue
        lines = blk.splitlines()
        if lines[0].startswith("#"):
            current_heading = re.sub(r"^#+\s*", "", lines[0]).strip()
            rest = "\n".join(lines[1:]).strip()
            if not rest:
                continue
            blk = rest

        p_idx += 1
        lower_h = current_heading.lower()
        section_hint = "general"
        if any(k in lower_h for k in ("method", "approach", "architecture", "algorithm", "方法", "模型", "架构")):
            section_hint = "method"
        elif any(k in lower_h for k in ("experiment", "result", "eval", "ablation", "实验", "结果", "消融", "评估")):
            section_hint = "experiment"
        elif any(k in lower_h for k in ("table", "figure", "fig", "表", "图")):
            section_hint = "figure_table"
        elif any(k in lower_h for k in ("abstract", "summary", "摘要", "概述")):
            section_hint = "abstract"
        elif any(k in lower_h for k in ("limit", "discussion", "conclusion", "局限", "讨论", "结论")):
            section_hint = "discussion"

        metrics = extract_quant_tokens(blk)
        fig_tabs = re.findall(r"(?:Table|Tab\.?|Figure|Fig\.?)\s*\d+[A-Za-z]?|[图表]\s*\d+", blk, re.IGNORECASE)
        paragraphs.append({
            "source_id": source_id,
            "paragraph_id": f"{source_id}:P{p_idx:03d}",
            "source_path": rel_path,
            "heading": current_heading,
            "section_hint": section_hint,
            "text": blk,
            "quant_tokens": metrics,
            "figure_table_refs": list(dict.fromkeys(fig_tabs)),
        })
    return paragraphs


def extract_quant_tokens(text: str) -> List[str]:
    """抽取显著定量数值（百分比、小数、带正负号增幅、倍率等），排除孤立年份与编号。"""
    tokens: List[str] = []
    for m in re.finditer(
        r"(?:[+\-±]\s*\d+(?:\.\d+)?%?(?:\s*(?:pp|pts|%|x|×|ms|s|GB|MB))?|"
        r"\b\d+\.\d+%?(?:\s*(?:x|×|ms|s|GB|MB))?|"
        r"\b\d+(?:\.\d+)?%|\b\d+(?:\.\d+)?\s*[x×])",
        text,
        re.IGNORECASE,
    ):
        tok = re.sub(r"\s+", "", m.group(0))
        if re.fullmatch(r"(?:19|20)\d{2}", tok):
            continue
        tokens.append(tok)
    return list(dict.fromkeys(tokens))


def parse_output_contract(case_obj: Dict[str, Any]) -> Dict[str, Any]:
    """动态解析 case.json 中的 output_contract，支持列表/字典/JSON Schema 与状态枚举。"""
    raw = case_obj.get("output_contract")
    if not isinstance(raw, dict):
        raw = case_obj.get("contract") if isinstance(case_obj.get("contract"), dict) else {}

    required_fields: List[str] = []
    field_specs: Dict[str, Dict[str, Any]] = {}
    allowed_statuses: List[str] = []

    if isinstance(raw.get("required_fields"), list):
        required_fields.extend(str(f) for f in raw["required_fields"] if isinstance(f, str))
    if isinstance(raw.get("required"), list):
        required_fields.extend(str(f) for f in raw["required"] if isinstance(f, str))

    props = raw.get("properties")
    if not isinstance(props, dict) and isinstance(raw.get("schema"), dict):
        schema = raw["schema"]
        if isinstance(schema.get("required"), list):
            required_fields.extend(str(f) for f in schema["required"] if isinstance(f, str))
        if isinstance(schema.get("properties"), dict):
            props = schema["properties"]
    if not isinstance(props, dict) and isinstance(raw.get("fields"), dict):
        props = raw["fields"]

    if isinstance(props, dict):
        for fname, spec in props.items():
            if isinstance(spec, dict):
                field_specs[fname] = spec
                if spec.get("required") is True:
                    required_fields.append(fname)
                if fname == "status" and isinstance(spec.get("enum"), list):
                    allowed_statuses = [str(v) for v in spec["enum"]]
            else:
                field_specs[fname] = {"type": str(spec)}

    if not allowed_statuses and isinstance(raw.get("status_enum"), list):
        allowed_statuses = [str(v) for v in raw["status_enum"]]
    if not allowed_statuses:
        allowed_statuses = ["completed", "partial", "refused", "error"]

    # 确保 case_id 与 status 在契约视图里可见
    dedup_req = list(dict.fromkeys(required_fields))
    return {
        "raw": raw,
        "required_fields": dedup_req,
        "field_specs": field_specs,
        "allowed_statuses": allowed_statuses,
        "citation_style": str(
            raw.get("citation_style") or case_obj.get("citation_style")
            or (case_obj.get("constraints") or {}).get("citation_style", "")
            if isinstance(case_obj.get("constraints"), dict) else ""
        ).strip() or "auto",
        "language": str(
            raw.get("language") or case_obj.get("language")
            or (case_obj.get("constraints") or {}).get("language", "")
            if isinstance(case_obj.get("constraints"), dict) else ""
        ).strip() or "auto",
    }


def extract_embedded_case_materials(case_obj: Dict[str, Any]) -> Tuple[List[Tuple[str, str]], List[Tuple[str, Any]]]:
    """从 case.json 内嵌字段提取本文底稿与外部文献（若组织方将材料直接内联于 case.json）。"""
    self_items: List[Tuple[str, str]] = []
    lit_items: List[Tuple[str, Any]] = []

    self_keys = ("manuscript", "our_work", "self_draft", "method_notes", "experiment_results", "paper_draft", "author_notes")
    lit_keys = ("references", "literature", "bibliography", "citations", "papers", "related_papers", "reference_pool")

    for k in self_keys:
        val = case_obj.get(k)
        if isinstance(val, str) and val.strip():
            self_items.append((f"case.json#{k}", val.strip()))
        elif isinstance(val, (dict, list)) and val:
            self_items.append((f"case.json#{k}", json.dumps(val, ensure_ascii=False, indent=2)))

    for k in lit_keys:
        val = case_obj.get(k)
        if isinstance(val, list) and val:
            lit_items.append((f"case.json#{k}", val))
        elif isinstance(val, str) and val.strip():
            lit_items.append((f"case.json#{k}", val.strip()))
        elif isinstance(val, dict) and val:
            lit_items.append((f"case.json#{k}", [val]))

    return self_items, lit_items


def split_mixed_markdown(text: str) -> Tuple[str, str]:
    """若单个 Markdown 文件混合了本文方法实验与文献列表，按二级标题拆分为两层。"""
    chunks = re.split(r"(?m)(?=^#{1,2}\s+)", text.strip())
    if len(chunks) <= 1:
        return "", ""
    self_parts: List[str] = []
    lit_parts: List[str] = []
    for ch in chunks:
        first_line = ch.splitlines()[0] if ch.splitlines() else ""
        if LIT_SECTION_HINTS.search(first_line):
            lit_parts.append(ch)
        elif SELF_SECTION_HINTS.search(first_line):
            self_parts.append(ch)
    if self_parts and lit_parts:
        return "\n\n".join(self_parts), "\n\n".join(lit_parts)
    return "", ""


def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    warnings: List[str] = []
    unreadable_files: List[Dict[str, str]] = []

    if not input_dir.exists():
        warnings.append(f"Input directory does not exist: {input_dir}")

    case_obj: Dict[str, Any] = {}
    case_path = input_dir / "case.json"
    if case_path.exists():
        parsed, err = read_json_safe(case_path)
        if err or not isinstance(parsed, dict):
            warnings.append(err or "case.json root is not a JSON object.")
        else:
            case_obj = parsed
    else:
        warnings.append("case.json not found in input directory; using fallback case_id and default contract.")

    task_md = ""
    task_path = input_dir / "task.md"
    if task_path.exists():
        try:
            task_md = task_path.read_text(encoding="utf-8", errors="replace").strip()
        except Exception as exc:
            warnings.append(f"Failed to read task.md: {exc}")

    case_id = str(case_obj.get("case_id") or case_obj.get("id") or "unknown-case").strip()
    contract = parse_output_contract(case_obj)

    self_sources: List[Dict[str, Any]] = []
    lit_sources: List[Dict[str, Any]] = []
    task_sources: List[Dict[str, Any]] = []
    self_paragraphs: List[Dict[str, Any]] = []
    literature_catalog: List[Dict[str, Any]] = []

    self_counter = 0
    lit_counter = 0

    def register_self(rel_path: str, text: str) -> None:
        nonlocal self_counter
        self_counter += 1
        sid = f"SELF-{self_counter:02d}"
        paras = split_self_paragraphs(text, sid, rel_path)
        self_sources.append({
            "source_id": sid,
            "path": rel_path,
            "layer": "self_manuscript",
            "char_count": len(text),
            "paragraph_count": len(paras),
        })
        self_paragraphs.extend(paras)

    def register_lit_text(rel_path: str, text: str) -> None:
        nonlocal lit_counter
        lit_counter += 1
        sid = f"LIT-{lit_counter:02d}"
        entries = parse_text_literature_entries(text, sid, rel_path)
        lit_sources.append({
            "source_id": sid,
            "path": rel_path,
            "layer": "external_literature",
            "char_count": len(text),
            "entry_count": len(entries),
        })
        literature_catalog.extend(entries)

    def register_lit_items(rel_path: str, items: Sequence[Any]) -> None:
        nonlocal lit_counter
        lit_counter += 1
        sid = f"LIT-{lit_counter:02d}"
        entries = parse_structured_lit_items(items, sid, rel_path)
        lit_sources.append({
            "source_id": sid,
            "path": rel_path,
            "layer": "external_literature",
            "entry_count": len(entries),
        })
        literature_catalog.extend(entries)

    # 1) 提取 case.json 内嵌材料
    emb_self, emb_lit = extract_embedded_case_materials(case_obj)
    for label, txt in emb_self:
        register_self(label, txt)
    for label, payload in emb_lit:
        if isinstance(payload, list):
            register_lit_items(label, payload)
        else:
            register_lit_text(label, str(payload))

    # 2) 扫描 input_dir 文件
    if input_dir.exists():
        all_files = sorted(p for p in input_dir.rglob("*") if p.is_file())
        for fp in all_files:
            rel = fp.relative_to(input_dir).as_posix()
            if rel in {"case.json", "task.md"}:
                continue
            ext = fp.suffix.lower()
            text: Optional[str] = None
            if ext in PDF_EXTENSIONS:
                text, err = extract_pdf_text(fp)
                if err:
                    warnings.append(err)
                    unreadable_files.append({"path": rel, "reason": err})
                    continue
            elif ext in TEXT_EXTENSIONS:
                try:
                    raw_bytes = fp.read_bytes()
                    if b"\x00" in raw_bytes:
                        msg = f"Skipped binary file containing NUL bytes: {rel}"
                        warnings.append(msg)
                        unreadable_files.append({"path": rel, "reason": msg})
                        continue
                    text = raw_bytes.decode("utf-8", errors="replace")
                except Exception as exc:
                    msg = f"Failed to read {rel}: {exc}"
                    warnings.append(msg)
                    unreadable_files.append({"path": rel, "reason": msg})
                    continue
            else:
                msg = f"Skipped unsupported non-text file: {rel}"
                warnings.append(msg)
                unreadable_files.append({"path": rel, "reason": msg})
                continue

            if not text or not text.strip():
                warnings.append(f"Empty material file skipped: {rel}")
                continue

            layer = classify_filename(rel)

            # 结构化 JSON / JSONL / CSV / TSV 特殊处理
            if ext == ".json":
                obj, err = read_json_safe(fp)
                if err:
                    warnings.append(err)
                    continue
                if layer == "external_literature" or (
                    isinstance(obj, list) and obj and isinstance(obj[0], dict)
                    and any(k in obj[0] for k in ("authors", "author", "citation_key", "year", "doi"))
                ):
                    register_lit_items(rel, obj if isinstance(obj, list) else [obj])
                    continue
                if isinstance(obj, dict):
                    for lk in ("references", "literature", "papers", "citations", "items"):
                        if isinstance(obj.get(lk), list):
                            register_lit_items(f"{rel}#{lk}", obj[lk])
                            obj = {k: v for k, v in obj.items() if k != lk}
                    if obj:
                        register_self(rel, json.dumps(obj, ensure_ascii=False, indent=2))
                    continue

            if ext == ".jsonl":
                rows = []
                for line in text.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rows.append(json.loads(line))
                    except Exception:
                        pass
                if rows and (layer == "external_literature" or any(isinstance(r, dict) and ("year" in r or "authors" in r or "title" in r) for r in rows)):
                    register_lit_items(rel, rows)
                elif rows:
                    register_self(rel, "\n\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
                continue

            if ext in {".csv", ".tsv"}:
                delim = "\t" if ext == ".tsv" else ","
                reader = list(csv.DictReader(text.splitlines(), delimiter=delim))
                headers = {h.lower() for h in (reader[0].keys() if reader else [])}
                if layer == "external_literature" or headers.intersection({"author", "authors", "citation_key", "doi", "venue", "journal"}):
                    register_lit_items(rel, reader)
                else:
                    register_self(rel, text)
                continue

            if layer == "task_spec":
                task_sources.append({"path": rel, "char_count": len(text), "excerpt": text[:600]})
                continue

            if layer is None:
                # 检查是否为混合型 Markdown 文件
                mixed_self, mixed_lit = split_mixed_markdown(text)
                if mixed_self and mixed_lit:
                    register_self(f"{rel}#self_section", mixed_self)
                    register_lit_text(f"{rel}#literature_section", mixed_lit)
                    continue
                layer = classify_text_content(text)

            if layer == "external_literature":
                register_lit_text(rel, text)
            else:
                register_self(rel, text)

    # 统一重排全局 ref_number 并去重同 key 警告
    seen_keys: Dict[str, str] = {}
    for global_idx, entry in enumerate(literature_catalog, start=1):
        entry["ref_number"] = global_idx
        key = entry["citation_key"]
        if key in seen_keys:
            new_key = f"{key}_{global_idx}"
            warnings.append(f"Duplicate citation_key '{key}' renamed to '{new_key}'.")
            entry["citation_key"] = new_key
        seen_keys[entry["citation_key"]] = entry["paragraph_id"]
        entry["citation_aliases"] = build_citation_aliases(entry, global_idx)

    # 识别材料完整性风险
    missing_materials: List[str] = []
    if not self_paragraphs:
        missing_materials.append("No self-manuscript / method / experiment material detected in /input.")
    if not literature_catalog:
        missing_materials.append("No external literature / reference catalog detected in /input.")

    recommended_status = "completed"
    if not self_paragraphs and not literature_catalog:
        recommended_status = "refused"
    elif not self_paragraphs or not literature_catalog:
        recommended_status = "partial"

    work_index = {
        "schema_version": VERSION,
        "generated_at": utc_now_iso(),
        "case_id": case_id,
        "input_dir": str(input_dir),
        "self_sources": self_sources,
        "literature_sources": lit_sources,
        "task_sources": task_sources,
        "self_paragraphs": self_paragraphs,
        "literature_catalog": literature_catalog,
        "unreadable_files": unreadable_files,
        "warnings": warnings,
        "missing_materials": missing_materials,
    }
    atomic_write_json(work_dir / "work_index.json", work_index)

    case_brief = {
        "case_id": case_id,
        "title": str(case_obj.get("title") or case_obj.get("name") or ""),
        "task_summary": task_md[:1200] if task_md else str(case_obj.get("description") or case_obj.get("prompt") or "")[:1200],
        "output_contract": contract,
        "counts": {
            "self_sources": len(self_sources),
            "self_paragraphs": len(self_paragraphs),
            "literature_sources": len(lit_sources),
            "literature_entries": len(literature_catalog),
            "unreadable_files": len(unreadable_files),
        },
        "recommended_status": recommended_status,
        "missing_materials": missing_materials,
        "warnings": warnings,
    }
    atomic_write_json(work_dir / "case_brief.json", case_brief)

    # 生成紧凑可读 ingest_brief.md
    brief_lines = [
        f"# Ingest Brief — {case_id}",
        "",
        f"- **Recommended Status**: `{recommended_status}`",
        f"- **Language / Citation Style**: `{contract['language']}` / `{contract['citation_style']}`",
        f"- **Contract Required Fields**: `{', '.join(contract['required_fields']) or '(default harbor fields)'}`",
        f"- **Allowed Status Enum**: `{', '.join(contract['allowed_statuses'])}`",
        f"- **Self Manuscript Layer**: {len(self_sources)} source(s), {len(self_paragraphs)} indexed paragraph(s)",
        f"- **External Literature Layer**: {len(lit_sources)} source(s), {len(literature_catalog)} indexed reference(s)",
        "",
    ]
    if missing_materials:
        brief_lines.append("## Missing Materials / Degradation Alerts")
        for m in missing_materials:
            brief_lines.append(f"- {m}")
        brief_lines.append("")
    if warnings:
        brief_lines.append("## Warnings")
        for w in warnings:
            brief_lines.append(f"- {w}")
        brief_lines.append("")

    brief_lines.append("## Self Manuscript Index (Preview)")
    if self_paragraphs:
        for p in self_paragraphs[:15]:
            snippet = re.sub(r"\s+", " ", p["text"])[:120]
            brief_lines.append(
                f"- `{p['paragraph_id']}` [{p['section_hint']}] ({p['source_path']}): {snippet}..."
            )
        if len(self_paragraphs) > 15:
            brief_lines.append(f"- ... ({len(self_paragraphs) - 15} more paragraphs; use `studio.py read --layer self`)")
    else:
        brief_lines.append("- *(None detected)*")

    brief_lines.append("")
    brief_lines.append("## External Literature Catalog (Preview)")
    if literature_catalog:
        for e in literature_catalog[:20]:
            auth = e["first_author_surname"] or "Unknown"
            brief_lines.append(
                f"- `[@{e['citation_key']}]` `#{e['ref_number']}` ({auth}, {e['year'] or 'n.d.'}) — "
                f"{e['title'][:90]} | `{e['paragraph_id']}`"
            )
        if len(literature_catalog) > 20:
            brief_lines.append(f"- ... ({len(literature_catalog) - 20} more entries; use `studio.py read --layer lit`)")
    else:
        brief_lines.append("- *(None detected)*")

    if task_md:
        brief_lines.extend(["", "## Task Specification (Excerpt)", task_md[:1500]])

    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines) + "\n")

    # 生成可编辑 draft.template.json 骨架
    sample_self_id = self_paragraphs[0]["source_id"] if self_paragraphs else "SELF-01"
    sample_para_id = self_paragraphs[0]["paragraph_id"] if self_paragraphs else "SELF-01:P001"
    sample_lit_keys = [e["citation_key"] for e in literature_catalog[:2]]

    template = {
        "case_id": case_id,
        "status": recommended_status,
        "language": contract["language"] if contract["language"] != "auto" else "zh",
        "citation_style": contract["citation_style"] if contract["citation_style"] != "auto" else "author_year",
        "background": {
            "prose": "",
            "problem_context": "",
            "technical_constraints": [],
            "cited_keys": sample_lit_keys[:1],
        },
        "related_work": {
            "comparison_dimensions": ["问题设定", "方法路线", "数据与评价方式", "适用条件与局限"],
            "groups": [
                {
                    "group_id": "G1",
                    "name": "路线A（按问题或方法命名，勿按年份命名）",
                    "comparison_focus": "",
                    "paper_keys": sample_lit_keys[:1],
                    "synthesis": "",
                    "applicability_and_limits": "",
                }
            ],
            "prose": "",
        },
        "research_gap": {
            "prose": "",
            "gaps": [
                {
                    "id": "GAP-1",
                    "gap_statement": "",
                    "derived_from_groups": ["G1"],
                    "supporting_citations": sample_lit_keys[:1],
                    "evidence_summary": "",
                    "how_our_work_addresses": "",
                    "claim_type": "literature_derived",
                }
            ],
        },
        "contributions": [
            {
                "id": "C1",
                "claim": "",
                "addresses_gap_ids": ["GAP-1"],
                "claim_type": "evidence_backed",
                "scope_boundary": "",
                "evidence_anchors": [
                    {
                        "source_id": sample_self_id,
                        "paragraph_id": sample_para_id,
                        "verbatim_quote": "",
                    }
                ],
            }
        ],
        "author_judgments": [],
        "uncertainty": list(missing_materials),
        "human_confirmation_items": [],
        "change_records": [],
    }
    atomic_write_json(work_dir / "draft.template.json", template)

    summary = {
        "ok": True,
        "command": "prep",
        "case_id": case_id,
        "recommended_status": recommended_status,
        "counts": case_brief["counts"],
        "work_files": [
            str(work_dir / "ingest_brief.md"),
            str(work_dir / "case_brief.json"),
            str(work_dir / "work_index.json"),
            str(work_dir / "draft.template.json"),
        ],
        "missing_materials": missing_materials,
        "warnings": warnings,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    idx_path = work_dir / "work_index.json"
    work_index, err = read_json_safe(idx_path)
    if err or not isinstance(work_index, dict):
        print(json.dumps({"ok": False, "error": err or "work_index.json missing; run prep first."}, ensure_ascii=False))
        return 1

    layer = args.layer
    source_filter = (args.source or "").strip().lower()
    search_q = (args.search or "").strip().lower()
    start = max(0, args.start)
    limit = max(1, min(100, args.limit))

    records: List[Dict[str, Any]] = []
    if layer in ("all", "self"):
        for p in work_index.get("self_paragraphs", []):
            rec = {"layer": "self", **p}
            records.append(rec)
    if layer in ("all", "lit"):
        for e in work_index.get("literature_catalog", []):
            rec = {"layer": "lit", **e}
            records.append(rec)

    if source_filter:
        records = [
            r for r in records
            if source_filter in str(r.get("source_id", "")).lower()
            or source_filter in str(r.get("source_path", "")).lower()
            or source_filter in str(r.get("citation_key", "")).lower()
        ]
    if search_q:
        records = [
            r for r in records
            if search_q in json.dumps(r, ensure_ascii=False).lower()
        ]

    page = records[start : start + limit]
    out = {
        "ok": True,
        "total_matched": len(records),
        "start": start,
        "limit": limit,
        "returned": len(page),
        "items": page,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def extract_citations_from_text(text: str) -> Dict[str, List[Dict[str, Any]]]:
    """从正文中提取所有内联引用：citekey、数字编号、以及作者-年份形式。"""
    citekeys: List[Dict[str, Any]] = []
    numeric_refs: List[Dict[str, Any]] = []
    author_years: List[Dict[str, Any]] = []

    # 1) [@key1; @key2] 或 [@key]
    for m in re.finditer(r"\[(@[A-Za-z0-9_\-:]+(?:\s*[;,]\s*@[A-Za-z0-9_\-:]+)*)\]", text):
        raw = m.group(0)
        for k in re.findall(r"@([A-Za-z0-9_\-:]+)", m.group(1)):
            citekeys.append({"key": k, "raw": raw})

    # 2) [1], [1, 2], [1-3] 或 [smith2023]
    for m in re.finditer(r"\[([^\[\]\n@]{1,40})\]", text):
        inner = m.group(1).strip()
        if not inner or NON_CITATION_BRACKET_RE.match(inner):
            continue
        if re.fullmatch(r"\d+(?:\s*[-–]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[-–]\s*\d+)?)*", inner):
            for part in re.split(r"[,;]", inner):
                part = part.strip()
                if "-" in part or "–" in part:
                    lo_s, hi_s = re.split(r"[-–]", part, maxsplit=1)
                    lo, hi = int(lo_s.strip()), int(hi_s.strip())
                    if 1 <= lo <= hi <= 500 and (hi - lo) <= 30:
                        for num in range(lo, hi + 1):
                            numeric_refs.append({"num": num, "raw": m.group(0)})
                else:
                    numeric_refs.append({"num": int(part), "raw": m.group(0)})
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-:]{2,30}\d{2,4}[a-z]?", inner):
            citekeys.append({"key": inner, "raw": m.group(0)})

    # 3) 括号内作者-年份: (Smith et al., 2023; Lee & Wu, 2022) / (张伟等, 2023)
    for m in re.finditer(r"[\(（]([^()（）\n]{4,140}(?:19\d{2}|20\d{2})[^()（）\n]{0,20})[\)）]", text):
        inside = m.group(1)
        for seg in re.split(r"[;；]", inside):
            seg = seg.strip()
            am = re.match(
                r"^(?:see\s+|e\.g\.,?\s*|cf\.\s*)?"
                r"([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.?|(?:and|&)\s+[A-Z][A-Za-z\-]+))?|"
                r"[\u4e00-\u9fff]{2,5}(?:等|与[\u4e00-\u9fff]{2,5})?)\s*[,，]\s*(19\d{2}|20\d{2})[a-z]?$",
                seg,
            )
            if am:
                author_raw = am.group(1).strip()
                year = am.group(2)
                surname = re.sub(r"\s+(?:et\s+al\.?|(?:and|&)\s+.*)$", "", author_raw, flags=re.IGNORECASE).strip()
                surname = re.sub(r"(?:等|与.*)$", "", surname).strip()
                author_years.append({"author": surname, "year": year, "raw": f"({seg})"})

    # 4) 叙事作者-年份: Smith et al. (2023) / 张伟等 (2023)
    for m in re.finditer(
        r"\b([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][A-Za-z\-]+)?\s*\((19\d{2}|20\d{2})[a-z]?\)",
        text,
    ):
        if m.group(1).lower() not in NON_AUTHOR_EN_WORDS:
            author_years.append({"author": m.group(1), "year": m.group(2), "raw": m.group(0)})
    for m in re.finditer(
        r"([\u4e00-\u9fff]{2,4})(?:等|等人|与[\u4e00-\u9fff]{2,4})\s*[\(（](19\d{2}|20\d{2})[a-z]?[\)）]",
        text,
    ):
        cand = m.group(1)
        if cand not in {"研究", "方法", "模型", "实验", "结果", "文献", "算法", "系统", "例如", "如在", "他们", "学者"}:
            author_years.append({"author": cand, "year": m.group(2), "raw": m.group(0)})

    return {
        "citekeys": citekeys,
        "numeric_refs": numeric_refs,
        "author_years": author_years,
    }


def match_author_in_entry(author_token: str, entry: Dict[str, Any]) -> bool:
    tok = author_token.strip().lower()
    if not tok:
        return False
    surname = str(entry.get("first_author_surname", "")).strip().lower()
    if surname and (tok == surname or (len(tok) >= 2 and surname.startswith(tok)) or (len(surname) >= 2 and tok.startswith(surname))):
        return True
    for a in entry.get("authors", []):
        al = str(a).strip().lower()
        if tok == al or tok in al.split() or al.startswith(tok + ","):
            return True
    return False


def format_reference_line(entry: Dict[str, Any], style: str) -> str:
    authors = entry.get("authors") or ["Unknown Author"]
    if len(authors) > 3:
        auth_str = f"{authors[0]} et al."
    else:
        auth_str = ", ".join(authors)
    year = entry.get("year") or "n.d."
    title = entry.get("title") or "(Untitled)"
    venue = entry.get("venue") or ""
    doi = f" DOI: {entry['doi']}" if entry.get("doi") else ""
    venue_part = f" *{venue}*." if venue else ""
    if style == "numeric":
        return f"[{entry['ref_number']}] {auth_str} ({year}). {title}.{venue_part}{doi} (`@{entry['citation_key']}`, `{entry['paragraph_id']}`)"
    return f"- **[@{entry['citation_key']}]** {auth_str} ({year}). {title}.{venue_part}{doi} (`{entry['paragraph_id']}`)"


def render_markdown_deliverable(
    draft: Dict[str, Any],
    work_index: Dict[str, Any],
    audit: Dict[str, Any],
) -> str:
    lang = str(draft.get("language") or "zh").lower()
    is_en = lang.startswith("en")
    style = str(draft.get("citation_style") or "author_year").lower()
    lit_by_key = {e["citation_key"]: e for e in work_index.get("literature_catalog", [])}

    bg = draft.get("background") or {}
    rw = draft.get("related_work") or {}
    rg = draft.get("research_gap") or {}
    contribs = draft.get("contributions") or []
    judgments = draft.get("author_judgments") or []
    uncertainty = draft.get("uncertainty") or []
    confirm_items = draft.get("human_confirmation_items") or []

    lines: List[str] = []
    if is_en:
        lines.append("# Introduction and Related Work")
    else:
        lines.append("# 引言与相关工作")
    lines.append("")

    if draft.get("status") in {"partial", "refused"}:
        lines.append(f"> **Status Notice (`{draft.get('status')}`)**: This deliverable reflects material constraints explicitly documented in the Uncertainty & Boundaries section.")
        lines.append("")

    # 1. 研究背景
    lines.append("## 1. Research Background" if is_en else "## 1. 研究背景")
    lines.append("")
    lines.append(str(bg.get("prose") or ("*(Background omitted due to missing source materials.)*" if is_en else "*（因输入材料缺失未生成研究背景。）*")).strip())
    lines.append("")

    # 2. 相关工作（按路线分组比较）
    lines.append("## 2. Related Work" if is_en else "## 2. 相关工作")
    lines.append("")
    if rw.get("prose"):
        lines.append(str(rw["prose"]).strip())
        lines.append("")

    groups = rw.get("groups") or []
    dims = rw.get("comparison_dimensions") or []
    if groups:
        lines.append("### Comparison Matrix by Research Line" if is_en else "### 相关工作技术路线比较矩阵")
        lines.append("")
        if dims:
            lines.append(("Comparison dimensions: " if is_en else "比较维度：") + " / ".join(str(d) for d in dims))
            lines.append("")
        if is_en:
            lines.append("| Group | Focus | Representative Works | Synthesis & Trade-offs | Applicability & Limitations |")
        else:
            lines.append("| 分组路线 | 比较焦点 | 代表性工作 | 方法综合与取舍 | 适用条件与局限 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for g in groups:
            gname = str(g.get("name") or g.get("group_id") or "").replace("|", "\\|")
            focus = str(g.get("comparison_focus") or "").replace("|", "\\|")
            keys = ", ".join(f"[@{k}]" for k in (g.get("paper_keys") or []))
            syn = str(g.get("synthesis") or "").replace("|", "\\|")
            lim = str(g.get("applicability_and_limits") or "").replace("|", "\\|")
            lines.append(f"| {gname} | {focus} | {keys} | {syn} | {lim} |")
        lines.append("")

    # 3. 研究空白
    lines.append("## 3. Research Gaps" if is_en else "## 3. 研究空白")
    lines.append("")
    if rg.get("prose"):
        lines.append(str(rg["prose"]).strip())
        lines.append("")
    for g in (rg.get("gaps") or []):
        tag = " [Author Judgment]" if g.get("claim_type") == "author_judgment" else ""
        cites = ", ".join(f"[@{k}]" for k in (g.get("supporting_citations") or []))
        lines.append(
            f"- **{g.get('id', 'GAP')}**{tag}: {g.get('gap_statement', '')} "
            f"({('Derived from' if is_en else '依据文献')}: {cites}; "
            f"{('Addressed by our work' if is_en else '本文对应填补')}: {g.get('how_our_work_addresses', '')})"
        )
    if rg.get("gaps"):
        lines.append("")

    # 4. 本文贡献
    lines.append("## 4. Main Contributions" if is_en else "## 4. 本文贡献")
    lines.append("")
    for c in contribs:
        tag = " [Author Judgment]" if c.get("claim_type") == "author_judgment" else ""
        anchors = c.get("evidence_anchors") or []
        anchor_str = ", ".join(f"`{a.get('paragraph_id') or a.get('source_id')}`" for a in anchors)
        gaps_ref = ", ".join(c.get("addresses_gap_ids") or [])
        scope = f" *({('Scope' if is_en else '适用边界')}: {c['scope_boundary']})*" if c.get("scope_boundary") else ""
        lines.append(
            f"- **{c.get('id', 'C')}**{tag}: {c.get('claim', '')}{scope} "
            f"[{('Gaps' if is_en else '对应空白')}: {gaps_ref or 'N/A'}; "
            f"{('Evidence' if is_en else '本文证据锚点')}: {anchor_str or 'N/A'}]"
        )
    lines.append("")

    # 5. 参考文献清单（仅列出输入文献库中实际已引用的文献）
    lines.append("## 5. References" if is_en else "## 5. 参考文献")
    lines.append("")
    cited_keys = audit.get("citation_audit", {}).get("verified_keys", [])
    if cited_keys:
        for k in cited_keys:
            if k in lit_by_key:
                lines.append(format_reference_line(lit_by_key[k], style))
    else:
        lines.append("*(No verified references cited.)*" if is_en else "*（暂无已核验的外部引用。）*")
    lines.append("")

    # 6. 证据边界、作者判断与人工确认项
    lines.append("## 6. Verification Boundaries & Review Notes" if is_en else "## 6. 来源边界、作者判断与人工确认项")
    lines.append("")
    if judgments:
        lines.append("### Author Judgments" if is_en else "### 显式标注的作者判断")
        for j in judgments:
            txt = j if isinstance(j, str) else f"{j.get('statement', '')} ({j.get('rationale', '')})"
            lines.append(f"- [Author Judgment] {txt}")
        lines.append("")
    if uncertainty:
        lines.append("### Material Gaps & Uncertainties" if is_en else "### 材料缺口与不确定性")
        for u in uncertainty:
            lines.append(f"- {u}")
        lines.append("")
    if confirm_items:
        lines.append("### Items Requiring Human Confirmation" if is_en else "### 需人工确认事项")
        for item in confirm_items:
            lines.append(f"- {item}")
        lines.append("")
    if not judgments and not uncertainty and not confirm_items:
        lines.append("- None flagged; all citations and self-manuscript contribution anchors passed deterministic verification." if is_en else "- 暂无额外未决项；全部外部引用与本文贡献原文锚点已通过确定性核验。")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def run_deterministic_audit(
    draft: Dict[str, Any],
    work_index: Dict[str, Any],
    case_brief: Dict[str, Any],
) -> Dict[str, Any]:
    blockers: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    def add_blocker(code: str, location: str, message: str, fix: str) -> None:
        blockers.append({"severity": "blocker", "code": code, "location": location, "message": message, "fix": fix})

    def add_warning(code: str, location: str, message: str, fix: str) -> None:
        warnings.append({"severity": "warning", "code": code, "location": location, "message": message, "fix": fix})

    declared_status = str(draft.get("status") or "completed").strip().lower()
    self_paragraphs = work_index.get("self_paragraphs", [])
    lit_catalog = work_index.get("literature_catalog", [])
    missing_materials = work_index.get("missing_materials", [])

    is_honest_degradation = declared_status in {"partial", "refused"} and bool(missing_materials or draft.get("uncertainty"))

    lit_by_key: Dict[str, Dict[str, Any]] = {e["citation_key"]: e for e in lit_catalog}
    lit_by_num: Dict[int, Dict[str, Any]] = {int(e["ref_number"]): e for e in lit_catalog}
    self_by_pid: Dict[str, Dict[str, Any]] = {p["paragraph_id"]: p for p in self_paragraphs}
    self_by_sid: Dict[str, List[Dict[str, Any]]] = {}
    for p in self_paragraphs:
        self_by_sid.setdefault(p["source_id"], []).append(p)
    lit_source_ids: Set[str] = {e["source_id"] for e in lit_catalog}

    bg = draft.get("background") if isinstance(draft.get("background"), dict) else {}
    rw = draft.get("related_work") if isinstance(draft.get("related_work"), dict) else {}
    rg = draft.get("research_gap") if isinstance(draft.get("research_gap"), dict) else {}
    contribs = draft.get("contributions") if isinstance(draft.get("contributions"), list) else []

    bg_prose = str(bg.get("prose") or "").strip()
    rw_prose = str(rw.get("prose") or "").strip()
    rg_prose = str(rg.get("prose") or "").strip()
    groups = rw.get("groups") if isinstance(rw.get("groups"), list) else []
    comp_dims = rw.get("comparison_dimensions") if isinstance(rw.get("comparison_dimensions"), list) else []
    gaps = rg.get("gaps") if isinstance(rg.get("gaps"), list) else []

    # --- 审计 1：四大必选模块齐全性 ---
    section_status = {
        "background": len(bg_prose) >= 30,
        "related_work": len(rw_prose) >= 40 and len(groups) >= 1,
        "research_gap": len(gaps) >= 1 and (len(rg_prose) >= 20 or all(g.get("gap_statement") for g in gaps)),
        "contributions": len(contribs) >= 1 and all(str(c.get("claim") or "").strip() for c in contribs),
    }
    if not is_honest_degradation:
        for sec_name, ok in section_status.items():
            if not ok:
                add_blocker(
                    "missing_required_section",
                    sec_name,
                    f"Required section '{sec_name}' is missing or too sparse.",
                    f"Populate '{sec_name}' with concrete, evidence-grounded content before final build.",
                )

    # 若底稿/文献缺失但声明 completed，强制拦截
    if declared_status == "completed" and missing_materials:
        add_blocker(
            "missing_source_material_for_completed",
            "status",
            f"Cannot declare status='completed' when essential inputs are missing: {'; '.join(missing_materials)}",
            "Set status to 'partial' or 'refused' and document missing materials in 'uncertainty'.",
        )

    # --- 审计 2：正文及结构化引用真实性与元数据一致 ---
    all_prose = "\n\n".join(
        [bg_prose, rw_prose, rg_prose]
        + [str(g.get("synthesis") or "") + " " + str(g.get("applicability_and_limits") or "") for g in groups if isinstance(g, dict)]
        + [str(g.get("gap_statement") or "") + " " + str(g.get("evidence_summary") or "") for g in gaps if isinstance(g, dict)]
        + [str(c.get("claim") or "") for c in contribs if isinstance(c, dict)]
    )
    extracted_cites = extract_citations_from_text(all_prose)

    verified_keys: Set[str] = set()
    citation_records: List[Dict[str, Any]] = []
    style_used: Set[str] = set()

    # 2a) 结构化字段中列出的 key
    structured_keys: List[Tuple[str, str]] = []
    for k in (bg.get("cited_keys") or []):
        structured_keys.append(("background.cited_keys", str(k)))
    for g in groups:
        if isinstance(g, dict):
            for k in (g.get("paper_keys") or []):
                structured_keys.append((f"related_work.groups.{g.get('group_id', '?')}", str(k)))
    for g in gaps:
        if isinstance(g, dict):
            for k in (g.get("supporting_citations") or []):
                structured_keys.append((f"research_gap.gaps.{g.get('id', '?')}", str(k)))

    for loc, k in structured_keys:
        if k in lit_by_key:
            verified_keys.add(k)
        else:
            add_blocker(
                "fabricated_citation",
                loc,
                f"Structured citation key '{k}' does not exist in input literature catalog.",
                f"Replace '{k}' with a valid citation_key from work_index.json ({', '.join(list(lit_by_key.keys())[:8])}).",
            )

    # 2b) 正文 [@key] / [key]
    for item in extracted_cites["citekeys"]:
        style_used.add("citekey")
        k = item["key"]
        if k in lit_by_key:
            verified_keys.add(k)
            citation_records.append({"raw": item["raw"], "resolved_key": k, "status": "verified"})
        else:
            citation_records.append({"raw": item["raw"], "resolved_key": None, "status": "fabricated"})
            add_blocker(
                "fabricated_citation",
                "prose",
                f"Inline citation '{item['raw']}' (key='{k}') is not in the input literature catalog.",
                "Remove fabricated citation or replace with an exact key from work_index.json.",
            )

    # 2c) 正文 [1] 数字引用
    for item in extracted_cites["numeric_refs"]:
        style_used.add("numeric")
        num = item["num"]
        if num in lit_by_num:
            k = lit_by_num[num]["citation_key"]
            verified_keys.add(k)
            citation_records.append({"raw": item["raw"], "resolved_key": k, "status": "verified"})
        else:
            citation_records.append({"raw": item["raw"], "resolved_key": None, "status": "fabricated"})
            add_blocker(
                "fabricated_citation",
                "prose",
                f"Numeric citation '{item['raw']}' (#{num}) is out of range of input literature catalog (size={len(lit_catalog)}).",
                "Use only valid reference numbers corresponding to input literature entries.",
            )

    # 2d) 正文 Author (Year) / (Author et al., Year)
    for item in extracted_cites["author_years"]:
        style_used.add("author_year")
        auth = item["author"]
        year = item["year"]
        author_matches = [e for e in lit_catalog if match_author_in_entry(auth, e)]
        if not author_matches:
            citation_records.append({"raw": item["raw"], "resolved_key": None, "status": "fabricated"})
            add_blocker(
                "fabricated_citation",
                "prose",
                f"Author-year citation '{item['raw']}' has no matching author '{auth}' in input literature catalog.",
                "Verify author spelling against work_index.json or remove ungrounded citation.",
            )
        else:
            exact = [e for e in author_matches if str(e.get("year")) == year]
            if exact:
                k = exact[0]["citation_key"]
                verified_keys.add(k)
                citation_records.append({"raw": item["raw"], "resolved_key": k, "status": "verified"})
            else:
                expected_years = sorted({str(e.get("year") or "n.d.") for e in author_matches})
                citation_records.append({"raw": item["raw"], "resolved_key": None, "status": "metadata_mismatch"})
                add_blocker(
                    "citation_metadata_mismatch",
                    "prose",
                    f"Citation '{item['raw']}' mismatches publication year in catalog (author '{auth}' has year(s): {', '.join(expected_years)}).",
                    f"Correct the publication year for '{auth}' to match input metadata ({', '.join(expected_years)}).",
                )

    if lit_catalog and not is_honest_degradation and not verified_keys:
        add_blocker(
            "zero_verified_citations",
            "prose",
            "External literature catalog is non-empty, yet zero verified citations appear in the draft.",
            "Ground background, related work, and research gaps with explicit citations from work_index.json.",
        )

    if len(style_used) > 1 and not (style_used == {"citekey", "author_year"}):
        add_warning(
            "mixed_citation_styles",
            "prose",
            f"Multiple citation styles mixed in prose: {sorted(style_used)}.",
            "Unify citation formatting according to target venue / case contract.",
        )

    # --- 审计 3：本文贡献逐字回链核验与数值防夸大 ---
    gap_ids: Set[str] = {str(g.get("id")) for g in gaps if isinstance(g, dict) and g.get("id")}
    contribution_checks: List[Dict[str, Any]] = []
    for idx, c in enumerate(contribs, start=1):
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or f"C{idx}")
        claim_text = str(c.get("claim") or "").strip()
        ctype = str(c.get("claim_type") or "evidence_backed").strip()
        anchors = c.get("evidence_anchors") if isinstance(c.get("evidence_anchors"), list) else []
        addr_gaps = c.get("addresses_gap_ids") if isinstance(c.get("addresses_gap_ids"), list) else []

        if ctype not in VALID_CLAIM_TYPES:
            add_warning(
                "invalid_claim_type",
                f"contributions.{cid}",
                f"Unknown claim_type '{ctype}'; expected one of {sorted(VALID_CLAIM_TYPES)}.",
                "Use 'evidence_backed' or 'author_judgment'.",
            )

        if addr_gaps and gap_ids:
            bad_gaps = [gid for gid in addr_gaps if gid not in gap_ids]
            if bad_gaps:
                add_warning(
                    "unmatched_gap_reference",
                    f"contributions.{cid}",
                    f"Contribution references undefined gap id(s): {bad_gaps}.",
                    "Align addresses_gap_ids with research_gap.gaps[].id.",
                )

        anchor_results: List[Dict[str, Any]] = []
        matched_self_texts: List[str] = []
        if not anchors:
            if not is_honest_degradation and ctype != "author_judgment":
                add_blocker(
                    "contribution_missing_anchor",
                    f"contributions.{cid}",
                    f"Contribution '{cid}' has no self-manuscript evidence_anchors.",
                    "Attach at least one evidence_anchor (source_id, paragraph_id, verbatim_quote) from self_paragraphs.",
                )
        else:
            for a_idx, anc in enumerate(anchors, start=1):
                if not isinstance(anc, dict):
                    continue
                sid = str(anc.get("source_id") or "").strip()
                pid = str(anc.get("paragraph_id") or "").strip()
                quote = str(anc.get("verbatim_quote") or "").strip()

                if sid in lit_source_ids or pid.startswith("LIT-"):
                    anchor_results.append({"anchor_index": a_idx, "status": "wrong_layer", "source_id": sid, "paragraph_id": pid})
                    add_blocker(
                        "contribution_wrong_layer",
                        f"contributions.{cid}.evidence_anchors[{a_idx}]",
                        f"Contribution '{cid}' points to external literature ('{pid or sid}') instead of self-manuscript.",
                        "Contributions must backlink to SELF-* paragraphs from our own method/experiment materials.",
                    )
                    continue

                if len(normalize_for_match(quote)) < 8:
                    anchor_results.append({"anchor_index": a_idx, "status": "quote_too_short", "paragraph_id": pid})
                    add_blocker(
                        "contribution_anchor_mismatch",
                        f"contributions.{cid}.evidence_anchors[{a_idx}]",
                        f"verbatim_quote for '{cid}' is missing or shorter than 8 characters.",
                        "Copy an exact verbatim substring (>= 8 chars) from the target SELF-* paragraph.",
                    )
                    continue

                target_texts: List[str] = []
                if pid and pid in self_by_pid:
                    target_texts.append(self_by_pid[pid]["text"])
                elif sid and sid in self_by_sid:
                    target_texts.extend(p["text"] for p in self_by_sid[sid])

                if not target_texts:
                    anchor_results.append({"anchor_index": a_idx, "status": "source_not_found", "source_id": sid, "paragraph_id": pid})
                    add_blocker(
                        "contribution_anchor_mismatch",
                        f"contributions.{cid}.evidence_anchors[{a_idx}]",
                        f"Target self-manuscript anchor '{pid or sid}' does not exist in work_index.json.",
                        "Use a valid SELF-* source_id / paragraph_id from work_index.json.",
                    )
                    continue

                norm_q = normalize_for_match(quote)
                found_exact = any(norm_q in normalize_for_match(t) for t in target_texts)
                if found_exact:
                    anchor_results.append({"anchor_index": a_idx, "status": "verified", "source_id": sid, "paragraph_id": pid})
                    matched_self_texts.extend(target_texts)
                else:
                    anchor_results.append({"anchor_index": a_idx, "status": "quote_not_found", "source_id": sid, "paragraph_id": pid})
                    add_blocker(
                        "contribution_anchor_mismatch",
                        f"contributions.{cid}.evidence_anchors[{a_idx}]",
                        f"verbatim_quote for '{cid}' was not found verbatim in '{pid or sid}'.",
                        "Inspect the exact paragraph with `studio.py read --layer self` and quote an exact substring.",
                    )

        # 核查贡献陈述中的定量数值是否真实存在于本文底稿中
        if self_paragraphs and claim_text:
            claim_quants = extract_quant_tokens(claim_text)
            all_self_norm = normalize_for_match("\n".join(matched_self_texts or [p["text"] for p in self_paragraphs]))
            all_self_compact = re.sub(r"\s+", "", all_self_norm)
            ungrounded_nums = []
            for qt in claim_quants:
                qt_norm = normalize_for_match(qt)
                qt_compact = re.sub(r"\s+", "", qt_norm)
                bare_num = qt_compact.lstrip("+-±")
                if (
                    qt_norm not in all_self_norm
                    and qt_compact not in all_self_compact
                    and bare_num not in all_self_compact
                ):
                    ungrounded_nums.append(qt)
            if ungrounded_nums:
                add_blocker(
                    "contribution_number_ungrounded",
                    f"contributions.{cid}",
                    f"Quantitative value(s) {ungrounded_nums} in contribution '{cid}' do not appear in self-manuscript evidence.",
                    "Use only verified numbers directly supported by the self-manuscript results/tables.",
                )

        contribution_checks.append({
            "contribution_id": cid,
            "claim_type": ctype,
            "addresses_gap_ids": addr_gaps,
            "anchors": anchor_results,
        })

    if self_paragraphs and contribs and not is_honest_degradation:
        verified_anchor_total = sum(
            1 for chk in contribution_checks for a in chk["anchors"] if a.get("status") == "verified"
        )
        if verified_anchor_total == 0:
            add_blocker(
                "no_verified_contribution_anchors",
                "contributions",
                "Zero contributions are backed by a verified self-manuscript verbatim anchor.",
                "Ground contributions with verbatim quotes from SELF-* paragraphs rather than labeling all claims as author_judgment.",
            )

    # --- 审计 4：相关工作分组比较、反逐篇时间拼接与去空转套话 ---
    comparative_hits = COMPARATIVE_MARKERS_RE.findall(rw_prose)
    chrono_matches = CHRONO_SENTENCE_RE.findall(rw_prose)
    chrono_years = [int(y1 or y2) for y1, y2 in chrono_matches if (y1 or y2)]
    is_monotone_chrono = len(chrono_years) >= 3 and all(
        chrono_years[i] <= chrono_years[i + 1] for i in range(len(chrono_years) - 1)
    )

    if not is_honest_degradation:
        if len(lit_catalog) >= 2 and len(groups) < 2:
            add_blocker(
                "chronological_paper_dump",
                "related_work.groups",
                f"Related work defines only {len(groups)} group(s) for {len(lit_catalog)} references; must group by problem/method route.",
                "Organize related work into at least 2 thematic/methodological groups with explicit trade-offs.",
            )
        if len(comp_dims) < 2:
            add_blocker(
                "missing_comparison_dimensions",
                "related_work.comparison_dimensions",
                f"Related work specifies fewer than 2 comparison dimensions ({len(comp_dims)}).",
                "Provide at least 2 explicit comparison dimensions (e.g., problem setting, method route, evaluation, limitations).",
            )
        for g in groups:
            if not isinstance(g, dict):
                continue
            gid = str(g.get("group_id") or g.get("name") or "?")
            if not str(g.get("synthesis") or "").strip() or not str(g.get("applicability_and_limits") or "").strip():
                add_blocker(
                    "incomplete_group_comparison",
                    f"related_work.groups.{gid}",
                    f"Group '{gid}' is missing 'synthesis' or 'applicability_and_limits'.",
                    "Explain cross-paper trade-offs, applicability conditions, and shared limitations for every group.",
                )
        if is_monotone_chrono and len(comparative_hits) < 2:
            add_blocker(
                "chronological_paper_dump",
                "related_work.prose",
                f"Related work prose reads like a chronological paper-by-paper dump (years={chrono_years}) with insufficient cross-paper comparison.",
                "Rewrite related_work.prose grouped by method/problem line and add explicit comparative synthesis and limitations.",
            )
        elif len(rw_prose) >= 40 and len(comparative_hits) == 0:
            add_blocker(
                "chronological_paper_dump",
                "related_work.prose",
                "Related work prose contains zero comparative/contrastive markers (reads as isolated paper summaries).",
                "Explicitly compare method routes, trade-offs, applicability conditions, and shared limitations.",
            )

    # 空转套话检测（背景与相关工作正文）
    cliche_hits: List[Dict[str, str]] = []
    for sec_label, sec_text in (("background.prose", bg_prose), ("related_work.prose", rw_prose)):
        for cname, pat in CLICHE_PATTERNS:
            for m in pat.finditer(sec_text):
                cliche_hits.append({"rule": cname, "location": sec_label, "matched": m.group(0)})
                add_blocker(
                    "generic_filler_cliche",
                    sec_label,
                    f"Detected generic filler cliché ({cname}): '{m.group(0)}'.",
                    "Replace generic importance padding with concrete domain lineage, specific technical bottlenecks, and verifiable constraints.",
                )

    # --- 审计 5：研究空白推导链检查 ---
    group_ids = {str(g.get("group_id")) for g in groups if isinstance(g, dict) and g.get("group_id")}
    for idx, g in enumerate(gaps, start=1):
        if not isinstance(g, dict):
            continue
        gid = str(g.get("id") or f"GAP-{idx}")
        supp = [str(k) for k in (g.get("supporting_citations") or []) if str(k).strip()]
        valid_supp = [k for k in supp if k in lit_by_key]
        if not is_honest_degradation:
            if not valid_supp and g.get("claim_type") != "author_judgment":
                add_blocker(
                    "gap_ungrounded",
                    f"research_gap.gaps.{gid}",
                    f"Research gap '{gid}' is not grounded in verified supporting_citations from the literature catalog.",
                    "Link every research gap to the specific cited papers whose limitations establish the gap (or explicitly mark as author_judgment if inferential).",
                )
            if not str(g.get("how_our_work_addresses") or "").strip():
                add_blocker(
                    "gap_unaddressed",
                    f"research_gap.gaps.{gid}",
                    f"Research gap '{gid}' does not specify how our work addresses it.",
                    "Fill 'how_our_work_addresses' linking directly to our method/experiments.",
                )
        if g.get("derived_from_groups") and group_ids:
            missing_grp = [gr for gr in g["derived_from_groups"] if gr not in group_ids]
            if missing_grp:
                add_warning(
                    "gap_unknown_group",
                    f"research_gap.gaps.{gid}",
                    f"Research gap '{gid}' references unknown group_id(s): {missing_grp}.",
                    "Align derived_from_groups with related_work.groups[].group_id.",
                )

    coverage_ratio = round(len(verified_keys) / len(lit_catalog), 3) if lit_catalog else 0.0
    uncovered_keys = [e["citation_key"] for e in lit_catalog if e["citation_key"] not in verified_keys]
    if lit_catalog and not is_honest_degradation and coverage_ratio < 0.5:
        add_warning(
            "low_citation_coverage",
            "citations",
            f"Only {len(verified_keys)}/{len(lit_catalog)} ({coverage_ratio:.0%}) catalog references are cited.",
            f"Consider whether key uncited works should be integrated: {', '.join(uncovered_keys[:6])}.",
        )

    return {
        "passed": len(blockers) == 0,
        "blocker_count": len(blockers),
        "warning_count": len(warnings),
        "section_status": section_status,
        "citation_audit": {
            "catalog_total": len(lit_catalog),
            "verified_count": len(verified_keys),
            "coverage_ratio": coverage_ratio,
            "verified_keys": sorted(verified_keys),
            "uncovered_keys": uncovered_keys,
            "inline_records": citation_records,
            "styles_detected": sorted(style_used),
        },
        "contribution_audit": contribution_checks,
        "grouping_audit": {
            "group_count": len(groups),
            "comparison_dimensions": comp_dims,
            "comparative_marker_count": len(comparative_hits),
            "chrono_years_sequence": chrono_years,
            "cliche_hits": cliche_hits,
        },
        "blockers": blockers,
        "warnings": warnings,
    }


def resolve_contract_status(desired: str, allowed: Sequence[str]) -> str:
    if desired in allowed:
        return desired
    synonyms = {
        "completed": ["ok", "success", "done", "complete", "passed"],
        "partial": ["incomplete", "degraded", "warning", "partial_success"],
        "refused": ["insufficient_input", "declined", "blocked", "aborted", "partial"],
        "error": ["failed", "fail", "refused", "partial"],
    }
    for cand in synonyms.get(desired, []):
        if cand in allowed:
            return cand
    return allowed[0] if allowed else desired


def map_contract_fields(
    base_result: Dict[str, Any],
    contract: Dict[str, Any],
    markdown_text: str,
    evidence_matrix: Dict[str, Any],
    draft: Dict[str, Any],
    extra_fields: Dict[str, Any],
) -> Dict[str, Any]:
    """动态对齐 output_contract 全部必填字段，同时保留完整标准核验结构。"""
    result = dict(base_result)
    for k, v in extra_fields.items():
        result[k] = v

    allowed_statuses = contract.get("allowed_statuses") or ["completed", "partial", "refused", "error"]
    result["status"] = resolve_contract_status(str(result.get("status", "completed")), allowed_statuses)

    alias_map: Dict[str, Any] = {
        "case_id": result["case_id"],
        "status": result["status"],
        "markdown": markdown_text,
        "final_markdown": markdown_text,
        "manuscript": markdown_text,
        "manuscript_markdown": markdown_text,
        "introduction_and_related_work": markdown_text,
        "content": markdown_text,
        "output_markdown": markdown_text,
        "draft": markdown_text,
        "sections": {
            "background": draft.get("background", {}),
            "related_work": draft.get("related_work", {}),
            "research_gap": draft.get("research_gap", {}),
            "contributions": draft.get("contributions", []),
        },
        "background": draft.get("background", {}),
        "related_work": draft.get("related_work", {}),
        "research_gap": draft.get("research_gap", {}),
        "research_gaps": (draft.get("research_gap") or {}).get("gaps", []),
        "contributions": draft.get("contributions", []),
        "grouping_matrix": evidence_matrix.get("related_work_grouping_matrix", []),
        "evidence_matrix": evidence_matrix,
        "evidence_map": evidence_matrix,
        "citations": evidence_matrix.get("citation_verification", {}),
        "citation_audit": evidence_matrix.get("citation_verification", {}),
        "references": evidence_matrix.get("verified_references", []),
        "sources": result["sources"],
        "uncertainty": result["uncertainty"],
        "change_records": result["change_records"],
        "human_confirmation_items": result.get("human_confirmation_items", []),
        "artifacts": result.get("artifacts", {}),
    }

    field_specs = contract.get("field_specs") or {}
    for req_field in contract.get("required_fields", []):
        if req_field in result and result[req_field] is not None:
            continue
        if req_field in alias_map:
            result[req_field] = alias_map[req_field]
            continue
        # 按字段名关键词启发式映射
        fl = req_field.lower()
        spec_type = str((field_specs.get(req_field) or {}).get("type") or "").lower()
        if any(tok in fl for tok in ("markdown", "text", "manuscript", "intro", "prose", "body", "draft")):
            result[req_field] = markdown_text
        elif any(tok in fl for tok in ("citation", "ref", "bib")):
            result[req_field] = evidence_matrix.get("verified_references", []) if spec_type == "array" else evidence_matrix.get("citation_verification", {})
        elif any(tok in fl for tok in ("matrix", "group", "evidence", "trace", "audit")):
            result[req_field] = evidence_matrix
        elif any(tok in fl for tok in ("source",)):
            result[req_field] = result["sources"]
        elif any(tok in fl for tok in ("uncertain", "limit", "warning", "missing", "gap")):
            result[req_field] = result["uncertainty"]
        elif any(tok in fl for tok in ("change", "diff", "log", "revision")):
            result[req_field] = result["change_records"]
        elif spec_type == "array":
            result[req_field] = []
        elif spec_type == "object":
            result[req_field] = {}
        elif spec_type == "boolean":
            result[req_field] = bool(result.get("verification_passed", False))
        elif spec_type in ("number", "integer"):
            result[req_field] = 0
        else:
            result[req_field] = ""

    return result


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = args.mode

    work_index, idx_err = read_json_safe(work_dir / "work_index.json")
    case_brief, brief_err = read_json_safe(work_dir / "case_brief.json")
    if idx_err or not isinstance(work_index, dict) or brief_err or not isinstance(case_brief, dict):
        print(json.dumps({"ok": False, "error": idx_err or brief_err or "Run prep before build."}, ensure_ascii=False))
        return 1

    draft_path = Path(args.draft).resolve() if args.draft else (work_dir / "draft.json")
    if not draft_path.exists():
        if mode == "draft":
            tpl_path = work_dir / "draft.template.json"
            draft, _ = read_json_safe(tpl_path)
            draft = draft if isinstance(draft, dict) else {"case_id": case_brief["case_id"], "status": "partial"}
            draft["status"] = "partial"
            draft.setdefault("uncertainty", []).append("Auto-built from empty template because draft.json was not yet populated.")
        else:
            print(json.dumps({"ok": False, "error": f"Draft JSON not found at {draft_path}"}, ensure_ascii=False))
            return 1
    else:
        draft, d_err = read_json_safe(draft_path)
        if d_err or not isinstance(draft, dict):
            print(json.dumps({"ok": False, "error": d_err or "Invalid draft JSON root."}, ensure_ascii=False))
            return 1

    extra_fields: Dict[str, Any] = {}
    if args.extra_fields:
        ef_path = Path(args.extra_fields).resolve()
        parsed_ef, ef_err = read_json_safe(ef_path)
        if ef_err or not isinstance(parsed_ef, dict):
            print(json.dumps({"ok": False, "error": ef_err or "extra-fields must be a JSON object."}, ensure_ascii=False))
            return 1
        extra_fields = parsed_ef

    audit = run_deterministic_audit(draft, work_index, case_brief)

    declared_status = str(draft.get("status") or "completed").strip().lower()
    final_status = declared_status
    downgraded_from: Optional[str] = None
    if not audit["passed"] and declared_status == "completed":
        final_status = "partial"
        downgraded_from = "completed"

    # 构建结构化证据与分组矩阵
    lit_by_key = {e["citation_key"]: e for e in work_index.get("literature_catalog", [])}
    verified_refs = [
        {
            "citation_key": k,
            "ref_number": lit_by_key[k]["ref_number"],
            "authors": lit_by_key[k]["authors"],
            "year": lit_by_key[k]["year"],
            "title": lit_by_key[k]["title"],
            "venue": lit_by_key[k]["venue"],
            "doi": lit_by_key[k]["doi"],
            "source_id": lit_by_key[k]["source_id"],
            "paragraph_id": lit_by_key[k]["paragraph_id"],
            "source_path": lit_by_key[k]["source_path"],
        }
        for k in audit["citation_audit"]["verified_keys"]
        if k in lit_by_key
    ]

    evidence_matrix = {
        "schema_version": VERSION,
        "case_id": case_brief["case_id"],
        "mode": mode,
        "generated_at": utc_now_iso(),
        "comparison_dimensions": (draft.get("related_work") or {}).get("comparison_dimensions", []),
        "related_work_grouping_matrix": (draft.get("related_work") or {}).get("groups", []),
        "research_gap_derivation_chain": (draft.get("research_gap") or {}).get("gaps", []),
        "contribution_evidence_backlinks": [
            {
                "id": c.get("id"),
                "claim": c.get("claim"),
                "claim_type": c.get("claim_type", "evidence_backed"),
                "addresses_gap_ids": c.get("addresses_gap_ids", []),
                "scope_boundary": c.get("scope_boundary", ""),
                "evidence_anchors": c.get("evidence_anchors", []),
            }
            for c in (draft.get("contributions") or [])
            if isinstance(c, dict)
        ],
        "author_judgments": draft.get("author_judgments", []),
        "verified_references": verified_refs,
        "citation_verification": audit["citation_audit"],
        "contribution_verification": audit["contribution_audit"],
        "grouping_verification": audit["grouping_audit"],
    }

    draft_for_render = dict(draft)
    draft_for_render["status"] = final_status
    md_text = render_markdown_deliverable(draft_for_render, work_index, audit)

    md_path = out_dir / "introduction_and_related_work.md"
    matrix_path = out_dir / "evidence_and_grouping_matrix.json"
    result_path = out_dir / "result.json"

    atomic_write_text(md_path, md_text)
    atomic_write_json(matrix_path, evidence_matrix)

    sources_manifest = (
        work_index.get("self_sources", [])
        + work_index.get("literature_sources", [])
    )
    uncertainties = list(dict.fromkeys(
        list(work_index.get("missing_materials", []))
        + [str(u) for u in (draft.get("uncertainty") or []) if str(u).strip()]
    ))
    change_records = list(draft.get("change_records") or [])
    change_records.append({
        "timestamp": utc_now_iso(),
        "mode": mode,
        "verification_passed": audit["passed"],
        "blocker_count": audit["blocker_count"],
        "warning_count": audit["warning_count"],
        "note": f"Deterministic build ({mode}) completed" + (f"; status downgraded from {downgraded_from} to {final_status}" if downgraded_from else ""),
    })

    base_result: Dict[str, Any] = {
        "case_id": case_brief["case_id"],
        "status": final_status,
        "mode": mode,
        "verification_passed": audit["passed"],
        "generated_at": utc_now_iso(),
        "language": draft.get("language", case_brief["output_contract"].get("language", "auto")),
        "citation_style": draft.get("citation_style", case_brief["output_contract"].get("citation_style", "auto")),
        "deliverable_markdown": md_text,
        "sections": {
            "background": draft.get("background", {}),
            "related_work": draft.get("related_work", {}),
            "research_gap": draft.get("research_gap", {}),
            "contributions": draft.get("contributions", []),
        },
        "sources": sources_manifest,
        "uncertainty": uncertainties,
        "human_confirmation_items": draft.get("human_confirmation_items", []),
        "change_records": change_records,
        "audit_summary": {
            "passed": audit["passed"],
            "blocker_count": audit["blocker_count"],
            "warning_count": audit["warning_count"],
            "section_status": audit["section_status"],
            "citation_coverage_ratio": audit["citation_audit"]["coverage_ratio"],
            "verified_citation_count": audit["citation_audit"]["verified_count"],
            "group_count": audit["grouping_audit"]["group_count"],
        },
        "artifacts": {
            "manuscript_markdown": str(md_path),
            "evidence_and_grouping_matrix": str(matrix_path),
            "result_json": str(result_path),
        },
    }
    if downgraded_from:
        base_result["downgraded_from"] = downgraded_from

    final_result = map_contract_fields(
        base_result=base_result,
        contract=case_brief["output_contract"],
        markdown_text=md_text,
        evidence_matrix=evidence_matrix,
        draft=draft,
        extra_fields=extra_fields,
    )
    atomic_write_json(result_path, final_result)

    actionable_fixes = [
        {
            "severity": item["severity"],
            "code": item["code"],
            "location": item["location"],
            "message": item["message"],
            "fix": item["fix"],
        }
        for item in (audit["blockers"] + audit["warnings"])
    ]

    cli_report = {
        "ok": audit["passed"] or mode == "draft",
        "mode": mode,
        "case_id": case_brief["case_id"],
        "status": final_result["status"],
        "verification_passed": audit["passed"],
        "blocker_count": audit["blocker_count"],
        "warning_count": audit["warning_count"],
        "outputs": {
            "result_json": str(result_path),
            "manuscript_markdown": str(md_path),
            "evidence_and_grouping_matrix": str(matrix_path),
        },
        "actionable_fixes": actionable_fixes,
    }
    print(json.dumps(cli_report, ensure_ascii=False, indent=2))

    if mode == "final" and not audit["passed"]:
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="studio.py",
        description="Deterministic prep, paged read, and audit-gated build tool for Introduction & Related Work.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="Ingest /input materials into dual-layer index and draft template.")
    p_prep.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and materials.")
    p_prep.add_argument("--work-dir", required=True, help="Working directory (e.g., /app/work).")
    p_prep.set_defaults(func=cmd_prep)

    p_read = sub.add_parser("read", help="Paged/search inspection of indexed self-manuscript and external literature.")
    p_read.add_argument("--work-dir", required=True, help="Working directory created by prep.")
    p_read.add_argument("--layer", choices=["all", "self", "lit"], default="all", help="Evidence layer to read.")
    p_read.add_argument("--source", default="", help="Optional filter on source_id, source_path, or citation_key.")
    p_read.add_argument("--search", default="", help="Optional case-insensitive substring query.")
    p_read.add_argument("--start", type=int, default=0, help="Start offset.")
    p_read.add_argument("--limit", type=int, default=25, help="Max items to return.")
    p_read.set_defaults(func=cmd_read)

    p_build = sub.add_parser("build", help="Audit draft, render Markdown + evidence matrix, and emit contract-aligned result.json.")
    p_build.add_argument("--work-dir", required=True, help="Working directory created by prep.")
    p_build.add_argument("--out-dir", required=True, help="Output directory (e.g., /app/output).")
    p_build.add_argument("--draft", default="", help="Path to edited draft JSON (defaults to <work-dir>/draft.json).")
    p_build.add_argument("--extra-fields", default="", help="Optional JSON file with additional contract fields.")
    p_build.add_argument("--mode", choices=["draft", "final"], required=True, help="draft allows early save; final enforces zero blockers.")
    p_build.set_defaults(func=cmd_build)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
