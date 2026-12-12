# Proposed Stance Protocol Clarifications — v2 (for review)

**Status: PROPOSAL v2 — not adopted.** This version incorporates the first
review of
[`PROPOSED_STANCE_PROTOCOL_CLARIFICATIONS.md`](PROPOSED_STANCE_PROTOCOL_CLARIFICATIONS.md)
(v1). v1 is kept unchanged for the record.

Nothing here changes
[`STANCE_LABEL_DEFINITIONS.md`](STANCE_LABEL_DEFINITIONS.md),
[`STANCE_ANNOTATION_GUIDELINES.md`](STANCE_ANNOTATION_GUIDELINES.md),
[`SINGLE_ANNOTATOR_PROTOCOL.md`](SINGLE_ANNOTATOR_PROTOCOL.md), any annotation,
the annotation state, the repeat-annotation files, the splits, the models,
the code or the schemas. Those documents stay authoritative until a change
is formally adopted.

**Evidence source:** [`../experiments/LEVEL1_ERROR_ANALYSIS.md`](../experiments/LEVEL1_ERROR_ANALYSIS.md)
(train + validation only, n = 213). Counts quoted from it are analyst
groupings of annotator notes. They mark **candidates for review**, not
labels known to be wrong.

**Examples:** every example is hypothetical, written for this document, and
not taken from the annotation data.

## Decision status used in this document

| Status | Meaning |
|---|---|
| **APPROVED** | Formally adopted. **No item has this status yet.** |
| **REVIEWER-DIRECTED** | A position the reviewer instructed in the v2 review. Treated as settled for drafting, but adopted only with the rest of the proposal. |
| **RECOMMENDED** | The drafter's recommendation. Still an open decision. |

## Changes from v1

| # | Review feedback | Where addressed |
|---|---|---|
| 1 | Keep the four-class taxonomy; do not implement T1. | Taxonomy statement below; T1 reduced to a monitoring note. |
| 2 | Keep Decision B Option A, as a corpus-specific application of D4. | C4, C7. Option B removed from the operational rules. |
| 3 | Clarify scope, OFF_TOPIC and Neutral in C1. | C1. |
| 4 | Separate recommendations from bare topics, information requests and questions; punctuation or imperative grammar alone is not evidence. | C2, C3 boundary table. |
| 5 | Explain why unresolvable sarcasm gets confidence 1; define the needs-review flag without inventing a field. | C5, C9. |
| 6 | Note template: Label — rule code — evidence — reasoning. | C8. |
| 7 | Run the 38-item repeat pass under the original protocol first. | Adoption order. |
| 8 | v1 batch immutable; logged v2 re-review. | C10, adoption order. |
| 9 | Keep all open decisions and separate recommendations from approvals. | Status table above; decisions register. |

**Taxonomy (REVIEWER-DIRECTED):** the four stance classes Support / Oppose /
Neutral / Unclear and the four exclusion codes are preserved. No class is
added, removed or redefined.

---

## C1. Scope, OFF_TOPIC, Neutral and Unclear

**Ambiguity found.**
- Of 66 Unclear labels, the notes describe 22 as unconnected to open
  government and 35 as expressing no position. Only about 6 describe an
  unresolvable direction, and none explicitly describes balanced support
  and opposition (D5).
- The same "no position" wording appears in 21 of 45 Neutral notes.
- `OFF_TOPIC` was never used in the 250-row batch.

**Why it matters.** The same rationale produces different labels. The
Unclear class can't be analysed or learned when it mixes off-topic,
no-stance and genuinely ambiguous comments.

**Proposed operational rule** — apply in order, stopping at the first
match:

1. **Scope** is judged against the **stance target defined in C2**. It is
   not judged against the prompt's wording, and not against "government"
   in general.
2. **OFF_TOPIC:** the comment is about a subject outside the stance target.
   **Opinions about unrelated subjects are `OFF_TOPIC` however strongly
   they are expressed.** The strength of an opinion never brings an
   unrelated subject into scope.
3. **Support / Oppose:** in-scope content with a resolvable net direction
   toward the target. This includes recommendations (C3), implicit
   opposition (C4) and resolvable sarcasm (C5).
