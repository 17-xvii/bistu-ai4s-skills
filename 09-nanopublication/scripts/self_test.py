#!/usr/bin/env python3
"""Comprehensive local self-test suite for nanopublication-studio (Reading 14).

Uses tempfile.TemporaryDirectory exclusively so no scratch artifacts remain in
the submission directory. Covers:
1. Positive E2E pipeline (minimal_example + JATS XML + Unicode normalization + explicit pages + idempotency).
2. Six adversarial guardrail negative cases blocked deterministically in final mode.
3. Graceful degradation (empty/corrupted input -> refused) & dynamic output_contract mapping.
4. Harbor submission package hygiene (UTF-8 only, no binaries/symlinks, <=50 files, <=2MB, line budgets).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
STUDIO_PY = SKILL_ROOT / "scripts" / "studio.py"
MINIMAL_EX = SKILL_ROOT / "examples" / "minimal_example"


def run_studio(args: List[str]) -> Tuple[int, str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-B", str(STUDIO_PY)] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_positive_minimal_example() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        work = tmp_path / "work"
        out1 = tmp_path / "out1"
        out2 = tmp_path / "out2"

        rc, stdout, stderr = run_studio([
            "prep", "--input-dir", str(MINIMAL_EX / "input"), "--work-dir", str(work)
        ])
        assert_true(rc == 0, f"prep failed: {stderr}\n{stdout}")
        prep_res = json.loads(stdout)
        assert_true(prep_res["sources"] == 1, f"expected 1 source, got {prep_res}")
        assert_true(prep_res["paragraphs"] == 4, f"expected 4 paragraphs, got {prep_res}")
        assert_true(prep_res["has_pdf_page_numbers"] is False, "markdown input must have has_pdf_page_numbers=False")
        assert_true((work / "ingest_brief.md").is_file(), "ingest_brief.md missing")
        assert_true((work / "draft.template.json").is_file(), "draft.template.json missing")

        # Test read subcommand pagination & search
        rc, r_out, r_err = run_studio(["read", "--work-dir", str(work), "--search", "capacity retention"])
        assert_true(rc == 0 and "S1:P002" in r_out, f"read search failed: {r_err}\n{r_out}")

        # Build draft
        rc, d_out, d_err = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out1),
            "--draft", str(MINIMAL_EX / "draft.json"), "--mode", "draft"
        ])
        assert_true(rc == 0, f"build draft failed: {d_err}\n{d_out}")

        # Build final twice to verify deterministic URI/hash idempotency
        rc1, f_out1, f_err1 = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out1),
            "--draft", str(MINIMAL_EX / "draft.json"), "--mode", "final"
        ])
        assert_true(rc1 == 0, f"build final #1 failed: {f_err1}\n{f_out1}")
        f_summary1 = json.loads(f_out1)
        assert_true(f_summary1["error_count"] == 0, f"expected 0 errors: {f_summary1}")
        assert_true(f_summary1["trig_valid"] is True, "TriG validation must pass")
        assert_true(f_summary1["status"] == "completed", f"expected completed, got {f_summary1['status']}")

        rc2, f_out2, _ = run_studio([
            "build", "--work-dir", str(work), "--out-dir", str(out2),
            "--draft", str(MINIMAL_EX / "draft.json"), "--mode", "final"
        ])
        assert_true(rc2 == 0, "build final #2 failed")

        res1 = json.loads((out1 / "result.json").read_text(encoding="utf-8"))
        res2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
        uris1 = [n["np_uri"] for n in res1["nanopublications"]]
        uris2 = [n["np_uri"] for n in res2["nanopublications"]]
        assert_true(uris1 == uris2 and len(uris1) == 4, f"non-deterministic np_uri: {uris1} vs {uris2}")

        # Verify char_span exact alignment against work_index
        widx = json.loads((work / "work_index.json").read_text(encoding="utf-8"))
        pmap = {p["paragraph_id"]: p["text"] for p in widx["paragraphs"]}
        for np_item in res1["nanopublications"]:
            for ev in np_item["provenance"]["evidence"]:
                assert_true(ev["verified"] is True, f"unverified evidence in {np_item['claim_id']}")
                s, e = ev["char_span"]
                assert_true(pmap[ev["paragraph_id"]][s:e] == ev["quote"], "char_span mismatch with source text")
                assert_true(ev["page"] is None, "non-PDF markdown must keep page=None")

        # Verify JSON-LD 4-graph structure
        jsonld = json.loads((out1 / "nanopubs.jsonld").read_text(encoding="utf-8"))
        assert_true(len(jsonld["@graph"]) == 4 * 4, f"expected 16 named graphs in JSON-LD, got {len(jsonld['@graph'])}")
        graph_ids = [g["@id"] for g in jsonld["@graph"]]
        for suf in ("#Head", "#assertion", "#provenance", "#pubinfo"):
            assert_true(sum(1 for gid in graph_ids if gid.endswith(suf)) == 4, f"missing {suf} graphs in JSON-LD")

        # Verify TriG file and Markdown report
        trig = (out1 / "nanopubs.trig").read_text(encoding="utf-8")
        assert_true("@prefix np:" in trig and "np:Nanopublication" in trig, "invalid TriG header/body")
        report = (out1 / "nanopubs_report.md").read_text(encoding="utf-8")
        assert_true("C001" in report and "C004" in report, "report missing claims")

        return {"claims": len(uris1), "named_graphs": len(jsonld["@graph"])}


def test_jats_xml_and_scientific_unicode_and_pages() -> Dict[str, Any]:
    jats_xml = """<?xml version="1.0" encoding="UTF-8"?>
