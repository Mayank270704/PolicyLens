# Annotation protocol revision v2 — MyGov stance (after the 49-item pilot)

**Status: PROPOSED.** Nothing is adopted until decision D6, and D9–D12 below, are taken.
- No annotation file, pilot label or historical result was changed.
- No label was generated for a real comment.
- No model was trained.

**For:** the researcher, the second annotator, the adjudicator and the mentor reviewing the protocol.

**New documents:**
- [STANCE_CODEBOOK_v2.md](../docs/annotation/STANCE_CODEBOOK_v2.md)
- [STANCE_DECISION_TREE_v2.md](../docs/annotation/STANCE_DECISION_TREE_v2.md)
- [ANNOTATOR_QUICK_REFERENCE_v2.md](../docs/annotation/ANNOTATOR_QUICK_REFERENCE_v2.md)
- [STANCE_CODEBOOK_v2_EXAMPLES.csv](../docs/annotation/STANCE_CODEBOOK_v2_EXAMPLES.csv), with 49 synthetic examples

## Summary

- **The pilot did not establish adequate reliability.** κ = 0.576, with a 95% CI of 0.374–0.759. That interval spans the project's 0.6 rule of thumb, and the point estimate is below it.
- **The weak point is Support.** Its boundaries with Unclear and Neutral account for most disagreements.
- **One central change.** The **verdict test**: only a verdict on the proposal sets the stance, and remarks an amendment could meet do not.
- **Supporting changes:**
  - conditions are decided from the comment's own wording;
  - explicit rules for questions, hedges, short reactions, truncation and irony;
  - a ten-question deterministic decision tree that the test suite checks.
- **Unchanged:** the four stance labels, the six unclear reasons, the five exclusion codes, the stance target and the sheet fields.
- **Next steps:**
  1. Take decisions D9–D12.
  2. Adjudicate the 13 pilot disagreements under v2, to check that v2 decides them.
  3. Run a second pilot on **fresh** items.

## 1. Evidence from the pilot

Source: [INTER_ANNOTATOR_AGREEMENT_MYGOV_PILOT_49.md](INTER_ANNOTATOR_AGREEMENT_MYGOV_PILOT_49.md). That report and the input files are unchanged.

| Measure | Value |
|---|---|
| Items | 49 |
| Observed agreement | 0.735 (36/49) |
| Chance agreement | 0.375 |
| Cohen's κ | **0.576** (moderate) |
| 95% CI (bootstrap) | **0.374 to 0.759** |
| Highest κ possible, given each annotator's label frequencies | 0.804 |
| Disagreements | 13 |

| Class | A count | B count | Specific agreement |
|---|---|---|---|
| Support | 24 | 29 | 0.792 |
| Oppose | 3 | 2 | 0.400 |
| Neutral | 8 | 9 | 0.588 |
| Unclear | 14 | 9 | 0.783 |

| A said → B said | Items |
|---|---|
| Unclear → Support | 5 |
| Neutral → Support | 3 |
| Support → Neutral | 2 |
| Oppose → Neutral | 2 |
| Support → Oppose | 1 |

**What the pattern shows:**
1. **Support is involved in 11 of the 13 disagreements.** Its two boundaries, with Unclear and with Neutral, are the main problem.
2. **A's Unclear is broader than B's.** B used Unclear only where A also did (Unclear precision 1.000 with A as the reference). Five of A's 14 Unclear items were Support for B.
3. **The Support/Neutral confusion runs both ways** (3 and 2). That points to an unclear boundary, not one annotator's bias.
4. **Oppose is rare** (3 and 2 uses), and two of A's three Oppose items were Neutral for B. That is the "criticism versus opposition" boundary.
5. **At least 6 of the 13 disagreements follow from the label frequencies alone**: B used Support more often and Unclear less often.

## 2. Diagnosis: which rules left room for two readings

> **Limitation.** The comment texts were **not** examined for this revision; it works from the aggregate pattern and the 14 Nov rules. Each link below is a hypothesis, to be tested at adjudication (§6.1).

| Pattern | 14 Nov rule that left room | Why two readings were possible |
|---|---|---|
| A Unclear vs B Support (5) | **R2/R3** (mixed), **R4–R6** (conditionals); no rule for hedges | Praise plus criticism could be read as mixed. Whether a condition was "core", "minor" or "already met" needed knowledge of the draft. Hedged support had no rule. |
| Support vs Neutral (5) | **R1** ("criticism + fix → Support") and the Neutral definition ("suggestions that propose nothing evaluative") | Whether a suggestion "keeps the licence", or "proposes something evaluative", had to be inferred |
| A Oppose vs B Neutral (2) | The Oppose definition beside v1's "criticism is not opposition" | Strong criticism can be read as rejection or as an amendment request |
| A Support vs B Oppose (1) | — | A single item; adjudication will show the cause |