4. **Neutral:** **in-scope content without an evaluative stance.** For
   example: questions, information requests, facts, personal experience,
   event announcements, greetings, thanks, and bare in-scope topics.
5. **Unclear:** in-scope content that *contains* an evaluation that can't
   be resolved to one net direction. Exactly one sub-reason is recorded:
   - `U-MIXED`: D5, balanced or contradictory.
   - `U-TARGET`: D7, target or intent ambiguous, including unresolvable
     sarcasm.
   - `U-CONDITIONAL`: D3, the condition's resolution is unknown.
   - `U-CONTEXT`: a reply to content that isn't available.

Annotator test: *Is it in scope? Does it evaluate the target? Can that
evaluation be resolved?* If there is no evaluation, the label is Neutral,
never Unclear. If it's out of scope, it's `OFF_TOPIC`, never a stance.

**Hypothetical examples.**

| Comment | Outcome | Why |
|---|---|---|
| "Rural highways need far more snow clearing — it's shameful." (answering an open-government prompt) | `OFF_TOPIC` | A strong opinion on an unrelated subject. |
| "Is the open data portal updated weekly or monthly?" | Neutral | In scope, no evaluation. |
| "Publishing ministers' calendars builds trust, but it may put their safety at risk; I can't decide which matters more." | Unclear, `U-MIXED` | In scope; the evaluation can't be resolved. |

**Effect on labels.**
- **OFF_TOPIC:** starts being used. Excluded comments are **never converted
  into a stance**.
- **Neutral:** gains the in-scope no-evaluation comments.
- **Unclear:** narrows to the four sub-reasons.
- **Support / Oppose:** not changed by this rule alone.

## C2. Stance target and scope (Q8, Q18 and other broad prompts)

**Ambiguity found.**
- The corpus has no single policy document (protocol §1, §5).
- Broad prompts invite answers outside open government: Q8 "Did we miss
  anything?" is 22/43 Unclear, and Q18 asks about the respondent's
  expertise.
- The notes describe some answers as outside open government's scope, yet
  they were labelled Unclear.

**Why it matters.** Scope decides between `OFF_TOPIC` and every stance
label, so it needs a fixed definition that doesn't depend on the prompt.

**Proposed operational rule.**
- **The stance target** is the Government of Canada Open Government
  initiative. That means its commitments, plans and practices on
  transparency, open data, open information / access to information,
  financial transparency, accountability and public participation, **plus
  the engagement process itself** (the consultation, survey and events).
  Including the process is still open: see Open decision A.
- **In scope:** any subject *with an openness, transparency, accountability
  or participation angle*, even when the underlying programme's subject is
  not.
- **The prompt never decides scope.** It only tells the annotator what the
  comment is answering.
- **Q18 expertise statements** about in-scope topics are Neutral (no
  evaluation).
- **Recommendations are in scope only if their aim is in scope.** A
  constructive proposal on an unrelated subject is `OFF_TOPIC` (C1 step 2).

**Hypothetical examples.**

| Comment | Outcome | Why |
|---|---|---|
| Q8: "Raise the minimum wage." | `OFF_TOPIC` | No openness angle. |
| Q8: "Publish the evidence behind minimum-wage decisions." | Support (C3) | Openness angle; specific measure. |
| Q18: "I have taught information-management courses for years." | Neutral | In-scope personal information, no evaluation. |

**Effect on labels.** More `OFF_TOPIC`, fewer Unclear. Some topic-only
Support labels become candidates for Neutral or `OFF_TOPIC` on review.

## C3. Constructive recommendations vs bare topics, information requests and questions

**Ambiguity found.**
- 7 of 78 Support notes say support is "implied", sometimes from a bare
  topic name.
- Similar suggestions are labelled Neutral in some places and Support in
  others.
- Implicit-support comments were the largest model-error category (7
  comments).

**Why it matters.** Suggestions are the most common comment type, so this
is the biggest single Support/Neutral boundary.

**Proposed operational rule.**

