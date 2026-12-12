# Indian annotation methodology — change log

All entries are **PROPOSED — NOT ADOPTED** unless marked ADOPTED. Originals are never edited:
- `OLD:indian/reports/mygov_annotation_codebook_v1.md`
- `OLD:indian/reports/tweets_annotation_guidelines_v1.md`

## 2026-11-14 — MyGov codebook v1 → PROPOSED v2

| Change | Rationale | Decision |
|---|---|---|
| `Mixed` removed; mixed positions resolved by the commenter's framing, otherwise `Unclear / MIXED` | Matches the four-class project objective | D1 |
| Off-topic moved from `Neutral` to `exclusion_code = OFF_TOPIC` | Separates topic relevance from stance | D2 |
| New exclusion codes `NON_SUBSTANTIVE`, `ATTACHMENT_ONLY`, `UNREADABLE`, `WITHHELD_PRIVACY` | Takes comprehension and access failures out of `Unclear` | D2 |
| `Unclear` requires one of 6 `unclear_reason` values | Makes the residual class analysable | — |
| Language skill becomes `needs_review = LANGUAGE` (reassign), not `Unclear` | Labels must not depend on who reads the comment | — |
| New rules: constructive amendments, conditionals, sarcasm, distrust, missing context, ambiguous target, negation | These cases were missing in v1 | — |
| Added `confidence` (1–3) **and** a separate `needs_review` + reason | Borderline cases must be findable; review requests must not distort confidence | — |
| One item per normalised duplicate group; member IDs kept | Avoids duplicate annotation and split leakage | D3 |
| `sentiment` removed from the stance batch | Avoids anchoring and later misuse as stance | D4 |
| `evidence_span` replaced by a non-verbatim `rationale` | Privacy | — |
| Agreement reporting extended to per-class agreement and the Neutral/Unclear/OFF_TOPIC confusion | Overall kappa hides failure on rare classes | — |

## 2026-11-14 — Tweets

| Change | Rationale | Decision |
|---|---|---|
| New PROPOSED tweet **stance** guide v1. The v1 sentiment guidelines are kept, unchanged, for sentiment only. | No tweet stance methodology existed | D5 |
| Required `stance_target`; tweets about a person or party only are `OFF_TOPIC` for this task | Stance needs a policy, proposal, initiative or issue target | D5 |
| Sampling plan v2 PROPOSED: locked test unchanged; 13 leaking or duplicate train/dev rows replaced | Removes author, text and near-duplicate leakage | D7 (adopt v2 plan) |

## 2026-11-25 — MyGov codebook v2: post-pilot revision (PROPOSED)

The revision is based on the 49-item pilot (κ = 0.576, 95% CI 0.374–0.759, 13 disagreements; `reports/INTER_ANNOTATOR_AGREEMENT_MYGOV_PILOT_49.md`).
- **New documents:** `STANCE_CODEBOOK_v2.md`, `STANCE_DECISION_TREE_v2.md`, `ANNOTATOR_QUICK_REFERENCE_v2.md`, `STANCE_CODEBOOK_v2_EXAMPLES.csv` (49 synthetic examples).
- **Evidence and rationale:** `reports/ANNOTATION_PROTOCOL_REVISION_v2.md`.
- **The 14 Nov documents are kept unchanged**, apart from a one-line "superseded on adoption" banner.
- **The pilot labels and the agreement report are unchanged.**

| Change | Rationale | Decision |
|---|---|---|
| **Verdict test (V2-R2).** Only stance acts and judgments of the proposal's overall worth or effect set the stance. Amendable remarks (clause, wording, scope or implementation criticism; suggestions; requests; concerns) do not. Replaces 14 Nov rule R1 ("criticism + fix → Support"). | Support↔Neutral (5) and Unclear↔Support (5) were the largest disagreement patterns; R1 required inferring that a suggestion "keeps the licence". | D9 |
| **Target levels (V2-R1).** Draft level outranks aim level; part-level remarks never set the stance. | Makes mixed praise/criticism decidable | D9 |
| **Conditions decided from the comment's own wording (V2-R5).** Safeguard → direction; acceptance withheld until a change, or rejection "in its present form" → Oppose; condition left open → `CONDITIONAL_UNRESOLVED`. Replaces R4–R6, which needed knowledge of the draft. | Annotators may know the draft to different degrees | D10 |
| **New explicit rules:** explicitness (V2-R3), questions (V2-R6), hedges and indecision (V2-R7), language without a verdict (V2-R8), short reactions (V2-R9), truncation inside a contrast clause (V2-R10), irony cue required (V2-R11) | The 14 Nov rules did not cover these cases | — |
| **Deterministic decision tree Q1–Q10,** mirrored in `ml/indian_stance/stance_decision_tree.py` and tested on all 56 routes | Every combination of answers must give exactly one label | — |
| **Validator:** a rationale is required for **every** annotated row | The codebook now requires it for every label; also needed for adjudication | Effective now |
| **Validator:** a LANGUAGE deferral (no stance, no exclusion, `needs_review = yes / LANGUAGE`, rationale, blank confidence) is **valid** and is not counted as an annotation | The 14 Nov guide prescribed this, but the validator rejected it (an inconsistency) | Effective now |
| **Procedure P1–P12:** same approved text for both annotators, annotator IDs on every row, no outside lookup, rule questions answered in writing to both annotators | The pilot files recorded no annotator identity | — |
| **Unchanged:** the four stance labels, six unclear reasons, five exclusion codes, the stance target, the sheet fields, D1–D4 | — | — |

## Pending decisions

D1–D5 are described in `INDIAN_STANCE_CODEBOOK_REVIEW.md`. In addition:
- **D6:** adopt the v2 codebook. The proposal to adopt is now the 2026-11-25 post-pilot revision.
- **D7:** adopt the v2 tweet plan;
- **D8:** what to do about the duplicate pair inside the locked test.
- **D9:** confirm the verdict test (V2-R2, with V2-R1), or keep the 14 Nov rule R1 that a constructive amendment is Support.
- **D10:** confirm text-only conditions (V2-R5), or provide annotators with a verified fact sheet of the official 2016 draft.
- **D11:** design and acceptance criterion for the second pilot on fresh items.
- **D12:** how the 49 pilot items enter the final dataset (re-annotation, adjudication under v2, or exclusion).
