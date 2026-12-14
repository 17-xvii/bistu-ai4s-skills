#!/usr/bin/env python3
"""
文献翻译（Reading 03 · Research Paper Translation）确定性预处理与质量核验引擎。

核心子命令：
  1. prep  --input-dir /input --work-dir /app/work
  2. read  --work-dir /app/work [--start 0 --limit 20 --section ... --search ...]
  3. build --work-dir /app/work --out-dir /app/output [--draft ...] [--extra-fields ...] --mode draft|final

设计原则：
  - 纯 Python 3.9+ 标准库运行；PDF 解析仅在遇到 .pdf 时按可用性优雅降级，绝不编造文本。
  - 覆盖四大科研翻译核心维度：术语稳、段落全、关系准、可核验。
  - 所有产物原子落盘（临时文件 + os.replace），动态对齐任意 output_contract 字段与状态枚举。
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# 常量与语言/学术规则表
# ---------------------------------------------------------------------------

SUPPORTED_TEXT_EXTS = {
    ".md",
    ".markdown",
    ".txt",
    ".tex",
    ".xml",
    ".jats",
    ".html",
    ".htm",
    ".json",
}

ABBREV_PROTECT = (
    "Fig.",
    "Figs.",
    "Eq.",
    "Eqs.",
    "Ref.",
    "Refs.",
    "Tab.",
    "Sec.",
    "Ch.",
    "Vol.",
    "No.",
    "pp.",
    "vs.",
    "et al.",
    "e.g.",
    "i.e.",
    "cf.",
    "Dr.",
    "Prof.",
    "Mr.",
    "Ms.",
    "Inc.",
    "Ltd.",
    "approx.",
    "ca.",
)

EN_STOPWORDS = {
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "can", "may", "might", "could", "would",
    "should", "will", "shall", "into", "over", "under", "between", "through",
    "during", "before", "after", "above", "below", "such", "than", "then", "when",
    "where", "which", "while", "whose", "within", "without", "about", "across",
    "against", "along", "among", "around", "because", "been", "being", "both",
    "each", "either", "few", "more", "most", "other", "some", "their", "them",
    "there", "these", "they", "those", "very", "also", "only", "used", "using",
    "show", "shows", "shown", "study", "paper", "work", "method", "methods",
    "results", "result", "table", "figure", "section", "based", "however",
    "therefore", "although", "whereas", "despite", "our", "we", "its", "all",
    "any", "one", "two", "three", "four", "five", "first", "second", "third",
    "high", "low", "new", "well", "large", "small", "different", "various",
    "respectively", "significantly", "compared", "proposed", "approach", "data",
    "model", "models", "analysis", "system", "systems", "value", "values",
}

NON_TERM_ACRONYMS = {
    "PDF", "URL", "DOI", "USA", "UK", "EU", "UN", "ISBN", "ISSN", "HTTP", "HTTPS",
    "HTML", "JSON", "XML", "CSV", "ASCII", "UTF", "FIG", "EQ", "REF", "TAB", "SEC",
    "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
}

# 单位同义规范表：canonical -> 允许在译文中出现的等价单位写法
UNIT_EQUIVALENTS: Dict[str, List[str]] = {
    "%": ["%", "％", "百分比", "个百分点", "百分点"],
    "eV": ["eV", "ev", "电子伏特", "电子伏"],
    "meV": ["meV", "毫电子伏特", "毫电子伏"],
    "keV": ["keV", "千电子伏特", "千电子伏"],
    "MeV": ["MeV", "兆电子伏特", "兆电子伏"],
    "GeV": ["GeV", "吉电子伏特"],
    "°C": ["°C", "℃", "摄氏度"],
    "K": ["K", "开尔文"],
    "nm": ["nm", "纳米"],
    "μm": ["μm", "um", "µm", "微米"],
    "mm": ["mm", "毫米"],
    "cm": ["cm", "厘米"],
    "m": ["m", "米"],
    "km": ["km", "千米", "公里"],
    "Å": ["Å", "A", "埃"],
    "mg/L": ["mg/L", "mg·L", "毫克/升", "毫克每升"],
    "mol/L": ["mol/L", "M", "摩尔/升", "摩尔每升"],
    "mg": ["mg", "毫克"],
    "μg": ["μg", "ug", "µg", "微克"],
    "g": ["g", "克"],
    "kg": ["kg", "千克", "公斤"],
    "mL": ["mL", "ml", "毫升"],
    "L": ["L", "升"],
    "mol": ["mol", "摩尔"],
    "mmol": ["mmol", "毫摩尔"],
    "GPa": ["GPa", "吉帕"],
    "MPa": ["MPa", "兆帕"],
    "kPa": ["kPa", "千帕"],
    "Pa": ["Pa", "帕", "帕斯卡"],
    "Hz": ["Hz", "赫兹"],
    "kHz": ["kHz", "千赫兹", "千赫"],
    "MHz": ["MHz", "兆赫兹", "兆赫"],
    "GHz": ["GHz", "吉赫兹", "吉赫"],
    "ns": ["ns", "纳秒"],
    "μs": ["μs", "us", "µs", "微秒"],
    "ms": ["ms", "毫秒"],
    "s": ["s", "秒"],
    "min": ["min", "分钟", "分"],
    "h": ["h", "hr", "hrs", "小时"],
    "W": ["W", "瓦", "瓦特"],
    "mW": ["mW", "毫瓦"],
    "kW": ["kW", "千瓦"],
    "V": ["V", "伏", "伏特"],
    "mV": ["mV", "毫伏"],
    "A": ["A", "安", "安培"],
    "mA": ["mA", "毫安"],
    "T": ["T", "特斯拉"],
}

UNIT_ALIAS_TO_CANON: Dict[str, str] = {}
for _canon, _aliases in UNIT_EQUIVALENTS.items():
    for _a in _aliases:
        UNIT_ALIAS_TO_CANON[_a] = _canon
        UNIT_ALIAS_TO_CANON[_a.lower()] = _canon

KNOWN_UNIT_REGEX = "|".join(
    sorted(
        {re.escape(u) for u in UNIT_EQUIVALENTS.keys() if u != "%"}
        | {"℃", "um", "ug", "ml", "hr", "hrs", "µm", "µg", "µs"},
        key=len,
        reverse=True,
    )
)

# 否定、限定与逻辑关系线索模式
EN_NEGATION_RE = re.compile(
    r"\b("
    r"not|no|never|neither|nor|without|none|cannot|can't|won't|don't|doesn't|didn't|"
    r"isn't|aren't|wasn't|weren't|hasn't|haven't|hadn't|"
    r"fail(?:s|ed|ing)?\s+to|unable\s+to|lack(?:s|ed|ing)?|absence\s+of|"
    r"insignificant|non-significant|nonsignificant|rarely|seldom|hardly|scarcely|negligible"
    r")\b",
    re.IGNORECASE,
)
ZH_NEGATION_RE = re.compile(
    r"(不|无|未|非|没有|并非|绝不|从不|既不|也不|缺少|缺乏|缺失|未能|无法|不能|难以|"
    r"很少|罕见|几乎不|免于|排除|不显著|无显著|尚未|绝非|可忽略|忽略不计|并无|并未|不再)"
)

EN_LIMITER_RE = re.compile(
    r"\b("
    r"only|solely|merely|unless|except|excluding|at\s+most|at\s+least|up\s+to|"
    r"under\s+(?:ambient|specific|certain|controlled|standard)|provided\s+that|"
    r"restricted\s+to|limited\s+to|exclusively"
    r")\b",
    re.IGNORECASE,
)
ZH_LIMITER_RE = re.compile(
    r"(仅|只|仅仅|唯独|除非|除了|至多|至少|最多|不超过|不少于|高达|多达|"
    r"在.{0,14}(?:下|条件|环境)|前提是|限于|局限于|排他性|仅在)"
)

EN_HEDGE_RE = re.compile(
    r"\b("
    r"may|might|could|potentially|possibly|suggest(?:s|ed|ing)?|indicate(?:s|ed|ing)?|"
    r"appear(?:s|ed)?\s+to|seem(?:s|ed)?\s+to|approximately|roughly|marginal(?:ly)?|"
    r"likely|unlikely|tentative(?:ly)?|preliminary"
    r")\b",
    re.IGNORECASE,
)
ZH_HEDGE_RE = re.compile(
    r"(可能|或许|也许|有望|潜在|表明|提示|暗示|似乎|显得|大约|约|大致|轻微|边际|倾向于|初步|尚待)"
)

EN_CONTRAST_RE = re.compile(
    r"\b("
    r"however|although|though|whereas|despite|in\s+spite\s+of|nevertheless|"
    r"nonetheless|conversely|on\s+the\s+other\s+hand|yet|in\s+contrast"
    r")\b",
    re.IGNORECASE,
)
ZH_CONTRAST_RE = re.compile(
    r"(然而|但是|但|尽管|虽然|而|相反|不过|即便|即使|相比之下|另一方面|仍然|却|反之|与之相反)"
)

UNTRACKED_PLACEHOLDER_RE = re.compile(
    r"(\bTODO\b|\bTBD\b|\bFIXME\b|\[\?\]|\?\?\?|\[待译\]|\[待确认\]|\[未译\]|\[UNTRANSLATED\]|\[TRANSLATION\s+NEEDED\])",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# 通用工具函数
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def atomic_write_text(path: Path, text: str) -> None:
    """使用同目录临时文件 + os.replace 原子写入 UTF-8 文本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f".{path.name}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def read_text_safe(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """安全读取 UTF-8 文本，返回 (text, error_reason)。"""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"read_error:{exc}"
    if b"\x00" in raw[:4096]:
        return None, "binary_file_detected"
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(enc), None
        except UnicodeDecodeError:
            continue
    return None, "non_utf8_encoding"


def read_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    text, err = read_text_safe(path)
    if err is not None or text is None:
        return None, err or "empty"
    if not text.strip():
        return None, "empty_json"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"json_decode_error:{exc.msg}@L{exc.lineno}"


def clean_inline_ws(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


def detect_language_profile(text: str) -> Dict[str, Any]:
    """统计中英文字符比例，判断源语言与默认翻译方向。"""
    zh_chars = len(re.findall(r"[\u4e00-\u9fff]", text))
    en_chars = len(re.findall(r"[A-Za-z]", text))
    total = zh_chars + en_chars
    if total == 0:
        return {"primary_lang": "unknown", "zh_ratio": 0.0, "en_ratio": 0.0, "default_direction": "en->zh"}
    zh_ratio = round(zh_chars / total, 4)
    en_ratio = round(en_chars / total, 4)
    if zh_ratio >= 0.35 and en_ratio >= 0.35:
        primary = "mixed"
        direction = "en->zh" if en_ratio >= zh_ratio else "zh->en"
    elif zh_ratio > en_ratio:
        primary = "zh"
        direction = "zh->en"
    else:
        primary = "en"
        direction = "en->zh"
    return {
        "primary_lang": primary,
        "zh_ratio": zh_ratio,
        "en_ratio": en_ratio,
        "default_direction": direction,
    }


# ---------------------------------------------------------------------------
# 句界切分与保护要素抽取
# ---------------------------------------------------------------------------


def split_sentences(text: str) -> List[Dict[str, str]]:
    """保护学术缩写与小数点的中英文句界切分。"""
    cleaned = re.sub(r"\s+", " ", text.strip())
    if not cleaned:
        return []

    sentinel_map: Dict[str, str] = {}
    masked = cleaned

    # 保护小数点与常见编号如 3.14 / v2.1
    def _mask_decimal(m: re.Match[str]) -> str:
        key = f"__DEC{len(sentinel_map)}__"
        sentinel_map[key] = m.group(0)
        return key

    masked = re.sub(r"\d+\.\d+", _mask_decimal, masked)

    # 保护学术缩写（大小写敏感与不敏感混合）
    for idx, abbr in enumerate(ABBREV_PROTECT):
        pat = re.compile(r"\b" + re.escape(abbr), re.IGNORECASE)

        def _mask_abbr(m: re.Match[str], _i: int = idx) -> str:
            key = f"__ABR{len(sentinel_map)}__"
            sentinel_map[key] = m.group(0)
            return key

        masked = pat.sub(_mask_abbr, masked)

    # 切分句界：中文句末标点或英文句末标点 + 空白/引号后
    parts = re.split(r"(?<=[。！？；])|(?<=[.!?])(?:\s+(?=[A-Z0-9\"'“‘(\[\$]))", masked)
    sentences: List[Dict[str, str]] = []
    for raw_part in parts:
        restored = raw_part
        for k, v in sentinel_map.items():
            restored = restored.replace(k, v)
        restored = restored.strip()
        if restored:
            sentences.append({"sid": f"S{len(sentences) + 1}", "text": restored})
    if not sentences:
        sentences.append({"sid": "S1", "text": cleaned})
    return sentences


def extract_formulas(text: str) -> List[Dict[str, str]]:
    """抽取行间与行内 LaTeX 公式，避免把纯美元金额误判为公式。"""
    formulas: List[Dict[str, str]] = []
    seen_spans: List[Tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in seen_spans)

    patterns = [
        re.compile(r"\\begin\{(?:equation\*?|align\*?|gather\*?|eqnarray\*?)\}.*?\\end\{(?:equation\*?|align\*?|gather\*?|eqnarray\*?)\}", re.DOTALL),
        re.compile(r"\$\$.+?\$\$", re.DOTALL),
        re.compile(r"\\\[.+?\\\]", re.DOTALL),
        re.compile(r"\\\(.+?\\\)", re.DOTALL),
        re.compile(r"(?<!\\)\$(?!\s)([^$\n]{1,240}?)(?<!\s)(?<!\\)\$"),
    ]

    for pat in patterns:
        for m in pat.finditer(text):
            if _overlaps(m.start(), m.end()):
                continue
            raw = m.group(0)
            # 过滤纯货币金额如 $50 或 $12.5
            if raw.startswith("$") and not raw.startswith("$$"):
                inner = raw[1:-1].strip()
                if re.fullmatch(r"[\d,]+(?:\.\d+)?\s*(?:million|billion|k|M|B)?", inner, re.IGNORECASE):
                    continue
                if not re.search(r"[A-Za-z\\=<>^_+\-*/∑∫α-ωΑ-Ω]", inner):
                    continue
            seen_spans.append((m.start(), m.end()))
            core = re.sub(r"\s+", "", raw)
            formulas.append({"raw": raw, "normalized": core})
    return formulas


def _expand_ref_numbers(num_expr: str) -> List[str]:
    """将 '1-3' / '1, 2' / '2(a)' / 'S1' 拆解为规范编号列表。"""
    expr = num_expr.strip().strip("()（）")
    expr = re.sub(r"\s+and\s+|\s*&\s*|、|和", ",", expr, flags=re.IGNORECASE)
    tokens: List[str] = []
    for chunk in re.split(r"[,;]+", expr):
        c = chunk.strip().strip("()（）")
        if not c:
            continue
        # 范围展开如 1-3 或 1–3
        m_range = re.fullmatch(r"([A-Za-z]?)(\d+)\s*[-–—~]\s*([A-Za-z]?)(\d+)", c)
        if m_range and m_range.group(1).upper() == m_range.group(3).upper():
            prefix = m_range.group(1).upper()
            a, b = int(m_range.group(2)), int(m_range.group(4))
            if 0 <= b - a <= 20:
                for n in range(a, b + 1):
                    tokens.append(f"{prefix}{n}")
                continue
        # 规范化 2(a) -> 2a
        c_norm = re.sub(r"\(([a-zA-Z])\)", r"\1", c)
        c_norm = re.sub(r"（([a-zA-Z])）", r"\1", c_norm)
        c_norm = re.sub(r"\s+", "", c_norm)
        if c_norm:
            tokens.append(c_norm.upper() if c_norm.startswith(("s", "S")) else c_norm.lower())
    return tokens


def extract_fig_table_eq_refs(text: str) -> List[Dict[str, str]]:
    """抽取并规范化图表/公式/算法编号（兼容中英文）。"""
    refs: List[Dict[str, str]] = []
    seen_keys: Set[Tuple[str, str]] = set()

    # 英文模式
    en_patterns = [
        ("supp_fig", re.compile(r"\b(?:Supplementary\s+Figs?\.?|Supplementary\s+Figures?|Supp\.?\s+Figs?\.?)\s*\(?([Ss]?\d+[a-zA-Z]?(?:\([a-zA-Z]\))?(?:\s*[-–—,]\s*[Ss]?\d+[a-zA-Z]?)*)\)?", re.IGNORECASE)),
        ("supp_table", re.compile(r"\b(?:Supplementary\s+Tables?|Supp\.?\s+Tables?)\s*\(?([Ss]?\d+[a-zA-Z]?(?:\s*[-–—,]\s*[Ss]?\d+[a-zA-Z]?)*)\)?", re.IGNORECASE)),
        ("fig", re.compile(r"(?<!Supplementary\s)(?<!Supp\.\s)\b(?:Figs?\.?|Figures?)\s*\(?([Ss]?\d+[a-zA-Z]?(?:\([a-zA-Z]\))?(?:\s*(?:[-–—,]|and)\s*[Ss]?\d+[a-zA-Z]?)*)\)?", re.IGNORECASE)),
        ("table", re.compile(r"(?<!Supplementary\s)(?<!Supp\.\s)\b(?:Tables?|Tabs?\.?)\s*\(?([Ss]?\d+[a-zA-Z]?(?:\s*(?:[-–—,]|and)\s*[Ss]?\d+[a-zA-Z]?)*)\)?", re.IGNORECASE)),
        ("eq", re.compile(r"\b(?:Eqs?\.?|Equations?)\s*\(?([Ss]?\d+[a-zA-Z]?(?:\s*(?:[-–—,]|and)\s*[Ss]?\d+[a-zA-Z]?)*)\)?", re.IGNORECASE)),
        ("alg", re.compile(r"\b(?:Algorithms?|Algs?\.?)\s*\(?(\d+[a-zA-Z]?)\)?", re.IGNORECASE)),
    ]

    # 中文模式
    zh_patterns = [
        ("supp_fig", re.compile(r"(?:补充图|附图)\s*[（(]?([Ss]?\d+[a-zA-Z]?(?:[（(][a-zA-Z][）)])?(?:\s*[-–—,~、和]\s*[Ss]?\d+[a-zA-Z]?)*)[）)]?")),
        ("supp_table", re.compile(r"(?:补充表|附表)\s*[（(]?([Ss]?\d+[a-zA-Z]?(?:\s*[-–—,~、和]\s*[Ss]?\d+[a-zA-Z]?)*)[）)]?")),
        ("fig", re.compile(r"(?<![补充附])图\s*[（(]?([Ss]?\d+[a-zA-Z]?(?:[（(][a-zA-Z][）)])?(?:\s*[-–—,~、和]\s*[Ss]?\d+[a-zA-Z]?)*)[）)]?")),
        ("table", re.compile(r"(?<![补充附])表\s*[（(]?([Ss]?\d+[a-zA-Z]?(?:\s*[-–—,~、和]\s*[Ss]?\d+[a-zA-Z]?)*)[）)]?")),
        ("eq", re.compile(r"(?:公式|方程|等式|式)\s*[（(]?([Ss]?\d+[a-zA-Z]?(?:\s*[-–—,~、和]\s*[Ss]?\d+[a-zA-Z]?)*)[）)]?")),
        ("alg", re.compile(r"算法\s*[（(]?(\d+[a-zA-Z]?)[）)]?")),
    ]

    for kind, pat in en_patterns + zh_patterns:
        for m in pat.finditer(text):
            raw = m.group(0).strip()
            nums = _expand_ref_numbers(m.group(1))
            for num in nums:
                # 统一 Supplementary Fig. S1 和 Fig. S1 为可互认 key，同时保留 kind 区分
                eff_kind = "fig" if kind == "supp_fig" and num.startswith("S") else ("table" if kind == "supp_table" and num.startswith("S") else kind)
                key = (eff_kind, num)
                if key not in seen_keys:
                    seen_keys.add(key)
                    refs.append({"kind": eff_kind, "number": num, "key": f"{eff_kind}:{num}", "raw": raw})
    return refs


def extract_citations(text: str) -> Dict[str, Any]:
    """抽取数字方括号引用与作者-年份引用。"""
    numeric_ids: Set[int] = set()
    numeric_raws: List[str] = []

    # 匹配 [1], [1, 2], [3-5], [1, 4–6, 12]
    for m in re.finditer(r"\[(\s*\d+(?:\s*(?:[-–—]|,)\s*\d+)*\s*)\]", text):
        raw = m.group(0)
        inner = m.group(1)
        numeric_raws.append(raw)
        for seg in inner.split(","):
            seg = seg.strip()
            m_rng = re.fullmatch(r"(\d+)\s*[-–—]\s*(\d+)", seg)
            if m_rng:
                a, b = int(m_rng.group(1)), int(m_rng.group(2))
                if 0 <= b - a <= 50:
                    numeric_ids.update(range(a, b + 1))
                else:
                    numeric_ids.add(a)
                    numeric_ids.add(b)
            elif seg.isdigit():
                numeric_ids.add(int(seg))

    author_years: List[Dict[str, str]] = []
    seen_ay: Set[Tuple[str, str]] = set()

    # 形式1: (Smith et al., 2024; Wang & Li, 2023)
    for m in re.finditer(r"[（(]([^()（）]{4,140}?)[）)]", text):
        inner = m.group(1)
        if not re.search(r"\b(?:19|20)\d{2}[a-z]?\b", inner):
            continue
        for chunk in re.split(r"[;；]", inner):
            m_ay = re.search(
                r"([A-Z][A-Za-z\-']{1,30}|[\u4e00-\u9fff]{1,4})(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z\-']+|&\s+[A-Z][A-Za-z\-']+)|等)?\s*[,，]?\s*((?:19|20)\d{2}[a-z]?)",
                chunk.strip(),
            )
            if m_ay:
                author = m_ay.group(1).strip()
                year = m_ay.group(2).strip()
                key = (author.lower(), year)
                if key not in seen_ay:
                    seen_ay.add(key)
                    author_years.append({"author": author, "year": year, "raw": chunk.strip()})

    # 形式2: Smith et al. (2024) / Chen 等 (2023)
    for m in re.finditer(
        r"\b([A-Z][A-Za-z\-']{1,30})(?:\s+et\s+al\.?|\s+and\s+[A-Z][A-Za-z\-']+|\s*&\s*[A-Z][A-Za-z\-']+|\s*等)?\s*[（(]((?:19|20)\d{2}[a-z]?)[）)]",
        text,
    ):
        author, year = m.group(1).strip(), m.group(2).strip()
        if author.lower() in {"figure", "table", "equation", "section", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "in", "by", "from", "since"}:
            continue
        key = (author.lower(), year)
        if key not in seen_ay:
            seen_ay.add(key)
            author_years.append({"author": author, "year": year, "raw": m.group(0).strip()})

    return {
        "numeric_ids": sorted(numeric_ids),
        "numeric_raws": numeric_raws,
        "author_year": author_years,
    }


def _normalize_number_str(raw_num: str) -> str:
    """将千分位与科学计数法规范成可比字符串。"""
    s = raw_num.strip().replace(",", "").replace("−", "-")
    # 科学计数法如 1.5 × 10^-3 -> 1.5e-3
    m_sci = re.fullmatch(
        r"([+-]?\d+(?:\.\d+)?)\s*(?:[×xX*]\s*10\s*\^?\s*\{?\s*([+-]?\d+)\s*\}?|[eE]([+-]?\d+))",
        s,
    )
    if m_sci:
        mant = m_sci.group(1)
        exp = m_sci.group(2) if m_sci.group(2) is not None else m_sci.group(3)
        return f"{mant}e{int(exp)}"
    # 保留小数精度（不合并 0.05 与 0.5，去掉无意义前导 +）
    if s.startswith("+"):
        s = s[1:]
    return s


def extract_numbers_units(text: str) -> List[Dict[str, str]]:
    """
    抽取段落中的关键数字与单位（屏蔽已抽取的公式、数字方括号引用、图表/公式编号与文献年份，减少误报）。
    """
    masked = text
    # 屏蔽公式块
    for f in extract_formulas(text):
        masked = masked.replace(f["raw"], " ")
    # 屏蔽数字引用 [1, 2]
    masked = re.sub(r"\[\s*\d+(?:\s*(?:[-–—]|,)\s*\d+)*\s*\]", " ", masked)
    # 屏蔽图表/公式/算法编号
    for r in extract_fig_table_eq_refs(text):
        masked = masked.replace(r["raw"], " ")
    # 屏蔽章节前缀如 "2.1 Methods" / "1. Introduction"
    masked = re.sub(r"^\s*\d+(?:\.\d+)*\.?\s+(?=[A-Z\u4e00-\u9fff])", " ", masked)
    # 屏蔽作者-年份括号中的年份
    for ay in extract_citations(text)["author_year"]:
        masked = masked.replace(ay["raw"], " ")

    items: List[Dict[str, str]] = []
    seen: Set[Tuple[str, str]] = set()

    # 1. 科学计数法（可选后随单位）
    sci_pat = re.compile(
        rf"([+-]?\d+(?:\.\d+)?\s*(?:[×xX*]\s*10\s*\^?\s*\{{?\s*[+-]?\d+\s*\}}?|[eE][+-]?\d+))(?:\s*(%|％|{KNOWN_UNIT_REGEX}))?"
    )
    occupied: List[Tuple[int, int]] = []

    def _overlaps(a: int, b: int) -> bool:
        return any(not (b <= s or a >= e) for s, e in occupied)

    for m in sci_pat.finditer(masked):
        occupied.append((m.start(), m.end()))
        val = _normalize_number_str(m.group(1))
        unit_raw = (m.group(2) or "").strip()
        unit_canon = UNIT_ALIAS_TO_CANON.get(unit_raw, UNIT_ALIAS_TO_CANON.get(unit_raw.lower(), unit_raw))
        key = (val, unit_canon)
        if key not in seen:
            seen.add(key)
            items.append({"raw": m.group(0).strip(), "value": val, "unit": unit_canon})

    # 2. 普通数值 + 可选单位（支持百分号、物理单位、千分位、小数）
    num_pat = re.compile(
        rf"(?<![A-Za-z0-9_])([+-]?(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?)(?:\s*(%|％|°C|℃|(?<![A-Za-z])(?:{KNOWN_UNIT_REGEX})(?![A-Za-z])))?"
    )
    for m in num_pat.finditer(masked):
        if _overlaps(m.start(), m.end()):
            continue
        raw_num = m.group(1)
        unit_raw = (m.group(2) or "").strip()
        # 避免把常见单个英文单位字母如 'm'/'s'/'g'/'h'/'A'/'L'/'V'/'W'/'K'/'T' 误匹配到紧随其后的普通英文词，
        # 上面的 (?![A-Za-z]) 已防止截断单词，但仍需避免 "1 a" / "2 A" 误当安培，仅当单字母单位紧邻且大小写准确
        if unit_raw in {"a", "s", "m", "g", "h", "l"} and raw_num.isdigit() and len(raw_num) == 1:
            # 对纯中文常见量词或英文冠词不做单字母单位强制
            if unit_raw == "a":
                unit_raw = ""
        val = _normalize_number_str(raw_num)
        unit_canon = UNIT_ALIAS_TO_CANON.get(unit_raw, UNIT_ALIAS_TO_CANON.get(unit_raw.lower(), unit_raw))
        # 对无单位的纯 1 位整数（如 "3 datasets"），仍保留其数值以防漏译，但在校验时允许合理中文写法（如“3”或“三”）
        key = (val, unit_canon)
        if key not in seen:
            seen.add(key)
            items.append({"raw": m.group(0).strip(), "value": val, "unit": unit_canon})

    return items


def extract_relation_cues(text: str, lang_hint: str = "en") -> Dict[str, List[str]]:
    """提取否定、限定、缓和与转折/让步关系线索。"""
    if lang_hint == "zh":
        return {
            "negations": sorted({m.group(0) for m in ZH_NEGATION_RE.finditer(text)}),
            "limiters": sorted({m.group(0) for m in ZH_LIMITER_RE.finditer(text)}),
            "hedges": sorted({m.group(0) for m in ZH_HEDGE_RE.finditer(text)}),
            "contrasts": sorted({m.group(0) for m in ZH_CONTRAST_RE.finditer(text)}),
        }
    return {
        "negations": sorted({m.group(0).lower() for m in EN_NEGATION_RE.finditer(text)}),
        "limiters": sorted({m.group(0).lower() for m in EN_LIMITER_RE.finditer(text)}),
        "hedges": sorted({m.group(0).lower() for m in EN_HEDGE_RE.finditer(text)}),
        "contrasts": sorted({m.group(0).lower() for m in EN_CONTRAST_RE.finditer(text)}),
    }


def extract_protected_tokens(text: str, lang_hint: str = "en") -> Dict[str, Any]:
    return {
        "formulas": extract_formulas(text),
        "figure_table_eq_refs": extract_fig_table_eq_refs(text),
        "citations": extract_citations(text),
        "numbers_units": extract_numbers_units(text),
        "relation_cues": extract_relation_cues(text, lang_hint=lang_hint),
    }


# ---------------------------------------------------------------------------
# 多格式论文与契约解析（prep 核心）
# ---------------------------------------------------------------------------


def extract_output_contract(case_data: Dict[str, Any], task_md: str) -> Dict[str, Any]:
    """动态提取 case_id、output_contract 必填字段、schema 类型、status 枚举及翻译方向。"""
    case_id = str(
        case_data.get("case_id")
        or case_data.get("id")
        or case_data.get("task_id")
        or "unknown-case"
    )

    contract = case_data.get("output_contract")
    if not isinstance(contract, dict):
        contract = case_data.get("output_schema") if isinstance(case_data.get("output_schema"), dict) else {}

    schema = contract.get("schema") if isinstance(contract.get("schema"), dict) else contract
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}

    required_fields: List[str] = []
    for candidate_list in (
        contract.get("required_fields"),
        schema.get("required"),
        case_data.get("required_fields"),
    ):
        if isinstance(candidate_list, list):
            for item in candidate_list:
                if isinstance(item, str) and item.strip() and item not in required_fields:
                    required_fields.append(item.strip())

    # 若未显式给出 required_fields，但 properties 存在，则保留 properties 键作参考
    property_types: Dict[str, str] = {}
    for k, v in properties.items():
        if isinstance(v, dict):
            t = v.get("type")
            if isinstance(t, list) and t:
                property_types[k] = str(t[0])
            elif isinstance(t, str):
                property_types[k] = t

    # 提取 status 枚举
    status_enum: List[str] = []
    for enum_cand in (
        contract.get("status_enum"),
        contract.get("allowed_status"),
        (properties.get("status") or {}).get("enum") if isinstance(properties.get("status"), dict) else None,
        case_data.get("status_enum"),
    ):
        if isinstance(enum_cand, list) and enum_cand:
            status_enum = [str(x) for x in enum_cand]
            break

    # 识别目标翻译方向
    direction = ""
    for key in ("translation_direction", "direction", "language_pair"):
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            direction = val.strip().lower()
            break
    if not direction:
        tgt = str(case_data.get("target_language") or case_data.get("target_lang") or "").lower()
        src = str(case_data.get("source_language") or case_data.get("source_lang") or "").lower()
        if "zh" in tgt or "chinese" in tgt or "中文" in tgt:
            direction = "en->zh"
        elif "en" in tgt or "english" in tgt or "英文" in tgt:
            direction = "zh->en"
        elif "zh" in src or "chinese" in src:
            direction = "zh->en"
    if not direction and task_md:
        if re.search(r"(?:翻译[成为]?中文|译[成为]?中文|英译中|translate\s+.*?\binto\s+chinese)", task_md, re.IGNORECASE):
            direction = "en->zh"
        elif re.search(r"(?:翻译[成为]?英文|译[成为]?英文|中译英|translate\s+.*?\binto\s+english)", task_md, re.IGNORECASE):
            direction = "zh->en"

    # 提取预置术语表（如 case.json 内携带 glossary / terminology）
    preset_glossary: List[Dict[str, Any]] = []
    for gkey in ("glossary", "terminology", "locked_terms", "term_table"):
        raw_g = case_data.get(gkey)
        if isinstance(raw_g, list):
            for entry in raw_g:
                if isinstance(entry, dict) and (entry.get("source_term") or entry.get("source") or entry.get("en")):
                    preset_glossary.append(_normalize_glossary_entry(entry, default_locked=True))
        elif isinstance(raw_g, dict):
            for src_t, tgt_t in raw_g.items():
                if isinstance(tgt_t, str):
                    preset_glossary.append(
                        _normalize_glossary_entry(
                            {"source_term": src_t, "target_term": tgt_t, "locked": True},
                            default_locked=True,
                        )
                    )

    return {
        "case_id": case_id,
        "required_fields": required_fields,
        "property_types": property_types,
        "status_enum": status_enum,
        "translation_direction": direction or "auto",
        "preset_glossary": preset_glossary,
        "raw_contract": contract,
    }


def _normalize_glossary_entry(entry: Dict[str, Any], default_locked: bool = True) -> Dict[str, Any]:
    src = str(entry.get("source_term") or entry.get("source") or entry.get("term") or entry.get("en") or "").strip()
    tgt = str(entry.get("target_term") or entry.get("target") or entry.get("translation") or entry.get("zh") or "").strip()
    abbr = str(entry.get("abbreviation") or entry.get("abbr") or "").strip()
    aliases = entry.get("aliases") if isinstance(entry.get("aliases"), list) else []
    allowed = entry.get("allowed_variants") if isinstance(entry.get("allowed_variants"), list) else []
    forbidden = entry.get("forbidden_translations") if isinstance(entry.get("forbidden_translations"), list) else []
    return {
        "term_id": str(entry.get("term_id") or "").strip(),
        "source_term": src,
        "target_term": tgt,
        "abbreviation": abbr,
        "aliases": [str(x).strip() for x in aliases if str(x).strip()],
        "allowed_variants": [str(x).strip() for x in allowed if str(x).strip()],
        "forbidden_translations": [str(x).strip() for x in forbidden if str(x).strip()],
        "locked": bool(entry.get("locked", default_locked)),
        "keep_original": bool(entry.get("keep_original", False)),
        "note": str(entry.get("note") or entry.get("rationale") or "").strip(),
    }


def _classify_block(text: str, current_section: str, is_first_block: bool) -> Tuple[str, str]:
    """根据内容判定段落类型与最新章节名。"""
    stripped = text.strip()
    first_line = stripped.splitlines()[0].strip()

    # Markdown 标题
    m_md = re.match(r"^(#{1,6})\s+(.+)$", first_line)
    if m_md:
        level = len(m_md.group(1))
        title_text = m_md.group(2).strip()
        if level == 1 and is_first_block:
            return "title", "Title"
        return "heading", title_text

    # LaTeX 章节标题
    m_tex = re.match(r"^\\(?:sub)*section\*?\{(.+?)\}", first_line)
    if m_tex:
        return "heading", m_tex.group(1).strip()

    # 独立章节名如 Abstract / Introduction / 1. Methods / Conclusion / References
    if len(stripped) <= 90 and "\n" not in stripped:
        if re.fullmatch(
            r"(?:Abstract|Summary|Introduction|Background|Related\s+Work|Methods?|Methodology|"
            r"Materials\s+and\s+Methods|Experiments?|Experimental\s+Setup|Results?|Discussion|"
            r"Results\s+and\s+Discussion|Conclusions?|Conclusion|Acknowledgments?|References|"
            r"摘要|引言|方法|实验|结果|讨论|结论|参考文献|"
            r"\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z0-9\s,\-:&/]{2,70})",
            stripped,
            re.IGNORECASE,
        ):
            return "heading", stripped

    # 图注 / 表注
    if re.match(r"^(?:Supplementary\s+)?(?:Fig\.?|Figure|图|补充图|附图)\s*[Ss]?\d+", stripped, re.IGNORECASE):
        m_cap = re.match(r"^((?:Supplementary\s+)?(?:Fig\.?|Figure|图|补充图|附图)\s*[Ss]?\d+[a-zA-Z]?)", stripped, re.IGNORECASE)
        sec = f"{m_cap.group(1)} Caption" if m_cap else "Figure Caption"
        return "figure_caption", sec

    if re.match(r"^(?:Supplementary\s+)?(?:Table|Tab\.?|表|补充表|附表)\s*[Ss]?\d+", stripped, re.IGNORECASE):
        m_tab = re.match(r"^((?:Supplementary\s+)?(?:Table|Tab\.?|表|补充表|附表)\s*[Ss]?\d+[a-zA-Z]?)", stripped, re.IGNORECASE)
        sec = f"{m_tab.group(1)} Caption" if m_tab else "Table Caption"
        return "table_caption", sec

    # 独立公式块
    if (stripped.startswith("$$") and stripped.endswith("$$")) or stripped.startswith("\\begin{equation}"):
        return "equation", current_section

    # Markdown 表格块
    if "|" in first_line and len(stripped.splitlines()) >= 2 and re.search(r"\|?\s*:?-{3,}:?\s*\|", stripped.splitlines()[1]):
        return "table", current_section

    # 参考文献条目
    if current_section.lower().startswith(("reference", "参考文献")) or re.match(r"^\[\d+\]\s+[A-Z]", stripped):
        return "reference", "References"

    if current_section.lower().startswith(("abstract", "摘要")):
        return "abstract", current_section

    if is_first_block and len(stripped) <= 220 and not stripped.endswith("."):
        return "title", "Title"

    return "paragraph", current_section


def _dehyphenate_lines(text: str) -> str:
    """合并行末英文连字符断词，同时保留真实复合词连字符。"""
    return re.sub(r"([A-Za-z]{2,})-\n([a-z]{2,})", r"\1\2", text)


def _parse_markdown_or_text(raw_text: str, source_name: str) -> List[Dict[str, Any]]:
    """将 Markdown/TXT/LaTeX 切分为带章节、页码与跨页线索的有序段落。"""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    text = _dehyphenate_lines(text)

    # 检测分页符 \f 或显式页标记 --- Page N --- / [Page N]
    page_chunks = re.split(
        r"\f|^(?:---+\s*Page\s*(\d+)\s*---+|\[\s*Page\s*(\d+)\s*\])$",
        text,
        flags=re.MULTILINE,
    )
    pages: List[Tuple[Optional[int], str]] = []
    if len(page_chunks) == 1:
        pages.append((None, text))
    else:
        cur_page = 1
        idx = 0
        while idx < len(page_chunks):
            chunk = page_chunks[idx]
            if chunk and chunk.strip():
                pages.append((cur_page, chunk))
            # 检查后面两个捕获组（若由页标记正则触发）
            if idx + 2 < len(page_chunks):
                p1, p2 = page_chunks[idx + 1], page_chunks[idx + 2]
                if p1 and p1.isdigit():
                    cur_page = int(p1)
                elif p2 and p2.isdigit():
                    cur_page = int(p2)
                else:
                    cur_page += 1
                idx += 3
            else:
                cur_page += 1
                idx += 1

    blocks: List[Dict[str, Any]] = []
    current_section = "Body"
    prev_ended_incomplete = False
    prev_page: Optional[int] = None

    for page_num, page_text in pages:
        # 按空行切块，同时保护行间公式块与 Markdown 表格块
        raw_blocks = [b.strip() for b in re.split(r"\n\s*\n+", page_text) if b.strip()]
        for raw_block in raw_blocks:
            # 跳过纯水平分割线
            if re.fullmatch(r"[-*_]{3,}", raw_block):
                continue

            # 若块首行是 Markdown 标题且后面紧跟正文行（未空行分隔），拆分为标题 + 正文
            lines = raw_block.splitlines()
            sub_chunks: List[str] = []
            if len(lines) > 1 and re.match(r"^#{1,6}\s+", lines[0].strip()):
                sub_chunks.append(lines[0].strip())
                rest = "\n".join(lines[1:]).strip()
                if rest:
                    sub_chunks.append(rest)
            else:
                sub_chunks.append(raw_block)

            for chunk in sub_chunks:
                is_first = len(blocks) == 0
                block_type, sec_label = _classify_block(chunk, current_section, is_first)
                if block_type == "heading":
                    current_section = sec_label
                    # 章节标题保留为可译段落，避免漏译节标题
                    clean_text = re.sub(r"^#{1,6}\s+", "", chunk).strip()
                elif block_type == "title":
                    current_section = "Title"
                    clean_text = re.sub(r"^#{1,6}\s+", "", chunk).strip()
                else:
                    # 非表格、非公式块合并段内软换行
                    if block_type in {"table", "equation"}:
                        clean_text = chunk.strip()
                    else:
                        clean_text = clean_inline_ws(re.sub(r"\s*\n\s*", " ", chunk))

                if not clean_text:
                    continue

                cross_page_hint = bool(
                    prev_ended_incomplete
                    and page_num is not None
                    and prev_page is not None
                    and page_num > prev_page
                    and block_type in {"paragraph", "abstract"}
                )

                blocks.append(
                    {
                        "source_file": source_name,
                        "source_pid": "",
                        "section": sec_label if block_type in {"title", "heading", "figure_caption", "table_caption", "reference"} else current_section,
                        "block_type": block_type,
                        "page": page_num,
                        "cross_page_hint": cross_page_hint,
                        "source_text": clean_text,
                    }
                )
                prev_ended_incomplete = (
                    block_type in {"paragraph", "abstract"}
                    and not re.search(r"[.!?:;。！？；\"'”’\)\]]$", clean_text)
                )
                prev_page = page_num

    return blocks


def _parse_xml_or_html(raw_text: str, source_name: str) -> List[Dict[str, Any]]:
    """解析 JATS XML 或 HTML 论文段落；XML 解析失败则回退到去标签分段。"""
    blocks: List[Dict[str, Any]] = []
    try:
        root = ET.fromstring(raw_text)
    except ET.ParseError:
        # 回退到轻量 HTML 分段
        stripped = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", raw_text)
        stripped = re.sub(r"(?i)</?(?:p|div|h[1-6]|li|tr|section|article|caption|br)\b[^>]*>", "\n\n", stripped)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        return _parse_markdown_or_text(stripped, source_name)

    def _local_tag(elem: ET.Element) -> str:
        return elem.tag.split("}")[-1].lower()

    def _elem_text(elem: ET.Element) -> str:
        return clean_inline_ws("".join(elem.itertext()))

    current_section = "Body"

    def _walk(node: ET.Element, sec: str) -> None:
        nonlocal current_section
        tag = _local_tag(node)
        if tag in {"article-title", "title"}:
            txt = _elem_text(node)
            if txt:
                if tag == "article-title":
                    blocks.append({
                        "source_file": source_name, "source_pid": node.attrib.get("id", ""),
                        "section": "Title", "block_type": "title", "page": None,
                        "cross_page_hint": False, "source_text": txt,
                    })
                else:
                    current_section = txt
                    blocks.append({
                        "source_file": source_name, "source_pid": node.attrib.get("id", ""),
                        "section": txt, "block_type": "heading", "page": None,
                        "cross_page_hint": False, "source_text": txt,
                    })
            return
        if tag == "abstract":
            for child in node:
                _walk(child, "Abstract")
            return
        if tag in {"fig", "table-wrap"}:
            label = ""
            cap_text = ""
            for child in node:
                ct = _local_tag(child)
                if ct == "label":
                    label = _elem_text(child)
                elif ct == "caption":
                    cap_text = _elem_text(child)
            full_cap = clean_inline_ws(f"{label} {cap_text}")
            if full_cap:
                btype = "figure_caption" if tag == "fig" else "table_caption"
                blocks.append({
                    "source_file": source_name, "source_pid": node.attrib.get("id", ""),
                    "section": f"{label or tag} Caption", "block_type": btype, "page": None,
                    "cross_page_hint": False, "source_text": full_cap,
                })
            return
        if tag == "p":
            txt = _elem_text(node)
            if txt:
                btype = "abstract" if sec == "Abstract" else "paragraph"
                blocks.append({
                    "source_file": source_name, "source_pid": node.attrib.get("id", ""),
                    "section": sec or current_section, "block_type": btype, "page": None,
                    "cross_page_hint": False, "source_text": txt,
                })
            return
        for child in node:
            _walk(child, sec)

    _walk(root, "Body")
    if not blocks:
        full_txt = clean_inline_ws("".join(root.itertext()))
        if full_txt:
            return _parse_markdown_or_text(full_txt, source_name)
    return blocks


def _parse_json_paper(data: Any, source_name: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """解析结构化论文 JSON 或术语表 JSON，返回 (blocks, extra_glossary)。"""
    blocks: List[Dict[str, Any]] = []
    extra_glossary: List[Dict[str, Any]] = []

    if isinstance(data, list):
        # 判断是否是术语表
        if data and all(isinstance(x, dict) and ("source_term" in x or "target_term" in x) for x in data[:3]):
            for x in data:
                extra_glossary.append(_normalize_glossary_entry(x, default_locked=True))
            return blocks, extra_glossary
        # 段落列表
        for idx, item in enumerate(data):
            if isinstance(item, str) and item.strip():
                blocks.append({
                    "source_file": source_name, "source_pid": f"S{idx+1}",
                    "section": "Body", "block_type": "paragraph", "page": None,
                    "cross_page_hint": False, "source_text": clean_inline_ws(item),
                })
            elif isinstance(item, dict):
                txt = str(item.get("source_text") or item.get("text") or item.get("content") or "").strip()
                if txt:
                    blocks.append({
                        "source_file": source_name,
                        "source_pid": str(item.get("paragraph_id") or item.get("id") or ""),
                        "section": str(item.get("section") or "Body"),
                        "block_type": str(item.get("block_type") or item.get("type") or "paragraph"),
                        "page": item.get("page"),
                        "cross_page_hint": bool(item.get("cross_page_hint", False)),
                        "source_text": clean_inline_ws(txt),
                    })
        return blocks, extra_glossary

    if not isinstance(data, dict):
        return blocks, extra_glossary

    # 检查内嵌术语表
    for gkey in ("glossary", "terminology", "terms"):
        if isinstance(data.get(gkey), list):
            for x in data[gkey]:
                if isinstance(x, dict) and (x.get("source_term") or x.get("source")):
                    extra_glossary.append(_normalize_glossary_entry(x, default_locked=True))

    if isinstance(data.get("title"), str) and data["title"].strip():
        blocks.append({
            "source_file": source_name, "source_pid": "TITLE", "section": "Title",
            "block_type": "title", "page": 1, "cross_page_hint": False,
            "source_text": clean_inline_ws(data["title"]),
        })
    if isinstance(data.get("abstract"), str) and data["abstract"].strip():
        blocks.append({
            "source_file": source_name, "source_pid": "ABS", "section": "Abstract",
            "block_type": "abstract", "page": 1, "cross_page_hint": False,
            "source_text": clean_inline_ws(data["abstract"]),
        })

    if isinstance(data.get("paragraphs"), list):
        sub_blocks, _ = _parse_json_paper(data["paragraphs"], source_name)
        blocks.extend(sub_blocks)

    if isinstance(data.get("sections"), list):
        for sec in data["sections"]:
            if not isinstance(sec, dict):
                continue
            sec_title = str(sec.get("title") or sec.get("heading") or sec.get("name") or "Section").strip()
            if sec_title:
                blocks.append({
                    "source_file": source_name, "source_pid": str(sec.get("id") or ""),
                    "section": sec_title, "block_type": "heading", "page": sec.get("page"),
                    "cross_page_hint": False, "source_text": sec_title,
                })
            sec_paras = sec.get("paragraphs")
            if isinstance(sec_paras, list):
                for p in sec_paras:
                    if isinstance(p, str) and p.strip():
                        blocks.append({
                            "source_file": source_name, "source_pid": "", "section": sec_title,
                            "block_type": "paragraph", "page": sec.get("page"),
                            "cross_page_hint": False, "source_text": clean_inline_ws(p),
                        })
                    elif isinstance(p, dict):
                        txt = str(p.get("source_text") or p.get("text") or p.get("content") or "").strip()
                        if txt:
                            blocks.append({
                                "source_file": source_name, "source_pid": str(p.get("paragraph_id") or p.get("id") or ""),
                                "section": str(p.get("section") or sec_title),
                                "block_type": str(p.get("block_type") or "paragraph"),
                                "page": p.get("page", sec.get("page")),
                                "cross_page_hint": False,
                                "source_text": clean_inline_ws(txt),
                            })
            elif isinstance(sec.get("text"), str) and sec["text"].strip():
                for b in _parse_markdown_or_text(sec["text"], source_name):
                    b["section"] = sec_title
                    blocks.append(b)

    for cap_key, btype in (("figures", "figure_caption"), ("tables", "table_caption")):
        if isinstance(data.get(cap_key), list):
            for item in data[cap_key]:
                if isinstance(item, dict):
                    txt = str(item.get("caption") or item.get("text") or "").strip()
                    label = str(item.get("label") or item.get("id") or "").strip()
                    full = clean_inline_ws(f"{label} {txt}") if label and not txt.startswith(label) else clean_inline_ws(txt)
                    if full:
                        blocks.append({
                            "source_file": source_name, "source_pid": label,
                            "section": f"{label or cap_key} Caption", "block_type": btype,
                            "page": item.get("page"), "cross_page_hint": False, "source_text": full,
                        })

    # 若上述结构化键均无正文，尝试常见整篇文本字段
    if not blocks:
        for tkey in ("source_text", "paper_text", "full_text", "content", "text", "body", "manuscript"):
            val = data.get(tkey)
            if isinstance(val, str) and val.strip():
                blocks.extend(_parse_markdown_or_text(val, source_name))
                break

    return blocks, extra_glossary


def _extract_pdf_gracefully(pdf_path: Path, source_name: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    优雅尝试从 PDF 提取文字层（带双栏排序启发式）。
    工具缺失或扫描件无文字层时诚实记录警告，绝不编造文本。
    """
    warnings: List[str] = []
    page_texts: List[Tuple[int, str]] = []
    used_tool: Optional[str] = None

    # 优先尝试 PyMuPDF (fitz) 并处理双栏阅读顺序
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        used_tool = "pymupdf"
        for pno in range(len(doc)):
            page = doc[pno]
            width = float(page.rect.width or 600.0)
            raw_blocks = page.get_text("blocks") or []
            text_blocks = [b for b in raw_blocks if len(b) >= 5 and isinstance(b[4], str) and b[4].strip()]
            # 双栏启发式：区分跨栏块、左栏块、右栏块
            mid = width * 0.5
            wide_blocks = []
            left_blocks = []
            right_blocks = []
            for b in text_blocks:
                x0, y0, x1, y1, txt = float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4])
                if (x1 - x0) > width * 0.58 and x0 < mid < x1:
                    wide_blocks.append((y0, x0, txt))
                elif (x0 + x1) * 0.5 < mid:
                    left_blocks.append((y0, x0, txt))
                else:
                    right_blocks.append((y0, x0, txt))
            if len(left_blocks) >= 2 and len(right_blocks) >= 2:
                ordered = sorted(wide_blocks) + sorted(left_blocks) + sorted(right_blocks)
            else:
                ordered = sorted([(float(b[1]), float(b[0]), str(b[4])) for b in text_blocks])
            joined = "\n\n".join(item[2].strip() for item in ordered if item[2].strip())
            page_texts.append((pno + 1, joined))
        doc.close()
    except Exception:
        page_texts = []

    # 备选 2: pdfplumber
    if not page_texts:
        try:
            import pdfplumber  # type: ignore

            with pdfplumber.open(str(pdf_path)) as pdf:
                used_tool = "pdfplumber"
                for pno, page in enumerate(pdf.pages, start=1):
                    page_texts.append((pno, (page.extract_text() or "").strip()))
        except Exception:
            page_texts = []

    # 备选 3: pypdf
    if not page_texts:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(pdf_path))
            used_tool = "pypdf"
            for pno, page in enumerate(reader.pages, start=1):
                page_texts.append((pno, (page.extract_text() or "").strip()))
        except Exception:
            page_texts = []

    # 备选 4: pdftotext CLI
    if not page_texts and shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                used_tool = "pdftotext"
                for pno, chunk in enumerate(proc.stdout.split("\f"), start=1):
                    if chunk.strip():
                        page_texts.append((pno, chunk.strip()))
        except Exception:
            page_texts = []

    if used_tool is None:
        warnings.append(f"pdf_tool_unavailable:{source_name}（未检测到 pymupdf/pdfplumber/pypdf/pdftotext 或 PDF 文件已损坏）")
        return [], warnings

    total_chars = sum(len(re.sub(r"\s+", "", t)) for _, t in page_texts)
    if not page_texts or total_chars < 30:
        warnings.append(f"pdf_missing_text_layer:{source_name}（工具={used_tool}，有效字符仅 {total_chars}，疑似纯扫描件/无文字层）")
        return [], warnings

    combined = "\f".join(t for _, t in page_texts)
    blocks = _parse_markdown_or_text(combined, source_name)
    # 校验低质量乱码比例
    replacement_chars = combined.count("\ufffd")
    if replacement_chars > max(5, int(total_chars * 0.05)):
        warnings.append(f"pdf_low_quality_encoding:{source_name}（检测到 {replacement_chars} 处乱码字符，建议人工复核）")
    return blocks, warnings