## 3. Rule changes (14 Nov proposal → v2)

| # | Boundary | 14 Nov rule | v2 rule | Why | Pilot pattern targeted |
|---|---|---|---|---|---|
| C1 | Support/Neutral, Oppose/Neutral | **R1**: clause criticism plus an improvement request, "keeping the licence" → Support. Neutral = "suggestions that propose nothing evaluative". | **V2-R2 verdict test.** Only stance acts, and judgments of the proposal's worth or effect, set the stance. Suggestions, requests, concerns and clause criticism without a verdict → Neutral; alongside a verdict, the verdict decides. | Replaces an inference with an observable cue. The amendment detail is still recorded in `requested_action`, `concern_type` and `clause_referenced`. | Support↔Neutral (5), Oppose→Neutral (2) |
| C2 | Levels | Target defined, but no precedence rule | **V2-R1.** Draft level > aim level; part-level remarks never set the stance. | Makes "good idea, but this licence harms X" decidable | Unclear→Support (5) |
| C3 | Mixed | **R2/R3**: overall verdict, minor framing or dismissal decides; otherwise MIXED | **V2-R4.** The same signals, but only verdicts count. Amendable remarks never create Mixed; intensity, order and length never decide. | Praise plus clause criticism was readable as mixed | Unclear→Support (5) |
| C4 | Conditions | **R4–R6**: core objection → Oppose; minor or "already met" → direction; unknown → CONDITIONAL. This needed knowledge of the draft. | **V2-R5.** Decided from the comment's wording alone. A safeguard keeps the direction. Acceptance withheld until a change, or rejection "in its present form" → Oppose. A condition left open → CONDITIONAL_UNRESOLVED. | Annotators may know the draft to different degrees | Unclear→Support (5) |
| C5 | Explicitness | — | **V2-R3.** The verdict must be expressed by the comment itself; never inferred from outside knowledge or motive. | Makes "would have to guess" decidable (→ Neutral) | Support↔Neutral |
| C6 | Questions | v1: "Neutral unless worded as a position" | **V2-R6.** A genuine question is not a verdict; a rhetorical question counts as the statement it implies. | Defines "worded as a position" | — |
| C7 | Uncertainty | — | **V2-R7.** Hedges keep the direction (lower confidence). "Can't decide" with a verdict → MIXED; without one → Neutral. | Hedged support was readable as Unclear | Unclear→Support (5) |
| C8 | Positive language | Generic praise of government → Neutral; R9 distrust → Neutral | **V2-R8.** Thanks, remarks about the consultation or website, general data remarks and distrust are not verdicts. | Keeps polite or process praise out of Support | Neutral→Support (3) |
| C9 | Short reactions | `NON_SUBSTANTIVE` for "ok", "+1", "agreed" | **V2-R9.** A short evaluative reaction ("Excellent!") is a verdict, with confidence ≤ 2; acknowledgements stay `NON_SUBSTANTIVE`. | The rules did not say what to do with "Excellent!" | Support↔Neutral |
| C10 | Truncation and irony | R11 (label the visible position); R7/R8 | **V2-R10:** also `TRUNCATED` inside a contrast clause. **V2-R11:** irony requires a cue in the comment itself. | 47 of the 541 items may be truncated; "is it sarcastic?" was unbounded | — |
| C11 | Recording | Rationale required for Oppose, Unclear, exclusions and `needs_review`. The language deferral was prescribed but the validator rejected it. | Rationale for **every** item (enforced). The LANGUAGE deferral is accepted by the validator and not counted as an annotation. **P1–P12** procedure. | Adjudication needs a reason for each label; this also fixes the inconsistency | The pilot files recorded no rationale, confidence or annotator ID |

**The decision tree** (Q1–Q10) puts the rules in one order. Every combination of answers gives exactly one outcome (§5).

## 4. What did not change

