#!/usr/bin/env python3
"""Comprehensive local self-test suite for 06-paper-summary-notes Skill.

Verifies:
1. Positive end-to-end flow: prep -> read -> build (draft) -> build (final)
2. Scientific Unicode normalization & auto reverse-lookup of mistyped paragraph_id
3. Multi-source JATS XML + JSON ingestion, cross-paper comparison & dynamic output_contract mapping
4. Five adversarial negative guardrails (fake PDF page, hallucinated quote, section order/transition,
   missing method preconditions, duplicate knowledge item after abbreviation normalization)
5. Empty / corrupted / encrypted PDF graceful degradation -> honest refused status
6. Submission package hygiene (UTF-8 only, no binaries, no symlinks, <=50 files, <=2MB, frontmatter & line budgets)
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple


SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO = SKILL_ROOT / "scripts" / "studio.py"
EXAMPLE_DIR = SKILL_ROOT / "examples" / "minimal_example"


def run_studio(args: List[str]) -> Tuple[int, str, str]:
    proc = subprocess.run(
        [sys.executable, str(STUDIO)] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_1_positive_e2e() -> str:
    with tempfile.TemporaryDirectory(prefix="r10_pos_") as td:
        td_path = Path(td)
        work_dir = td_path / "work"
        out_dir = td_path / "out"

        rc, out, err = run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        assert_true(rc == 0, f"prep failed rc={rc}: {err}\n{out}")
        prep_meta = json.loads(out)
        assert_true(prep_meta["case_id"] == "illustrative-example-r10-001", "case_id mismatch")
        assert_true(prep_meta["has_pdf_page_numbers"] is False, "Markdown should not claim PDF page numbers")
        assert_true(prep_meta["sources"] == 1 and prep_meta["paragraphs"] >= 8, "Unexpected source/paragraph counts")

        brief = load_json(work_dir / "case_brief.json")
        src0 = brief["sources"][0]
        assert_true(src0["core_section_count"] == 5, f"Expected 5 core sections, got {src0['core_section_count']}")
        assert_true(src0["back_matter_section_count"] == 1, f"Expected 1 back_matter section, got {src0['back_matter_section_count']}")
        mod_types = {m["modality"] for m in brief["missing_modalities"]}
        assert_true("figure_pixels" in mod_types and "supplementary_or_appendix" in mod_types, f"Missing modality probe failed: {mod_types}")
        assert_true((work_dir / "ingest_brief.md").exists() and (work_dir / "draft.template.json").exists(), "Missing prep outputs")

        # Test read subcommand pagination & search
        rc_r, out_r, err_r = run_studio(["read", "--work-dir", str(work_dir), "--source", "S1", "--search", "preconditions", "--limit", "5"])
        assert_true(rc_r == 0, f"read failed: {err_r}")
        read_payload = json.loads(out_r)
        assert_true(read_payload["total_matched"] >= 1, "read --search did not match preconditions paragraph")

        # Build draft checkpoint
        draft_src = EXAMPLE_DIR / "sample_draft.json"
        rc_d, out_d, err_d = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(draft_src), "--mode", "draft"])
        assert_true(rc_d == 0, f"draft build failed rc={rc_d}: {err_d}\n{out_d}")
        rep_d = json.loads(out_d)
        assert_true(rep_d["status"] == "partial", f"draft build must report partial, got {rep_d['status']}")

        # Build final strict gate
        rc_f, out_f, err_f = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(draft_src), "--mode", "final"])
        assert_true(rc_f == 0, f"final build failed rc={rc_f}: {err_f}\n{out_f}")
        rep_f = json.loads(out_f)
        assert_true(rep_f["validation_passed"] is True and rep_f["status"] == "success", f"final build not clean: {rep_f}")
        assert_true(rep_f["anchor_audit"]["verification_rate"] == 1.0, f"Expected 100% anchor verification: {rep_f['anchor_audit']}")
        assert_true(rep_f["triage_counts"]["machine_verifiable"] == 3 and rep_f["triage_counts"]["human_review_required"] == 1, "Unexpected triage counts")

        # Inspect generated artifacts
        for fname in ("result.json", "structured_notes.md", "paper_card.json", "knowledge_items.json"):
            assert_true((out_dir / fname).exists(), f"Missing output artifact: {fname}")
        res = load_json(out_dir / "result.json")
        for req in brief["output_contract"]["required_fields"]:
            assert_true(req in res and res[req] is not None, f"Missing required contract field: {req}")
        assert_true(isinstance(res["paper_card"], dict), "paper_card must resolve to object per schema")

        # Verify char_span backfilled and exact slice matches paragraph text
        idx = load_json(work_dir / "work_index.json")
        p_map = {p["paragraph_id"]: p["text"] for p in idx["paragraphs"]}
        for ev in res["evidence"]:
            span = ev["char_span"]
            assert_true(isinstance(span, list) and len(span) == 2 and span[0] < span[1], f"Bad char_span: {ev}")
            sliced = p_map[ev["paragraph_id"]][span[0] : span[1]]
            assert_true(sliced == ev["quote"], f"char_span slice mismatch: {sliced!r} != {ev['quote']!r}")

        # Verify abbreviation canonicalization in knowledge_items & change_log
        k_by_id = {k["item_id"]: k for k in res["knowledge_items"]}
        assert_true(k_by_id["K001"]["canonical_term"] == "Strain-Aware Graph Neural Network", "K001 abbreviation not normalized")
        assert_true(k_by_id["K003"]["canonical_term"] == "Mean Absolute Error", "K003 abbreviation not normalized")
        assert_true(any(c["type"] == "normalized_canonical_term" for c in res["change_log"]), "Normalization missing from change_log")

    return "PASS (prep -> read -> draft -> final, 100% anchors & char_span, glossary normalization, 4 artifacts)"


def test_2_unicode_and_reanchor() -> str:
    with tempfile.TemporaryDirectory(prefix="r10_reanc_") as td:
        td_path = Path(td)
        work_dir = td_path / "work"
        out_dir = td_path / "out"
        run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])

        draft = load_json(EXAMPLE_DIR / "sample_draft.json")
        # 1. Replace scientific Unicode signs with ASCII equivalents & extra spaces
        draft["papers"][0]["paper_card"]["main_findings"]["evidence"][0]["quote"] = (
            "SA-GNN lowers test MAE to 0.34 W m-1 K-1  compared with 0.61 W m-1 K-1"
        )
        # 2. Deliberately mistype paragraph_id (point to S1-P001 instead of S1-P006)
        draft["papers"][0]["paper_card"]["main_findings"]["evidence"][0]["paragraph_id"] = "S1-P001"
        # 3. Also test Greek/inequality loose normalization: |ε| ≤ 2% -> |epsilon| <= 2%
        draft["knowledge_items"][1]["evidence"][0]["quote"] = (
            "(ii) biaxial strain magnitude within |epsilon| <= 2%, and (iii) temperatures restricted to 300 K"
        )
        draft["knowledge_items"][1]["evidence"][0]["paragraph_id"] = "S1-P002"

        dpath = work_dir / "draft_reanchor.json"
        dpath.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, out, err = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(dpath), "--mode", "final"])
        assert_true(rc == 0, f"Reanchor build failed rc={rc}: {err}\n{out}")
        rep = json.loads(out)
        assert_true(rep["anchor_audit"]["reanchored"] == 2, f"Expected 2 auto-reanchors, got {rep['anchor_audit']}")
        res = load_json(out_dir / "result.json")
        reanc_logs = [c for c in res["change_log"] if c["type"] == "reanchored_paragraph_id"]
        assert_true(len(reanc_logs) == 2, f"Expected 2 reanchor change_log entries, got {reanc_logs}")
        fixed_ev = res["papers"][0]["paper_card"]["main_findings"]["evidence"][0]
        assert_true(fixed_ev["paragraph_id"] == "S1-P006", f"Expected reanchored S1-P006, got {fixed_ev['paragraph_id']}")
        assert_true("W m−1 K−1" in fixed_ev["matched_verbatim"], "Matched verbatim should preserve original Unicode from source")

    return "PASS (scientific Unicode/Greek normalization + 2 mistyped paragraph_ids auto-reanchored & logged)"


def test_3_multisource_jats_json_and_dynamic_contract() -> str:
    with tempfile.TemporaryDirectory(prefix="r10_multi_") as td:
        td_path = Path(td)
        in_dir = td_path / "input"
        work_dir = td_path / "work"
        out_dir = td_path / "out"
        in_dir.mkdir()

        # Custom JSON Schema contract with non-default status enum & custom required field
        case_json = {
            "case_id": "multi-contract-test-002",
            "output_contract": {
                "type": "object",
                "required": ["case_id", "status", "comparison", "structured_notes", "custom_digest"],
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["completed", "partial_success", "rejected"]},
                    "comparison": {"type": "object"},
                    "structured_notes": {"type": "string"},
                    "custom_digest": {"type": "string"},
                },
            },
        }
        (in_dir / "case.json").write_text(json.dumps(case_json, indent=2), encoding="utf-8")

        jats_xml = """<?xml version="1.0" encoding="UTF-8"?>
