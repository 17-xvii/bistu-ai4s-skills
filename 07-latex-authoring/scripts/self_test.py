#!/usr/bin/env python3
"""Comprehensive local self-test suite for latex-authoring (Writing 13).

Uses tempfile.TemporaryDirectory exclusively so no scratch artifacts remain in
the submission directory. Covers:
1. Positive E2E minimal example (prep -> read -> draft -> final).
2. Multi-pass convergence with isolated mocked TeX/BibTeX/pdfinfo/pdftoppm toolchain.
3. Negative A: Cascading multi-error .log parsing (never stops at first error).
4. Negative B: Static checks (env mismatch, table column mismatch + multicolumn, duplicate label, undefined ref/cite, orphan bib, missing input).
5. Negative C: Template required items, hyperref order, missing graphicx/asset, CJK without xeCJK/ctex.
6. Negative D: Forced --compile with empty TeX PATH -> honest partial + tex_toolchain_unavailable.
7. Graceful refusal on empty dir & corrupt case.json.
8. Dynamic JSON Schema output_contract + custom enum + --extra-fields mapping.
9. Submission package compliance & hygiene checks.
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
from typing import Any, Dict, List, Optional, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
MINIMAL_EX = SKILL_ROOT / "examples" / "minimal_example"


def run_studio(args: List[str], env_override: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, Any], str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if env_override is not None:
        env.update(env_override)
    proc = subprocess.run(
        [sys.executable, "-B", str(STUDIO_PY)] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    parsed: Dict[str, Any] = {}
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            parsed = {"raw_stdout": proc.stdout}
    return proc.returncode, parsed, proc.stdout, proc.stderr


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _write_fake_tool(bin_dir: Path, name: str, py_code: str) -> None:
    """Create a cross-platform fake CLI executable (.cmd on Windows, chmod +x on POSIX)."""
    script_path = bin_dir / f"_tool_{name}.py"
    script_path.write_text(py_code, encoding="utf-8")
    if os.name == "nt":
        cmd_path = bin_dir / f"{name}.cmd"
        cmd_path.write_text(f'@echo off\r\n"{sys.executable}" -B "{script_path}" %*\r\n', encoding="utf-8")
    else:
        sh_path = bin_dir / name
        sh_path.write_text(f'#!/usr/bin/env sh\nexec "{sys.executable}" -B "{script_path}" "$@"\n', encoding="utf-8")
        sh_path.chmod(0o755)


def test_1_positive_minimal_example() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        work = tmp_p / "work"
        out = tmp_p / "out"

        rc, prep_out, _, err = run_studio(["prep", "--input-dir", str(MINIMAL_EX / "input"), "--work-dir", str(work)])
        assert_true(rc == 0 and prep_out.get("status") == "prepared", f"prep failed: {prep_out} {err}")
        assert_true(prep_out["static_errors"] >= 4, f"expected intentional defects in minimal example: {prep_out}")
        assert_true((work / "ingest_brief.md").is_file(), "ingest_brief.md missing")
        assert_true((work / "draft.template.json").is_file(), "draft.template.json missing")

        # Read subcommand test
        rc_r, read_out, _, err_r = run_studio(["read", "--work-dir", str(work), "--search", "eq:loss"])
        assert_true(rc_r == 0 and read_out.get("hit_count", 0) >= 1, f"read search failed: {read_out} {err_r}")

        # Build draft
        rc_d, d_out, _, err_d = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(MINIMAL_EX / "draft.example.json"), "--mode", "draft",
        ])
        assert_true(rc_d == 0 and d_out.get("status") == "partial", f"draft build failed: {d_out} {err_d}")

        # Build final
        rc_f, f_out, _, err_f = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(MINIMAL_EX / "draft.example.json"), "--mode", "final",
        ])
        assert_true(rc_f == 0 and f_out.get("status") == "completed", f"final build failed: {f_out} {err_f}")
        assert_true(f_out["blocking_error_count"] == 0, f"expected 0 errors after fix: {f_out}")

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true((out / "latex_project" / "main.tex").is_file(), "editable latex_project/main.tex missing")
        assert_true((out / "main.tex").is_file(), "root main.tex copy missing")
        assert_true((out / "build_report.md").is_file(), "build_report.md missing")
        assert_true((out / "repro_manifest.json").is_file(), "repro_manifest.json missing")
        assert_true(len(res["file_diffs"]) >= 1 and res["file_diffs"][0]["action"] == "modified", "file_diffs missing")
        for req in ("case_id", "status", "summary", "main_tex_path", "deliverables", "diagnostics", "change_records", "reproducibility", "uncertainties"):
            assert_true(req in res and res[req] is not None, f"missing contract field {req}")

        return {"static_errors_before_fix": prep_out["static_errors"], "final_status": res["status"]}


def test_2_multipass_convergence_and_previews() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        bin_dir = tmp_p / "mock_bin"
        bin_dir.mkdir()
        state_file = tmp_p / "pass_state.json"
        state_file.write_text(json.dumps({"tex_calls": 0, "bib_ran": False}), encoding="utf-8")

        fake_pdflatex = f"""
