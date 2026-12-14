# Draft JSON Schema & Controlled Labels

Edit `/app/work/draft.template.json` and save to `/app/work/draft.json` before invoking `build`.

## Top-Level `draft.json` Fields

```json
{
  "case_id": "case-01",
  "target_style": "gbt7714-2015",
  "marker_style": "bracket",
  "compress_ranges": true,
  "reference_section_heading": "## 参考文献",
  "legacy_ref_map": { "old_token_or_num": "canonical_id" },
  "manual_merges": [
    { "record_ids": ["src_a_001", "src_b_002"], "reason": "中英文双语同篇文献（bilingual）" }
  ],
  "edit_operations": [
    { "action": "insert_citation", "anchor_text": "exact phrase", "position": "after", "canonical_ids": ["cid1"], "reason": "add missing source" },
    { "action": "move_citation", "remove_text": "[2]", "target_anchor": "specific claim clause", "canonical_ids": ["cid2"], "reason": "move from paragraph end to claim" },
    { "action": "replace_citation", "target_text": "\\cite{old}", "canonical_ids": ["cid1", "cid2"], "reason": "replace merged keys" },
    { "action": "remove_citation", "target_text": "[9]", "reason": "remove unsupported citation" }
  ],
  "claim_citation_checks": [
    {
      "location": "line 12 (body)",
      "claim_text": "Exact or excerpted claim sentence from manuscript",
      "cited_canonical_ids": ["cid1"],
      "alignment_status": "supported",
      "evidence_basis": "Matches canonical title/abstract: ..."
    }
  ],
  "manual_review_items": ["Missing DOI in cid3; verify manually."],
  "uncertainty": ["Parse warning or unresolved ambiguity."],
  "summary": "Concise summary of actions, sync results, and verification."
}
```

## Controlled Vocabularies

- `target_style`: `gbt7714-2015` | `gbt7714_numeric` | `gbt7714_author_year` | `apa7` | `numeric` | `footnote`
- `marker_style`: `bracket` (`[1]`) | `superscript` (`^[1]^`) | `author_year` (`(Author, 2024)`) | `footnote` (`[^1]`)
- `edit_operations[].action`: `insert_citation` | `replace_citation` | `replace_text` | `remove_citation` | `move_citation`
- `claim_citation_checks[].alignment_status`:
  - `supported`: Cited title/abstract/metadata directly supports the claim.
  - `partially_supported`: Related topic, but scope/metric differs or needs qualification.
  - `mismatch`: Cited work contradicts or does not support the claim (auto-flagged in `manual_review_items`).
  - `insufficient_metadata`: Only title/sparse metadata available; cannot confirm full claim.
  - `needs_citation`: Uncited factual claim needing a source or author confirmation.
- `result.json` `status`: `completed` | `partial` | `refused` (auto-mapped to `output_contract.status` enum if defined).

## Blocking Gates & Exception Degradation Rules

- **Zero Fabrication**: Unknown `canonical_id`, invented DOI/year via `metadata_overrides`, or `added_references` triggers `fabricated_reference` / `metadata_tampering` and blocks `--mode final` (exit code `2`).
- **Anti-False-Merge Guard**: `manual_merges` targeting a `do_not_merge` pair (same author, distinct works or conflicting DOIs) is blocked with `erroneous_merge_detected` unless DOIs match or explicit bilingual edition evidence is valid without conflicting DOIs.
- **Bidirectional Sync**: Any unresolved marker (`dangling_citations`) or non-contiguous `1..N` numbering blocks `--mode final`. Uncited entries are preserved in `uncited_entries`, never silently mixed into `1..N`.
- **Empty / Corrupt Inputs**: Empty `/input` produces `status: "refused"`; missing bibliography or malformed files preserve parseable data, log `parse_warnings` into `uncertainty`, and degrade honestly to `status: "partial"`.
