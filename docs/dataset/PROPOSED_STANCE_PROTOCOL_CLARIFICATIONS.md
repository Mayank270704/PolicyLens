# Proposed Stance Protocol Clarifications (for review)

**Status: PROPOSAL ONLY — not adopted.** Nothing here changes
[`STANCE_LABEL_DEFINITIONS.md`](STANCE_LABEL_DEFINITIONS.md),
[`STANCE_ANNOTATION_GUIDELINES.md`](STANCE_ANNOTATION_GUIDELINES.md),
[`SINGLE_ANNOTATOR_PROTOCOL.md`](SINGLE_ANNOTATOR_PROTOCOL.md), any annotation, the
annotation state, the repeat-annotation files, or any split. Those documents
remain authoritative until you approve a change.

**Source of evidence:** [`../experiments/LEVEL1_ERROR_ANALYSIS.md`](../experiments/LEVEL1_ERROR_ANALYSIS.md)
(train + validation only, n = 213). Counts quoted from it are analyst
groupings of annotator notes. They identify **candidates for review**, not
labels known to be wrong: the annotator may have had reasons the notes do
not record.

**Taxonomy:** the four classes (Support / Oppose / Neutral / Unclear) and
the four exclusion codes are preserved. No fifth class is proposed. A
possible future taxonomy question is raised separately in §T1 and is not
implemented.

**Examples:** every example below is hypothetical and written for this
document. None is taken from the annotation data.

Proposed rule codes **C1–C8** are introduced so notes can cite them
alongside D1–D8.

---

## C1. Unclear vs Neutral vs `OFF_TOPIC`

**Ambiguity found.** Of 66 Unclear labels, the notes describe 22 as
unconnected to open government and 35 as expressing no position.
Only about 6 describe a direction that exists but can't be resolved, and
none explicitly describes balanced support and opposition (D5). The same
"no position expressed" wording appears in 21 of 45 Neutral notes. And
`OFF_TOPIC` was never used in the 250-row batch.

**Why it matters.** The same rationale produces two labels, so models
learn an inconsistent boundary. It also makes intra-annotator kappa harder
to interpret. Unclear currently mixes four different situations, which
makes it impossible to analyse.

**Proposed operational rule** — apply in this order, stopping at the first
match:

1. **Scope gate (D8 + C2).** If the comment is not about the stance target
   defined in C2 → `OFF_TOPIC`. This applies even if the comment expresses
   a strong opinion about its own topic.
2. **Direction.** If there is evaluative content with a resolvable net
   direction toward the target → **Support** or **Oppose**. This includes
   implicit cases (C3, C4) and resolvable sarcasm (C5).
3. **No evaluative content.** A question, fact, personal experience, event
   announcement, greeting, thanks or bare topic with no advocacy cue →
   **Neutral**.
4. **Evaluative content that can't be resolved** → **Unclear**. Record one
   sub-reason in the note:
   - `U-MIXED`: D5, balanced or contradictory.
   - `U-TARGET`: D7, target or intent ambiguous, or the sarcasm can't be
     resolved.
   - `U-CONDITIONAL`: D3, the condition's resolution is unknown.
   - `U-CONTEXT`: a reply to content that isn't available.

Test sentence for the annotator: *"Unclear needs an evaluation that I
cannot resolve. If there is no evaluation, it is Neutral."* A note that
says "no position expressed" is therefore inconsistent with an Unclear
label.

**Hypothetical examples.**
- "Will the new data portal also have the reports in French?" → **Neutral**
  (question).
- "Publishing contracts builds trust, but it might expose suppliers' prices,
  and I can't say which matters more." → **Unclear**, `U-MIXED`.
- "We need more bike lanes downtown." (answering an open-government prompt)
  → **`OFF_TOPIC`**.

**Effect on labels.**
- **Unclear:** narrows to the four sub-reasons.
- **Neutral:** gains the no-evaluation comments.
- **`OFF_TOPIC`:** starts being used.
- **Support / Oppose:** unchanged by this rule alone.
- `OFF_TOPIC` comments are **excluded, never converted into a stance**.

## C2. What counts as "the policy" (stance target), especially for Q8 and Q18

**Ambiguity found.** The corpus has no single policy document (protocol
§1, §5). Broad prompts invite answers well outside open government:
- Q8 "Did we miss anything?" is 22/43 Unclear.
- Q18 asks for the respondent's own knowledge or experience.