- A **genuine constructive recommendation** → **Support**. It proposes a
  *specific in-scope measure or change* that would extend, restore, fund,
  speed up or improve openness, transparency, accountability or
  participation. Proposing to strengthen the initiative is a favourable
  direction toward it.
- A **bare topic** → **Neutral**. This is a noun phrase naming an in-scope
  subject with no proposed measure, even when answering a suggestion prompt
  (see Open decision C).
- An **information request** → **Neutral**. It asks for a fact, a document
  or a location, with no proposed measure.
- A **question** → **Neutral**, unless its content proposes a specific
  measure. A rhetorical "why not do X?" carries a recommendation, so its
  *content* is evaluated as a recommendation.
- **Grammar is not evidence of stance.** Neither the presence nor the
  absence of a question mark, and neither the imperative mood nor its
  absence, decides the label. An imperative can be an information request
  ("Explain the data policy"). A question can carry a recommendation.
  Decide from **what is being proposed or asked for**, not from the
  sentence form.

**Boundary examples (hypothetical).**

| Boundary | Comment | Outcome | Deciding evidence |
|---|---|---|---|
| Recommendation vs bare topic | "Post every contract amendment online within 30 days." | Support | A specific measure that extends transparency. |
| | "Contract amendments." (answering Q8) | Neutral | Names a topic; proposes nothing. |
| Recommendation vs information request | "Publish the dataset behind the annual housing report." | Support | Proposes a new disclosure. |
| | "Where can I find the dataset behind the housing report?" | Neutral | Asks where something is; proposes nothing. |
| Imperative but not a recommendation | "Tell me which office handles access requests." | Neutral | Imperative form, but an information request. |
| Recommendation vs question | "Why not livestream every committee meeting?" | Support | A rhetorical question proposing a measure. |
| | "Are committee meetings livestreamed?" | Neutral | A factual question. |
| Recommendation outside scope | "Build more public swimming pools." | `OFF_TOPIC` | Constructive, but no openness angle (C2). |
| "How to" question | "How could smaller agencies be encouraged to publish data?" | Neutral | Asks for methods, without stating a proposal. Becomes Support only if the comment also proposes or endorses a measure. |

**Effect on labels.**
- **Support:** consistent for genuine recommendations.
- **Neutral:** gains bare topics, information requests and plain
  questions.
- **OFF_TOPIC:** gains out-of-scope proposals.
- **Oppose / Unclear:** unaffected.

## C4. Implicit opposition, and the corpus-specific application of D4

**Ambiguity found.**
- Oppose comments missed by every model express opposition without
  opposition words: dismissal, claims that open government doesn't exist,
  contrast.
- Existing Oppose labels on comments that say government is not open enough
  sit uneasily with a literal reading of D4.

**Why it matters.** Oppose is the rarest class (24 of 213). Mislabelled or
inconsistently labelled Oppose examples cost the most.

**Decision B — Option A (REVIEWER-DIRECTED).**

> **Corpus-specific application of D4.** In this corpus, the stance target
> (C2) is the Open Government initiative *as delivered*. An evaluation that
> the initiative, or the government's openness, is absent, inadequate,
> failing or untrustworthy is therefore a net-unfavourable direction toward
> the target, and is labelled **Oppose** — even when the commenter values
> openness as a goal. D4's general rule (implementation concerns don't
> override an endorsed goal) still applies to a **constructive
> improvement** that does not assert failure. That is a C3 recommendation
> → **Support**.

Option B (complaints treated as Support through D4) was considered in v1
and is **not retained**.

**Proposed operational rule.**
- **Oppose** covers:
  - assertions that the initiative or government openness is absent,
    empty, failing or untrustworthy;
  - dismissal ("nothing will come of this");
  - calls to stop or remove an openness measure (see Open decision D);
  - resolvable sarcasm (C5).
- Record in the note: `implicit opposition (C4)` or `delivery criticism
  (C4, D4-corpus)`.
- **Boundary with C3:** the deciding evidence is whether the comment
  **asserts failure or dismisses** the target (Oppose), or **proposes an
  improvement** without asserting failure (Support). If it does both, and
  neither clearly dominates, it is Unclear with `U-MIXED`.