import json, sys
from pathlib import Path
st_p = Path(r"{state_file}")
st = json.loads(st_p.read_text(encoding="utf-8"))
if "--version" in sys.argv:
    print("pdfTeX 3.141592653-2.6-1.40.26 (Mock TeX Live)")
    sys.exit(0)
st["tex_calls"] += 1
st_p.write_text(json.dumps(st), encoding="utf-8")
tex_name = [a for a in sys.argv[1:] if a.endswith(".tex")][-1]
stem = Path(tex_name).stem
cwd = Path.cwd()
if st["tex_calls"] == 1:
    (cwd / f"{{stem}}.aux").write_text("\\\\citation{{smith2024spectral}}\\n\\\\bibdata{{refs}}\\n", encoding="utf-8")
    (cwd / f"{{stem}}.log").write_text(
        "LaTeX Warning: Citation `smith2024spectral' on page 1 undefined on input line 13.\\n"
        "LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.\\n",
        encoding="utf-8",
    )
elif st["tex_calls"] == 2:
    (cwd / f"{{stem}}.aux").write_text("\\\\bibcite{{smith2024spectral}}{{1}}\\n\\\\newlabel{{sec:method}}{{1}}\\n", encoding="utf-8")
    (cwd / f"{{stem}}.log").write_text(
        "LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.\\n",
        encoding="utf-8",
    )
else:
    (cwd / f"{{stem}}.aux").write_text("\\\\bibcite{{smith2024spectral}}{{1}}\\n\\\\newlabel{{sec:method}}{{1}}\\n", encoding="utf-8")
    (cwd / f"{{stem}}.log").write_text("Output written on main.pdf (2 pages, 12345 bytes).\\n", encoding="utf-8")
(cwd / f"{{stem}}.pdf").write_bytes(b"%PDF-1.4\\n%mock pdf\\n")
sys.exit(0)
"""
        fake_bibtex = f"""
import json, sys
from pathlib import Path
st_p = Path(r"{state_file}")
if "--version" in sys.argv:
    print("BibTeX 0.99d (Mock TeX Live)")
    sys.exit(0)
st = json.loads(st_p.read_text(encoding="utf-8"))
st["bib_ran"] = True
st_p.write_text(json.dumps(st), encoding="utf-8")
stem = sys.argv[-1]
(Path.cwd() / f"{{stem}}.bbl").write_text("\\\\begin{{thebibliography}}{{1}}\\n\\\\bibitem{{smith2024spectral}} Smith 2024.\\n\\\\end{{thebibliography}}\\n", encoding="utf-8")
sys.exit(0)
"""
        fake_pdfinfo = """
