#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Academic Language Polishing Studio (studio.py)
Pure Python 3.9+ standard-library deterministic engine for:
  1. `prep`  : Parse /input (case.json, task.md, manuscripts, glossaries), dynamically extract
               output_contract, split paragraphs/sentences (p1-s1), scan locked invariants
               (numbers/units, formulas/LaTeX, citations, cross-refs), hedging profiles,
               terminology conflicts, and abbreviation definitions.
  2. `read`  : Paginated / searchable reader for long manuscripts to stay within token budgets.
  3. `build` : Run deterministic audits (invariant conservation, hedging/negation/causality drift,
               minimal-edit diff & over-rewrite guard, unlogged/phantom edit checks, terminology
               & abbreviation consistency), dynamically map all output_contract fields, and
               atomically write result.json + polished_manuscript.md + change_log.md +
               terminology_table.md.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# 受控枚举与核心词典
# ---------------------------------------------------------------------------

CONTROLLED_EDIT_TYPES: Set[str] = {
    "grammar",
    "syntax",
    "collocation",
    "punctuation",
    "terminology",
    "abbreviation",
    "tone",
    "hedging",
    "chinglish",
    "conciseness",
    "clarity",
    "formatting",
}

TEXT_EXTENSIONS: Set[str] = {
    ".md", ".txt", ".tex", ".json", ".csv", ".tsv", ".yaml", ".yml", ".rst", ".bib",
}

# 英文句末缩写保护表（句点不触发切句）
NON_BREAKING_ABBREVS: Tuple[str, ...] = (
    "Fig.", "Figs.", "Tab.", "Tabs.", "Eq.", "Eqs.", "Sec.", "Secs.",
    "Ref.", "Refs.", "Vol.", "No.", "pp.", "vs.", "e.g.", "i.e.",
    "et al.", "etc.", "Dr.", "Prof.", "Mr.", "Ms.", "Mrs.", "St.",
    "Jr.", "Sr.", "approx.", "ca.", "cf.", "Inc.", "Ltd.", "al.",
    "Suppl.", "Alg.", "App.", "Ch.", "Ph.D.", "U.S.", "U.K.",
)

# 限定词强度词典（中英双语）
HEDGED_PHRASES_EN: Tuple[str, ...] = (
    "tend to", "tends to", "tended to", "appear to", "appears to", "appeared to",
    "seem to", "seems to", "seemed to", "consistent with", "associated with",
    "correlated with", "linked to", "to some extent", "under certain conditions",
    "in part", "at least partially", "may be", "might be", "could be",
)
HEDGED_WORDS_EN: Tuple[str, ...] = (
    "may", "might", "could", "appear", "appears", "appeared", "seem", "seems", "seemed",
    "suggest", "suggests", "suggested", "indicate", "indicates", "indicated",
    "likely", "unlikely", "possible", "possibly", "potentially", "potential",
    "probable", "probably", "plausible", "plausibly", "partially", "preliminary",
    "tentative", "tentatively", "approximately", "roughly", "presumably", "arguably",
)
HEDGED_TERMS_ZH: Tuple[str, ...] = (
    "可能", "或许", "似乎", "提示", "暗示", "倾向于", "在一定程度上", "初步",
    "大约", "近似", "有望", "有待进一步", "推测", "尚不确定",
)

MODERATE_WORDS_EN: Tuple[str, ...] = (
    "show", "shows", "showed", "shown", "reveal", "reveals", "revealed",
    "support", "supports", "supported", "observe", "observed", "find", "found",
    "generally", "typically", "largely", "mostly", "substantially",
)
MODERATE_TERMS_ZH: Tuple[str, ...] = (
    "显示", "揭示", "表明", "支持", "观察到", "发现", "通常", "一般而言", "较大程度上",
)

STRONG_PHRASES_EN: Tuple[str, ...] = (
    "directly causes", "directly caused", "beyond doubt", "without doubt",
    "in all cases", "100% certain",
)
STRONG_WORDS_EN: Tuple[str, ...] = (
    "prove", "proves", "proved", "proven",
    "demonstrate", "demonstrates", "demonstrated",
    "confirm", "confirms", "confirmed",
    "establish", "establishes", "established",
    "guarantee", "guarantees", "guaranteed",
    "always", "never", "definitely", "certainly", "undoubtedly", "unquestionably",
    "conclusively", "decisively", "completely", "totally", "absolutely",
    "solely", "eliminates", "eliminated",
    "revolutionary", "groundbreaking", "unprecedented", "perfect", "flawless",
)
STRONG_TERMS_ZH: Tuple[str, ...] = (
    "证明", "证实", "确证", "必定", "必然", "绝对", "总是", "从不",
    "毫无疑问", "彻底", "完全", "决定性", "颠覆性", "史无前例", "完美",
)

# 明显宣传化/绝对化修辞词（允许通过 edit_type="tone" 合规降噪）
HYPED_WORDS: Set[str] = {
    "revolutionary", "groundbreaking", "unprecedented", "perfect", "flawless",
    "totally", "completely", "absolutely", "definitely", "undoubtedly", "unquestionably",
    "颠覆性", "史无前例", "完美", "绝对", "彻底", "毫无疑问",
}

CORRELATIONAL_EN: Tuple[str, ...] = (
    "associated with", "correlated with", "linked to", "related to", "correlates with",
    "association between", "correlation between", "co-occurs with",
)
CORRELATIONAL_ZH: Tuple[str, ...] = ("相关", "关联", "伴随", "相关性")

CAUSAL_EN: Tuple[str, ...] = (
    "causes", "caused", "directly causes", "directly caused", "drives", "driven by",
    "leads to", "led to", "results in", "resulted in", "induces", "induced",
    "triggers", "triggered", "determines", "determined",
)
CAUSAL_ZH: Tuple[str, ...] = ("导致", "引起", "造成", "诱发", "直接导致", "决定")

NEGATION_PHRASES_EN: Tuple[str, ...] = (
    "do not", "does not", "did not", "will not", "would not", "should not",
    "could not", "can not", "fail to", "failed to", "fails to",
    "lack of", "absence of", "no longer",
)
NEGATION_WORDS_EN: Tuple[str, ...] = (
    "not", "no", "never", "neither", "nor", "without", "cannot", "can't",
    "don't", "doesn't", "didn't", "won't", "wouldn't", "isn't", "aren't",
    "wasn't", "weren't", "hardly", "rarely", "seldom", "unable", "none",
)
NEGATION_TERMS_ZH: Tuple[str, ...] = (
    "并非", "绝非", "没有", "并未", "未能", "无法", "不能", "不再", "无", "不", "未",
)

# 常见无需额外展开的通用缩写/单位/罗马数字白名单
COMMON_ABBR_WHITELIST: Set[str] = {
    "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
    "DNA", "RNA", "ATP", "ADP", "NAD", "PH", "UV", "IR", "NMR", "MRI", "CT",
    "AI", "IT", "UK", "US", "USA", "EU", "UN", "WHO", "FDA", "IEEE", "ACM", "SI",
    "CI", "SD", "SE", "IQR", "ANOVA", "PDF", "HTML", "JSON", "CSV", "TSV", "XML",
    "URL", "URI", "API", "CPU", "GPU", "TPU", "RAM", "ROM", "RGB", "HSV", "OK", "ID",
    "HZ", "KHZ", "MHZ", "GHZ", "THZ", "PA", "KPA", "MPA", "GPA", "EV", "KEV", "MEV", "GEV",
    "KB", "MB", "GB", "TB", "PB", "DB", "RPM", "FPS", "BPS", "PPM", "PPB",
    "FIG", "FIGS", "TAB", "TABS", "EQ", "EQS", "SEC", "REF", "VOL", "NO", "ET", "AL",
    "AM", "PM", "AD", "BC", "DOI", "ISBN", "ISSN", "ORCID",
}

# 常见科学单位正则片段（区分大小写）
UNIT_TOKENS: Tuple[str, ...] = (
    "wt%", "vol%", "at%", "°C", "°F", "℃", "%", "‰",
    "mK", "K",
    "nm", "μm", "um", "mm", "cm", "km", "m", "Å",
    "ng", "μg", "ug", "mg", "kg", "g",
    "nL", "μL", "uL", "mL", "L",
    "nM", "μM", "uM", "mM", "M", "mmol", "mol",
    "fs", "ps", "ns", "μs", "us", "ms", "min", "hrs", "hr", "days", "day", "yrs", "yr", "s", "h",
    "THz", "GHz", "MHz", "kHz", "Hz",
    "GPa", "MPa", "kPa", "Pa", "bar", "atm", "Torr",
    "kV", "mV", "V", "mA", "μA", "uA", "A",
    "MW", "kW", "mW", "W", "MJ", "kJ", "J",
    "GeV", "MeV", "keV", "eV", "kcal", "cal",
    "dB", "fps", "rpm", "bps", "KB", "MB", "GB", "TB", "px", "dpi", "ppm", "ppb",
    "tokens", "epochs", "steps", "layers", "params", "samples", "patients", "subjects",
)
UNIT_ALT = "|".join(re.escape(u) for u in sorted(UNIT_TOKENS, key=len, reverse=True))
# 匹配单单位或复合单位（如 mg/L, kJ/mol, m/s^2, °C/min）
UNIT_REGEX = rf"(?:{UNIT_ALT})(?:/(?:{UNIT_ALT})(?:\^[-+]?\d+)?)?"


# ---------------------------------------------------------------------------
# 通用工具函数
# ---------------------------------------------------------------------------