<article>
  <front><article-meta>
    <title-group><article-title>Catalyst Alpha in Aqueous Media</article-title></title-group>
    <abstract><p>Catalyst Alpha reaches 92% Faradaic efficiency at pH 7.0 in bicarbonate buffer.</p></abstract>
  </article-meta></front>
  <body>
    <sec><title>Methods</title><p>Electrolysis ran for 12 h at 25 C under pure CO2 feed; activity requires pH between 6.8 and 7.2.</p></sec>
    <sec><title>Results</title><p>Faradaic efficiency remained 92% over 12 h with 0.4 mg cm-2 loading, whereas performance above 40 C was not tested.</p></sec>
  </body>
  <back><ack><title>Acknowledgments</title><p>Supported by Grant X.</p></ack></back>
</article>
"""
        (in_dir / "paper_a.nxml").write_text(jats_xml, encoding="utf-8")

        json_paper = {
            "title": "Catalyst Beta in Alkaline Flow Cells",
            "abstract": "Catalyst Beta sustains 88% selectivity at 200 mA cm-2 in 1 M KOH.",
            "sections": [
                {"title": "Experimental", "paragraphs": ["Flow cell tests used 1 M KOH electrolyte at ambient pressure assuming zero carbonate crossover."]},
                {"title": "Findings", "paragraphs": ["Selectivity reached 88% for 8 h; long-term membrane fouling was not measured."]},
                {"title": "Funding", "paragraphs": ["Funded by Internal Lab Budget."]},
            ],
        }
        (in_dir / "paper_b.json").write_text(json.dumps(json_paper, indent=2), encoding="utf-8")

        rc, out, err = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert_true(rc == 0, f"multi prep failed: {err}\n{out}")
        brief = load_json(work_dir / "case_brief.json")
        assert_true(len(brief["sources"]) == 2, f"Expected 2 sources, got {len(brief['sources'])}")
        assert_true(brief["sources"][0]["back_matter_section_count"] == 1, "JATS <ack> should be classified back_matter")
        assert_true(brief["sources"][1]["back_matter_section_count"] == 1, "JSON Funding should be classified back_matter")

        def mk_card(sid: str, p1: str, q1: str, p2: str, q2: str, p3: str, q3: str, precond: str) -> Dict[str, Any]:
            return {
                "research_question": {"status": "reported", "summary": "Evaluate catalytic selectivity under stated buffer.", "verification_tier": "machine_verifiable", "evidence": [{"source_id": sid, "paragraph_id": p1, "quote": q1, "page_number": None}]},
                "data_and_samples": {"status": "reported", "summary": "Electrocatalytic cell runs.", "verification_tier": "machine_verifiable", "evidence": [{"source_id": sid, "paragraph_id": p2, "quote": q2, "page_number": None}]},
                "methods_and_preconditions": {"status": "reported", "summary": "Controlled electrolysis.", "method": "Electrochemical cell testing", "preconditions": [precond], "verification_tier": "machine_verifiable", "evidence": [{"source_id": sid, "paragraph_id": p2, "quote": q2, "page_number": None}]},
                "main_findings": {"status": "reported", "summary": "Sustained high selectivity.", "verification_tier": "machine_verifiable", "evidence": [{"source_id": sid, "paragraph_id": p3, "quote": q3, "page_number": None}]},
                "conclusions": {"status": "reported", "summary": "Effective within stated operating window.", "verification_tier": "machine_verifiable", "evidence": [{"source_id": sid, "paragraph_id": p3, "quote": q3, "page_number": None}]},
                "limitations_and_unreported": {"status": "reported", "summary": "Unmeasured durability regime noted.", "verification_tier": "human_review_required", "review_reason": "Verify long-term degradation externally.", "evidence": [{"source_id": sid, "paragraph_id": p3, "quote": q3, "page_number": None}]},
            }

        draft = {
            "case_id": "multi-contract-test-002",
            "papers": [
                {
                    "source_id": "S1",
                    "title": "Catalyst Alpha in Aqueous Media",
                    "section_summaries": [
                        {"section_id": "S1-SEC01", "section_title": "Abstract", "section_order": 1, "argument_role": "opening", "transition_from_prev": None, "purpose": "State headline Faradaic efficiency.", "key_points": ["92% Faradaic efficiency at pH 7.0."], "evidence": [{"source_id": "S1", "paragraph_id": "S1-P001", "quote": "reaches 92% Faradaic efficiency at pH 7.0"}]},
                        {"section_id": "S1-SEC02", "section_title": "Methods", "section_order": 2, "argument_role": "method", "transition_from_prev": "Specifies conditions for the abstract claim.", "purpose": "Define testing window and pH precondition.", "key_points": ["Requires pH 6.8-7.2 under pure CO2."], "evidence": [{"source_id": "S1", "paragraph_id": "S1-P002", "quote": "activity requires pH between 6.8 and 7.2"}]},
                        {"section_id": "S1-SEC03", "section_title": "Results", "section_order": 3, "argument_role": "evidence", "transition_from_prev": "Reports outcomes from the 12 h protocol.", "purpose": "Report 12 h stability and untested high-T gap.", "key_points": ["92% FE over 12 h; >40 C not tested."], "evidence": [{"source_id": "S1", "paragraph_id": "S1-P003", "quote": "performance above 40 C was not tested"}]},
                    ],
                    "paper_card": mk_card("S1", "S1-P001", "reaches 92% Faradaic efficiency", "S1-P002", "activity requires pH between 6.8 and 7.2", "S1-P003", "performance above 40 C was not tested", "pH maintained between 6.8 and 7.2 under pure CO2"),
                },
                {
                    "source_id": "S2",
                    "title": "Catalyst Beta in Alkaline Flow Cells",
                    "section_summaries": [
                        {"section_id": "S2-SEC01", "section_title": "Abstract", "section_order": 1, "argument_role": "opening", "transition_from_prev": None, "purpose": "Summarize alkaline flow-cell selectivity.", "key_points": ["88% selectivity at 200 mA cm-2."], "evidence": [{"source_id": "S2", "paragraph_id": "S2-P001", "quote": "sustains 88% selectivity at 200 mA cm-2"}]},
                        {"section_id": "S2-SEC02", "section_title": "Experimental", "section_order": 2, "argument_role": "method", "transition_from_prev": "Details flow cell electrolyte and assumption.", "purpose": "Describe 1 M KOH setup and crossover assumption.", "key_points": ["Assumes zero carbonate crossover."], "evidence": [{"source_id": "S2", "paragraph_id": "S2-P002", "quote": "assuming zero carbonate crossover"}]},
                        {"section_id": "S2-SEC03", "section_title": "Findings", "section_order": 3, "argument_role": "evidence", "transition_from_prev": "Presents 8 h durability test from the experimental setup.", "purpose": "Report selectivity duration and fouling gap.", "key_points": ["88% for 8 h; fouling not measured."], "evidence": [{"source_id": "S2", "paragraph_id": "S2-P003", "quote": "long-term membrane fouling was not measured"}]},
                    ],
                    "paper_card": mk_card("S2", "S2-P001", "sustains 88% selectivity", "S2-P002", "assuming zero carbonate crossover", "S2-P003", "long-term membrane fouling was not measured", "1 M KOH electrolyte assuming zero carbonate crossover"),
                },
            ],
            "terminology_glossary": [],
            "knowledge_items": [
                {"item_id": "K001", "source_id": "S1", "item_type": "precondition", "canonical_term": "Catalyst Alpha pH Window", "aliases": [], "statement": "Catalyst Alpha requires pH 6.8 to 7.2 at 25 C.", "tags": ["ph"], "verification_tier": "machine_verifiable", "review_reason": None, "evidence": [{"source_id": "S1", "paragraph_id": "S1-P002", "quote": "activity requires pH between 6.8 and 7.2"}]},
                {"item_id": "K002", "source_id": "S2", "item_type": "precondition", "canonical_term": "Catalyst Beta Crossover Assumption", "aliases": [], "statement": "Flow cell tests assume zero carbonate crossover in 1 M KOH.", "tags": ["koh"], "verification_tier": "machine_verifiable", "review_reason": None, "evidence": [{"source_id": "S2", "paragraph_id": "S2-P002", "quote": "assuming zero carbonate crossover"}]},
            ],
        }
        dpath = work_dir / "draft.json"
        dpath.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

        extra = json.dumps({"custom_digest": "Two catalysts compared across pH/alkaline regimes."})
        rc_b, out_b, err_b = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(dpath), "--extra-fields", extra, "--mode", "final"])
        assert_true(rc_b == 0, f"multi build failed rc={rc_b}: {err_b}\n{out_b}")
        res = load_json(out_dir / "result.json")
        assert_true(res["status"] == "completed", f"Expected status enum mapped to 'completed', got {res['status']}")
        assert_true(res["custom_digest"] == "Two catalysts compared across pH/alkaline regimes.", "extra-fields not mapped")
        assert_true(isinstance(res["structured_notes"], str) and "Catalyst Alpha" in res["structured_notes"], "structured_notes alias failed")
        assert_true(len(res["comparison"]["rows"]) == 2, "cross_paper_comparison must include both papers")

    return "PASS (JATS XML + JSON multi-source, cross-paper comparison, custom schema status='completed' + --extra-fields)"


def test_4_adversarial_guardrails() -> str:
    with tempfile.TemporaryDirectory(prefix="r10_adv_") as td:
        td_path = Path(td)
        work_dir = td_path / "work"
        out_dir = td_path / "out"
        run_studio(["prep", "--input-dir", str(EXAMPLE_DIR / "input"), "--work-dir", str(work_dir)])
        base_draft = load_json(EXAMPLE_DIR / "sample_draft.json")

        def run_neg(name: str, mutated: Dict[str, Any], expected_codes: List[str]) -> None:
            dpath = work_dir / f"neg_{name}.json"
            dpath.write_text(json.dumps(mutated, ensure_ascii=False, indent=2), encoding="utf-8")
            rc, out, _ = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--draft", str(dpath), "--mode", "final"])
            assert_true(rc == 2, f"Negative case {name} should exit 2, got rc={rc}\n{out}")
            rep = json.loads(out)
            assert_true(rep["validation_passed"] is False and rep["status"] == "partial", f"Negative case {name} must degrade to partial")
            fixes_blob = "\n".join(rep["actionable_fixes"])
            for code in expected_codes:
                assert_true(f"[{code}]" in fixes_blob, f"Negative case {name} missing expected blocker [{code}] in: {fixes_blob}")

        # Neg A: Fabricated PDF page number on Markdown input
        d_a = copy.deepcopy(base_draft)
        d_a["papers"][0]["section_summaries"][0]["evidence"][0]["page_number"] = 3
        run_neg("fake_page", d_a, ["FABRICATED_PAGE_NUMBER"])

        # Neg B: Hallucinated quote not in source
        d_b = copy.deepcopy(base_draft)
        d_b["papers"][0]["paper_card"]["main_findings"]["evidence"][0]["quote"] = (
            "SA-GNN achieves 0.05 W m-1 K-1 MAE across 50,000 experimental perovskites"
        )
        run_neg("hallucinated_quote", d_b, ["UNVERIFIED_QUOTE"])

        # Neg C: Reordered sections + missing transition_from_prev
        d_c = copy.deepcopy(base_draft)
        secs = d_c["papers"][0]["section_summaries"]
        secs[1], secs[2] = secs[2], secs[1]
        secs[2]["transition_from_prev"] = ""
        run_neg("section_order_and_transition", d_c, ["SECTION_ORDER_MISMATCH", "MISSING_SECTION_TRANSITION"])

        # Neg D: Missing method preconditions
        d_d = copy.deepcopy(base_draft)
        d_d["papers"][0]["paper_card"]["methods_and_preconditions"]["preconditions"] = []
        run_neg("missing_preconditions", d_d, ["MISSING_METHOD_PRECONDITIONS"])

        # Neg E: Duplicate knowledge item disguised via abbreviation vs canonical term
        d_e = copy.deepcopy(base_draft)
        dup_item = copy.deepcopy(d_e["knowledge_items"][0])
        dup_item["item_id"] = "K099"
        dup_item["canonical_term"] = "Strain-Aware Graph Neural Network"
        d_e["knowledge_items"].append(dup_item)
        run_neg("duplicate_knowledge_item", d_e, ["DUPLICATE_KNOWLEDGE_ITEM"])

    return "PASS (5/5 adversarial blockers enforced: fake page, hallucinated quote, section order/transition, missing preconditions, alias-resolved duplicate)"


def test_5_degradation_empty_and_encrypted_pdf() -> str:
    with tempfile.TemporaryDirectory(prefix="r10_deg_") as td:
        td_path = Path(td)
        in_dir = td_path / "input"
        work_dir = td_path / "work"
        out_dir = td_path / "out"
        in_dir.mkdir()

        case_json = {
            "case_id": "degrade-encrypted-003",
            "output_contract": {
                "required_fields": ["case_id", "status", "uncertainties", "manual_takeover"],
                "status_enum": ["ok", "partial", "rejected"],
            },
        }
        (in_dir / "case.json").write_text(json.dumps(case_json), encoding="utf-8")
        # Write a synthetic encrypted PDF stub + empty txt
        (in_dir / "locked_paper.pdf").write_bytes(b"%PDF-1.4\n1 0 obj << /Encrypt 2 0 R >> endobj\n%%EOF\n")
        (in_dir / "empty.txt").write_text("   \n", encoding="utf-8")

        rc_p, out_p, err_p = run_studio(["prep", "--input-dir", str(in_dir), "--work-dir", str(work_dir)])
        assert_true(rc_p == 0, f"degradation prep failed: {err_p}")
        pmeta = json.loads(out_p)
        assert_true(pmeta["recommended_status"] == "refused", f"Expected refused, got {pmeta}")
        assert_true("encrypted_pdf" in pmeta["input_issues"] and "empty_file" in pmeta["input_issues"], f"Unexpected issues: {pmeta['input_issues']}")

        # Build directly without draft -> must emit honest refused mapped to 'rejected'
        rc_b, out_b, err_b = run_studio(["build", "--work-dir", str(work_dir), "--out-dir", str(out_dir), "--mode", "final"])
        assert_true(rc_b == 0, f"degradation build failed: {err_b}\n{out_b}")
        res = load_json(out_dir / "result.json")
        assert_true(res["case_id"] == "degrade-encrypted-003", "case_id mismatch in degraded result")
        assert_true(res["status"] == "rejected", f"Expected status mapped to 'rejected', got {res['status']}")
        assert_true(len(res["manual_takeover"]) >= 1, "Degraded result must provide manual_takeover guidance")

    return "PASS (encrypted PDF + empty file -> honest status='rejected' mapped to enum + manual_takeover)"


def test_6_package_hygiene() -> str:
    files: List[Path] = []
    total_bytes = 0
    for root, dirs, filenames in os.walk(SKILL_ROOT):
        for d in dirs:
            dp = Path(root) / d
            assert_true(not dp.is_symlink(), f"Symlink dir forbidden: {dp}")
            assert_true(d != "__pycache__", f"Temporary cache dir found: {dp}")
        for fn in filenames:
            fp = Path(root) / fn
            assert_true(not fp.is_symlink(), f"Symlink file forbidden: {fp}")
            assert_true(not fn.endswith((".pyc", ".tmp", ".part")), f"Temp/binary file found: {fp}")
            raw = fp.read_bytes()
            assert_true(b"\x00" not in raw, f"Binary NUL byte found in {fp}")
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AssertionError(f"Non-UTF-8 file: {fp}: {exc}")
            sz = len(raw)
            assert_true(sz <= 500 * 1024, f"File exceeds 500KB: {fp} ({sz} bytes)")
            total_bytes += sz
            files.append(fp)

    assert_true(len(files) <= 50, f"Too many files: {len(files)} > 50")
    assert_true(total_bytes <= 2 * 1024 * 1024, f"Total size exceeds 2MB: {total_bytes}")

    # Check SKILL.md frontmatter & line count
    skill_lines = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert_true(90 <= len(skill_lines) <= 125, f"SKILL.md line count {len(skill_lines)} outside [90, 125]")
    skill_text = "\n".join(skill_lines)
    assert_true(skill_lines[0].strip() == "---" and "name:" in skill_text and "description:" in skill_text, "Invalid YAML frontmatter in SKILL.md")
    assert_true("Use when:" in skill_text and "NOT for:" in skill_text, "SKILL.md description must include 'Use when:' and 'NOT for:'")

    # Check references/schema.md line count
    schema_lines = (SKILL_ROOT / "references" / "schema.md").read_text(encoding="utf-8").splitlines()
    assert_true(40 <= len(schema_lines) <= 70, f"references/schema.md line count {len(schema_lines)} outside [40, 70]")

    # Check GITHUB_URL.txt
    gh_lines = (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines()
    assert_true(len(gh_lines) >= 2, "GITHUB_URL.txt must have at least 2 lines")
    assert_true(gh_lines[0].strip() == "https://github.com/17-xvii/bistu-ai4s-skills/tree/main/06-paper-summary-notes", f"Bad GITHUB_URL line 1: {gh_lines[0]}")
    assert_true(gh_lines[1].strip() == "SKILL.md", f"Bad GITHUB_URL line 2: {gh_lines[1]}")

    # Check SUBMISSION.md exists and has no leaked credentials
    sub_text = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for sec_hdr in ("好任务", "好作品", "好效果"):
        assert_true(sec_hdr in sub_text, f"SUBMISSION.md missing section '{sec_hdr}'")
    for secret_pat in ("sk-", "ghp_", "AKIA", "AIza"):
        assert_true(secret_pat not in sub_text, f"Possible secret token found in SUBMISSION.md: {secret_pat}")

    return f"PASS ({len(files)} UTF-8 files, {total_bytes/1024:.1f} KB total, SKILL.md={len(skill_lines)} lines, schema.md={len(schema_lines)} lines)"


def main() -> int:
    tests = [
        ("Test 1 · Positive E2E Pipeline", test_1_positive_e2e),
        ("Test 2 · Unicode Norm & Auto-Reanchor", test_2_unicode_and_reanchor),
        ("Test 3 · Multi-Source JATS/JSON & Dynamic Contract", test_3_multisource_jats_json_and_dynamic_contract),
        ("Test 4 · Adversarial Guardrails (5 Negative Cases)", test_4_adversarial_guardrails),
        ("Test 5 · Empty/Encrypted PDF Degradation", test_5_degradation_empty_and_encrypted_pdf),
        ("Test 6 · Package Hygiene & Budgets", test_6_package_hygiene),
    ]
    all_ok = True
    for label, fn in tests:
        try:
            detail = fn()
            print(f"[OK]   {label}: {detail}")
        except Exception as exc:
            all_ok = False
            print(f"[FAIL] {label}: {exc}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