import sys
if "--version" in sys.argv:
    print("pdfinfo version 24.02.0")
    sys.exit(0)
print("Pages:          2")
print("Page size:      612 x 792 pts (letter)")
print("Producer:       Mock pdfTeX")
sys.exit(0)
"""
        fake_pdftoppm = """
import sys
from pathlib import Path
if "--version" in sys.argv:
    print("pdftoppm version 24.02.0")
    sys.exit(0)
prefix = Path(sys.argv[-1])
prefix.parent.mkdir(parents=True, exist_ok=True)
(prefix.parent / f"{prefix.name}-1.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\nMOCKPNG")
(prefix.parent / f"{prefix.name}-2.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\nMOCKPNG")
sys.exit(0)
"""
        _write_fake_tool(bin_dir, "pdflatex", fake_pdflatex)
        _write_fake_tool(bin_dir, "bibtex", fake_bibtex)
        _write_fake_tool(bin_dir, "pdfinfo", fake_pdfinfo)
        _write_fake_tool(bin_dir, "pdftoppm", fake_pdftoppm)

        work = tmp_p / "work"
        out = tmp_p / "out"
        env_ov = {"PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")}

        rc, _, _, err = run_studio(["prep", "--input-dir", str(MINIMAL_EX / "input"), "--work-dir", str(work)], env_override=env_ov)
        assert_true(rc == 0, f"prep failed: {err}")

        rc_b, b_out, _, err_b = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(MINIMAL_EX / "draft.example.json"), "--mode", "final", "--compile",
        ], env_override=env_ov)
        assert_true(rc_b == 0 and b_out.get("status") == "completed", f"mock compile failed: {b_out} {err_b}")
        assert_true(b_out["converged"] is True and b_out["compile_success"] is True, f"not converged: {b_out}")

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        steps = [p["step"] for p in res["compilation"]["passes"]]
        assert_true("pass_1_tex" in steps and "pass_bib_bibtex" in steps and "pass_2_tex" in steps and "pass_3_tex" in steps, f"unexpected passes: {steps}")
        assert_true(len(res["compilation"]["preview_images"]) == 2, f"expected 2 preview PNGs: {res['compilation']['preview_images']}")
        assert_true((out / "main.pdf").is_file(), "main.pdf missing")

        return {"passes": steps, "previews": res["compilation"]["preview_images"]}


def test_3_negative_a_cascading_log_parser() -> Dict[str, Any]:
    cascading_log = """This is pdfTeX, Version 3.141592653
(./main.tex (./sections/intro.tex
./sections/intro.tex:12: LaTeX Error: File `nonexistent_pkg.sty' not found.
./sections/intro.tex:25: Undefined control sequence.
l.25 \\unknownMacro
./sections/intro.tex:31: Missing $ inserted.
l.31 alpha_beta
./sections/intro.tex:44: Extra alignment tab has been changed to \\cr.
l.44 A & B & C & D \\\\
./sections/intro.tex:52: LaTeX Error: \\begin{equation} on input line 50 ended by \\end{align}.
)
LaTeX Warning: Reference `fig:missing' on page 2 undefined on input line 60.
Overfull \\hbox (18.5pt too wide) in paragraph at lines 70--72
"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        work = tmp_p / "work"
        out = tmp_p / "out"
        log_p = tmp_p / "cascade.log"
        log_p.write_text(cascading_log, encoding="utf-8")

        rc, _, _, _ = run_studio(["prep", "--input-dir", str(MINIMAL_EX / "input"), "--work-dir", str(work)])
        assert_true(rc == 0, "prep failed")

        rc_f, f_out, _, _ = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(MINIMAL_EX / "draft.example.json"),
            "--log-file", str(log_p), "--mode", "final",
        ])
        assert_true(rc_f == 0 and f_out.get("status") == "partial", f"cascading errors must block completed -> partial: {f_out}")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        cats = {d["category"] for d in res["diagnostics"]}
        expected = {
            "missing_package_or_cls",
            "undefined_control_sequence",
            "math_mode_error",
            "table_column_mismatch",
            "env_mismatch",
            "undefined_ref",
            "overfull_hbox",
        }
        missing = expected - cats
        assert_true(not missing, f"missed cascading log categories: {missing}; got {sorted(cats)}")
        return {"detected_log_categories": sorted(cats)}