def atomic_write_text(path: Path, content: str) -> None:
    """使用临时文件 + os.replace 原子写入 UTF-8 文本，避免中途截断。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_text_with_fallback(path: Path) -> Tuple[str, Optional[str]]:
    """读取文本文件，UTF-8 失败时回退到 gb18030 / latin-1 并诚实记录告警。"""
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        return "", f"Binary/null bytes detected in {path.name}; skipped."
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(enc), None
        except UnicodeDecodeError:
            pass
    for enc in ("gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            return text, f"Encoding fallback used for {path.name}: decoded with {enc} instead of UTF-8."
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace"), f"Severe encoding corruption in {path.name}; replacement chars inserted."


def detect_garbled_ratio(text: str) -> float:
    """计算替换字符或异常控制字符比例，用于识别严重乱码输入。"""
    if not text:
        return 0.0
    bad = 0
    for ch in text:
        code = ord(ch)
        if ch == "\ufffd" or (code < 32 and ch not in ("\n", "\r", "\t")):
            bad += 1
    return bad / max(len(text), 1)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# 动态 output_contract 解析与状态映射
# ---------------------------------------------------------------------------

def extract_output_contract(case_data: Dict[str, Any], task_md: str) -> Dict[str, Any]:
    """从 case.json 和 task.md 动态解析 output_contract、必填字段与 status 枚举。"""
    contract: Dict[str, Any] = {
        "required_fields": [],
        "optional_fields": [],
        "field_types": {},
        "status_enum": [],
        "raw_contract": None,
    }

    oc = case_data.get("output_contract")
    if isinstance(oc, dict):
        contract["raw_contract"] = oc
        req = oc.get("required_fields") or oc.get("required") or []
        if isinstance(req, list):
            contract["required_fields"].extend(str(x) for x in req if isinstance(x, str))
        elif isinstance(req, dict):
            for k, v in req.items():
                contract["required_fields"].append(str(k))
                if isinstance(v, str):
                    contract["field_types"][str(k)] = v
                elif isinstance(v, dict) and "type" in v:
                    contract["field_types"][str(k)] = str(v["type"])

        fields_obj = oc.get("fields")
        if isinstance(fields_obj, dict):
            for k, v in fields_obj.items():
                if isinstance(v, dict):
                    if v.get("required", True):
                        contract["required_fields"].append(str(k))
                    else:
                        contract["optional_fields"].append(str(k))
                    if "type" in v:
                        contract["field_types"][str(k)] = str(v["type"])
                    if k == "status" and isinstance(v.get("enum"), list):
                        contract["status_enum"] = [str(e) for e in v["enum"]]
                else:
                    contract["required_fields"].append(str(k))
                    if isinstance(v, str):
                        contract["field_types"][str(k)] = v

        schema = oc.get("schema") or oc.get("json_schema") or (oc if "properties" in oc else None)
        if isinstance(schema, dict):
            if isinstance(schema.get("required"), list):
                contract["required_fields"].extend(str(x) for x in schema["required"] if isinstance(x, str))
            props = schema.get("properties")
            if isinstance(props, dict):
                for k, spec in props.items():
                    if isinstance(spec, dict):
                        if "type" in spec:
                            t = spec["type"]
                            contract["field_types"][str(k)] = t[0] if isinstance(t, list) and t else str(t)
                        if k == "status" and isinstance(spec.get("enum"), list):
                            contract["status_enum"] = [str(e) for e in spec["enum"]]

        if isinstance(oc.get("status_enum"), list):
            contract["status_enum"] = [str(e) for e in oc["status_enum"]]

    # 顶层回退
    if isinstance(case_data.get("required_fields"), list):
        contract["required_fields"].extend(str(x) for x in case_data["required_fields"] if isinstance(x, str))
    if isinstance(case_data.get("status_enum"), list) and not contract["status_enum"]:
        contract["status_enum"] = [str(e) for e in case_data["status_enum"]]

    # 如果 task.md 里明确有 JSON 示例且 case.json 无 contract，做温和补充提示（仅当无显式 required_fields）
    if not contract["required_fields"] and task_md:
        m = re.search(r"required[_\s]+fields?\s*[:：]\s*`?\[([^\]]+)\]`?", task_md, re.IGNORECASE)
        if m:
            items = [x.strip().strip("'\"` ") for x in m.group(1).split(",") if x.strip()]
            contract["required_fields"].extend(items)

    # 去重保序
    seen: Set[str] = set()
    dedup_req: List[str] = []
    for f in contract["required_fields"]:
        if f and f not in seen:
            seen.add(f)
            dedup_req.append(f)
    contract["required_fields"] = dedup_req
    return contract


def map_status_to_enum(internal_status: str, status_enum: Sequence[str]) -> str:
    """将内部状态（completed/partial/refused/failed）映射到契约要求的 status 枚举。"""
    if not status_enum:
        return internal_status
    lower_map = {e.lower(): e for e in status_enum}
    if internal_status.lower() in lower_map:
        return lower_map[internal_status.lower()]

    synonyms: Dict[str, Tuple[str, ...]] = {
        "completed": ("completed", "complete", "ok", "success", "succeeded", "done", "pass", "passed", "final"),
        "partial": ("partial", "incomplete", "draft", "in_progress", "needs_review", "warning", "degraded"),
        "refused": ("refused", "rejected", "declined", "unsupported", "not_applicable", "skipped", "aborted", "partial", "failed"),
        "failed": ("failed", "error", "err", "aborted", "invalid", "partial"),
    }
    for cand in synonyms.get(internal_status, (internal_status,)):
        if cand in lower_map:
            return lower_map[cand]
    return status_enum[0]


# ---------------------------------------------------------------------------
# 术语表解析与冲突检测
# ---------------------------------------------------------------------------

def parse_glossary_entries(raw: Any, source_label: str) -> List[Dict[str, Any]]:
    """支持 list[dict], dict[term->preferred], 或 CSV/Markdown 表格文本。"""
    entries: List[Dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                concept = str(
                    item.get("concept") or item.get("source") or item.get("zh")
                    or item.get("term") or item.get("key") or ""
                ).strip()
                preferred = str(
                    item.get("preferred") or item.get("target") or item.get("en")
                    or item.get("canonical") or item.get("standard") or ""
                ).strip()
                avoid_raw = item.get("avoid") or item.get("variants") or item.get("forbidden") or item.get("deprecated") or []
                if isinstance(avoid_raw, str):
                    avoid = [x.strip() for x in re.split(r"[;,|、]", avoid_raw) if x.strip()]
                elif isinstance(avoid_raw, list):
                    avoid = [str(x).strip() for x in avoid_raw if str(x).strip()]
                else:
                    avoid = []
                if concept or preferred:
                    entries.append({
                        "concept": concept or preferred,
                        "preferred": preferred or concept,
                        "preferred_short": str(item.get("preferred_short") or item.get("abbr") or item.get("abbreviation") or "").strip(),
                        "avoid": avoid,
                        "notes": str(item.get("notes") or "").strip(),
                        "origin": source_label,
                    })
            elif isinstance(item, str) and ("->" in item or ":" in item or "：" in item):
                parts = re.split(r"->|:|：", item, maxsplit=1)
                if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                    entries.append({
                        "concept": parts[0].strip(),
                        "preferred": parts[1].strip(),
                        "preferred_short": "",
                        "avoid": [],
                        "notes": "",
                        "origin": source_label,
                    })
    elif isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, dict):
                sub = dict(v)
                sub.setdefault("concept", k)
                entries.extend(parse_glossary_entries([sub], source_label))
            elif isinstance(v, str):
                entries.append({
                    "concept": str(k).strip(),
                    "preferred": v.strip(),
                    "preferred_short": "",
                    "avoid": [],
                    "notes": "",
                    "origin": source_label,
                })
    return entries


def parse_glossary_file(path: Path, text: str) -> List[Dict[str, Any]]:
    ext = path.suffix.lower()
    if ext == ".json":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict) and ("glossary" in obj or "terms" in obj):
                obj = obj.get("glossary") or obj.get("terms")
            return parse_glossary_entries(obj, path.name)
        except json.JSONDecodeError:
            return []
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        rows = [dict(r) for r in reader if any((v or "").strip() for v in r.values())]
        return parse_glossary_entries(rows, path.name)
    # Markdown 表格解析
    entries: List[Dict[str, Any]] = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("|")]
    if len(lines) >= 3:
        headers = [h.strip().lower() for h in lines[0].strip("|").split("|")]
        for row_ln in lines[2:]:
            if set(row_ln.replace("|", "").replace("-", "").replace(":", "").strip()) == set():
                continue
            cols = [c.strip() for c in row_ln.strip("|").split("|")]
            if len(cols) >= 2:
                row_dict = {headers[i]: cols[i] for i in range(min(len(headers), len(cols)))}
                entries.extend(parse_glossary_entries([row_dict], path.name))
    return entries


def detect_glossary_conflicts(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """检测输入术语表内部冲突：同一概念指向多个互相矛盾的首选写法，或首选同时出现在禁用列表。"""
    by_concept: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in entries:
        key = normalize_ws(e.get("concept", "")).lower()
        if key:
            by_concept[key].append(e)

    conflicts: List[Dict[str, Any]] = []
    for key, group in by_concept.items():
        prefs = []
        for g in group:
            p = normalize_ws(g.get("preferred", ""))
            if p and p not in prefs:
                prefs.append(p)
        if len(prefs) > 1:
            conflicts.append({
                "concept": group[0].get("concept", key),
                "conflicting_preferred": prefs,
                "origins": sorted({g.get("origin", "input") for g in group}),
                "issue": f"Input glossary defines conflicting preferred forms for '{group[0].get('concept', key)}': {prefs}",
            })
        # 检查 preferred 与 avoid 自相矛盾
        all_avoid = {normalize_ws(a).lower() for g in group for a in g.get("avoid", [])}
        for p in prefs:
            if p.lower() in all_avoid:
                conflicts.append({
                    "concept": group[0].get("concept", key),
                    "conflicting_preferred": [p],
                    "origins": sorted({g.get("origin", "input") for g in group}),
                    "issue": f"Preferred term '{p}' also appears in avoid/forbidden list for '{group[0].get('concept', key)}'.",
                })
    return conflicts


# ---------------------------------------------------------------------------
# 段落与句子切分引擎（支持中英文 + Markdown + LaTeX）
# ---------------------------------------------------------------------------

LATEX_ENV_RE = re.compile(
    r"\\begin\{(equation|align|gather|multline|eqnarray|verbatim|lstlisting|minted)\*?\}[\s\S]*?"
    r"\\end\{\1\*?\}",
    re.MULTILINE,
)

INLINE_PROTECT_RE = re.compile(
    r"(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|(?<!\$)\$(?!\$)[^$\n]+?(?<!\$)\$(?!\$)|"
    r"\\(?:cite|citep|citet|citeauthor|citeyear|ref|eqref|autoref|cref|Cref|label|url|href)\*?(?:\[[^\]]*\])*\{[^}]+\})"
)


def split_sentences(paragraph: str) -> List[str]:
    """在保护公式、LaTeX 命令、小数和常见缩写的前提下安全切分中英文句子。"""
    text = paragraph.strip()
    if not text:
        return []

    tokens: List[str] = []

    def _stash(m: re.Match) -> str:
        idx = len(tokens)
        tokens.append(m.group(0))
        return f"\x01T{idx}\x02"

    # 1. 保护公式与 LaTeX 命令
    masked = INLINE_PROTECT_RE.sub(_stash, text)

    # 2. 保护常见缩写点号（如 Fig., Eq., e.g., et al.）
    for abbr in sorted(NON_BREAKING_ABBREVS, key=len, reverse=True):
        esc = re.escape(abbr)
        masked = re.sub(rf"(?<!\w){esc}", lambda m: _stash(m), masked)

    # 3. 保护小数点与版本号（如 3.14, 0.05, 2.1.3）
    masked = re.sub(r"\d+(?:\.\d+)+", _stash, masked)

    # 4. 保护单字母缩写（如 A. B. Smith / U.S.A.）
    masked = re.sub(r"\b(?:[A-Z]\.){2,}", _stash, masked)

    # 5. 切分：英文 [.!?] 后接空白或结束，中文 [。！？] 后直接切分
    #    允许句末标点后紧跟引号/右括号，且若标点后紧跟逗号/分号则不切
    raw_parts: List[str] = []
    start = 0
    pattern = re.compile(
        r"([。！？]+[\"”’）)】\]]*)|([.!?]+[\"”’'\)\]]*(?=\s+(?:[\x01A-Z\u4e00-\u9fff\"“'\(\[\\]|\d)|$))"
    )
    for m in pattern.finditer(masked):
        end = m.end()
        seg = masked[start:end].strip()
        if seg:
            raw_parts.append(seg)
        start = end
    tail = masked[start:].strip()
    if tail:
        raw_parts.append(tail)

    # 6. 恢复占位符
    def _restore(s: str) -> str:
        # 迭代恢复以防嵌套保护
        prev = None
        while prev != s:
            prev = s
            s = re.sub(r"\x01T(\d+)\x02", lambda m: tokens[int(m.group(1))], s)
        return s.strip()

    sentences = [_restore(p) for p in raw_parts if _restore(p)]
    return sentences if sentences else [text]


def segment_document(text: str, source_id: str, start_para_idx: int = 1) -> Tuple[List[Dict[str, Any]], int]:
    """将完整文档按段落与句子切分并编号（p1-s1, p1-s2, ...），保留标题与代码块/纯公式块标记。"""
    sentences_out: List[Dict[str, Any]] = []
    para_idx = start_para_idx
    current_section = "Body"

    # 先按围栏代码块与 LaTeX 独立环境拆分
    blocks: List[Tuple[str, bool]] = []  # (block_text, is_verbatim)
    pos = 0
    fence_or_env = re.compile(
        r"(^```[\s\S]*?^```|\$\$[\s\S]+?\$\$|"
        r"\\begin\{(equation|align|gather|multline|eqnarray|verbatim|lstlisting|minted)\*?\}[\s\S]*?"
        r"\\end\{\2\*?\})",
        re.MULTILINE,
    )
    for m in fence_or_env.finditer(text):
        before = text[pos:m.start()]
        if before.strip():
            blocks.append((before, False))
        blocks.append((m.group(0).strip(), True))
        pos = m.end()
    after = text[pos:]
    if after.strip():
        blocks.append((after, False))

    for block_text, is_verbatim in blocks:
        if is_verbatim:
            sid = f"p{para_idx}-s1"
            sentences_out.append({
                "sid": sid,
                "source_id": source_id,
                "paragraph_index": para_idx,
                "sentence_index": 1,
                "section": current_section,
                "is_heading": False,
                "is_verbatim": True,
                "text": block_text,
            })
            para_idx += 1
            continue

        # 按空行拆段落，再单独把 Markdown 标题 / LaTeX \section 拆成独立段落
        raw_paras = re.split(r"\n\s*\n+", block_text.strip())
        expanded_paras: List[Tuple[str, bool]] = []
        for rp in raw_paras:
            lines = rp.splitlines()
            buf: List[str] = []
            for ln in lines:
                s_ln = ln.strip()
                is_md_head = bool(re.match(r"^#{1,6}\s+\S", s_ln))
                is_tex_head = bool(re.match(r"^\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?\{.+\}", s_ln))
                if is_md_head or is_tex_head:
                    if buf:
                        expanded_paras.append(("\n".join(buf).strip(), False))
                        buf = []
                    expanded_paras.append((s_ln, True))
                else:
                    buf.append(ln)
            if buf:
                joined = "\n".join(buf).strip()
                if joined:
                    expanded_paras.append((joined, False))

        for para_text, is_heading in expanded_paras:
            if not para_text.strip():
                continue
            if is_heading:
                clean_sec = re.sub(r"^#{1,6}\s+", "", para_text)
                clean_sec = re.sub(r"^\\[a-z]+\*?\{([^}]*)\}.*$", r"\1", clean_sec).strip()
                if clean_sec:
                    current_section = clean_sec
                sid = f"p{para_idx}-s1"
                sentences_out.append({
                    "sid": sid,
                    "source_id": source_id,
                    "paragraph_index": para_idx,
                    "sentence_index": 1,
                    "section": current_section,
                    "is_heading": True,
                    "is_verbatim": False,
                    "text": para_text,
                })
                para_idx += 1
                continue

            # 普通段落：将单行软换行折叠为空格再分句（保留行内列表项）
            folded = re.sub(r"(?<!\n)\n(?!\s*(?:[-*+]|\d+\.)\s)", " ", para_text)
            sents = split_sentences(folded)
            for s_idx, s_txt in enumerate(sents, start=1):
                sentences_out.append({
                    "sid": f"p{para_idx}-s{s_idx}",
                    "source_id": source_id,
                    "paragraph_index": para_idx,
                    "sentence_index": s_idx,
                    "section": current_section,
                    "is_heading": False,
                    "is_verbatim": False,
                    "text": s_txt,
                })
            para_idx += 1

    return sentences_out, para_idx


# ---------------------------------------------------------------------------
# 锁定实体提取（数值/单位、公式/LaTeX、引用、图表指向）
# ---------------------------------------------------------------------------

def _expand_num_citation_group(inner: str) -> List[str]:
    """展开 [1-3, 5] -> ['num:1', 'num:2', 'num:3', 'num:5']。"""
    out: List[str] = []
    for part in re.split(r"[,;]", inner):
        p = part.strip()
        if not p:
            continue
        m_range = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", p)
        if m_range:
            a, b = int(m_range.group(1)), int(m_range.group(2))
            if a <= b and (b - a) <= 50:
                for k in range(a, b + 1):
                    out.append(f"num:{k}")
            else:
                out.append(f"num:{a}-{b}")
        elif re.match(r"^\d+$", p):
            out.append(f"num:{int(p)}")
    return out


def _canon_crossref_kind(raw_kind: str) -> str:
    k = raw_kind.strip().lower().rstrip(".")
    if k in ("fig", "figs", "figure", "figures", "图"):
        return "fig"
    if k in ("tab", "tabs", "table", "tables", "表"):
        return "table"
    if k in ("eq", "eqs", "equation", "equations", "式", "公式"):
        return "eq"
    if k in ("sec", "secs", "section", "sections", "节"):
        return "sec"
    if k in ("alg", "algs", "algorithm", "algorithms", "算法"):
        return "alg"
    if k in ("app", "appendix", "appendices", "附录"):
        return "app"
    if k in ("章", "chapter", "chapters"):
        return "chap"
    return k


def extract_invariants(text: str) -> Dict[str, List[str]]:
    """
    提取句子中的四类锁定不变量：
      - formulas_and_latex
      - citations
      - cross_refs
      - numbers_and_units
    按层次掩码提取，防止公式内数字或引用编号在数值层重复误判。
    """
    formulas_and_latex: List[str] = []
    citations: List[str] = []
    cross_refs: List[str] = []
    numbers_and_units: List[str] = []

    work = text

    # 1. 提取公式
    formula_re = re.compile(
        r"\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|"
        r"\\begin\{(?:equation|align|gather|multline|eqnarray)\*?\}[\s\S]+?\\end\{(?:equation|align|gather|multline|eqnarray)\*?\}|"
        r"(?<!\$)\$(?!\$)[^$\n]+?(?<!\$)\$(?!\$)"
    )

    def _take_formula(m: re.Match) -> str:
        norm = re.sub(r"\s+", " ", m.group(0)).strip()
        formulas_and_latex.append(f"formula:{norm}")
        return " "

    work = formula_re.sub(_take_formula, work)

    # 2. 提取关键 LaTeX 引用/交叉引用/标签/URL 命令
    tex_cmd_re = re.compile(
        r"\\(cite|citep|citet|citeauthor|citeyear|ref|eqref|autoref|cref|Cref|label|url|href)\*?(?:\[[^\]]*\])*\{([^}]+)\}"
    )

    def _take_tex_cmd(m: re.Match) -> str:
        cmd = m.group(1)
        arg = m.group(2).strip()
        if cmd.startswith("cite"):
            for key in arg.split(","):
                k = key.strip()
                if k:
                    citations.append(f"cite:{k}")
        else:
            # \ref, \eqref, \autoref, \cref, \label, \url, \href 均进入强守恒
            cmd_norm = "ref" if cmd.lower() in ("ref", "eqref", "autoref", "cref") else cmd
            formulas_and_latex.append(f"latex:\\{cmd_norm}{{{arg}}}")
        return " "

    work = tex_cmd_re.sub(_take_tex_cmd, work)

    # 3. 提取数字方括号引用 [1], [1, 2], [1-3]
    num_cite_re = re.compile(r"\[(\s*\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[-–—]\s*\d+)?)*\s*)\]")

    def _take_num_cite(m: re.Match) -> str:
        citations.extend(_expand_num_citation_group(m.group(1)))
        return " "

    work = num_cite_re.sub(_take_num_cite, work)

    # 4. 提取括号内作者-年份引用 (Smith et al., 2021; Wang & Li, 2022)
    paren_ay_re = re.compile(r"\(([^()]{3,160}?(?:19|20)\d{2}[a-z]?[^()]{0,60})\)")

    def _take_paren_ay(m: re.Match) -> str:
        body = m.group(1)
        # 必须包含作者字母或中文字符 + 年份，避免误捕 (2020-2023) 纯年份范围
        parts = [p.strip() for p in re.split(r";", body) if p.strip()]
        matched_any = False
        for part in parts:
            ym = re.search(r"([A-Z][A-Za-z'\-]+|[\u4e00-\u9fff]{2,4})[^;]*?(19\d{2}|20\d{2})([a-z]?)", part)
            if ym:
                surname = ym.group(1).lower()
                year = ym.group(2) + ym.group(3)
                # 排除 (Fig. 2021) 等伪匹配
                if surname not in ("fig", "table", "eq", "section", "sec", "version", "year", "from", "since", "between"):
                    citations.append(f"ay:{surname}:{year}")
                    matched_any = True
        return " " if matched_any else m.group(0)

    work = paren_ay_re.sub(_take_paren_ay, work)

    # 4b. 行内叙事作者-年份引用：Smith et al. (2021) / Wang and Li (2022)
    narr_ay_re = re.compile(
        r"\b([A-Z][A-Za-z'\-]+)(?:\s+et\s+al\.|\s+(?:and|&)\s+[A-Z][A-Za-z'\-]+)?\s*\(((?:19|20)\d{2}[a-z]?)\)"
    )

    def _take_narr_ay(m: re.Match) -> str:
        surname = m.group(1).lower()
        if surname in ("in", "since", "from", "by", "after", "before", "year", "table", "figure", "section"):
            return m.group(0)
        citations.append(f"ay:{surname}:{m.group(2)}")
        return " "

    work = narr_ay_re.sub(_take_narr_ay, work)

    # 5. 提取英文与中文图表/公式/章节交叉指向
    en_xref_re = re.compile(
        r"\b(?:Supplementary\s+|Suppl\.?\s+)?"
        r"(Figures?|Figs?\.|Tables?|Tabs?\.|Equations?|Eqs?\.|Sections?|Secs?\.|Algorithms?|Algs?\.|Appendices|Appendix)\s*"
        r"\(?([A-Za-z]?\d+(?:\.\d+)*[a-z]?(?:\s*(?:[-–—]|,|and|&)\s*[A-Za-z]?\d+(?:\.\d+)*[a-z]?)*)\)?",
        re.IGNORECASE,
    )

    def _take_en_xref(m: re.Match) -> str:
        kind = _canon_crossref_kind(m.group(1))
        ids_raw = m.group(2)
        for token in re.split(r"\s*(?:,|and|&)\s*", ids_raw):
            t = token.strip()
            if not t:
                continue
            cross_refs.append(f"{kind}:{t.lower()}")
        return " "

    work = en_xref_re.sub(_take_en_xref, work)

    zh_xref_re = re.compile(
        r"(?:补充)?(图|表|公式|式)\s*\(?([A-Za-z]?\d+(?:\.\d+)*[a-z]?)\)?|"
        r"第\s*([A-Za-z]?\d+(?:\.\d+)*)\s*(节|章)"
    )

    def _take_zh_xref(m: re.Match) -> str:
        if m.group(1):
            kind = _canon_crossref_kind(m.group(1))
            cross_refs.append(f"{kind}:{m.group(2).lower()}")
        else:
            kind = _canon_crossref_kind(m.group(4))
            cross_refs.append(f"{kind}:{m.group(3).lower()}")
        return " "

    work = zh_xref_re.sub(_take_zh_xref, work)

    # 6. 提取数值、统计量与单位
    #    覆盖：p < 0.01, R^2 = 0.94, 12.5 ± 0.4 mm, -3.2 × 10^-4, 1.2e-5, 14.8%, 300 K, 50 mg/L, 1,250
    #    先提取带单位/科学计数/误差符号的数值，再提取其余独立数值
    num_core = r"[-+−]?\d{1,3}(?:,\d{3})*(?:\.\d+)?|[-+−]?\d+(?:\.\d+)?"
    sci_tail = r"(?:[eE][-+]?\d+|\s*[×xX\*]\s*10\^?\{?[-+−]?\d+\}?)?"
    pm_tail = rf"(?:\s*±\s*(?:{num_core}){sci_tail})?"
    # 单位必须在词边界处结束（防止把 "50 meters" 里的 "m" 误截出来）
    num_unit_re = re.compile(
        rf"(?<![A-Za-z0-9_])((?:{num_core}){sci_tail}{pm_tail})(?:\s*({UNIT_REGEX})(?![A-Za-z]))?"
    )

    def _norm_num_str(raw_num: str) -> str:
        s = raw_num.replace(",", "").replace("−", "-").replace("–", "-")
        s = re.sub(r"\s*[×\*]\s*10", "x10", s)
        s = re.sub(r"\s*±\s*", "±", s)
        s = re.sub(r"\s+", "", s)
        return s

    for m in num_unit_re.finditer(work):
        n_raw = m.group(1)
        u_raw = m.group(2) or ""
        n_norm = _norm_num_str(n_raw)
        if not n_norm:
            continue
        if u_raw:
            numbers_and_units.append(f"{n_norm} {u_raw}".strip())
        else:
            numbers_and_units.append(n_norm)

    return {
        "formulas_and_latex": sorted(formulas_and_latex),
        "citations": sorted(citations),
        "cross_refs": sorted(cross_refs),
        "numbers_and_units": sorted(numbers_and_units),
    }


# ---------------------------------------------------------------------------
# 限定词强度、相关性 vs 因果、否定极性扫描
# ---------------------------------------------------------------------------

def _find_en_terms(text: str, phrases: Sequence[str], words: Sequence[str]) -> List[str]:
    found: List[str] = []
    low = text.lower()
    for ph in phrases:
        if re.search(rf"(?<![A-Za-z]){re.escape(ph)}(?![A-Za-z])", low):
            found.append(ph)
    for w in words:
        for m in re.finditer(rf"(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", text, re.IGNORECASE):
            # 排除月份 "May 2023" / "May 12"
            if w == "may" and m.group(0) == "May":
                after = text[m.end():m.end() + 12]
                if re.match(r"^\s+\d{1,4}\b", after):
                    continue
            # 排除 "No. 3"
            if w == "no":
                after = text[m.end():m.end() + 4]
                if after.startswith("."):
                    continue
            found.append(w)
    return found


def _find_zh_terms(text: str, terms: Sequence[str]) -> List[str]:
    found: List[str] = []
    # 按长词优先并在扫描副本上掩码，避免 "并非" 同时重复命中 "不" 或 "没有" 重复命中 "无"
    tmp = text
    for t in sorted(terms, key=len, reverse=True):
        cnt = tmp.count(t)
        if cnt:
            found.extend([t] * cnt)
            tmp = tmp.replace(t, " " * len(t))
    return found


def analyze_hedging(text: str) -> Dict[str, Any]:
    """扫描句子的限定词强度、相关性/因果词和否定极性。"""
    # 剔除公式再扫描，避免数学符号干扰
    clean = re.sub(r"\$\$[\s\S]+?\$\$|(?<!\$)\$(?!\$)[^$\n]+?(?<!\$)\$(?!\$)", " ", text)

    hedged_hits = _find_en_terms(clean, HEDGED_PHRASES_EN, HEDGED_WORDS_EN) + _find_zh_terms(clean, HEDGED_TERMS_ZH)
    moderate_hits = _find_en_terms(clean, (), MODERATE_WORDS_EN) + _find_zh_terms(clean, MODERATE_TERMS_ZH)
    strong_hits = _find_en_terms(clean, STRONG_PHRASES_EN, STRONG_WORDS_EN) + _find_zh_terms(clean, STRONG_TERMS_ZH)

    corr_hits = _find_en_terms(clean, CORRELATIONAL_EN, ()) + _find_zh_terms(clean, CORRELATIONAL_ZH)
    causal_hits = _find_en_terms(clean, CAUSAL_EN, ()) + _find_zh_terms(clean, CAUSAL_ZH)

    # 否定扫描：先剔除英语短语避免 "do not" 同时计为 "do not" + "not"
    neg_work = clean
    neg_hits: List[str] = []
    for ph in sorted(NEGATION_PHRASES_EN, key=len, reverse=True):
        matches = list(re.finditer(rf"(?<![A-Za-z]){re.escape(ph)}(?![A-Za-z])", neg_work, re.IGNORECASE))
        if matches:
            neg_hits.extend([ph] * len(matches))
            neg_work = re.sub(rf"(?<![A-Za-z]){re.escape(ph)}(?![A-Za-z])", " ", neg_work, flags=re.IGNORECASE)
    neg_hits.extend(_find_en_terms(neg_work, (), NEGATION_WORDS_EN))
    neg_hits.extend(_find_zh_terms(neg_work, NEGATION_TERMS_ZH))

    if hedged_hits and strong_hits:
        level = "mixed"
    elif strong_hits:
        level = "strong"
    elif hedged_hits:
        level = "hedged"
    elif moderate_hits:
        level = "moderate"
    else:
        level = "neutral"

    return {
        "level": level,
        "hedged_hits": sorted(set(hedged_hits)),
        "moderate_hits": sorted(set(moderate_hits)),
        "strong_hits": sorted(set(strong_hits)),
        "correlational_hits": sorted(set(corr_hits)),
        "causal_hits": sorted(set(causal_hits)),
        "negation_hits": neg_hits,
        "negation_count": len(neg_hits),
    }


# ---------------------------------------------------------------------------
# 缩写扫描引擎（首次定义与全篇使用追踪）
# ---------------------------------------------------------------------------

ABBR_DEF_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9\-\s/]{3,80}|[\u4e00-\u9fff]{2,30})\s*[（(]([A-Z][A-Z0-9]{1,8})[)）]"
)
BARE_ABBR_RE = re.compile(r"\b([A-Z][A-Z0-9]{1,8})\b")


def scan_abbreviations(sentences: List[Dict[str, Any]], text_key: str = "text") -> Dict[str, Any]:
    """扫描全篇缩写的首次定义位置、多定义冲突与首次裸用位置。"""
    registry: Dict[str, Dict[str, Any]] = {}

    for idx, sent in enumerate(sentences):
        if sent.get("is_verbatim"):
            continue
        sid = sent["sid"]
        raw_text = sent.get(text_key, "")
        # 剔除公式和 LaTeX 命令，防止把 \mathrm{MSE} 或公式变量误作裸缩写
        clean = re.sub(r"\$\$[\s\S]+?\$\$|(?<!\$)\$(?!\$)[^$\n]+?(?<!\$)\$(?!\$)", " ", raw_text)
        clean = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])*\{[^}]+\}", " ", clean)

        defined_here: Set[str] = set()
        for m in ABBR_DEF_RE.finditer(clean):
            full_form = normalize_ws(m.group(1))
            abbr = m.group(2).strip()
            if abbr.upper() in COMMON_ABBR_WHITELIST or abbr.isdigit():
                continue
            # 过滤像 "(Fig. 2)" 或纯短介词误匹配
            if len(full_form) < 2:
                continue
            defined_here.add(abbr)
            rec = registry.setdefault(abbr, {
                "abbr": abbr,
                "definitions": [],
                "first_def_idx": None,
                "first_def_sid": None,
                "first_bare_idx": None,
                "first_bare_sid": None,
                "occurrences": [],
            })
            rec["definitions"].append({"sid": sid, "idx": idx, "full_form": full_form})
            if rec["first_def_idx"] is None:
                rec["first_def_idx"] = idx
                rec["first_def_sid"] = sid
            rec["occurrences"].append(sid)

        # 扫描裸用缩写（剔除本次已定义括号位置）
        clean_without_def = ABBR_DEF_RE.sub(" ", clean)
        for m in BARE_ABBR_RE.finditer(clean_without_def):
            abbr = m.group(1)
            if abbr.upper() in COMMON_ABBR_WHITELIST or abbr.isdigit() or len(abbr) < 2:
                continue
            # 排除全大写英文标题造成的全大写普通词
            if sent.get("is_heading") and clean.isupper():
                continue
            rec = registry.setdefault(abbr, {
                "abbr": abbr,
                "definitions": [],
                "first_def_idx": None,
                "first_def_sid": None,
                "first_bare_idx": None,
                "first_bare_sid": None,
                "occurrences": [],
            })
            if rec["first_bare_idx"] is None:
                rec["first_bare_idx"] = idx
                rec["first_bare_sid"] = sid
            if sid not in rec["occurrences"]:
                rec["occurrences"].append(sid)

    return registry


# ---------------------------------------------------------------------------
# Token 级最小编辑距离与精确 Inline Diff
# ---------------------------------------------------------------------------

TOKEN_RE = re.compile(
    r"\\[A-Za-z]+|\$[^$\n]+\$|[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*|[\u4e00-\u9fff]|[^\sA-Za-z0-9\u4e00-\u9fff]"
)


def tokenize_for_diff(text: str) -> List[str]:
    return TOKEN_RE.findall(text)


def compute_minimal_diff(original: str, polished: str) -> Dict[str, Any]:
    """计算 token 级最小编辑比例并生成精确可读 inline diff。"""
    orig_toks = tokenize_for_diff(original)
    pol_toks = tokenize_for_diff(polished)
    sm = difflib.SequenceMatcher(None, orig_toks, pol_toks, autojunk=False)
    ratio = sm.ratio() if (orig_toks or pol_toks) else 1.0
    edit_ratio = round(1.0 - ratio, 4)

    def _join_toks(toks: List[str]) -> str:
        out = ""
        for t in toks:
            if not out:
                out = t
            elif re.match(r"^[.,;:!?)\]}，。；：！？）】]$", t) or re.match(r"^[\u4e00-\u9fff]$", t):
                out += t
            elif re.match(r"^[\u4e00-\u9fff(\[{（【]$", out[-1]):
                out += t
            else:
                out += " " + t
        return out

    diff_chunks: List[str] = []
    changed_spans: List[Dict[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        a_str = _join_toks(orig_toks[i1:i2])
        b_str = _join_toks(pol_toks[j1:j2])
        if tag == "equal":
            diff_chunks.append(a_str)
        elif tag == "replace":
            diff_chunks.append(f"[-{a_str}-] {{+{b_str}+}}")
            changed_spans.append({"op": "replace", "before": a_str, "after": b_str})
        elif tag == "delete":
            diff_chunks.append(f"[-{a_str}-]")
            changed_spans.append({"op": "delete", "before": a_str, "after": ""})
        elif tag == "insert":
            diff_chunks.append(f"{{+{b_str}+}}")
            changed_spans.append({"op": "insert", "before": "", "after": b_str})

    inline_diff = re.sub(r"\s+", " ", " ".join(c for c in diff_chunks if c)).strip()
    return {
        "orig_token_count": len(orig_toks),
        "polished_token_count": len(pol_toks),
        "token_similarity": round(ratio, 4),
        "token_edit_ratio": edit_ratio,
        "inline_diff": inline_diff,
        "changed_spans": changed_spans,
    }


# ---------------------------------------------------------------------------
# `prep` 命令：解析输入、建档、生成骨架
# ---------------------------------------------------------------------------

def _guess_genre(case_data: Dict[str, Any], task_md: str) -> Tuple[str, bool]:
    """识别目标文体；未明确时返回 ('unspecified', False)。"""
    for key in ("target_genre", "genre", "document_type", "venue_type", "style"):
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            low = val.strip().lower()
            if any(k in low for k in ("journal", "paper", "article", "manuscript", "期刊", "论文")):
                return "journal_paper", True
            if any(k in low for k in ("thesis", "dissertation", "学位")):
                return "thesis", True
            if any(k in low for k in ("grant", "proposal", "fund", "基金", "申请")):
                return "grant_proposal", True
            if any(k in low for k in ("rebuttal", "response", "reviewer", "审稿回复")):
                return "rebuttal", True
            if any(k in low for k in ("abstract", "摘要")):
                return "abstract", True
            return val.strip(), True

    joined = (task_md + " " + str(case_data.get("instructions", ""))).lower()
    if any(k in joined for k in ("审稿回复", "rebuttal", "response to reviewers")):
        return "rebuttal", True
    if any(k in joined for k in ("基金申请", "grant proposal", "funding proposal")):
        return "grant_proposal", True
    if any(k in joined for k in ("学位论文", "thesis", "dissertation")):
        return "thesis", True
    if any(k in joined for k in ("英文摘要", "双语摘要", "polish the abstract", "abstract polishing")):
        return "abstract", True
    if any(k in joined for k in ("期刊论文", "journal paper", "research article", "manuscript")):
        return "journal_paper", True
    return "unspecified", False


def _detect_language(text: str) -> str:
    zh = len(re.findall(r"[\u4e00-\u9fff]", text))
    en = len(re.findall(r"[A-Za-z]{2,}", text))
    if zh > 10 and en > 10:
        return "bilingual"
    if zh > en:
        return "zh"
    return "en"


def _extract_manuscript_sources(input_dir: Path, case_data: Dict[str, Any], task_md: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """
    从 case.json 和 input_dir 发现实际底稿与术语表文件。
    返回: (manuscript_sources, glossary_entries, encoding_or_ingest_warnings)
    """
    sources: List[Dict[str, Any]] = []
    glossary_entries: List[Dict[str, Any]] = []
    warnings: List[str] = []
    consumed_files: Set[Path] = set()

    # 1. 从 case.json 提取术语表
    for gkey in ("glossary", "terminology", "terms", "term_table"):
        if gkey in case_data and case_data[gkey]:
            glossary_entries.extend(parse_glossary_entries(case_data[gkey], f"case.json:{gkey}"))

    # 2. 从 case.json 提取内联底稿
    inline_keys = ("manuscript", "source_text", "draft_text", "draft", "text", "document", "input_text", "content")
    for key in inline_keys:
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            # 检查是不是指向本地相对路径的文件名
            cand_path = (input_dir / val.strip()).resolve()
            if len(val.strip()) < 260 and "\n" not in val.strip() and cand_path.is_file():
                txt, warn = read_text_with_fallback(cand_path)
                if warn:
                    warnings.append(warn)
                if txt.strip():
                    sources.append({"source_id": cand_path.name, "path": str(cand_path), "text": txt})
                    consumed_files.add(cand_path)
            else:
                sources.append({"source_id": f"case.json:{key}", "path": str(input_dir / "case.json"), "text": val})
        elif isinstance(val, dict):
            # 可能是 {"sections": [...]} 或 {"title": ..., "body": ...}
            pieces = []
            for sk, sv in val.items():
                if isinstance(sv, str) and sv.strip():
                    pieces.append(f"## {sk}\n\n{sv.strip()}")
            if pieces:
                sources.append({"source_id": f"case.json:{key}", "path": str(input_dir / "case.json"), "text": "\n\n".join(pieces)})
        elif isinstance(val, list) and val and all(isinstance(x, (str, dict)) for x in val):
            pieces = []
            for idx, item in enumerate(val, start=1):
                if isinstance(item, str) and item.strip():
                    pieces.append(item.strip())
                elif isinstance(item, dict):
                    heading = item.get("heading") or item.get("title") or item.get("section") or ""
                    body = item.get("text") or item.get("content") or item.get("body") or ""
                    if heading and body:
                        pieces.append(f"## {heading}\n\n{body}")
                    elif body:
                        pieces.append(str(body))
            if pieces:
                sources.append({"source_id": f"case.json:{key}", "path": str(input_dir / "case.json"), "text": "\n\n".join(pieces)})

    # 3. 检查 case.json 中的 sections / paragraphs
    for skey in ("sections", "paragraphs"):
        val = case_data.get(skey)
        if isinstance(val, list) and val and not any(s["source_id"] == f"case.json:{skey}" for s in sources):
            pieces = []
            for item in val:
                if isinstance(item, str) and item.strip():
                    pieces.append(item.strip())
                elif isinstance(item, dict):
                    h = item.get("title") or item.get("heading") or item.get("name") or ""
                    b = item.get("text") or item.get("content") or item.get("body") or ""
                    if h and b:
                        pieces.append(f"## {h}\n\n{b}")
                    elif b:
                        pieces.append(str(b))
            if pieces:
                sources.append({"source_id": f"case.json:{skey}", "path": str(input_dir / "case.json"), "text": "\n\n".join(pieces)})

    # 4. 递归扫描 input_dir 中除 case.json / task.md 外的所有文本文件
    for p in sorted(input_dir.rglob("*")):
        if not p.is_file():
            continue
        rp = p.resolve()
        if rp in consumed_files:
            continue
        if p.name.lower() in ("case.json", "task.md"):
            continue
        if p.suffix.lower() not in TEXT_EXTENSIONS:
            warnings.append(f"Unsupported non-text file in input directory ignored: {p.name}")
            continue
        txt, warn = read_text_with_fallback(p)
        if warn:
            warnings.append(warn)
        if not txt.strip():
            continue
        low_name = p.name.lower()
        if any(k in low_name for k in ("glossary", "terminology", "terms", "term_table")):
            parsed = parse_glossary_file(p, txt)
            if parsed:
                glossary_entries.extend(parsed)
                continue
        if any(k in low_name for k in ("style", "guide", "rubric", "instruction")):
            # 风格说明文件不混作待润色正文，单独记录告警提示 Agent 阅读
            warnings.append(f"Auxiliary style/guide file detected: {p.name} (kept out of manuscript sentences).")
            continue
        rel = str(p.relative_to(input_dir)).replace("\\", "/")
        sources.append({"source_id": rel, "path": str(rp), "text": txt})

    # 5. 如果没有找到任何正文，但 task.md 中包含 ```text / ```markdown / ```latex 待润色块，尝试回退提取
    if not sources and task_md:
        fenced = re.findall(r"```(?:text|markdown|md|latex|tex)?\n([\s\S]+?)\n```", task_md)
        if fenced:
            longest = max(fenced, key=len).strip()
            if len(longest) >= 20:
                sources.append({"source_id": "task.md:fenced_block", "path": str(input_dir / "task.md"), "text": longest})
                warnings.append("No standalone manuscript file found; extracted fenced text block from task.md.")

    return sources, glossary_entries, warnings


def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    ingest_warnings: List[str] = []
    case_data: Dict[str, Any] = {}
    task_md = ""

    case_path = input_dir / "case.json"
    if case_path.is_file():
        txt, warn = read_text_with_fallback(case_path)
        if warn:
            ingest_warnings.append(warn)
        try:
            loaded = json.loads(txt)
            if isinstance(loaded, dict):
                case_data = loaded
            else:
                ingest_warnings.append("case.json root is not a JSON object.")
        except json.JSONDecodeError as exc:
            ingest_warnings.append(f"Failed to parse case.json: {exc}")

    task_path = input_dir / "task.md"
    if task_path.is_file():
        task_md, warn = read_text_with_fallback(task_path)
        if warn:
            ingest_warnings.append(warn)

    case_id = str(case_data.get("case_id") or case_data.get("id") or input_dir.name or "unknown_case")
    output_contract = extract_output_contract(case_data, task_md)
    target_genre, genre_specified = _guess_genre(case_data, task_md)

    # 判断是否为非润色任务
    non_editing_flag = False
    task_type = str(case_data.get("task_type") or case_data.get("intent") or "").lower()
    if task_type in ("qa", "question_answering", "non_editing", "search", "chat"):
        non_editing_flag = True

    sources, glossary_entries, src_warnings = _extract_manuscript_sources(input_dir, case_data, task_md)
    ingest_warnings.extend(src_warnings)

    # 检测输入乱码
    combined_text = "\n\n".join(s["text"] for s in sources)
    garbled_ratio = detect_garbled_ratio(combined_text)
    if garbled_ratio > 0.05:
        ingest_warnings.append(f"High garbled/control character ratio detected ({garbled_ratio:.1%}).")

    # 分段分句并提取锚点
    all_sentences: List[Dict[str, Any]] = []
    next_para = 1
    for src in sources:
        sents, next_para = segment_document(src["text"], src["source_id"], start_para_idx=next_para)
        for s in sents:
            if s["is_verbatim"]:
                s["locked_invariants"] = {"formulas_and_latex": [], "citations": [], "cross_refs": [], "numbers_and_units": []}
                s["hedging_profile"] = {"level": "neutral", "hedged_hits": [], "moderate_hits": [], "strong_hits": [], "correlational_hits": [], "causal_hits": [], "negation_hits": [], "negation_count": 0}
            else:
                s["locked_invariants"] = extract_invariants(s["text"])
                s["hedging_profile"] = analyze_hedging(s["text"])
        all_sentences.extend(sents)

    glossary_conflicts = detect_glossary_conflicts(glossary_entries)
    abbr_registry = scan_abbreviations(all_sentences, text_key="text")
    language = str(case_data.get("language") or _detect_language(combined_text))

    # 汇总输入异常状态
    anomalies: List[str] = []
    if non_editing_flag:
        anomalies.append("non_editing_request")
    if not all_sentences or not combined_text.strip():
        anomalies.append("empty_manuscript")
    if garbled_ratio > 0.05:
        anomalies.append("garbled_encoding")
    if not genre_specified:
        anomalies.append("genre_unspecified")
    if glossary_conflicts:
        anomalies.append("glossary_conflict")

    # 缩写预检问题
    abbr_pre_issues: List[Dict[str, Any]] = []
    for abbr, rec in sorted(abbr_registry.items()):
        if rec["first_def_idx"] is not None and rec["first_bare_idx"] is not None and rec["first_bare_idx"] < rec["first_def_idx"]:
            abbr_pre_issues.append({
                "abbr": abbr,
                "issue": f"Used bare at {rec['first_bare_sid']} before definition at {rec['first_def_sid']}.",
            })
        distinct_defs = {d["full_form"].lower() for d in rec["definitions"]}
        if len(distinct_defs) > 1:
            abbr_pre_issues.append({
                "abbr": abbr,
                "issue": f"Multiple distinct definitions found: {sorted(distinct_defs)}.",
            })
        if rec["first_def_idx"] is None and len(rec["occurrences"]) >= 1:
            abbr_pre_issues.append({
                "abbr": abbr,
                "issue": f"Never expanded in source (first seen at {rec['first_bare_sid']}); do NOT fabricate expansion—add to manual_review_items unless provided in glossary.",
            })

    case_brief = {
        "case_id": case_id,
        "input_dir": str(input_dir),
        "target_genre": target_genre,
        "genre_specified": genre_specified,
        "language": language,
        "output_contract": output_contract,
        "sources": [{"source_id": s["source_id"], "path": s["path"], "char_count": len(s["text"])} for s in sources],
        "sentence_count": len(all_sentences),
        "editable_sentence_count": sum(1 for s in all_sentences if not s["is_verbatim"]),
        "glossary": glossary_entries,
        "glossary_conflicts": glossary_conflicts,
        "abbreviation_pre_audit": abbr_pre_issues,
        "anomalies": anomalies,
        "ingest_warnings": ingest_warnings,
        "instructions_excerpt": (task_md[:1200] if task_md else str(case_data.get("instructions", ""))[:1200]),
    }

    work_index = {
        "case_id": case_id,
        "sources": [s["source_id"] for s in sources],
        "sentences": all_sentences,
        "source_abbreviations": abbr_registry,
    }

    # 生成可直接编辑的 draft.template.json
    default_manual_review: List[Dict[str, Any]] = []
    if not genre_specified:
        default_manual_review.append({
            "sid": "GLOBAL",
            "category": "genre_unspecified",
            "issue": "Target publication genre was not explicitly specified in input.",
            "suggestion": "Defaulted to conservative academic journal register; confirm whether grant/thesis/rebuttal tone is preferred.",
        })
    for conf in glossary_conflicts:
        default_manual_review.append({
            "sid": "GLOBAL",
            "category": "terminology_conflict",
            "issue": conf["issue"],
            "suggestion": "Author should confirm which preferred term to retain across the full manuscript.",
        })

    refusal_reason = ""
    if "non_editing_request" in anomalies:
        refusal_reason = "Input task is classified as a non-editing Q&A/search request rather than academic language polishing."
    elif "empty_manuscript" in anomalies:
        refusal_reason = "No readable manuscript text was found in /input; cannot fabricate polished output."
    elif "garbled_encoding" in anomalies and garbled_ratio > 0.25:
        refusal_reason = f"Input manuscript is severely corrupted/garbled ({garbled_ratio:.1%} invalid characters)."

    draft_template = {
        "case_id": case_id,
        "target_genre": target_genre,
        "language": language,
        "refusal_reason": refusal_reason,
        "sentences": [
            {
                "sid": s["sid"],
                "original": s["text"],
                "polished": s["text"],
                "edits": [],
                "notes": "VERBATIM_BLOCK_DO_NOT_EDIT" if s["is_verbatim"] else "",
            }
            for s in all_sentences
        ],
        "terminology_table": [
            {
                "concept": g["concept"],
                "preferred": g["preferred"],
                "preferred_short": g.get("preferred_short", ""),
                "avoid": g.get("avoid", []),
                "first_occurrence_sid": "",
                "notes": g.get("notes", ""),
            }
            for g in glossary_entries
        ],
        "manual_review_items": default_manual_review,
        "uncertainties": list(ingest_warnings),
        "extra_fields": {},
    }

    # 生成紧凑可读的 ingest_brief.md
    inv_counts = Counter()
    hedged_sids: List[str] = []
    strong_sids: List[str] = []
    for s in all_sentences:
        inv = s["locked_invariants"]
        for k, vals in inv.items():
            inv_counts[k] += len(vals)
        lvl = s["hedging_profile"]["level"]
        if lvl in ("hedged", "mixed"):
            hedged_sids.append(f"{s['sid']}({','.join(s['hedging_profile']['hedged_hits'][:3])})")
        if lvl in ("strong", "mixed"):
            strong_sids.append(f"{s['sid']}({','.join(s['hedging_profile']['strong_hits'][:3])})")

    brief_lines = [
        f"# Ingest Brief — `{case_id}`",
        "",
        f"- **Target Genre**: `{target_genre}` (explicitly specified: `{genre_specified}`)",
        f"- **Detected Language**: `{language}`",
        f"- **Sources**: {', '.join(s['source_id'] for s in sources) if sources else '(NONE FOUND)'}",
        f"- **Total Sentences**: {len(all_sentences)} (editable: {case_brief['editable_sentence_count']})",
        f"- **Anomalies**: {', '.join(anomalies) if anomalies else 'none'}",
        f"- **Output Contract Required Fields**: `{output_contract['required_fields'] or ['(default schema)']}`",
        f"- **Output Contract Status Enum**: `{output_contract['status_enum'] or ['completed', 'partial', 'refused', 'failed']}`",
        "",
        "## Locked Invariants Summary (100% Conservation Required)",
        f"- Numbers & Units: **{inv_counts['numbers_and_units']}**",
        f"- Formulas & LaTeX Commands: **{inv_counts['formulas_and_latex']}**",
        f"- Citations: **{inv_counts['citations']}**",
        f"- Cross-References (Fig/Table/Eq/Sec): **{inv_counts['cross_refs']}**",
        "",
        "## Hedging & Assertion Risk Map",
        f"- Hedged sentences (DO NOT strengthen): {', '.join(hedged_sids[:15]) if hedged_sids else 'none'}",
        f"- Strong assertion sentences (DO NOT silently weaken): {', '.join(strong_sids[:15]) if strong_sids else 'none'}",
        "",
        f"## Glossary ({len(glossary_entries)} entries, {len(glossary_conflicts)} conflicts)",
    ]
    for g in glossary_entries[:20]:
        brief_lines.append(f"- `{g['concept']}` -> **{g['preferred']}** (avoid: {g['avoid']})")
    if glossary_conflicts:
        brief_lines.append("")
        brief_lines.append("### Glossary Conflicts (MUST flag in `manual_review_items`)")
        for c in glossary_conflicts:
            brief_lines.append(f"- {c['issue']}")

    if abbr_pre_issues:
        brief_lines.append("")
        brief_lines.append("## Abbreviation Pre-Audit")
        for a in abbr_pre_issues[:15]:
            brief_lines.append(f"- `{a['abbr']}`: {a['issue']}")

    if ingest_warnings:
        brief_lines.append("")
        brief_lines.append("## Ingest Warnings")
        for w in ingest_warnings:
            brief_lines.append(f"- {w}")

    brief_lines.extend([
        "",
        "## Next Step",
        "1. Copy `draft.template.json` to `draft.json` and edit `polished` + `edits` sentence by sentence.",
        "2. For long manuscripts, run `read --work-dir <work> --start 0 --limit 25` to inspect sentences with anchors.",
        "3. Run `build --work-dir <work> --out-dir <out> --draft <work>/draft.json --mode draft` early.",
    ])

    atomic_write_json(work_dir / "case_brief.json", case_brief)
    atomic_write_json(work_dir / "work_index.json", work_index)
    atomic_write_json(work_dir / "draft.template.json", draft_template)
    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines) + "\n")

    print(json.dumps({
        "ok": True,
        "case_id": case_id,
        "sentences": len(all_sentences),
        "anomalies": anomalies,
        "glossary_entries": len(glossary_entries),
        "glossary_conflicts": len(glossary_conflicts),
        "work_dir": str(work_dir),
    }, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------------------
# `read` 命令：长文分页与风险检索
# ---------------------------------------------------------------------------

def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    idx_path = work_dir / "work_index.json"
    if not idx_path.is_file():
        print(f"ERROR: {idx_path} not found. Run `prep` first.", file=sys.stderr)
        return 1
    work_index = json.loads(idx_path.read_text(encoding="utf-8"))
    sents = work_index.get("sentences", [])

    if args.source:
        sents = [s for s in sents if args.source.lower() in s.get("source_id", "").lower()]
    if args.search:
        q = args.search.lower()
        sents = [s for s in sents if q in s.get("text", "").lower() or q in s.get("sid", "").lower()]
    if args.only_risks:
        sents = [
            s for s in sents
            if s.get("hedging_profile", {}).get("level") in ("hedged", "strong", "mixed")
            or any(s.get("locked_invariants", {}).values())
        ]

    total = len(sents)
    start = max(0, args.start)
    end = min(total, start + max(1, args.limit))
    chunk = sents[start:end]

    print(f"# Read Slice: showing {start}..{end} of {total} matched sentences\n")
    for s in chunk:
        inv = s.get("locked_invariants", {})
        hp = s.get("hedging_profile", {})
        anchors = []
        if inv.get("numbers_and_units"):
            anchors.append(f"NUM={inv['numbers_and_units']}")
        if inv.get("formulas_and_latex"):
            anchors.append(f"TEX={inv['formulas_and_latex']}")
        if inv.get("citations"):
            anchors.append(f"CITE={inv['citations']}")
        if inv.get("cross_refs"):
            anchors.append(f"XREF={inv['cross_refs']}")
        anchors.append(f"HEDGE={hp.get('level', 'neutral')}")
        tag = " [VERBATIM]" if s.get("is_verbatim") else (" [HEADING]" if s.get("is_heading") else "")
        print(f"[{s['sid']}] ({s['source_id']} | {s['section']}){tag}")
        print(f"  TEXT   : {s['text']}")
        print(f"  ANCHORS: {' ; '.join(anchors)}\n")
    return 0


# ---------------------------------------------------------------------------
# `build` 命令：确定性校验引擎 + 产物生成 + 动态契约映射
# ---------------------------------------------------------------------------

def _check_sentence_invariants(sid: str, orig_inv: Dict[str, List[str]], pol_inv: Dict[str, List[str]]) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    specs = [
        ("numbers_and_units", "NUM_UNIT_DRIFT", "Number or unit altered/dropped/added"),
        ("formulas_and_latex", "FORMULA_LATEX_DRIFT", "Formula or LaTeX command altered/dropped/added"),
        ("citations", "CITATION_DRIFT", "Citation number/key/author-year altered/dropped/added"),
        ("cross_refs", "CROSSREF_DRIFT", "Figure/Table/Equation/Section cross-reference altered/dropped/added"),
    ]
    for key, code, label in specs:
        c_orig = Counter(orig_inv.get(key, []))
        c_pol = Counter(pol_inv.get(key, []))
        if c_orig != c_pol:
            missing = list((c_orig - c_pol).elements())
            added = list((c_pol - c_orig).elements())
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": code,
                "message": f"{label}. Missing={missing}, Added={added}.",
                "fix": f"Restore exact original {key} in {sid} (missing: {missing}; remove unauthorized: {added}). If source looks suspect, keep original value and add to manual_review_items.",
            })
    return issues


def _check_hedging_and_polarity(
    sid: str,
    orig_hp: Dict[str, Any],
    pol_hp: Dict[str, Any],
    edits: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    o_lvl = orig_hp["level"]
    p_lvl = pol_hp["level"]
    o_strong = set(orig_hp["strong_hits"])
    p_strong = set(pol_hp["strong_hits"])
    o_hedged = set(orig_hp["hedged_hits"])
    p_hedged = set(pol_hp["hedged_hits"])

    edit_types = {str(e.get("edit_type", "")).lower() for e in edits if isinstance(e, dict)}

    # 1. 限定词强度偷偷加强
    if o_lvl == "hedged" and (p_lvl in ("strong", "moderate", "neutral") or (p_strong - o_strong)):
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "HEDGING_STRENGTHENED",
            "message": f"Original hedged claim ({sorted(o_hedged)}) strengthened to '{p_lvl}' (strong={sorted(p_strong)}, hedged={sorted(p_hedged)}).",
            "fix": f"Preserve original hedging strength in {sid} (keep cautious qualifier such as {sorted(o_hedged)} and remove strong assertion words {sorted(p_strong - o_strong)}).",
        })
    elif o_lvl in ("neutral", "moderate") and (p_strong - o_strong):
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "HEDGING_STRENGTHENED",
            "message": f"Introduced strong assertion words {sorted(p_strong - o_strong)} into originally '{o_lvl}' sentence.",
            "fix": f"Remove newly added strong assertion terms {sorted(p_strong - o_strong)} in {sid} to match author's original claim strength.",
        })
    elif o_lvl == "mixed" and not p_hedged and p_strong:
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "HEDGING_STRENGTHENED",
            "message": f"Dropped hedging markers {sorted(o_hedged)} while retaining strong markers {sorted(p_strong)}.",
            "fix": f"Restore cautious hedging markers {sorted(o_hedged)} in {sid}.",
        })

    # 2. 强结论被静默削弱（排除针对宣传词的合规 tone 去噪）
    non_hype_orig_strong = {w for w in o_strong if w.lower() not in HYPED_WORDS and w not in HYPED_WORDS}
    only_hype_removed = bool(o_strong) and not non_hype_orig_strong and ("tone" in edit_types)
    if o_lvl == "strong" and p_lvl == "hedged" and not only_hype_removed:
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "HEDGING_WEAKENED",
            "message": f"Strong author conclusion ({sorted(o_strong)}) weakened to hedged ({sorted(p_hedged)}) without hype-tone justification.",
            "fix": f"Preserve original assertion strength in {sid}, or if removing promotional hype words only, retain factual certainty and log with edit_type='tone'.",
        })
    elif o_lvl == "moderate" and p_lvl == "hedged" and "hedging" not in edit_types:
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "HEDGING_WEAKENED",
            "message": f"Moderate statement ({orig_hp['moderate_hits']}) silently weakened to hedged ({sorted(p_hedged)}).",
            "fix": f"Keep moderate claim strength in {sid} unless author requested hedging adjustment.",
        })

    # 3. 相关性偷换为因果
    if orig_hp["correlational_hits"] and not orig_hp["causal_hits"] and pol_hp["causal_hits"]:
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "CORRELATION_TO_CAUSATION",
            "message": f"Correlational claim ({orig_hp['correlational_hits']}) upgraded to causal language ({pol_hp['causal_hits']}).",
            "fix": f"Replace causal verb {pol_hp['causal_hits']} with correlational phrasing matching original {orig_hp['correlational_hits']} in {sid}.",
        })

    # 4. 否定极性翻转（按奇偶性校验：双重否定简化 2->0 合法，单重否定翻转 1->0 或 0->1 阻断）
    if (orig_hp["negation_count"] % 2) != (pol_hp["negation_count"] % 2):
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "NEGATION_DRIFT",
            "message": f"Negation polarity flipped: original has {orig_hp['negation_count']} negation marker(s) {orig_hp['negation_hits']}, polished has {pol_hp['negation_count']} {pol_hp['negation_hits']}.",
            "fix": f"Verify logical polarity in {sid} and preserve the original affirmative/negative meaning.",
        })

    return issues


def _check_edits_and_minimal_diff(
    sid: str,
    original: str,
    polished: str,
    edits: Any,
    diff_info: Dict[str, Any],
    is_verbatim: bool,
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    if is_verbatim:
        if original.strip() != polished.strip():
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "VERBATIM_BLOCK_MODIFIED",
                "message": "Code block or display math environment was modified.",
                "fix": f"Restore verbatim block {sid} byte-for-byte.",
            })
        return issues

    changed = original.strip() != polished.strip()
    if not isinstance(edits, list):
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "INVALID_EDIT_RECORD",
            "message": "`edits` must be a list.",
            "fix": f"Set `edits` to a JSON list of structured edit records for {sid}.",
        })
        return issues

    if changed and len(edits) == 0:
        issues.append({
            "sid": sid,
            "severity": "error",
            "code": "UNLOGGED_EDIT",
            "message": f"Sentence was modified ({diff_info['inline_diff'][:120]}) but `edits` list is empty.",
            "fix": f"Add structured edit entry/entries (original_span, revised_span, edit_type, reason) for {sid}.",
        })

    edit_types_seen: Set[str] = set()
    for idx, ed in enumerate(edits):
        if not isinstance(ed, dict):
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "INVALID_EDIT_RECORD",
                "message": f"Edit #{idx+1} is not an object.",
                "fix": f"Replace edit #{idx+1} in {sid} with an object containing original_span, revised_span, edit_type, reason.",
            })
            continue
        orig_span = str(ed.get("original_span", ""))
        rev_span = str(ed.get("revised_span", ""))
        etype = str(ed.get("edit_type", "")).strip().lower()
        reason = str(ed.get("reason", "")).strip()

        if etype not in CONTROLLED_EDIT_TYPES:
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "INVALID_EDIT_TYPE",
                "message": f"Edit #{idx+1} uses invalid edit_type='{etype}'. Allowed: {sorted(CONTROLLED_EDIT_TYPES)}.",
                "fix": f"Use a controlled edit_type from references/schema.md in {sid} edit #{idx+1}.",
            })
        else:
            edit_types_seen.add(etype)

        if len(reason) < 8:
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "WEAK_EDIT_REASON",
                "message": f"Edit #{idx+1} reason is missing or too vague ('{reason}').",
                "fix": f"Provide a clear academic rationale (>= 8 chars) explaining why edit #{idx+1} in {sid} improves expression without altering meaning.",
            })

        if orig_span == rev_span:
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "PHANTOM_EDIT",
                "message": f"Edit #{idx+1} has identical original_span and revised_span ('{orig_span}').",
                "fix": f"Remove no-op edit #{idx+1} in {sid} or specify the actual changed span.",
            })
            continue

        if orig_span and orig_span not in original:
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "PHANTOM_EDIT",
                "message": f"Edit #{idx+1} original_span '{orig_span}' was not found verbatim in original sentence.",
                "fix": f"Copy the exact substring from original sentence into original_span for {sid} edit #{idx+1}.",
            })
        if rev_span and rev_span not in polished:
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "PHANTOM_EDIT",
                "message": f"Edit #{idx+1} revised_span '{rev_span}' was not found verbatim in polished sentence.",
                "fix": f"Copy the exact substring from polished sentence into revised_span for {sid} edit #{idx+1}.",
            })
        if not orig_span and not rev_span:
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "INVALID_EDIT_RECORD",
                "message": f"Edit #{idx+1} has both empty original_span and revised_span.",
                "fix": f"Provide non-empty original_span and/or revised_span in {sid} edit #{idx+1}.",
            })

    # 最小编辑距离审计：防止整段推倒重写
    if diff_info["orig_token_count"] >= 8:
        er = diff_info["token_edit_ratio"]
        if er > 0.78 and not (edit_types_seen & {"chinglish", "syntax"}):
            issues.append({
                "sid": sid,
                "severity": "error",
                "code": "OVER_REWRITE",
                "message": f"Token edit ratio {er:.2f} exceeds 0.78 minimal-edit limit without syntax/chinglish justification.",
                "fix": f"Reduce unnecessary paraphrasing in {sid} to minimal surgical edits while preserving original structure.",
            })
        elif er > 0.55:
            issues.append({
                "sid": sid,
                "severity": "warning",
                "code": "HIGH_EDIT_RATIO",
                "message": f"High token edit ratio ({er:.2f}) in {sid}; verify minimal-edit discipline.",
                "fix": f"Double-check whether edits in {sid} can be tightened closer to the author's phrasing.",
            })

    return issues


def _term_pattern(term: str) -> re.Pattern:
    """为中英文术语构造精准匹配正则（英文词用字母边界，中文用子串）。"""
    esc = re.escape(term)
    if re.search(r"[\u4e00-\u9fff]", term):
        return re.compile(esc)
    # 若全大写短词（如 ML, AI），区分大小写防止匹配普通词
    flags = 0 if (term.isupper() and len(term) <= 6) else re.IGNORECASE
    return re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", flags)


def _check_terminology_and_abbreviations(
    sentence_records: List[Dict[str, Any]],
    source_abbreviations: Dict[str, Any],
    merged_glossary: List[Dict[str, Any]],
    glossary_conflicts: List[Dict[str, Any]],
    manual_review_items: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    执行术语表全篇一致性回扫、连字符一致性检查与缩写首次出现规则校验。
    返回: (issues, terminology_audit_table, polished_abbr_registry)
    """
    issues: List[Dict[str, Any]] = []
    term_table_out: List[Dict[str, Any]] = []

    # 1. 术语表 avoid 禁用变体回扫 & 首选词命中统计
    for g in merged_glossary:
        concept = str(g.get("concept", "")).strip()
        preferred = str(g.get("preferred", "")).strip()
        pref_short = str(g.get("preferred_short", "")).strip()
        avoid_list = [str(a).strip() for a in (g.get("avoid") or []) if str(a).strip()]

        pref_hits: List[str] = []
        avoid_hits: List[Tuple[str, str]] = []

        # 提取 preferred 主体词（例如 "machine learning (ML)" 同时允许正文后续出现 "machine learning" 或 "ML"）
        pref_candidates = [preferred]
        m_par = re.match(r"^(.+?)\s*[（(]([A-Za-z0-9\-]+)[)）]$", preferred)
        if m_par:
            pref_candidates.append(m_par.group(1).strip())
            if not pref_short:
                pref_short = m_par.group(2).strip()
        if pref_short:
            pref_candidates.append(pref_short)

        pref_pats = [_term_pattern(p) for p in pref_candidates if p]
        avoid_pats = [(a, _term_pattern(a)) for a in avoid_list if a.lower() not in {c.lower() for c in pref_candidates}]

        for rec in sentence_records:
            if rec.get("is_verbatim"):
                continue
            pol = rec["polished"]
            sid = rec["sid"]
            if any(pat.search(pol) for pat in pref_pats):
                pref_hits.append(sid)
            for a_str, a_pat in avoid_pats:
                if a_pat.search(pol):
                    avoid_hits.append((sid, a_str))
                    issues.append({
                        "sid": sid,
                        "severity": "error",
                        "code": "TERMINOLOGY_INCONSISTENCY",
                        "message": f"Forbidden/inconsistent term variant '{a_str}' remains in polished text (preferred: '{preferred}').",
                        "fix": f"Replace '{a_str}' with preferred term '{preferred}' (or short form '{pref_short}') in {sid} and log with edit_type='terminology'.",
                    })

        term_table_out.append({
            "concept": concept,
            "preferred": preferred,
            "preferred_short": pref_short,
            "avoid": avoid_list,
            "first_occurrence_sid": g.get("first_occurrence_sid") or (pref_hits[0] if pref_hits else ""),
            "occurrence_count": len(pref_hits),
            "violations": [f"{sid}:{a}" for sid, a in avoid_hits],
            "notes": g.get("notes", ""),
        })

    # 2. 检查输入术语表冲突是否在正文混用或漏标人工确认
    review_text_blob = " ".join(
        str(item.get("issue", "")) + " " + str(item.get("category", ""))
        for item in manual_review_items if isinstance(item, dict)
    ).lower()
    for conf in glossary_conflicts:
        conf_terms = conf.get("conflicting_preferred", [])
        used_terms = []
        for t in conf_terms:
            pat = _term_pattern(t)
            if any(pat.search(r["polished"]) for r in sentence_records if not r.get("is_verbatim")):
                used_terms.append(t)
        if len(used_terms) > 1:
            issues.append({
                "sid": "GLOBAL",
                "severity": "error",
                "code": "GLOSSARY_CONFLICT_MIXED_USAGE",
                "message": f"Conflicting glossary terms {used_terms} for '{conf['concept']}' are both used in the polished manuscript.",
                "fix": f"Pick one consistent form across the manuscript and keep '{conf['concept']}' flagged in manual_review_items.",
            })
        if conf["concept"].lower() not in review_text_blob and "terminology_conflict" not in review_text_blob:
            issues.append({
                "sid": "GLOBAL",
                "severity": "warning",
                "code": "UNFLAGGED_GLOSSARY_CONFLICT",
                "message": f"Input glossary conflict for '{conf['concept']}' was not documented in manual_review_items.",
                "fix": "Add a manual_review_items entry with category='terminology_conflict'.",
            })

    # 3. 全篇连字符/空格混用检测（例如 fine-tuning 与 fine tuning 并存）
    all_pol_text = " ".join(r["polished"] for r in sentence_records if not r.get("is_verbatim"))
    hyphen_words = set(re.findall(r"\b([A-Za-z]{3,}-[A-Za-z]{3,})\b", all_pol_text))
    for hw in sorted(hyphen_words):
        spaced = hw.replace("-", " ")
        if re.search(rf"\b{re.escape(spaced)}\b", all_pol_text, re.IGNORECASE):
            issues.append({
                "sid": "GLOBAL",
                "severity": "warning",
                "code": "HYPHEN_CONSISTENCY",
                "message": f"Both hyphenated '{hw}' and spaced '{spaced}' appear in polished manuscript.",
                "fix": f"Standardize on either '{hw}' or '{spaced}' consistently across the manuscript.",
            })

    # 4. 缩写首次出现规则全篇核验
    pol_abbr_registry = scan_abbreviations(sentence_records, text_key="polished")
    for abbr, rec in sorted(pol_abbr_registry.items()):
        if rec["first_def_idx"] is not None and rec["first_bare_idx"] is not None and rec["first_bare_idx"] < rec["first_def_idx"]:
            issues.append({
                "sid": rec["first_bare_sid"],
                "severity": "error",
                "code": "ABBR_USED_BEFORE_DEFINITION",
                "message": f"Abbreviation '{abbr}' is used at {rec['first_bare_sid']} before its first expansion at {rec['first_def_sid']}.",
                "fix": f"Expand '{abbr}' at first appearance ({rec['first_bare_sid']}) as 'Full Name ({abbr})' and use '{abbr}' in later sentences.",
            })
        distinct_defs = sorted({normalize_ws(d["full_form"]).lower() for d in rec["definitions"]})
        if len(distinct_defs) > 1:
            issues.append({
                "sid": rec["definitions"][1]["sid"],
                "severity": "error",
                "code": "ABBR_CONFLICT_DEFINITION",
                "message": f"Abbreviation '{abbr}' has conflicting expansions: {distinct_defs}.",
                "fix": f"Unify expansion of '{abbr}' across the manuscript.",
            })

    # 检查原文中已定义的缩写是否在润色时被误删定义
    for abbr, srec in sorted(source_abbreviations.items()):
        if srec.get("first_def_idx") is not None:
            prec = pol_abbr_registry.get(abbr)
            if prec and prec["first_def_idx"] is None and prec["occurrences"]:
                issues.append({
                    "sid": prec["occurrences"][0],
                    "severity": "error",
                    "code": "ABBR_DEFINITION_DROPPED",
                    "message": f"Abbreviation '{abbr}' was defined in the source ({srec['definitions'][0]['full_form']}) but its first-occurrence expansion was dropped in polished text.",
                    "fix": f"Restore '{srec['definitions'][0]['full_form']} ({abbr})' at first occurrence ({prec['occurrences'][0]}).",
                })

    return issues, term_table_out, pol_abbr_registry