The annotator's notes describe such answers as outside open government's
scope, yet they were labelled Unclear rather than `OFF_TOPIC`.

**Why it matters.** Without an explicit target, the same answer could be
`OFF_TOPIC`, Neutral or Support depending on the session. The prompt also
invites off-scope answers, so its wording can't define scope.

**Proposed operational rule.** The stance target is the **Government of
Canada Open Government initiative**. That means its commitments, plans and
practices on transparency, open data, open information / access to
information, financial transparency, accountability and public
participation, **plus the engagement process itself** (the consultation,
survey and events).
- **In scope:** any topic *with an openness, transparency, accountability
  or participation angle*. For example, publishing data about a programme
  is in scope even when the programme's subject is not.
- **Out of scope (`OFF_TOPIC`):** substantive policy preferences on other
  subjects with no such angle (tax levels, immigration levels, transport
  spending, health services). This applies even when they answer an
  open-government prompt.
- **The prompt never decides scope by itself.** It only tells the annotator
  what the comment is answering.
- **Q18 answers** describing the respondent's expertise are on-topic
  personal information → **Neutral** (no evaluation), unless they evaluate
  the initiative.

**Hypothetical examples.**
- Q8: "Lower fuel taxes for rural drivers." → **`OFF_TOPIC`**.
- Q8: "Publish the data used to set fuel-tax rebates." → in scope
  (Support, under C3).
- Q18: "I've worked ten years in records management." → **Neutral**.

**Effect on labels.** More `OFF_TOPIC` and fewer Unclear. A few
topic-only Support labels may become `OFF_TOPIC` or Neutral on review.

**Requires a decision (see Open decision A and B).** The rule above does not
settle whether criticism of the initiative's *performance* is Oppose; see
the delivery-versus-goal question under C4.

## C3. Implicit support

**Ambiguity found.** 7 of 78 Support notes say the comment "implies"
support, sometimes from a bare topic name. Meanwhile similar constructive
suggestions are labelled Neutral in some places and Support in others.
Implicit-support comments were the largest model-error category (7
comments).

**Why it matters.** It's the Support/Neutral boundary for suggestions,
which are the most common comment type. Inconsistency here is label noise
that no model can learn around.

**Proposed operational rule.**
- **Support:** a comment that asks the initiative to *do more of, extend,
  restore, fund, speed up or improve* an in-scope openness, transparency or
  participation measure. It endorses the initiative's direction without
  saying "I support". Note: `implicit support — recommendation (C3)`.
- **Neutral:** a *bare topic or noun phrase* with no advocacy verb or
  evaluative cue. This is the recommended default even when the prompt
  invited suggestions (see Open decision C).
- **Neutral:** a *question about how* to achieve something, unless it is
  accompanied by an endorsement.

**Hypothetical examples.**
- "Please post every contract amendment online within 30 days." →
  **Support**.
- "Procurement data." (answering Q8) → **Neutral** under the recommended
  default.
- "How could smaller agencies be persuaded to publish their datasets?" →
  **Neutral**.

**Effect on labels.**
- **Support:** consistent for explicit recommendations.
- **Neutral:** topic-only items move here (or to `OFF_TOPIC` under C2).
- Oppose and Unclear are unaffected.

## C4. Implicit opposition (and the delivery-versus-goal question)

**Ambiguity found.** The Oppose comments that every model missed express
opposition without opposition words: dismissal, claims that open government
doesn't exist, contrast. Separately, existing Oppose labels on comments
complaining that government is *not open enough* conflict with a literal
reading of D4. D4 treats criticism of delivery, from someone who endorses
the goal, as Support.

**Why it matters.** Oppose is the rarest class (24 of 213), so each
inconsistently labelled Oppose example costs a lot. The delivery-versus-goal
question also decides how most Q14 answers are labelled (C7).