def test_4_negative_b_static_checks_and_multicolumn() -> Dict[str, Any]:
    bad_tex = r"""\documentclass{article}
\usepackage{amsmath}
\usepackage{booktabs}
\title{Static Audit}
\author{Tester}
\begin{document}
\maketitle
\begin{abstract}Testing static checks.\end{abstract}
\input{sections/missing_child}
\section{One}\label{sec:dup}
\section{Two}\label{sec:dup}
See \ref{sec:nope} and \cite{ghost_ref}.
\begin{equation}
x = y + 1
\end{align}
\begin{table}[h]
\begin{tabular}{lccc}
\toprule
\multicolumn{2}{c}{Group A} & \multicolumn{2}{c}{Group B} \\
\midrule
A & B & C & D & E \\
\bottomrule
\end{tabular}
\end{table}
\bibliography{refs}
\end{document}
"""
    bib = "@article{real_unused, author={Doe, J.}, title={Unused}, year={2024}}\n"
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        inp = tmp_p / "in"
        work = tmp_p / "work"
        out = tmp_p / "out"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({"case_id": "static-neg-b"}), encoding="utf-8")
        (inp / "main.tex").write_text(bad_tex, encoding="utf-8")
        (inp / "refs.bib").write_text(bib, encoding="utf-8")

        rc, prep_out, _, _ = run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])
        assert_true(rc == 0, f"prep failed: {prep_out}")
        rc_f, f_out, _, _ = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--mode", "final"])
        assert_true(rc_f == 0 and f_out.get("status") == "partial", "static defects must block completed")

        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        diags = res["diagnostics"]
        cats = {d["category"] for d in diags}
        for exp in ("env_mismatch", "table_column_mismatch", "duplicate_label", "undefined_ref", "undefined_citation", "orphan_bib_entry", "missing_asset"):
            assert_true(exp in cats, f"missing static category {exp} in {cats}")

        # Verify valid \multicolumn header row (line 19) was NOT falsely flagged as table_column_mismatch
        tbl_lines = [d["line"] for d in diags if d["category"] == "table_column_mismatch"]
        assert_true(19 not in tbl_lines and 21 in tbl_lines, f"multicolumn false positive or 5-col row missed: {tbl_lines}")
        return {"static_categories": sorted(cats), "table_error_lines": tbl_lines}


