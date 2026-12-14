# Draft Schema & Controlled Vocabularies (`references/schema.md`)

## 1. Draft JSON Top-Level Structure (`/app/work/draft.json`)

```json
{
  "case_id": "<from case_brief.json>",
  "status_override": null,
  "papers": [
    {
      "source_id": "S1",
      "title": "<paper title>",
      "section_summaries": [
        {
          "section_id": "S1-SEC01",
          "section_title": "<native heading>",
          "section_order": 1,
          "argument_role": "opening | problem | method | evidence | synthesis | limitation",
          "transition_from_prev": null,
          "purpose": "<concise purpose grounded in section>",
          "key_points": ["<grounded claim or method point>"],
          "evidence": [{"source_id": "S1", "paragraph_id": "S1-P001", "quote": "<verbatim>", "page_number": null}]
        }
      ],
      "paper_card": {
        "research_question": {"status": "reported", "summary": "...", "verification_tier": "machine_verifiable", "evidence": []},
        "data_and_samples": {"status": "reported", "summary": "...", "verification_tier": "machine_verifiable", "evidence": []},
        "methods_and_preconditions": {
          "status": "reported", "summary": "...", "method": "...",
          "preconditions": ["<explicit scope/assumption under which conclusions hold>"],
          "verification_tier": "machine_verifiable", "evidence": []
        },
        "main_findings": {"status": "reported", "summary": "...", "verification_tier": "machine_verifiable", "evidence": []},
        "conclusions": {"status": "reported", "summary": "...", "verification_tier": "human_review_required", "review_reason": "...", "evidence": []},
        "limitations_and_unreported": {"status": "partially_reported", "summary": "...", "verification_tier": "human_review_required", "review_reason": "...", "evidence": []}
      }
    }
  ],
  "terminology_glossary": [
    {"canonical_term": "<full term>", "abbreviations": ["<ABBR>"], "aliases": [], "definition": "...", "evidence": []}
  ],
  "knowledge_items": [
    {
      "item_id": "K001", "source_id": "S1", "item_type": "finding",
      "canonical_term": "<normalized term>", "aliases": [], "statement": "<atomic retrievable note>",
      "tags": ["<tag>"], "verification_tier": "machine_verifiable", "review_reason": null, "evidence": []
    }
  ],
  "unreported_and_uncertainties": [{"type": "unreported_detail", "source_id": "S1", "detail": "..."}],
  "extra_contract_fields": {}
}
```

## 2. Controlled Enums

- **`paper_card.<field>.status`**: `reported` | `partially_reported` | `not_reported` | `uncertain`. Reported fields require >=1 verified `evidence` anchor; `not_reported` / `uncertain` fields are auto-queued for human confirmation.
- **`knowledge_items[].item_type`**: `concept` | `variable` | `method` | `precondition` | `finding` | `conclusion` | `limitation`.
- **`verification_tier`**:
  - `machine_verifiable`: Direct factual numbers, sample sizes, explicit formulas/definitions, and verbatim quotes checkable by script.
  - `human_review_required`: Cross-paragraph inference, external validity/precondition generalization, conflict arbitration, OCR/two-column verification, or visual figure readings when image pixels are missing (requires non-empty `review_reason`).
- **Evidence Anchor Fields**: `source_id`, `paragraph_id`, `quote` (verbatim >=4 chars; script backfills `char_span`, `matched_verbatim`, `section_id`, `section_title`), `page_number` (`null` whenever `has_pdf_page_numbers == false`).

## 3. Degradation & Status Mapping Rules

| Condition | Canonical Status | Action |
|---|---|---|
| Clean draft & zero blockers (`--mode final`) | `success` | Mapped to `output_contract` status enum (e.g., `completed`/`ok`/`success`). |
| Early checkpoint (`--mode draft`), scanned/two-column PDF, or unresolved blockers | `partial` | Honest partial delivery + `actionable_fixes` + `manual_takeover_points`. |
| Missing/insufficient evidence across source | `unverifiable` | Explain exact missing facts without fabricating claims. |
| Empty, corrupted, or encrypted unreadable input | `refused` | Run `build --mode final` directly; report exact input blocker and takeover point. |