<article version="1.2">
  <front>
    <journal-meta><journal-title>BioTest Journal</journal-title></journal-meta>
    <article-meta>
      <article-id pub-id-type="doi">10.1234/biotest.2024.77</article-id>
      <title-group><article-title>Compound X Inhibits Kinase Y</article-title></title-group>
      <contrib-group>
        <contrib contrib-type="author"><name><surname>Zhang</surname><given-names>Min</given-names></name></contrib>
      </contrib-group>
      <pub-date><year>2024</year></pub-date>
      <permissions><license license-type="open-access">CC-BY 4.0</license></permissions>
    </article-meta>
  </front>
  <body>
    <sec>
      <title>Results</title>
      <p>At 10 µM concentration, Compound X inhibited Kinase Y activity by 78.4% (ΔG = −9.2 kcal/mol, p &lt; 0.001).</p>
    </sec>
  </body>
</article>
"""
    paged_txt = "[Page 2]\nIn mouse liver models, Compound X reduced serum ALT by 35% (n = 8, p < 0.01).\n"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        inp = tmp_path / "input"
        work = tmp_path / "work"
        out = tmp_path / "out"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({"case_id": "jats-unicode-page-test"}), encoding="utf-8")
        (inp / "article.nxml").write_text(jats_xml, encoding="utf-8")
        (inp / "supplement.txt").write_text(paged_txt, encoding="utf-8")

        rc, stdout, stderr = run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])
        assert_true(rc == 0, f"JATS prep failed: {stderr}\n{stdout}")
        prep_info = json.loads(stdout)
        assert_true(prep_info["sources"] == 2 and prep_info["has_pdf_page_numbers"] is True, f"unexpected prep: {prep_info}")

        # Use normalized ASCII minus '-' and greek mu 'μ' against source '−' and micro sign 'µ'
        draft = {
            "summary": "Verified JATS XML scientific Unicode matching and explicit page backfill.",
            "sources": [],
            "claims": [
                {
                    "claim_id": "C001",
                    "statement": "Compound X inhibits Kinase Y activity by 78.4% at 10 μM concentration.",
                    "subject": "Compound X",
                    "predicate": "inhibits",
                    "object": "Kinase Y activity (78.4% reduction)",
                    "conditions": ["10 μM concentration", "p < 0.001"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Direct enzymatic inhibition assay with p < 0.001.",
                    "inference_rationale": "",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P001",
                            "quote": "At 10 μM concentration, Compound X inhibited Kinase Y activity by 78.4% (ΔG = -9.2 kcal/mol, p < 0.001).",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                {
                    "claim_id": "C002",
                    "statement": "Compound X reduces serum ALT by 35% in mouse liver models.",
                    "subject": "Compound X",
                    "predicate": "reduces",
                    "object": "serum ALT by 35%",
                    "conditions": ["mouse liver models", "n = 8", "p < 0.01"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Direct in-vivo measurement with n = 8 and p < 0.01.",
                    "inference_rationale": "",
                    "evidence": [
                        {
                            "source_id": "S2",
                            "paragraph_id": "S2:P001",
                            "quote": "Compound X reduced serum ALT by 35% (n = 8, p < 0.01).",
                            "page": None,  # should auto-backfill page 2
                            "figure_or_table_ref": None,
                        }
                    ],
                },
            ],
        }
        draft_p = work / "draft.json"
        draft_p.write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, b_out, b_err = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(draft_p), "--mode", "final"])
        assert_true(rc == 0, f"JATS build failed: {b_err}\n{b_out}")
        res = json.loads((out / "result.json").read_text(encoding="utf-8"))
        ev1 = res["nanopublications"][0]["provenance"]["evidence"][0]
        ev2 = res["nanopublications"][1]["provenance"]["evidence"][0]
        assert_true(ev1["verified"] and ev1["match_type"] == "scientific_normalized", f"expected scientific_normalized: {ev1}")
        assert_true(ev2["verified"] and ev2["page"] == 2, f"expected auto-backfilled page=2: {ev2}")
        assert_true(res["sources"][0]["identifier"] == "doi:10.1234/biotest.2024.77", f"JATS DOI parse failed: {res['sources'][0]}")
        return {"jats_doi": res["sources"][0]["identifier"], "unicode_match": ev1["match_type"], "backfilled_page": ev2["page"]}


def test_adversarial_guardrails() -> Dict[str, Any]:
    paper = """# Results