def test_5_negative_c_template_order_assets_cjk() -> Dict[str, Any]:
    tex_c = r"""\documentclass{article}
\usepackage{hyperref}
\usepackage{amsmath}
\usepackage{cleveref}
\begin{document}
这是一段中文测试内容。
\includegraphics{figs/nonexistent_plot.png}
\end{document}
"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        inp = tmp_p / "in"
        work = tmp_p / "work"
        out = tmp_p / "out"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({"case_id": "neg-c-test"}), encoding="utf-8")
        (inp / "main.tex").write_text(tex_c, encoding="utf-8")

        rc, _, _, _ = run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])
        assert_true(rc == 0, "prep failed")
        rc_f, _, _, _ = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--mode", "final"])
        assert_true(rc_f == 0, "build failed")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        cats = {d["category"] for d in res["diagnostics"]}
        for exp in ("missing_template_required", "package_order_warning", "missing_package", "missing_asset", "engine_mismatch"):
            assert_true(exp in cats, f"missing category {exp} in {cats}")
        return {"detected": sorted(cats)}


def test_6_negative_d_empty_path_honest_compile_degradation() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        empty_bin = tmp_p / "empty_bin"
        empty_bin.mkdir()
        work = tmp_p / "work"
        out = tmp_p / "out"
        env_no_tex = {"PATH": str(empty_bin)}

        rc, _, _, _ = run_studio(["prep", "--input-dir", str(MINIMAL_EX / "input"), "--work-dir", str(work)], env_override=env_no_tex)
        assert_true(rc == 0, "prep failed without TeX")
        rc_b, b_out, _, _ = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(MINIMAL_EX / "draft.example.json"), "--mode", "final", "--compile",
        ], env_override=env_no_tex)
        assert_true(rc_b == 0, "build must exit 0 cleanly with honest partial degradation")
        assert_true(b_out["status"] == "partial", f"must NOT fake completed without TeX: {b_out}")
        assert_true(b_out["degraded_reason"] == "tex_toolchain_unavailable", f"unexpected degraded_reason: {b_out}")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        assert_true(res["compilation"]["executed"] is False, "compilation.executed must be False")
        return {"status": res["status"], "degraded_reason": b_out["degraded_reason"]}


def test_7_empty_and_corrupt_refusal() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)

        # Empty input
        in1, w1, o1 = tmp_p / "in1", tmp_p / "w1", tmp_p / "o1"
        in1.mkdir()
        assert_true(run_studio(["prep", "--input-dir", str(in1), "--work-dir", str(w1)])[0] == 0, "empty prep failed")
        rc1, out1, _, _ = run_studio(["build", "--work-dir", str(w1), "--out-dir", str(o1), "--mode", "final"])
        assert_true(rc1 == 0 and out1["status"] == "refused", f"empty input should be refused: {out1}")

        # Corrupt case.json
        in2, w2, o2 = tmp_p / "in2", tmp_p / "w2", tmp_p / "o2"
        in2.mkdir()
        (in2 / "case.json").write_text("{broken json", encoding="utf-8")
        assert_true(run_studio(["prep", "--input-dir", str(in2), "--work-dir", str(w2)])[0] == 0, "corrupt prep failed")
        rc2, out2, _, _ = run_studio(["build", "--work-dir", str(w2), "--out-dir", str(o2), "--mode", "final"])
        assert_true(rc2 == 0 and out2["status"] == "refused", f"corrupt case.json should be refused: {out2}")
        return {"empty_status": out1["status"], "corrupt_status": out2["status"]}


def test_8_dynamic_schema_and_extra_fields() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        inp, work, out = tmp_p / "in", tmp_p / "work", tmp_p / "out"
        inp.mkdir()
        shutil.copy2(MINIMAL_EX / "input" / "main.tex", inp / "main.tex")
        shutil.copy2(MINIMAL_EX / "input" / "refs.bib", inp / "refs.bib")
        shutil.copy2(MINIMAL_EX / "input" / "task.md", inp / "task.md")
        schema_case = {
            "case_id": "dyn-latex-schema-01",
            "output_contract": {
                "type": "object",
                "required": [
                    "case_id", "status", "edited_tex", "diagnostics",
                    "reproducibility", "custom_reviewer_note",
                ],
                "properties": {
                    "status": {"type": "string", "enum": ["ok", "partial_result", "aborted"]},
                    "custom_reviewer_note": {"type": "string"},
                },
            },
        }
        (inp / "case.json").write_text(json.dumps(schema_case), encoding="utf-8")
        extra_p = tmp_p / "extra.json"
        extra_p.write_text(json.dumps({"custom_reviewer_note": "Verified via extra-fields"}), encoding="utf-8")

        assert_true(run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])[0] == 0, "dyn prep failed")
        rc, out_s, _, _ = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out),
            "--draft", str(MINIMAL_EX / "draft.example.json"),
            "--extra-fields", str(extra_p), "--mode", "final",
        ])
        assert_true(rc == 0 and out_s["status"] == "ok", f"expected mapped enum status='ok', got {out_s}")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        for req in schema_case["output_contract"]["required"]:
            assert_true(req in res and res[req] is not None, f"missing required schema field {req}")
        assert_true(res["custom_reviewer_note"] == "Verified via extra-fields", "extra-fields mismatch")
        return {"mapped_status": res["status"], "required_count": len(schema_case["output_contract"]["required"])}


def test_9_package_compliance() -> Dict[str, Any]:
    files: List[Path] = []
    total_bytes = 0
    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{20,})")

    for root, dirs, fnames in os.walk(SKILL_ROOT):
        for d in dirs:
            dp = Path(root) / d
            assert_true(not dp.is_symlink(), f"symlink dir forbidden: {dp}")
            assert_true(d != "__pycache__", f"__pycache__ forbidden: {dp}")
        for fn in fnames:
            fp = Path(root) / fn
            assert_true(not fp.is_symlink(), f"symlink file forbidden: {fp}")
            sz = fp.stat().st_size
            assert_true(sz <= 500 * 1024, f"file exceeds 500KB: {fp}")
            total_bytes += sz
            raw = fp.read_bytes()
            assert_true(b"\x00" not in raw, f"binary NUL byte in {fp}")
            txt = raw.decode("utf-8")
            if fp.name != "self_test.py":
                assert_true(not secret_re.search(txt), f"secret pattern detected in {fp}")
            files.append(fp)

    assert_true(len(files) <= 50, f"file count {len(files)} > 50")
    assert_true(total_bytes <= 2 * 1024 * 1024, f"total size {total_bytes} > 2MB")

    skill_lines = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert_true(90 <= len(skill_lines) <= 125, f"SKILL.md line count {len(skill_lines)} outside [90, 125]")
    skill_txt = "\n".join(skill_lines)
    assert_true(skill_txt.startswith("---\nname:") and "Use when:" in skill_txt and "NOT for:" in skill_txt, "SKILL.md frontmatter invalid")

    schema_lines = (SKILL_ROOT / "references" / "schema.md").read_text(encoding="utf-8").splitlines()
    assert_true(40 <= len(schema_lines) <= 70, f"schema.md line count {len(schema_lines)} outside [40, 70]")

    gh_lines = [l.strip() for l in (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert_true(len(gh_lines) >= 2 and gh_lines[0].endswith("/07-latex-authoring") and gh_lines[1] == "SKILL.md", f"GITHUB_URL.txt invalid: {gh_lines}")

    sub_txt = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for h in ("好任务", "好作品", "好效果"):
        assert_true(h in sub_txt, f"SUBMISSION.md missing {h}")

    return {"files": len(files), "total_bytes": total_bytes, "skill_lines": len(skill_lines), "schema_lines": len(schema_lines)}


def main() -> int:
    tests = [
        ("1_positive_minimal_example", test_1_positive_minimal_example),
        ("2_multipass_convergence_and_previews", test_2_multipass_convergence_and_previews),
        ("3_negative_a_cascading_log_parser", test_3_negative_a_cascading_log_parser),
        ("4_negative_b_static_checks_and_multicolumn", test_4_negative_b_static_checks_and_multicolumn),
        ("5_negative_c_template_order_assets_cjk", test_5_negative_c_template_order_assets_cjk),
        ("6_negative_d_empty_path_honest_compile_degradation", test_6_negative_d_empty_path_honest_compile_degradation),
        ("7_empty_and_corrupt_refusal", test_7_empty_and_corrupt_refusal),
        ("8_dynamic_schema_and_extra_fields", test_8_dynamic_schema_and_extra_fields),
        ("9_package_compliance", test_9_package_compliance),
    ]
    summary: Dict[str, Any] = {}
    for name, fn in tests:
        res = fn()
        summary[name] = res
        print(f"[PASS] {name}: {json.dumps(res, ensure_ascii=False)}")
    print(f"\nALL {len(tests)}/{len(tests)} SELF-TESTS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