def _reconstruct_manuscript(sentence_records: List[Dict[str, Any]]) -> str:
    """按原始段落索引重组干净、可直接复用的润色后完整稿件。"""
    paras: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for r in sentence_records:
        paras[r["paragraph_index"]].append(r)

    blocks: List[str] = []
    for p_idx in sorted(paras.keys()):
        items = sorted(paras[p_idx], key=lambda x: x["sentence_index"])
        if len(items) == 1 and (items[0].get("is_heading") or items[0].get("is_verbatim")):
            blocks.append(items[0]["polished"].strip())
        else:
            # 中文句末标点直接拼接，英文句间加空格
            joined = ""
            for it in items:
                s = it["polished"].strip()
                if not s:
                    continue
                if not joined:
                    joined = s
                elif joined[-1] in "。！？）”’」』":
                    joined += s
                else:
                    joined += " " + s
            if joined:
                blocks.append(joined)
    return "\n\n".join(blocks).strip() + ("\n" if blocks else "")


def _render_change_log_md(
    case_id: str,
    status: str,
    sentence_records: List[Dict[str, Any]],
    term_table: List[Dict[str, Any]],
    manual_review_items: List[Dict[str, Any]],
    audit_summary: Dict[str, Any],
) -> str:
    lines = [
        f"# Academic Polishing Change Log — `{case_id}`",
        "",
        f"- **Status**: `{status}`",
        f"- **Total Sentences**: {audit_summary['total_sentences']} | **Modified**: {audit_summary['modified_sentences']} | **Total Logged Edits**: {audit_summary['total_edits']}",
        f"- **Mean Token Edit Ratio (modified)**: {audit_summary['mean_edit_ratio_modified']:.3f}",
        f"- **Audit Checks**: Errors = **{audit_summary['error_count']}**, Warnings = **{audit_summary['warning_count']}**",
        f"- **Invariant Conservation**: {'PASS (100%)' if audit_summary['invariant_conservation_pass'] else 'FAIL (see audit issues)'}",
        f"- **Hedging & Polarity Preservation**: {'PASS' if audit_summary['hedging_preservation_pass'] else 'FAIL (see audit issues)'}",
        "",
        "## Sentence-by-Sentence Comparison & Rationale",
        "",
    ]
    for r in sentence_records:
        if r.get("is_verbatim"):
            lines.append(f"### `{r['sid']}` (Verbatim Block — Preserved Unchanged)")
            lines.append("")
            continue
        changed_tag = "MODIFIED" if r["changed"] else "UNCHANGED"
        lines.append(f"### `{r['sid']}` [{changed_tag}] (Section: {r['section']} | Edit Ratio: {r['diff']['token_edit_ratio']:.2f} | Hedging: `{r['original_hedging']}` -> `{r['polished_hedging']}`)")
        lines.append(f"- **Original**: {r['original']}")
        lines.append(f"- **Polished**: {r['polished']}")
        if r["changed"]:
            lines.append(f"- **Inline Diff**: `{r['diff']['inline_diff']}`")
        if r["edits"]:
            lines.append("- **Logged Edits**:")
            for idx, ed in enumerate(r["edits"], start=1):
                lines.append(
                    f"  {idx}. `[{ed.get('edit_type', '')}]` `{ed.get('original_span', '')}` -> `{ed.get('revised_span', '')}` — {ed.get('reason', '')}"
                )
        if r["issues"]:
            lines.append("- **Audit Flags**:")
            for iss in r["issues"]:
                lines.append(f"  - **{iss['severity'].upper()}** `{iss['code']}`: {iss['message']}")
        lines.append("")

    if term_table:
        lines.extend([
            "## Terminology Consistency Summary",
            "",
            "| Concept | Preferred | Short | Avoid Variants | First SID | Count | Violations |",
            "|---|---|---|---|---|---:|---|",
        ])
        for t in term_table:
            lines.append(
                f"| {t['concept']} | {t['preferred']} | {t['preferred_short'] or '-'} | "
                f"{', '.join(t['avoid']) or '-'} | {t['first_occurrence_sid'] or '-'} | "
                f"{t['occurrence_count']} | {', '.join(t['violations']) or '0'} |"
            )
        lines.append("")

    if manual_review_items:
        lines.extend(["## Items Requiring Author Confirmation (`manual_review_items`)", ""])
        for item in manual_review_items:
            if isinstance(item, dict):
                lines.append(
                    f"- **`[{item.get('category', 'review')}]` ({item.get('sid', 'GLOBAL')})**: "
                    f"{item.get('issue', '')} — *Suggestion*: {item.get('suggestion', '')}"
                )
            else:
                lines.append(f"- {item}")
        lines.append("")

    return "\n".join(lines)


