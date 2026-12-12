# Stance decision tree v2 — MyGov (PROPOSED)

> **Status: PROPOSED — adoption pending (D6).** This is the companion to [STANCE_CODEBOOK_v2.md](STANCE_CODEBOOK_v2.md); the codebook's definitions and rules V2-R1 to V2-R13 apply.
>
> **Machine-checked.** `ml/indian_stance/stance_decision_tree.py` holds the same tree. `tests/unit/test_stance_codebook_v2.py` walks all 56 routes and checks three things:
> - every route ends in exactly one valid outcome;
> - each of the four stance labels, six unclear reasons and five exclusion codes, plus the language deferral, is reachable;
> - each synthetic example reaches its stated label.
>
> The table in §3 is generated from the code.

## 1. How to use it

1. Read the whole approved comment once.
2. Answer Q1, Q2, … **in order** and stop at the first outcome. Each answer must be one of the listed options.
3. In `rationale`, write the question(s) that decided the label and the cue, for example `Q6 draft_level; Q8 against: 'should be withdrawn'; Q10 none`.
4. Then set `confidence` and `needs_review` (codebook §7).

You are the one answering: the tree only fixes what each combination of answers means. If two answers to a question seem equally right, choose the better one, set `confidence = 1` and `needs_review = yes` (`BORDERLINE`), and say which other answer you considered.

## 2. The tree at a glance

```
Q1  Text shown?                      no ─► leave blank (steward records WITHHELD_PRIVACY)
Q2  Can you read the language?       no ─► DEFER: needs_review = yes, LANGUAGE
Q3  Intelligible?                    no ─► EXCLUDE UNREADABLE
Q4  Own content?                     attachment only ─► EXCLUDE ATTACHMENT_ONLY
                                     acknowledgement only ─► EXCLUDE NON_SUBSTANTIVE
Q5  Possibly about the proposal?     no ─► EXCLUDE OFF_TOPIC
Q6  A verdict on the proposal?       none ─► NEUTRAL
                                     signalled, but depends on unseen text ─► UNCLEAR / MISSING_CONTEXT
                                     target may not be this proposal ─► UNCLEAR / AMBIGUOUS_TARGET
                                     cut off before a verdict / inside a contrast clause ─► UNCLEAR / TRUNCATED
                                     draft level, or aim level only ─► Q7
Q7  Expressed by the comment itself? inferred only ─► NEUTRAL
Q8  Which way? (draft > aim level)   depends on something unknown ─► UNCLEAR / CONDITIONAL_UNRESOLVED
                                     says they cannot decide ─► UNCLEAR / MIXED
                                     irony cue, direction unsettled ─► UNCLEAR / SARCASM_UNRESOLVED
                                     both ─► Q9 ;  for / against ─► Q10
Q9  Settled by the commenter?        no ─► UNCLEAR / MIXED ;  for / against ─► Q10
Q10 Suspended by a condition?        after FOR:     none ─► SUPPORT
                                                    fails as written ─► OPPOSE
                                                    status not given ─► UNCLEAR / CONDITIONAL_UNRESOLVED
                                     after AGAINST: none or fails as written ─► OPPOSE
                                                    only hypothetical ─► UNCLEAR / CONDITIONAL_UNRESOLVED
```

## 3. Every question and answer