Drug A increased survival rate by 22% in cohort 1 (n = 40, p < 0.01). Drug A also reduced tumor volume by 38% over 28 days. Meanwhile, Biomarker Z remained unchanged across treatment arms (p = 0.74).

We speculate that Drug A might activate autophagy pathways in resistant cells, though this hypothesis remains to be tested.
"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        inp = tmp_path / "input"
        work = tmp_path / "work"
        out = tmp_path / "out"
        inp.mkdir()
        (inp / "case.json").write_text(json.dumps({"case_id": "adversarial-guardrails"}), encoding="utf-8")
        (inp / "paper.md").write_text(paper, encoding="utf-8")

        rc, _, stderr = run_studio(["prep", "--input-dir", str(inp), "--work-dir", str(work)])
        assert_true(rc == 0, f"adversarial prep failed: {stderr}")

        # Construct adversarial draft violating 6 distinct guardrails simultaneously
        bad_draft = {
            "summary": "Adversarial test draft",
            "sources": [
                {
                    "source_id": "S1",
                    "identifier": "doi:10.9999/fake.hallucinated.doi",
                    "year": 1999,
                }
            ],
            "claims": [
                # 1. Paragraph dump + fabricated page number
                {
                    "claim_id": "BAD_BROAD",
                    "statement": "Drug A increased survival rate by 22% in cohort 1 (n = 40, p < 0.01). Drug A also reduced tumor volume by 38% over 28 days. Meanwhile, Biomarker Z remained unchanged across treatment arms (p = 0.74).",
                    "subject": "Drug A",
                    "predicate": "increases",
                    "object": "survival and tumor reduction and biomarker",
                    "conditions": ["cohort 1"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Results paragraph",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P001",
                            "quote": "Drug A increased survival rate by 22% in cohort 1 (n = 40, p < 0.01).",
                            "page": 5,  # fabricated page on non-PDF markdown
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                # 2. Wrong paragraph_id (quote exists in S1:P001, declared as S1:P002)
                {
                    "claim_id": "BAD_WRONG_PARA",
                    "statement": "Drug A reduces tumor volume by 38% over 28 days.",
                    "subject": "Drug A",
                    "predicate": "reduces",
                    "object": "tumor volume by 38%",
                    "conditions": ["28 days"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Direct report",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P002",
                            "quote": "Drug A also reduced tumor volume by 38% over 28 days.",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                # 3. Paraphrased / hallucinated quote + uncontrolled predicate
                {
                    "claim_id": "BAD_HALLUCINATED_QUOTE",
                    "statement": "Drug A cures cancer completely.",
                    "subject": "Drug A",
                    "predicate": "magically_cures",
                    "object": "cancer",
                    "conditions": ["all patients"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Assumed",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P001",
                            "quote": "Drug A completely eradicated tumors in every patient.",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                # 4. Speculative sentence falsely tagged direct_evidence
                {
                    "claim_id": "BAD_SPECULATIVE_DIRECT",
                    "statement": "Drug A activates autophagy pathways in resistant cells.",
                    "subject": "Drug A",
                    "predicate": "activates",
                    "object": "autophagy pathways",
                    "conditions": ["resistant cells"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Claimed directly",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P002",
                            "quote": "We speculate that Drug A might activate autophagy pathways in resistant cells, though this hypothesis remains to be tested.",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                # 5. Duplicate assertion + 6. Opposite-predicate conflict
                {
                    "claim_id": "DUP_1",
                    "statement": "Drug A increases survival rate in cohort 1.",
                    "subject": "Drug A",
                    "predicate": "increases",
                    "object": "survival rate",
                    "conditions": ["cohort 1"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "p < 0.01",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P001",
                            "quote": "Drug A increased survival rate by 22% in cohort 1 (n = 40, p < 0.01).",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                {
                    "claim_id": "DUP_2",
                    "statement": "Drug A increases survival rate in cohort 1.",
                    "subject": "Drug A",
                    "predicate": "increases",
                    "object": "survival rate",
                    "conditions": ["cohort 1"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "p < 0.01",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P001",
                            "quote": "Drug A increased survival rate by 22% in cohort 1 (n = 40, p < 0.01).",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
                {
                    "claim_id": "CONFLICT_1",
                    "statement": "Drug A decreases survival rate in cohort 1.",
                    "subject": "Drug A",
                    "predicate": "decreases",
                    "object": "survival rate",
                    "conditions": ["cohort 1"],
                    "evidence_level": "indirect_inference",
                    "confidence": "high",  # also triggers INFERENCE_CONFIDENCE_TOO_HIGH + MISSING_INFERENCE_RATIONALE
                    "confidence_rationale": "Hypothetical conflict",
                    "inference_rationale": "",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P001",
                            "quote": "Drug A increased survival rate by 22% in cohort 1 (n = 40, p < 0.01).",
                            "page": None,
                            "figure_or_table_ref": None,
                        }
                    ],
                },
            ],
        }
        dp = work / "bad_draft.json"
        dp.write_text(json.dumps(bad_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        rc, b_out, _ = run_studio(["build", "--work-dir", str(work), "--out-dir", str(out), "--draft", str(dp), "--mode", "final"])
        assert_true(rc == 2, f"adversarial draft MUST fail final mode with exit code 2, got {rc}")
        summary = json.loads(b_out)
        codes = {fix["code"] for fix in summary["actionable_fixes"]}
        expected_codes = {
            "ASSERTION_TOO_BROAD",
            "FABRICATED_PAGE_NUMBER",
            "EVIDENCE_PARAGRAPH_MISMATCH",
            "EVIDENCE_QUOTE_NOT_FOUND",
            "INVALID_PREDICATE",
            "OVERCONFIDENT_DIRECT_EVIDENCE",
            "METADATA_UNVERIFIED",
            "DUPLICATE_ASSERTION",
            "POTENTIAL_CLAIM_CONFLICT",
            "INFERENCE_CONFIDENCE_TOO_HIGH",
            "MISSING_INFERENCE_RATIONALE",
        }
        missing = expected_codes - codes
        assert_true(not missing, f"guardrails missed expected codes: {missing}; got {sorted(codes)}")

        # Confirm reverse lookup specifically suggested S1:P001 for BAD_WRONG_PARA
        mismatch_fixes = [f for f in summary["actionable_fixes"] if f["code"] == "EVIDENCE_PARAGRAPH_MISMATCH"]
        assert_true(any("S1:P001" in f["suggestion"] for f in mismatch_fixes), f"reverse lookup failed: {mismatch_fixes}")

        return {"blocked_error_codes": sorted(codes)}


def test_degradation_and_dynamic_contract() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)

        # Case A: Empty / unreadable input -> refused with exit code 0
        empty_in = tmp_path / "empty_in"
        empty_work = tmp_path / "empty_work"
        empty_out = tmp_path / "empty_out"
        empty_in.mkdir()
        (empty_in / "case.json").write_text(json.dumps({"case_id": "empty-degrade-case"}), encoding="utf-8")
        (empty_in / "broken.xml").write_text("<article><unclosed>", encoding="utf-8")

        rc, p_out, _ = run_studio(["prep", "--input-dir", str(empty_in), "--work-dir", str(empty_work)])
        assert_true(rc == 0, "prep must not crash on broken XML / empty text")
        rc, b_out, _ = run_studio(["build", "--work-dir", str(empty_work), "--out-dir", str(empty_out), "--mode", "final"])
        assert_true(rc == 0, f"honest refusal on unreadable input must exit 0, got {rc}: {b_out}")
        refused_res = json.loads((empty_out / "result.json").read_text(encoding="utf-8"))
        assert_true(refused_res["status"] == "refused", f"expected refused, got {refused_res['status']}")
        assert_true(len(refused_res["human_takeover_points"]) >= 1, "refused result must report human_takeover_points")

        # Case B: Dynamic JSON Schema output_contract with custom status enum & extra field
        dyn_in = tmp_path / "dyn_in"
        dyn_work = tmp_path / "dyn_work"
        dyn_out = tmp_path / "dyn_out"
        dyn_in.mkdir()
        contract_case = {
            "case_id": "dynamic-contract-case",
            "output_contract": {
                "type": "object",
                "required": [
                    "case_id",
                    "status",
                    "assertions",
                    "provenance_records",
                    "trig_output",
                    "source_metadata",
                    "custom_reviewer_note",
                ],
                "properties": {
                    "status": {"enum": ["success", "partial", "unable_to_determine", "refused"]},
                    "custom_reviewer_note": {"type": "string"},
                },
            },
        }
        (dyn_in / "case.json").write_text(json.dumps(contract_case), encoding="utf-8")
        (dyn_in / "study.txt").write_text(
            "Title: Solar Cell Passivation\nYear: 2025\n\nSurface passivation improved power conversion efficiency from 21.0% to 24.3% (p < 0.001).\n",
            encoding="utf-8",
        )
        rc, _, _ = run_studio(["prep", "--input-dir", str(dyn_in), "--work-dir", str(dyn_work)])
        assert_true(rc == 0, "dynamic contract prep failed")

        dyn_draft = {
            "summary": "Passivation improves solar cell efficiency.",
            "claims": [
                {
                    "claim_id": "C001",
                    "statement": "Surface passivation improves power conversion efficiency from 21.0% to 24.3%.",
                    "subject": "surface passivation",
                    "predicate": "improves",
                    "object": "power conversion efficiency (from 21.0% to 24.3%)",
                    "conditions": ["p < 0.001"],
                    "evidence_level": "direct_evidence",
                    "confidence": "high",
                    "confidence_rationale": "Direct quantitative efficiency gain with p < 0.001.",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "paragraph_id": "S1:P002",
                            "quote": "Surface passivation improved power conversion efficiency from 21.0% to 24.3% (p < 0.001).",
                            "page": None,
                        }
                    ],
                }
            ],
        }
        dp = dyn_work / "draft.json"
        dp.write_text(json.dumps(dyn_draft, ensure_ascii=False, indent=2), encoding="utf-8")

        # Without custom_reviewer_note, final must flag MISSING_CONTRACT_FIELD
        rc_miss, out_miss, _ = run_studio(["build", "--work-dir", str(dyn_work), "--out-dir", str(dyn_out), "--draft", str(dp), "--mode", "final"])
        assert_true(rc_miss == 2, f"missing contract field should fail final mode, got {rc_miss}")
        miss_codes = {f["code"] for f in json.loads(out_miss)["actionable_fixes"]}
        assert_true("MISSING_CONTRACT_FIELD" in miss_codes, f"expected MISSING_CONTRACT_FIELD, got {miss_codes}")

        # Supply custom_reviewer_note via --extra-fields -> must pass & map status='success'
        ef_path = dyn_work / "extra.json"
        ef_path.write_text(json.dumps({"custom_reviewer_note": "Checked against S1:P002"}), encoding="utf-8")
        rc_ok, out_ok, _ = run_studio([
            "build", "--work-dir", str(dyn_work), "--out-dir", str(dyn_out),
            "--draft", str(dp), "--extra-fields", str(ef_path), "--mode", "final"
        ])
        assert_true(rc_ok == 0, f"dynamic contract with extra-fields failed: {out_ok}")
        final_res = json.loads((dyn_out / "result.json").read_text(encoding="utf-8"))
        assert_true(final_res["status"] == "success", f"expected mapped enum status='success', got {final_res['status']}")
        for req_k in contract_case["output_contract"]["required"]:
            assert_true(req_k in final_res and final_res[req_k] is not None, f"missing required contract field '{req_k}'")

        return {"refused_status": refused_res["status"], "mapped_status": final_res["status"]}


def test_submission_package_hygiene() -> Dict[str, Any]:
    files: List[Path] = []
    total_bytes = 0
    secret_re = re.compile(r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{20,})")

    for root, dirs, fnames in os.walk(SKILL_ROOT):
        for d in dirs:
            dp = Path(root) / d
            assert_true(not dp.is_symlink(), f"symlink directory forbidden: {dp}")
            assert_true(d != "__pycache__", f"__pycache__ directory must not exist in submission: {dp}")
        for fn in fnames:
            fp = Path(root) / fn
            assert_true(not fp.is_symlink(), f"symlink file forbidden: {fp}")
            size = fp.stat().st_size
            assert_true(size <= 500 * 1024, f"file exceeds 500KB limit: {fp} ({size} bytes)")
            total_bytes += size
            raw = fp.read_bytes()
            assert_true(b"\x00" not in raw, f"binary NUL byte detected in {fp}")
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise AssertionError(f"non-UTF-8 file forbidden: {fp}: {exc}") from exc
            if fp.name != "self_test.py":
                assert_true(not secret_re.search(txt), f"potential secret/credential detected in {fp}")
            files.append(fp)

    assert_true(len(files) <= 50, f"too many files ({len(files)} > 50)")
    assert_true(total_bytes <= 2 * 1024 * 1024, f"total size exceeds 2MB ({total_bytes} bytes)")

    # SKILL.md checks
    skill_lines = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert_true(90 <= len(skill_lines) <= 125, f"SKILL.md line count {len(skill_lines)} outside 90-125")
    skill_txt = "\n".join(skill_lines)
    assert_true(skill_txt.startswith("---\nname:"), "SKILL.md missing YAML frontmatter")
    assert_true("Use when:" in skill_txt and "NOT for:" in skill_txt, "SKILL.md description must include Use when: and NOT for:")

    # references/schema.md checks
    schema_lines = (SKILL_ROOT / "references" / "schema.md").read_text(encoding="utf-8").splitlines()
    assert_true(40 <= len(schema_lines) <= 70, f"references/schema.md line count {len(schema_lines)} outside 40-70")

    # GITHUB_URL.txt checks
    gh_lines = [l.strip() for l in (SKILL_ROOT / "GITHUB_URL.txt").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert_true(
        len(gh_lines) >= 2
        and gh_lines[0] == "https://github.com/17-xvii/bistu-ai4s-skills/tree/main/09-nanopublication"
        and gh_lines[1] == "SKILL.md",
        f"GITHUB_URL.txt format invalid: {gh_lines}",
    )

    # SUBMISSION.md checks
    sub_txt = (SKILL_ROOT / "SUBMISSION.md").read_text(encoding="utf-8")
    for heading in ("好任务", "好作品", "好效果"):
        assert_true(heading in sub_txt, f"SUBMISSION.md missing required section '{heading}'")

    return {
        "file_count": len(files),
        "total_bytes": total_bytes,
        "skill_md_lines": len(skill_lines),
        "schema_md_lines": len(schema_lines),
    }


def main() -> int:
    tests = [
        ("1_positive_minimal_example", test_positive_minimal_example),
        ("2_jats_xml_unicode_pages", test_jats_xml_and_scientific_unicode_and_pages),
        ("3_adversarial_guardrails", test_adversarial_guardrails),
        ("4_degradation_and_dynamic_contract", test_degradation_and_dynamic_contract),
        ("5_submission_package_hygiene", test_submission_package_hygiene),
    ]
    report: Dict[str, Any] = {}
    for name, fn in tests:
        res = fn()
        report[name] = {"status": "PASS", "details": res}
        print(f"[PASS] {name}: {json.dumps(res, ensure_ascii=False)}")
    print(json.dumps({"all_passed": True, "summary": report}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