**Hypothetical examples.**

| Comment | Outcome | Why |
|---|---|---|
| "There's no real transparency in Ottawa." | Oppose | Asserts failure (D4 corpus-specific application). |
| "Another consultation that will be shelved like the last three." | Oppose | Dismissal. |
| "Make the portal's search return results by date." | Support | An improvement proposal, with no failure asserted (C3). |
| "The portal is useless, though adding date search would help." | Unclear, `U-MIXED` | Failure asserted and improvement proposed, with no dominant direction. If the failure claim clearly dominates, Oppose. |

**Effect on labels.** Oppose gains implicit cases. Existing Oppose labels
on performance criticism stay consistent with this rule. Support keeps
improvement proposals.

## C5. Sarcasm

**Ambiguity found.** D7 covers sarcasm whose target is ambiguous, but not
how to label sarcasm that *can* be resolved. The error analysis found
dismissive one-liners whose wording never appears in the training data.

**Why it matters.** Without a rule, resolvable sarcasm drifts to Unclear and
shrinks Oppose. Unresolvable sarcasm must not be forced into a stance.

**Proposed operational rule.**
- **Resolvable sarcasm** is labelled by its intended direction (D1, D7).
  It's resolvable when the target is the initiative or its delivery and the
  literal praise is clearly ironic. Typical signs are exaggerated praise
  paired with a negative fact, and scare quotes around the policy's own
  terms. Confidence follows protocol §6.2 as usual.
- **Unresolvable sarcasm** is **Unclear**, `U-TARGET`, with **confidence 1**
  and the needs-review flag defined in C9. It's unresolvable when the
  target may be government in general, or when the comment can't be told
  ironic or sincere.

**Why confidence 1.**
- Protocol §6.2 defines confidence 1 (Low) as "a genuine borderline case
  between two labels … treat as a candidate for the adjudication-style
  review". Unresolvable sarcasm meets that definition exactly. The comment
  has an intended direction, but it can't be recovered, so the true label
  sits on the Support / Oppose / Unclear boundary.
- In §6.2, confidence describes **how close the item sits to a label
  boundary**. It does not describe how sure the annotator is that the item
  is ambiguous. An annotator can be certain the sarcasm is unresolvable and
  still correctly give confidence 1.
- Confidence 1 is also what guidelines §3 step 10 uses to route items to
  adjudication. It lets the repeat-pass and re-review analyses isolate
  these items.

**Hypothetical examples.**

| Comment | Outcome |
|---|---|
| "Oh wonderful, another 'open' portal where every page says 'redacted'." | Oppose (confidence by §6.2) |
| "Wow. Just wow." (no other content) | Unclear, `U-TARGET`, confidence 1, needs-review (C9) |
| "Heard the same pledge at last year's town hall." | Oppose (C4, dismissal; not sarcasm) |

**Effect on labels.** Oppose gains resolvable sarcasm. Unclear keeps only
unresolvable cases, all of which are flagged for review.

## C6. Negation that is not a stance signal

**Ambiguity found.** Negation occurs in every class. In training, the
comments containing a negation or contrast word are: Support 15, Oppose 9,
Neutral 10, Unclear 20. A Support proposal containing a parenthetical
"not" was predicted Oppose by every model.

**Why it matters.** Human labels should follow meaning, not surface words.
This is a clarification that protects consistency.

**Proposed operational rule.**
- Negation is a stance cue **only** when it negates an evaluation of, or a
  commitment to, the target.
- Negation inside these is **not** a stance cue:
  - a description of oneself, others or circumstances;
  - a clarification of scope;
  - a definition;
  - a factual statement.
  
  Label such comments from the rest of their content.
- The note records `non-stance negation (C6)` when this decided the label.

**Hypothetical examples.**

| Comment | Outcome |
|---|---|
| "Offer the reports in large print for people who can't read small screens." | Support (C3). The "can't" describes readers. |
| "I haven't visited the open data site yet." | Neutral |
| "I don't think publishing these figures will change anything." | Oppose (negated evaluation) |