<!-- BEGIN GENERATED: tree -->
| Q | Question | Answer | Go to / outcome |
|---|---|---|---|
| **Q1** Text shown | Is the comment's text shown in your sheet? | `shown`: Yes | Q2 |
|  |  | `withheld`: No: the data steward withheld it (leave the row blank; the steward records the code) | **EXCLUDE WITHHELD_PRIVACY** (set by the steward) |
| **Q2** Language | Can you read the language(s) the comment is written in? | `readable`: Yes | Q3 |
|  |  | `cannot_read`: No: defer (stance and exclusion blank; needs_review = yes, LANGUAGE; rationale) | **DEFER (LANGUAGE)** |
| **Q3** Intelligible | Can anyone make sense of the text (more than garbled characters or broken encoding)? | `yes`: Yes | Q4 |
|  |  | `no`: No | **EXCLUDE UNREADABLE** |
| **Q4** Own content | Does the comment say something of its own? | `yes`: Yes: any statement, question, request or evaluation, even one evaluative word | Q5 |
|  |  | `attachment_only`: Only points to an attachment or a link | **EXCLUDE ATTACHMENT_ONLY** |
|  |  | `acknowledgement_only`: Only acknowledges or points to another comment ('ok', 'noted', '+1', 'agreed', 'same as above') | **EXCLUDE NON_SUBSTANTIVE** |
| **Q5** On topic | Could any part be about the draft licence, releasing or reusing government data, or this consultation? | `yes`: Yes (including 'possibly about the proposal') | Q6 |
|  |  | `no`: No: clearly about something else, however strong the opinion | **EXCLUDE OFF_TOPIC** |
| **Q6** Verdict present | Does the comment contain a verdict on the proposal, stated or implied? A verdict is a stance act (support, welcome, adopt / oppose, reject, withdraw, replace) or a judgment of the proposal's overall worth or effect (good, much-needed, will help / bad, harmful, useless, will hurt). Remarks an amendment could meet (a feature, clause, wording, scope, procedure or implementation), concerns, suggestions, requests, genuine questions, facts and process remarks are not verdicts. | `draft_level`: Yes, about the draft or 'this' proposal, initiative or step | Q7 |
|  |  | `aim_level`: Yes, but only about its aim: opening up government data for reuse | Q7 |
|  |  | `none`: No verdict | **Neutral** |
|  |  | `refers_to_unseen`: A position is signalled but depends on text you cannot see | **Unclear / MISSING_CONTEXT** |
|  |  | `target_unclear`: A verdict is present but you cannot tell whether its target is this proposal | **Unclear / AMBIGUOUS_TARGET** |
|  |  | `cut_off`: The text is cut off before any verdict, or inside a clause opened by a contrast word ('but', 'however', 'although') | **Unclear / TRUNCATED** |
| **Q7** Explicit | Is the verdict expressed by the comment itself: in its words, an imperative, a rhetorical question, or sarcasm whose intent the comment makes clear? | `yes`: Yes | Q8 |
|  |  | `inferred_only`: No: it could only be inferred from outside knowledge of the draft or by guessing the commenter's motive | **Neutral** |
| **Q8** Direction | Counting only verdicts at the level chosen in Q6 (draft level outranks aim level), which way do they point? | `for`: For only | Q10 (for) |
|  |  | `against`: Against only | Q10 (against) |
|  |  | `both`: Both | Q9 |
|  |  | `depends`: The commenter says the verdict depends on something not yet known | **Unclear / CONDITIONAL_UNRESOLVED** |
|  |  | `torn`: The commenter says they cannot decide | **Unclear / MIXED** |
|  |  | `sarcasm_unresolved`: An irony cue is present but the comment does not settle which way it points | **Unclear / SARCASM_UNRESOLVED** |
| **Q9** Resolution | Does the commenter settle the conflict between the two directions? | `verdict_for`: An explicit overall verdict for ('overall', 'on balance', a closing 'please adopt it') | Q10 (for) |
|  |  | `verdict_against`: An explicit overall verdict against | Q10 (against) |
|  |  | `against_minimised`: The negative side is called minor or set aside ('a small issue', 'apart from') | Q10 (for) |
|  |  | `for_minimised`: The positive side is called minor or set aside | Q10 (against) |
|  |  | `unresolved`: No (intensity, order and length do not settle it) | **Unclear / MIXED** |
| **Q10** Condition (for) | Is the verdict made to depend on a condition? (after a verdict FOR) | `none`: No; or only requests or safeguards attached to it ('please add X', 'as long as privacy is protected'); or the comment says the condition is already met | **Support** |
|  |  | `fails_as_written`: Yes, and the comment says or presupposes the draft as it stands fails it (worded as a change: 'once clause 4 is removed', 'only if the fee is dropped') | **Oppose** |
|  |  | `status_unknown`: Yes, and the comment does not say whether the draft meets it ('only if reuse is free', 'if personal data is excluded') | **Unclear / CONDITIONAL_UNRESOLVED** |
| **Q10** Condition (against) | Is the verdict made to depend on a condition? (after a verdict AGAINST) | `none`: No | **Oppose** |
|  |  | `fails_as_written`: A rejection of the draft as it stands ('unacceptable unless clause 4 goes', 'cannot accept it in its present form') | **Oppose** |
|  |  | `status_unknown`: The rejection is only hypothetical ('if it ever charged fees, I would oppose it') | **Unclear / CONDITIONAL_UNRESOLVED** |
<!-- END GENERATED: tree -->