def _render_terminology_md(
    case_id: str,
    term_table: List[Dict[str, Any]],
    abbr_registry: Dict[str, Any],
) -> str:
    lines = [
        f"# Terminology & Abbreviation Registry — `{case_id}`",
        "",
        "## 1. Terminology Table",
        "",
        "| Concept | Preferred Form | Short Form | Avoid Variants | First Appearance | Occurrences | Notes |",
        "|---|---|---|---|---|---:|---|",
    ]
    if term_table:
        for t in term_table:
            lines.append(
                f"| {t['concept']} | {t['preferred']} | {t['preferred_short'] or '-'} | "
                f"{', '.join(t['avoid']) or '-'} | {t['first_occurrence_sid'] or '-'} | "
                f"{t['occurrence_count']} | {t['notes'] or '-'} |"
            )
    else:
        lines.append("| (none) | - | - | - | - | 0 | No glossary terms provided or registered |")

    lines.extend([
        "",
        "## 2. Abbreviation First-Occurrence Audit",
        "",
        "| Abbreviation | Full Form(s) | First Defined SID | First Bare Use SID | Status |",
        "|---|---|---|---|---|",
    ])
    if abbr_registry:
        for abbr, rec in sorted(abbr_registry.items()):
            defs = "; ".join(sorted({d["full_form"] for d in rec["definitions"]})) or "(not expanded in text)"
            if rec["first_def_idx"] is None:
                st = "undefined_in_source"
            elif rec["first_bare_idx"] is not None and rec["first_bare_idx"] < rec["first_def_idx"]:
                st = "ERROR:used_before_definition"
            elif len({d["full_form"].lower() for d in rec["definitions"]}) > 1:
                st = "ERROR:conflicting_definitions"
            else:
                st = "ok"
            lines.append(
                f"| `{abbr}` | {defs} | {rec['first_def_sid'] or '-'} | {rec['first_bare_sid'] or '-'} | `{st}` |"
            )
    else:
        lines.append("| (none) | - | - | - | - |")
    lines.append("")
    return "\n".join(lines)