**Effect on labels.** Protects Support and Neutral from surface-driven
Oppose. Few existing labels are expected to change.

## C7. Q14 and the missing satisfaction rating

**Ambiguity found.** Q14 ("Please tell us why") follows a Q13 satisfaction
rating that is not in the annotation file. Q14 is the most Oppose-rich
prompt (11 of 42 train + val comments, 26%).

**Information available — kept separate:**

| | Annotator | Eventual model (Experiments 1–3 design) |
|---|---|---|
| Comment text | Yes | Yes (`normalized_text`) |
| Prompt text (`policy_section`), including that Q14 follows a rating | Yes | **No** |
| Q13 rating value | **No** — not in the batch file | **No** |
| Whether the rating exists in the raw sources | **Not verified** by this proposal | — |

**Why it matters.** Inferring a probable rating, or treating "Q14 is usually
negative" as a prior, would create labels the text doesn't support. Labels
that depend on the prompt also can't be learned by a text-only model.

**Proposed operational rule.**
1. **Never infer, assume or record a guessed rating.**
2. Label Q14 answers from **their own text**. The prompt only signals that
   the comment explains a view of the initiative's openness.
3. Apply **Option A** (C4): evaluative reasons asserting failure or
   inadequacy are Oppose; positive reasons are Support. Reasons with no
   evaluation are Neutral; unresolved evaluations are Unclear.
4. Never use prompt-level base rates as evidence.
5. Note `prompt-dependent (C7)` when the label relied on the prompt text.
6. **If the rating is ever recovered** through a verified, read-only join,
   recommended handling is: store it as metadata, keep it **hidden during
   stance annotation**, and use it only for post-hoc analysis. It is never
   a label source (Open decision E).

**Hypothetical examples (Q14).**

| Comment | Outcome |
|---|---|
| "Because I can never find anything on the federal websites." | Oppose (C4, delivery criticism) |
| "I haven't really needed government information." | Neutral |
| "It depends which department you deal with." | Unclear, `U-MIXED` |

**Effect on labels.**
- **Oppose / Support:** follow Option A.
- **Neutral:** gains reason-free answers.
- **Unclear:** only for unresolved evaluations.
- **Model features:** whether the prompt should become a model feature is a
  separate future decision.

## C8. Annotation-note quality and template

**Ambiguity found.**
- One Unclear note is the placeholder ".".
- No note cites a rule code.
- The same wording is attached to different labels.
- The validator only checks that a note isn't blank.

**Why it matters.** Notes are the only record of the reasoning in a
single-annotator dataset. They're needed for adjudication, repeat-pass
review and the v2 re-review.

**Proposed operational rule — note template:**

```
<Label or exclusion code> — <rule code(s)> — evidence: <part of the comment that decided it> — reasoning: <why that evidence gives this label>
```

- Fields are separated by a spaced em dash ( — ) and appear in this order.
- `<rule code(s)>`: one or more of D1–D8 and C1–C10. For Unclear, the C1
  sub-reason comes first (e.g. `U-MIXED (C1, D5)`).
- **Required** for: Unclear, Oppose, Support reached through C3, sarcasm
  (C5), `OFF_TOPIC`, and every confidence-1 label. Recommended for all
  others.
- **Not acceptable:** placeholders (".", "n/a", "unclear", "see comment"),
  and "no position expressed" on any label other than Neutral.
- For a confidence-1 label, the note starts with the review marker defined
  in C9.
- The existing `annotation_notes` field is free text, so the template needs
  **no schema change**. A validator warning that checks the template is
  **future work**, not implemented.

**Hypothetical examples (one per required case).**

```
Unclear — U-MIXED (C1, D5) — evidence: praises publishing contracts; objects to exposing supplier prices — reasoning: both directions stated, commenter does not resolve them.
OFF_TOPIC — C2, D8 — evidence: asks for more snow clearing on highways — reasoning: no openness, transparency or participation angle.
Support — C3 — evidence: proposes posting contract amendments within 30 days — reasoning: specific measure extending transparency.
Oppose — C4, D4-corpus — evidence: states there is no real transparency — reasoning: asserts failure of the initiative as delivered.
[NEEDS-REVIEW] Unclear — U-TARGET (C1, C5, D7) — evidence: "wow, just wow" with no other content — reasoning: sarcasm likely but target and direction cannot be recovered.
```