# ---------------------------------------------------------------------------
# 候选领域术语自动扫描
# ---------------------------------------------------------------------------


def extract_candidate_glossary(
    paragraphs: List[Dict[str, Any]],
    preset_glossary: List[Dict[str, Any]],
    max_candidates: int = 35,
) -> List[Dict[str, Any]]:
    """
    自动抽取：
      1. 预置锁定术语（最高优先级）
      2. Full Term (ABBR) 显式缩写定义对
      3. 跨章节高频多词学术短语（2–3 词）与高频专有缩略词
    """
    candidates: Dict[str, Dict[str, Any]] = {}

    def _register(
        term: str,
        *,
        abbr: str = "",
        target: str = "",
        locked: bool = False,
        source_kind: str = "auto",
        note: str = "",
        aliases: Optional[List[str]] = None,
        allowed: Optional[List[str]] = None,
        forbidden: Optional[List[str]] = None,
    ) -> None:
        key = term.lower().strip()
        if not key or len(key) < 2:
            return
        if key not in candidates:
            candidates[key] = {
                "term_id": "",
                "source_term": term.strip(),
                "target_term": target.strip(),
                "abbreviation": abbr.strip(),
                "aliases": list(aliases or []),
                "allowed_variants": list(allowed or []),
                "forbidden_translations": list(forbidden or []),
                "locked": locked,
                "keep_original": False,
                "source_kind": source_kind,
                "note": note,
                "occurrence_count": 0,
                "sections": [],
                "evidence_paragraphs": [],
            }
        else:
            existing = candidates[key]
            if abbr and not existing["abbreviation"]:
                existing["abbreviation"] = abbr.strip()
            if target and not existing["target_term"]:
                existing["target_term"] = target.strip()
            if locked:
                existing["locked"] = True
                existing["source_kind"] = "preset"

    # 1. 载入预置术语
    for entry in preset_glossary:
        if entry.get("source_term"):
            _register(
                entry["source_term"],
                abbr=entry.get("abbreviation", ""),
                target=entry.get("target_term", ""),
                locked=bool(entry.get("locked", True)),
                source_kind="preset",
                note=entry.get("note", "来自输入预置术语表"),
                aliases=entry.get("aliases"),
                allowed=entry.get("allowed_variants"),
                forbidden=entry.get("forbidden_translations"),
            )

    # 2. 扫描 Full Term (ABBR) 模式
    abbr_pair_re = re.compile(r"\b([A-Za-z][A-Za-z\-]+(?:\s+[A-Za-z][A-Za-z\-]+){1,4})\s*\(([A-Z][A-Z0-9\-]{1,7})\)")
    phrase_counter: collections.Counter[str] = collections.Counter()
    phrase_canonical: Dict[str, str] = {}
    acronym_counter: collections.Counter[str] = collections.Counter()

    for p in paragraphs:
        txt = p["source_text"]
        for m in abbr_pair_re.finditer(txt):
            full_raw = m.group(1).strip()
            abbr = m.group(2).strip()
            if abbr in NON_TERM_ACRONYMS:
                continue
            # 去掉前导停用词（如 "a graph neural network" -> "graph neural network"）
            words = full_raw.split()
            while words and words[0].lower() in EN_STOPWORDS:
                words.pop(0)
            if len(words) >= 2:
                # 若首字母与缩写长度接近，进一步截断无关前导词
                if len(words) > len(abbr) and len(abbr) >= 2:
                    initials = "".join(w[0].upper() for w in words[-len(abbr):])
                    if initials == abbr.upper():
                        words = words[-len(abbr):]
                full_term = " ".join(words)
                _register(
                    full_term,
                    abbr=abbr,
                    source_kind="abbr_definition",
                    note=f"原文显式定义缩写 ({abbr})",
                    aliases=[abbr, f"{abbr}s"],
                )

        # 收集英文 bigram / trigram 学术名词短语
        raw_tokens = re.findall(r"[A-Za-z][A-Za-z0-9\-]{1,}", txt)
        for n in (2, 3):
            for i in range(len(raw_tokens) - n + 1):
                gram = raw_tokens[i : i + n]
                lows = [w.lower() for w in gram]
                if lows[0] in EN_STOPWORDS or lows[-1] in EN_STOPWORDS:
                    continue
                if any(len(w) <= 1 for w in lows):
                    continue
                if all(w.isdigit() for w in lows):
                    continue
                # 排除含大量常见动词/连词的短语
                if sum(1 for w in lows if w in EN_STOPWORDS) > 0:
                    continue
                key = " ".join(lows)
                phrase_counter[key] += 1
                if key not in phrase_canonical:
                    phrase_canonical[key] = " ".join(gram)

        # 独立全大写缩略词
        for ac in re.findall(r"\b([A-Z]{2,7}(?:-[A-Z0-9]{1,4})?)\b", txt):
            if ac not in NON_TERM_ACRONYMS:
                acronym_counter[ac] += 1

    # 录入高频多词短语（出现 >= 2 次）
    for key, cnt in phrase_counter.most_common(60):
        if cnt >= 2 and key not in candidates:
            _register(
                phrase_canonical[key],
                source_kind="frequent_phrase",
                note=f"高频领域短语（全文出现 {cnt} 次）",
            )

    # 录入未归属全称的高频独立缩略词（出现 >= 2 次）
    known_abbrs = {v["abbreviation"].upper() for v in candidates.values() if v.get("abbreviation")}
    for ac, cnt in acronym_counter.most_common(30):
        if cnt >= 2 and ac.upper() not in known_abbrs and ac.lower() not in candidates:
            _register(
                ac,
                abbr=ac,
                source_kind="acronym",
                note=f"高频缩写术语（全文出现 {cnt} 次）",
            )

    # 3. 回扫全篇统计每条术语的精确频次、跨节分布与证据段号
    for entry in candidates.values():
        src = entry["source_term"]
        abbr = entry["abbreviation"]
        pat = _compile_source_term_regex(src, [abbr] if abbr else [])
        secs: List[str] = []
        pids: List[str] = []
        occ = 0
        for p in paragraphs:
            matches = pat.findall(p["source_text"])
            if matches:
                occ += len(matches)
                pids.append(p["paragraph_id"])
                if p["section"] not in secs:
                    secs.append(p["section"])
        entry["occurrence_count"] = occ
        entry["sections"] = secs
        entry["evidence_paragraphs"] = pids

    # 排序：预置 > 显式缩写对 > 跨多节高频 > 普通高频
    def _sort_key(item: Dict[str, Any]) -> Tuple[int, int, int, str]:
        prio = {"preset": 3, "abbr_definition": 2, "frequent_phrase": 1, "acronym": 0}.get(item["source_kind"], 0)
        return (-prio, -len(item["sections"]), -item["occurrence_count"], item["source_term"].lower())

    ordered = [c for c in candidates.values() if c["source_kind"] == "preset" or c["occurrence_count"] >= 1]
    ordered.sort(key=_sort_key)
    selected = ordered[:max_candidates]
    for idx, item in enumerate(selected, start=1):
        if not item["term_id"]:
            item["term_id"] = f"T{idx:03d}"
    return selected