- **The four stance labels:** Support, Oppose, Neutral, Unclear. No fifth class.
- **The six unclear reasons and five exclusion codes.**
- **The stance target:** `GODL_INDIA_DRAFT_2016`.
- **The sheet fields.**
- **Earlier decisions:** D1 (four classes), D2 (off-topic as an exclusion), D3 (one item per duplicate group), D4 (no sentiment field). D5, D7 and D8 concern tweets and are not affected; D6 remains the adoption decision. The decision-by-decision mapping is in codebook §11.
- **Confidence and `needs_review` stay separate.** v2 adds only that `BORDERLINE` should be set whenever confidence is 1.

## 5. Validation of the revision

| Check | Result |
|---|---|
| **Decision tree** (`ml/indian_stance/stance_decision_tree.py`) | 56 routes, each ending in exactly one valid outcome. 15 distinct outcomes: the 4 labels with all 6 unclear reasons, the 5 exclusion codes, and the language deferral. The validator accepts every one. |
| **Synthetic examples** | 49 examples: Support 12, Oppose 10, Neutral 11, Unclear 9, exclusions and deferral 7. Every example reaches its stated label through the tree; every class has at least 5; every unclear reason and exclusion code has at least one. |
| **No reproduction of real comments** (local check against all 550 MyGov comments, counts only) | **Examples:** the longest shared run is 5 words (a formulaic opening in EX-U07). No run of 6 or more; no example matches or sits inside a real comment. **Quoted phrases in the documents (65):** the longest shared run is 3 words; the only phrase found whole inside a real comment is "as long as". |
| **Documents match the code** | The example tables and the question table are generated from the CSV and the code, and a test fails if they go stale |
| **Tests** | `tests/unit/test_stance_codebook_v2.py`: 77 tests, including cross-document checks (rule IDs, the D1–D8 mapping, the decision register). `tests/unit/test_indian_data_prep.py`: 1 validator case updated, 5 added. Full suite: see §9. |
| **Original files unchanged** | 20 files were hashed before and after the revision, including the two pilot label files (`074255eb…`, `f64ab054…`), all batch sheets (`478c3fec…`) and the agreement report (`00b46700…`). Results in §9. |

## 6. Next steps

### 6.1 Adjudicate the 13 pilot disagreements under v2

This is human work, done with the approved texts.

1. For each of the 13 items, record:
   - the v2 tree route;
   - the rule that decides it;
   - whether v2 decides it at all.
2. Any case v2 cannot decide is a `GUIDELINE_GAP`. Revise the rule and log it before pilot 2.
3. Keep the original pilot labels unchanged. Record adjudications in a separate file.

### 6.2 Second pilot on fresh items

- Use items **not seen in the pilot**, for example batch `main_01` (100 items). The 49 pilot items informed the revision, so re-scoring them would overstate v2's reliability.
- **Prerequisites:**
  - the ethics record;
  - the date of the MyGov email;
  - steward approval of the batch;
  - decisions D6 and D9–D11.
- **Procedure:** both annotators work independently (P1–P12), with recorded IDs, on the same approved text. Then run `python -m ml.indian_stance.agreement measure`.

**Expected precision.** These are approximate 95% half-widths, using Cohen's large-sample standard error at the pilot's observed and chance agreement. At n = 49 the approximation gives ±0.198; the bootstrap gave −0.20/+0.18.

| Fresh items | ±95% half-width for κ | κ needed for the lower bound to reach 0.60 | κ needed for the lower bound to reach 0.40 |
|---|---|---|---|
| 100 | 0.138 | ≈ 0.72 | ≈ 0.54 |
| 150 | 0.113 | ≈ 0.70 | ≈ 0.52 |
| 200 | 0.098 | ≈ 0.69 | ≈ 0.50 |
| 300 | 0.080 | ≈ 0.67 | — |

**Proposed acceptance criterion (D11), for at least 100 fresh items:**
- the point estimate is κ ≥ 0.60;
- the lower 95% bound is ≥ 0.40;
- specific agreement is at least 0.60 for Support, Neutral and Unclear;
- Oppose is reported with its counts, as it is too rare to estimate.

If the point estimate is below 0.60, revise the rules and re-pilot on another fresh batch.

## 7. Decisions requested