**Effect on labels.** No direct label changes. It makes every label
auditable and enables structured analysis of Unclear sub-reasons.

## C9. Representing the needs-review flag (new in v2)

**Ambiguity found.** Guidelines §3 step 10 says annotators may mark an item
"needs review". Protocol §6.2 says confidence 1 makes an item an
adjudication candidate. **No needs-review field exists in the
implementation.** A batch row has exactly the 12 columns in
`scripts/annotation/schema.py` `REQUIRED_COLUMNS` (label, exclusion code,
confidence, notes, plus comment and source metadata). The classification
splits reuse those columns, and a code search found no needs-review field.

**Why it matters.** Without a defined representation, flags are applied
inconsistently and can't be counted.

**Proposed interim rule — existing fields only, no schema change:**
- **needs review ⇔ `annotation_confidence = 1`.** This is already what
  §6.2 means by confidence 1.
- The note for every confidence-1 item **starts with the literal marker
  `[NEEDS-REVIEW]`**, followed by the C8 template, so the reason for review
  is explicit and searchable.
- The marker is **not used at confidence 2 or 3**. If an item needs review,
  it is a borderline case by §6.2's definition and should be confidence 1.

**Future work (not done; requires a separate, approved schema task):** a
dedicated boolean column (e.g. `needs_review`) would separate "borderline"
from "requested review". That would require changes to at least:
- `scripts/annotation/schema.py` (`REQUIRED_COLUMNS`, and therefore the
  split columns in `ml/stance_classification/dataset_prep.py`);
- `scripts/annotation/validate.py`;
- the annotation GUI and `finalize.py` export;
- an update to `SINGLE_ANNOTATOR_PROTOCOL.md` §6.

The backend import adapter and any other consumers would also need review;
they weren't inspected for this proposal. Existing v1 files would not be
rewritten (C10).

**Effect on labels.** None. It only standardizes how review candidates are
marked.

## C10. v1 immutability and logged v2 re-review (REVIEWER-DIRECTED)

**Rule.**
- `annotation_batch_001.csv`, its `original_backup.csv` and the finalized
  export (`stance_annotations_final.csv`) are **v1 and immutable**. They
  are never edited, overwritten or regenerated to reflect clarified rules.
- Any application of C1–C9 to the 250 existing comments is a **v2
  re-review**. It is recorded in a **separate v2 label file**, plus an
  **adjudication log** entry per change (guidelines §7): comment ID, v1
  label, v2 label, rule code(s), justification, date.
- Unchanged items are recorded as confirmed in the v2 file, so every row is
  accounted for.
- v1 and v2 label sets coexist. Experiments 1–3 and the current splits stay
  tied to v1.
- The re-review **happens after the repeat pass** (see order below). It
  never touches `repeat_annotation_plan.json`, `annotation_state.json` or
  the repeat-pass files.
- The file names and formats for the v2 label file and adjudication log are
  **future work**. They need their own design and approval and aren't
  defined here.

---

## T1. Monitoring note — taxonomy (not implemented)

The taxonomy is preserved (REVIEWER-DIRECTED). T1 is **not implemented**
and proposes no change.

v1 raised a risk: applying C1 strictly could leave few Unclear labels.
About 9 of 66 train + val Unclear labels match an Unclear sub-reason.
Recommended: report the actual Unclear count after the v2 re-review as a
data-sufficiency figure. Any taxonomy question would need a separate,
explicit request.

---

## Decisions register