**Proposed operational rule.**
- **Oppose:** a net-unfavourable direction toward the initiative even
  without explicit words. This covers dismissal ("nothing will come of
  this"), assertions that the initiative is absent, empty or failing,
  calls to stop or remove an openness measure, and the resolvable sarcasm
  in C5. Note: `implicit opposition (C4)`.
- **Delivery versus goal — two options, for decision (Open decision B):**
  - **Option A (recommended for this corpus):** the target is the
    initiative *as delivered*. Saying the government is not open, or that
    the initiative fails, is **Oppose**. The note records "performance
    criticism". This matches the existing labels and the evaluative framing
    of the satisfaction questions. It must be stated explicitly as a
    corpus-specific application of D4.
  - **Option B:** the target is the *goal* of openness. Complaints that
    there is not enough openness are **Support** (D4). Only rejecting
    openness itself is Oppose.
- **A demand to remove an openness measure with no reason given**
  (Open decision D): recommended **Oppose** by literal direction, unless
  the comment itself contains a cue that the aim is to strengthen or
  replace the measure. In that case it is Unclear with `U-TARGET`.

**Hypothetical examples.**
- "Another consultation that will be shelved like the last three." →
  **Oppose** (dismissal).
- "Shut down the open data portal; it's money down the drain." →
  **Oppose**.
- "There's no real transparency in Ottawa." → **Oppose** under Option A,
  **Support** under Option B.

**Effect on labels.**
- **Oppose:** gains the implicit cases.
- Option B would move some current Oppose labels to Support.
- Unclear keeps only the removal demands with conflicting cues.

## C5. Sarcasm

**Ambiguity found.** D7 covers sarcasm whose target is ambiguous, but not
how to label sarcasm or dismissive rhetoric that *can* be resolved. The
error analysis found dismissive one-liners whose wording never appears in
the training data.

**Why it matters.** Without a rule, resolvable sarcasm drifts to Unclear and
shrinks the Oppose class further. Unresolvable sarcasm, on the other hand,
must not be forced into a stance.

**Proposed operational rule.**
- **Resolvable** sarcasm is labelled by its *intended* direction (D1,
  D7). It's resolvable when the target is the initiative or its delivery
  and the literal praise is clearly ironic. Markers: exaggerated praise
  paired with a negative fact, scare quotes around the policy's own terms,
  "sure, because…". Note: `sarcasm resolved (C5)`.
- **Unresolvable** sarcasm is **Unclear**, `U-TARGET`, with confidence 1
  and a needs-review flag. It's unresolvable when the target could be
  government in general rather than the initiative, or when it can't be
  told whether the comment is ironic or sincere.
- **Dismissive but not sarcastic** comments fall under C4.

**Hypothetical examples.**
- "Oh wonderful, another 'open' portal where every page says
  'redacted'." → **Oppose**.
- "Wow. Just wow." (no other content) → **Unclear**, `U-TARGET`.
- "Heard the same pledge at last year's town hall." → **Oppose** (C4).

**Effect on labels.** Oppose gains resolvable sarcasm; Unclear keeps only
the unresolvable cases. Support is rarely affected (sincere praise stays
Support).

## C6. Negation that is not a stance signal

**Ambiguity found.** Negation occurs in every class. In training, the
comments containing a negation or contrast word are: Support 15, Oppose 9,
Neutral 10, Unclear 20. A Support proposal containing a parenthetical
"not" was predicted Oppose by every model. The guidelines say nothing about
negation.

**Why it matters.** It's mainly a risk for future modelling, but annotators
can also be pulled by surface negation. A shared rule keeps the human
labels on meaning, not wording.

**Proposed operational rule.**
- Negation is a stance cue **only** when it negates an evaluation of, or a
  commitment to, the target. Examples: "I don't support", "this won't
  help", "there is no accountability".
- Negation inside these is **not** a stance cue:
  - a description of oneself, others or circumstances;
  - a clarification of scope;
  - a definition;
  - a factual statement.
  
  Label such comments from the rest of their content.
- The note records "non-stance negation (C6)" when this decided the label.

**Hypothetical examples.**
- "Offer the reports in large print for people who can't read small
  screens." → **Support** (C3). The "can't" describes readers.
- "I haven't visited the open data site yet." → **Neutral**.
- "I don't think publishing these figures will change anything." →
  **Oppose** (negated evaluation).

**Effect on labels.** Protects Support and Neutral from surface-driven
Oppose. It's a clarification more than a change, so few existing labels
are expected to be affected.

## C7. Q14 and the missing satisfaction rating

**Ambiguity found.** Q14 ("Please tell us why") is a follow-up to a Q13
satisfaction rating. The rating does not appear in the annotation file.
Q14 is the most Oppose-rich prompt (11 of 42 train + val comments, 26%).

**Information available — kept strictly separate:**

| | Annotator | Eventual model (Experiments 1–3 design) |
|---|---|---|
| Comment text | Yes | Yes (`normalized_text`) |
| Prompt text (`policy_section`), including that Q14 follows a satisfaction rating | Yes | **No** |
| Q13 rating value | **No** — not in the batch file | **No** |
| Whether the rating exists in the raw sources | **Not verified** by this proposal | — |

**Why it matters.**
- Many Q14 answers are reasons with no explicit direction.
- An annotator might be tempted to infer a likely rating, or let "Q14 is
  usually negative" become a prior. Either would introduce labels that
  aren't supported by the text.
- Because the model never sees the prompt, any label that depends on the
  prompt is unlearnable from the text alone.

**Proposed operational rule.**
1. **Never infer, assume or record a guessed rating.** Don't write "probably
   rated low" in a note.
2. Label Q14 answers **from their own text**. The prompt only tells the
   annotator that the comment explains a view of the initiative's openness.
3. Under Open decision B:
   - Evaluative reasons about the initiative's delivery are Oppose or
     Support (Option A), or are read through D4 (Option B).
   - Reasons with no evaluation are **Neutral** (e.g. "I rarely use
     government websites").
   - Evaluations that can't be resolved are **Unclear**.
4. Don't use prompt-level base rates as evidence ("Q14 answers are usually
   negative").
5. Note when a label depended on the prompt: `prompt-dependent (C7)`. This
   lets later analysis measure how many labels a text-only model can't
   reproduce.
6. **If the rating is ever recovered** through a verified, read-only join
   (the way protocol §3 joined the consultation metadata), recommended
   handling is:
   - store it as metadata;
   - **keep it hidden during stance annotation** to avoid anchoring;
   - use it only for post-hoc analysis.
   
   It would never be a label source (Open decision E).

**Hypothetical examples (Q14).**
- "Because I can never find anything on the federal websites." → **Oppose**
  under Option A. Under Option B it is criticism of delivery, read through
  D4.
- "I haven't really needed government information." → **Neutral**.
- "It depends which department you deal with." → **Unclear**,
  `U-MIXED`.

**Effect on labels.**
- **Oppose / Support:** Q14 labels are determined by Open decision B.
- **Neutral:** gains reason-free answers.
- **Unclear:** only for unresolved evaluations.
- **Modelling:** whether the prompt should become a model feature is a
  separate future decision; this proposal does not decide it.

## C8. Minimum annotation-note quality

**Ambiguity found.**
- One Unclear note is the placeholder ".".
- No note cites a decision-rule code.
- The same note wording is attached to different labels (C1).
- The current validator only checks that a note isn't blank.

**Why it matters.** Notes are the only record of the reasoning in a
single-annotator dataset. They're needed for adjudication, for reviewing
the repeat pass, and for any later relabelling audit.

**Proposed operational rule.** Required for Unclear, Oppose, implicit
Support (C3), sarcasm (C5), `OFF_TOPIC` and any confidence-1 label;
encouraged elsewhere. The note must:
1. Be at least one sentence, with no placeholders (".", "n/a",
   "unclear").
2. Name the deciding evidence (which part of the comment).
3. Cite the rule code(s): D1–D8 and/or C1–C8.
4. For Unclear, give exactly one sub-reason from C1. For `OFF_TOPIC`, name
   the topic and why it is out of scope (C2).
5. Never say "no position expressed" for a label other than Neutral.

[Proposal only] A future validator *warning* (not an error) could flag
notes under about five words or without a rule code. Implementing it is a
separate task.

**Hypothetical examples.**
- Good: "Unclear — U-MIXED (D5): praises contract publication but objects to
  supplier exposure; no net direction."
- Good: "OFF_TOPIC (C2): fuel-tax preference with no openness angle."
- Insufficient: ".", "unclear", "see comment".

**Effect on labels.** No label changes directly. It makes every label
auditable and gives structured Unclear sub-reasons without a new class.

---

## T1. Separate recommendation — a possible taxonomy question (not implemented)

**No taxonomy change is recommended now.** However, the evidence suggests
that applying C1 strictly could leave **very few Unclear labels**. Of the
66 train + val Unclear labels, only about 9 match an Unclear sub-reason;
the rest are candidates for `OFF_TOPIC` or Neutral. Unclear could then
become rarer than Oppose. That would create a new data-sufficiency problem
for a four-class model.

If that happens after real re-review, the project may need to decide
whether Unclear should remain a **predicted** class, or become an
**abstention / needs-review outcome** handled outside the classifier. That
decision would change the Level 1 objective, so it needs your explicit
approval and new evidence (the actual post-review counts). Nothing in this
proposal assumes it.

---

## Open decisions requiring your approval

| # | Decision | Recommended option |
|---|---|---|
| A | Adopt the C2 stance-target definition, including whether comments about the consultation process itself are in scope. | Adopt; process comments in scope. |
| B | Delivery versus goal: is "the government is not open enough" **Oppose** (Option A) or **Support via D4** (Option B)? | Option A, stated as an explicit corpus-specific application of D4. |
| C | Bare topic names answering suggestion prompts (Q8): **Neutral** or implicit **Support**? | Neutral. |
| D | A demand to remove an openness measure with no reason given: **Oppose** by literal direction, or **Unclear**? | Oppose unless the comment contains an opposite cue. |
| E | Attempt a verified, read-only recovery of Q13 ratings? If recovered, hide them during annotation? | Optional; if done, hide them and use for analysis only. |
| F | Adopt the clarifications **before or after** the repeat pass. | After (see order below). |
| G | Apply to the existing 250 via a **logged re-review**, or to future batches only? | Logged re-review into a separate v2 label set, plus all future batches. Never edit the finalized batch. |
| H | Adopt the C1 sub-reason tags and C-codes in notes; schedule the validator warning as a separate task. | Adopt. |
| I | How future batch files record which protocol version a label was made under. This would be a schema change, so it's a separate task. | Record a protocol version per batch. |

## Potential impact on existing annotations

These are estimates from the error analysis's train + validation groupings
(n = 213). The 37 test-split rows were not analysed. **No label has been
changed, and none is asserted to be wrong.**

| Current label (train + val) | Count | Candidates for review | Under rule |
|---|---|---|---|
| Unclear | 66 | ~22 → `OFF_TOPIC`; ~35 → Neutral; ~2 stay `U-CONTEXT`; ~6 stay (`U-TARGET`/`U-MIXED`); 1 needs a real note | C1, C2, C8 |
| Support | 78 | 7 "implies support" notes; topic-only items → Neutral or `OFF_TOPIC` | C2, C3 |
| Oppose | 24 | Q14 performance complaints (11 Oppose come from Q14) — unchanged under Option A, possibly Support under Option B | C4, C7 |
| Neutral | 45 | Few expected changes; would gain reclassified items | C1, C6 |

Consequences to expect:
- **Class balance.** Unclear shrinks sharply. The stance-labelled pool
  shrinks by the `OFF_TOPIC` exclusions (~10% of train + val). Oppose's
  share rises slightly (§T1 risk).
- **Comparability.** Experiments 1–3 and the current splits are tied to the
  v1 labels. A v2 label set needs new splits, and its results are **not
  directly comparable** with the reported 0.26–0.33 macro-F1.
- **Repeat subset.** Its 38 items are part of the 250. Re-reviewing them
  before the repeat pass would contaminate the test–retest measurement (see
  below).

## Recommended order of adoption and repeat annotation

1. **Decide A–I.** Nothing is adopted until then.
2. **Run the pre-registered repeat pass first, under the original
   protocol**, once the gate opens (no earlier than 2026-11-22). It
   measures test–retest consistency of the method that produced pass 1.
   - Applying the clarifications first would mix protocol change with
     inconsistency.
   - This **revises the order** in `LEVEL1_ERROR_ANALYSIS.md` §6, which put
     agreeing the clarifications first.
   - **Known limitation, to be recorded in the repeat report:** the
     annotator has now read the error analysis, so the second pass is not
     fully naive to these issues.
   - *Alternative, if you prefer:* adopt first, and report the repeat result
     as *agreement between the original and clarified protocols*, not as
     test–retest reliability.
3. **Publish the approved clarifications as a versioned guideline update**
   (a separate, explicit documentation task), with hypothetical worked
   examples for C1–C8.
4. **Calibrate** on those hypothetical examples only, not on corpus
   comments.
5. **Logged re-review of `annotation_batch_001`** under the new version.
   Write to a separate v2 label file with an adjudication log entry per
   change (guidelines §7). Never edit the finalized batch or its backup.
6. **`annotation_batch_002`** (~400, proportional random) under the new
   version, sealed as the new Level 1 test set. It needs its own hidden
   15% repeat subset and 14-day gap, so reliability is measured under the
   version actually in use.
7. **Only then** create new splits from v2 labels and revisit modelling.