| ID | Decision | Recommendation |
|---|---|---|
| D6 | Adopt the post-pilot codebook v2 | After D9–D11 |
| D9 | The verdict test (V2-R2, with V2-R1), or keep 14 Nov R1 (a constructive amendment counts as Support) | Adopt the verdict test for pilot 2. It replaces the most inference-dependent rule and keeps amendment detail in the secondary fields. Reconsider if Neutral swallows most comments (RQ1). |
| D10 | Text-only conditions (V2-R5), or a verified fact sheet of the official 2016 draft for resolving conditions | Text-only for pilot 2. The official draft text is not in the workspace and would have to be obtained and verified first (RQ4). |
| D11 | Pilot-2 sample and acceptance criterion | At least 100 fresh items (`main_01`) with the criterion in §6.2 |
| D12 | How the 49 pilot items enter the final dataset | Leave them out of evaluation (`--exclude-phase pilot_50`). They were labelled under the old rules, before steward approval and ethics, without recorded annotator IDs. Include them later only if they are annotated again under v2 by annotators who have not seen them. |

## 8. Unresolved research questions

| # | Question |
|---|---|
| RQ1 | **Does the verdict test make Neutral too large?** Many consultation comments are detailed suggestions. Measure the class distribution in pilot 2; the secondary fields keep the amendment information either way. |
| RQ2 | **Is the aim level an inference too far?** Counting "opening government data is the right thing to do" as Support when there is no draft-level verdict may go too far. |
| RQ3 | **Does the Q10 cue separate the cases reliably?** The test is "worded as a change" (`fails_as_written`) versus "status left open" (`status_unknown`). Check it at adjudication and in pilot 2. |
| RQ4 | **Should conditions be resolved against the draft?** That needs the official 2016 draft text and a verified fact sheet (D10). |
| RQ5 | **Who were annotators A and B, and were they independent and blind?** Neither pilot file records annotator identity. If one person produced both label sets, κ = 0.576 measures that person's consistency, not agreement between annotators. |
| RQ6 | **How rare is Oppose?** It was about 4–6% in the pilot. Per-class reliability for Oppose cannot be estimated from 100 items. Consider reporting exact counts, or double-annotating more Oppose candidates after the main batches. |
| RQ7 | **How many items will be TRUNCATED?** 47 of the 541 items may be cut off at the platform's length limit, and the full text is not in the saved pages. |
| RQ8 | **Who annotates the Hindi and mixed-script items?** There are 14 Devanagari items in the corpus. Both annotators must be able to read them, or deferrals will leave them single-annotated. |
| RQ9 | **Should the validator require `needs_review = yes` whenever confidence is 1?** It is guidance only at present. |
| RQ10 | **Are the secondary fields reliable?** The agreement of `concern_type` and `requested_action` has not been measured. They now carry the amendment information that the verdict test removes from the stance label. |

## 9. Files, test results and integrity checks

**Created:**
- `docs/annotation/STANCE_CODEBOOK_v2.md`
- `docs/annotation/STANCE_DECISION_TREE_v2.md`
- `docs/annotation/ANNOTATOR_QUICK_REFERENCE_v2.md`
- `docs/annotation/STANCE_CODEBOOK_v2_EXAMPLES.csv`
- `reports/ANNOTATION_PROTOCOL_REVISION_v2.md`
- `ml/indian_stance/stance_decision_tree.py`
- `tests/unit/test_stance_codebook_v2.py`

**Modified:**
- `ml/indian_stance/annotation_schema.py`: rationale required for every label; LANGUAGE deferral.
- `ml/indian_stance/validate_annotations.py`: counts deferrals separately.
- `tests/unit/test_indian_data_prep.py`: 1 validator case updated for the rationale rule, 5 cases added.
- `docs/annotation/ANNOTATION_CHANGELOG.md`: new entry; pending decisions D9–D12.
- `docs/annotation/ANNOTATOR_DECISION_GUIDE.md` and `PROPOSED_INDIAN_STANCE_CODEBOOK_v2.md`: a one-line banner only; the content is preserved.
- `docs/annotation/INDIAN_ANNOTATION_INSTRUCTIONS.md` (step 2) and `docs/ML_TRAINING_GUIDE.md` (§3): pointers to v2.

**Not modified:**
- the two pilot label files;
- every annotation sheet and manifest;
- the agreement report;
- the OLD workspace and the source data.

**Results (final run, 2026-11-26):**

| Check | Result |
|---|---|
| `python -m pytest tests/unit/test_stance_codebook_v2.py` | 77 passed |
| Full suite: `python -m pytest tests -q -p no:cacheprovider -W ignore::DeprecationWarning` | **570 passed**, up from 488 before this revision |
| Protected files re-hashed after all changes | **20 checked: 0 changed, 0 missing, 0 new files in the annotation and steward folders** |
| Quoted phrases in this report and the changelog, checked against the real comments | Longest shared run: 3 words; none of 6 or more |
