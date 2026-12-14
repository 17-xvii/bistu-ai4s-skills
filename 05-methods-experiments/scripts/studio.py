#!/usr/bin/env python3
"""
Deterministic Methods & Experiments Writing Studio.

Pure Python 3.9+ standard-library tool supporting:
  1. `prep`: Scan multi-source experimental artifacts, classify 4-tier provenance
     (code_default < declared_config < invocation < observed_log), extract ML
     hyperparameters and wet-lab unit measurements, detect cross-source conflicts,
     audit log completion status, parse dynamic output_contract, and emit editable
     scaffolding (`ingest_brief.md`, `case_brief.json`, `work_index.json`,
     `draft.template.json`).
  2. `read`: Paginated and regex-searchable line-anchored reading of indexed inputs.
  3. `build`: Deterministic 7-gate verification (6 elements coverage, anchor &
     value verification, conflict preservation, log-completion anti-fabrication,
     prose-table alignment, concrete limitation check, status decoupling) + atomic
     export of `methods_and_experiments.md`, 4 CSV/Markdown tables, and dynamic
     contract-aligned `result.json`.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Constants & Controlled Vocabularies
# ---------------------------------------------------------------------------

TIER_ORDER: Dict[str, int] = {
    "not_reported": 0,
    "experiment_note": 1,
    "code_default": 2,
    "declared_config": 3,
    "invocation": 4,
    "observed_log": 5,
}

VALID_TIERS: Set[str] = set(TIER_ORDER.keys())
VALID_SAME_BUDGET: Set[str] = {"yes", "no", "unverified", "not reported"}

MISSING_MARKERS: Set[str] = {
    "not reported",
    "not_reported",
    "author_confirmation_needed",
    "author confirmation needed",
    "unknown",
    "n/a",
    "na",
    "unspecified",
    "missing",
    "未报告",
    "待作者确认",
    "未知",
}

CODE_EXTS: Set[str] = {".py", ".r", ".m", ".cpp", ".c", ".h", ".java", ".js", ".ts", ".ipynb"}
CONFIG_EXTS: Set[str] = {".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf"}
SHELL_EXTS: Set[str] = {".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd"}
LOG_EXTS: Set[str] = {".log", ".out", ".err"}
TEXT_EXTS: Set[str] = {".md", ".txt", ".tex", ".rst", ".csv", ".tsv", ".json"}
IGNORED_DIR_NAMES: Set[str] = {"__pycache__", ".git", ".svn", ".hg", "node_modules", ".ipynb_checkpoints"}
IGNORED_FILE_NAMES: Set[str] = {".ds_store", "thumbs.db"}

# Canonical ML / experimental parameter alias mapping
PARAM_ALIASES: Dict[str, str] = {
    "bs": "batch_size",
    "batch_size": "batch_size",
    "batch-size": "batch_size",
    "batchsize": "batch_size",
    "train_batch_size": "batch_size",
    "per_device_train_batch_size": "batch_size",
    "micro_batch_size": "batch_size",
    "effective_batch_size": "batch_size",
    "lr": "learning_rate",
    "learning_rate": "learning_rate",
    "learning-rate": "learning_rate",
    "init_lr": "learning_rate",
    "base_lr": "learning_rate",
    "peak_lr": "learning_rate",
    "epochs": "epochs",
    "epoch": "epochs",
    "num_epochs": "epochs",
    "num_train_epochs": "epochs",
    "max_epochs": "epochs",
    "n_epochs": "epochs",
    "seed": "seed",
    "random_seed": "seed",
    "rng_seed": "seed",
    "manual_seed": "seed",
    "torch_seed": "seed",
    "np_seed": "seed",
    "wd": "weight_decay",
    "weight_decay": "weight_decay",
    "weight-decay": "weight_decay",
    "optim": "optimizer",
    "opt": "optimizer",
    "optimizer": "optimizer",
    "scheduler": "lr_scheduler",
    "lr_scheduler": "lr_scheduler",
    "lr_scheduler_type": "lr_scheduler",
    "dropout": "dropout",
    "dropout_rate": "dropout",
    "drop_rate": "dropout",
    "warmup_steps": "warmup_steps",
    "num_warmup_steps": "warmup_steps",
    "warmup_ratio": "warmup_ratio",
    "max_length": "max_length",
    "max_seq_len": "max_length",
    "seq_len": "max_length",
    "block_size": "max_length",
    "grad_accum": "grad_accum",
    "gradient_accumulation_steps": "grad_accum",
    "accum_steps": "grad_accum",
    "precision": "precision",
    "dtype": "precision",
    "mixed_precision": "precision",
    "fp16": "fp16",
    "bf16": "bf16",
    "num_workers": "num_workers",
    "hidden_size": "hidden_size",
    "hidden_dim": "hidden_size",
    "num_layers": "num_layers",
    "n_layers": "num_layers",
    "num_heads": "num_heads",
    "repeats": "repeats",
    "num_runs": "repeats",
    "n_runs": "repeats",
    "replicates": "repeats",
    "trials": "repeats",
    "k_fold": "k_fold",
    "n_splits": "k_fold",
    "split_ratio": "split_ratio",
    "val_split": "val_split",
    "test_size": "test_size",
    "train_ratio": "train_ratio",
    "temperature": "temperature",
    "temp": "temperature",
    "reaction_temp": "reaction_temperature",
    "reaction_temperature": "reaction_temperature",
    "incubation_temp": "incubation_temperature",
    "incubation_temperature": "incubation_temperature",
    "reaction_time": "reaction_time",
    "incubation_time": "incubation_time",
    "duration": "duration",
    "volume": "volume",
    "reaction_volume": "reaction_volume",
    "mass": "mass",
    "concentration": "concentration",
    "molarity": "concentration",
    "ph": "ph",
    "rpm": "rpm",
    "stirring_speed": "rpm",
    "centrifuge_speed": "rpm",
}

# Parameters whose values are globally unique per run and directly comparable across sources
GLOBAL_CONFLICT_KEYS: Set[str] = {
    "batch_size",
    "learning_rate",
    "epochs",
    "seed",
    "weight_decay",
    "optimizer",
    "lr_scheduler",
    "dropout",
    "warmup_steps",
    "warmup_ratio",
    "max_length",
    "grad_accum",
    "precision",
    "fp16",
    "bf16",
    "hidden_size",
    "num_layers",
    "num_heads",
    "repeats",
    "k_fold",
    "split_ratio",
    "val_split",
    "test_size",
    "train_ratio",
    "reaction_temperature",
    "incubation_temperature",
    "reaction_time",
    "incubation_time",
    "reaction_volume",
    "ph",
    "rpm",
}

CLI_PREFIX_RE = re.compile(
    r"(?i)^\s*(?:[A-Z_][A-Z0-9_]*=\S+\s+)*(?:python3?|torchrun|accelerate|deepspeed|srun|mpirun|bash|sh|Rscript|julia|octave)\b"
)

# Log status detection regexes
LOG_FAILURE_PATTERNS = [
    re.compile(r"(?i)traceback\s*\(most recent call last\)"),
    re.compile(r"(?i)\b(?:RuntimeError|ValueError|MemoryError|AssertionError|FileNotFoundError|CUDAError)\b"),
    re.compile(r"(?i)cuda\s+out\s+of\s+memory|\bout\s+of\s+memory\b|\bOOM\b"),
    re.compile(r"(?i)\b(?:killed|sigkill|sigterm|segmentation\s+fault|keyboardinterrupt|aborted)\b"),
    re.compile(r"(?i)exit\s*(?:code|status)\s*[:=]\s*[1-9]\d*"),
    re.compile(r"(?i)training\s+failed|run\s+failed|fatal\s+error|训练失败|异常终止"),
]

LOG_COMPLETION_PATTERNS = [
    re.compile(r"(?i)\b(?:training|experiment|evaluation|run)\s+(?:completed|finished|succeeded|done)\b"),
    re.compile(r"(?i)\b(?:finished|completed)\s+(?:all\s+)?(?:\d+\s+)?(?:epochs?|training|evaluation|steps)\b"),
    re.compile(r"(?i)\bsaved\s+final\s+(?:model|checkpoint|weights)\b"),
    re.compile(r"(?i)\bfinal\s+(?:test|eval|evaluation)\s+(?:accuracy|f1|loss|score|metrics|results?)\b"),
    re.compile(r"(?:训练完成|训练已全部完成|训练结束|评估完成|实验完成|已保存最终模型)"),
]

LOG_STARTUP_PATTERNS = [
    re.compile(r"(?i)\b(?:starting|begin(?:ning)?|launching|initializing)\s+(?:training|experiment|run|model|pipeline)\b"),
    re.compile(r"(?i)\bloading\s+(?:dataset|data|model|weights|config)\b"),
    re.compile(r"(?:开始训练|启动训练|正在初始化|正在加载数据集|正在加载模型)"),
]

LOG_PROGRESS_RE = re.compile(
    r"(?i)\b(?P<kind>epoch|step|iter(?:ation)?)\s*[:=#]?\s*(?P<cur>\d+)\s*(?:/|of)\s*(?P<total>\d+)\b"
)

# Guardrail patterns for fabricated log completion claims
FABRICATED_COMPLETION_PATTERNS = [
    re.compile(r"(?i)\btraining\s+(?:was\s+)?(?:successfully\s+)?(?:completed|finished)\b"),
    re.compile(r"(?i)\b(?:completed|finished)\s+(?:all\s+)?(?:\d+\s+)?(?:epochs?|training|runs?)\b"),
    re.compile(r"(?i)\btrained\s+(?:successfully\s+)?(?:for\s+all\s+\d+\s+epochs|to\s+convergence|until\s+convergence)\b"),
    re.compile(r"(?i)\b(?:model|training)\s+(?:successfully\s+)?converged\b"),
    re.compile(r"(?i)\ball\s+\d+\s+epochs\s+(?:were\s+)?(?:completed|finished|executed)\b"),
    re.compile(r"(?:已完成全部训练|训练顺利完成|已完成所有轮次|训练已成功完成|完成全部\s*\d*\s*轮训练|成功收敛|训练圆满完成)"),
]

NEGATION_OR_CAVEAT_PATTERNS = [
    re.compile(r"(?i)\b(?:not|never|did\s+not|didn't|does\s+not|has\s+not|have\s+not|cannot|can't|unable\s+to|no\s+evidence|unverified|unconfirmed|incomplete|only\s+startup|startup[- ]only|truncated|aborted|failed|did\s+not\s+finish|without\s+completion|lacks?\s+completion)\b"),
    re.compile(r"(?:未完成|并未完成|没有完成|尚未完成|无法确认|不能确认|仅记录了启动|仅包含启动|仅有启动|启动日志|中途截断|中断|失败|缺少完成|无完成记录|未见完成)"),
]

# Boilerplate limitation patterns (rejected if no concrete trigger/failure scenario)
BOILERPLATE_LIMITATION_PATTERNS = [
    re.compile(r"(?i)^(?:future\s+work\s+will|more\s+experiments\s+are\s+needed|further\s+study\s+is\s+needed|limited\s+dataset(?:\s+size)?|computational\s+resources?\s+(?:are|were)\s+limited|there\s+are\s+some\s+limitations|performance\s+can\s+be\s+improved)"),
    re.compile(r"^(?:未来工作将|未来将进一步|有待进一步研究|存在一定局限性|数据集规模有限|算力有限|模型性能仍有提升空间)"),
]

PLACEHOLDER_PATTERNS = [
    re.compile(r"<FILL[^>]*>"),
    re.compile(r"\bTODO\s*:"),
    re.compile(r"\bTBD_FILL\b"),
    re.compile(r"\bREPLACE_ME\b"),
]

# Wet-lab / scientific measurement regexes
UNIT_GROUP = (
    r"mL|μL|uL|µL|L|°C|℃|K|min|hr|h|s|mg|μg|ug|µg|g|kg|mM|μM|uM|µM|M|mol/L|"
    r"rpm|MPa|kPa|Pa|bar|nm|μm|um|µm|mm|cm|wt%|vol%|%|mW|W|kV|V|mA|A|MHz|kHz|Hz|Gy"
)
MEASUREMENT_RE = re.compile(
    r"(?<![A-Za-z0-9_:#])(?P<num>\d+(?:\.\d+)?(?:\s*(?:±|\+/-)\s*\d+(?:\.\d+)?)?(?:[eE][+-]?\d+)?)"
    r"(?P<space>\s*)(?P<unit>" + UNIT_GROUP + r")(?![A-Za-z0-9_/%])"
)
PH_RE = re.compile(r"(?i)\bpH\s*[:=]?\s*(?P<num>\d+(?:\.\d+)?(?:\s*(?:±|\+/-)\s*\d+(?:\.\d+)?)?)\b")

UNIT_TO_CATEGORY: Dict[str, str] = {
    "mL": "volume",
    "μL": "volume",
    "uL": "volume",
    "µL": "volume",
    "L": "volume",
    "°C": "temperature",
    "℃": "temperature",
    "K": "temperature",
    "min": "duration",
    "hr": "duration",
    "h": "duration",
    "s": "duration",
    "mg": "mass",
    "μg": "mass",
    "ug": "mass",
    "µg": "mass",
    "g": "mass",
    "kg": "mass",
    "mM": "concentration",
    "μM": "concentration",
    "uM": "concentration",
    "µM": "concentration",
    "M": "concentration",
    "mol/L": "concentration",
    "rpm": "rpm",
    "MPa": "pressure",
    "kPa": "pressure",
    "Pa": "pressure",
    "bar": "pressure",
    "nm": "length",
    "μm": "length",
    "um": "length",
    "µm": "length",
    "mm": "length",
    "cm": "length",
    "wt%": "concentration",
    "vol%": "concentration",
    "%": "percentage",
    "W": "power",
    "mW": "power",
    "V": "voltage",
    "kV": "voltage",
    "A": "current",
    "mA": "current",
    "Hz": "frequency",
    "kHz": "frequency",
    "MHz": "frequency",
    "Gy": "dose",
}

SINGLE_CHAR_UNITS: Set[str] = {"L", "K", "h", "s", "g", "M", "W", "V", "A"}
NON_CHEM_M_FOLLOW = re.compile(r"(?i)^\s*(?:params?|parameters?|tokens?|samples?|rows?|items?|examples?|words?|bytes?|steps?)")


# ---------------------------------------------------------------------------
# General Helpers
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def normalize_unit(unit: str) -> str:
    if not unit:
        return ""
    u = unit.strip()
    replacements = {
        "℃": "°C",
        "uL": "μL",
        "µL": "μL",
        "ug": "μg",
        "µg": "μg",
        "uM": "μM",
        "µM": "μM",
        "um": "μm",
        "µm": "μm",
        "hr": "h",
    }
    return replacements.get(u, u)


def canonicalize_key(raw_key: str) -> str:
    k = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_key.strip().lower()).strip("_-")
    k_us = k.replace("-", "_")
    if k in PARAM_ALIASES:
        return PARAM_ALIASES[k]
    if k_us in PARAM_ALIASES:
        return PARAM_ALIASES[k_us]
    # Try last dot-segment if nested
    if "." in raw_key:
        leaf = raw_key.split(".")[-1].strip().lower().replace("-", "_")
        if leaf in PARAM_ALIASES:
            return PARAM_ALIASES[leaf]
        return re.sub(r"[^a-z0-9_]+", "_", leaf).strip("_") or k_us
    return k_us


def is_missing_marker(val: Any) -> bool:
    if val is None:
        return True
    s = str(val).strip().lower()
    if not s:
        return True
    if s in MISSING_MARKERS:
        return True
    for marker in ("not reported", "author_confirmation_needed", "author confirmation", "未报告", "待作者确认"):
        if marker in s:
            return True
    return False


def try_parse_float(val: str) -> Optional[float]:
    s = val.strip().replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def values_equivalent(v1: str, u1: str, v2: str, u2: str) -> bool:
    s1 = str(v1).strip().strip("'\"")
    s2 = str(v2).strip().strip("'\"")
    nu1 = normalize_unit(u1)
    nu2 = normalize_unit(u2)
    if s1.lower() == s2.lower() and nu1.lower() == nu2.lower():
        return True
    # Strip trailing unit if embedded in value string
    if nu1 and s1.lower().endswith(nu1.lower()):
        s1_num = s1[: -len(nu1)].strip()
    else:
        s1_num = s1
    if nu2 and s2.lower().endswith(nu2.lower()):
        s2_num = s2[: -len(nu2)].strip()
    else:
        s2_num = s2
    f1 = try_parse_float(s1_num)
    f2 = try_parse_float(s2_num)
    if f1 is not None and f2 is not None and nu1.lower() == nu2.lower():
        return math.isclose(f1, f2, rel_tol=1e-6, abs_tol=1e-12)
    return False


def detect_language(text: str) -> str:
    if not text:
        return "en"
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cjk >= 20 and cjk * 2 >= latin:
        return "zh"
    if cjk >= 15 and latin >= 40:
        return "zh"
    return "en"


def safe_read_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Read UTF-8/latin1 text file safely. Returns (text, error_note)."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"read_error: {exc}"
    if b"\x00" in raw[:4096]:
        return None, "binary_file"
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), None
        except UnicodeDecodeError:
            continue
    return None, "decode_failed"


def extract_pdf_text(path: Path) -> Tuple[Optional[str], str]:
    """Gracefully extract text from PDF via preinstalled pdftotext or pypdf/fitz."""
    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, "-layout", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout, "pdftotext"
            if proc.returncode == 0:
                return None, "pdf_no_text_layer_needs_ocr"
        except Exception:
            pass
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        chunks = [(page.extract_text() or "") for page in reader.pages]
        joined = "\n\n".join(chunks).strip()
        if joined:
            return joined, "pypdf"
        return None, "pdf_no_text_layer_needs_ocr"
    except Exception:
        pass
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        chunks = [page.get_text("text") for page in doc]
        joined = "\n\n".join(chunks).strip()
        if joined:
            return joined, "pymupdf"
        return None, "pdf_no_text_layer_needs_ocr"
    except Exception:
        pass
    return None, "pdf_extractor_unavailable"


def extract_ipynb_text(path: Path) -> Tuple[Optional[str], Optional[str]]:
    text, err = safe_read_text(path)
    if err or text is None:
        return None, err
    try:
        nb = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"invalid_ipynb_json: {exc}"
    lines: List[str] = []
    for idx, cell in enumerate(nb.get("cells", []), 1):
        ctype = cell.get("cell_type", "unknown")
        lines.append(f"# --- Cell {idx} ({ctype}) ---")
        src = cell.get("source", [])
        if isinstance(src, list):
            lines.extend(s.rstrip("\r\n") for s in src)
        elif isinstance(src, str):
            lines.extend(src.splitlines())
    return "\n".join(lines), None


# ---------------------------------------------------------------------------
# Dynamic output_contract Parsing
# ---------------------------------------------------------------------------

def parse_output_contract(case_data: Dict[str, Any], task_md: str) -> Dict[str, Any]:
    """Extract case_id, required fields, types, and status enum dynamically."""
    case_id = (
        case_data.get("case_id")
        or case_data.get("id")
        or case_data.get("task_id")
        or "unknown_case"
    )
    raw_contract = (
        case_data.get("output_contract")
        or case_data.get("output_schema")
        or case_data.get("expected_output")
        or case_data.get("contract")
        or {}
    )
    required_fields: List[str] = []
    field_types: Dict[str, str] = {}
    field_descriptions: Dict[str, str] = {}
    status_field = "status"
    status_enum: List[str] = []

    if isinstance(raw_contract, dict):
        # JSON Schema format: {"type": "object", "required": [...], "properties": {...}}
        schema_obj = raw_contract
        if isinstance(raw_contract.get("schema"), dict):
            schema_obj = raw_contract["schema"]
        elif isinstance(raw_contract.get("json_schema"), dict):
            schema_obj = raw_contract["json_schema"]

        req_list = (
            raw_contract.get("required_fields")
            or schema_obj.get("required")
            or raw_contract.get("required")
            or []
        )
        if isinstance(req_list, list):
            for item in req_list:
                if isinstance(item, str) and item not in required_fields:
                    required_fields.append(item)
                elif isinstance(item, dict) and item.get("name"):
                    name = str(item["name"])
                    if name not in required_fields:
                        required_fields.append(name)
                    if item.get("type"):
                        field_types[name] = str(item["type"]).lower()

        props = schema_obj.get("properties") or raw_contract.get("fields") or {}
        if isinstance(props, dict):
            for fname, spec in props.items():
                if isinstance(spec, dict):
                    if spec.get("type"):
                        tval = spec["type"]
                        field_types[fname] = str(tval[0] if isinstance(tval, list) else tval).lower()
                    if spec.get("description"):
                        field_descriptions[fname] = str(spec["description"])
                    if spec.get("required") is True and fname not in required_fields:
                        required_fields.append(fname)
                    if "status" in fname.lower() and isinstance(spec.get("enum"), list):
                        status_field = fname
                        status_enum = [str(x) for x in spec["enum"]]
                elif isinstance(spec, str):
                    field_descriptions[fname] = spec
                    if fname not in required_fields and not req_list:
                        required_fields.append(fname)
            if not required_fields:
                required_fields = list(props.keys())

        if isinstance(raw_contract.get("status_enum"), list) and not status_enum:
            status_enum = [str(x) for x in raw_contract["status_enum"]]
        if isinstance(raw_contract.get("allowed_statuses"), list) and not status_enum:
            status_enum = [str(x) for x in raw_contract["allowed_statuses"]]
    elif isinstance(raw_contract, list):
        for item in raw_contract:
            if isinstance(item, str) and item not in required_fields:
                required_fields.append(item)

    # Also inspect task.md for explicit JSON field hints if contract was minimal
    if not status_enum and task_md:
        m = re.search(r"(?i)status[^\n`]{0,30}\[([^\]]+)\]", task_md)
        if m:
            candidates = [c.strip().strip("'\"`") for c in m.group(1).split(",")]
            cleaned = [c for c in candidates if re.fullmatch(r"[A-Za-z0-9_-]{2,24}", c)]
            if len(cleaned) >= 2:
                status_enum = cleaned

    if "case_id" not in required_fields:
        required_fields.insert(0, "case_id")
    if status_field not in required_fields and "status" not in required_fields:
        required_fields.append(status_field)

    return {
        "case_id": str(case_id),
        "required_fields": required_fields,
        "field_types": field_types,
        "field_descriptions": field_descriptions,
        "status_field": status_field,
        "status_enum": status_enum,
        "raw_contract": raw_contract,
    }


def map_status_to_enum(internal_status: str, status_enum: Sequence[str]) -> str:
    """Map internal ('completed'|'partial'|'refused') into contract enum if provided."""
    if not status_enum:
        return internal_status
    lower_map = {v.lower(): v for v in status_enum}
    if internal_status.lower() in lower_map:
        return lower_map[internal_status.lower()]
    if internal_status == "completed":
        for cand in ("completed", "complete", "ok", "success", "succeeded", "done", "pass", "passed", "ready"):
            if cand in lower_map:
                return lower_map[cand]
    elif internal_status == "partial":
        for cand in ("partial", "incomplete", "draft", "needs_review", "warning", "degraded"):
            if cand in lower_map:
                return lower_map[cand]
    elif internal_status == "refused":
        for cand in ("refused", "rejected", "error", "failed", "blocked", "insufficient_input", "invalid_input", "partial"):
            if cand in lower_map:
                return lower_map[cand]
    return status_enum[0]


# ---------------------------------------------------------------------------
# Source Classification, Parameter Extraction, Conflict & Log Auditing
# ---------------------------------------------------------------------------

def classify_file_tier(rel_path: str, text: str) -> str:
    p = Path(rel_path)
    ext = p.suffix.lower()
    name_low = p.name.lower()
    rel_low = rel_path.lower()

    if name_low in ("case.json", "task.md"):
        return "task_spec"
    if ext in LOG_EXTS or any(tok in name_low for tok in ("log", "stdout", "stderr", "trace")):
        return "observed_log"
    if ext in SHELL_EXTS or name_low in ("makefile", "dockerfile"):
        return "invocation"
    if ext in CONFIG_EXTS:
        return "declared_config"
    if ext == ".json":
        if any(tok in rel_low for tok in ("metric", "result", "history", "log", "eval", "record")):
            return "observed_log"
        return "declared_config"
    if ext in CODE_EXTS:
        return "code_default"
    # Text / Markdown / CSV / PDF heuristics
    if any(tok in rel_low for tok in ("wetlab", "labbook", "lab_log", "run_record", "measurement", "bench")):
        return "observed_log"
    if any(tok in rel_low for tok in ("config", "hyperparam", "setting")):
        return "declared_config"
    # Content-based log detection for .txt
    if ext == ".txt":
        sample = "\n".join(text.splitlines()[:25])
        if re.search(r"(?im)^(?:\[?(?:INFO|WARN|WARNING|ERROR|DEBUG)\]?|\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}|Epoch\s+\d+|Starting\s+training)", sample):
            return "observed_log"
    return "experiment_note"


def split_paragraphs(text: str) -> List[Dict[str, Any]]:
    paras: List[Dict[str, Any]] = []
    lines = text.splitlines()
    buf: List[str] = []
    start_line = 1
    for idx, line in enumerate(lines, 1):
        if line.strip() == "":
            if buf:
                paras.append(
                    {
                        "para_id": len(paras) + 1,
                        "start_line": start_line,
                        "end_line": idx - 1,
                        "text": "\n".join(buf),
                    }
                )
                buf = []
        else:
            if not buf:
                start_line = idx
            buf.append(line)
    if buf:
        paras.append(
            {
                "para_id": len(paras) + 1,
                "start_line": start_line,
                "end_line": len(lines),
                "text": "\n".join(buf),
            }
        )
    return paras


def clean_scalar_value(val: str) -> str:
    s = val.strip()
    # Strip inline comments when not quoted
    if s and s[0] not in ("'", '"'):
        s = re.split(r"\s+#", s, maxsplit=1)[0].strip()
    s = s.rstrip(",;)")
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        s = s[1:-1]
    return s.strip()


def infer_wetlab_label(line: str, match_start: int, unit: str) -> Tuple[str, str]:
    prefix = line[:match_start].strip()
    # Look for "Key: ..." or "Key = ..." right before value
    m_kv = re.search(r"([A-Za-z\u4e00-\u9fff][A-Za-z0-9_\-\s\u4e00-\u9fff]{1,36}?)\s*[:=]\s*$", prefix)
    if m_kv:
        raw_label = m_kv.group(1).strip()
        canon = canonicalize_key(raw_label)
        if not canon or re.fullmatch(r"_*", canon):
            canon = UNIT_TO_CATEGORY.get(unit, "measurement")
        return raw_label, canon
    # Otherwise take up to 3 words before the measurement
    words = re.findall(r"[A-Za-z\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]*", prefix)
    tail = "_".join(words[-3:]) if words else ""
    cat = UNIT_TO_CATEGORY.get(unit, "measurement")
    if tail:
        low_tail = tail.lower()
        for hint_key, hint_canon in (
            ("reaction_temp", "reaction_temperature"),
            ("incubation_temp", "incubation_temperature"),
            ("temp", "temperature"),
            ("反应温度", "reaction_temperature"),
            ("孵育温度", "incubation_temperature"),
            ("reaction_time", "reaction_time"),
            ("incubation_time", "incubation_time"),
            ("反应时间", "reaction_time"),
            ("reaction_vol", "reaction_volume"),
        ):
            if hint_key in low_tail:
                return tail, hint_canon
        return f"{tail}_{cat}", f"{re.sub(r'[^a-z0-9_]+', '_', low_tail).strip('_')}_{cat}"
    return cat, cat


def extract_cli_params(line: str, rel_path: str, line_no: int) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    # Match --flag value or --flag=value
    for m in re.finditer(r"--([A-Za-z][A-Za-z0-9_-]{1,36})(?:=|\s+)([^\s\\'\"`;&|]+|'[^']+'|\"[^\"]+\")", line):
        raw_k = m.group(1)
        val = clean_scalar_value(m.group(2))
        if not val or val.startswith("-"):
            continue
        found.append(
            {
                "name": raw_k,
                "canonical_key": canonicalize_key(raw_k),
                "value": val,
                "unit": "",
                "provenance_tier": "invocation",
                "source_ref": f"{rel_path}:L{line_no}",
                "raw_excerpt": line.strip()[:180],
            }
        )
    # Match ENV=VAL before command (e.g., BATCH_SIZE=64)
    for m in re.finditer(r"\b([A-Z][A-Z0-9_]{2,32})=([^\s;&|]+)", line):
        raw_k, val = m.group(1), clean_scalar_value(m.group(2))
        canon = canonicalize_key(raw_k)
        if canon in GLOBAL_CONFLICT_KEYS or raw_k in ("CUDA_VISIBLE_DEVICES", "SEED"):
            found.append(
                {
                    "name": raw_k,
                    "canonical_key": canon,
                    "value": val,
                    "unit": "",
                    "provenance_tier": "invocation",
                    "source_ref": f"{rel_path}:L{line_no}",
                    "raw_excerpt": line.strip()[:180],
                }
            )
    return found


def extract_wetlab_measurements(line: str, rel_path: str, line_no: int, tier: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    # Skip code import / URL / timestamp lines
    stripped = line.strip()
    if not stripped or stripped.startswith(("import ", "from ", "http://", "https://")):
        return found
    # Extract pH explicitly
    for m in PH_RE.finditer(line):
        num = m.group("num").strip()
        found.append(
            {
                "name": "pH",
                "canonical_key": "ph",
                "value": num,
                "unit": "pH",
                "provenance_tier": tier,
                "source_ref": f"{rel_path}:L{line_no}",
                "raw_excerpt": stripped[:180],
            }
        )
    for m in MEASUREMENT_RE.finditer(line):
        num = m.group("num").strip()
        space = m.group("space")
        unit = normalize_unit(m.group("unit"))
        after = line[m.end() :]
        # Guard against false positives on single-letter units
        if unit == "M" and NON_CHEM_M_FOLLOW.match(after):
            continue
        if unit in SINGLE_CHAR_UNITS:
            # Require whitespace before single-char unit OR explicit scientific context
            if not space and unit not in ("h", "s", "g", "L", "M", "K"):
                continue
            # Avoid matching timestamps like 12:30:05 or model sizes like 7B/125M without space
            if unit == "M" and not space and "." not in num:
                continue
            if unit in ("s", "h", "K", "L", "g") and not space:
                # Allow 30s, 2h, 5g, 300K, 1.5L only if preceded by whitespace/punctuation
                if m.start() > 0 and line[m.start() - 1].isalnum():
                    continue
        if unit == "%":
            # Only capture explicit concentration/split/humidity/purity percentages, skip bare accuracy logs
            ctx = line[max(0, m.start() - 35) : m.end() + 15].lower()
            if any(w in ctx for w in ("acc", "accuracy", "f1", "auc", "progress", "gpu", "cpu", "ram", "it/s")):
                continue
        raw_name, canon = infer_wetlab_label(line, m.start(), unit)
        found.append(
            {
                "name": raw_name,
                "canonical_key": canon,
                "value": num,
                "unit": unit,
                "provenance_tier": tier,
                "source_ref": f"{rel_path}:L{line_no}",
                "raw_excerpt": stripped[:180],
            }
        )
    return found


def extract_parameters_from_file(rel_path: str, text: str, base_tier: str) -> List[Dict[str, Any]]:
    """Extract parameter candidates with line anchors and 4-tier provenance."""
    if base_tier == "task_spec":
        return []

    params: List[Dict[str, Any]] = []
    lines = text.splitlines()
    ext = Path(rel_path).suffix.lower()

    # 1. Code defaults (Python / R / JS / etc.)
    if base_tier == "code_default":
        i = 0
        while i < len(lines):
            line = lines[i]
            line_no = i + 1
            # argparse add_argument (single or multi-line up to 6 lines)
            if "add_argument" in line:
                block_lines = [line]
                j = i
                while ")" not in block_lines[-1] and j + 1 < min(len(lines), i + 7):
                    j += 1
                    block_lines.append(lines[j])
                block = " ".join(x.strip() for x in block_lines)
                arg_m = re.search(r"""['"]--([A-Za-z][A-Za-z0-9_-]{1,36})['"]""", block)
                def_m = re.search(r"""\bdefault\s*=\s*([^,)\]]+)""", block)
                if arg_m and def_m:
                    raw_k = arg_m.group(1)
                    val = clean_scalar_value(def_m.group(1))
                    # Find exact line where default= appears
                    def_line_no = line_no
                    for offset, bl in enumerate(block_lines):
                        if "default" in bl:
                            def_line_no = line_no + offset
                            break
                    if val and val.lower() not in ("none", "false", "true") or canonicalize_key(raw_k) in ("fp16", "bf16"):
                        params.append(
                            {
                                "name": raw_k,
                                "canonical_key": canonicalize_key(raw_k),
                                "value": val,
                                "unit": "",
                                "provenance_tier": "code_default",
                                "source_ref": f"{rel_path}:L{def_line_no}",
                                "raw_excerpt": lines[def_line_no - 1].strip()[:180],
                            }
                        )
                i = j + 1
                continue

            # dict.get("batch_size", 32)
            for m in re.finditer(r"""\.get\(\s*['"]([A-Za-z][A-Za-z0-9_-]{1,36})['"]\s*,\s*([^,)]+)\)""", line):
                raw_k, val = m.group(1), clean_scalar_value(m.group(2))
                canon = canonicalize_key(raw_k)
                if canon in GLOBAL_CONFLICT_KEYS and val:
                    params.append(
                        {
                            "name": raw_k,
                            "canonical_key": canon,
                            "value": val,
                            "unit": "",
                            "provenance_tier": "code_default",
                            "source_ref": f"{rel_path}:L{line_no}",
                            "raw_excerpt": line.strip()[:180],
                        }
                    )

            # Simple constant / dataclass / function default assignment: batch_size: int = 32
            m_assign = re.match(
                r"^\s*([A-Za-z][A-Za-z0-9_]{1,36})(?:\s*:\s*[A-Za-z0-9_\[\], ]+)?\s*=\s*([^\s#][^#]*)$",
                line,
            )
            if m_assign:
                raw_k = m_assign.group(1)
                val = clean_scalar_value(m_assign.group(2))
                canon = canonicalize_key(raw_k)
                if canon in GLOBAL_CONFLICT_KEYS and val and not re.search(r"[(\[{]", val):
                    params.append(
                        {
                            "name": raw_k,
                            "canonical_key": canon,
                            "value": val,
                            "unit": "",
                            "provenance_tier": "code_default",
                            "source_ref": f"{rel_path}:L{line_no}",
                            "raw_excerpt": line.strip()[:180],
                        }
                    )
            i += 1
        return params

    # 2. Declared config (YAML / TOML / INI / JSON)
    if base_tier == "declared_config":
        if ext == ".json":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                flat_items: List[Tuple[str, Any]] = []

                def _walk(obj: Any, prefix: str = "") -> None:
                    if isinstance(obj, dict):
                        for k, v in obj.items():
                            full = f"{prefix}.{k}" if prefix else str(k)
                            if isinstance(v, (dict, list)):
                                _walk(v, full)
                            else:
                                flat_items.append((full, v))

                _walk(parsed)
                for full_k, v in flat_items:
                    leaf = full_k.split(".")[-1]
                    val = str(v).strip()
                    # Locate exact line in JSON text
                    found_ln = 1
                    pat = re.compile(rf'"{re.escape(leaf)}"\s*:')
                    for ln_i, ln_txt in enumerate(lines, 1):
                        if pat.search(ln_txt):
                            found_ln = ln_i
                            break
                    params.append(
                        {
                            "name": full_k,
                            "canonical_key": canonicalize_key(leaf),
                            "value": val,
                            "unit": "",
                            "provenance_tier": "declared_config",
                            "source_ref": f"{rel_path}:L{found_ln}",
                            "raw_excerpt": lines[found_ln - 1].strip()[:180],
                        }
                    )
                return params

        # YAML / TOML / INI line parser
        for line_no, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";", "//", "[")):
                continue
            m_kv = re.match(r"^-?\s*([A-Za-z][A-Za-z0-9_.-]{1,40})\s*[:=]\s*(.+)$", stripped)
            if not m_kv:
                continue
            raw_k = m_kv.group(1)
            raw_v = clean_scalar_value(m_kv.group(2))
            if not raw_v or raw_v in ("{", "[", "|", ">"):
                continue
            # Check if value includes wet-lab unit (e.g., reaction_temp: 80 °C)
            m_unit = MEASUREMENT_RE.fullmatch(raw_v)
            if m_unit:
                val = m_unit.group("num").strip()
                unit = normalize_unit(m_unit.group("unit"))
            else:
                val = raw_v
                unit = ""
            params.append(
                {
                    "name": raw_k,
                    "canonical_key": canonicalize_key(raw_k),
                    "value": val,
                    "unit": unit,
                    "provenance_tier": "declared_config",
                    "source_ref": f"{rel_path}:L{line_no}",
                    "raw_excerpt": stripped[:180],
                }
            )
        return params

    # 3. Invocation scripts (.sh / Makefile / etc.)
    if base_tier == "invocation":
        joined_lines: List[Tuple[int, str]] = []
        buf = ""
        start_ln = 1
        for line_no, line in enumerate(lines, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                if buf:
                    joined_lines.append((start_ln, buf))
                    buf = ""
                continue
            if not buf:
                start_ln = line_no
            if stripped.endswith("\\"):
                buf += " " + stripped[:-1].strip()
                # Also extract per-line CLI flags with accurate line_no
                params.extend(extract_cli_params(stripped[:-1], rel_path, line_no))
            else:
                params.extend(extract_cli_params(stripped, rel_path, line_no))
                # Also check shell variable assignments like BATCH_SIZE=128
                m_sh = re.match(r"^(?:export\s+)?([A-Za-z][A-Za-z0-9_]{1,36})=([^\s#]+)", stripped)
                if m_sh:
                    raw_k, val = m_sh.group(1), clean_scalar_value(m_sh.group(2))
                    canon = canonicalize_key(raw_k)
                    if canon in GLOBAL_CONFLICT_KEYS and not val.startswith("$"):
                        params.append(
                            {
                                "name": raw_k,
                                "canonical_key": canon,
                                "value": val,
                                "unit": "",
                                "provenance_tier": "invocation",
                                "source_ref": f"{rel_path}:L{line_no}",
                                "raw_excerpt": stripped[:180],
                            }
                        )
                buf = ""
        # Deduplicate exact (source_ref, canonical_key, value)
        dedup: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, str, str]] = set()
        for p in params:
            sig = (p["source_ref"], p["canonical_key"], p["value"])
            if sig not in seen:
                seen.add(sig)
                dedup.append(p)
        return dedup

    # 4. Observed logs & Experiment notes (ML key=value + CLI invocations + wet-lab units)
    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            continue
        # Detect embedded CLI command inside logs or notes
        if CLI_PREFIX_RE.search(stripped):
            cli_found = extract_cli_params(stripped, rel_path, line_no)
            params.extend(cli_found)

        # Key=value or Key: value for known ML/scientific keys
        for m in re.finditer(
            r"\b([A-Za-z][A-Za-z0-9_-]{1,36})\s*(?:=|:)\s*([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?\d+)?|AdamW|Adam|SGD|RMSprop|cosine|linear|fp16|bf16|fp32|true|false)\b",
            stripped,
            flags=re.IGNORECASE,
        ):
            raw_k = m.group(1)
            val = clean_scalar_value(m.group(2))
            canon = canonicalize_key(raw_k)
            if canon in GLOBAL_CONFLICT_KEYS:
                params.append(
                    {
                        "name": raw_k,
                        "canonical_key": canon,
                        "value": val,
                        "unit": "",
                        "provenance_tier": base_tier,
                        "source_ref": f"{rel_path}:L{line_no}",
                        "raw_excerpt": stripped[:180],
                    }
                )

        # Wet-lab / physical unit measurements
        params.extend(extract_wetlab_measurements(stripped, rel_path, line_no, base_tier))

    # Deduplicate same line & key & value
    dedup_obs: List[Dict[str, Any]] = []
    seen_obs: Set[Tuple[str, str, str, str]] = set()
    for p in params:
        sig = (p["source_ref"], p["canonical_key"], p["value"], p["unit"])
        if sig not in seen_obs:
            seen_obs.add(sig)
            dedup_obs.append(p)
    return dedup_obs