| # | Decision | Position | Status |
|---|---|---|---|
| A | Adopt the C2 stance-target definition, including the engagement process in scope. | Adopt; process in scope. | RECOMMENDED |
| B | Delivery versus goal. | **Option A:** delivery criticism is Oppose, as a corpus-specific application of D4 (C4). | REVIEWER-DIRECTED |
| C | Bare topic names answering suggestion prompts. | Neutral (C3). | RECOMMENDED |
| D | A demand to remove an openness measure with no reason given. | Oppose by literal direction unless the comment contains an opposite cue (then `U-TARGET`). | RECOMMENDED |
| E | Attempt a verified, read-only recovery of Q13 ratings; if recovered, hide them during annotation. | Optional; if done, hidden and analysis-only. | RECOMMENDED |
| F | Adopt the clarifications before or after the repeat pass. | **After** the 38-item repeat pass under the original protocol. | REVIEWER-DIRECTED |
| G | Existing 250: logged re-review, or future batches only. | **v1 immutable; logged v2 re-review** (C10) plus all future batches. | REVIEWER-DIRECTED |
| H | Adopt the C1 sub-reason tags, the C-codes and the C8 template. | Adopt; the template validator warning is future work. | RECOMMENDED |
| I | How future batch files record the protocol version. | Record per batch; needs a schema/format task. | RECOMMENDED |
| J | Interim needs-review representation (C9): confidence 1 plus a `[NEEDS-REVIEW]` note marker. | Adopt now; a dedicated column is future schema work. | RECOMMENDED |
| K | The four-class taxonomy; T1 not implemented. | Preserve. | REVIEWER-DIRECTED |

**APPROVED: none.** REVIEWER-DIRECTED items become APPROVED only when the
proposal is formally adopted.

## Potential impact on existing annotations

These are estimates from train + validation analyst groupings (n = 213).
The 37 test-split rows were not analysed. **No label has been changed or
declared wrong.** Any change happens only through the logged v2 re-review
(C10).

| v1 label (train + val) | Count | Candidates in v2 re-review | Rules |
|---|---|---|---|
| Unclear | 66 | ~22 → `OFF_TOPIC`; ~35 → Neutral; ~2 stay `U-CONTEXT`; ~6 stay (`U-TARGET` / `U-MIXED`); 1 needs a real note | C1, C2, C8 |
| Support | 78 | 7 "implied support" notes and other topic-only items → Neutral or `OFF_TOPIC`; out-of-scope recommendations → `OFF_TOPIC` | C2, C3 |
| Oppose | 24 | Delivery criticism (11 of the Oppose come from Q14) is **expected to stay Oppose** under Option A; review limited to C3/C4 boundary cases | C4, C7 |
| Neutral | 45 | Few changes expected; may gain items | C1, C3, C6 |

Expected consequences:
- **Class balance.** Unclear shrinks sharply. The stance-labelled pool
  shrinks by the `OFF_TOPIC` exclusions (~10%). Oppose's share rises
  slightly.
- **Comparability.** v2 labels need new splits, and their results are not
  directly comparable with Experiments 1–3 (macro-F1 0.26–0.33 on v1).
- **Confidence.** Items flagged under C5 or C9 will carry confidence 1. In
  v1 only 3 labels are confidence 1, so this field's distribution will
  shift.

## Recommended order of adoption and repeat annotation

1. **Decide the open items** (A, C, D, E, H, I, J) and confirm the
   REVIEWER-DIRECTED items (B, F, G, K). Nothing is adopted until then.
2. **Run the pre-registered 38-item repeat pass under the original
   protocol** (REVIEWER-DIRECTED), when the gate opens (no earlier than
   2026-11-22). It measures test–retest consistency of the method that
   produced pass 1.
   - **Known limitation, to record in the repeat report:** the annotator
     has read the error analysis and this proposal, so the second pass is
     not fully naive.
3. **Publish the adopted clarifications as a versioned guideline update.**
   This is a separate documentation task; the current guidelines stay
   unchanged until then. It should include hypothetical worked examples for
   C1–C9.
4. **Calibrate** on those hypothetical examples only.
5. **Logged v2 re-review of the 250** (C10): a separate v2 label file plus
   an adjudication log. The v1 files are never edited.
6. **`annotation_batch_002`** (~400, proportional random) under the adopted
   version, sealed as the new Level 1 test set, with its own hidden 15%
   repeat subset and a 14-day gap.
7. **Only then** create v2 splits and revisit modelling.
