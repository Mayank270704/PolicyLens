# Annotator quick reference v2 — MyGov stance (PROPOSED)

One page to keep beside the sheet.
- **Rules:** [STANCE_CODEBOOK_v2.md](STANCE_CODEBOOK_v2.md).
- **The questions in full:** [STANCE_DECISION_TREE_v2.md](STANCE_DECISION_TREE_v2.md).
- **Status:** proposed; adoption is pending (D6).
- **Labels:** four stance labels only (Support, Oppose, Neutral, Unclear), plus the exclusion codes.

## The ten questions: answer in order and stop at the first outcome

| Q | Ask | Stop with |
|---|---|---|
| Q1 | Is the text shown? | No → leave the row blank (the steward records `WITHHELD_PRIVACY`) |
| Q2 | Can you read the language? | No → **defer**: `needs_review = yes`, `LANGUAGE`, write a rationale, leave the labels blank |
| Q3 | Is it intelligible? | No → `UNREADABLE` |
| Q4 | Does it have content of its own? | Only an attachment or link → `ATTACHMENT_ONLY`. Only "ok / noted / +1 / agreed" → `NON_SUBSTANTIVE`. |
| Q5 | Could it be about the proposal? | No → `OFF_TOPIC` |
| Q6 | Is there a **verdict on the proposal**? | None → **Neutral**. Depends on text you can't see → **Unclear / MISSING_CONTEXT**. Target may be something else → **Unclear / AMBIGUOUS_TARGET**. Cut off before a verdict or inside a "but…" clause → **Unclear / TRUNCATED**. |
| Q7 | Does the comment express the verdict itself? | Only inferable → **Neutral** |
| Q8 | Which way does it point? (draft level beats aim level) | "Depends" → **Unclear / CONDITIONAL_UNRESOLVED**. "Can't decide" → **Unclear / MIXED**. Irony cue but unsettled → **Unclear / SARCASM_UNRESOLVED**. Both ways → Q9. |
| Q9 | Does the commenter settle it ("overall", "minor")? | No → **Unclear / MIXED** |
| Q10 | Is it suspended by a condition? | None → **Support** / **Oppose**. Withheld until a change, or "in its present form" → **Oppose**. Condition left open → **Unclear / CONDITIONAL_UNRESOLVED**. |

## Six rules that decide most cases

1. **Only verdicts count.** A verdict is a stance act or a judgment of the proposal's worth or effect. Remarks an amendment could meet do not count.
2. **Criticism is not opposition.** Clause, wording, scope and process criticism is Neutral, or Support beside a verdict for.
3. **A suggestion is not support.** Requests and suggestions without a verdict are Neutral; record them in `requested_action`.
4. **Conditions:**
   - "I support it, as long as…" → Support;
   - "only once clause X is deleted" → Oppose;
   - "only if Y", when the comment doesn't say whether the draft does Y → Unclear / CONDITIONAL_UNRESOLVED.

   Never check the draft yourself.
5. **Questions:** genuine → no verdict; rhetorical → the statement it implies.
6. **Hedges** ("probably", "I fear") lower confidence, not direction. Your own doubt goes in `confidence` and `needs_review`, never in Unclear.

## Cue words (guides, not rules: always apply the amendment test)

| Verdict FOR | Verdict AGAINST | Not a verdict |
|---|---|---|
| welcome, support, agree with, adopt, implement, go ahead; good, useful, much-needed, positive step, overdue, will help | oppose, reject, disagree with, withdraw, scrap, drop, "instead", unacceptable as it stands; harmful, useless, unnecessary, step backwards, will hurt | should, please, suggest, could be clearer, too strict, clause 3 says…; concerns about a provision; thank you; questions asking for information; facts; remarks about the consultation |

## Record for every item

- **The label:** exactly **one** stance, **or** one exclusion code, **or** a deferral.
- **`unclear_reason`:** for every Unclear, and blank otherwise.
- **`confidence`:** 3 = explicit cue; 2 = needed a precedence or settling rule, a hedge, a short reaction, a rhetorical question or irony; 1 = a coin flip. Leave it blank for a deferral.
- **`needs_review`:** `yes`/`no`, with a reason when yes: `BORDERLINE` (always when confidence = 1), `LANGUAGE`, `PRIVACY`, `GUIDELINE_GAP` or `OTHER`.
- **`rationale`:** always, at least 3 words, giving the deciding questions and the cue. Example: `Q8 for: 'welcome'; Q10 none`.
- **Secondary fields:** `clause_referenced`, `concern_type` and `requested_action` (codebook §7).
- **`annotator_id`:** your own, on every row.
- **Validate** before submitting: `python -m ml.indian_stance.validate_annotations <your sheet>`.

## Never

- Discuss items or labels before both sheets are submitted.
- Look at the other annotator's sheet or at model output.
- Look up the draft, the web or other comments.
- Let tone decide.
- Type names, emails, phone numbers or ID numbers into any field.
- Paste comment text into chat or AI tools, email or cloud folders.