def _compile_source_term_regex(source_term: str, aliases: Sequence[str] = ()) -> re.Pattern[str]:
    """构建支持英文词边界、常见复数形态与中文子串匹配的源术语正则。"""
    variants: List[str] = []
    for raw in [source_term, *aliases]:
        t = raw.strip()
        if not t:
            continue
        if re.search(r"[\u4e00-\u9fff]", t):
            variants.append(re.escape(t))
        else:
            esc = re.escape(t)
            # 兼容空格/连字符小差异以及英文复数 s/es
            esc = esc.replace(r"\ ", r"[\s\-]+")
            if re.search(r"[A-Za-z]$", t):
                variants.append(rf"(?<![A-Za-z0-9]){esc}(?:e?s)?(?![A-Za-z0-9])")
            else:
                variants.append(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])")
    if not variants:
        return re.compile(r"(?!)")
    variants.sort(key=len, reverse=True)
    return re.compile("|".join(variants), re.IGNORECASE)


# ---------------------------------------------------------------------------
# 子命令 1：prep
# ---------------------------------------------------------------------------


def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    ingest_warnings: List[str] = []
    case_data: Dict[str, Any] = {}
    task_md = ""

    if not input_dir.exists():
        ingest_warnings.append(f"input_dir_not_found:{input_dir}")
    else:
        case_path = input_dir / "case.json"
        if case_path.exists():
            parsed_case, err = read_json_safe(case_path)
            if err or not isinstance(parsed_case, dict):
                ingest_warnings.append(f"corrupt_case_json:{err or 'root_not_object'}")
            else:
                case_data = parsed_case
        else:
            ingest_warnings.append("missing_case_json")

        task_path = input_dir / "task.md"
        if task_path.exists():
            t_txt, t_err = read_text_safe(task_path)
            if t_err:
                ingest_warnings.append(f"unreadable_task_md:{t_err}")
            elif t_txt:
                task_md = t_txt

    contract_info = extract_output_contract(case_data, task_md)
    preset_glossary: List[Dict[str, Any]] = list(contract_info["preset_glossary"])

    # 发现并解析输入材料
    raw_blocks: List[Dict[str, Any]] = []
    source_files: List[str] = []

    if input_dir.exists():
        all_files = sorted(
            p for p in input_dir.rglob("*")
            if p.is_file() and not any(part.startswith(".") for part in p.relative_to(input_dir).parts)
        )
        for fpath in all_files:
            rel = str(fpath.relative_to(input_dir)).replace("\\", "/")
            if rel in {"case.json", "task.md"}:
                continue
            ext = fpath.suffix.lower()
            if ext == ".pdf":
                source_files.append(rel)
                pdf_blocks, pdf_warns = _extract_pdf_gracefully(fpath, rel)
                raw_blocks.extend(pdf_blocks)
                ingest_warnings.extend(pdf_warns)
            elif ext == ".json":
                parsed, err = read_json_safe(fpath)
                if err:
                    ingest_warnings.append(f"unreadable_json:{rel}:{err}")
                    continue
                j_blocks, j_gloss = _parse_json_paper(parsed, rel)
                if j_gloss:
                    preset_glossary.extend(j_gloss)
                if j_blocks:
                    source_files.append(rel)
                    raw_blocks.extend(j_blocks)
            elif ext in {".xml", ".jats", ".html", ".htm"}:
                txt, err = read_text_safe(fpath)
                if err or txt is None:
                    ingest_warnings.append(f"unreadable_file:{rel}:{err}")
                    continue
                source_files.append(rel)
                raw_blocks.extend(_parse_xml_or_html(txt, rel))
            elif ext in SUPPORTED_TEXT_EXTS:
                txt, err = read_text_safe(fpath)
                if err or txt is None:
                    ingest_warnings.append(f"unreadable_file:{rel}:{err}")
                    continue
                source_files.append(rel)
                raw_blocks.extend(_parse_markdown_or_text(txt, rel))
            else:
                ingest_warnings.append(f"unsupported_file_skipped:{rel}")

    # 若外部材料无正文，尝试从 case.json 内嵌字段解析
    if not raw_blocks and case_data:
        embedded_blocks, embedded_gloss = _parse_json_paper(case_data, "case.json")
        if embedded_gloss:
            preset_glossary.extend(embedded_gloss)
        if embedded_blocks:
            source_files.append("case.json")
            raw_blocks.extend(embedded_blocks)

    # 若依然无正文，尝试从 task.md 中提取显式待译块
    if not raw_blocks and task_md.strip():
        m_emb = re.search(
            r"(?im)^##+\s*(?:source|paper|text\s+to\s+translate|原文|待译文献).*?\n([\s\S]+)$",
            task_md,
        )
        if m_emb and len(m_emb.group(1).strip()) >= 40:
            source_files.append("task.md")
            raw_blocks.extend(_parse_markdown_or_text(m_emb.group(1).strip(), "task.md"))

    # 汇总全文语言特征
    full_text = "\n".join(b["source_text"] for b in raw_blocks)
    lang_profile = detect_language_profile(full_text)
    direction = (
        contract_info["translation_direction"]
        if contract_info["translation_direction"] != "auto"
        else lang_profile["default_direction"]
    )
    src_lang = "zh" if direction.startswith("zh") else "en"

    # 构建带精确 paragraph_id、句界与保护清单的段落索引
    paragraphs: List[Dict[str, Any]] = []
    total_formulas = 0
    total_refs = 0
    total_cites = 0
    total_nums = 0
    cross_page_count = 0

    for idx, blk in enumerate(raw_blocks, start=1):
        pid = f"P{idx:03d}"
        sentences = split_sentences(blk["source_text"])
        protected = extract_protected_tokens(blk["source_text"], lang_hint=src_lang)
        total_formulas += len(protected["formulas"])
        total_refs += len(protected["figure_table_eq_refs"])
        total_cites += len(protected["citations"]["numeric_ids"]) + len(protected["citations"]["author_year"])
        total_nums += len(protected["numbers_units"])
        if blk.get("cross_page_hint"):
            cross_page_count += 1

        paragraphs.append(
            {
                "paragraph_id": pid,
                "order": idx,
                "source_pid": blk.get("source_pid", ""),
                "source_file": blk.get("source_file", ""),
                "section": blk.get("section", "Body"),
                "block_type": blk.get("block_type", "paragraph"),
                "page": blk.get("page"),
                "cross_page_hint": bool(blk.get("cross_page_hint", False)),
                "source_text": blk["source_text"],
                "char_count": len(blk["source_text"]),
                "sentence_count": len(sentences),
                "sentences": sentences,
                "protected_tokens": protected,
            }
        )

    ingest_status = "ok" if paragraphs else "empty_or_unreadable"
    if not paragraphs:
        ingest_warnings.append("no_translatable_paragraphs_found")

    candidate_glossary = extract_candidate_glossary(paragraphs, preset_glossary)

    case_brief = {
        "generated_at": utc_now_iso(),
        "case_id": contract_info["case_id"],
        "ingest_status": ingest_status,
        "translation_direction": direction,
        "language_profile": lang_profile,
        "source_files": source_files,
        "ingest_warnings": ingest_warnings,
        "output_contract": {
            "required_fields": contract_info["required_fields"],
            "property_types": contract_info["property_types"],
            "status_enum": contract_info["status_enum"],
        },
        "stats": {
            "paragraph_count": len(paragraphs),
            "section_count": len({p["section"] for p in paragraphs}),
            "candidate_term_count": len(candidate_glossary),
            "preset_term_count": sum(1 for t in candidate_glossary if t["source_kind"] == "preset"),
            "formula_count": total_formulas,
            "fig_table_eq_ref_count": total_refs,
            "citation_count": total_cites,
            "number_unit_count": total_nums,
            "cross_page_hint_count": cross_page_count,
        },
    }

    work_index = {
        "case_id": contract_info["case_id"],
        "translation_direction": direction,
        "ingest_status": ingest_status,
        "paragraphs": paragraphs,
        "candidate_glossary": candidate_glossary,
    }

    # 生成可编辑骨架 draft.template.json
    draft_template = {
        "case_id": contract_info["case_id"],
        "translation_direction": direction,
        "glossary": [
            {
                "term_id": t["term_id"],
                "source_term": t["source_term"],
                "target_term": t["target_term"],
                "abbreviation": t["abbreviation"],
                "aliases": t["aliases"],
                "allowed_variants": t["allowed_variants"],
                "forbidden_translations": t["forbidden_translations"],
                "locked": bool(t["locked"] or t["source_kind"] in {"preset", "abbr_definition"} or len(t["sections"]) >= 2),
                "keep_original": t["keep_original"],
                "note": t["note"],
            }
            for t in candidate_glossary[:20]
        ],
        "paragraphs": [
            {
                "paragraph_id": p["paragraph_id"],
                "section": p["section"],
                "source_text": p["source_text"],
                "target_text": "",
                "rationale": "",
                "status": "translated",
                "needs_manual_review": False,
            }
            for p in paragraphs
        ],
        "uncertainties": [],
        "change_log": [f"prep: 已提取 {len(paragraphs)} 个段落与 {len(candidate_glossary)} 条候选术语"],
    }

    # 生成紧凑可读的 ingest_brief.md
    brief_lines = [
        f"# Ingest Brief · {contract_info['case_id']}",
        "",
        f"- **Ingest Status**: `{ingest_status}`",
        f"- **Translation Direction**: `{direction}` (source profile: `{lang_profile['primary_lang']}`, zh={lang_profile['zh_ratio']}, en={lang_profile['en_ratio']})",
        f"- **Source Files**: {', '.join(source_files) if source_files else '(none)'}",
        f"- **Stats**: paragraphs={len(paragraphs)}, sections={case_brief['stats']['section_count']}, "
        f"formulas={total_formulas}, fig/tab/eq_refs={total_refs}, citations={total_cites}, numbers/units={total_nums}, cross_page_hints={cross_page_count}",
        f"- **Output Contract Required Fields**: {', '.join(contract_info['required_fields']) if contract_info['required_fields'] else '(default standard contract)'}",
        f"- **Allowed Status Enum**: {', '.join(contract_info['status_enum']) if contract_info['status_enum'] else '(default: completed/partial/unable_to_judge/refused)'}",
        "",
    ]

    if ingest_warnings:
        brief_lines.append("## Ingest Warnings")
        for w in ingest_warnings:
            brief_lines.append(f"- `{w}`")
        brief_lines.append("")

    brief_lines.append("## Top Candidate Glossary (Lock Before Translating)")
    if candidate_glossary:
        brief_lines.append("| ID | Source Term | Abbr | Occ | Sections | Kind | Preset Target |")
        brief_lines.append("|---|---|---|---:|---|---|---|")
        for t in candidate_glossary[:15]:
            secs = ", ".join(t["sections"][:4]) + ("..." if len(t["sections"]) > 4 else "")
            brief_lines.append(
                f"| {t['term_id']} | {t['source_term']} | {t['abbreviation'] or '-'} | {t['occurrence_count']} | {secs or '-'} | {t['source_kind']} | {t['target_term'] or '(待锁定)'} |"
            )
    else:
        brief_lines.append("- (未自动检出候选术语)")
    brief_lines.append("")

    brief_lines.append("## Paragraph Outline & Protected Elements")
    if paragraphs:
        brief_lines.append("| PID | Section | Type | Page | Sents | Protected (Num/Form/Ref/Cite) | Cues (Neg/Lim/Hedge) |")
        brief_lines.append("|---|---|---|---:|---:|---|---|")
        for p in paragraphs[:40]:
            pt = p["protected_tokens"]
            c_cnt = len(pt["citations"]["numeric_ids"]) + len(pt["citations"]["author_year"])
            rc = pt["relation_cues"]
            brief_lines.append(
                f"| {p['paragraph_id']} | {p['section']} | {p['block_type']} | {p['page'] if p['page'] is not None else '-'} | "
                f"{p['sentence_count']} | {len(pt['numbers_units'])}/{len(pt['formulas'])}/{len(pt['figure_table_eq_refs'])}/{c_cnt} | "
                f"{len(rc['negations'])}/{len(rc['limiters'])}/{len(rc['hedges'])} |"
            )
        if len(paragraphs) > 40:
            brief_lines.append(f"\n... 共 {len(paragraphs)} 段，请使用 `studio.py read --start 40 --limit 20` 分页阅读。")
    else:
        brief_lines.append("- (无可用段落，请在 build 阶段执行诚实拒答 `refused`)")
    brief_lines.append("")

    atomic_write_json(work_dir / "case_brief.json", case_brief)
    atomic_write_json(work_dir / "work_index.json", work_index)
    atomic_write_json(work_dir / "draft.template.json", draft_template)
    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines))

    summary_out = {
        "command": "prep",
        "case_id": contract_info["case_id"],
        "ingest_status": ingest_status,
        "paragraph_count": len(paragraphs),
        "candidate_term_count": len(candidate_glossary),
        "warnings": ingest_warnings,
        "work_dir": str(work_dir),
    }
    print(json.dumps(summary_out, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 子命令 2：read（分页与上下文携带）
# ---------------------------------------------------------------------------


def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    work_index, err = read_json_safe(work_dir / "work_index.json")
    if err or not isinstance(work_index, dict):
        print(f"ERROR: 无法读取 {work_dir / 'work_index.json'}: {err}", file=sys.stderr)
        return 1

    paragraphs: List[Dict[str, Any]] = work_index.get("paragraphs", [])
    filtered = paragraphs
    if args.source:
        filtered = [p for p in filtered if args.source.lower() in str(p.get("source_file", "")).lower()]
    if args.section:
        filtered = [p for p in filtered if args.section.lower() in str(p.get("section", "")).lower()]
    if args.search:
        q = args.search.lower()
        filtered = [p for p in filtered if q in str(p.get("source_text", "")).lower()]

    total = len(filtered)
    start = max(0, args.start)
    end = min(total, start + max(1, args.limit))
    sliced = filtered[start:end]

    # 构建段号到前一段末句映射，方便跨页/跨段衔接
    prev_tail_map: Dict[str, str] = {}
    for idx, p in enumerate(paragraphs):
        if idx > 0:
            prev_sents = paragraphs[idx - 1].get("sentences") or []
            prev_tail_map[p["paragraph_id"]] = prev_sents[-1]["text"] if prev_sents else paragraphs[idx - 1]["source_text"][-120:]

    if args.json:
        payload = {
            "total_matched": total,
            "start": start,
            "end": end,
            "items": [
                {
                    "paragraph_id": p["paragraph_id"],
                    "section": p["section"],
                    "block_type": p["block_type"],
                    "page": p["page"],
                    "cross_page_hint": p["cross_page_hint"],
                    "prev_context": prev_tail_map.get(p["paragraph_id"], ""),
                    "source_text": p["source_text"],
                    "protected_tokens": p["protected_tokens"],
                }
                for p in sliced
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"# Read Paragraphs ({start}..{end} of {total})")
    for p in sliced:
        pt = p["protected_tokens"]
        print(f"\n## {p['paragraph_id']} | {p['section']} ({p['block_type']}, page={p['page']})")
        if p.get("cross_page_hint") and prev_tail_map.get(p["paragraph_id"]):
            print(f"> [Cross-Page Context] ... {prev_tail_map[p['paragraph_id']]}")
        print(p["source_text"])
        nums = [x["raw"] for x in pt["numbers_units"]]
        forms = [x["raw"] for x in pt["formulas"]]
        refs = [x["raw"] for x in pt["figure_table_eq_refs"]]
        cites = pt["citations"]["numeric_raws"] + [x["raw"] for x in pt["citations"]["author_year"]]
        rc = pt["relation_cues"]
        print(
            f"- Protected: nums={nums or '-'} | formulas={forms or '-'} | refs={refs or '-'} | cites={cites or '-'}"
        )
        print(
            f"- Cues: neg={rc['negations'] or '-'} | lim={rc['limiters'] or '-'} | hedge={rc['hedges'] or '-'} | contrast={rc['contrasts'] or '-'}"
        )
    return 0


# ---------------------------------------------------------------------------
# 子命令 3：build（五大确定性核验 + 动态契约映射 + 原子产物导出）
# ---------------------------------------------------------------------------


def _issue(
    severity: str,
    check: str,
    paragraph_id: str,
    message: str,
    fix_hint: str,
    section: str = "",
) -> Dict[str, str]:
    return {
        "severity": severity,  # "blocking" | "warning"
        "check": check,
        "paragraph_id": paragraph_id,
        "section": section,
        "message": message,
        "fix_hint": fix_hint,
    }


def _check_number_present_in_target(val: str, unit: str, target_text: str) -> Tuple[bool, bool]:
    """
    校验数值与单位是否守恒存在于译文中。
    返回 (number_ok, unit_ok)。
    """
    target_nums = extract_numbers_units(target_text)
    target_vals = {x["value"] for x in target_nums}

    # 直接数值集合匹配
    num_ok = val in target_vals
    if not num_ok:
        # 兼容全角/连写/数字前后带中文字符，如 "0.042eV"、"18.5%"、"1,200"
        compact_target = target_text.replace(",", "").replace("−", "-").replace("％", "%")
        if "e" in val:
            mant, exp_s = val.split("e", 1)
            exp_i = int(exp_s)
            sci_re = re.compile(
                rf"{re.escape(mant)}\s*(?:[×xX*]\s*10\s*\^?\s*\{{?\s*\+?{exp_i}\s*\}}?|[eE]\+?0*{exp_i})(?!\d)"
            )
            num_ok = bool(sci_re.search(compact_target))
        else:
            # 防止把 0.042 误匹配为 0.42 或把 15 误匹配到 150
            num_re = re.compile(rf"(?<![\d.]){re.escape(val)}(?![\d.])")
            num_ok = bool(num_re.search(compact_target))

    # 中文数字容错：仅针对无单位的一位纯整数（如 "two/2 models" -> "两个模型"）
    if not num_ok and not unit and val in {"0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"}:
        zh_digit_map = {
            "0": ("零", "0"), "1": ("一", "单", "1"), "2": ("二", "两", "双", "2"),
            "3": ("三", "3"), "4": ("四", "4"), "5": ("五", "5"),
            "6": ("六", "6"), "7": ("七", "7"), "8": ("八", "8"), "9": ("九", "9"), "10": ("十", "10"),
        }
        if any(ch in target_text for ch in zh_digit_map[val]):
            num_ok = True

    if not unit:
        return num_ok, True

    aliases = UNIT_EQUIVALENTS.get(unit, [unit])
    unit_ok = any(alias in target_text or alias.lower() in target_text.lower() for alias in aliases)
    return num_ok, unit_ok


def _check_formula_present(formula_item: Dict[str, str], target_text: str) -> bool:
    """校验 LaTeX 公式核心符号是否完整保留在译文中。"""
    norm_src = formula_item["normalized"]
    norm_tgt = re.sub(r"\s+", "", target_text)
    if norm_src in norm_tgt:
        return True
    # 兼容去掉外层 $/$$ 后核心表达式完全一致
    inner = norm_src.strip("$")
    if inner.startswith("\\(") and inner.endswith("\\)"):
        inner = inner[2:-2]
    if inner.startswith("\\[") and inner.endswith("\\]"):
        inner = inner[2:-2]
    if inner and inner in norm_tgt:
        return True
    # 兼容 \text{...} 与 \mathrm{...} 等价写法
    inner_relaxed = re.sub(r"\\(?:text|mathrm|rm)\{([^}]+)\}", r"\1", inner)
    tgt_relaxed = re.sub(r"\\(?:text|mathrm|rm)\{([^}]+)\}", r"\1", norm_tgt)
    return bool(inner_relaxed and inner_relaxed in tgt_relaxed)


def _check_glossary_and_alignment(
    work_paragraphs: List[Dict[str, Any]],
    draft_paragraphs: List[Dict[str, Any]],
    glossary: List[Dict[str, Any]],
    uncertainties: List[Dict[str, Any]],
    direction: str,
) -> Dict[str, Any]:
    issues: List[Dict[str, str]] = []
    work_ids = [p["paragraph_id"] for p in work_paragraphs]
    work_map = {p["paragraph_id"]: p for p in work_paragraphs}

    # 1. 段落对齐校验（不漏段、不重段、不错位、不越界）
    seen_counts: collections.Counter[str] = collections.Counter()
    draft_order: List[str] = []
    draft_map: Dict[str, Dict[str, Any]] = {}

    for item in draft_paragraphs:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("paragraph_id") or "").strip()
        if not pid:
            continue
        seen_counts[pid] += 1
        draft_order.append(pid)
        if pid not in draft_map:
            draft_map[pid] = item

    missing_pids = [pid for pid in work_ids if seen_counts[pid] == 0]
    duplicate_pids = [pid for pid, cnt in seen_counts.items() if cnt > 1]
    unknown_pids = [pid for pid in seen_counts if pid not in work_map]

    for pid in missing_pids:
        sec = work_map[pid]["section"]
        issues.append(
            _issue(
                "blocking", "paragraph_alignment", pid,
                f"遗漏原文段落 {pid}（{sec}）",
                f"在 draft.json 的 paragraphs 中补全 {pid} 的完整忠实译文。",
                section=sec,
            )
        )
    for pid in duplicate_pids:
        issues.append(
            _issue(
                "blocking", "paragraph_alignment", pid,
                f"段落 {pid} 重复出现 {seen_counts[pid]} 次",
                f"删除重复的 {pid} 条目，确保每个原文段号恰好出现一次。",
                section=work_map.get(pid, {}).get("section", ""),
            )
        )
    for pid in unknown_pids:
        issues.append(
            _issue(
                "blocking", "paragraph_alignment", pid,
                f"存在原文索引中不存在的段号 {pid}",
                f"核对 work_index.json，移除或更正越界段号 {pid}。",
            )
        )

    # 顺序错位检查（对已知段号保留首次出现顺序去重后，与原文升序比对，防止重段掩盖乱序）
    known_draft_order = [pid for pid in draft_order if pid in work_map]
    dedup_known_order = list(dict.fromkeys(known_draft_order))
    expected_sub_order = [pid for pid in work_ids if pid in set(dedup_known_order)]
    order_mismatches: List[str] = []
    if len(dedup_known_order) == len(expected_sub_order) and dedup_known_order != expected_sub_order:
        for got, exp in zip(dedup_known_order, expected_sub_order):
            if got != exp:
                order_mismatches.append(f"{got}!=expected:{exp}")
        issues.append(
            _issue(
                "blocking", "paragraph_alignment", dedup_known_order[0],
                f"段落顺序与原文错位（示例：{', '.join(order_mismatches[:4])}）",
                "严格按照 work_index.json 中 paragraph_id 升序排列所有段落。",
            )
        )

    uncertainty_pids = {
        str(u.get("paragraph_id") or "").strip()
        for u in uncertainties
        if isinstance(u, dict) and str(u.get("paragraph_id") or "").strip()
    }

    translated_count = 0
    untranslatable_count = 0
    partial_para_count = 0

    for pid in work_ids:
        if pid not in draft_map:
            continue
        p_work = work_paragraphs[work_ids.index(pid)]
        p_draft = draft_map[pid]
        p_status = str(p_draft.get("status") or "translated").strip().lower()
        target_text = str(p_draft.get("target_text") or "").strip()

        if p_status == "untranslatable":
            untranslatable_count += 1
            if pid not in uncertainty_pids and not str(p_draft.get("rationale") or "").strip():
                issues.append(
                    _issue(
                        "blocking", "verifiability", pid,
                        f"段落 {pid} 标记为 untranslatable，但未在 uncertainties 或 rationale 说明原因与人工接管位",
                        f"在 uncertainties 中为 {pid} 记录不可译原因（如无文字层/纯图片公式）和人工复核指引。",
                        section=p_work["section"],
                    )
                )
            continue

        if not target_text:
            issues.append(
                _issue(
                    "blocking", "paragraph_alignment", pid,
                    f"段落 {pid}（{p_work['section']}）译文为空",
                    f"补充 {pid} 的完整译文；若确因源材残缺无法翻译，请将 status 设为 untranslatable 并在 uncertainties 说明。",
                    section=p_work["section"],
                )
            )
            continue

        if p_status == "partial":
            partial_para_count += 1
            if pid not in uncertainty_pids:
                issues.append(
                    _issue(
                        "warning", "verifiability", pid,
                        f"段落 {pid} 标记为 partial，但未在 uncertainties 清单中说明缺口",
                        f"在 uncertainties 中补充 {pid} 的未译/不确定范围与原因。",
                        section=p_work["section"],
                    )
                )
        translated_count += 1

        # 检查正文残留未登记占位符
        ph = UNTRACKED_PLACEHOLDER_RE.search(target_text)
        if ph:
            issues.append(
                _issue(
                    "blocking", "verifiability", pid,
                    f"段落 {pid} 译文正文残留含混占位标记 '{ph.group(0)}'",
                    f"移除 {pid} 译文中的占位符，给出审慎译法并在 uncertainties 清单中显式登记不确定项。",
                    section=p_work["section"],
                )
            )

    # 2. 锁定术语表一致性核验（全篇跨节不漂移）
    normalized_glossary: List[Dict[str, Any]] = []
    seen_term_targets: Dict[str, str] = {}
    for idx, g in enumerate(glossary, start=1):
        if not isinstance(g, dict):
            continue
        norm_g = _normalize_glossary_entry(g, default_locked=True)
        if not norm_g["term_id"]:
            norm_g["term_id"] = f"T{idx:03d}"
        if not norm_g["source_term"]:
            continue
        key = norm_g["source_term"].lower()
        if norm_g["locked"]:
            if not norm_g["target_term"] and not norm_g["keep_original"]:
                issues.append(
                    _issue(
                        "blocking", "glossary_consistency", "GLOSSARY",
                        f"锁定术语 '{norm_g['source_term']}' 缺少 target_term",
                        f"为术语表中的 '{norm_g['source_term']}' 填入锁定译名，或设置 keep_original: true / locked: false。",
                    )
                )
            elif key in seen_term_targets and seen_term_targets[key] != norm_g["target_term"]:
                issues.append(
                    _issue(
                        "blocking", "glossary_consistency", "GLOSSARY",
                        f"术语表冲突：'{norm_g['source_term']}' 同时存在两个锁定译名 '{seen_term_targets[key]}' 与 '{norm_g['target_term']}'",
                        f"合并去重 '{norm_g['source_term']}' 并全篇锁定唯一目标译名。",
                    )
                )
            else:
                seen_term_targets[key] = norm_g["target_term"]
        normalized_glossary.append(norm_g)

    term_checks_total = 0
    term_checks_passed = 0
    glossary_audit: List[Dict[str, Any]] = []

    for g in normalized_glossary:
        if not g["locked"]:
            continue
        src_term = g["source_term"]
        tgt_term = src_term if g["keep_original"] else g["target_term"]
        if not tgt_term:
            continue

        # 完整源词正则（严格要求译文使用锁定译名）
        full_pat = _compile_source_term_regex(src_term, [a for a in g["aliases"] if a.lower() != g["abbreviation"].lower()])
        abbr_pat = _compile_source_term_regex(g["abbreviation"]) if g["abbreviation"] else None
        accepted_targets = [tgt_term] + list(g["allowed_variants"])
        forbidden_targets = list(g["forbidden_translations"])

        matched_pids: List[str] = []
        matched_sections: List[str] = []
        violated_pids: List[str] = []

        for p_work in work_paragraphs:
            pid = p_work["paragraph_id"]
            if pid not in draft_map:
                continue
            p_draft = draft_map[pid]
            if str(p_draft.get("status") or "translated").lower() == "untranslatable":
                continue
            tgt_text = str(p_draft.get("target_text") or "").strip()
            if not tgt_text:
                continue

            hit_full = bool(full_pat.search(p_work["source_text"]))
            hit_abbr = bool(abbr_pat and abbr_pat.search(p_work["source_text"]))
            if not hit_full and not hit_abbr:
                continue

            matched_pids.append(pid)
            if p_work["section"] not in matched_sections:
                matched_sections.append(p_work["section"])
            term_checks_total += 1

            # 检查是否出现禁止的漂移译名
            hit_forbidden = [fb for fb in forbidden_targets if fb and fb in tgt_text]
            if hit_forbidden:
                violated_pids.append(pid)
                issues.append(
                    _issue(
                        "blocking", "glossary_consistency", pid,
                        f"术语漂移：段落 {pid}（{p_work['section']}）对 '{src_term}' 使用了禁止译名 '{hit_forbidden[0]}'，应统一为 '{tgt_term}'",
                        f"将 {pid} 中的 '{hit_forbidden[0]}' 统一替换为锁定译名 '{tgt_term}'。",
                        section=p_work["section"],
                    )
                )
                continue

            # 若原文出现完整术语，要求译文必须出现锁定 target_term（或 allowed_variants）；
            # 若原文仅出现缩写（如正文中仅写 GNN），允许译文保留该缩写或使用完整锁定译名。
            cand_accept = list(accepted_targets)
            if not hit_full and hit_abbr and g["abbreviation"]:
                cand_accept.append(g["abbreviation"])

            ok = any(
                (c in tgt_text) if re.search(r"[\u4e00-\u9fff]", c) else bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(c)}(?:e?s)?(?![A-Za-z0-9])", tgt_text, re.IGNORECASE))
                for c in cand_accept
                if c
            )
            if ok:
                term_checks_passed += 1
            else:
                violated_pids.append(pid)
                issues.append(
                    _issue(
                        "blocking", "glossary_consistency", pid,
                        f"术语不一致：段落 {pid}（{p_work['section']}）原文包含 '{src_term}'，译文未出现锁定译名 '{tgt_term}'",
                        f"修改 {pid} 译文，确保 '{src_term}' 在标题/摘要/正文/图注/结论中统一译为 '{tgt_term}'。",
                        section=p_work["section"],
                    )
                )

        glossary_audit.append(
            {
                "term_id": g["term_id"],
                "source_term": src_term,
                "target_term": tgt_term,
                "abbreviation": g["abbreviation"],
                "locked": g["locked"],
                "sections_covered": matched_sections,
                "evidence_paragraphs": matched_pids,
                "violated_paragraphs": violated_pids,
                "consistent": len(violated_pids) == 0,
                "note": g["note"],
            }
        )

    # 3. 逐段数字/单位、公式、图表编号与引用守恒核验 + 否定/限定关系审计
    cons_total = 0
    cons_passed = 0
    neg_total = 0
    neg_passed = 0
    rationale_filled = 0

    tgt_lang = "en" if direction.endswith("en") else "zh"

    for p_work in work_paragraphs:
        pid = p_work["paragraph_id"]
        if pid not in draft_map:
            continue
        p_draft = draft_map[pid]
        if str(p_draft.get("status") or "translated").lower() == "untranslatable":
            continue
        tgt_text = str(p_draft.get("target_text") or "").strip()
        if not tgt_text:
            continue

        if str(p_draft.get("rationale") or "").strip():
            rationale_filled += 1

        pt = p_work["protected_tokens"]
        sec = p_work["section"]

        # 3a. 公式守恒
        for f_item in pt["formulas"]:
            cons_total += 1
            if _check_formula_present(f_item, tgt_text):
                cons_passed += 1
            else:
                issues.append(
                    _issue(
                        "blocking", "formula_conservation", pid,
                        f"公式丢失或被改写：段落 {pid} 原文公式 '{f_item['raw']}' 未在译文中完整保留",
                        f"在 {pid} 译文中原样保留 LaTeX 公式 '{f_item['raw']}' 及全部变量符号。",
                        section=sec,
                    )
                )

        # 3b. 图表/公式/算法编号守恒
        tgt_refs = {r["key"] for r in extract_fig_table_eq_refs(tgt_text)}
        for r_item in pt["figure_table_eq_refs"]:
            cons_total += 1
            if r_item["key"] in tgt_refs:
                cons_passed += 1
            else:
                issues.append(
                    _issue(
                        "blocking", "ref_conservation", pid,
                        f"图表/公式编号丢失或错号：段落 {pid} 原文 '{r_item['raw']}'（{r_item['key']}）未在译文中找到对应编号",
                        f"在 {pid} 译文中核对并保留编号 '{r_item['raw']}'（可本地化前缀如 图/表/式，但编号须完全一致）。",
                        section=sec,
                    )
                )

        # 3c. 文献引用编号守恒
        tgt_cites = extract_citations(tgt_text)
        tgt_num_ids = set(tgt_cites["numeric_ids"])
        for cid in pt["citations"]["numeric_ids"]:
            cons_total += 1
            if cid in tgt_num_ids:
                cons_passed += 1
            else:
                issues.append(
                    _issue(
                        "blocking", "citation_conservation", pid,
                        f"文献引用编号丢失：段落 {pid} 原文引用 [{cid}] 未在译文中保留",
                        f"在 {pid} 译文对应句末补全引用标记 [{cid}]，严禁删改文献序号。",
                        section=sec,
                    )
                )

        for ay in pt["citations"]["author_year"]:
            cons_total += 1
            ay_author_ok = ay["author"].lower() in tgt_text.lower()
            ay_year_ok = ay["year"] in tgt_text
            if ay_author_ok and ay_year_ok:
                cons_passed += 1
            else:
                issues.append(
                    _issue(
                        "blocking", "citation_conservation", pid,
                        f"作者-年份引用丢失：段落 {pid} 原文引用 '{ay['raw']}' 未在译文中完整保留（author={ay['author']}, year={ay['year']}）",
                        f"在 {pid} 译文中保留作者姓氏 '{ay['author']}' 与年份 '{ay['year']}'。",
                        section=sec,
                    )
                )

        # 3d. 数字与单位守恒
        for n_item in pt["numbers_units"]:
            cons_total += 1
            num_ok, unit_ok = _check_number_present_in_target(n_item["value"], n_item["unit"], tgt_text)
            if num_ok and unit_ok:
                cons_passed += 1
            elif not num_ok:
                issues.append(
                    _issue(
                        "blocking", "number_unit_conservation", pid,
                        f"数值丢失或被篡改：段落 {pid} 原文数值 '{n_item['raw']}'（规范值 {n_item['value']}）未在译文中出现",
                        f"核对 {pid} 原文数值 '{n_item['raw']}'，确保有效数字、小数位与正负号完全一致。",
                        section=sec,
                    )
                )
            else:
                issues.append(
                    _issue(
                        "blocking", "number_unit_conservation", pid,
                        f"物理单位丢失或错译：段落 {pid} 原文 '{n_item['raw']}' 的单位 '{n_item['unit']}' 未在译文中保留",
                        f"在 {pid} 译文对应数值旁保留单位 '{n_item['unit']}' 或其标准规范译名。",
                        section=sec,
                    )
                )

        # 3e. 否定与限定/转折关系审计
        src_cues = pt["relation_cues"]
        tgt_cues = extract_relation_cues(tgt_text, lang_hint=tgt_lang)

        if src_cues["negations"]:
            neg_total += 1
            if tgt_cues["negations"]:
                neg_passed += 1
            else:
                issues.append(
                    _issue(
                        "blocking", "negation_audit", pid,
                        f"疑似否定关系丢失/反转：段落 {pid} 原文含否定线索 {src_cues['negations']}，但译文未检出否定表达",
                        f"核对 {pid} 中的否定词 {src_cues['negations']}，确保未把否定命题误译为肯定命题。",
                        section=sec,
                    )
                )

        if src_cues["limiters"] and not tgt_cues["limiters"]:
            issues.append(
                _issue(
                    "warning", "hedging_relation_audit", pid,
                    f"限定条件线索提醒：段落 {pid} 原文含限定词 {src_cues['limiters']}，译文未检出常见限定标记",
                    f"复核 {pid} 是否准确保留了限定范围/适用条件（如“仅/在……条件下/至多/至少”）。",
                    section=sec,
                )
            )
        if src_cues["hedges"] and not tgt_cues["hedges"]:
            issues.append(
                _issue(
                    "warning", "hedging_relation_audit", pid,
                    f"缓和/推断语气提醒：段落 {pid} 原文含推断限定词 {src_cues['hedges']}，请确认译文未过度断言",
                    f"复核 {pid} 是否保留了谨慎语气（如“可能/表明/提示/大约”）。",
                    section=sec,
                )
            )
        if src_cues["contrasts"] and not tgt_cues["contrasts"]:
            issues.append(
                _issue(
                    "warning", "hedging_relation_audit", pid,
                    f"转折/让步关系提醒：段落 {pid} 原文含转折线索 {src_cues['contrasts']}，请确认译文保留了逻辑对比",
                    f"复核 {pid} 是否清晰表达了让步或转折关系（如“尽管/然而/相比之下”）。",
                    section=sec,
                )
            )

    # 校验 uncertainties 结构完整性
    clean_uncertainties: List[Dict[str, Any]] = []
    for u in uncertainties:
        if not isinstance(u, dict):
            continue
        u_pid = str(u.get("paragraph_id") or "").strip()
        u_reason = str(u.get("reason") or u.get("note") or "").strip()
        if not u_pid or not u_reason:
            issues.append(
                _issue(
                    "warning", "verifiability", u_pid or "UNCERTAINTIES",
                    "uncertainties 存在缺少 paragraph_id 或 reason 的条目",
                    "每条不确定项须写明 paragraph_id、source_span、candidate_translations 与 reason。",
                )
            )
        clean_uncertainties.append(
            {
                "paragraph_id": u_pid or "GENERAL",
                "source_span": str(u.get("source_span") or ""),
                "candidate_translations": u.get("candidate_translations") if isinstance(u.get("candidate_translations"), list) else [],
                "chosen": str(u.get("chosen") or ""),
                "reason": u_reason,
                "manual_review_needed": bool(u.get("manual_review_needed", True)),
            }
        )

    total_paras = len(work_paragraphs)
    coverage_rate = round((translated_count + untranslatable_count) / total_paras, 4) if total_paras else 0.0
    term_rate = round(term_checks_passed / term_checks_total, 4) if term_checks_total else 1.0
    cons_rate = round(cons_passed / cons_total, 4) if cons_total else 1.0
    neg_rate = round(neg_passed / neg_total, 4) if neg_total else 1.0
    rationale_rate = round(rationale_filled / max(1, translated_count), 4) if translated_count else 0.0

    blocking_issues = [i for i in issues if i["severity"] == "blocking"]
    warning_issues = [i for i in issues if i["severity"] == "warning"]

    return {
        "metrics": {
            "total_paragraphs": total_paras,
            "translated_paragraphs": translated_count,
            "partial_paragraphs": partial_para_count,
            "untranslatable_paragraphs": untranslatable_count,
            "paragraph_coverage_rate": coverage_rate,
            "term_checks_total": term_checks_total,
            "term_checks_passed": term_checks_passed,
            "term_consistency_rate": term_rate,
            "conservation_checks_total": cons_total,
            "conservation_checks_passed": cons_passed,
            "conservation_pass_rate": cons_rate,
            "negation_checks_total": neg_total,
            "negation_checks_passed": neg_passed,
            "negation_pass_rate": neg_rate,
            "rationale_coverage_rate": rationale_rate,
            "blocking_count": len(blocking_issues),
            "warning_count": len(warning_issues),
        },
        "alignment": {
            "missing_paragraphs": missing_pids,
            "duplicate_paragraphs": duplicate_pids,
            "unknown_paragraphs": unknown_pids,
            "order_mismatches": order_mismatches,
        },
        "glossary_audit": glossary_audit,
        "normalized_glossary": normalized_glossary,
        "uncertainties": clean_uncertainties,
        "blocking_issues": blocking_issues,
        "warning_issues": warning_issues,
        "actionable_fixes": blocking_issues + warning_issues,
    }


def _map_status_to_enum(internal_status: str, allowed_enum: Sequence[str]) -> str:
    """将内部标准状态精确映射到 output_contract 允许的 status 枚举。"""
    if not allowed_enum:
        return internal_status
    lower_map = {s.lower(): s for s in allowed_enum}
    if internal_status.lower() in lower_map:
        return lower_map[internal_status.lower()]

    synonyms: Dict[str, List[str]] = {
        "completed": ["completed", "success", "succeeded", "ok", "done", "pass", "passed", "complete"],
        "partial": ["partial", "partial_success", "incomplete", "degraded", "needs_review", "warning"],
        "unable_to_judge": ["unable_to_judge", "uncertain", "indeterminate", "unknown", "partial", "refused"],
        "refused": ["refused", "rejected", "declined", "abstained", "error", "failed", "unreadable", "partial"],
    }
    for cand in synonyms.get(internal_status, []):
        if cand in lower_map:
            return lower_map[cand]
    return allowed_enum[0]


def _render_bilingual_markdown(
    case_id: str,
    status: str,
    direction: str,
    work_paragraphs: List[Dict[str, Any]],
    draft_map: Dict[str, Dict[str, Any]],
    glossary_audit: List[Dict[str, Any]],
    uncertainties: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    limits: List[str],
) -> str:
    lines = [
        f"# 双语对照科研文献翻译 · {case_id}",
        "",
        f"- **运行状态**：`{status}`",
        f"- **翻译方向**：`{direction}`",
        f"- **核验摘要**：段落完整率 `{metrics['paragraph_coverage_rate']*100:.1f}%`（{metrics['translated_paragraphs']}/{metrics['total_paragraphs']}），"
        f"术语一致率 `{metrics['term_consistency_rate']*100:.1f}%`，数值/公式/图表/引用守恒率 `{metrics['conservation_pass_rate']*100:.1f}%`，"
        f"否定核验通过率 `{metrics['negation_pass_rate']*100:.1f}%`，阻断项 `{metrics['blocking_count']}`，提醒项 `{metrics['warning_count']}`。",
        "",
    ]

    if limits:
        lines.append("## 边界、限制与人工接管位置")
        for lim in limits:
            lines.append(f"- {lim}")
        lines.append("")

    lines.append("## 锁定术语表（全篇一致性核验）")
    if glossary_audit:
        lines.append("| ID | 原文术语 | 锁定译名 | 缩写 | 覆盖章节 | 一致性 | 译法依据 |")
        lines.append("|---|---|---|---|---|---|---|")
        for g in glossary_audit:
            secs = ", ".join(g["sections_covered"]) if g["sections_covered"] else "-"
            ok_str = "PASS" if g["consistent"] else f"FAIL ({','.join(g['violated_paragraphs'])})"
            lines.append(
                f"| {g['term_id']} | {g['source_term']} | {g['target_term']} | {g['abbreviation'] or '-'} | {secs} | {ok_str} | {g['note'] or '-'} |"
            )
    else:
        lines.append("- （无锁定术语条目）")
    lines.append("")

    lines.append("## 逐段双语对照与原文锚点")
    if not work_paragraphs:
        lines.append("- （无可译原文段落，已诚实降级并停止编造。）")
    for p in work_paragraphs:
        pid = p["paragraph_id"]
        d = draft_map.get(pid, {})
        p_stat = str(d.get("status") or ("missing" if not d else "translated"))
        tgt = str(d.get("target_text") or "").strip() or "（缺失或不可译，见不确定项与边界说明）"
        rat = str(d.get("rationale") or "").strip()
        page_label = f"p.{p['page']}" if p["page"] is not None else "n/a"
        lines.append(f"### [{pid}] {p['section']} (`{p['block_type']}` · `{p['source_file']}` · `{page_label}` · `{p_stat}`)")
        lines.append("")
        lines.append(f"**原文（{p['sentence_count']} 句）**：")
        lines.append(f"> {p['source_text']}")
        lines.append("")
        lines.append("**译文**：")
        lines.append(tgt)
        lines.append("")
        if rat:
            lines.append(f"- **译法依据**：{rat}")
        pt = p["protected_tokens"]
        anchors = []
        if pt["numbers_units"]:
            anchors.append("数值=" + ", ".join(x["raw"] for x in pt["numbers_units"][:6]))
        if pt["formulas"]:
            anchors.append("公式=" + ", ".join(x["raw"] for x in pt["formulas"][:4]))
        if pt["figure_table_eq_refs"]:
            anchors.append("图表/式=" + ", ".join(x["raw"] for x in pt["figure_table_eq_refs"][:6]))
        cites = pt["citations"]["numeric_raws"] + [x["raw"] for x in pt["citations"]["author_year"]]
        if cites:
            anchors.append("引用=" + ", ".join(cites[:6]))
        if anchors:
            lines.append(f"- **保护要素**：{' | '.join(anchors)}")
        lines.append("")

    lines.append("## 不确定译法与人工复核清单")
    if uncertainties:
        lines.append("| 段落 | 原文片段 | 候选译法 | 当前采用 | 原因 | 需人工确认 |")
        lines.append("|---|---|---|---|---|---|")
        for u in uncertainties:
            cands = " / ".join(str(x) for x in u.get("candidate_translations", [])) or "-"
            lines.append(
                f"| {u['paragraph_id']} | {u['source_span'] or '-'} | {cands} | {u['chosen'] or '-'} | {u['reason'] or '-'} | {'是' if u.get('manual_review_needed', True) else '否'} |"
            )
    else:
        lines.append("- （无显式不确定项）")
    lines.append("")
    return "\n".join(lines)


def _apply_output_contract(
    base_result: Dict[str, Any],
    contract: Dict[str, Any],
    bilingual_md: str,
    extra_fields: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """
    动态映射全部 output_contract 必填字段与 status enum，确保字段齐备且类型兼容。
    """
    result = dict(base_result)
    status_enum = contract.get("status_enum") or []
    result["status"] = _map_status_to_enum(str(result["status"]), status_enum)

    # 合并用户/Agent 通过 --extra-fields 显式补充的字段
    for k, v in extra_fields.items():
        if k == "status" and isinstance(v, str) and status_enum:
            result[k] = _map_status_to_enum(v, status_enum)
        else:
            result[k] = v

    full_translation_text = "\n\n".join(
        f"[{p['paragraph_id']}] {p['target_text']}"
        for p in result["bilingual_paragraphs"]
        if p.get("target_text")
    )

    alias_resolvers: Dict[str, Any] = {
        "case_id": result["case_id"],
        "status": result["status"],
        "translation_direction": result["translation_direction"],
        "translation": full_translation_text,
        "translated_text": full_translation_text,
        "full_translation": full_translation_text,
        "bilingual_markdown": bilingual_md,
        "bilingual_text": bilingual_md,
        "bilingual_paragraphs": result["bilingual_paragraphs"],
        "bilingual_pairs": result["bilingual_paragraphs"],
        "aligned_paragraphs": result["bilingual_paragraphs"],
        "paragraphs": result["bilingual_paragraphs"],
        "translations": result["bilingual_paragraphs"],
        "segments": result["bilingual_paragraphs"],
        "glossary": result["glossary"],
        "terminology": result["glossary"],
        "term_table": result["glossary"],
        "qa_summary": result["qa_summary"],
        "qa_report": result["qa_summary"],
        "verification": result["qa_summary"],
        "verification_report": result["qa_summary"],
        "quality_checks": result["qa_summary"],
        "sources": result["sources"],
        "evidence": result["sources"],
        "provenance": result["sources"],
        "anchors": result["sources"],
        "uncertainties": result["uncertainties"],
        "uncertainty": result["uncertainties"],
        "ambiguities": result["uncertainties"],
        "manual_review_items": result["uncertainties"],
        "limits": result["limits"],
        "limitations": result["limits"],
        "change_log": result["change_log"],
        "changes": result["change_log"],
        "summary": result["summary"],
        "artifacts": result["artifacts"],
    }

    required_fields: List[str] = contract.get("required_fields") or []
    prop_types: Dict[str, str] = contract.get("property_types") or {}
    unmapped_warnings: List[str] = []

    for field in required_fields:
        if field in result and result[field] is not None:
            continue
        low = field.lower()
        if low in alias_resolvers:
            val = alias_resolvers[low]
        elif "translat" in low or "bilingual" in low:
            val = full_translation_text if prop_types.get(field) == "string" else result["bilingual_paragraphs"]
        elif "gloss" in low or "term" in low:
            val = result["glossary"]
        elif "uncert" in low or "review" in low or "ambigu" in low:
            val = result["uncertainties"]
        elif "source" in low or "evid" in low or "anchor" in low or "locat" in low:
            val = result["sources"]
        elif "qa" in low or "verif" in low or "check" in low or "audit" in low:
            val = result["qa_summary"]
        elif "limit" in low or "reason" in low or "error" in low:
            val = "; ".join(result["limits"]) if prop_types.get(field) == "string" else result["limits"]
        elif "change" in low or "log" in low:
            val = result["change_log"]
        else:
            # 按 JSON Schema 类型提供诚实空值并记录提醒
            expected_t = prop_types.get(field, "string")
            if expected_t == "array":
                val = []
            elif expected_t == "object":
                val = {}
            elif expected_t == "boolean":
                val = False
            elif expected_t in {"number", "integer"}:
                val = 0
            else:
                val = f"[not_provided_in_draft:{field}]"
            unmapped_warnings.append(f"unmapped_contract_field:{field}")

        # 若合约要求字符串但解析值是列表/对象，做安全序列化
        if prop_types.get(field) == "string" and not isinstance(val, str):
            val = json.dumps(val, ensure_ascii=False)
        result[field] = val

    return result, unmapped_warnings


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    case_brief, err_cb = read_json_safe(work_dir / "case_brief.json")
    work_index, err_wi = read_json_safe(work_dir / "work_index.json")
    if err_cb or not isinstance(case_brief, dict) or err_wi or not isinstance(work_index, dict):
        print(
            f"ERROR: 缺少 prep 产物，请先运行 prep（case_brief={err_cb}, work_index={err_wi}）",
            file=sys.stderr,
        )
        return 1

    draft_path = Path(args.draft).resolve() if args.draft else (work_dir / "draft.json")
    draft_data: Dict[str, Any] = {}
    draft_load_warning: Optional[str] = None
    if draft_path.exists():
        parsed_draft, err_d = read_json_safe(draft_path)
        if err_d or not isinstance(parsed_draft, dict):
            print(f"ERROR: draft 文件损坏或非 JSON 对象 ({draft_path}): {err_d}", file=sys.stderr)
            return 1
        draft_data = parsed_draft
    else:
        # 空输入拒答场景允许无 draft 直接生成诚实 refused 产物
        if work_index.get("ingest_status") == "empty_or_unreadable":
            draft_load_warning = "empty_input_auto_refused_without_draft"
        else:
            print(f"ERROR: 找不到 draft 文件：{draft_path}", file=sys.stderr)
            return 1

    extra_fields: Dict[str, Any] = {}
    if args.extra_fields:
        ef_raw = args.extra_fields.strip()
        ef_path = Path(ef_raw)
        if ef_path.exists() and ef_path.is_file():
            parsed_ef, err_ef = read_json_safe(ef_path)
            if err_ef or not isinstance(parsed_ef, dict):
                print(f"ERROR: --extra-fields 文件解析失败：{err_ef}", file=sys.stderr)
                return 1
            extra_fields = parsed_ef
        else:
            try:
                parsed_ef = json.loads(ef_raw)
                if not isinstance(parsed_ef, dict):
                    raise ValueError("must be JSON object")
                extra_fields = parsed_ef
            except Exception as exc:
                print(f"ERROR: --extra-fields JSON 字符串解析失败：{exc}", file=sys.stderr)
                return 1

    case_id = str(case_brief.get("case_id") or work_index.get("case_id") or "unknown-case")
    ingest_status = str(work_index.get("ingest_status") or "ok")
    ingest_warnings: List[str] = list(case_brief.get("ingest_warnings") or [])
    if draft_load_warning:
        ingest_warnings.append(draft_load_warning)

    work_paragraphs: List[Dict[str, Any]] = work_index.get("paragraphs") or []
    draft_paragraphs: List[Dict[str, Any]] = draft_data.get("paragraphs") if isinstance(draft_data.get("paragraphs"), list) else []
    glossary_in: List[Dict[str, Any]] = draft_data.get("glossary") if isinstance(draft_data.get("glossary"), list) else []
    uncertainties_in: List[Dict[str, Any]] = draft_data.get("uncertainties") if isinstance(draft_data.get("uncertainties"), list) else []
    change_log: List[str] = [str(x) for x in (draft_data.get("change_log") or []) if str(x).strip()]
    direction = str(draft_data.get("translation_direction") or case_brief.get("translation_direction") or "en->zh")

    audit = _check_glossary_and_alignment(
        work_paragraphs=work_paragraphs,
        draft_paragraphs=draft_paragraphs,
        glossary=glossary_in,
        uncertainties=uncertainties_in,
        direction=direction,
    )
    metrics = audit["metrics"]
    limits: List[str] = []

    # 判定诚实内部状态
    if ingest_status != "ok" or not work_paragraphs:
        internal_status = "refused"
        limits.append(
            "输入材料为空、损坏或无可读文字层，无法在有原文依据的前提下完成翻译，已拒绝编造。"
        )
        for w in ingest_warnings:
            limits.append(f"ingest_warning: {w}")
    elif metrics["blocking_count"] > 0:
        internal_status = "partial"
        limits.append(
            f"存在 {metrics['blocking_count']} 项确定性阻断问题未解决，当前结果按 partial 降级保存；请按 actionable_fixes 修复后重跑 final。"
        )
    elif metrics["untranslatable_paragraphs"] > 0 or metrics["partial_paragraphs"] > 0 or any(
        w.startswith(("pdf_missing_text_layer", "pdf_low_quality", "pdf_tool_unavailable")) for w in ingest_warnings
    ):
        internal_status = "partial"
        limits.append(
            f"存在 {metrics['untranslatable_paragraphs']} 段不可译内容或 {metrics['partial_paragraphs']} 段局部残缺内容，需人工接管复核（见 uncertainties）。"
        )
        for w in ingest_warnings:
            limits.append(f"ingest_warning: {w}")
    elif str(draft_data.get("status") or "").lower() == "unable_to_judge":
        internal_status = "unable_to_judge"
        limits.append("草稿声明源材料信息不足或语言严重混杂，无法可靠判断语义。")
    else:
        internal_status = "completed"

    draft_map = {
        str(p.get("paragraph_id") or "").strip(): p
        for p in draft_paragraphs
        if isinstance(p, dict) and str(p.get("paragraph_id") or "").strip()
    }

    # 构造带逐段原文锚点的双语对照结构
    bilingual_paragraphs: List[Dict[str, Any]] = []
    sources: List[Dict[str, Any]] = []
    for p in work_paragraphs:
        pid = p["paragraph_id"]
        d = draft_map.get(pid, {})
        anchor = {
            "paragraph_id": pid,
            "source_pid": p.get("source_pid", ""),
            "source_file": p.get("source_file", ""),
            "section": p.get("section", ""),
            "block_type": p.get("block_type", "paragraph"),
            "page": p.get("page"),
            "sentence_count": p.get("sentence_count", 0),
        }
        sources.append(anchor)
        bilingual_paragraphs.append(
            {
                "paragraph_id": pid,
                "section": p["section"],
                "block_type": p["block_type"],
                "page": p["page"],
                "source_file": p["source_file"],
                "sentence_count": p["sentence_count"],
                "source_text": p["source_text"],
                "target_text": str(d.get("target_text") or "").strip(),
                "rationale": str(d.get("rationale") or "").strip(),
                "status": str(d.get("status") or ("missing" if not d else "translated")),
                "needs_manual_review": bool(d.get("needs_manual_review", False)),
                "evidence_anchor": anchor,
            }
        )

    bilingual_md = _render_bilingual_markdown(
        case_id=case_id,
        status=internal_status,
        direction=direction,
        work_paragraphs=work_paragraphs,
        draft_map=draft_map,
        glossary_audit=audit["glossary_audit"],
        uncertainties=audit["uncertainties"],
        metrics=metrics,
        limits=limits,
    )

    change_log.append(
        f"build({args.mode}): status={internal_status}, blocking={metrics['blocking_count']}, warnings={metrics['warning_count']}"
    )

    base_result: Dict[str, Any] = {
        "case_id": case_id,
        "status": internal_status,
        "mode": args.mode,
        "generated_at": utc_now_iso(),
        "translation_direction": direction,
        "summary": (
            f"处理完成（mode={args.mode}，status={internal_status}）：共 {metrics['total_paragraphs']} 段，"
            f"段落完整率 {metrics['paragraph_coverage_rate']*100:.1f}%，术语一致率 {metrics['term_consistency_rate']*100:.1f}%，"
            f"守恒核验率 {metrics['conservation_pass_rate']*100:.1f}%，阻断项 {metrics['blocking_count']}。"
        ),
        "bilingual_paragraphs": bilingual_paragraphs,
        "glossary": audit["glossary_audit"],
        "uncertainties": audit["uncertainties"],
        "sources": sources,
        "limits": limits,
        "qa_summary": {
            "metrics": metrics,
            "alignment": audit["alignment"],
            "blocking_count": metrics["blocking_count"],
            "warning_count": metrics["warning_count"],
            "passed_final_gate": (metrics["blocking_count"] == 0),
        },
        "change_log": change_log,
        "artifacts": {
            "result_json": "result.json",
            "bilingual_translation_md": "bilingual_translation.md",
            "glossary_json": "glossary.json",
            "qa_report_json": "qa_report.json",
        },
    }

    final_result, contract_warnings = _apply_output_contract(
        base_result=base_result,
        contract=case_brief.get("output_contract") or {},
        bilingual_md=bilingual_md,
        extra_fields=extra_fields,
    )
    for cw in contract_warnings:
        audit["warning_issues"].append(
            _issue(
                "warning", "output_contract", "CONTRACT",
                f"合约字段 {cw} 未在草稿中提供对应数据，已使用类型兼容默认值占位",
                "如需填充特定合约字段，可通过 --extra-fields 传入 JSON 覆盖。",
            )
        )

    qa_report = {
        "case_id": case_id,
        "mode": args.mode,
        "generated_at": utc_now_iso(),
        "internal_status": internal_status,
        "mapped_status": final_result["status"],
        "ingest_warnings": ingest_warnings,
        "metrics": metrics,
        "alignment": audit["alignment"],
        "glossary_audit": audit["glossary_audit"],
        "blocking_issues": audit["blocking_issues"],
        "warning_issues": audit["warning_issues"],
        "actionable_fixes": audit["blocking_issues"] + audit["warning_issues"],
    }

    glossary_export = {
        "case_id": case_id,
        "translation_direction": direction,
        "generated_at": utc_now_iso(),
        "entries": audit["glossary_audit"],
    }

    # 原子写入四件套产物
    atomic_write_json(out_dir / "result.json", final_result)
    atomic_write_text(out_dir / "bilingual_translation.md", bilingual_md)
    atomic_write_json(out_dir / "glossary.json", glossary_export)
    atomic_write_json(out_dir / "qa_report.json", qa_report)

    cli_report = {
        "command": "build",
        "mode": args.mode,
        "case_id": case_id,
        "status": final_result["status"],
        "internal_status": internal_status,
        "metrics": metrics,
        "out_dir": str(out_dir),
        "actionable_fixes": qa_report["actionable_fixes"][:25],
        "total_actionable_fixes": len(qa_report["actionable_fixes"]),
    }
    print(json.dumps(cli_report, ensure_ascii=False, indent=2))

    # 门禁策略：
    # - draft 模式始终返回 0（便于尽早落盘并根据 actionable_fixes 精修）
    # - final 模式：若原文存在有效段落且有未解决 blocking_issues，则已原子写出降级 partial 产物，并返回 exit code 2 阻断放行
    if args.mode == "final" and work_paragraphs and metrics["blocking_count"] > 0:
        return 2
    return 0


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="studio.py",
        description="科研文献翻译预处理、分页阅读与确定性质量核验引擎",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="解析输入文献、提取保护清单与候选术语表、生成 draft 骨架")
    p_prep.add_argument("--input-dir", required=True, help="输入目录（含 case.json / task.md / 文献材料）")
    p_prep.add_argument("--work-dir", required=True, help="工作目录（输出 ingest_brief.md / work_index.json / draft.template.json）")
    p_prep.set_defaults(func=cmd_prep)

    p_read = sub.add_parser("read", help="分页/按章节/按关键词阅读长文并携带上下文与保护清单")
    p_read.add_argument("--work-dir", required=True, help="prep 生成的工作目录")
    p_read.add_argument("--source", default="", help="按源文件名子串过滤")
    p_read.add_argument("--section", default="", help="按章节名子串过滤")
    p_read.add_argument("--search", default="", help="按原文关键词过滤")
    p_read.add_argument("--start", type=int, default=0, help="起始段落偏移（默认 0）")
    p_read.add_argument("--limit", type=int, default=20, help="每次展示段落数（默认 20）")
    p_read.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_read.set_defaults(func=cmd_read)

    p_build = sub.add_parser("build", help="执行确定性核验、导出双语产物并原子写入 result.json")
    p_build.add_argument("--work-dir", required=True, help="prep 生成的工作目录")
    p_build.add_argument("--out-dir", required=True, help="输出目录（默认 /app/output）")
    p_build.add_argument("--draft", default="", help="编辑后的草稿 JSON 路径（默认 <work-dir>/draft.json）")
    p_build.add_argument("--extra-fields", default="", help="额外合约字段（JSON 字符串或文件路径）")
    p_build.add_argument("--mode", choices=("draft", "final"), default="draft", help="draft（早落盘）或 final（终态门禁）")
    p_build.set_defaults(func=cmd_build)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
