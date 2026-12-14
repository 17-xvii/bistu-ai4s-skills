#!/usr/bin/env python3
"""
LaTeX 写作与编译 Skill 核心确定性引擎 (studio.py)
纯 Python 3.9+ 标准库实现；优雅探测并调用系统预装的 TeX/PDF 工具链，
缺失时诚实降级为深度静态分析 + .log 全量根因诊断。

子命令：
  prep  --input-dir /input --work-dir /app/work
  read  --work-dir /app/work [--source REL] [--search REGEX] [--start 0 --limit 60]
  build --work-dir /app/work --out-dir /app/output [--draft PATH] [--extra-fields JSON]
        --mode draft|final [--compile] [--engine auto|pdflatex|xelatex|lualatex]
        [--max-passes 4] [--log-file PATH]
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# 常量与受控分类
# ---------------------------------------------------------------------------

TEXT_EXTENSIONS = {
    ".tex", ".bib", ".cls", ".sty", ".bst", ".cfg", ".def", ".dtx", ".ins",
    ".log", ".blg", ".aux", ".toc", ".bbl", ".md", ".txt", ".json", ".yaml",
    ".yml", ".csv", ".tsv", ".xml", ".sh", ".mk",
}
LATEX_SOURCE_EXTS = {".tex", ".cls", ".sty"}
IMAGE_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".tif", ".tiff"}
VERBATIM_ENVS = {"verbatim", "verbatim*", "lstlisting", "minted", "comment", "filecontents", "filecontents*"}
TABLE_ENVS = {"tabular", "tabular*", "tabularx", "longtable", "array"}

TOOL_CANDIDATES = [
    "latexmk", "pdflatex", "xelatex", "lualatex",
    "bibtex", "biber", "kpsewhich", "pdftoppm", "pdfinfo", "gs", "fc-list",
]

# 受控根因类别 -> 简明修复建议
FIX_HINTS: Dict[str, str] = {
    "missing_package_or_cls": "安装或补充缺失的宏包/模板类文件，或在导言区替换为当前发行版可用宏包并记录依赖。",
    "missing_package": "在导言区显式添加对应 \\usepackage{...}，并核查与现有宏包的加载顺序。",
    "undefined_control_sequence": "核对报错行拼写、自定义宏定义位置或所需宏包是否已加载。",
    "math_mode_error": "核对 $...$、\\(...\\)、\\[...\\] 与数学环境闭合，以及正文中的下划线/上标符号转义。",
    "table_column_mismatch": "核对 tabular/tabularx 列规格数量与各行 & 分隔符数（含 \\multicolumn 跨列扣减）。",
    "env_mismatch": "核对 \\begin{...} 与 \\end{...} 是否严格配对嵌套，修补错配或漏闭合环境。",
    "brace_mismatch": "核对报错位置附近花括号 { } 的开闭平衡及转义 \\{ \\}。",
    "missing_font": "核对系统已安装字体（fc-list），切换至可用字体并确认使用 xelatex/lualatex。",
    "undefined_ref": "确认对应 \\label{...} 已定义且拼写一致，并完成多遍编译使交叉引用收敛。",
    "duplicate_label": "为重复的 \\label 分配唯一标识符，并同步更新正文中的引用 key。",
    "undefined_citation": "核对 .bib 文件中是否存在该 citation key，确认 bibtex/biber 已执行并再次编译。",
    "orphan_bib_entry": "确认未被引用的 .bib 条目是否需要保留、删除或补充正文引用。",
    "overfull_hbox": "调整宽表列宽（如 p{}/tabularx）、断行或长公式换行，避免靠暴力缩放掩盖溢出。",
    "missing_asset": "检查 \\input/\\include/\\includegraphics 路径、文件名大小写及资源是否已拷贝到工程目录。",
    "missing_template_required": "按目标模板要求补全缺失的必填项（如 \\title、\\author、\\maketitle、abstract）。",
    "package_order_warning": "调整导言区宏包加载顺序（通常 geometry/amsmath 在 hyperref 之前，cleveref 在 hyperref 之后）。",
    "engine_mismatch": "源码含中文或 fontspec/xeCJK 依赖，需使用 xelatex/lualatex 编译并配置对应宏包。",
    "rerun_needed": "交叉引用或目录尚未稳定，请追加编译轮次直至 .aux 收敛。",
    "other_latex_error": "结合日志上下文与源文件行号逐条排查语法或宏包冲突。",
}


# ---------------------------------------------------------------------------
# 基础 IO 与原子写入
# ---------------------------------------------------------------------------

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def posix_rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:
        return path.as_posix()


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".txt", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(str(tmp_path), str(path))
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, text)


def read_text_safe(path: Path) -> Tuple[str, str, Optional[str]]:
    """安全读取文本，返回 (content, encoding, error_msg)。"""
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        return "", "binary", "binary_file_skipped"
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc, None
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace", "encoding_fallback"


def sha256_file(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# 工具链探测
# ---------------------------------------------------------------------------

def probe_toolchain() -> Dict[str, Any]:
    """自动探测当前环境可用 TeX/PDF/字体工具及其版本首行。"""
    tools: Dict[str, Dict[str, Any]] = {}
    for name in TOOL_CANDIDATES:
        exe = shutil.which(name)
        info: Dict[str, Any] = {"available": bool(exe), "path": exe or "", "version": ""}
        if exe:
            ver_args = [exe, "-v"] if name == "gs" else ([exe, "-V"] if name == "fc-list" else [exe, "--version"])
            try:
                proc = subprocess.run(
                    ver_args,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    encoding="utf-8",
                    errors="replace",
                )
                out = (proc.stdout or proc.stderr or "").strip()
                first_line = out.splitlines()[0].strip() if out else ""
                info["version"] = first_line[:200]
            except Exception as exc:
                info["version"] = f"probe_error: {exc.__class__.__name__}"
        tools[name] = info

    available_engines = [e for e in ("xelatex", "pdflatex", "lualatex", "latexmk") if tools[e]["available"]]
    return {
        "probed_at": utc_now_iso(),
        "platform": sys.platform,
        "python_version": sys.version.split()[0],
        "has_any_tex_engine": bool(available_engines),
        "available_engines": available_engines,
        "has_pdf_preview": tools["pdftoppm"]["available"],
        "tools": tools,
    }


def kpsewhich_exists(filename: str, toolchain: Optional[Dict[str, Any]] = None) -> Optional[bool]:
    """若 kpsewhich 可用，检查 TeX 树中是否存在指定 .sty/.cls；不可用则返回 None。"""
    if not toolchain or not toolchain.get("tools", {}).get("kpsewhich", {}).get("available"):
        return None
    exe = toolchain["tools"]["kpsewhich"]["path"]
    try:
        proc = subprocess.run(
            [exe, filename],
            capture_output=True,
            text=True,
            timeout=5,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode == 0 and bool((proc.stdout or "").strip())
    except Exception:
        return None


# ---------------------------------------------------------------------------
# case.json 与动态 output_contract 解析
# ---------------------------------------------------------------------------

def parse_case_and_contract(input_dir: Path) -> Dict[str, Any]:
    """读取 case.json 和 task.md，动态提取 case_id 与 output_contract 约束。"""
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    result: Dict[str, Any] = {
        "case_id": input_dir.name or "unknown-case",
        "title": "",
        "case_json_found": case_path.exists(),
        "case_json_error": None,
        "task_md_found": task_path.exists(),
        "task_summary": "",
        "raw_case": {},
        "output_contract": {
            "required_fields": [],
            "field_specs": {},
            "status_enum": [],
            "expected_files": [],
        },
    }

    if case_path.exists():
        text, _, err = read_text_safe(case_path)
        if err == "binary_file_skipped":
            result["case_json_error"] = "case.json is binary"
        else:
            try:
                data = json.loads(text)
                if not isinstance(data, dict):
                    result["case_json_error"] = "case.json root is not a JSON object"
                else:
                    result["raw_case"] = data
                    for key in ("case_id", "id", "task_id"):
                        if data.get(key):
                            result["case_id"] = str(data[key])
                            break
                    result["title"] = str(data.get("title") or data.get("name") or "")
                    contract = data.get("output_contract") or data.get("result_schema") or data.get("contract") or {}
                    if isinstance(contract, dict):
                        req: List[str] = []
                        specs: Dict[str, Any] = {}
                        status_enum: List[str] = []
                        expected_files: List[str] = []

                        if isinstance(contract.get("required_fields"), list):
                            req.extend(str(x) for x in contract["required_fields"])
                        if isinstance(contract.get("required"), list):
                            req.extend(str(x) for x in contract["required"])

                        # 支持 JSON Schema (schema.properties / properties)
                        schema_obj = contract.get("schema") if isinstance(contract.get("schema"), dict) else contract
                        if isinstance(schema_obj.get("required"), list):
                            req.extend(str(x) for x in schema_obj["required"])
                        props = schema_obj.get("properties")
                        if isinstance(props, dict):
                            for k, v in props.items():
                                specs[str(k)] = v if isinstance(v, dict) else {"type": str(v)}
                                if str(k) == "status" and isinstance(v, dict) and isinstance(v.get("enum"), list):
                                    status_enum = [str(e) for e in v["enum"]]

                        # 支持 fields dict 格式
                        fields_obj = contract.get("fields")
                        if isinstance(fields_obj, dict):
                            for k, v in fields_obj.items():
                                specs[str(k)] = v if isinstance(v, dict) else {"type": str(v)}
                                if isinstance(v, dict):
                                    if v.get("required"):
                                        req.append(str(k))
                                    if str(k) == "status" and isinstance(v.get("enum"), list):
                                        status_enum = [str(e) for e in v["enum"]]

                        for sk in ("status_enum", "allowed_statuses", "status_values"):
                            if isinstance(contract.get(sk), list):
                                status_enum = [str(e) for e in contract[sk]]
                                break

                        for fk in ("expected_files", "required_files", "deliverable_files"):
                            if isinstance(contract.get(fk), list):
                                expected_files.extend(str(x) for x in contract[fk])

                        # 去重保序
                        seen: Set[str] = set()
                        dedup_req = []
                        for r in req:
                            if r not in seen:
                                seen.add(r)
                                dedup_req.append(r)

                        result["output_contract"] = {
                            "required_fields": dedup_req,
                            "field_specs": specs,
                            "status_enum": status_enum,
                            "expected_files": expected_files,
                        }
            except json.JSONDecodeError as exc:
                result["case_json_error"] = f"JSONDecodeError: {exc.msg} (line {exc.lineno})"

    if task_path.exists():
        t_text, _, t_err = read_text_safe(task_path)
        if not t_err:
            lines = [ln.strip() for ln in t_text.splitlines() if ln.strip()]
            result["task_summary"] = "\n".join(lines[:15])[:1500]

    return result


# ---------------------------------------------------------------------------
# LaTeX 源码预处理与静态分析
# ---------------------------------------------------------------------------

def strip_comment_from_line(line: str) -> str:
    """移除单行 LaTeX 非转义 % 注释。"""
    out = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            if i + 1 < n:
                out.append(line[i:i + 2])
                i += 2
                continue
        elif ch == "%":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def clean_latex_lines(text: str) -> List[Tuple[int, str]]:
    """
    返回 (1-based 行号, 去除注释且遮蔽 verbatim/lstlisting 内部后的行文本)。
    """
    raw_lines = text.splitlines()
    cleaned: List[Tuple[int, str]] = []
    in_verbatim: Optional[str] = None
    begin_re = re.compile(r"\\begin\{([^}]+)\}")
    end_re = re.compile(r"\\end\{([^}]+)\}")

    for idx, raw in enumerate(raw_lines, start=1):
        if in_verbatim is not None:
            m_end = end_re.search(raw)
            if m_end and m_end.group(1).strip() == in_verbatim:
                in_verbatim = None
                cleaned.append((idx, f"\\end{{{m_end.group(1).strip()}}}"))
            else:
                cleaned.append((idx, ""))
            continue

        code = strip_comment_from_line(raw)
        m_beg = begin_re.search(code)
        if m_beg and m_beg.group(1).strip() in VERBATIM_ENVS:
            env = m_beg.group(1).strip()
            # 检查是否同行闭合
            if f"\\end{{{env}}}" in code[m_beg.end():]:
                cleaned.append((idx, f"\\begin{{{env}}}\\end{{{env}}}"))
            else:
                in_verbatim = env
                cleaned.append((idx, code[:m_beg.end()]))
            continue
        cleaned.append((idx, code))
    return cleaned


def _extract_braced(text: str, start_idx: int) -> Tuple[Optional[str], int]:
    """从 text[start_idx] 处的 '{' 提取平衡花括号内容，返回 (内容, 结束后的下标)。"""
    if start_idx >= len(text) or text[start_idx] != "{":
        return None, start_idx
    depth = 0
    i = start_idx
    buf = []
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            buf.append(text[i:i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
            if depth > 1:
                buf.append(ch)
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return "".join(buf), i + 1
            buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    return None, len(text)


def count_tabular_spec_cols(spec: str) -> int:
    """解析 LaTeX tabular 列规格，支持 *{N}{spec}、@{...}、>{...}、<{...}、p{...} 等。"""
    s = spec.strip()
    # 展开 *{N}{sub}（最多展开 5 层防恶意嵌套）
    for _ in range(5):
        m = re.search(r"\*\s*\{(\d+)\}\s*\{", s)
        if not m:
            break
        repeat = min(int(m.group(1)), 50)
        sub, end_idx = _extract_braced(s, m.end() - 1)
        if sub is None:
            break
        s = s[:m.start()] + (sub * repeat) + s[end_idx:]

    cols = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in " \t\r\n|":
            i += 1
            continue
        if ch in "@!><":
            i += 1
            while i < n and s[i].isspace():
                i += 1
            if i < n and s[i] == "{":
                _, i = _extract_braced(s, i)
            continue
        if ch in "pmb":
            # p{width}, m{width}, b{width}
            j = i + 1
            while j < n and s[j].isspace():
                j += 1
            if j < n and s[j] == "{":
                _, i = _extract_braced(s, j)
                cols += 1
                continue
        if ch in "lcrXSYCLR":
            cols += 1
            i += 1
            # 处理类似 S[table-format=2.3] 的可选参数
            if i < n and s[i] == "[":
                end_b = s.find("]", i)
                if end_b != -1:
                    i = end_b + 1
            continue
        if ch == "{":
            _, i = _extract_braced(s, i)
            continue
        i += 1
    return cols


def _count_row_cells(row_code: str) -> Tuple[int, bool]:
    """
    计算单行表格有效列数（返回 (cell_count, is_data_row)）。
    跳过仅含横线/标题/控制命令的空行，并扣减 \\multicolumn{N}{...}{...} 跨列。
    """
    stripped = row_code.strip()
    if not stripped:
        return 0, False
    # 去除常见纯规则指令
    no_rules = re.sub(
        r"\\(?:hline|toprule|midrule|bottomrule|endfirsthead|endhead|endfoot|endlastfoot|newpage)\b",
        "",
        stripped,
    )
    no_rules = re.sub(r"\\(?:cline|cmidrule|caption|label|multicolumn)\b(?:\([^)]*\))?(?:\[[^\]]*\])?", lambda m: m.group(0) if m.group(0).startswith("\\multicolumn") else "", no_rules)
    # 彻底清理 \cline{1-2} / \cmidrule(lr){2-4} / \caption{...} / \label{...}
    for cmd in ("cline", "cmidrule", "caption", "label", "addlinespace"):
        no_rules = re.sub(rf"\\{cmd}(?:\([^)]*\))?(?:\[[^\]]*\])?(?:\{{[^}}]*\}})?", "", no_rules)
    if not no_rules.strip():
        return 0, False

    # 计算顶层（花括号深度 0）的 & 分隔符数
    amp_count = 0
    depth = 0
    i = 0
    n = len(no_rules)
    while i < n:
        ch = no_rules[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == "&" and depth == 0:
            amp_count += 1
        i += 1

    # 累加 \multicolumn{N}{...}{...} 额外列跨度 (N - 1)
    extra_span = 0
    for m in re.finditer(r"\\multicolumn\s*\{(\d+)\}", no_rules):
        span = int(m.group(1))
        if span > 1:
            extra_span += (span - 1)

    total_cols = amp_count + 1 + extra_span
    return total_cols, True


def check_tabular_columns(rel_path: str, cleaned_lines: List[Tuple[int, str]]) -> List[Dict[str, Any]]:
    """检查文件中所有 tabular/tabularx/longtable/array 环境的列数是否匹配。"""
    diags: List[Dict[str, Any]] = []
    full_lines = cleaned_lines
    # 按环境定位表格块
    i = 0
    n = len(full_lines)
    start_re = re.compile(r"\\begin\{(tabular\*?|tabularx|longtable|array)\}")
    while i < n:
        line_no, code = full_lines[i]
        m = start_re.search(code)
        if not m:
            i += 1
            continue
        env_name = m.group(1)
        # 收集整个表格块（支持简单嵌套跟踪）
        block_lines: List[Tuple[int, str]] = []
        depth = 0
        j = i
        while j < n:
            ln, txt = full_lines[j]
            depth += len(re.findall(rf"\\begin\{{{re.escape(env_name)}\}}", txt))
            depth -= len(re.findall(rf"\\end\{{{re.escape(env_name)}\}}", txt))
            block_lines.append((ln, txt))
            if depth <= 0:
                break
            j += 1

        # 拼接块文本解析列规格
        joined = "\n".join(t for _, t in block_lines)
        bm = start_re.search(joined)
        if bm:
            pos = bm.end()
            # 跳过可选位置参数 [htbp] 或 [c]
            while pos < len(joined) and joined[pos].isspace():
                pos += 1
            if pos < len(joined) and joined[pos] == "[":
                end_b = joined.find("]", pos)
                if end_b != -1:
                    pos = end_b + 1
            # tabularx / tabular* 先有一个宽度参数 {width}
            if env_name in ("tabularx", "tabular*"):
                while pos < len(joined) and joined[pos].isspace():
                    pos += 1
                if pos < len(joined) and joined[pos] == "{":
                    _, pos = _extract_braced(joined, pos)
            # 再跳过可选对齐参数
            while pos < len(joined) and joined[pos].isspace():
                pos += 1
            if pos < len(joined) and joined[pos] == "[":
                end_b = joined.find("]", pos)
                if end_b != -1:
                    pos = end_b + 1
            while pos < len(joined) and joined[pos].isspace():
                pos += 1
            spec, body_start = _extract_braced(joined, pos)
            if spec:
                expected_cols = count_tabular_spec_cols(spec)
                if expected_cols > 0:
                    end_tag = f"\\end{{{env_name}}}"
                    end_pos = joined.rfind(end_tag)
                    body = joined[body_start:end_pos] if end_pos != -1 else joined[body_start:]
                    # 计算行号偏移
                    prefix_lines = joined[:body_start].count("\n")
                    cur_line = line_no + prefix_lines
                    # 按 \\ 或 \tabularnewline 切分逻辑行
                    raw_rows = re.split(r"\\\\(?:\[[^\]]*\])?|\\tabularnewline", body)
                    for r_idx, row_text in enumerate(raw_rows):
                        cells, is_data = _count_row_cells(row_text)
                        if is_data and cells > expected_cols:
                            # 跳过前导空行与 \toprule/\midrule/\hline 等纯规则行，定位到实际数据行号
                            row_lines = row_text.splitlines()
                            data_offset = 0
                            for rl in row_lines:
                                rls = rl.strip()
                                if not rls or re.match(r"^\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})$", rls):
                                    data_offset += 1
                                else:
                                    break
                            diags.append({
                                "severity": "error",
                                "category": "table_column_mismatch",
                                "file": rel_path,
                                "line": cur_line + data_offset,
                                "message": (
                                    f"表格 {env_name} 声明 {expected_cols} 列 (spec='{spec}')，"
                                    f"但第 {r_idx + 1} 逻辑行实际包含 {cells} 列（会触发 Extra alignment tab）。"
                                ),
                                "context": row_text.strip()[:140],
                                "suggested_fix": FIX_HINTS["table_column_mismatch"],
                            })
                        cur_line += row_text.count("\n")
        i = max(i + 1, j + 1)
    return diags


def check_syntax_single_tex(rel_path: str, cleaned_lines: List[Tuple[int, str]]) -> List[Dict[str, Any]]:
    """单文件环境栈、花括号与数学模式静态检查。"""
    diags: List[Dict[str, Any]] = []
    env_stack: List[Tuple[str, int]] = []
    brace_depth = 0
    first_unclosed_brace_line: Optional[int] = None
    in_display_bracket = False
    display_bracket_line = 0
    in_inline_paren = False
    inline_paren_line = 0

    env_token_re = re.compile(r"\\(begin|end)\{([^}]+)\}")

    for line_no, code in cleaned_lines:
        # 1. 环境匹配
        for m in env_token_re.finditer(code):
            kind, env_name = m.group(1), m.group(2).strip()
            if kind == "begin":
                env_stack.append((env_name, line_no))
            else:
                if not env_stack:
                    diags.append({
                        "severity": "error",
                        "category": "env_mismatch",
                        "file": rel_path,
                        "line": line_no,
                        "message": f"多余的 \\end{{{env_name}}}，没有对应的 \\begin。",
                        "context": code.strip()[:140],
                        "suggested_fix": FIX_HINTS["env_mismatch"],
                    })
                elif env_stack[-1][0] == env_name:
                    env_stack.pop()
                else:
                    open_env, open_line = env_stack[-1]
                    diags.append({
                        "severity": "error",
                        "category": "env_mismatch",
                        "file": rel_path,
                        "line": line_no,
                        "message": f"环境错配：第 {open_line} 行的 \\begin{{{open_env}}} 被 \\end{{{env_name}}} 闭合。",
                        "context": code.strip()[:140],
                        "suggested_fix": FIX_HINTS["env_mismatch"],
                    })
                    # 尝试恢复栈
                    if any(e == env_name for e, _ in env_stack):
                        while env_stack and env_stack[-1][0] != env_name:
                            env_stack.pop()
                        if env_stack:
                            env_stack.pop()
                    else:
                        env_stack.pop()

        # 2. 花括号与 \[ \] / \( \) / 单行 $ 平衡检查
        single_dollar_count = 0
        i = 0
        n = len(code)
        while i < n:
            ch = code[i]
            if ch == "\\" and i + 1 < n:
                nxt = code[i + 1]
                if nxt == "[":
                    if in_display_bracket:
                        diags.append({
                            "severity": "error",
                            "category": "math_mode_error",
                            "file": rel_path,
                            "line": line_no,
                            "message": f"嵌套或未闭合的 \\[（前一处位于第 {display_bracket_line} 行）。",
                            "context": code.strip()[:140],
                            "suggested_fix": FIX_HINTS["math_mode_error"],
                        })
                    in_display_bracket = True
                    display_bracket_line = line_no
                elif nxt == "]":
                    if not in_display_bracket:
                        diags.append({
                            "severity": "error",
                            "category": "math_mode_error",
                            "file": rel_path,
                            "line": line_no,
                            "message": "多余的 \\]，没有对应的 \\[。",
                            "context": code.strip()[:140],
                            "suggested_fix": FIX_HINTS["math_mode_error"],
                        })
                    else:
                        in_display_bracket = False
                elif nxt == "(":
                    in_inline_paren = True
                    inline_paren_line = line_no
                elif nxt == ")":
                    if not in_inline_paren:
                        diags.append({
                            "severity": "error",
                            "category": "math_mode_error",
                            "file": rel_path,
                            "line": line_no,
                            "message": "多余的 \\)，没有对应的 \\(。",
                            "context": code.strip()[:140],
                            "suggested_fix": FIX_HINTS["math_mode_error"],
                        })
                    else:
                        in_inline_paren = False
                i += 2
                continue

            if ch == "{":
                if brace_depth == 0:
                    first_unclosed_brace_line = line_no
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    diags.append({
                        "severity": "error",
                        "category": "brace_mismatch",
                        "file": rel_path,
                        "line": line_no,
                        "message": "多余的右花括号 '}'。",
                        "context": code.strip()[:140],
                        "suggested_fix": FIX_HINTS["brace_mismatch"],
                    })
                    brace_depth = 0
            elif ch == "$":
                if i + 1 < n and code[i + 1] == "$":
                    i += 2
                    continue
                single_dollar_count += 1
            i += 1

        if single_dollar_count % 2 == 1:
            diags.append({
                "severity": "error",
                "category": "math_mode_error",
                "file": rel_path,
                "line": line_no,
                "message": "单行内行内数学定界符 '$' 数量为奇数，存在疑似未闭合公式。",
                "context": code.strip()[:140],
                "suggested_fix": FIX_HINTS["math_mode_error"],
            })

    for open_env, open_line in reversed(env_stack):
        diags.append({
            "severity": "error",
            "category": "env_mismatch",
            "file": rel_path,
            "line": open_line,
            "message": f"未闭合的环境 \\begin{{{open_env}}}。",
            "context": "",
            "suggested_fix": FIX_HINTS["env_mismatch"],
        })

    if brace_depth > 0:
        diags.append({
            "severity": "error",
            "category": "brace_mismatch",
            "file": rel_path,
            "line": first_unclosed_brace_line or 1,
            "message": f"文件结束时仍有 {brace_depth} 个未闭合的左花括号 '{{'。",
            "context": "",
            "suggested_fix": FIX_HINTS["brace_mismatch"],
        })

    if in_display_bracket:
        diags.append({
            "severity": "error",
            "category": "math_mode_error",
            "file": rel_path,
            "line": display_bracket_line,
            "message": "未闭合的显示数学定界符 \\[。",
            "context": "",
            "suggested_fix": FIX_HINTS["math_mode_error"],
        })

    if in_inline_paren:
        diags.append({
            "severity": "error",
            "category": "math_mode_error",
            "file": rel_path,
            "line": inline_paren_line,
            "message": "未闭合的行内数学定界符 \\(。",
            "context": "",
            "suggested_fix": FIX_HINTS["math_mode_error"],
        })

    # 3. 表格列数检查
    diags.extend(check_tabular_columns(rel_path, cleaned_lines))
    return diags


def parse_bib_file(rel_path: str, text: str) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """轻量解析 .bib 文件，提取全部条目 key、类型、字段列表与基础语法告警。"""
    entries: Dict[str, Dict[str, Any]] = {}
    diags: List[Dict[str, Any]] = []
    entry_re = re.compile(r"@([A-Za-z]+)\s*[\{\(]\s*([^,\s]+)\s*,", re.MULTILINE)
    ignored = {"comment", "preamble", "string"}

    matches = list(entry_re.finditer(text))
    for idx, m in enumerate(matches):
        etype = m.group(1).lower()
        if etype in ignored:
            continue
        key = m.group(2).strip()
        line_no = text[:m.start()].count("\n") + 1
        end_pos = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        block = text[m.end():end_pos]
        fields = sorted({fm.group(1).lower() for fm in re.finditer(r"(?m)^\s*([A-Za-z0-9_-]+)\s*=", block)})

        if key in entries:
            diags.append({
                "severity": "warning",
                "category": "undefined_citation",
                "file": rel_path,
                "line": line_no,
                "message": f".bib 中存在重复条目 key: '{key}'。",
                "context": f"@{etype}{{{key}, ...",
                "suggested_fix": "合并或重命名重复的 .bib 键，避免 BibTeX/Biber 覆盖或报错。",
            })
        entries[key] = {
            "key": key,
            "type": etype,
            "file": rel_path,
            "line": line_no,
            "fields": fields,
        }
        missing_core = [f for f in ("title", "author", "year") if f not in fields and not (f == "author" and "editor" in fields)]
        if missing_core and etype in ("article", "inproceedings", "book", "phdthesis", "mastersthesis"):
            diags.append({
                "severity": "warning",
                "category": "other_latex_error",
                "file": rel_path,
                "line": line_no,
                "message": f".bib 条目 '{key}' (@{etype}) 缺少常见字段: {', '.join(missing_core)}。",
                "context": f"fields={fields}",
                "suggested_fix": "对照原始文献补全缺失的 BibTeX 字段（切勿编造未知信息）。",
            })

    return entries, diags


def _resolve_tex_include(base_file: Path, root: Path, target: str) -> Optional[Path]:
    t = target.strip()
    if not t:
        return None
    candidates = []
    for base in (base_file.parent, root):
        p = (base / t).resolve()
        candidates.append(p)
        if p.suffix == "":
            candidates.append(Path(str(p) + ".tex"))
    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


def _resolve_graphic(base_file: Path, root: Path, target: str, graphics_paths: List[str]) -> Optional[Path]:
    t = target.strip()
    if not t:
        return None
    search_dirs = [root, base_file.parent]
    for gp in graphics_paths:
        gp_clean = gp.strip().lstrip("./")
        search_dirs.append((root / gp_clean).resolve())
        search_dirs.append((base_file.parent / gp_clean).resolve())
    for d in search_dirs:
        p = (d / t)
        if p.exists() and p.is_file():
            return p
        if p.suffix == "":
            for ext in (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg"):
                p2 = Path(str(p) + ext)
                if p2.exists() and p2.is_file():
                    return p2
    return None


def analyze_latex_project(
    project_root: Path,
    main_tex_hint: Optional[str] = None,
    toolchain: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """全量扫描并静态分析一个 LaTeX 工程目录。"""
    all_files: List[Path] = []
    if project_root.exists():
        for p in sorted(project_root.rglob("*")):
            if p.is_file() and not any(part.startswith(".") for part in p.relative_to(project_root).parts):
                all_files.append(p)

    tex_files = [p for p in all_files if p.suffix.lower() == ".tex"]
    bib_files = [p for p in all_files if p.suffix.lower() == ".bib"]
    cls_files = [p for p in all_files if p.suffix.lower() == ".cls"]
    sty_files = [p for p in all_files if p.suffix.lower() == ".sty"]
    log_files = [p for p in all_files if p.suffix.lower() == ".log"]
    image_files = [p for p in all_files if p.suffix.lower() in IMAGE_EXTS]

    # 识别主 .tex 文件
    main_candidates: List[Tuple[int, str, Path]] = []
    tex_cache: Dict[str, Tuple[str, List[Tuple[int, str]]]] = {}
    for tf in tex_files:
        rel = posix_rel(tf, project_root)
        txt, _, _ = read_text_safe(tf)
        cleaned = clean_latex_lines(txt)
        tex_cache[rel] = (txt, cleaned)
        joined = "\n".join(c for _, c in cleaned)
        has_docclass = bool(re.search(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}", joined))
        has_begdoc = bool(re.search(r"\\begin\{document\}", joined))
        if has_docclass:
            score = 0
            if main_tex_hint and (rel == main_tex_hint or tf.name == main_tex_hint):
                score -= 100
            if has_begdoc:
                score -= 30
            if tf.name.lower() in ("main.tex", "paper.tex", "manuscript.tex", "article.tex", "thesis.tex"):
                score -= 10
            score += len(Path(rel).parts) * 5
            main_candidates.append((score, rel, tf))

    main_candidates.sort(key=lambda x: (x[0], x[1]))
    main_tex_rel: Optional[str] = main_candidates[0][1] if main_candidates else (posix_rel(tex_files[0], project_root) if tex_files else None)

    # 汇总信息结构
    diagnostics: List[Dict[str, Any]] = []
    docclass_info: Dict[str, Any] = {"name": "", "options": "", "local_cls_found": False, "system_cls_found": None}
    packages: List[Dict[str, Any]] = []
    package_names_ordered: List[str] = []
    graphics_paths: List[str] = []
    dependency_tree: Dict[str, Any] = {}
    labels: Dict[str, List[Dict[str, Any]]] = {}
    refs: List[Dict[str, Any]] = []
    cites: List[Dict[str, Any]] = []
    bib_entries: Dict[str, Dict[str, Any]] = {}
    referenced_bib_files: List[str] = []
    referenced_assets: List[Dict[str, Any]] = []
    template_required: Dict[str, bool] = {
        "documentclass": False,
        "begin_document": False,
        "end_document": False,
        "title": False,
        "author": False,
        "maketitle": False,
        "abstract": False,
    }
    has_chinese = False
    used_commands: Set[str] = set()

    # 解析所有 .bib 文件
    for bf in bib_files:
        brel = posix_rel(bf, project_root)
        btxt, _, _ = read_text_safe(bf)
        ents, bdiags = parse_bib_file(brel, btxt)
        for k, v in ents.items():
            if k in bib_entries:
                diagnostics.append({
                    "severity": "warning",
                    "category": "undefined_citation",
                    "file": brel,
                    "line": v["line"],
                    "message": f"多个 .bib 文件中出现重复 key '{k}'。",
                    "context": f"{bib_entries[k]['file']} vs {brel}",
                    "suggested_fix": "清理重复 BibTeX 条目，保证每条文献键唯一。",
                })
            bib_entries[k] = v
        diagnostics.extend(bdiags)

    # 递归构建主文件依赖树（即使不在依赖树里的 .tex 也会做语法扫描）
    visited_tree: Set[str] = set()

    def build_dep_node(rel: str) -> Dict[str, Any]:
        node: Dict[str, Any] = {"file": rel, "children": [], "missing_children": []}
        if rel in visited_tree or rel not in tex_cache:
            return node
        visited_tree.add(rel)
        _, cleaned = tex_cache[rel]
        cur_path = (project_root / rel).resolve()
        for ln, code in cleaned:
            for m in re.finditer(r"\\(?:input|include|subfile)\{([^}]+)\}", code):
                target = m.group(1).strip()
                resolved = _resolve_tex_include(cur_path, project_root, target)
                if resolved is not None:
                    child_rel = posix_rel(resolved, project_root)
                    node["children"].append(build_dep_node(child_rel))
                else:
                    node["missing_children"].append({"target": target, "line": ln})
                    diagnostics.append({
                        "severity": "error",
                        "category": "missing_asset",
                        "file": rel,
                        "line": ln,
                        "message": f"子文件引用缺失：\\input/\\include{{{target}}} 未找到对应 .tex 文件。",
                        "context": code.strip()[:140],
                        "suggested_fix": FIX_HINTS["missing_asset"],
                    })
        return node

    if main_tex_rel:
        dependency_tree = build_dep_node(main_tex_rel)

    # 遍历全部 .tex 文件抽取元数据、宏包、标签、引用、资产与静态语法检查
    ref_re = re.compile(r"\\(?:ref|eqref|pageref|autoref|cref|Cref|nameref|vref)\*?\{([^}]+)\}")
    cite_re = re.compile(
        r"\\(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear|autocite|parencite|textcite|footcite|fullcite|supercite)\*?"
        r"(?:\[[^\]]*\]){0,2}\{([^}]+)\}"
    )
    label_re = re.compile(r"\\label\{([^}]+)\}")
    pkg_re = re.compile(r"\\(?:usepackage|RequirePackage)(?:\[([^\]]*)\])?\{([^}]+)\}")
    doccls_re = re.compile(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]+)\}")
    gpath_re = re.compile(r"\\graphicspath\{(.+)\}")
    incg_re = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
    bib_cmd_re = re.compile(r"\\(?:bibliography|addbibresource)(?:\[[^\]]*\])?\{([^}]+)\}")

    # 先扫一遍收集 graphicspath
    for rel, (_, cleaned) in tex_cache.items():
        for _, code in cleaned:
            for gm in gpath_re.finditer(code):
                for sub in re.findall(r"\{([^}]+)\}", gm.group(1)):
                    graphics_paths.append(sub)

    for rel, (raw_txt, cleaned) in tex_cache.items():
        if re.search(r"[\u4e00-\u9fff]", raw_txt):
            has_chinese = True

        # 语法与表格检查
        diagnostics.extend(check_syntax_single_tex(rel, cleaned))

        cur_path = (project_root / rel).resolve()
        for ln, code in cleaned:
            # documentclass
            dm = doccls_re.search(code)
            if dm and (rel == main_tex_rel or not docclass_info["name"]):
                cls_name = dm.group(2).strip()
                local_cls = any(c.stem == cls_name for c in cls_files)
                sys_cls = kpsewhich_exists(f"{cls_name}.cls", toolchain)
                docclass_info = {
                    "name": cls_name,
                    "options": (dm.group(1) or "").strip(),
                    "file": rel,
                    "line": ln,
                    "local_cls_found": local_cls,
                    "system_cls_found": sys_cls,
                }
                template_required["documentclass"] = True
                if not local_cls and sys_cls is False:
                    diagnostics.append({
                        "severity": "error",
                        "category": "missing_package_or_cls",
                        "file": rel,
                        "line": ln,
                        "message": f"模板类文件 '{cls_name}.cls' 在本地工程和 TeX 树中均未找到。",
                        "context": code.strip()[:140],
                        "suggested_fix": FIX_HINTS["missing_package_or_cls"],
                    })

            # 模板核心项
            if r"\begin{document}" in code:
                template_required["begin_document"] = True
            if r"\end{document}" in code:
                template_required["end_document"] = True
            if re.search(r"\\title(?:\[[^\]]*\])?\{", code):
                template_required["title"] = True
            if re.search(r"\\author(?:\[[^\]]*\])?\{", code):
                template_required["author"] = True
            if r"\maketitle" in code:
                template_required["maketitle"] = True
            if r"\begin{abstract}" in code or re.search(r"\\abstract\{", code):
                template_required["abstract"] = True

            # 宏包列表
            for pm in pkg_re.finditer(code):
                opts = (pm.group(1) or "").strip()
                for p_name in [x.strip() for x in pm.group(2).split(",") if x.strip()]:
                    packages.append({"name": p_name, "options": opts, "file": rel, "line": ln})
                    package_names_ordered.append(p_name)
                    local_sty = any(s.stem == p_name for s in sty_files)
                    sys_sty = kpsewhich_exists(f"{p_name}.sty", toolchain)
                    if not local_sty and sys_sty is False:
                        diagnostics.append({
                            "severity": "error",
                            "category": "missing_package_or_cls",
                            "file": rel,
                            "line": ln,
                            "message": f"宏包 '{p_name}.sty' 在本地工程与当前 TeX 发行版中均未找到。",
                            "context": code.strip()[:140],
                            "suggested_fix": FIX_HINTS["missing_package_or_cls"],
                        })

            # labels
            for lm in label_re.finditer(code):
                k = lm.group(1).strip()
                labels.setdefault(k, []).append({"file": rel, "line": ln})

            # refs
            for rm in ref_re.finditer(code):
                for k in [x.strip() for x in rm.group(1).split(",") if x.strip()]:
                    refs.append({"key": k, "file": rel, "line": ln})

            # cites
            for cm in cite_re.finditer(code):
                for k in [x.strip() for x in cm.group(1).split(",") if x.strip()]:
                    cites.append({"key": k, "file": rel, "line": ln})

            # bibliography files
            for bm in bib_cmd_re.finditer(code):
                for btarget in [x.strip() for x in bm.group(1).split(",") if x.strip()]:
                    referenced_bib_files.append(btarget)
                    bname = btarget if btarget.endswith(".bib") else f"{btarget}.bib"
                    if not any((project_root / bname).exists() or (cur_path.parent / bname).exists() or bf.name == Path(bname).name for bf in bib_files):
                        diagnostics.append({
                            "severity": "error",
                            "category": "missing_asset",
                            "file": rel,
                            "line": ln,
                            "message": f"参考文献数据库 '{bname}' 未在工程目录中找到。",
                            "context": code.strip()[:140],
                            "suggested_fix": FIX_HINTS["missing_asset"],
                        })

            # includegraphics
            for im in incg_re.finditer(code):
                asset_target = im.group(1).strip()
                resolved_img = _resolve_graphic(cur_path, project_root, asset_target, graphics_paths)
                referenced_assets.append({
                    "target": asset_target,
                    "file": rel,
                    "line": ln,
                    "exists": resolved_img is not None,
                    "resolved": posix_rel(resolved_img, project_root) if resolved_img else "",
                })
                if resolved_img is None:
                    diagnostics.append({
                        "severity": "error",
                        "category": "missing_asset",
                        "file": rel,
                        "line": ln,
                        "message": f"图片资源缺失：\\includegraphics{{{asset_target}}} 未找到对应文件。",
                        "context": code.strip()[:140],
                        "suggested_fix": FIX_HINTS["missing_asset"],
                    })

            # 记录需特定宏包的命令/环境
            for pat, tag in (
                (r"\\(?:toprule|midrule|bottomrule|cmidrule)\b", "booktabs_cmd"),
                (r"\\begin\{(?:align\*?|gather\*?|multline\*?|split|cases)\}|\\eqref\b|\\text\{", "amsmath_cmd"),
                (r"\\includegraphics\b", "graphicx_cmd"),
                (r"\\multirow\b", "multirow_cmd"),
                (r"\\begin\{tabularx\}", "tabularx_cmd"),
                (r"\\begin\{longtable\}", "longtable_cmd"),
                (r"\\(?:mathbb|mathfrak)\b", "amssymb_cmd"),
                (r"\\(?:SI|qty|num)\{", "siunitx_cmd"),
            ):
                if re.search(pat, code):
                    used_commands.add(tag)

    pkg_set = set(package_names_ordered)
    cls_name = docclass_info.get("name", "")
    anchor_file = main_tex_rel or (posix_rel(tex_files[0], project_root) if tex_files else "main.tex")

    # 交叉引用核验
    for k, locs in labels.items():
        if len(locs) > 1:
            diagnostics.append({
                "severity": "error",
                "category": "duplicate_label",
                "file": locs[1]["file"],
                "line": locs[1]["line"],
                "message": f"重复定义 \\label{{{k}}}（首次定义位于 {locs[0]['file']}:{locs[0]['line']}）。",
                "context": k,
                "suggested_fix": FIX_HINTS["duplicate_label"],
            })

    for r in refs:
        if r["key"] not in labels:
            diagnostics.append({
                "severity": "error",
                "category": "undefined_ref",
                "file": r["file"],
                "line": r["line"],
                "message": f"未定义的交叉引用 \\ref/\\eqref{{{r['key']}}}，全工程未找到匹配 \\label。",
                "context": r["key"],
                "suggested_fix": FIX_HINTS["undefined_ref"],
            })

    # 文献引用核验
    cited_keys: Set[str] = set()
    for c in cites:
        cited_keys.add(c["key"])
        if c["key"] not in bib_entries:
            diagnostics.append({
                "severity": "error",
                "category": "undefined_citation",
                "file": c["file"],
                "line": c["line"],
                "message": f"未定义的文献引用 \\cite{{{c['key']}}}，.bib 文件中未找到该条目。",
                "context": c["key"],
                "suggested_fix": FIX_HINTS["undefined_citation"],
            })

    orphan_bib_keys = sorted(k for k in bib_entries if k not in cited_keys)
    for ok in orphan_bib_keys:
        ent = bib_entries[ok]
        diagnostics.append({
            "severity": "warning",
            "category": "orphan_bib_entry",
            "file": ent["file"],
            "line": ent["line"],
            "message": f".bib 条目 '{ok}' 未在正文中被 \\cite 引用（孤立参考文献条目）。",
            "context": ok,
            "suggested_fix": FIX_HINTS["orphan_bib_entry"],
        })

    # 宏包缺失静态推断
    pkg_rules = [
        ("booktabs_cmd", {"booktabs"}, "booktabs", "使用了 \\toprule/\\midrule/\\bottomrule 等三线表命令"),
        ("amsmath_cmd", {"amsmath", "mathtools", "amsart", "IEEEtran"}, "amsmath", "使用了 align/\\eqref/\\text 等数学命令"),
        ("graphicx_cmd", {"graphicx", "graphics", "beamer"}, "graphicx", "使用了 \\includegraphics 插图命令"),
        ("multirow_cmd", {"multirow"}, "multirow", "使用了 \\multirow 合并行命令"),
        ("tabularx_cmd", {"tabularx"}, "tabularx", "使用了 tabularx 环境"),
        ("longtable_cmd", {"longtable"}, "longtable", "使用了 longtable 跨页表环境"),
        ("amssymb_cmd", {"amssymb", "amsfonts"}, "amssymb", "使用了 \\mathbb/\\mathfrak 数学符号"),
        ("siunitx_cmd", {"siunitx"}, "siunitx", "使用了 \\SI/\\qty/\\num 单位命令"),
    ]
    for tag, providers, suggest_pkg, desc in pkg_rules:
        if tag in used_commands and not (pkg_set & providers) and cls_name not in providers:
            diagnostics.append({
                "severity": "error",
                "category": "missing_package",
                "file": anchor_file,
                "line": docclass_info.get("line", 1),
                "message": f"{desc}，但导言区未加载 \\usepackage{{{suggest_pkg}}}。",
                "context": suggest_pkg,
                "suggested_fix": f"在导言区添加 \\usepackage{{{suggest_pkg}}}。",
            })

    # 中文排版与引擎匹配检查
    cjk_classes = {"ctexart", "ctexrep", "ctexbook", "ctexbeamer", "thuthesis", "ustcthesis", "fduthesis"}
    cjk_pkgs = {"ctex", "xeCJK", "CJKutf8", "luatexja", "luatexja-fontspec"}
    if has_chinese and cls_name not in cjk_classes and not (pkg_set & cjk_pkgs):
        diagnostics.append({
            "severity": "error",
            "category": "engine_mismatch",
            "file": anchor_file,
            "line": docclass_info.get("line", 1),
            "message": "源码包含中文字符，但既未使用 ctex 文档类也未加载 xeCJK/ctex 宏包，默认 pdflatex 编译将乱码或失败。",
            "context": "CJK support missing",
            "suggested_fix": "加载 \\usepackage{xeCJK} 或 \\usepackage{ctex} 并使用 xelatex 编译。",
        })

    # 宏包加载顺序检查（hyperref 经典陷阱）
    if "hyperref" in package_names_ordered:
        h_idx = package_names_ordered.index("hyperref")
        for should_precede in ("amsmath", "geometry", "graphicx", "booktabs", "xcolor", "natbib", "biblatex"):
            if should_precede in package_names_ordered and package_names_ordered.index(should_precede) > h_idx:
                diagnostics.append({
                    "severity": "warning",
                    "category": "package_order_warning",
                    "file": anchor_file,
                    "line": docclass_info.get("line", 1),
                    "message": f"宏包加载顺序风险：hyperref 早于 {should_precede} 加载，可能引发链接锚点或重定义冲突。",
                    "context": f"hyperref (#{h_idx + 1}) before {should_precede}",
                    "suggested_fix": FIX_HINTS["package_order_warning"],
                })
        if "cleveref" in package_names_ordered and package_names_ordered.index("cleveref") < h_idx:
            diagnostics.append({
                "severity": "warning",
                "category": "package_order_warning",
                "file": anchor_file,
                "line": docclass_info.get("line", 1),
                "message": "宏包加载顺序风险：cleveref 应在 hyperref 之后加载。",
                "context": "cleveref before hyperref",
                "suggested_fix": "将 \\usepackage{cleveref} 移至 \\usepackage{hyperref} 之后。",
            })

    # 模板必填项检查（仅当工程有 .tex 文件时执行）
    if tex_files:
        if not template_required["documentclass"] or not template_required["begin_document"] or not template_required["end_document"]:
            missing_core = [k for k in ("documentclass", "begin_document", "end_document") if not template_required[k]]
            diagnostics.append({
                "severity": "error",
                "category": "missing_template_required",
                "file": anchor_file,
                "line": 1,
                "message": f"文档缺少最基本编译结构：{', '.join(missing_core)}。",
                "context": str(missing_core),
                "suggested_fix": FIX_HINTS["missing_template_required"],
            })
        elif cls_name not in ("standalone", "letter", "minimal"):
            missing_meta = [k for k in ("title", "author", "maketitle") if not template_required[k]]
            if missing_meta:
                diagnostics.append({
                    "severity": "error",
                    "category": "missing_template_required",
                    "file": anchor_file,
                    "line": docclass_info.get("line", 1),
                    "message": f"模板必填项缺失：{', '.join(missing_meta)}。",
                    "context": f"documentclass={cls_name}",
                    "suggested_fix": FIX_HINTS["missing_template_required"],
                })
            if not template_required["abstract"] and cls_name not in ("beamer", "book", "ctexbook"):
                diagnostics.append({
                    "severity": "warning",
                    "category": "missing_template_required",
                    "file": anchor_file,
                    "line": docclass_info.get("line", 1),
                    "message": "学术稿件模板未检测到 abstract 环境/摘要命令，请核对目标期刊/会议模板要求。",
                    "context": f"documentclass={cls_name}",
                    "suggested_fix": "若模板要求摘要，补充 \\begin{abstract}...\\end{abstract}。",
                })

    # 推荐引擎与参考文献后端
    if "luacode" in pkg_set or "luatexja" in pkg_set:
        recommended_engine = "lualatex"
    elif has_chinese or bool(pkg_set & {"fontspec", "xeCJK", "ctex"}) or cls_name in cjk_classes:
        recommended_engine = "xelatex"
    else:
        recommended_engine = "pdflatex"

    if "biblatex" in pkg_set:
        recommended_bib_tool = "biber"
    elif bib_files or referenced_bib_files or cites:
        recommended_bib_tool = "bibtex"
    else:
        recommended_bib_tool = "none"

    # 解析输入工程中已有的历史 .log（若有）
    existing_log_diags: List[Dict[str, Any]] = []
    for lf in log_files:
        lrel = posix_rel(lf, project_root)
        ltxt, _, lerr = read_text_safe(lf)
        if not lerr and ltxt.strip():
            parsed = parse_latex_log(ltxt, default_file=anchor_file)
            for item in parsed["diagnostics"]:
                item["source_log"] = lrel
                existing_log_diags.append(item)

    return {
        "project_root": str(project_root),
        "file_counts": {
            "total": len(all_files),
            "tex": len(tex_files),
            "bib": len(bib_files),
            "cls": len(cls_files),
            "sty": len(sty_files),
            "images": len(image_files),
            "logs": len(log_files),
        },
        "files": {
            "tex": [posix_rel(p, project_root) for p in tex_files],
            "bib": [posix_rel(p, project_root) for p in bib_files],
            "cls": [posix_rel(p, project_root) for p in cls_files],
            "sty": [posix_rel(p, project_root) for p in sty_files],
            "images": [posix_rel(p, project_root) for p in image_files],
            "logs": [posix_rel(p, project_root) for p in log_files],
        },
        "main_tex": main_tex_rel,
        "main_candidates": [rel for _, rel, _ in main_candidates],
        "documentclass": docclass_info,
        "packages": packages,
        "dependency_tree": dependency_tree,
        "has_chinese": has_chinese,
        "recommended_engine": recommended_engine,
        "recommended_bib_tool": recommended_bib_tool,
        "template_required": template_required,
        "cross_references": {
            "label_count": len(labels),
            "ref_count": len(refs),
            "labels": {k: v for k, v in sorted(labels.items())},
            "undefined_refs": sorted({r["key"] for r in refs if r["key"] not in labels}),
            "duplicate_labels": sorted(k for k, v in labels.items() if len(v) > 1),
        },
        "bibliography": {
            "bib_entry_count": len(bib_entries),
            "cite_count": len(cites),
            "unique_cited_keys": sorted(cited_keys),
            "undefined_citations": sorted({c["key"] for c in cites if c["key"] not in bib_entries}),
            "orphan_bib_keys": orphan_bib_keys,
            "referenced_bib_files": sorted(set(referenced_bib_files)),
        },
        "assets": referenced_assets,
        "static_diagnostics": _dedup_diagnostics(diagnostics),
        "existing_log_diagnostics": _dedup_diagnostics(existing_log_diags),
    }


# ---------------------------------------------------------------------------
# 全量 .log 诊断解析器（不停在首错）
# ---------------------------------------------------------------------------

def _classify_latex_message(msg: str) -> Tuple[str, str]:
    """根据 TeX/LaTeX 日志消息返回 (severity, category)。"""
    low = msg.lower()
    if re.search(r"file [`'\"][^`'\"]+\.(?:sty|cls)[`'\"] not found", low):
        return "error", "missing_package_or_cls"
    if re.search(r"file [`'\"][^`'\"]+[`'\"] not found", low):
        return "error", "missing_asset"
    if "undefined control sequence" in low:
        return "error", "undefined_control_sequence"
    if (
        "missing $ inserted" in low
        or "display math should end" in low
        or "bad math environment delimiter" in low
        or "math mode" in low
        or "double subscript" in low
        or "double superscript" in low
    ):
        return "error", "math_mode_error"
    if "extra alignment tab has been changed to \\cr" in low or "misplaced alignment tab" in low:
        return "error", "table_column_mismatch"
    if "ended by \\end" in low or "environment" in low and "undefined" in low:
        return "error", "env_mismatch"
    if "font " in low and ("not loadable" in low or "cannot be found" in low or "metric" in low) or "fontspec error" in low:
        return "error", "missing_font"
    if "missing }" in low or "too many }" in low or "runaway argument" in low:
        return "error", "brace_mismatch"
    if "reference" in low and "undefined" in low:
        return "warning", "undefined_ref"
    if "citation" in low and ("undefined" in low or "could not be found" in low):
        return "warning", "undefined_citation"
    if "overfull \\hbox" in low:
        return "warning", "overfull_hbox"
    if "rerun" in low or "label(s) may have changed" in low:
        return "warning", "rerun_needed"
    return "error", "other_latex_error"


def _dedup_diagnostics(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: Set[Tuple[str, str, int, str]] = set()
    out: List[Dict[str, Any]] = []
    for it in items:
        key = (
            str(it.get("category", "")),
            str(it.get("file", "")),
            int(it.get("line", 0) or 0),
            str(it.get("message", ""))[:100],
        )
        if key not in seen:
            seen.add(key)
            out.append(it)
    # 按严重度 error > warning > info，再按文件和行号排序
    rank = {"error": 0, "warning": 1, "info": 2}
    out.sort(key=lambda x: (rank.get(x.get("severity", "info"), 3), str(x.get("file", "")), int(x.get("line", 0) or 0)))
    return out


def parse_latex_log(log_text: str, default_file: str = "main.tex") -> Dict[str, Any]:
    """
    全量解析 TeX/LaTeX .log 文本，定位全部真实错误与关键警告（绝不停在第一条报错）。
    同时支持 -file-line-error 格式与传统 '! Error' + 'l.<line>' 格式，并维护文件堆栈。
    """
    lines = log_text.splitlines()
    file_stack: List[str] = [default_file]
    diags: List[Dict[str, Any]] = []
    rerun_requested = False
    output_pdf_noted = False

    # file:line: message (-file-line-error 模式)
    fle_re = re.compile(r"^((?:\./)?[^\s:]+\.(?:tex|sty|cls|bbl|aux|bib)):(\d+):\s*(.+)$")
    line_num_re = re.compile(r"^l\.(\d+)\s*(.*)$")
    ref_warn_re = re.compile(
        r"LaTeX Warning:\s*Reference\s+[`'\"]([^`'\"]+)[`'\"]\s+on page\s+\S+\s+undefined(?:\s+on input line\s+(\d+))?",
        re.IGNORECASE,
    )
    cite_warn_re = re.compile(
        r"(?:LaTeX|Package natbib|Package biblatex) Warning:\s*Citation\s+[`'\"]([^`'\"]+)[`'\"]\s+.*?(?:undefined|could not be found)(?:.*?input line\s+(\d+))?",
        re.IGNORECASE,
    )
    overfull_re = re.compile(
        r"Overfull \\hbox\s*\(([0-9.]+pt)\s+too wide\).*?(?:at lines?\s+(\d+)(?:--(\d+))?|at line\s+(\d+))?",
        re.IGNORECASE,
    )
    open_file_re = re.compile(r"\(([^\s\(\)]+\.(?:tex|sty|cls|bbl|bib|aux))")

    n = len(lines)
    i = 0
    while i < n:
        ln = lines[i]
        stripped = ln.strip()

        # 追踪文件进栈/出栈（启发式，避免括号噪声污染）
        for fm in open_file_re.finditer(ln):
            fpath = fm.group(1).lstrip("./")
            file_stack.append(fpath)
        if ")" in ln and len(file_stack) > 1:
            opens = ln.count("(")
            closes = ln.count(")")
            for _ in range(max(0, closes - opens)):
                if len(file_stack) > 1:
                    file_stack.pop()

        cur_file = file_stack[-1] if file_stack else default_file

        if "Output written on " in ln and ".pdf" in ln:
            output_pdf_noted = True

        # 1. -file-line-error 错误
        m_fle = fle_re.match(stripped)
        if m_fle:
            err_file = m_fle.group(1).lstrip("./")
            err_line = int(m_fle.group(2))
            err_msg = m_fle.group(3).strip()
            ctx_parts = []
            # 往后收集 1-3 行辅助上下文（如 l.42 \badcmd）
            for k in range(i + 1, min(i + 4, n)):
                nxt = lines[k].strip()
                if not nxt or nxt.startswith("!") or fle_re.match(nxt):
                    break
                if nxt.startswith("l.") or nxt.startswith("<") or "not found" in nxt.lower():
                    ctx_parts.append(nxt)
            full_msg = err_msg + (" | " + " ".join(ctx_parts) if ctx_parts else "")
            sev, cat = _classify_latex_message(full_msg)
            diags.append({
                "severity": sev,
                "category": cat,
                "file": err_file,
                "line": err_line,
                "message": err_msg,
                "context": " ".join(ctx_parts)[:180],
                "suggested_fix": FIX_HINTS.get(cat, FIX_HINTS["other_latex_error"]),
            })
            i += 1
            continue

        # 2. 传统 '! Error' 块
        if stripped.startswith("!"):
            err_msg = stripped.lstrip("!").strip()
            err_line = 0
            ctx = ""
            # 向下最多看 8 行寻找 l.<line>
            for k in range(i + 1, min(i + 9, n)):
                sub = lines[k].strip()
                if sub.startswith("!") or fle_re.match(sub):
                    break
                ml = line_num_re.match(sub)
                if ml:
                    err_line = int(ml.group(1))
                    ctx = ml.group(2).strip()
                    break
                if not ctx and sub and not sub.startswith("Type  H"):
                    ctx = sub
            sev, cat = _classify_latex_message(err_msg + " " + ctx)
            diags.append({
                "severity": sev,
                "category": cat,
                "file": cur_file,
                "line": err_line,
                "message": err_msg,
                "context": ctx[:180],
                "suggested_fix": FIX_HINTS.get(cat, FIX_HINTS["other_latex_error"]),
            })
            i += 1
            continue

        # 3. 跨行 LaTeX/Package Warning 拼接（若下一行缩进续行）
        merged_warn = stripped
        if ("Warning:" in stripped or "Overfull \\hbox" in stripped) and i + 1 < n:
            nxt_raw = lines[i + 1]
            if nxt_raw.startswith(" ") and nxt_raw.strip():
                merged_warn = stripped + " " + nxt_raw.strip()

        m_ref = ref_warn_re.search(merged_warn)
        if m_ref:
            diags.append({
                "severity": "warning",
                "category": "undefined_ref",
                "file": cur_file,
                "line": int(m_ref.group(2) or 0),
                "message": f"未解析交叉引用 '{m_ref.group(1)}'。",
                "context": merged_warn[:180],
                "suggested_fix": FIX_HINTS["undefined_ref"],
            })
            i += 1
            continue

        m_cite = cite_warn_re.search(merged_warn)
        if m_cite:
            diags.append({
                "severity": "warning",
                "category": "undefined_citation",
                "file": cur_file,
                "line": int(m_cite.group(2) or 0),
                "message": f"未解析文献引用 '{m_cite.group(1)}'。",
                "context": merged_warn[:180],
                "suggested_fix": FIX_HINTS["undefined_citation"],
            })
            i += 1
            continue

        m_over = overfull_re.search(merged_warn)
        if m_over:
            width_pt = m_over.group(1)
            line_start = int(m_over.group(2) or m_over.group(4) or 0)
            diags.append({
                "severity": "warning",
                "category": "overfull_hbox",
                "file": cur_file,
                "line": line_start,
                "message": f"水平盒溢出 Overfull \\hbox ({width_pt} too wide)。",
                "context": merged_warn[:180],
                "suggested_fix": FIX_HINTS["overfull_hbox"],
            })
            i += 1
            continue

        if (
            "rerun to get cross-references right" in merged_warn.lower()
            or "label(s) may have changed" in merged_warn.lower()
            or "please rerun latex" in merged_warn.lower()
            or "rerun to get citations correct" in merged_warn.lower()
        ):
            rerun_requested = True
            diags.append({
                "severity": "warning",
                "category": "rerun_needed",
                "file": cur_file,
                "line": 0,
                "message": merged_warn[:180],
                "context": "",
                "suggested_fix": FIX_HINTS["rerun_needed"],
            })

        i += 1

    deduped = _dedup_diagnostics(diags)
    error_count = sum(1 for d in deduped if d["severity"] == "error")
    warning_count = sum(1 for d in deduped if d["severity"] == "warning")
    by_cat: Dict[str, int] = {}
    for d in deduped:
        by_cat[d["category"]] = by_cat.get(d["category"], 0) + 1

    return {
        "error_count": error_count,
        "warning_count": warning_count,
        "rerun_requested": rerun_requested,
        "output_pdf_noted": output_pdf_noted,
        "category_counts": by_cat,
        "diagnostics": deduped,
    }


# ---------------------------------------------------------------------------
# 多遍编译收敛与 PDF 预览渲染
# ---------------------------------------------------------------------------

def _select_engine(requested: str, recommended: str, toolchain: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    """选择可用编译引擎，返回 (engine_name, exe_path)。"""
    tools = toolchain.get("tools", {})
    if requested != "auto":
        info = tools.get(requested, {})
        return (requested, info["path"]) if info.get("available") else (None, None)

    order = [recommended] + [e for e in ("xelatex", "pdflatex", "lualatex") if e != recommended]
    for eng in order:
        info = tools.get(eng, {})
        if info.get("available"):
            return eng, info["path"]
    return None, None


def _snapshot_aux_hash(build_dir: Path, stem: str) -> str:
    h = hashlib.sha256()
    for ext in (".aux", ".toc", ".lof", ".lot", ".out", ".bbl"):
        p = build_dir / f"{stem}{ext}"
        if p.exists():
            h.update(ext.encode("ascii"))
            h.update(p.read_bytes())
    return h.hexdigest()


def run_compile_loop(
    project_dir: Path,
    work_dir: Path,
    out_dir: Path,
    main_tex_rel: str,
    analysis: Dict[str, Any],
    toolchain: Dict[str, Any],
    engine_choice: str = "auto",
    max_passes: int = 4,
    timeout_per_pass: int = 120,
) -> Dict[str, Any]:
    """
    执行确定性多遍编译收敛（nonstopmode + file-line-error），
    收集全量 .log 根因、记录完整复现命令并在成功时渲染关键页 PNG 预览。
    """
    recommended_eng = analysis.get("recommended_engine", "pdflatex")
    recommended_bib = analysis.get("recommended_bib_tool", "none")
    eng_name, eng_exe = _select_engine(engine_choice, recommended_eng, toolchain)

    comp: Dict[str, Any] = {
        "requested": True,
        "executed": False,
        "success": False,
        "converged": False,
        "degraded_reason": "",
        "engine_selected": eng_name or "",
        "engine_version": toolchain.get("tools", {}).get(eng_name or "", {}).get("version", ""),
        "bib_tool_selected": "",
        "bib_tool_version": "",
        "passes": [],
        "repro_commands": [],
        "log_path": "",
        "log_summary": {},
        "pdf_path": "",
        "pdf_info": {},
        "preview_images": [],
    }

    if not eng_name or not eng_exe:
        comp["degraded_reason"] = "tex_toolchain_unavailable"
        return comp

    # 准备隔离构建目录
    build_dir = work_dir / "build_run"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    shutil.copytree(project_dir, build_dir)

    main_path = build_dir / main_tex_rel
    if not main_path.exists():
        comp["degraded_reason"] = f"main_tex_not_found:{main_tex_rel}"
        return comp

    run_cwd = main_path.parent
    tex_filename = main_path.name
    stem = main_path.stem
    comp["executed"] = True

    def exec_step(step_name: str, cmd: List[str]) -> Dict[str, Any]:
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(run_cwd),
                capture_output=True,
                text=True,
                timeout=timeout_per_pass,
                encoding="utf-8",
                errors="replace",
            )
            rc = proc.returncode
            timed_out = False
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-15:]
        except subprocess.TimeoutExpired:
            rc = -1
            timed_out = True
            tail = [f"TIMEOUT after {timeout_per_pass}s"]
        except Exception as exc:
            rc = -2
            timed_out = False
            tail = [f"EXEC_ERROR: {exc}"]
        elapsed = round(time.monotonic() - t0, 3)
        # 构造可复现人类命令（用引擎名替代绝对路径）
        human_cmd = " ".join([Path(cmd[0]).name] + cmd[1:])
        comp["repro_commands"].append(human_cmd)
        rec = {
            "step": step_name,
            "command": human_cmd,
            "returncode": rc,
            "timed_out": timed_out,
            "duration_sec": elapsed,
            "output_tail": tail[-6:],
        }
        comp["passes"].append(rec)
        return rec

    tex_cmd = [eng_exe, "-interaction=nonstopmode", "-file-line-error", tex_filename]

    # Pass 1
    prev_aux = ""
    p1 = exec_step("pass_1_tex", tex_cmd)
    cur_aux = _snapshot_aux_hash(run_cwd, stem)

    # 若需文献编译且工具存在，插入 bibtex/biber
    bib_ran = False
    if recommended_bib in ("bibtex", "biber"):
        bib_info = toolchain.get("tools", {}).get(recommended_bib, {})
        if bib_info.get("available"):
            aux_or_bcf = run_cwd / (f"{stem}.bcf" if recommended_bib == "biber" else f"{stem}.aux")
            if aux_or_bcf.exists():
                comp["bib_tool_selected"] = recommended_bib
                comp["bib_tool_version"] = bib_info.get("version", "")
                exec_step(f"pass_bib_{recommended_bib}", [bib_info["path"], stem])
                bib_ran = True
        else:
            comp["degraded_reason"] = f"bib_tool_unavailable:{recommended_bib}"

    # 读取第 1 遍日志判断是否需后续收敛轮次
    log_file = run_cwd / f"{stem}.log"
    latest_log_text = read_text_safe(log_file)[0] if log_file.exists() else ""
    parsed_log = parse_latex_log(latest_log_text, default_file=main_tex_rel) if latest_log_text else {
        "error_count": 0, "warning_count": 0, "rerun_requested": False,
        "output_pdf_noted": False, "category_counts": {}, "diagnostics": [],
    }

    last_rc = p1["returncode"]
    # 后续收敛轮次（若无致命阻塞错误或需要 rerun / 跑了 bib）
    need_more = (
        bib_ran
        or parsed_log["rerun_requested"]
        or any(d["category"] in ("undefined_ref", "undefined_citation") for d in parsed_log["diagnostics"])
        or (cur_aux != prev_aux and bool(cur_aux))
    )
    pass_idx = 2
    while pass_idx <= max(2, max_passes) and need_more:
        prev_aux = cur_aux
        rec = exec_step(f"pass_{pass_idx}_tex", tex_cmd)
        last_rc = rec["returncode"]
        cur_aux = _snapshot_aux_hash(run_cwd, stem)
        latest_log_text = read_text_safe(log_file)[0] if log_file.exists() else ""
        parsed_log = parse_latex_log(latest_log_text, default_file=main_tex_rel) if latest_log_text else parsed_log

        if not parsed_log["rerun_requested"] and cur_aux == prev_aux and parsed_log["error_count"] == 0:
            comp["converged"] = True
            break
        need_more = (
            parsed_log["rerun_requested"]
            or cur_aux != prev_aux
            or any(d["category"] in ("undefined_ref", "undefined_citation") for d in parsed_log["diagnostics"])
        )
        pass_idx += 1

    if not need_more and parsed_log["error_count"] == 0 and last_rc == 0:
        comp["converged"] = True

    # 拷贝日志到 out_dir 以便复核
    if log_file.exists():
        out_log = out_dir / f"{stem}.log"
        out_log.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(log_file, out_log)
        comp["log_path"] = posix_rel(out_log, out_dir)
    comp["log_summary"] = parsed_log

    # 检查 PDF 与渲染预览
    pdf_file = run_cwd / f"{stem}.pdf"
    if pdf_file.exists() and pdf_file.stat().st_size > 0:
        out_pdf = out_dir / f"{stem}.pdf"
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pdf_file, out_pdf)
        comp["pdf_path"] = posix_rel(out_pdf, out_dir)
        comp["success"] = (last_rc == 0 and parsed_log["error_count"] == 0)

        # pdfinfo
        pdfinfo_tool = toolchain.get("tools", {}).get("pdfinfo", {})
        pages = 1
        if pdfinfo_tool.get("available"):
            try:
                pi = subprocess.run(
                    [pdfinfo_tool["path"], str(out_pdf)],
                    capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace",
                )
                if pi.returncode == 0:
                    info_map = {}
                    for ln in pi.stdout.splitlines():
                        if ":" in ln:
                            k, v = ln.split(":", 1)
                            info_map[k.strip()] = v.strip()
                    comp["pdf_info"] = {
                        "pages": int(info_map["Pages"]) if info_map.get("Pages", "").isdigit() else 0,
                        "page_size": info_map.get("Page size", ""),
                        "producer": info_map.get("Producer", ""),
                    }
                    if comp["pdf_info"]["pages"] > 0:
                        pages = comp["pdf_info"]["pages"]
            except Exception:
                pass

        # pdftoppm 渲染首页及关键页（最多 5 页）
        ppm_tool = toolchain.get("tools", {}).get("pdftoppm", {})
        if ppm_tool.get("available"):
            preview_dir = out_dir / "previews"
            preview_dir.mkdir(parents=True, exist_ok=True)
            prefix = preview_dir / "page"
            try:
                subprocess.run(
                    [ppm_tool["path"], "-png", "-r", "150", "-f", "1", "-l", str(min(pages, 5)), str(out_pdf), str(prefix)],
                    capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace",
                )
                pngs = sorted(preview_dir.glob("page*.png"))
                comp["preview_images"] = [posix_rel(p, out_dir) for p in pngs]
            except Exception:
                pass
    else:
        comp["success"] = False

    return comp


# ---------------------------------------------------------------------------
# Diff 生成与动态合同映射
# ---------------------------------------------------------------------------

def compute_project_diffs(orig_dir: Path, edited_dir: Path) -> List[Dict[str, Any]]:
    """对比原始快照与编辑后工程，输出逐文件变更记录与紧凑 unified diff。"""
    changes: List[Dict[str, Any]] = []
    orig_files = {posix_rel(p, orig_dir): p for p in orig_dir.rglob("*") if p.is_file()} if orig_dir.exists() else {}
    edit_files = {posix_rel(p, edited_dir): p for p in edited_dir.rglob("*") if p.is_file()} if edited_dir.exists() else {}
    all_keys = sorted(set(orig_files) | set(edit_files))

    for rel in all_keys:
        op = orig_files.get(rel)
        ep = edit_files.get(rel)
        if op and not ep:
            changes.append({"file": rel, "action": "deleted", "added_lines": 0, "removed_lines": 0, "diff_preview": ""})
            continue
        if ep and not op:
            if ep.suffix.lower() in TEXT_EXTENSIONS:
                etxt, _, _ = read_text_safe(ep)
                lines = etxt.splitlines()
                changes.append({
                    "file": rel,
                    "action": "added",
                    "added_lines": len(lines),
                    "removed_lines": 0,
                    "diff_preview": "\n".join(f"+{ln}" for ln in lines[:30]),
                })
            else:
                changes.append({"file": rel, "action": "added_binary", "added_lines": 0, "removed_lines": 0, "diff_preview": ""})
            continue

        assert op and ep
        if sha256_file(op) == sha256_file(ep):
            continue
        if ep.suffix.lower() not in TEXT_EXTENSIONS:
            changes.append({"file": rel, "action": "modified_binary", "added_lines": 0, "removed_lines": 0, "diff_preview": ""})
            continue

        otxt, _, _ = read_text_safe(op)
        etxt, _, _ = read_text_safe(ep)
        diff_lines = list(difflib.unified_diff(
            otxt.splitlines(),
            etxt.splitlines(),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
            lineterm="",
            n=2,
        ))
        added = sum(1 for d in diff_lines if d.startswith("+") and not d.startswith("+++"))
        removed = sum(1 for d in diff_lines if d.startswith("-") and not d.startswith("---"))
        changes.append({
            "file": rel,
            "action": "modified",
            "added_lines": added,
            "removed_lines": removed,
            "diff_preview": "\n".join(diff_lines[:60]),
        })
    return changes


def map_status_to_contract(internal_status: str, allowed_enum: List[str]) -> str:
    """将内部状态 (completed|partial|failed|refused) 映射至动态 output_contract 允许的枚举值。"""
    if not allowed_enum:
        return internal_status
    if internal_status in allowed_enum:
        return internal_status

    aliases: Dict[str, List[str]] = {
        "completed": ["ok", "success", "succeeded", "done", "pass", "passed", "complete"],
        "partial": ["partial_result", "incomplete", "degraded", "needs_review", "warning", "partial_success"],
        "refused": ["aborted", "rejected", "invalid_input", "blocked", "skipped", "error", "failed"],
        "failed": ["error", "aborted", "fail", "blocked", "partial"],
    }
    lower_map = {e.lower(): e for e in allowed_enum}
    for cand in aliases.get(internal_status, []):
        if cand in lower_map:
            return lower_map[cand]
    # 模糊包含匹配
    for cand in aliases.get(internal_status, []):
        for low, orig in lower_map.items():
            if cand in low:
                return orig
    return allowed_enum[-1]


def build_actionable_fixes(diagnostics: List[Dict[str, Any]], limit: int = 20) -> List[Dict[str, Any]]:
    """从全量诊断中提炼紧凑、按严重度排序的可执行修复清单。"""
    fixes: List[Dict[str, Any]] = []
    for idx, d in enumerate(diagnostics[:limit], start=1):
        fixes.append({
            "priority": "P0" if d.get("severity") == "error" else "P1",
            "id": f"FIX-{idx:02d}",
            "category": d.get("category", "other_latex_error"),
            "location": f"{d.get('file', '')}:{d.get('line', 0)}",
            "issue": d.get("message", ""),
            "action": d.get("suggested_fix", ""),
        })
    return fixes


# ---------------------------------------------------------------------------
# 子命令：prep
# ---------------------------------------------------------------------------

def cmd_prep(args: argparse.Namespace) -> int:
    input_dir = Path(args.input_dir).resolve()
    work_dir = Path(args.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    toolchain = probe_toolchain()
    case_meta = parse_case_and_contract(input_dir)

    # 拷贝输入文件到 /app/work/orig_project 与 /app/work/project
    orig_dir = work_dir / "orig_project"
    proj_dir = work_dir / "project"
    for d in (orig_dir, proj_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    # 忽略元数据以外的全部输入文件，或整目录镜像（排除 case.json/task.md 留在根目录，工程文件保留结构）
    copied_files: List[str] = []
    if input_dir.exists():
        for p in sorted(input_dir.rglob("*")):
            if p.is_file():
                rel = p.relative_to(input_dir)
                if rel.as_posix() in ("case.json", "task.md"):
                    continue
                for target_root in (orig_dir, proj_dir):
                    dst = target_root / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, dst)
                copied_files.append(rel.as_posix())

    analysis = analyze_latex_project(proj_dir, toolchain=toolchain)

    # 生成分页索引 work_index.json（覆盖 task.md 及所有文本源文件）
    index_entries: List[Dict[str, Any]] = []
    if (input_dir / "task.md").exists():
        txt, enc, _ = read_text_safe(input_dir / "task.md")
        index_entries.append({
            "source": "task.md",
            "abs_path": str((input_dir / "task.md").resolve()),
            "lines": len(txt.splitlines()),
            "bytes": (input_dir / "task.md").stat().st_size,
            "encoding": enc,
        })
    for rel in copied_files:
        p = proj_dir / rel
        if p.suffix.lower() in TEXT_EXTENSIONS:
            txt, enc, err = read_text_safe(p)
            if err != "binary_file_skipped":
                index_entries.append({
                    "source": rel,
                    "abs_path": str(p.resolve()),
                    "lines": len(txt.splitlines()),
                    "bytes": p.stat().st_size,
                    "encoding": enc,
                })

    case_brief = {
        "generated_at": utc_now_iso(),
        "input_dir": str(input_dir),
        "work_dir": str(work_dir),
        "case_id": case_meta["case_id"],
        "title": case_meta["title"],
        "case_json_found": case_meta["case_json_found"],
        "case_json_error": case_meta["case_json_error"],
        "task_md_found": case_meta["task_md_found"],
        "task_summary": case_meta["task_summary"],
        "output_contract": case_meta["output_contract"],
        "input_material_count": len(copied_files),
        "toolchain": toolchain,
        "latex_analysis": analysis,
    }
    atomic_write_json(work_dir / "case_brief.json", case_brief)
    atomic_write_json(work_dir / "work_index.json", {"sources": index_entries})

    # 生成 draft.template.json 骨架
    draft_template = {
        "case_id": case_meta["case_id"],
        "main_tex": analysis.get("main_tex") or "",
        "summary": "",
        "edited_files": {},
        "change_records": [
            {
                "file": analysis.get("main_tex") or "main.tex",
                "line": 1,
                "category": "example_replace_me",
                "before": "",
                "after": "",
                "reason": "",
                "source_anchor": "task.md:1",
            }
        ],
        "source_anchors": [],
        "uncertainties": [],
        "manual_checks": [],
        "compile_log_path": "",
        "extra_fields": {},
    }
    atomic_write_json(work_dir / "draft.template.json", draft_template)

    # 生成紧凑可读 ingest_brief.md
    s_diags = analysis["static_diagnostics"]
    err_cnt = sum(1 for d in s_diags if d["severity"] == "error")
    warn_cnt = sum(1 for d in s_diags if d["severity"] == "warning")
    lines_md = [
        f"# LaTeX 工程体检简报 (`{case_meta['case_id']}`)",
        "",
        f"- 题目：{case_meta['title'] or '(未在 case.json 指定)'}",
        f"- 主文件：`{analysis['main_tex'] or '未检测到 .tex 文件'}`（候选：{', '.join(analysis['main_candidates']) or '无'}）",
        f"- 文档类：`{analysis['documentclass'].get('name') or '未知'}`（选项：`{analysis['documentclass'].get('options') or '无'}`）",
        f"- 文件统计：tex={analysis['file_counts']['tex']}, bib={analysis['file_counts']['bib']}, cls={analysis['file_counts']['cls']}, sty={analysis['file_counts']['sty']}, img={analysis['file_counts']['images']}, log={analysis['file_counts']['logs']}",
        f"- 推荐工具链：引擎=`{analysis['recommended_engine']}`，文献=`{analysis['recommended_bib_tool']}`",
        f"- 沙箱可用引擎：`{', '.join(toolchain['available_engines']) or 'NONE（无本地 TeX 发行版，将走静态+日志降级模式）'}`；PDF 渲染=`{toolchain['has_pdf_preview']}`",
        f"- 静态预检结果：**{err_cnt} 个错误，{warn_cnt} 个警告**；交叉引用 labels={analysis['cross_references']['label_count']} / refs={analysis['cross_references']['ref_count']}（未定义 {len(analysis['cross_references']['undefined_refs'])}）；文献 entries={analysis['bibliography']['bib_entry_count']} / cites={analysis['bibliography']['cite_count']}（未定义 {len(analysis['bibliography']['undefined_citations'])}，孤立 {len(analysis['bibliography']['orphan_bib_keys'])}）",
        f"- 动态合同必填字段：`{', '.join(case_meta['output_contract']['required_fields']) or '(默认标准结构)'}`",
        "",
    ]
    if case_meta["task_summary"]:
        lines_md.extend(["## 任务摘要", "", case_meta["task_summary"], ""])
    if s_diags:
        lines_md.append("## 静态预检发现的问题（前 15 条）")
        lines_md.append("")
        for d in s_diags[:15]:
            lines_md.append(f"- [{d['severity'].upper()}][`{d['category']}`] `{d['file']}:{d['line']}` — {d['message']}")
        lines_md.append("")
    if analysis["existing_log_diagnostics"]:
        lines_md.append(f"## 历史 .log 诊断（共 {len(analysis['existing_log_diagnostics'])} 条，前 10 条）")
        lines_md.append("")
        for d in analysis["existing_log_diagnostics"][:10]:
            lines_md.append(f"- [{d['severity'].upper()}][`{d['category']}`] `{d['file']}:{d['line']}` — {d['message']}")
        lines_md.append("")

    atomic_write_text(work_dir / "ingest_brief.md", "\n".join(lines_md) + "\n")

    print(json.dumps({
        "status": "prepared",
        "case_id": case_meta["case_id"],
        "main_tex": analysis["main_tex"],
        "recommended_engine": analysis["recommended_engine"],
        "available_engines": toolchain["available_engines"],
        "static_errors": err_cnt,
        "static_warnings": warn_cnt,
        "brief_path": str(work_dir / "ingest_brief.md"),
        "draft_template": str(work_dir / "draft.template.json"),
    }, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 子命令：read
# ---------------------------------------------------------------------------

def cmd_read(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    idx_path = work_dir / "work_index.json"
    if not idx_path.exists():
        print(json.dumps({"error": "work_index.json not found; run prep first"}, ensure_ascii=False))
        return 1

    idx = json.loads(read_text_safe(idx_path)[0])
    sources: List[Dict[str, Any]] = idx.get("sources", [])

    if args.search:
        pat = re.compile(args.search, re.IGNORECASE)
        hits = []
        for s in sources:
            if args.source and s["source"] != args.source:
                continue
            p = Path(s["abs_path"])
            if not p.exists():
                continue
            txt, _, _ = read_text_safe(p)
            for ln, line in enumerate(txt.splitlines(), start=1):
                if pat.search(line):
                    hits.append({"source": s["source"], "line": ln, "text": line[:200]})
                    if len(hits) >= args.limit:
                        break
            if len(hits) >= args.limit:
                break
        print(json.dumps({"query": args.search, "hit_count": len(hits), "hits": hits}, ensure_ascii=False, indent=2))
        return 0

    if not args.source:
        print(json.dumps({"sources": [{k: v for k, v in s.items() if k != "abs_path"} for s in sources]}, ensure_ascii=False, indent=2))
        return 0

    target = next((s for s in sources if s["source"] == args.source), None)
    if not target:
        print(json.dumps({"error": f"source not found: {args.source}"}, ensure_ascii=False))
        return 1

    txt, _, _ = read_text_safe(Path(target["abs_path"]))
    all_lines = txt.splitlines()
    start = max(0, args.start)
    end = min(len(all_lines), start + args.limit)
    numbered = [f"{i + 1:4d}: {all_lines[i]}" for i in range(start, end)]
    print(json.dumps({
        "source": args.source,
        "total_lines": len(all_lines),
        "start_line": start + 1 if all_lines else 0,
        "end_line": end,
        "content": "\n".join(numbered),
    }, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 子命令：build
# ---------------------------------------------------------------------------

def _load_extra_fields(spec: Optional[str]) -> Dict[str, Any]:
    if not spec:
        return {}
    p = Path(spec)
    if p.exists() and p.is_file():
        data = json.loads(read_text_safe(p)[0])
        return data if isinstance(data, dict) else {}
    data = json.loads(spec)
    return data if isinstance(data, dict) else {}


def _render_build_report(payload: Dict[str, Any]) -> str:
    comp = payload["compilation"]
    an = payload["analysis_summary"]
    diags = payload["diagnostics"]
    fixes = payload["actionable_fixes"]
    diffs = payload["file_diffs"]
    repro = payload["reproducibility"]

    md = [
        f"# LaTeX 构建与核验报告 (`{payload['case_id']}`)",
        "",
        f"- **运行模式**：`{payload['mode']}` | **状态**：`{payload['status']}`（内部状态：`{payload['internal_status']}`）",
        f"- **主文件**：`{an.get('main_tex') or '无'}` | **文档类**：`{an.get('documentclass') or '无'}`",
        f"- **静态检查**：错误 `{an.get('static_error_count', 0)}` / 警告 `{an.get('static_warning_count', 0)}`",
        f"- **真实编译**：executed=`{comp.get('executed')}`, success=`{comp.get('success')}`, converged=`{comp.get('converged')}`"
        + (f", degraded=`{comp.get('degraded_reason')}`" if comp.get("degraded_reason") else ""),
        f"- **可编辑源码导出**：`{payload['deliverables'].get('editable_project_dir', '')}`",
    ]
    if comp.get("pdf_path"):
        md.append(f"- **编译 PDF**：`{comp['pdf_path']}`（预览图：`{', '.join(comp.get('preview_images') or []) or '未渲染'}`）")
    md.append("")

    if payload.get("summary"):
        md.extend(["## 摘要与结论", "", payload["summary"], ""])

    md.extend([
        "## 可重复构建清单 (Reproducibility)",
        "",
        f"- 推荐/使用引擎：`{repro.get('engine') or an.get('recommended_engine')}`（版本：`{repro.get('engine_version') or '未安装'}`）",
        f"- 参考文献工具：`{repro.get('bib_tool') or an.get('recommended_bib_tool')}`（版本：`{repro.get('bib_tool_version') or '未执行'}`）",
        f"- 宏包依赖：`{', '.join(repro.get('packages') or []) or '无'}`",
        "- 编译命令序列：",
    ])
    for cmd in repro.get("commands") or ["(未执行真实编译，请安装 TeX 发行版后按推荐引擎运行)"]:
        md.append(f"  - `{cmd}`")
    md.append("")

    if fixes:
        md.extend(["## 诊断与可执行修复清单 (`actionable_fixes`)", ""])
        md.append("| 优先级 | 编号 | 根因分类 | 位置 | 问题描述 | 修复建议 |")
        md.append("|-|-|-|-|-|-|")
        for f in fixes:
            md.append(
                f"| {f['priority']} | {f['id']} | `{f['category']}` | `{f['location']}` | "
                f"{f['issue'].replace('|', '/')} | {f['action'].replace('|', '/')} |"
            )
        md.append("")
    elif not diags:
        md.extend(["## 诊断结果", "", "未检出阻断错误或告警。", ""])

    if diffs:
        md.extend(["## 源码变更记录 (File Diffs)", ""])
        for ch in diffs:
            md.append(f"### `{ch['file']}` ({ch['action']}, +{ch['added_lines']}/-{ch['removed_lines']})")
            if ch.get("diff_preview"):
                md.extend(["", "```diff", ch["diff_preview"], "```", ""])

    if payload.get("uncertainties"):
        md.extend(["## 不确定性与需人工确认项", ""])
        for u in payload["uncertainties"]:
            md.append(f"- {u}")
        md.append("")

    return "\n".join(md) + "\n"


def cmd_build(args: argparse.Namespace) -> int:
    work_dir = Path(args.work_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    brief_path = work_dir / "case_brief.json"
    if not brief_path.exists():
        print(json.dumps({"error": "case_brief.json not found; run prep first"}, ensure_ascii=False))
        return 1

    brief = json.loads(read_text_safe(brief_path)[0])
    case_id = brief.get("case_id", "unknown-case")
    contract = brief.get("output_contract", {})
    orig_dir = work_dir / "orig_project"
    proj_dir = work_dir / "project"
    proj_dir.mkdir(parents=True, exist_ok=True)

    # 重新探测工具链（支持测试时动态环境变更）
    toolchain = probe_toolchain()

    # 加载 draft（可选）
    draft: Dict[str, Any] = {}
    if args.draft:
        dp = Path(args.draft)
        if dp.exists():
            dtxt, _, derr = read_text_safe(dp)
            if not derr:
                try:
                    loaded = json.loads(dtxt)
                    if isinstance(loaded, dict):
                        draft = loaded
                except json.JSONDecodeError as exc:
                    draft = {"_draft_parse_error": str(exc)}

    # 应用 draft.edited_files 到 /app/work/project/
    edited_files = draft.get("edited_files")
    if isinstance(edited_files, dict):
        for rel_k, content in edited_files.items():
            if isinstance(content, str):
                clean_rel = Path(rel_k.lstrip("/\\"))
                if ".." in clean_rel.parts:
                    continue
                atomic_write_text(proj_dir / clean_rel, content)

    # 检测空输入或损坏 case.json 异常降级
    empty_or_corrupt = False
    refusal_reasons: List[str] = []
    if brief.get("case_json_error"):
        empty_or_corrupt = True
        refusal_reasons.append(f"case.json 解析失败：{brief['case_json_error']}")
    if not brief.get("case_json_found") and not brief.get("task_md_found") and brief.get("input_material_count", 0) == 0 and not edited_files:
        empty_or_corrupt = True
        refusal_reasons.append("输入目录为空，缺少 case.json、task.md 与任何可处理的工程材料。")

    main_tex_hint = draft.get("main_tex") or brief.get("latex_analysis", {}).get("main_tex")
    analysis = analyze_latex_project(proj_dir, main_tex_hint=main_tex_hint, toolchain=toolchain)
    main_tex_rel = analysis.get("main_tex") or ""

    if not empty_or_corrupt and not main_tex_rel and brief.get("input_material_count", 0) == 0:
        empty_or_corrupt = True
        refusal_reasons.append("未找到任何 LaTeX 源码或任务材料，无法构建产物。")

    # 编译或外部日志解析
    compile_info: Dict[str, Any] = {
        "requested": bool(args.compile),
        "executed": False,
        "success": False,
        "converged": False,
        "degraded_reason": "",
        "engine_selected": "",
        "engine_version": "",
        "bib_tool_selected": "",
        "bib_tool_version": "",
        "passes": [],
        "repro_commands": [],
        "log_path": "",
        "log_summary": {},
        "pdf_path": "",
        "pdf_info": {},
        "preview_images": [],
    }
    log_diagnostics: List[Dict[str, Any]] = []

    if not empty_or_corrupt and args.compile and main_tex_rel:
        compile_info = run_compile_loop(
            project_dir=proj_dir,
            work_dir=work_dir,
            out_dir=out_dir,
            main_tex_rel=main_tex_rel,
            analysis=analysis,
            toolchain=toolchain,
            engine_choice=args.engine,
            max_passes=args.max_passes,
        )
        log_diagnostics = compile_info.get("log_summary", {}).get("diagnostics", [])

    # 额外指定或 draft 指定的 .log 文件解析（用于静态日志诊断/无 TeX 降级验证）
    extra_log_path_str = args.log_file or draft.get("compile_log_path") or ""
    if extra_log_path_str:
        lp = Path(extra_log_path_str)
        if not lp.is_absolute():
            for base in (proj_dir, work_dir, Path.cwd()):
                cand = base / extra_log_path_str
                if cand.exists():
                    lp = cand
                    break
        if lp.exists() and lp.is_file():
            ltxt, _, lerr = read_text_safe(lp)
            if not lerr:
                parsed_ext = parse_latex_log(ltxt, default_file=main_tex_rel or "main.tex")
                compile_info["log_summary"] = parsed_ext
                compile_info["log_path"] = lp.name
                log_diagnostics = parsed_ext["diagnostics"]
    elif not compile_info["executed"] and analysis.get("existing_log_diagnostics"):
        log_diagnostics = analysis["existing_log_diagnostics"]

    # 合并静态检查 + 日志诊断
    all_diagnostics = _dedup_diagnostics(analysis["static_diagnostics"] + log_diagnostics)
    blocking_errors = [d for d in all_diagnostics if d["severity"] == "error"]
    # 在日志中出现的未解析引用/文献若在 final 模式下同样提示阻断风险
    log_unresolved = [d for d in log_diagnostics if d["category"] in ("undefined_ref", "undefined_citation")]

    # 检查草稿中的修改记录证据质量
    change_records = draft.get("change_records") if isinstance(draft.get("change_records"), list) else []
    change_records = [c for c in change_records if not (isinstance(c, dict) and c.get("category") == "example_replace_me")]

    # 生成源码 Diff
    file_diffs = compute_project_diffs(orig_dir, proj_dir)

    # 导出可继续编辑的工程源码至 /app/output/latex_project
    export_proj_dir = out_dir / "latex_project"
    if export_proj_dir.exists():
        shutil.rmtree(export_proj_dir)
    if proj_dir.exists() and any(proj_dir.iterdir()):
        shutil.copytree(proj_dir, export_proj_dir)
    else:
        export_proj_dir.mkdir(parents=True, exist_ok=True)

    # 若存在主文件，也在 /app/output/ 根下放一份主文件副本供快速检视
    main_tex_out_copy = ""
    if main_tex_rel and (proj_dir / main_tex_rel).exists():
        dst_main = out_dir / Path(main_tex_rel).name
        shutil.copy2(proj_dir / main_tex_rel, dst_main)
        main_tex_out_copy = dst_main.name

    # 不确定性与限制汇总
    uncertainties: List[str] = []
    if isinstance(draft.get("uncertainties"), list):
        uncertainties.extend(str(x) for x in draft["uncertainties"] if str(x).strip())
    if refusal_reasons:
        uncertainties.extend(refusal_reasons)
    if compile_info.get("degraded_reason"):
        uncertainties.append(f"编译降级原因：{compile_info['degraded_reason']}（未伪造编译成功，需在含对应 TeX 工具链环境执行验证）。")
    if args.compile and compile_info["executed"] and not compile_info["converged"]:
        uncertainties.append("多遍编译尚未完全收敛，请根据 actionable_fixes 修复后重跑。")
    if log_unresolved:
        uncertainties.append(f"编译日志仍存在 {len(log_unresolved)} 处未解析引用/文献。")

    # 决定内部状态
    if empty_or_corrupt:
        internal_status = "refused"
    elif args.mode == "draft":
        internal_status = "partial"
    else:
        # final 模式严格门禁
        if blocking_errors:
            internal_status = "partial"
        elif args.compile:
            if not compile_info["executed"]:
                # 严禁在要求编译但无 TeX 工具链时伪造 completed
                internal_status = "partial"
            elif not compile_info["success"] or not compile_info["converged"] or log_unresolved:
                internal_status = "partial"
            else:
                internal_status = "completed"
        else:
            # 未传 --compile：若无阻断错误且无外部日志报错/未解析引用 -> completed
            if log_unresolved:
                internal_status = "partial"
            elif not main_tex_rel:
                internal_status = "partial"
            else:
                internal_status = "completed"

    mapped_status = map_status_to_contract(internal_status, contract.get("status_enum") or [])
    actionable_fixes = build_actionable_fixes(all_diagnostics)

    # 组装复现清单
    repro_manifest = {
        "generated_at": utc_now_iso(),
        "case_id": case_id,
        "main_tex": main_tex_rel,
        "documentclass": analysis.get("documentclass", {}),
        "engine": compile_info.get("engine_selected") or analysis.get("recommended_engine", ""),
        "engine_version": compile_info.get("engine_version") or toolchain.get("tools", {}).get(analysis.get("recommended_engine", ""), {}).get("version", ""),
        "bib_tool": compile_info.get("bib_tool_selected") or analysis.get("recommended_bib_tool", ""),
        "bib_tool_version": compile_info.get("bib_tool_version", ""),
        "packages": sorted({p["name"] for p in analysis.get("packages", [])}),
        "commands": compile_info.get("repro_commands") or (
            [f"{analysis['recommended_engine']} -interaction=nonstopmode -file-line-error {Path(main_tex_rel).name}"]
            if main_tex_rel else []
        ),
        "passes_executed": len(compile_info.get("passes", [])),
        "converged": compile_info.get("converged", False),
        "pdf_path": compile_info.get("pdf_path", ""),
        "preview_images": compile_info.get("preview_images", []),
    }
    atomic_write_json(out_dir / "repro_manifest.json", repro_manifest)

    main_tex_content = ""
    if main_tex_rel and (proj_dir / main_tex_rel).exists():
        main_tex_content = read_text_safe(proj_dir / main_tex_rel)[0]

    default_summary = draft.get("summary") or (
        f"模式={args.mode}，状态={mapped_status}；静态错误={len([d for d in analysis['static_diagnostics'] if d['severity']=='error'])}，"
        f"日志错误={len([d for d in log_diagnostics if d['severity']=='error'])}，"
        f"源码改动文件数={len(file_diffs)}。"
    )

    result_obj: Dict[str, Any] = {
        "case_id": case_id,
        "mode": args.mode,
        "status": mapped_status,
        "internal_status": internal_status,
        "generated_at": utc_now_iso(),
        "summary": default_summary,
        "deliverables": {
            "editable_project_dir": "latex_project",
            "main_tex": main_tex_rel,
            "main_tex_copy": main_tex_out_copy,
            "build_report": "build_report.md",
            "repro_manifest": "repro_manifest.json",
            "pdf": compile_info.get("pdf_path", ""),
            "previews": compile_info.get("preview_images", []),
        },
        "analysis_summary": {
            "main_tex": main_tex_rel,
            "documentclass": analysis.get("documentclass", {}).get("name", ""),
            "recommended_engine": analysis.get("recommended_engine", ""),
            "recommended_bib_tool": analysis.get("recommended_bib_tool", ""),
            "static_error_count": sum(1 for d in analysis["static_diagnostics"] if d["severity"] == "error"),
            "static_warning_count": sum(1 for d in analysis["static_diagnostics"] if d["severity"] == "warning"),
            "cross_references": {
                "label_count": analysis["cross_references"]["label_count"],
                "ref_count": analysis["cross_references"]["ref_count"],
                "undefined_refs": analysis["cross_references"]["undefined_refs"],
                "duplicate_labels": analysis["cross_references"]["duplicate_labels"],
            },
            "bibliography": {
                "bib_entry_count": analysis["bibliography"]["bib_entry_count"],
                "cite_count": analysis["bibliography"]["cite_count"],
                "undefined_citations": analysis["bibliography"]["undefined_citations"],
                "orphan_bib_keys": analysis["bibliography"]["orphan_bib_keys"],
            },
            "template_required": analysis.get("template_required", {}),
        },
        "compilation": compile_info,
        "diagnostics": all_diagnostics,
        "blocking_issues": blocking_errors,
        "actionable_fixes": actionable_fixes,
        "change_records": change_records,
        "file_diffs": file_diffs,
        "sources": draft.get("source_anchors") if isinstance(draft.get("source_anchors"), list) else [],
        "uncertainties": uncertainties,
        "manual_checks": draft.get("manual_checks") if isinstance(draft.get("manual_checks"), list) else [],
        "reproducibility": repro_manifest,
    }

    # 合并 draft.extra_fields 与 CLI --extra-fields
    extra_map: Dict[str, Any] = {}
    if isinstance(draft.get("extra_fields"), dict):
        extra_map.update(draft["extra_fields"])
    if args.extra_fields:
        extra_map.update(_load_extra_fields(args.extra_fields))
    for k, v in extra_map.items():
        if k not in ("status", "internal_status") or args.mode == "draft":
            result_obj[k] = v

    # 动态映射 output_contract 全部必填字段，确保零缺失
    alias_values: Dict[str, Any] = {
        "case_id": case_id,
        "id": case_id,
        "status": mapped_status,
        "summary": default_summary,
        "abstract": default_summary,
        "main_tex": main_tex_rel,
        "main_tex_path": main_tex_out_copy or main_tex_rel,
        "edited_tex": main_tex_content,
        "latex_source": main_tex_content,
        "tex_source": main_tex_content,
        "output_tex": main_tex_content,
        "deliverables": result_obj["deliverables"],
        "artifacts": result_obj["deliverables"],
        "compilation": compile_info,
        "compile_status": compile_info,
        "build_log": compile_info.get("log_path", ""),
        "diagnostics": all_diagnostics,
        "errors": blocking_errors,
        "warnings": [d for d in all_diagnostics if d["severity"] == "warning"],
        "fixes": actionable_fixes,
        "actionable_fixes": actionable_fixes,
        "changes": change_records or file_diffs,
        "change_log": change_records or file_diffs,
        "change_records": change_records,
        "diffs": file_diffs,
        "sources": result_obj["sources"],
        "evidence": result_obj["sources"],
        "uncertainties": uncertainties,
        "limitations": uncertainties,
        "reproducibility": repro_manifest,
        "repro_commands": repro_manifest["commands"],
    }
    field_specs = contract.get("field_specs") or {}
    for req_field in contract.get("required_fields") or []:
        if req_field not in result_obj:
            if req_field in alias_values:
                result_obj[req_field] = alias_values[req_field]
            else:
                spec = field_specs.get(req_field, {})
                ftype = spec.get("type", "string") if isinstance(spec, dict) else "string"
                if ftype == "array":
                    result_obj[req_field] = []
                elif ftype == "object":
                    result_obj[req_field] = {}
                elif ftype == "boolean":
                    result_obj[req_field] = (internal_status == "completed")
                elif ftype in ("integer", "number"):
                    result_obj[req_field] = 0
                else:
                    result_obj[req_field] = ""

    # 写入人类可读 build_report.md 与原子 result.json
    report_md = _render_build_report(result_obj)
    atomic_write_text(out_dir / "build_report.md", report_md)
    atomic_write_json(out_dir / "result.json", result_obj)

    # 紧凑终端输出（方便 Agent 迅速读取下一步动作）
    print(json.dumps({
        "case_id": case_id,
        "mode": args.mode,
        "status": mapped_status,
        "internal_status": internal_status,
        "blocking_error_count": len(blocking_errors),
        "warning_count": sum(1 for d in all_diagnostics if d["severity"] == "warning"),
        "compiled": compile_info["executed"],
        "compile_success": compile_info["success"],
        "converged": compile_info["converged"],
        "degraded_reason": compile_info["degraded_reason"],
        "result_json": str(out_dir / "result.json"),
        "build_report": str(out_dir / "build_report.md"),
        "actionable_fixes": actionable_fixes[:10],
    }, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LaTeX Authoring & Compilation Studio")
    sub = p.add_subparsers(dest="command", required=True)

    sp_prep = sub.add_parser("prep", help="扫描 LaTeX 工程、工具链与动态合同，生成体检简报与草稿模板")
    sp_prep.add_argument("--input-dir", required=True, help="输入目录（通常为 /input）")
    sp_prep.add_argument("--work-dir", required=True, help="工作目录（通常为 /app/work）")
    sp_prep.set_defaults(func=cmd_prep)

    sp_read = sub.add_parser("read", help="分页阅读或正则检索工作区源文件")
    sp_read.add_argument("--work-dir", required=True, help="工作目录")
    sp_read.add_argument("--source", default="", help="相对路径，留空列出全部可索引文件")
    sp_read.add_argument("--search", default="", help="按正则全工程检索")
    sp_read.add_argument("--start", type=int, default=0, help="起始行偏移（0-based）")
    sp_read.add_argument("--limit", type=int, default=60, help="返回行数或命中上限")
    sp_read.set_defaults(func=cmd_read)

    sp_build = sub.add_parser("build", help="静态核验、多遍编译收敛、全量日志诊断与原子落盘")
    sp_build.add_argument("--work-dir", required=True, help="工作目录")
    sp_build.add_argument("--out-dir", required=True, help="输出目录（通常为 /app/output）")
    sp_build.add_argument("--draft", default="", help="草稿 JSON 路径")
    sp_build.add_argument("--extra-fields", default="", help="额外合同字段 JSON 字符串或文件路径")
    sp_build.add_argument("--mode", choices=["draft", "final"], default="draft", help="构建模式")
    sp_build.add_argument("--compile", action="store_true", help="调用可用 TeX 引擎执行多遍编译收敛")
    sp_build.add_argument("--engine", choices=["auto", "pdflatex", "xelatex", "lualatex"], default="auto", help="编译引擎")
    sp_build.add_argument("--max-passes", type=int, default=4, help="最大编译轮次")
    sp_build.add_argument("--log-file", default="", help="可选外部 .log 文件路径，用于全量诊断解析")
    sp_build.set_defaults(func=cmd_build)

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