## 4. Precedence and tie-break notes

| Question | Note |
|---|---|
| Q4 vs Q6 | A bare "agreed" or "+1" is Q4 `acknowledgement_only`. Agreement that names a subject or adds a point you cannot see is Q6 `refers_to_unseen`. A position stated in the comment's own words is a verdict, for example "I agree with those who say it should be withdrawn". |
| Q5 | Answer `yes` when the comment *could* be about the proposal. Whether its target really is the proposal is decided at Q6 (`target_unclear`). |
| Q6 levels | If any draft-level verdict exists, answer `draft_level`, and Q8 then ignores aim-level verdicts (V2-R1). |
| Q6 truncation | A readable verdict counts unless the text is cut inside a clause opened by a contrast word. Only then answer `cut_off` (V2-R10). |
| Q6 short reactions | A one- or two-word evaluative reaction ("Excellent!", "Useless.") is a draft-level verdict (V2-R9). |
| Q7 | Irony counts as "expressed" only when an irony cue in the comment makes its intent clear. Otherwise read the wording as sincere (V2-R11). |
| Q8 `torn` vs `both` | `torn` means the commenter *says* they cannot decide. `both` means verdicts point both ways; go to Q9. |
| Q9 | **Settling cues:** "overall", "on balance", "all in all", "even so", a closing recommendation. **Minimisers:** "minor", "small", "slight", "apart from", "except for", "a small price". **Not settling:** intensity, order, length, how many points each side gets. |
| Q10 | **Requests and safeguards** ("please", "should", "it would be better if", "as long as", "provided") do not suspend a verdict given now. **Restrictive words** ("only if", "only once", "unless", "until", "in its present form", "as it stands"): if the condition is worded as a change to the draft, answer `fails_as_written`; if the comment leaves the condition's status open, answer `status_unknown`. **Never check the draft yourself.** |

## 5. What the tree never does

- **Every question → Neutral:** never. Rhetorical questions carry verdicts (EX-S06, EX-O04); genuine ones don't (EX-N01).
- **Every criticism → Oppose:** never. Clause and process criticism is Neutral (EX-N03, EX-N07), or Support beside a verdict for (EX-S02).
- **A hedge, or your own doubt → Unclear:** never (EX-S09).
- **Tone, outside knowledge of the draft, or the commenter's presumed motive:** never used (EX-N09).
- **A fifth class:** never produced. Every route ends in Support, Oppose, Neutral, Unclear with a reason, an exclusion code, or a language deferral.

## 6. Worked routes (synthetic examples from the codebook)

| Example | Route | Outcome |
|---|---|---|
| EX-S02 "A much-needed step. Clause 6 could be worded more simply…" | Q6 `draft_level` → Q7 `yes` → Q8 `for` (the clause remarks are amendable and do not count) → Q10 `none` | Support |
| EX-N03 "The attribution rule in clause 3 is too strict for mobile apps…" | Q6 `none` (part-level criticism with a fix, no verdict) | Neutral |
| EX-O08 "I would accept it only once the cancellation clause is deleted." | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `fails_as_written` (acceptance withheld until a change) | Oppose |
| EX-U03 "Acceptable to me only if commercial reuse is free of charge." | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `status_unknown` | Unclear / CONDITIONAL_UNRESOLVED |
| EX-S11 "It may hurt a few small publishers, but on balance…" | Q6 `draft_level` → Q7 `yes` → Q8 `both` → Q9 `verdict_for` → Q10 `none` | Support |

## 7. Keeping the documents in sync

The table in §3, and the example tables in the codebook, are generated:

```
python -m ml.indian_stance.stance_decision_tree --block tree
python -m ml.indian_stance.stance_decision_tree --block examples:Support
```

Any change to a question, an option or an outcome is a methodology change. Make it in the code and in this document, and log it in `ANNOTATION_CHANGELOG.md`. The tests fail if the document and the code disagree.