def _apply_dynamic_contract(
    base_result: Dict[str, Any],
    output_contract: Dict[str, Any],
    extra_fields: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """
    将标准结果动态映射到 case.json 声明的全部 output_contract 必填字段与 status 枚举。
    """
    result = dict(base_result)
    mapping_notes: List[str] = []

    # 合并显式 extra_fields
    for k, v in extra_fields.items():
        result[k] = v

    # 映射 status 枚举
    status_enum = output_contract.get("status_enum") or []
    mapped_status = map_status_to_enum(result["status"], status_enum)
    if mapped_status != result["status"]:
        result["internal_status"] = result["status"]
        result["status"] = mapped_status

    alias_map: Dict[str, Any] = {
        "case_id": result["case_id"],
        "id": result["case_id"],
        "status": result["status"],
        "polished_text": result["polished_text"],
        "polished_manuscript": result["polished_text"],
        "edited_text": result["polished_text"],
        "revised_text": result["polished_text"],
        "output_text": result["polished_text"],
        "manuscript": result["polished_text"],
        "target_artifact": result["polished_text"],
        "deliverable": result["polished_text"],
        "change_log": result["change_log"],
        "changes": result["change_log"],
        "edits": result["change_log"],
        "edit_log": result["change_log"],
        "revision_log": result["change_log"],
        "modifications": result["change_log"],
        "sentence_records": result["sentence_records"],
        "sentence_comparisons": result["sentence_records"],
        "terminology_table": result["terminology_table"],
        "terminology": result["terminology_table"],
        "glossary": result["terminology_table"],
        "terms": result["terminology_table"],
        "abbreviations": result["abbreviation_registry"],
        "abbreviation_registry": result["abbreviation_registry"],
        "manual_review_items": result["manual_review_items"],
        "review_items": result["manual_review_items"],
        "human_review": result["manual_review_items"],
        "needs_confirmation": result["manual_review_items"],
        "uncertainties": result["uncertainties"],
        "limitations": result["uncertainties"],
        "sources": result["sources"],
        "provenance": result["sources"],
        "evidence": result["sentence_records"],
        "audit_summary": result["audit_summary"],
        "audit": result["audit_summary"],
        "summary": (
            f"Processed {result['audit_summary']['total_sentences']} sentences "
            f"({result['audit_summary']['modified_sentences']} modified, "
            f"{result['audit_summary']['total_edits']} logged edits; "
            f"errors={result['audit_summary']['error_count']}, warnings={result['audit_summary']['warning_count']})."
        ),
        "artifacts": result["artifacts"],
    }

    field_types = output_contract.get("field_types") or {}
    for req_field in output_contract.get("required_fields", []):
        if req_field in result and result[req_field] is not None:
            continue
        low = req_field.lower()
        if req_field in alias_map:
            result[req_field] = alias_map[req_field]
        elif low in alias_map:
            result[req_field] = alias_map[low]
        else:
            # 未知自定义必填字段：按 schema 类型诚实占位并写明 uncertainty
            ftype = str(field_types.get(req_field, "string")).lower()
            if ftype in ("array", "list"):
                result[req_field] = []
            elif ftype in ("object", "dict"):
                result[req_field] = {}
            elif ftype in ("boolean", "bool"):
                result[req_field] = False
            elif ftype in ("integer", "number", "int", "float"):
                result[req_field] = 0
            else:
                result[req_field] = f"[UNSPECIFIED_CUSTOM_FIELD:{req_field}]"
            mapping_notes.append(
                f"Custom required contract field '{req_field}' was not supplied in draft/extra_fields; populated typed fallback."
            )

    if mapping_notes:
        result["uncertainties"] = list(result.get("uncertainties", [])) + mapping_notes
    return result, mapping_notes


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    brief_path = work_dir / "case_brief.json"
    idx_path = work_dir / "work_index.json"
    if not brief_path.is_file() or not idx_path.is_file():
        print("ERROR: Missing case_brief.json or work_index.json. Run `prep` first.", file=sys.stderr)
        return 1

    case_brief = json.loads(brief_path.read_text(encoding="utf-8"))
    work_index = json.loads(idx_path.read_text(encoding="utf-8"))

    draft_path = Path(args.draft).resolve() if args.draft else (work_dir / "draft.json")
    if not draft_path.is_file():
        # 回退检查 draft.template.json（便于诚实降级如空底稿/拒绝场景）
        tpl_path = work_dir / "draft.template.json"
        if tpl_path.is_file():
            draft_path = tpl_path
        else:
            print(f"ERROR: Draft JSON not found at {draft_path}.", file=sys.stderr)
            return 1

    try:
        draft_data = json.loads(draft_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"ERROR: Invalid JSON in {draft_path}: {exc}", file=sys.stderr)
        return 1

    extra_fields: Dict[str, Any] = {}
    if isinstance(draft_data.get("extra_fields"), dict):
        extra_fields.update(draft_data["extra_fields"])
    if args.extra_fields:
        ef_path = Path(args.extra_fields).resolve()
        if ef_path.is_file():
            loaded_ef = json.loads(ef_path.read_text(encoding="utf-8"))
            if isinstance(loaded_ef, dict):
                extra_fields.update(loaded_ef)

    case_id = case_brief["case_id"]
    anomalies = list(case_brief.get("anomalies", []))
    refusal_reason = str(draft_data.get("refusal_reason", "")).strip()
    source_sents: List[Dict[str, Any]] = work_index.get("sentences", [])
    source_abbrs: Dict[str, Any] = work_index.get("source_abbreviations", {})
    manual_review_items: List[Dict[str, Any]] = list(draft_data.get("manual_review_items") or [])
    uncertainties: List[str] = list(dict.fromkeys(list(case_brief.get("ingest_warnings", [])) + list(draft_data.get("uncertainties") or [])))

    # 异常拒绝分支：空底稿、严重损坏或非润色请求
    if refusal_reason or "empty_manuscript" in anomalies or "non_editing_request" in anomalies:
        reason = refusal_reason or (
            "Input task is a non-editing request." if "non_editing_request" in anomalies
            else "No readable manuscript content found in input."
        )
        uncertainties.append(reason)
        artifacts = {
            "result_json": str(out_dir / "result.json"),
            "polished_manuscript_md": str(out_dir / "polished_manuscript.md"),
            "change_log_md": str(out_dir / "change_log.md"),
            "terminology_table_md": str(out_dir / "terminology_table.md"),
        }
        base_result = {
            "case_id": case_id,
            "status": "refused",
            "mode": args.mode,
            "refusal_reason": reason,
            "target_genre": case_brief.get("target_genre", "unspecified"),
            "language": case_brief.get("language", "en"),
            "polished_text": "",
            "sentence_records": [],
            "change_log": [],
            "terminology_table": [],
            "abbreviation_registry": {},
            "manual_review_items": manual_review_items,
            "uncertainties": uncertainties,
            "sources": case_brief.get("sources", []),
            "audit_summary": {
                "total_sentences": len(source_sents),
                "modified_sentences": 0,
                "total_edits": 0,
                "mean_edit_ratio_modified": 0.0,
                "error_count": 0,
                "warning_count": 0,
                "invariant_conservation_pass": True,
                "hedging_preservation_pass": True,
                "refused": True,
            },
            "artifacts": artifacts,
        }
        final_result, _ = _apply_dynamic_contract(base_result, case_brief["output_contract"], extra_fields)
        atomic_write_json(out_dir / "result.json", final_result)
        atomic_write_text(out_dir / "polished_manuscript.md", f"<!-- REFUSED: {reason} -->\n")
        atomic_write_text(out_dir / "change_log.md", f"# Refused — `{case_id}`\n\n- **Reason**: {reason}\n")
        atomic_write_text(out_dir / "terminology_table.md", f"# Terminology Registry — `{case_id}`\n\nNo editable manuscript processed.\n")
        atomic_write_json(work_dir / "audit_report.json", {"case_id": case_id, "status": final_result["status"], "refusal_reason": reason, "actionable_fixes": []})
        print(json.dumps({"ok": True, "case_id": case_id, "status": final_result["status"], "refused": True, "reason": reason}, ensure_ascii=False))
        return 0

    # 正常润色审计主流程
    draft_by_sid: Dict[str, Dict[str, Any]] = {}
    for item in (draft_data.get("sentences") or []):
        if isinstance(item, dict) and item.get("sid"):
            draft_by_sid[str(item["sid"])] = item

    all_issues: List[Dict[str, Any]] = []
    sentence_records: List[Dict[str, Any]] = []
    flat_change_log: List[Dict[str, Any]] = []

    for src in source_sents:
        sid = src["sid"]
        orig_text = src["text"]
        is_verbatim = bool(src.get("is_verbatim"))
        d_item = draft_by_sid.get(sid)

        if d_item is None:
            pol_text = orig_text
            edits: List[Dict[str, Any]] = []
            s_issues = [{
                "sid": sid,
                "severity": "error",
                "code": "MISSING_SENTENCE",
                "message": f"Sentence {sid} from source manuscript is missing in draft.json.",
                "fix": f"Include sentence {sid} in draft.json sentences list (do not drop sentences).",
            }]
        else:
            pol_text = str(d_item.get("polished", orig_text))
            edits = d_item.get("edits", [])
            s_issues = []

        diff_info = compute_minimal_diff(orig_text, pol_text)
        changed = orig_text.strip() != pol_text.strip()

        if not is_verbatim:
            orig_inv = src.get("locked_invariants") or extract_invariants(orig_text)
            pol_inv = extract_invariants(pol_text)
            orig_hp = src.get("hedging_profile") or analyze_hedging(orig_text)
            pol_hp = analyze_hedging(pol_text)

            s_issues.extend(_check_sentence_invariants(sid, orig_inv, pol_inv))
            s_issues.extend(_check_hedging_and_polarity(sid, orig_hp, pol_hp, edits if isinstance(edits, list) else []))
            s_issues.extend(_check_edits_and_minimal_diff(sid, orig_text, pol_text, edits, diff_info, is_verbatim=False))
        else:
            orig_inv = src.get("locked_invariants") or {}
            pol_inv = orig_inv
            orig_hp = {"level": "neutral"}
            pol_hp = {"level": "neutral"}
            s_issues.extend(_check_edits_and_minimal_diff(sid, orig_text, pol_text, edits, diff_info, is_verbatim=True))

        all_issues.extend(s_issues)

        clean_edits = edits if isinstance(edits, list) else []
        for ed in clean_edits:
            if isinstance(ed, dict):
                flat_change_log.append({
                    "sid": sid,
                    "source_id": src["source_id"],
                    "section": src["section"],
                    "original_span": str(ed.get("original_span", "")),
                    "revised_span": str(ed.get("revised_span", "")),
                    "edit_type": str(ed.get("edit_type", "")),
                    "reason": str(ed.get("reason", "")),
                })

        sentence_records.append({
            "sid": sid,
            "source_id": src["source_id"],
            "paragraph_index": src["paragraph_index"],
            "sentence_index": src["sentence_index"],
            "section": src["section"],
            "is_heading": bool(src.get("is_heading")),
            "is_verbatim": is_verbatim,
            "original": orig_text,
            "polished": pol_text,
            "changed": changed,
            "diff": diff_info,
            "edits": clean_edits,
            "original_hedging": orig_hp["level"],
            "polished_hedging": pol_hp["level"],
            "locked_invariants": orig_inv,
            "issues": s_issues,
        })

    # 合并输入术语表与 draft 提交术语表
    merged_glossary: List[Dict[str, Any]] = []
    seen_concepts: Set[str] = set()
    for g in list(draft_data.get("terminology_table") or []) + list(case_brief.get("glossary") or []):
        if not isinstance(g, dict):
            continue
        ckey = (str(g.get("concept", "")).strip().lower(), str(g.get("preferred", "")).strip().lower())
        if ckey not in seen_concepts and (ckey[0] or ckey[1]):
            seen_concepts.add(ckey)
            merged_glossary.append(g)

    global_issues, term_table_out, pol_abbr_registry = _check_terminology_and_abbreviations(
        sentence_records=sentence_records,
        source_abbreviations=source_abbrs,
        merged_glossary=merged_glossary,
        glossary_conflicts=case_brief.get("glossary_conflicts", []),
        manual_review_items=manual_review_items,
    )
    all_issues.extend(global_issues)

    # 自动把未展开的非常见缩写补充到 manual_review_items（若尚未记录）
    existing_review_blob = " ".join(str(m.get("issue", "")) for m in manual_review_items if isinstance(m, dict))
    for abbr, rec in sorted(pol_abbr_registry.items()):
        if rec["first_def_idx"] is None and abbr not in existing_review_blob:
            manual_review_items.append({
                "sid": rec["first_bare_sid"] or "GLOBAL",
                "category": "undefined_abbr",
                "issue": f"Abbreviation '{abbr}' appears without full-name expansion in the source manuscript.",
                "suggestion": f"Confirm the intended full form of '{abbr}' at first appearance ({rec['first_bare_sid']}); not fabricated automatically.",
            })

    errors = [i for i in all_issues if i["severity"] == "error"]
    warnings = [i for i in all_issues if i["severity"] == "warning"]

    inv_error_codes = {"NUM_UNIT_DRIFT", "FORMULA_LATEX_DRIFT", "CITATION_DRIFT", "CROSSREF_DRIFT"}
    hedge_error_codes = {"HEDGING_STRENGTHENED", "HEDGING_WEAKENED", "CORRELATION_TO_CAUSATION", "NEGATION_DRIFT"}

    modified_recs = [r for r in sentence_records if r["changed"] and not r["is_verbatim"]]
    mean_er = (
        sum(r["diff"]["token_edit_ratio"] for r in modified_recs) / len(modified_recs)
        if modified_recs else 0.0
    )

    audit_summary = {
        "total_sentences": len(sentence_records),
        "editable_sentences": sum(1 for r in sentence_records if not r["is_verbatim"]),
        "modified_sentences": len(modified_recs),
        "total_edits": len(flat_change_log),
        "mean_edit_ratio_modified": round(mean_er, 4),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "invariant_conservation_pass": not any(e["code"] in inv_error_codes for e in errors),
        "hedging_preservation_pass": not any(e["code"] in hedge_error_codes for e in errors),
        "terminology_consistency_pass": not any(e["code"] in {"TERMINOLOGY_INCONSISTENCY", "GLOSSARY_CONFLICT_MIXED_USAGE"} for e in errors),
        "abbreviation_audit_pass": not any(e["code"] in {"ABBR_USED_BEFORE_DEFINITION", "ABBR_CONFLICT_DEFINITION", "ABBR_DEFINITION_DROPPED"} for e in errors),
    }

    # 状态判定：绝不伪造 completed
    if args.mode == "final" and len(errors) == 0:
        internal_status = "completed"
    else:
        internal_status = "partial"
        if args.mode == "final" and len(errors) > 0:
            uncertainties.append(
                f"Final build downgraded to 'partial' because {len(errors)} deterministic audit error(s) remain unresolved."
            )

    polished_text = _reconstruct_manuscript(sentence_records)
    artifacts = {
        "result_json": str(out_dir / "result.json"),
        "polished_manuscript_md": str(out_dir / "polished_manuscript.md"),
        "change_log_md": str(out_dir / "change_log.md"),
        "terminology_table_md": str(out_dir / "terminology_table.md"),
    }

    # 紧凑缩写表（去掉内部索引字段）
    abbr_registry_clean = {
        abbr: {
            "definitions": [d["full_form"] for d in rec["definitions"]],
            "first_defined_sid": rec["first_def_sid"],
            "first_bare_use_sid": rec["first_bare_sid"],
            "occurrences": rec["occurrences"],
        }
        for abbr, rec in sorted(pol_abbr_registry.items())
    }

    base_result = {
        "case_id": case_id,
        "status": internal_status,
        "mode": args.mode,
        "target_genre": draft_data.get("target_genre") or case_brief.get("target_genre", "unspecified"),
        "language": draft_data.get("language") or case_brief.get("language", "en"),
        "polished_text": polished_text,
        "sentence_records": sentence_records,
        "change_log": flat_change_log,
        "terminology_table": term_table_out,
        "abbreviation_registry": abbr_registry_clean,
        "manual_review_items": manual_review_items,
        "uncertainties": uncertainties,
        "sources": case_brief.get("sources", []),
        "audit_summary": audit_summary,
        "artifacts": artifacts,
    }

    final_result, _ = _apply_dynamic_contract(base_result, case_brief["output_contract"], extra_fields)

    # 原子写入所有交付产物
    atomic_write_json(out_dir / "result.json", final_result)
    atomic_write_text(out_dir / "polished_manuscript.md", polished_text)
    atomic_write_text(
        out_dir / "change_log.md",
        _render_change_log_md(case_id, final_result["status"], sentence_records, term_table_out, manual_review_items, audit_summary),
    )
    atomic_write_text(
        out_dir / "terminology_table.md",
        _render_terminology_md(case_id, term_table_out, pol_abbr_registry),
    )

    # 生成紧凑 actionable_fixes 供 Agent 精准闭环
    actionable_fixes = [
        {
            "sid": iss["sid"],
            "severity": iss["severity"],
            "code": iss["code"],
            "message": iss["message"],
            "fix": iss["fix"],
        }
        for iss in (errors + warnings)[:30]
    ]
    audit_report = {
        "case_id": case_id,
        "mode": args.mode,
        "status": final_result["status"],
        "audit_summary": audit_summary,
        "actionable_fixes": actionable_fixes,
    }
    atomic_write_json(work_dir / "audit_report.json", audit_report)

    print(json.dumps({
        "ok": len(errors) == 0,
        "case_id": case_id,
        "mode": args.mode,
        "status": final_result["status"],
        "errors": len(errors),
        "warnings": len(warnings),
        "actionable_fixes": actionable_fixes[:12],
    }, ensure_ascii=False, indent=2))

    # final 模式下若有硬错误且未指定 --allow-partial，返回非零退出码 2 强制提醒修复
    if args.mode == "final" and len(errors) > 0 and not args.allow_partial:
        return 2
    return 0


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Academic Language Polishing Deterministic Studio")
    sub = p.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="Ingest /input, extract output_contract, split sentences, scan invariants.")
    p_prep.add_argument("--input-dir", required=True, help="Input directory containing case.json, task.md, and materials.")
    p_prep.add_argument("--work-dir", required=True, help="Working directory for brief, index, and draft template.")

    p_read = sub.add_parser("read", help="Paginated/filtered reader for long manuscripts.")
    p_read.add_argument("--work-dir", required=True, help="Working directory created by `prep`.")
    p_read.add_argument("--source", default="", help="Optional substring filter on source_id.")
    p_read.add_argument("--search", default="", help="Optional keyword filter on sentence text or sid.")
    p_read.add_argument("--start", type=int, default=0, help="Start offset (0-based).")
    p_read.add_argument("--limit", type=int, default=25, help="Maximum sentences to display.")
    p_read.add_argument("--only-risks", action="store_true", help="Only show sentences with invariants or hedging markers.")

    p_build = sub.add_parser("build", help="Audit draft.json and atomically write final/draft deliverables.")
    p_build.add_argument("--work-dir", required=True, help="Working directory created by `prep`.")
    p_build.add_argument("--out-dir", required=True, help="Output directory for result.json and Markdown deliverables.")
    p_build.add_argument("--draft", default="", help="Path to edited draft JSON (default: <work-dir>/draft.json).")
    p_build.add_argument("--extra-fields", default="", help="Optional JSON file providing custom output_contract fields.")
    p_build.add_argument("--mode", choices=("draft", "final"), default="draft", help="Build mode: draft (early partial) or final.")
    p_build.add_argument("--allow-partial", action="store_true", help="Exit 0 even if final mode downgrades to partial.")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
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