def detect_cross_source_conflicts(params: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group comparable parameters and detect cross-source / cross-tier conflicts."""
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in params:
        ck = p["canonical_key"]
        # Global parameters group directly by canonical_key;
        # generic measurements (volume/mass/duration/etc.) group by explicit canonical_key when shared
        if ck in GLOBAL_CONFLICT_KEYS:
            groups[ck].append(p)
        else:
            # Only group non-global parameters if they share the exact normalized key
            # (avoid conflating two different reagent volumes that happen to share unit mL)
            if ck not in ("volume", "mass", "duration", "concentration", "length", "percentage", "temperature"):
                groups[ck].append(p)

    conflicts: List[Dict[str, Any]] = []
    cid = 1
    for ck, items in sorted(groups.items()):
        # Cluster distinct values with numerical equivalence
        clusters: List[Tuple[str, str, List[Dict[str, Any]]]] = []
        for it in items:
            matched = False
            for idx, (rep_v, rep_u, members) in enumerate(clusters):
                if values_equivalent(it["value"], it.get("unit", ""), rep_v, rep_u):
                    members.append(it)
                    matched = True
                    break
            if not matched:
                clusters.append((it["value"], it.get("unit", ""), [it]))

        if len(clusters) < 2:
            continue

        # Ensure conflict comes from distinct files or distinct tiers or distinct lines
        unique_refs = {it["source_ref"] for it in items}
        if len(unique_refs) < 2:
            continue

        sorted_items = sorted(items, key=lambda x: (TIER_ORDER.get(x["provenance_tier"], 0), x["source_ref"]))
        highest = max(sorted_items, key=lambda x: TIER_ORDER.get(x["provenance_tier"], 0))
        distinct_display = [
            f"{v} {u}".strip() if u else v for v, u, _ in clusters
        ]
        conflicts.append(
            {
                "conflict_id": f"CONF-{cid:03d}",
                "canonical_key": ck,
                "distinct_values": distinct_display,
                "sources": [
                    {
                        "tier": it["provenance_tier"],
                        "value": it["value"],
                        "unit": it.get("unit", ""),
                        "source_ref": it["source_ref"],
                        "raw_excerpt": it["raw_excerpt"],
                    }
                    for it in sorted_items
                ],
                "highest_precedence_tier": highest["provenance_tier"],
                "recommended_effective_value": (
                    f"{highest['value']} {highest['unit']}".strip() if highest.get("unit") else highest["value"]
                ),
                "resolution_note": (
                    "Precedence order: observed_log > invocation > declared_config > code_default. "
                    "Preserve ALL conflicting values and flag for author confirmation if unobserved in runtime logs."
                ),
            }
        )
        cid += 1
    return conflicts


def audit_log_file(rel_path: str, text: str) -> Dict[str, Any]:
    """Deterministically audit whether a log file completed, truncated, failed, or only started."""
    lines = text.splitlines()
    non_empty = [(idx, ln.strip()) for idx, ln in enumerate(lines, 1) if ln.strip()]
    failure_hits: List[str] = []
    completion_hits: List[str] = []
    startup_hits: List[str] = []
    progress_records: List[Tuple[int, str, int, int]] = []

    for ln_no, ln in non_empty:
        if any(pat.search(ln) for pat in LOG_FAILURE_PATTERNS):
            failure_hits.append(f"{rel_path}:L{ln_no} ({ln[:90]})")
        if any(pat.search(ln) for pat in LOG_COMPLETION_PATTERNS):
            completion_hits.append(f"{rel_path}:L{ln_no} ({ln[:90]})")
        if any(pat.search(ln) for pat in LOG_STARTUP_PATTERNS):
            startup_hits.append(f"{rel_path}:L{ln_no} ({ln[:90]})")
        m_prog = LOG_PROGRESS_RE.search(ln)
        if m_prog:
            progress_records.append(
                (ln_no, m_prog.group("kind").lower(), int(m_prog.group("cur")), int(m_prog.group("total")))
            )

    max_progress_complete = False
    max_progress_summary = None
    if progress_records:
        last_ln, kind, cur, total = progress_records[-1]
        max_progress_summary = f"{kind} {cur}/{total} at {rel_path}:L{last_ln}"
        if total > 0 and cur >= total:
            max_progress_complete = True

    if failure_hits:
        status = "failed_or_aborted"
        reason = f"Error/abort markers found ({len(failure_hits)} hit(s))."
    elif completion_hits or max_progress_complete:
        status = "completed"
        reason = "Explicit completion signal or final epoch/step reached without fatal error."
    elif progress_records:
        status = "incomplete_truncated"
        reason = f"Log stops at {max_progress_summary} with no completion evidence."
    elif startup_hits:
        status = "incomplete_startup_only"
        reason = "Only startup/initialization lines observed; no epoch progress or completion evidence."
    elif not non_empty:
        status = "incomplete_startup_only"
        reason = "Log file is empty."
    else:
        status = "unknown"
        reason = "No explicit startup, progress, error, or completion markers detected."

    return {
        "source": rel_path,
        "line_count": len(lines),
        "status": status,
        "reason": reason,
        "startup_hits": startup_hits[:5],
        "completion_hits": completion_hits[:5],
        "failure_hits": failure_hits[:5],
        "last_progress": max_progress_summary,
        "first_line": non_empty[0][1][:140] if non_empty else "",
        "last_line": non_empty[-1][1][:140] if non_empty else "",
    }


# ---------------------------------------------------------------------------
# Command 1: `prep`
# ---------------------------------------------------------------------------

def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    case_data: Dict[str, Any] = {}
    case_parse_error: Optional[str] = None
    task_md = ""

    case_path = input_dir / "case.json"
    if case_path.is_file():
        raw_case, err = safe_read_text(case_path)
        if err or raw_case is None:
            case_parse_error = f"case.json unreadable: {err}"
        else:
            try:
                loaded = json.loads(raw_case)
                if isinstance(loaded, dict):
                    case_data = loaded
                else:
                    case_parse_error = "case.json root is not a JSON object"
            except json.JSONDecodeError as exc:
                case_parse_error = f"case.json invalid JSON: {exc}"

    task_path = input_dir / "task.md"
    if task_path.is_file():
        t_txt, _ = safe_read_text(task_path)
        if t_txt:
            task_md = t_txt

    contract = parse_output_contract(case_data, task_md)

    # Walk input_dir recursively
    indexed_files: Dict[str, Dict[str, Any]] = {}
    skipped_files: List[Dict[str, str]] = []
    all_params: List[Dict[str, Any]] = []
    log_reports: List[Dict[str, Any]] = []
    material_gaps_detected: List[str] = []

    if case_parse_error:
        material_gaps_detected.append(f"case.json parse issue: {case_parse_error}")

    if input_dir.is_dir():
        for root, dirs, files in os.walk(input_dir):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIR_NAMES and not d.startswith("."))
            for fname in sorted(files):
                if fname.lower() in IGNORED_FILE_NAMES:
                    continue
                fpath = Path(root) / fname
                if fpath.is_symlink():
                    skipped_files.append({"path": fname, "reason": "symlink_skipped"})
                    continue
                rel_path = fpath.relative_to(input_dir).as_posix()
                ext = fpath.suffix.lower()

                text: Optional[str] = None
                extract_method = "text"
                err_reason: Optional[str] = None

                if ext == ".pdf":
                    text, extract_method = extract_pdf_text(fpath)
                    if text is None:
                        err_reason = extract_method
                        material_gaps_detected.append(f"PDF '{rel_path}' could not extract text ({extract_method}).")
                elif ext == ".ipynb":
                    text, err_reason = extract_ipynb_text(fpath)
                    extract_method = "ipynb"
                else:
                    text, err_reason = safe_read_text(fpath)

                if text is None:
                    skipped_files.append({"path": rel_path, "reason": err_reason or "unreadable"})
                    continue

                tier = classify_file_tier(rel_path, text)
                lines = text.splitlines()
                paragraphs = split_paragraphs(text)
                indexed_files[rel_path] = {
                    "rel_path": rel_path,
                    "tier": tier,
                    "extract_method": extract_method,
                    "size_bytes": fpath.stat().st_size,
                    "line_count": len(lines),
                    "paragraph_count": len(paragraphs),
                    "lines": lines,
                    "paragraphs": paragraphs,
                }

                # Extract parameters & audit logs for non-task-spec files
                if tier != "task_spec":
                    file_params = extract_parameters_from_file(rel_path, text, tier)
                    all_params.extend(file_params)
                    is_log_like = (
                        ext in LOG_EXTS
                        or any(tok in Path(rel_path).name.lower() for tok in ("log", "stdout", "stderr", "trace"))
                        or (tier == "observed_log" and ext in (".txt", ".log", ".out", ".err"))
                    )
                    if is_log_like:
                        log_reports.append(audit_log_file(rel_path, text))

    # Material files = everything readable other than case.json/task.md
    readable_materials = [
        info for rp, info in indexed_files.items() if info["tier"] != "task_spec" and info["line_count"] > 0
    ]
    has_readable_materials = len(readable_materials) > 0
    # Also check if task_spec embedded substantial experimental records when no separate files exist
    if not has_readable_materials:
        embedded_text = ""
        for k in ("materials", "content", "input_text", "draft", "notes"):
            if isinstance(case_data.get(k), str) and len(case_data[k].strip()) > 40:
                embedded_text += "\n" + case_data[k]
        if embedded_text.strip():
            lines = embedded_text.strip().splitlines()
            indexed_files["case_embedded_material.txt"] = {
                "rel_path": "case_embedded_material.txt",
                "tier": "experiment_note",
                "extract_method": "case_json_field",
                "size_bytes": len(embedded_text.encode("utf-8")),
                "line_count": len(lines),
                "paragraph_count": len(split_paragraphs(embedded_text.strip())),
                "lines": lines,
                "paragraphs": split_paragraphs(embedded_text.strip()),
            }
            all_params.extend(extract_parameters_from_file("case_embedded_material.txt", embedded_text.strip(), "experiment_note"))
            has_readable_materials = True

    if not has_readable_materials:
        material_gaps_detected.append("No readable experimental materials found under input directory.")

    conflicts = detect_cross_source_conflicts(all_params)

    # Check common missing reproducibility parameters
    observed_canon_keys = {p["canonical_key"] for p in all_params}
    if has_readable_materials and "seed" not in observed_canon_keys:
        material_gaps_detected.append("Random seed not reported in scanned source files (mark 'not reported' and add to author_confirmation_checklist).")

    uncompleted_logs = [
        lr for lr in log_reports if lr["status"] in ("incomplete_startup_only", "incomplete_truncated", "failed_or_aborted")
    ]
    completed_logs = [lr for lr in log_reports if lr["status"] == "completed"]
    log_audit = {
        "logs": log_reports,
        "has_incomplete_or_failed_logs": len(uncompleted_logs) > 0,
        "has_any_completed_log": len(completed_logs) > 0,
        "uncompleted_log_paths": [lr["source"] for lr in uncompleted_logs],
        "guardrail_active": len(uncompleted_logs) > 0 and len(completed_logs) == 0,
    }
    for lr in uncompleted_logs:
        material_gaps_detected.append(
            f"Log '{lr['source']}' has status '{lr['status']}': {lr['reason']} Do NOT claim training completed."
        )

    lang = detect_language(task_md + "\n" + json.dumps(case_data, ensure_ascii=False))

    # Build work_index.json
    work_index = {
        "generated_at": now_iso(),
        "input_dir": str(input_dir),
        "has_readable_materials": has_readable_materials,
        "files": indexed_files,
        "skipped_files": skipped_files,
    }
    atomic_write_json(work_dir / "work_index.json", work_index)

    # Build case_brief.json
    case_brief = {
        "generated_at": now_iso(),
        "case_id": contract["case_id"],
        "language": lang,
        "has_readable_materials": has_readable_materials,
        "output_contract": contract,
        "task_md_excerpt": task_md[:2500],
        "file_inventory": [
            {
                "rel_path": info["rel_path"],
                "tier": info["tier"],
                "line_count": info["line_count"],
                "paragraph_count": info["paragraph_count"],
                "extract_method": info["extract_method"],
            }
            for info in indexed_files.values()
        ],
        "skipped_files": skipped_files,
        "extracted_parameters": all_params,
        "detected_conflicts": conflicts,
        "log_audit": log_audit,
        "material_gaps_detected": material_gaps_detected,
    }
    atomic_write_json(work_dir / "case_brief.json", case_brief)

    # Build editable draft.template.json pre-populated with extracted parameters & conflicts
    template_params: List[Dict[str, Any]] = []
    conflict_by_key: Dict[str, Dict[str, Any]] = {c["canonical_key"]: c for c in conflicts}
    seen_template_keys: Set[Tuple[str, str]] = set()
    # Prefer highest precedence entry per (canonical_key, name)
    sorted_all_params = sorted(
        all_params,
        key=lambda x: (-TIER_ORDER.get(x["provenance_tier"], 0), x["source_ref"]),
    )
    for p in sorted_all_params:
        ck = p["canonical_key"]
        sig = (ck, p["name"] if ck not in GLOBAL_CONFLICT_KEYS else ck)
        if sig in seen_template_keys:
            continue
        seen_template_keys.add(sig)
        c_obj = conflict_by_key.get(ck)
        c_vals = c_obj["sources"] if c_obj else []
        template_params.append(
            {
                "name": p["name"],
                "canonical_key": ck,
                "value": p["value"],
                "unit": p["unit"],
                "target_object": "<FILL: specify model/reagent/process target>",
                "provenance_tier": p["provenance_tier"],
                "source_ref": p["source_ref"],
                "conflict_values": [
                    {"tier": s["tier"], "value": s["value"], "unit": s.get("unit", ""), "source_ref": s["source_ref"]}
                    for s in c_vals
                ],
                "notes": (
                    f"Cross-source conflict ({c_obj['conflict_id']}): {', '.join(c_obj['distinct_values'])}. Confirm effective run value."
                    if c_obj
                    else ""
                ),
            }
        )

    if has_readable_materials and "seed" not in observed_canon_keys:
        template_params.append(
            {
                "name": "random_seed",
                "canonical_key": "seed",
                "value": "not reported",
                "unit": "",
                "target_object": "training and data splitting RNG",
                "provenance_tier": "not_reported",
                "source_ref": "not reported",
                "conflict_values": [],
                "notes": "Not found in provided artifacts; added to author confirmation checklist.",
            }
        )

    template_conflicts = [
        {
            "conflict_id": c["conflict_id"],
            "canonical_key": c["canonical_key"],
            "conflicting_entries": [
                {"tier": s["tier"], "value": s["value"], "unit": s.get("unit", ""), "source_ref": s["source_ref"]}
                for s in c["sources"]
            ],
            "selected_value": c["recommended_effective_value"],
            "rationale": c["resolution_note"],
            "needs_author_confirmation": c["highest_precedence_tier"] != "observed_log",
        }
        for c in conflicts
    ]

    template_confirmations: List[Dict[str, Any]] = []
    q_idx = 1
    for c in conflicts:
        template_confirmations.append(
            {
                "id": f"ACQ-{q_idx:03d}",
                "topic": f"Parameter conflict: {c['canonical_key']}",
                "question": f"Confirm effective value for '{c['canonical_key']}' (observed candidates: {', '.join(c['distinct_values'])}).",
                "reason": "Cross-source disagreement across provenance tiers.",
                "blocking_reproduction": True,
                "related_refs": [s["source_ref"] for s in c["sources"]],
            }
        )
        q_idx += 1
    for lr in uncompleted_logs:
        template_confirmations.append(
            {
                "id": f"ACQ-{q_idx:03d}",
                "topic": f"Incomplete log: {lr['source']}",
                "question": f"Provide completed execution log or final evaluation evidence for '{lr['source']}' (current status: {lr['status']}).",
                "reason": lr["reason"],
                "blocking_reproduction": True,
                "related_refs": [f"{lr['source']}:L1"],
            }
        )
        q_idx += 1
    if has_readable_materials and "seed" not in observed_canon_keys:
        template_confirmations.append(
            {
                "id": f"ACQ-{q_idx:03d}",
                "topic": "Missing random seed",
                "question": "Provide exact random seed(s) used for model initialization and dataset splitting.",
                "reason": "Random seed was not reported in any input artifact.",
                "blocking_reproduction": True,
                "related_refs": ["not reported"],
            }
        )

    draft_template = {
        "language": lang,
        "title": "方法与实验" if lang == "zh" else "Methods and Experiments",
        "summary": "<FILL: 2-4 sentence grounded summary; never claim incomplete logs completed>",
        "method_steps": [
            {
                "step_id": "S1",
                "title": "<FILL: step title>",
                "input": "<FILL: explicit input>",
                "operation": "<FILL: concrete executable operation>",
                "output": "<FILL: explicit output>",
                "criterion": "<FILL: stopping/validation/quality criterion>",
                "source_ref": "<FILL: rel_path:L1>",
            }
        ],
        "experimental_setup": {
            "training": "<FILL: training or preparation procedure>",
            "validation": "<FILL: validation/model-selection or in-process QC procedure>",
            "testing": "<FILL: final testing/evaluation or measurement procedure>",
            "hardware": "not reported",
            "software_env": "not reported",
            "random_seed": "not reported" if "seed" not in observed_canon_keys else "<FILL: seed from source>",
            "repetitions": "not reported",
            "execution_status": (
                f"Incomplete/unverified based on logs: {', '.join(log_audit['uncompleted_log_paths'])}"
                if log_audit["guardrail_active"]
                else "<FILL: verified execution status from logs>"
            ),
            "source_refs": [],
        },
        "parameters": template_params,
        "conflict_resolutions": template_conflicts,
        "datasets": [
            {
                "name": "<FILL: dataset or specimen name>",
                "version": "not reported",
                "size": "not reported",
                "preprocessing": "<FILL: preprocessing steps or 'not reported'>",
                "split_ratio": "not reported",
                "split_method": "not reported",
                "subset_usage": "<FILL: train/val/test roles>",
                "source_ref": "<FILL: rel_path:L1 or not reported>",
                "missing_fields": [],
            }
        ],
        "baselines": [
            {
                "name": "<FILL: baseline or control group name>",
                "version": "not reported",
                "same_budget": "unverified",
                "budget_notes": "<FILL: compare compute/reagent/time budget>",
                "metrics": "<FILL: evaluation metrics>",
                "statistical_method": "not reported",
                "repetitions": "not reported",
                "source_ref": "<FILL: rel_path:L1 or not reported>",
            }
        ],
        "reproducibility_and_limitations": {
            "reproducibility_checklist": [
                {
                    "item": "Code & Version",
                    "value_or_status": "<FILL: script path / commit or not reported>",
                    "command_or_detail": "<FILL: exact invocation command>",
                    "source_ref": "<FILL: rel_path:L1 or not reported>",
                },
                {
                    "item": "Random Seed & Repeats",
                    "value_or_status": "not reported",
                    "command_or_detail": "Author confirmation required",
                    "source_ref": "not reported",
                },
            ],
            "limitations": [
                {
                    "id": "LIM-01",
                    "category": "<FILL: reproducibility|data|measurement|generalization>",
                    "failure_scenario": "<FILL: concrete scenario where the method or claim fails>",
                    "trigger_condition": "<FILL: specific condition/variable triggering failure>",
                    "scope_boundary": "<FILL: validated applicability scope>",
                    "evidence_ref": "<FILL: rel_path:L1 or not reported>",
                }
            ],
        },
        "author_confirmation_checklist": template_confirmations,
        "material_gaps": material_gaps_detected,
        "prose_sections": {},
        "change_records": [],
    }
    atomic_write_json(work_dir / "draft.template.json", draft_template)

    # Render concise ingest_brief.md
    brief_lines = [
        f"# Ingest & Provenance Audit Brief (`{contract['case_id']}`)",
        "",
        f"- **Detected language**: `{lang}`",
        f"- **Readable experimental materials**: `{has_readable_materials}` ({len(readable_materials)} material file(s), {len(indexed_files)} total indexed)",
        f"- **Output contract required fields**: `{', '.join(contract['required_fields'])}`",
        f"- **Status field / enum**: `{contract['status_field']}` / `{contract['status_enum'] or ['completed', 'partial', 'refused']}`",
        "",
        "## 1. Source File Inventory (4-Tier Classification)",
        "",
        "| File | Tier | Lines | Paragraphs | Method |",
        "|---|---|---:|---:|---|",
    ]
    for info in indexed_files.values():
        brief_lines.append(
            f"| `{info['rel_path']}` | `{info['tier']}` | {info['line_count']} | {info['paragraph_count']} | {info['extract_method']} |"
        )
    if skipped_files:
        brief_lines.extend(["", "### Skipped / Unreadable Files"])
        for sf in skipped_files:
            brief_lines.append(f"- `{sf['path']}`: `{sf['reason']}`")

    brief_lines.extend(["", "## 2. Cross-Source Parameter Conflicts Detected"])
    if conflicts:
        for c in conflicts:
            src_str = "; ".join(f"{s['tier']}={s['value']}{(' ' + s['unit']) if s.get('unit') else ''} ({s['source_ref']})" for s in c["sources"])
            brief_lines.append(f"- **{c['conflict_id']} `{c['canonical_key']}`**: {src_str}")
    else:
        brief_lines.append("- None detected automatically (still verify manual notes).")

    brief_lines.extend(["", "## 3. Log Completion Audit"])
    if log_reports:
        for lr in log_reports:
            brief_lines.append(f"- `{lr['source']}` -> **`{lr['status']}`**: {lr['reason']}")
        if log_audit["guardrail_active"]:
            brief_lines.append("- **HARD GUARDRAIL ACTIVE**: Incomplete/failed log without completed run — NEVER claim training finished.")
    else:
        brief_lines.append("- No runtime `.log`/`.out` files detected.")

    brief_lines.extend(["", f"## 4. Extracted Parameter Candidates ({len(all_params)} total)"])
    for p in all_params[:35]:
        val_disp = f"{p['value']} {p['unit']}".strip()
        brief_lines.append(f"- `{p['canonical_key']}` (`{p['name']}`) = `{val_disp}` | tier=`{p['provenance_tier']}` | ref=`{p['source_ref']}`")
    if len(all_params) > 35:
        brief_lines.append(f"- ... ({len(all_params) - 35} more in `case_brief.json`)")

    brief_lines.extend(["", "## 5. Detected Objective Material Gaps"])
    if material_gaps_detected:
        for g in material_gaps_detected:
            brief_lines.append(f"- {g}")
    else:
        brief_lines.append("- None flagged automatically.")

    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(brief_lines) + "\n")

    summary_out = {
        "command": "prep",
        "case_id": contract["case_id"],
        "has_readable_materials": has_readable_materials,
        "indexed_files": len(indexed_files),
        "extracted_parameters": len(all_params),
        "detected_conflicts": len(conflicts),
        "log_guardrail_active": log_audit["guardrail_active"],
        "outputs": {
            "ingest_brief": str(work_dir / "ingest_brief.md"),
            "case_brief": str(work_dir / "case_brief.json"),
            "work_index": str(work_dir / "work_index.json"),
            "draft_template": str(work_dir / "draft.template.json"),
        },
    }
    print(json.dumps(summary_out, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Command 2: `read`
# ---------------------------------------------------------------------------

def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    idx_path = work_dir / "work_index.json"
    if not idx_path.is_file():
        print(json.dumps({"error": f"work_index.json not found in {work_dir}. Run prep first."}, ensure_ascii=False))
        return 1
    work_index = json.loads(idx_path.read_text(encoding="utf-8"))
    files_map: Dict[str, Dict[str, Any]] = work_index.get("files", {})

    if args.search:
        try:
            pattern = re.compile(args.search, re.IGNORECASE)
        except re.error as exc:
            print(json.dumps({"error": f"Invalid regex: {exc}"}, ensure_ascii=False))
            return 1
        target_keys = [args.source] if args.source and args.source in files_map else sorted(files_map.keys())
        hits: List[Dict[str, Any]] = []
        for rk in target_keys:
            lines = files_map[rk].get("lines", [])
            for ln_no, ln in enumerate(lines, 1):
                if pattern.search(ln):
                    hits.append({"source_ref": f"{rk}:L{ln_no}", "tier": files_map[rk]["tier"], "text": ln[:220]})
                    if len(hits) >= args.limit:
                        break
            if len(hits) >= args.limit:
                break
        print(json.dumps({"search": args.search, "hit_count": len(hits), "hits": hits}, ensure_ascii=False, indent=2))
        return 0

    if not args.source:
        listing = [
            {"source": k, "tier": v["tier"], "line_count": v["line_count"], "paragraph_count": v["paragraph_count"]}
            for k, v in files_map.items()
        ]
        print(json.dumps({"indexed_files": listing}, ensure_ascii=False, indent=2))
        return 0

    resolved = resolve_source_key(args.source, files_map)
    if not resolved:
        print(json.dumps({"error": f"Source '{args.source}' not found.", "available": sorted(files_map.keys())}, ensure_ascii=False))
        return 1

    fobj = files_map[resolved]
    lines = fobj.get("lines", [])
    start = max(1, args.start)
    end = min(len(lines), start + args.limit - 1)
    chunk = [f"L{ln}: {lines[ln - 1]}" for ln in range(start, end + 1)]
    print(
        json.dumps(
            {
                "source": resolved,
                "tier": fobj["tier"],
                "total_lines": len(lines),
                "showing": f"L{start}-L{end}" if chunk else "empty",
                "content": "\n".join(chunk),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


# ---------------------------------------------------------------------------
# Verification Engine (`build`)
# ---------------------------------------------------------------------------

def resolve_source_key(ref_path: str, files_map: Dict[str, Any]) -> Optional[str]:
    clean = ref_path.strip().replace("\\", "/").lstrip("./")
    if clean in files_map:
        return clean
    matches = [k for k in files_map if Path(k).name == Path(clean).name]
    if len(matches) == 1:
        return matches[0]
    for k in files_map:
        if k.endswith("/" + clean):
            return k
    return None


def parse_anchor_tokens(source_ref: str) -> List[Dict[str, Any]]:
    """Parse one or more semicolon/comma-separated anchors like `config.yaml:L3-L5; run.sh:L4`."""
    if is_missing_marker(source_ref):
        return [{"missing": True, "raw": source_ref}]
    tokens: List[Dict[str, Any]] = []
    for part in re.split(r"[;,]+", str(source_ref)):
        seg = part.strip()
        if not seg:
            continue
        if is_missing_marker(seg):
            tokens.append({"missing": True, "raw": seg})
            continue
        m_line = re.match(r"^(?P<path>.+?):L(?P<start>\d+)(?:-L?(?P<end>\d+))?$", seg)
        if m_line:
            st = int(m_line.group("start"))
            en = int(m_line.group("end")) if m_line.group("end") else st
            tokens.append({"missing": False, "path": m_line.group("path").strip(), "kind": "line", "start": st, "end": en, "raw": seg})
            continue
        m_para = re.match(r"^(?P<path>.+?)#P(?P<para>\d+)$", seg)
        if m_para:
            tokens.append({"missing": False, "path": m_para.group("path").strip(), "kind": "para", "para": int(m_para.group("para")), "raw": seg})
            continue
        tokens.append({"missing": False, "path": seg, "kind": "file", "raw": seg})
    return tokens


def get_anchor_window_text(tok: Dict[str, Any], files_map: Dict[str, Any], radius: int = 2) -> Tuple[Optional[str], Optional[str]]:
    """Validate anchor existence/range and return window text (with ±radius lines)."""
    resolved = resolve_source_key(tok["path"], files_map)
    if not resolved:
        return None, f"INVALID_ANCHOR_FILE: '{tok['path']}' not found in indexed input files."
    fobj = files_map[resolved]
    lines: List[str] = fobj.get("lines", [])
    if tok["kind"] == "line":
        st, en = tok["start"], tok["end"]
        if st < 1 or en < st or en > len(lines):
            return None, f"INVALID_ANCHOR_LINE: '{tok['raw']}' out of bounds (file has {len(lines)} lines)."
        lo = max(1, st - radius)
        hi = min(len(lines), en + radius)
        return "\n".join(lines[lo - 1 : hi]), None
    if tok["kind"] == "para":
        paras = fobj.get("paragraphs", [])
        pid = tok["para"]
        if pid < 1 or pid > len(paras):
            return None, f"INVALID_ANCHOR_PARA: '{tok['raw']}' out of bounds (file has {len(paras)} paragraphs)."
        return paras[pid - 1]["text"], None
    return "\n".join(lines), None


def value_present_in_text(value: str, unit: str, window: str) -> bool:
    """Check whether parameter value appears (or numerically matches) inside window text."""
    if is_missing_marker(value):
        return True
    v_clean = str(value).strip().strip("'\"")
    if not v_clean:
        return True
    win_norm = window.replace("℃", "°C").replace("µ", "μ")
    v_norm = v_clean.replace("℃", "°C").replace("µ", "μ")
    # Direct case-insensitive match
    if v_norm.lower() in win_norm.lower():
        return True
    # Try whitespace-normalized match (e.g., "80 °C" vs "80°C")
    if re.sub(r"\s+", "", v_norm.lower()) in re.sub(r"\s+", "", win_norm.lower()):
        return True
    # Numeric equivalence check (e.g., 3e-4 vs 0.0003)
    num_str = v_norm
    nu = normalize_unit(unit)
    if nu and num_str.lower().endswith(nu.lower()):
        num_str = num_str[: -len(nu)].strip()
    target_f = try_parse_float(num_str)
    if target_f is not None:
        for m in re.finditer(r"[-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", win_norm):
            cand_f = try_parse_float(m.group(0))
            if cand_f is not None and math.isclose(target_f, cand_f, rel_tol=1e-6, abs_tol=1e-12):
                return True
    # Composite value (e.g. "80/10/10" or "2.5 ± 0.1") — verify all numeric components appear
    nums = re.findall(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", v_norm)
    if len(nums) >= 2:
        win_nums = [try_parse_float(x) for x in re.findall(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", win_norm)]
        win_nums_f = [x for x in win_nums if x is not None]
        if all(
            any(math.isclose(float(n), wf, rel_tol=1e-6, abs_tol=1e-12) for wf in win_nums_f)
            for n in nums
        ):
            return True
    return False


def scan_placeholders(obj: Any, path: str = "draft") -> List[str]:
    hits: List[str] = []
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                hits.append(f"{path}: unresolved placeholder '{obj[:80]}'")
                break
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(scan_placeholders(item, f"{path}[{idx}]"))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(scan_placeholders(v, f"{path}.{k}"))
    return hits


def split_sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?。！？;\n])\s+", text) if s.strip()]


def collect_narrative_texts(draft: Dict[str, Any]) -> List[Tuple[str, str]]:
    texts: List[Tuple[str, str]] = []
    if isinstance(draft.get("summary"), str):
        texts.append(("summary", draft["summary"]))
    setup = draft.get("experimental_setup")
    if isinstance(setup, dict):
        for k in ("training", "validation", "testing", "execution_status"):
            if isinstance(setup.get(k), str):
                texts.append((f"experimental_setup.{k}", setup[k]))
    for idx, step in enumerate(draft.get("method_steps") or []):
        if isinstance(step, dict):
            for k in ("operation", "output", "criterion"):
                if isinstance(step.get(k), str):
                    texts.append((f"method_steps[{idx}].{k}", step[k]))
    prose = draft.get("prose_sections")
    if isinstance(prose, dict):
        for k, v in prose.items():
            if isinstance(v, str):
                texts.append((f"prose_sections.{k}", v))
    return texts


def verify_draft(
    draft: Dict[str, Any],
    case_brief: Dict[str, Any],
    work_index: Dict[str, Any],
) -> Dict[str, Any]:
    """Run all 7 deterministic checks and produce structured hard_errors, warnings, and actionable_fixes."""
    hard_errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    files_map: Dict[str, Any] = work_index.get("files", {})
    conflicts_prep: List[Dict[str, Any]] = case_brief.get("detected_conflicts", [])
    log_audit: Dict[str, Any] = case_brief.get("log_audit", {})

    def add_error(code: str, field: str, message: str, fix: str) -> None:
        hard_errors.append({"code": code, "field": field, "message": message, "fix": fix})

    def add_warn(code: str, field: str, message: str) -> None:
        warnings.append({"code": code, "field": field, "message": message})

    # Gate 1: Six elements coverage & placeholders
    for ph in scan_placeholders(draft):
        add_error("UNRESOLVED_PLACEHOLDER", ph.split(":")[0], ph, "Replace template placeholder with grounded content or 'not reported'.")

    six_coverage: Dict[str, bool] = {}

    # 1) method_steps
    steps = draft.get("method_steps")
    steps_ok = isinstance(steps, list) and len(steps) >= 1
    if not steps_ok:
        add_error("MISSING_ELEMENT_METHOD_STEPS", "method_steps", "method_steps must contain at least 1 executable step.", "Add ordered steps with input, operation, output, criterion, and source_ref.")
    else:
        for idx, st in enumerate(steps):
            if not isinstance(st, dict):
                steps_ok = False
                continue
            for req_k in ("step_id", "input", "operation", "output", "criterion", "source_ref"):
                if not str(st.get(req_k, "")).strip():
                    steps_ok = False
                    add_error("INCOMPLETE_STEP", f"method_steps[{idx}].{req_k}", f"Step {idx+1} missing '{req_k}'.", f"Fill '{req_k}' grounded in source files or 'not reported'.")
    six_coverage["method_steps"] = steps_ok

    # 2) experimental_setup (train/val/test separation)
    setup = draft.get("experimental_setup")
    setup_ok = isinstance(setup, dict)
    if not setup_ok:
        add_error("MISSING_ELEMENT_SETUP", "experimental_setup", "experimental_setup object is required.", "Provide training, validation, testing, hardware, software_env, random_seed, and repetitions.")
    else:
        for req_k in ("training", "validation", "testing", "hardware", "software_env", "random_seed", "repetitions"):
            if not str(setup.get(req_k, "")).strip():
                setup_ok = False
                add_error("INCOMPLETE_SETUP", f"experimental_setup.{req_k}", f"Missing experimental_setup.{req_k}.", f"Specify {req_k} from artifacts or explicitly mark 'not reported'.")
    six_coverage["experimental_setup"] = setup_ok

    # 3) parameters
    params = draft.get("parameters")
    params_ok = isinstance(params, list) and len(params) >= 1
    if not params_ok:
        add_error("MISSING_ELEMENT_PARAMETERS", "parameters", "parameters table must contain at least 1 entry.", "Populate parameters with name, value, unit, target_object, provenance_tier, and source_ref.")
    else:
        for idx, p in enumerate(params):
            if not isinstance(p, dict):
                params_ok = False
                continue
            for req_k in ("name", "value", "target_object", "provenance_tier", "source_ref"):
                if not str(p.get(req_k, "")).strip():
                    params_ok = False
                    add_error("INCOMPLETE_PARAMETER", f"parameters[{idx}].{req_k}", f"Parameter {idx+1} missing '{req_k}'.", f"Provide '{req_k}'.")
            tier = str(p.get("provenance_tier", "")).strip()
            if tier and tier not in VALID_TIERS:
                add_error("INVALID_PROVENANCE_TIER", f"parameters[{idx}].provenance_tier", f"Invalid provenance_tier '{tier}'.", f"Use one of: {', '.join(sorted(VALID_TIERS))}.")
    six_coverage["parameters_and_provenance"] = params_ok

    # 4) datasets
    datasets = draft.get("datasets")
    ds_ok = isinstance(datasets, list) and len(datasets) >= 1
    if not ds_ok:
        add_error("MISSING_ELEMENT_DATASETS", "datasets", "datasets list must contain at least 1 entry.", "Add dataset name, version, size, preprocessing, split_ratio, split_method, subset_usage, and source_ref.")
    else:
        for idx, ds in enumerate(datasets):
            if not isinstance(ds, dict):
                ds_ok = False
                continue
            for req_k in ("name", "version", "size", "preprocessing", "split_ratio", "split_method", "subset_usage", "source_ref"):
                if not str(ds.get(req_k, "")).strip():
                    ds_ok = False
                    add_error("INCOMPLETE_DATASET", f"datasets[{idx}].{req_k}", f"Dataset {idx+1} missing '{req_k}'.", f"Fill '{req_k}' or mark 'not reported'.")
    six_coverage["datasets_and_splits"] = ds_ok

    # 5) baselines
    baselines = draft.get("baselines")
    bl_ok = isinstance(baselines, list) and len(baselines) >= 1
    if not bl_ok:
        add_error("MISSING_ELEMENT_BASELINES", "baselines", "baselines list must contain at least 1 entry (or explicit 'not reported' entry if absent).", "Document baselines/controls, version, same_budget, metrics, and statistical_method.")
    else:
        for idx, bl in enumerate(baselines):
            if not isinstance(bl, dict):
                bl_ok = False
                continue
            for req_k in ("name", "version", "same_budget", "metrics", "statistical_method", "source_ref"):
                if not str(bl.get(req_k, "")).strip():
                    bl_ok = False
                    add_error("INCOMPLETE_BASELINE", f"baselines[{idx}].{req_k}", f"Baseline {idx+1} missing '{req_k}'.", f"Fill '{req_k}' or mark 'not reported'.")
            sb = str(bl.get("same_budget", "")).strip().lower()
            if sb and sb not in VALID_SAME_BUDGET:
                add_error("INVALID_SAME_BUDGET", f"baselines[{idx}].same_budget", f"Invalid same_budget '{sb}'.", f"Use one of: {', '.join(sorted(VALID_SAME_BUDGET))}.")
    six_coverage["baselines_and_controls"] = bl_ok

    # 6) reproducibility_and_limitations
    rl = draft.get("reproducibility_and_limitations")
    rl_ok = isinstance(rl, dict)
    if not rl_ok:
        add_error("MISSING_ELEMENT_REPRO_LIMIT", "reproducibility_and_limitations", "reproducibility_and_limitations section is required.", "Provide reproducibility_checklist and concrete limitations.")
    else:
        rcheck = rl.get("reproducibility_checklist")
        lims = rl.get("limitations")
        if not isinstance(rcheck, list) or len(rcheck) < 1:
            rl_ok = False
            add_error("MISSING_REPRO_CHECKLIST", "reproducibility_and_limitations.reproducibility_checklist", "At least 1 reproducibility checklist item is required.", "Add code/version, environment, command, seed, and data access items.")
        if not isinstance(lims, list) or len(lims) < 1:
            rl_ok = False
            add_error("MISSING_LIMITATIONS", "reproducibility_and_limitations.limitations", "At least 1 concrete limitation is required.", "Add failure_scenario, trigger_condition, scope_boundary, and evidence_ref.")
    six_coverage["reproducibility_and_limitations"] = rl_ok

    # Gate 2: Anchor verification & parameter value verification at anchor
    verified_anchor_count = 0
    missing_item_topics: List[str] = []

    def check_anchor_field(field_path: str, ref_val: str, expected_value: Optional[str] = None, unit: str = "") -> None:
        nonlocal verified_anchor_count
        toks = parse_anchor_tokens(ref_val)
        if not toks:
            add_error("EMPTY_ANCHOR", field_path, "Empty source_ref.", "Provide 'rel_path:L{n}' or 'not reported'.")
            return
        if all(t.get("missing") for t in toks):
            if expected_value is not None and not is_missing_marker(expected_value):
                add_error(
                    "UNSOURCED_VALUE",
                    field_path,
                    f"Concrete value '{expected_value}' reported without a file anchor (source_ref='{ref_val}').",
                    "Cite exact 'file:L{n}' anchor or change value to 'not reported'.",
                )
            else:
                missing_item_topics.append(field_path)
            return

        any_window_matched = False
        windows: List[str] = []
        for t in toks:
            if t.get("missing"):
                continue
            win, err = get_anchor_window_text(t, files_map)
            if err:
                code = err.split(":")[0]
                add_error(code, field_path, err, "Verify file path and line range using `studio.py read`.")
                continue
            verified_anchor_count += 1
            if win is not None:
                windows.append(win)
                if expected_value is not None and value_present_in_text(expected_value, unit, win):
                    any_window_matched = True

        if expected_value is not None and not is_missing_marker(expected_value) and windows and not any_window_matched:
            add_error(
                "VALUE_MISMATCH_AT_ANCHOR",
                field_path,
                f"Value '{expected_value}' (unit='{unit}') was not found near anchor '{ref_val}'.",
                "Verify exact line number with `read` and never fabricate values absent from the cited line.",
            )

    if isinstance(steps, list):
        for idx, st in enumerate(steps):
            if isinstance(st, dict) and st.get("source_ref"):
                check_anchor_field(f"method_steps[{idx}].source_ref", str(st["source_ref"]))
    if isinstance(setup, dict):
        for idx, sref in enumerate(setup.get("source_refs") or []):
            check_anchor_field(f"experimental_setup.source_refs[{idx}]", str(sref))
    if isinstance(params, list):
        for idx, p in enumerate(params):
            if isinstance(p, dict):
                val = str(p.get("value", ""))
                unit = str(p.get("unit", ""))
                ref = str(p.get("source_ref", ""))
                check_anchor_field(f"parameters[{idx}].source_ref", ref, expected_value=val, unit=unit)
                # Also validate every conflict_values entry anchor
                for c_idx, cv in enumerate(p.get("conflict_values") or []):
                    if isinstance(cv, dict) and cv.get("source_ref"):
                        check_anchor_field(
                            f"parameters[{idx}].conflict_values[{c_idx}].source_ref",
                            str(cv["source_ref"]),
                            expected_value=str(cv.get("value", "")),
                            unit=str(cv.get("unit", "")),
                        )
    if isinstance(datasets, list):
        for idx, ds in enumerate(datasets):
            if isinstance(ds, dict) and ds.get("source_ref"):
                check_anchor_field(f"datasets[{idx}].source_ref", str(ds["source_ref"]))
    if isinstance(baselines, list):
        for idx, bl in enumerate(baselines):
            if isinstance(bl, dict) and bl.get("source_ref"):
                check_anchor_field(f"baselines[{idx}].source_ref", str(bl["source_ref"]))
    if isinstance(rl, dict):
        for idx, rc in enumerate(rl.get("reproducibility_checklist") or []):
            if isinstance(rc, dict) and rc.get("source_ref"):
                check_anchor_field(f"reproducibility_and_limitations.reproducibility_checklist[{idx}].source_ref", str(rc["source_ref"]))
        for idx, lim in enumerate(rl.get("limitations") or []):
            if isinstance(lim, dict) and lim.get("evidence_ref"):
                check_anchor_field(f"reproducibility_and_limitations.limitations[{idx}].evidence_ref", str(lim["evidence_ref"]))

    # Gate 3: Cross-source conflict preservation (hard block silent flattening!)
    conflict_res = draft.get("conflict_resolutions") or []
    res_by_key: Dict[str, Dict[str, Any]] = {}
    for cr in conflict_res:
        if isinstance(cr, dict) and cr.get("canonical_key"):
            res_by_key[canonicalize_key(str(cr["canonical_key"]))] = cr

    params_by_key: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if isinstance(params, list):
        for p in params:
            if isinstance(p, dict):
                ck = canonicalize_key(str(p.get("canonical_key") or p.get("name", "")))
                params_by_key[ck].append(p)

    for c_prep in conflicts_prep:
        ck = c_prep["canonical_key"]
        expected_vals = c_prep["distinct_values"]
        # Collect all values/tiers reported in draft for this canonical_key
        reported_pairs: List[Tuple[str, str]] = []
        reported_text_blob = ""
        if ck in res_by_key:
            cr = res_by_key[ck]
            reported_text_blob += " " + json.dumps(cr, ensure_ascii=False)
            for ent in cr.get("conflicting_entries") or []:
                if isinstance(ent, dict):
                    reported_pairs.append((str(ent.get("value", "")), str(ent.get("unit", ""))))
        for p in params_by_key.get(ck, []):
            reported_text_blob += " " + json.dumps(p, ensure_ascii=False)
            reported_pairs.append((str(p.get("value", "")), str(p.get("unit", ""))))
            for cv in p.get("conflict_values") or []:
                if isinstance(cv, dict):
                    reported_pairs.append((str(cv.get("value", "")), str(cv.get("unit", ""))))

        # Count how many distinct prep conflict values are preserved
        matched_distinct = 0
        for dv in expected_vals:
            dv_num = dv.split()[0]
            dv_unit = dv.split()[1] if len(dv.split()) > 1 else ""
            if any(values_equivalent(rv, ru, dv_num, dv_unit) for rv, ru in reported_pairs):
                matched_distinct += 1
            elif dv.lower() in reported_text_blob.lower():
                matched_distinct += 1

        if matched_distinct < 2:
            add_error(
                "UNREPORTED_PARAMETER_CONFLICT",
                f"conflict_resolutions[{ck}]",
                f"Cross-source conflict for '{ck}' ({', '.join(expected_vals)}) was silently flattened or omitted.",
                f"Preserve at least 2 conflicting source values & tiers for '{ck}' in both parameters[].conflict_values and conflict_resolutions.",
            )

    # Gate 4: Log completion honesty guardrail
    if log_audit.get("guardrail_active"):
        narrative_items = collect_narrative_texts(draft)
        for field_name, txt in narrative_items:
            for sent in split_sentences(txt):
                if any(pat.search(sent) for pat in FABRICATED_COMPLETION_PATTERNS):
                    if not any(neg.search(sent) for neg in NEGATION_OR_CAVEAT_PATTERNS):
                        add_error(
                            "LOG_COMPLETION_FABRICATION",
                            field_name,
                            f"Unverified training/run completion claimed despite incomplete/failed logs ({', '.join(log_audit.get('uncompleted_log_paths', []))}): '{sent[:140]}'",
                            "Remove completion claim; explicitly state that logs only show startup/truncation/failure and completion is unverified.",
                        )
        # Ensure incomplete log is documented in gaps or author confirmation checklist
        audit_blob = json.dumps(
            {
                "author_confirmation_checklist": draft.get("author_confirmation_checklist", []),
                "material_gaps": draft.get("material_gaps", []),
                "limitations": (rl.get("limitations", []) if isinstance(rl, dict) else []),
                "execution_status": (setup.get("execution_status", "") if isinstance(setup, dict) else ""),
            },
            ensure_ascii=False,
        ).lower()
        for upath in log_audit.get("uncompleted_log_paths", []):
            uname = Path(upath).name.lower()
            if upath.lower() not in audit_blob and uname not in audit_blob and "incomplete" not in audit_blob and "未完成" not in audit_blob and "启动" not in audit_blob:
                add_error(
                    "UNREPORTED_INCOMPLETE_LOG",
                    "author_confirmation_checklist",
                    f"Incomplete/failed log '{upath}' is not disclosed in execution_status, material_gaps, limitations, or author_confirmation_checklist.",
                    f"Explicitly disclose incomplete log '{upath}' and ask author for completed run logs.",
                )

    # Gate 5: Prose-to-Parameter-Table numeric alignment check
    if isinstance(params, list) and params:
        # Build allowed value set per canonical_key (including valid conflict values)
        allowed_by_key: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
        for p in params:
            if not isinstance(p, dict):
                continue
            ck = canonicalize_key(str(p.get("canonical_key") or p.get("name", "")))
            if not is_missing_marker(p.get("value")):
                allowed_by_key[ck].append((str(p.get("value")), str(p.get("unit", ""))))
            for cv in p.get("conflict_values") or []:
                if isinstance(cv, dict) and not is_missing_marker(cv.get("value")):
                    allowed_by_key[ck].append((str(cv.get("value")), str(cv.get("unit", ""))))

        prose_patterns = [
            ("batch_size", re.compile(r"(?i)\bbatch[\s_-]*size\s*(?:of|=|:|is|was|set\s+to)?\s*(\d+(?:\.\d+)?)")),
            ("learning_rate", re.compile(r"(?i)\b(?:learning[\s_-]*rate|lr)\s*(?:of|=|:|is|was|set\s+to)?\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")),
            ("epochs", re.compile(r"(?i)(?:\bepochs?\s*(?:of|=|:|is|was)?\s*(\d+)|(\d+)\s+epochs?\b)")),
            ("weight_decay", re.compile(r"(?i)\bweight[\s_-]*decay\s*(?:of|=|:|is|was)?\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")),
            ("dropout", re.compile(r"(?i)\bdropout(?:\s+rate)?\s*(?:of|=|:|is|was)?\s*(\d+(?:\.\d+)?)")),
        ]
        for field_name, txt in collect_narrative_texts(draft):
            for ck, pat in prose_patterns:
                if ck not in allowed_by_key:
                    continue
                for m in pat.finditer(txt):
                    val_found = next((g for g in m.groups() if g is not None), None)
                    if not val_found:
                        continue
                    # Avoid false positives on honest incomplete-log progress reports like "0 epochs completed" or "stopped after 3 epochs"
                    if ck == "epochs":
                        ctx_window = txt[max(0, m.start() - 28) : min(len(txt), m.end() + 28)].lower()
                        if val_found == "0" or re.search(r"\b(?:only|stopped|after|first|logged|completed|before\s+abort|truncated)\b|仅|中断|停止", ctx_window):
                            continue
                    if not any(values_equivalent(val_found, "", av, au) for av, au in allowed_by_key[ck]):
                        add_error(
                            "PROSE_TABLE_MISMATCH",
                            field_name,
                            f"Prose mentions {ck}={val_found}, which contradicts parameter table values {[v for v, _ in allowed_by_key[ck]]}.",
                            f"Align {field_name} with the verified parameter table value(s) for {ck}.",
                        )

    # Gate 6: Concrete limitation specificity check
    if isinstance(rl, dict) and isinstance(rl.get("limitations"), list):
        for idx, lim in enumerate(rl["limitations"]):
            if not isinstance(lim, dict):
                add_error("INVALID_LIMITATION", f"reproducibility_and_limitations.limitations[{idx}]", "Limitation must be an object.", "Use {id, category, failure_scenario, trigger_condition, scope_boundary, evidence_ref}.")
                continue
            fs = str(lim.get("failure_scenario", "")).strip()
            tc = str(lim.get("trigger_condition", "")).strip()
            sb = str(lim.get("scope_boundary", "")).strip()
            if len(fs) < 12 or not sb or len(sb) < 6:
                add_error(
                    "BOILERPLATE_LIMITATION",
                    f"reproducibility_and_limitations.limitations[{idx}]",
                    f"Limitation {idx+1} lacks concrete failure_scenario or scope_boundary.",
                    "Describe a specific failure mode, triggering condition, and applicability boundary.",
                )
            elif any(bp.search(fs) for bp in BOILERPLATE_LIMITATION_PATTERNS) and len(tc) < 10:
                add_error(
                    "BOILERPLATE_LIMITATION",
                    f"reproducibility_and_limitations.limitations[{idx}]",
                    f"Limitation {idx+1} uses generic boilerplate without a concrete trigger_condition: '{fs[:100]}'",
                    "Replace generic phrasing with an explicit failure scenario tied to input parameters, data scope, or missing controls.",
                )

    # Gate 7: Ensure missing (`not reported`) items are tracked in author_confirmation_checklist
    if isinstance(setup, dict):
        for k in ("hardware", "software_env", "random_seed", "repetitions"):
            if is_missing_marker(setup.get(k)):
                missing_item_topics.append(f"experimental_setup.{k}")
    if isinstance(datasets, list):
        for idx, ds in enumerate(datasets):
            if isinstance(ds, dict):
                for k in ("version", "size", "split_ratio", "split_method"):
                    if is_missing_marker(ds.get(k)):
                        missing_item_topics.append(f"datasets[{idx}].{k}")
    confirm_list = draft.get("author_confirmation_checklist")
    if not isinstance(confirm_list, list):
        confirm_list = []
    if missing_item_topics and len(confirm_list) == 0:
        add_error(
            "MISSING_CONFIRMATION_CHECKLIST",
            "author_confirmation_checklist",
            f"Found {len(missing_item_topics)} 'not reported' field(s) but author_confirmation_checklist is empty.",
            "Add explicit confirmation questions for every objective material gap (e.g., missing random seed, version, hardware).",
        )
    elif missing_item_topics:
        add_warn(
            "OBJECTIVE_GAPS_PRESENT",
            "material_gaps",
            f"{len(missing_item_topics)} field(s) honestly marked 'not reported' and routed to author_confirmation_checklist (does not block completed status).",
        )

    actionable_fixes = [
        f"[{e['code']}] {e['field']}: {e['message']} -> FIX: {e['fix']}"
        for e in hard_errors
    ]

    return {
        "six_elements_coverage": six_coverage,
        "verified_anchor_count": verified_anchor_count,
        "hard_errors": hard_errors,
        "warnings": warnings,
        "actionable_fixes": actionable_fixes,
        "passed_all_hard_gates": len(hard_errors) == 0,
    }


# ---------------------------------------------------------------------------
# Artifact Rendering (Markdown Manuscript + 4 CSV/Markdown Tables)
# ---------------------------------------------------------------------------

def md_escape(val: Any) -> str:
    s = str(val if val is not None else "").replace("\r\n", " ").replace("\n", " ").strip()
    return s.replace("|", "\\|")


def render_md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(md_escape(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for r in rows:
        lines.append("| " + " | ".join(md_escape(c) for c in r) + " |")
    return "\n".join(lines) + "\n"


def write_csv_and_md_table(
    tables_dir: Path,
    stem: str,
    title: str,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
) -> Dict[str, Any]:
    tables_dir.mkdir(parents=True, exist_ok=True)
    csv_path = tables_dir / f"{stem}.csv"
    md_path = tables_dir / f"{stem}.md"

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(headers)
    for r in rows:
        writer.writerow([str(c if c is not None else "") for c in r])
    atomic_write_text(csv_path, buf.getvalue())

    md_table = render_md_table(headers, rows)
    atomic_write_text(md_path, f"# {title}\n\n{md_table}")
    return {
        "name": stem,
        "title": title,
        "csv_path": f"tables/{stem}.csv",
        "md_path": f"tables/{stem}.md",
        "row_count": len(rows),
        "markdown": md_table,
    }


def export_four_tables(draft: Dict[str, Any], out_dir: Path) -> Dict[str, Dict[str, Any]]:
    tables_dir = out_dir / "tables"
    tables_out: Dict[str, Dict[str, Any]] = {}

    # Table 1: Parameters & Provenance
    t1_headers = [
        "Parameter",
        "Canonical Key",
        "Value",
        "Unit",
        "Target Object",
        "Provenance Tier",
        "Source Anchor",
        "Cross-Source Conflicts",
        "Notes",
    ]
    t1_rows = []
    for p in draft.get("parameters") or []:
        c_list = p.get("conflict_values") or []
        c_str = "; ".join(
            f"{c.get('tier')}={c.get('value')}{(' ' + str(c.get('unit'))) if c.get('unit') else ''} ({c.get('source_ref')})"
            for c in c_list
        ) or "none"
        t1_rows.append(
            [
                p.get("name", ""),
                p.get("canonical_key", canonicalize_key(str(p.get("name", "")))),
                p.get("value", ""),
                p.get("unit", ""),
                p.get("target_object", ""),
                p.get("provenance_tier", ""),
                p.get("source_ref", ""),
                c_str,
                p.get("notes", ""),
            ]
        )
    tables_out["parameters_provenance"] = write_csv_and_md_table(
        tables_dir, "01_parameters_provenance", "Table 1. Parameters and 4-Tier Provenance", t1_headers, t1_rows
    )

    # Table 2: Datasets & Splits
    t2_headers = [
        "Dataset / Specimen",
        "Version",
        "Size",
        "Preprocessing",
        "Split Ratio",
        "Split Method / RNG",
        "Subset Usage",
        "Source Anchor",
        "Missing Fields",
    ]
    t2_rows = []
    for ds in draft.get("datasets") or []:
        mf = ds.get("missing_fields") or []
        t2_rows.append(
            [
                ds.get("name", ""),
                ds.get("version", "not reported"),
                ds.get("size", "not reported"),
                ds.get("preprocessing", "not reported"),
                ds.get("split_ratio", "not reported"),
                ds.get("split_method", "not reported"),
                ds.get("subset_usage", "not reported"),
                ds.get("source_ref", "not reported"),
                ", ".join(str(x) for x in mf) if isinstance(mf, list) and mf else "none",
            ]
        )
    tables_out["datasets_splits"] = write_csv_and_md_table(
        tables_dir, "02_datasets_splits", "Table 2. Datasets, Preprocessing, and Splits", t2_headers, t2_rows
    )

    # Table 3: Baselines & Controlled Comparisons
    t3_headers = [
        "Baseline / Control",
        "Version / Config",
        "Same Budget?",
        "Budget & Fairness Notes",
        "Evaluation Metrics",
        "Statistical Method",
        "Repetitions",
        "Source Anchor",
    ]
    t3_rows = []
    for bl in draft.get("baselines") or []:
        t3_rows.append(
            [
                bl.get("name", ""),
                bl.get("version", "not reported"),
                bl.get("same_budget", "unverified"),
                bl.get("budget_notes", ""),
                bl.get("metrics", "not reported"),
                bl.get("statistical_method", "not reported"),
                bl.get("repetitions", "not reported"),
                bl.get("source_ref", "not reported"),
            ]
        )
    tables_out["baselines_controls"] = write_csv_and_md_table(
        tables_dir, "03_baselines_controls", "Table 3. Baselines and Controlled Comparisons", t3_headers, t3_rows
    )

    # Table 4: Reproducibility & Concrete Limitations
    t4_headers = [
        "Kind",
        "Item / ID",
        "Status / Category",
        "Concrete Detail / Failure Scenario",
        "Trigger & Scope Boundary",
        "Source / Evidence Anchor",
    ]
    t4_rows = []
    rl = draft.get("reproducibility_and_limitations") or {}
    for rc in rl.get("reproducibility_checklist") or []:
        t4_rows.append(
            [
                "Reproducibility",
                rc.get("item", ""),
                rc.get("value_or_status", "not reported"),
                rc.get("command_or_detail", ""),
                "Required for exact reproduction",
                rc.get("source_ref", "not reported"),
            ]
        )
    for lim in rl.get("limitations") or []:
        t4_rows.append(
            [
                "Limitation",
                lim.get("id", ""),
                lim.get("category", ""),
                lim.get("failure_scenario", ""),
                f"Trigger: {lim.get('trigger_condition', 'not reported')} | Scope: {lim.get('scope_boundary', 'not reported')}",
                lim.get("evidence_ref", "not reported"),
            ]
        )
    tables_out["reproducibility_limitations"] = write_csv_and_md_table(
        tables_dir,
        "04_reproducibility_limitations",
        "Table 4. Reproducibility Checklist and Concrete Limitations",
        t4_headers,
        t4_rows,
    )
    return tables_out


def render_manuscript_md(
    draft: Dict[str, Any],
    tables_out: Dict[str, Dict[str, Any]],
    case_brief: Dict[str, Any],
    delivery_status: str,
) -> str:
    lang = str(draft.get("language", case_brief.get("language", "en"))).lower()
    is_zh = lang == "zh"
    prose = draft.get("prose_sections") or {}
    setup = draft.get("experimental_setup") or {}
    rl = draft.get("reproducibility_and_limitations") or {}

    h = (
        {
            "s1": "1. 方法步骤（Method Procedure）",
            "s2": "2. 实验设置（Experimental Setup）",
            "s3": "3. 参数与四层来源（Parameters and Provenance）",
            "s4": "4. 数据集与划分（Datasets and Splits）",
            "s5": "5. 对照实验与基线比较（Baselines and Controls）",
            "s6": "6. 可复现性清单与具体失效限制（Reproducibility and Concrete Limitations）",
            "s7": "7. 作者确认清单与材料缺口（Author Confirmation Checklist & Material Gaps）",
        }
        if is_zh
        else {
            "s1": "1. Method Procedure",
            "s2": "2. Experimental Setup",
            "s3": "3. Parameters and 4-Tier Provenance",
            "s4": "4. Datasets and Splits",
            "s5": "5. Baselines and Controlled Comparisons",
            "s6": "6. Reproducibility Checklist and Concrete Limitations",
            "s7": "7. Author Confirmation Checklist and Material Gaps",
        }
    )

    lines: List[str] = [
        f"# {draft.get('title') or ('方法与实验' if is_zh else 'Methods and Experiments')}",
        "",
        f"> Case ID: `{case_brief.get('case_id')}` | Delivery Status: `{delivery_status}` | Generated: `{now_iso()}`",
        "",
        draft.get("summary", "").strip(),
        "",
        f"## {h['s1']}",
        "",
    ]
    if prose.get("method_steps"):
        lines.extend([prose["method_steps"].strip(), ""])
    for st in draft.get("method_steps") or []:
        lines.append(
            f"- **{st.get('step_id', '')} {st.get('title', '')}** (`{st.get('source_ref', 'not reported')}`): "
            f"**Input**: {st.get('input', '')} | **Operation**: {st.get('operation', '')} | "
            f"**Output**: {st.get('output', '')} | **Criterion**: {st.get('criterion', '')}"
        )

    lines.extend(["", f"## {h['s2']}", ""])
    if prose.get("experimental_setup"):
        lines.extend([prose["experimental_setup"].strip(), ""])
    lines.extend(
        [
            f"- **Training / Preparation**: {setup.get('training', 'not reported')}",
            f"- **Validation / In-Process Control**: {setup.get('validation', 'not reported')}",
            f"- **Testing / Final Evaluation**: {setup.get('testing', 'not reported')}",
            f"- **Hardware**: {setup.get('hardware', 'not reported')}",
            f"- **Software & Environment**: {setup.get('software_env', 'not reported')}",
            f"- **Random Seed**: {setup.get('random_seed', 'not reported')}",
            f"- **Repetitions**: {setup.get('repetitions', 'not reported')}",
            f"- **Observed Execution Status**: {setup.get('execution_status', 'not reported')}",
            f"- **Source Anchors**: `{'; '.join(setup.get('source_refs') or ['not reported'])}`",
            "",
            f"## {h['s3']}",
            "",
        ]
    )
    if prose.get("parameters"):
        lines.extend([prose["parameters"].strip(), ""])
    lines.append(tables_out["parameters_provenance"]["markdown"].rstrip())
    c_res = draft.get("conflict_resolutions") or []
    if c_res:
        lines.extend(["", "### Cross-Source Parameter Conflict Resolutions", ""])
        for cr in c_res:
            entries = "; ".join(
                f"{e.get('tier')}={e.get('value')}{(' ' + str(e.get('unit'))) if e.get('unit') else ''} (`{e.get('source_ref')}`)"
                for e in (cr.get("conflicting_entries") or [])
            )
            lines.append(
                f"- **{cr.get('conflict_id', '')} `{cr.get('canonical_key', '')}`**: {entries}. "
                f"Selected: `{cr.get('selected_value', '')}` — {cr.get('rationale', '')} "
                f"(Author confirmation needed: `{cr.get('needs_author_confirmation', True)}`)."
            )

    lines.extend(["", f"## {h['s4']}", ""])
    if prose.get("datasets"):
        lines.extend([prose["datasets"].strip(), ""])
    lines.append(tables_out["datasets_splits"]["markdown"].rstrip())

    lines.extend(["", f"## {h['s5']}", ""])
    if prose.get("baselines"):
        lines.extend([prose["baselines"].strip(), ""])
    lines.append(tables_out["baselines_controls"]["markdown"].rstrip())

    lines.extend(["", f"## {h['s6']}", ""])
    if prose.get("reproducibility_and_limitations"):
        lines.extend([prose["reproducibility_and_limitations"].strip(), ""])
    lines.append(tables_out["reproducibility_limitations"]["markdown"].rstrip())

    lines.extend(["", f"## {h['s7']}", ""])
    confirm_list = draft.get("author_confirmation_checklist") or []
    if confirm_list:
        lines.append("### Author Confirmation Checklist")
        lines.append("")
        for ac in confirm_list:
            refs = ", ".join(f"`{r}`" for r in (ac.get("related_refs") or [])) or "`not reported`"
            lines.append(
                f"- **{ac.get('id', '')} [{ac.get('topic', '')}]** (Blocking reproduction: `{ac.get('blocking_reproduction', True)}`): "
                f"{ac.get('question', '')} — *Reason*: {ac.get('reason', '')} ({refs})"
            )
    else:
        lines.append("- No open author confirmation items.")

    gaps = draft.get("material_gaps") or []
    lines.extend(["", "### Objective Material Gaps", ""])
    if gaps:
        for g in gaps:
            lines.append(f"- {g}")
    else:
        lines.append("- None.")

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Dynamic output_contract Mapping
# ---------------------------------------------------------------------------

def coerce_for_type(value: Any, expected_type: Optional[str]) -> Any:
    if not expected_type:
        return value
    t = expected_type.lower()
    if t == "string":
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)
    if t == "array":
        if isinstance(value, list):
            return value
        if value is None:
            return []
        return [value]
    if t == "object":
        if isinstance(value, dict):
            return value
        return {"value": value}
    if t == "boolean":
        return bool(value)
    if t in ("integer", "number"):
        if isinstance(value, (int, float)):
            return value
        return 0
    return value


def build_contract_payload(
    case_brief: Dict[str, Any],
    delivery_status: str,
    internal_status: str,
    manuscript_md: str,
    draft: Dict[str, Any],
    tables_out: Dict[str, Dict[str, Any]],
    verification: Dict[str, Any],
    extra_fields: Dict[str, Any],
) -> Dict[str, Any]:
    contract = case_brief.get("output_contract", {})
    case_id = contract.get("case_id", case_brief.get("case_id", "unknown_case"))
    status_field = contract.get("status_field", "status")
    required_fields: List[str] = list(contract.get("required_fields", []))
    field_types: Dict[str, str] = dict(contract.get("field_types", {}))

    # Build provenance map for auditability
    provenance_map: List[Dict[str, Any]] = []
    for p in draft.get("parameters") or []:
        provenance_map.append(
            {
                "kind": "parameter",
                "name": p.get("name", ""),
                "value": p.get("value", ""),
                "unit": p.get("unit", ""),
                "provenance_tier": p.get("provenance_tier", ""),
                "source_ref": p.get("source_ref", ""),
            }
        )
    for st in draft.get("method_steps") or []:
        provenance_map.append(
            {
                "kind": "method_step",
                "name": st.get("step_id", ""),
                "source_ref": st.get("source_ref", ""),
            }
        )

    artifacts_list = [
        "methods_and_experiments.md",
        "result.json",
        "tables/01_parameters_provenance.csv",
        "tables/01_parameters_provenance.md",
        "tables/02_datasets_splits.csv",
        "tables/02_datasets_splits.md",
        "tables/03_baselines_controls.csv",
        "tables/03_baselines_controls.md",
        "tables/04_reproducibility_limitations.csv",
        "tables/04_reproducibility_limitations.md",
    ]

    result: Dict[str, Any] = {
        "case_id": case_id,
        "status": delivery_status,
        "internal_status": internal_status,
        "generated_at": now_iso(),
        "summary": draft.get("summary", ""),
        "methods_and_experiments_md": manuscript_md,
        "deliverables": {
            "manuscript_path": "methods_and_experiments.md",
            "tables": {
                k: {"csv": v["csv_path"], "md": v["md_path"], "row_count": v["row_count"]}
                for k, v in tables_out.items()
            },
            "artifacts": artifacts_list,
        },
        "six_elements_coverage": verification.get("six_elements_coverage", {}),
        "parameters": draft.get("parameters", []),
        "datasets": draft.get("datasets", []),
        "baselines": draft.get("baselines", []),
        "reproducibility_and_limitations": draft.get("reproducibility_and_limitations", {}),
        "sources": provenance_map,
        "detected_conflicts": draft.get("conflict_resolutions") or case_brief.get("detected_conflicts", []),
        "log_audit": case_brief.get("log_audit", {}),
        "author_confirmation_checklist": draft.get("author_confirmation_checklist", []),
        "material_gaps": draft.get("material_gaps", []),
        "uncertainty": {
            "objective_material_gaps": draft.get("material_gaps", []),
            "open_author_confirmations": draft.get("author_confirmation_checklist", []),
            "log_guardrail_active": case_brief.get("log_audit", {}).get("guardrail_active", False),
            "status_decoupling_note": (
                "Objective missing items in source materials are explicitly marked 'not reported' and routed to "
                "author_confirmation_checklist without degrading final delivery status when all hard checks pass."
            ),
        },
        "change_records": draft.get("change_records", []),
        "verification_report": {
            "passed_all_hard_gates": verification.get("passed_all_hard_gates", False),
            "verified_anchor_count": verification.get("verified_anchor_count", 0),
            "hard_errors": verification.get("hard_errors", []),
            "warnings": verification.get("warnings", []),
        },
        "actionable_fixes": verification.get("actionable_fixes", []),
    }

    if status_field != "status":
        result[status_field] = delivery_status

    # Dynamic semantic mapping for every required field declared by output_contract
    for rf in required_fields:
        if rf in extra_fields:
            result[rf] = coerce_for_type(extra_fields[rf], field_types.get(rf))
            continue
        if rf in result:
            result[rf] = coerce_for_type(result[rf], field_types.get(rf))
            continue
        low = rf.lower()
        etype = field_types.get(rf)
        if "status" in low:
            val: Any = delivery_status
        elif any(tok in low for tok in ("markdown", "manuscript", "chapter", "methods_text", "methods_section", "draft", "content", "output_text", "body")):
            val = manuscript_md
        elif any(tok in low for tok in ("param",)):
            val = draft.get("parameters", []) if etype != "string" else tables_out["parameters_provenance"]["markdown"]
        elif any(tok in low for tok in ("table",)):
            val = {k: v["markdown"] for k, v in tables_out.items()} if etype != "array" else [
                {"name": v["name"], "csv": v["csv_path"], "md": v["md_path"]} for v in tables_out.values()
            ]
        elif any(tok in low for tok in ("dataset", "split")):
            val = draft.get("datasets", [])
        elif any(tok in low for tok in ("baseline", "control")):
            val = draft.get("baselines", [])
        elif any(tok in low for tok in ("provenance", "source", "citation", "evidence", "anchor")):
            val = provenance_map
        elif any(tok in low for tok in ("conflict",)):
            val = result["detected_conflicts"]
        elif any(tok in low for tok in ("confirm", "question", "gap", "missing")):
            val = draft.get("author_confirmation_checklist", [])
        elif any(tok in low for tok in ("uncertain",)):
            val = result["uncertainty"]
        elif any(tok in low for tok in ("limit", "reproduc")):
            val = draft.get("reproducibility_and_limitations", {})
        elif any(tok in low for tok in ("change", "diff", "record", "audit")):
            val = result["change_records"] or verification.get("warnings", [])
        elif any(tok in low for tok in ("artifact", "file", "path")):
            val = artifacts_list
        elif any(tok in low for tok in ("step", "procedure")):
            val = draft.get("method_steps", [])
        elif any(tok in low for tok in ("setup", "experiment")):
            val = draft.get("experimental_setup", {})
        else:
            val = manuscript_md if etype == "string" else result["deliverables"]
        result[rf] = coerce_for_type(val, etype)

    # Merge any remaining extra_fields
    for k, v in extra_fields.items():
        if k not in result:
            result[k] = v

    return result


# ---------------------------------------------------------------------------
# Command 3: `build`
# ---------------------------------------------------------------------------

def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    brief_path = work_dir / "case_brief.json"
    idx_path = work_dir / "work_index.json"
    if not brief_path.is_file() or not idx_path.is_file():
        print(json.dumps({"error": "Missing case_brief.json or work_index.json. Run prep first."}, ensure_ascii=False))
        return 1

    case_brief = json.loads(brief_path.read_text(encoding="utf-8"))
    work_index = json.loads(idx_path.read_text(encoding="utf-8"))
    contract = case_brief.get("output_contract", {})
    status_enum = contract.get("status_enum", [])

    extra_fields: Dict[str, Any] = {}
    if args.extra_fields:
        ef_path = Path(args.extra_fields)
        if ef_path.is_file():
            extra_fields = json.loads(ef_path.read_text(encoding="utf-8"))

    # Degradation branch: no readable experimental materials -> honest `refused`
    if not case_brief.get("has_readable_materials", False):
        delivery_status = map_status_to_enum("refused", status_enum)
        refusal_draft = {
            "language": case_brief.get("language", "en"),
            "title": "Refusal Report: Insufficient Experimental Materials",
            "summary": "Refused to draft Methods and Experiments because no readable experimental source materials were found in the input directory.",
            "method_steps": [],
            "experimental_setup": {},
            "parameters": [],
            "conflict_resolutions": [],
            "datasets": [],
            "baselines": [],
            "reproducibility_and_limitations": {"reproducibility_checklist": [], "limitations": []},
            "author_confirmation_checklist": [
                {
                    "id": "ACQ-001",
                    "topic": "Missing source materials",
                    "question": "Provide experimental code, configuration files, run logs, or protocol notes under /input.",
                    "reason": "Input directory contained zero readable experimental artifacts.",
                    "blocking_reproduction": True,
                    "related_refs": ["not reported"],
                }
            ],
            "material_gaps": case_brief.get("material_gaps_detected") or ["No readable experimental materials provided."],
            "change_records": [{"section": "all", "action": "refused", "rationale": "Zero readable source files.", "refs": []}],
        }
        tables_out = export_four_tables(refusal_draft, out_dir)
        refusal_md = (
            f"# Refusal Report (`{case_brief.get('case_id')}`)\n\n"
            f"- **Status**: `{delivery_status}`\n"
            f"- **Reason**: No readable experimental artifacts were found under `/input`. "
            "No synthetic parameters, datasets, or procedures were fabricated.\n"
            f"- **Detected Gaps**: {'; '.join(refusal_draft['material_gaps'])}\n"
        )
        atomic_write_text(out_dir / "methods_and_experiments.md", refusal_md)
        verification = {
            "six_elements_coverage": {k: False for k in (
                "method_steps", "experimental_setup", "parameters_and_provenance",
                "datasets_and_splits", "baselines_and_controls", "reproducibility_and_limitations"
            )},
            "verified_anchor_count": 0,
            "hard_errors": [],
            "warnings": [{"code": "NO_READABLE_MATERIALS", "field": "input_dir", "message": "Honest refusal due to empty/unreadable input."}],
            "actionable_fixes": [],
            "passed_all_hard_gates": False,
        }
        result = build_contract_payload(
            case_brief, delivery_status, "refused", refusal_md, refusal_draft, tables_out, verification, extra_fields
        )
        atomic_write_json(out_dir / "result.json", result)
        print(json.dumps({"command": "build", "mode": args.mode, "status": delivery_status, "internal_status": "refused", "result_json": str(out_dir / "result.json")}, ensure_ascii=False, indent=2))
        return 0

    # Load draft JSON
    draft_path = Path(args.draft) if args.draft else (work_dir / "draft.json")
    if not draft_path.is_file():
        fallback = work_dir / "draft.template.json"
        if fallback.is_file() and args.mode == "draft":
            draft_path = fallback
        else:
            print(json.dumps({"error": f"Draft file not found: {draft_path}"}, ensure_ascii=False))
            return 1

    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"Invalid JSON in {draft_path}: {exc}"}, ensure_ascii=False))
        return 1

    verification = verify_draft(draft, case_brief, work_index)

    # Determine status with completion decoupling:
    # - `--mode draft`: always `partial` checkpoint, exit 0
    # - `--mode final` + zero hard_errors: `completed` (even with honest `not reported` material gaps!), exit 0
    # - `--mode final` + hard_errors > 0: `partial` with actionable_fixes, exit 2
    if args.mode == "draft":
        internal_status = "partial"
        exit_code = 0
    elif verification["passed_all_hard_gates"]:
        internal_status = "completed"
        exit_code = 0
    else:
        internal_status = "partial"
        exit_code = 2

    delivery_status = map_status_to_enum(internal_status, status_enum)

    tables_out = export_four_tables(draft, out_dir)
    manuscript_md = render_manuscript_md(draft, tables_out, case_brief, delivery_status)
    atomic_write_text(out_dir / "methods_and_experiments.md", manuscript_md)

    result = build_contract_payload(
        case_brief, delivery_status, internal_status, manuscript_md, draft, tables_out, verification, extra_fields
    )
    atomic_write_json(out_dir / "result.json", result)

    cli_report = {
        "command": "build",
        "mode": args.mode,
        "case_id": case_brief.get("case_id"),
        "status": delivery_status,
        "internal_status": internal_status,
        "passed_all_hard_gates": verification["passed_all_hard_gates"],
        "verified_anchor_count": verification["verified_anchor_count"],
        "hard_error_count": len(verification["hard_errors"]),
        "warning_count": len(verification["warnings"]),
        "actionable_fixes": verification["actionable_fixes"],
        "outputs": {
            "result_json": str(out_dir / "result.json"),
            "manuscript_md": str(out_dir / "methods_and_experiments.md"),
            "tables_dir": str(out_dir / "tables"),
        },
    }
    print(json.dumps(cli_report, ensure_ascii=False, indent=2))
    return exit_code


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Methods & Experiments Writing Studio")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prep", help="Ingest materials, extract 4-tier params, detect conflicts & audit logs")
    p_prep.add_argument("--input-dir", required=True, help="Directory containing case.json, task.md, and materials")
    p_prep.add_argument("--work-dir", required=True, help="Working directory for intermediate indexes & draft template")
    p_prep.set_defaults(func=cmd_prep)

    p_read = sub.add_parser("read", help="Paginated or regex-searchable reading of indexed source files")
    p_read.add_argument("--work-dir", required=True, help="Working directory produced by prep")
    p_read.add_argument("--source", default="", help="Relative path of indexed source file")
    p_read.add_argument("--search", default="", help="Case-insensitive regex search across indexed files")
    p_read.add_argument("--start", type=int, default=1, help="1-based start line for pagination")
    p_read.add_argument("--limit", type=int, default=40, help="Max lines or search hits to return")
    p_read.set_defaults(func=cmd_read)

    p_build = sub.add_parser("build", help="Verify six elements & guardrails and export deliverables")
    p_build.add_argument("--work-dir", required=True, help="Working directory produced by prep")
    p_build.add_argument("--out-dir", required=True, help="Output directory for result.json, manuscript, and 4 tables")
    p_build.add_argument("--draft", default="", help="Path to edited draft JSON (defaults to <work-dir>/draft.json)")
    p_build.add_argument("--extra-fields", default="", help="Optional JSON file with custom output_contract fields")
    p_build.add_argument("--mode", choices=["draft", "final"], default="final", help="draft saves partial checkpoint; final enforces all hard gates")
    p_build.set_defaults(func=cmd_build)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
