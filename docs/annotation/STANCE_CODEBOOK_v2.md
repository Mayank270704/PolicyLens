# MyGov stance codebook v2 — post-pilot revision

> **Status: PROPOSED — adoption pending (decision D6).** Revised on 2026-11-25 after the 49-item pilot: Cohen's κ = 0.576 (95% CI 0.374–0.759), 13 disagreements ([agreement report](../../reports/INTER_ANNOTATOR_AGREEMENT_MYGOV_PILOT_49.md)). What changed and why: [ANNOTATION_PROTOCOL_REVISION_v2.md](../../reports/ANNOTATION_PROTOCOL_REVISION_v2.md).
>
> **Supersedes, once adopted:**
> - [PROPOSED_INDIAN_STANCE_CODEBOOK_v2.md](PROPOSED_INDIAN_STANCE_CODEBOOK_v2.md), the 14 Nov proposal;
> - [ANNOTATOR_DECISION_GUIDE.md](ANNOTATOR_DECISION_GUIDE.md).
>
> Both are kept as they were, and the original v1 codebook in the OLD workspace is unchanged.
>
> **Unchanged:** the four stance labels (Support, Oppose, Neutral, Unclear), the six unclear reasons, the five exclusion codes, the stance target and the sheet fields (`ml/indian_stance/annotation_schema.py`). **There is no fifth class.**
>
> **Use with:**
> - [STANCE_DECISION_TREE_v2.md](STANCE_DECISION_TREE_v2.md): the questions, in order;
> - [ANNOTATOR_QUICK_REFERENCE_v2.md](ANNOTATOR_QUICK_REFERENCE_v2.md): one page.
>
> **Every example is SYNTHETIC.**
> - None is a MyGov comment.
> - All 49 are in [STANCE_CODEBOOK_v2_EXAMPLES.csv](STANCE_CODEBOOK_v2_EXAMPLES.csv). They were checked locally against the 550 real comments: none shares a run of 6 or more words with one.
> - The example tables below are generated from that file. `tests/unit/test_stance_codebook_v2.py` checks that each example reaches its label through the decision tree.

## 1. What is being labelled

**Target (unchanged):** the author's position on the **draft Government Open Data Use License – India (2016)**, and on releasing government data under it (`stance_target = GODL_INDIA_DRAFT_2016`).

**One label per comment, about the proposal as a whole.** The statements in a comment work at different levels, and only the first two can set the stance:

| Level | What it is about | Sets the stance? | Synthetic illustration |
|---|---|---|---|
| **Draft level** | The draft licence; "this" proposal, initiative, step or approach | **Yes** | "This licence should be withdrawn." |
| **Aim level** | The proposal's aim: opening up government data for reuse | **Only if there is no draft-level verdict** | "Opening government data to everyone is the right thing to do." |
| **Part level** | A clause, term, definition, feature or procedure, or how the licence will be implemented | **Never.** Record it in `clause_referenced`, `concern_type` and `requested_action` (§7). | "Clause 3's credit line is too long." |
| **Outside the proposal** | The consultation process or website, government in general, data or technology in general | **Never.** Q5 decides whether the comment is `OFF_TOPIC`. | "The comment form is hard to find." |

A draft-level verdict outranks an aim-level verdict (V2-R1).

## 2. The central test: verdicts versus amendable remarks

**A verdict is what sets the stance.** It is one of two things.

1. **A stance act.**
   - *For:* support, welcome, endorse, agree with, adopt, notify, implement, go ahead.
   - *Against:* oppose, reject, disagree with, withdraw, scrap, drop, replace ("adopt X instead").
2. **A judgment of the proposal's overall worth or effect.**
   - *For:* good, useful, much-needed, a positive step, overdue, will help.
   - *Against:* bad, harmful, useless, unnecessary, a step backwards, will hurt, benefits only a few.

**Amendable remarks are not verdicts, however strongly they are worded.** They include:
- criticism or praise of a clause, a term, the wording, the scope, a procedure or the implementation;
- concerns about a specific provision;
- suggestions, requests and recommendations for change;
- genuine questions, facts and experience;
- remarks about the consultation.

**The amendment test.** Ask: *could this remark be fully met by amending the draft while keeping it?* If yes, it is an amendable remark. Only a statement about whether the proposal itself is worth having, or should go ahead, is a verdict.

**Why the test changed.** In the pilot, Support was confused with Neutral (5 items) and with Unclear (5 items). The 14 Nov rules counted a suggestion as Support "if it keeps the licence", and that had to be inferred. Under v2 the label comes only from what the commenter says about the proposal itself. Nothing is lost: what a comment asks for is recorded in `clause_referenced`, `concern_type` and `requested_action` (§7).

> **Neutral means "no verdict on the proposal", not "no opinion".** A comment that sharply criticises clause 3 but says nothing about the proposal as a whole is Neutral. Its criticism goes in the secondary fields.

## 3. The four classes

### 3.1 Support

**Definition.** The comment's verdicts on the proposal point only *for* it, or the commenter settles a conflict in its favour. The verdict is not withheld until a change is made, and it does not depend on a condition the comment leaves open.

**Include:**
- endorsement or welcome of the draft, or a call to adopt or implement it;
- a positive judgment of its worth or effect ("will help researchers");
- an aim-level verdict for, when there is no draft-level verdict;
- support given together with requests, suggestions or safeguards ("I support it; please add X", "as long as the portal is kept current");
- hedged support ("probably the right approach"), with confidence 2;
- rhetorical questions and clearly ironic remarks whose intended meaning is *for*;
- a short evaluative reaction on the consultation ("Excellent"), with confidence 2 at most;
- verdicts both ways, settled *for* by an overall verdict or by calling the objection minor.

**Exclude:**
- suggestions, requests or praise of a clause, with no verdict → **Neutral**;
- thanks for the consultation, or praise of the website or of open data in general → **Neutral**;
- acceptance withheld until a change is made ("only once clause 4 is deleted") → **Oppose** (V2-R5);
- acceptance that depends on a condition the comment leaves open ("only if reuse is free") → **Unclear / CONDITIONAL_UNRESOLVED**;
- verdicts both ways that the commenter does not settle → **Unclear / MIXED**.

**In the tree:** Q8 `for` (or Q9 `verdict_for` / `against_minimised`), then Q10 `none`.

**Synthetic examples:**

<!-- BEGIN GENERATED: examples:Support -->
| ID | SYNTHETIC comment | Label | Tree path | Why |
|---|---|---|---|---|
| EX-S01 | I welcome this draft licence and hope it is notified soon. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | Stance act ('welcome') on the draft; no condition (V2-R2) |
| EX-S02 | A much-needed step. Clause 6 could be worded more simply and the attribution line should be shorter. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | 'Much-needed step' is a verdict on the proposal; the clause remarks are amendable and do not make it mixed (V2-R1; V2-R2; V2-R4) |
| EX-S03 | I support the licence, as long as the datasets on the portal are kept up to date. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | Support is given now; 'as long as' attaches a safeguard and does not suspend the verdict (V2-R5) |
| EX-S04 | Opening up government data in this way will help researchers and small firms. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | A judgment of the proposal's effect ('will help'); 'in this way' points to the proposal (V2-R2) |
| EX-S05 | The idea behind this is sound, even if the liability clause needs another look. | **Support** | Q6 `aim_level` → Q7 `yes` → Q8 `for` → Q10 `none` | Aim-level verdict for; the clause remark is amendable; there is no draft-level verdict (V2-R1; V2-R2) |
| EX-S06 | Why did this take so long? A licence like this should have existed years ago. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | The rhetorical question and 'should have existed years ago' say the proposal is overdue and good (V2-R6) |
| EX-S07 | The new licence is a positive move. It would be even better if commercial reuse carried no fee. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | 'Would be even better if' is a suggestion, not a condition on the verdict (V2-R2; V2-R5) |
| EX-S08 | यह लाइसेंस एक अच्छी पहल है, इसे जल्द लागू किया जाना चाहिए। | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | Hindi: 'This licence is a good initiative; it should be implemented soon': a verdict and a call to adopt (V2-R2) |
| EX-S09 | Probably the right approach, though I am no expert on licensing. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | A hedge lowers confidence, not direction (V2-R7) |
| EX-S10 | Excellent, and long overdue! | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `none` | A short evaluative reaction on the consultation is a verdict on the proposal (confidence 2 at most) (V2-R9) |
| EX-S11 | It may hurt a few small publishers, but on balance this licence will do far more good than harm. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `both` → Q9 `verdict_for` → Q10 `none` | Verdicts both ways; 'on balance' settles it for (V2-R4) |
| EX-S12 | It will mean some extra paperwork, which is a small price; the licence itself is excellent. | **Support** | Q6 `draft_level` → Q7 `yes` → Q8 `both` → Q9 `against_minimised` → Q10 `none` | The negative effect is set aside as 'a small price' (V2-R4) |
<!-- END GENERATED: examples:Support -->

**Common mistakes:**
- Labelling a suggestion or request Support because it sounds constructive. Without a verdict it is Neutral.
- Counting politeness, thanks or praise of the consultation as Support.
- Treating "I'd accept it only once X is removed" as Support. Acceptance is withheld, so it is Oppose.
- Turning praise plus clause criticism into Unclear. Clause criticism is amendable and never makes a comment mixed.
- Letting a warm tone decide.

### 3.2 Oppose

**Definition.** The comment's verdicts point only *against* the proposal, or the commenter settles a conflict against it. This includes rejecting the draft as it stands and withholding acceptance until it is changed.

**Include:**
- explicit rejection: withdraw, scrap, drop, do not adopt;
- direct disagreement with the proposal ("I disagree with this licence");
- a negative judgment of its worth or effect ("will make data harder to use", "unnecessary");
- a demand to replace it ("adopt CC BY instead");
- rejection of the draft as it stands, even with a fix attached ("unacceptable in its present form; remove clause 4");
- acceptance withheld until a change is made ("I'd accept it only once clause 4 is deleted");
- rhetorical questions and clearly ironic remarks whose intended meaning is *against*;
- verdicts both ways, settled *against*.

**Exclude:**
- criticism of a clause, term or wording, concerns about a provision, or suggested improvements → **Neutral** with no verdict, **Support** alongside a verdict for;
- criticism of the consultation process ("too short a window") → **Neutral**;
- distrust of government with no verdict on the proposal → **Neutral**;
- a rejection that is only hypothetical ("if it ever charged fees I'd oppose it") → **Unclear / CONDITIONAL_UNRESOLVED**;
- strong opinions about another policy → `OFF_TOPIC`.

**In the tree:** Q8 `against` (or Q9 `verdict_against` / `for_minimised`), then Q10 `none` or `fails_as_written`. Also Q8 `for` followed by Q10 `fails_as_written`.

**Synthetic examples:**

<!-- BEGIN GENERATED: examples:Oppose -->
| ID | SYNTHETIC comment | Label | Tree path | Why |
|---|---|---|---|---|
| EX-O01 | This draft should be withdrawn; it protects departments rather than the public. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | Stance act ('should be withdrawn') with a reason (V2-R2) |
| EX-O02 | I disagree with the whole approach this licence takes. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | Direct disagreement with the proposal as a whole (V2-R2) |
| EX-O03 | In its present form the licence is unacceptable. Remove the clause that lets a department cancel access whenever it likes. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `fails_as_written` | A rejection of the draft as it stands ('in its present form'); the request does not soften it (V2-R5) |
| EX-O04 | Who gains from this licence apart from a few large companies? | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | The rhetorical question says the proposal benefits only a few: a judgment of its overall effect (V2-R6) |
| EX-O05 | Fine words about openness, but in practice this licence will make public data harder to use. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | The draft-level verdict ('will make public data harder to use') outranks praise of the stated aim (V2-R1; V2-R4) |
| EX-O06 | Adopt CC BY 4.0 instead of creating a new licence. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | Asks for the proposal to be replaced: a stance act against it, not an amendment (V2-R2) |
| EX-O07 | मुझे यह लाइसेंस स्वीकार नहीं है, इसे वापस लिया जाए। | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | Hindi: 'This licence is not acceptable to me; it should be withdrawn' (V2-R2) |
| EX-O08 | I would accept it only once the cancellation clause is deleted. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `fails_as_written` | Acceptance is withheld until a change is made, so the draft as it stands is not accepted (V2-R5) |
| EX-O09 | Great, another licence nobody asked for. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `against` → Q10 `none` | 'Nobody asked for' makes the ironic intent clear (V2-R11) |
| EX-O10 | It will help a few researchers, but on balance it does more harm than good and should be dropped. | **Oppose** | Q6 `draft_level` → Q7 `yes` → Q8 `both` → Q9 `verdict_against` → Q10 `none` | Verdicts both ways; 'on balance' and 'should be dropped' settle it against (V2-R4) |
<!-- END GENERATED: examples:Oppose -->

**Common mistakes:**
- Calling every criticism Oppose. Only a verdict against the proposal is Oppose.
- Treating an angry or sarcastic tone as Oppose without checking what the comment says about the proposal.
- Missing replacement demands ("… instead") and rejections "in its present form". These are Oppose even when a fix is offered.
- Labelling process complaints or general distrust as Oppose.

### 3.3 Neutral

**Definition.** The comment is on topic but contains no verdict on the proposal. A comment whose verdict could only be inferred, from outside knowledge or a guess at the commenter's motive, is also Neutral.

**Include:**
- genuine questions and requests for information;
- facts, descriptions and experience;
- suggestions, requests and recommendations without a verdict;
- criticism or praise of parts (clauses, wording, scope, implementation) without a verdict;
- remarks about the consultation: thanks, criticism of the process, the website;
- general remarks about data or government, including distrust, without a verdict;
- a statement that the commenter is undecided, with no verdict either way;
- comments whose verdict could only be inferred (Q7 `inferred_only`).

**Exclude:**
- comments not about the proposal or its subject at all → `OFF_TOPIC`;
- comments with no content of their own ("ok", "+1") → `NON_SUBSTANTIVE`;
- a verdict whose direction cannot be resolved → **Unclear**;
- a rhetorical question that implies a verdict → **Support** or **Oppose**;
- a short evaluative reaction ("Useless!") → it is a verdict.

**In the tree:** Q6 `none`, or Q7 `inferred_only`.

**Synthetic examples:**

<!-- BEGIN GENERATED: examples:Neutral -->
| ID | SYNTHETIC comment | Label | Tree path | Why |
|---|---|---|---|---|
| EX-N01 | Does this licence also cover data that ministries released before 2016? | **Neutral** | Q6 `none` | A genuine question asks for information; it is not a verdict (V2-R6) |
| EX-N02 | Clause 7 should say who handles complaints about inaccurate datasets. | **Neutral** | Q6 `none` | A suggestion an amendment could meet; no verdict on the proposal (V2-R2) |
| EX-N03 | The attribution rule in clause 3 is too strict for mobile apps; a shorter credit line would do. | **Neutral** | Q6 `none` | Clause criticism with a fix is not opposition, and without a verdict it is not support either (V2-R2) |
| EX-N04 | Thank you for asking citizens to comment on this. | **Neutral** | Q6 `none` | Thanks for the consultation is not a verdict on the proposal (V2-R8) |
| EX-N05 | Several states already run their own data portals under different terms. | **Neutral** | Q6 `none` | A factual observation (V2-R8) |
| EX-N06 | Please publish the datasets as CSV and JSON as well as PDF. | **Neutral** | Q6 `none` | A request with no verdict (V2-R2) |
| EX-N07 | A few weeks is far too short a window to comment on a document like this. | **Neutral** | Q6 `none` | Criticism of the consultation process, not of the proposal (V2-R8) |
| EX-N08 | Government departments never share anything anyway. | **Neutral** | Q6 `none` | Distrust without a verdict on the proposal; 'never' describes behaviour and negates no verdict (V2-R8; V2-R13) |
| EX-N09 | The ministry's previous data policy was rewritten within a year. | **Neutral** | Q6 `draft_level` → Q7 `inferred_only` | Any verdict would have to be guessed from the commenter's motive; the comment states only a fact (V2-R3) |
| EX-N10 | The consultation page is clear and easy to use. | **Neutral** | Q6 `none` | Praise of the consultation page, not of the proposal (V2-R8) |
| EX-N11 | I am not sure what to make of this licence yet. | **Neutral** | Q6 `none` | Saying one is undecided, with no verdict either way, is not a position (V2-R7) |
<!-- END GENERATED: examples:Neutral -->

**Common mistakes:**
- Putting off-topic comments in Neutral. They are `OFF_TOPIC`.
- Using Neutral when a verdict exists but its direction is unclear. That is Unclear, with a reason.
- Treating every question as Neutral. Rhetorical questions carry verdicts.
- Inferring a verdict from what you know about the draft ("they want no attribution, so they must oppose it").

### 3.4 Unclear

**Definition.** The comment contains or signals a verdict on the proposal, but its direction cannot be determined from the comment. Always record exactly one `unclear_reason`.

**Include (with the reason):**
- `MIXED`: verdicts both ways that nothing settles, or a commenter who gives a verdict but says they cannot decide;
- `CONDITIONAL_UNRESOLVED`: a verdict that depends on a condition the comment does not say the draft meets, or that explicitly depends on something not yet known;
- `AMBIGUOUS_TARGET`: a verdict whose target might not be this proposal;
- `MISSING_CONTEXT`: a position that depends on text you cannot see;
- `TRUNCATED`: text cut off before any verdict, or inside a clause opened by a contrast word;
- `SARCASM_UNRESOLVED`: an irony cue without a settled direction.

**Exclude:**
- praise of the proposal plus clause criticism → **Support** (amendable remarks never make a comment mixed);
- a hedged verdict that points one way → that direction, with lower confidence;
- genuine questions, facts and suggestions → **Neutral**;
- a comment you cannot read → defer (LANGUAGE), never Unclear;
- attachment-only, garbled or acknowledgement-only comments → exclusion codes;
- a truncated comment whose verdict is readable, cut outside a contrast clause → label the verdict.

**In the tree:**
- Q6 `refers_to_unseen`, `target_unclear` or `cut_off`;
- Q8 `depends`, `torn` or `sarcasm_unresolved`;
- Q9 `unresolved`;
- Q10 `status_unknown`.

**Synthetic examples:**

<!-- BEGIN GENERATED: examples:Unclear -->
| ID | SYNTHETIC comment | Label | Tree path | Why |
|---|---|---|---|---|
| EX-U01 | This licence will unlock valuable data, but it will also expose personal details about citizens. | **Unclear / MIXED** | Q6 `draft_level` → Q7 `yes` → Q8 `both` → Q9 `unresolved` | Verdicts both ways on the proposal's effects and nothing settles them (V2-R4) |
| EX-U02 | Free reuse sounds right to me, yet releasing this data at all makes me uneasy. I honestly cannot decide. | **Unclear / MIXED** | Q6 `aim_level` → Q7 `yes` → Q8 `torn` | The commenter says they cannot decide; 'free reuse' is a feature remark, not a verdict (V2-R7) |
| EX-U03 | Acceptable to me only if commercial reuse is free of charge. | **Unclear / CONDITIONAL_UNRESOLVED** | Q6 `draft_level` → Q7 `yes` → Q8 `for` → Q10 `status_unknown` | Acceptance depends on a condition the comment does not say the draft meets; do not check the draft yourself (V2-R5) |
| EX-U04 | Whether this licence is any good depends entirely on how the list of exempt data is drawn up. | **Unclear / CONDITIONAL_UNRESOLVED** | Q6 `draft_level` → Q7 `yes` → Q8 `depends` | The commenter's verdict is explicitly suspended (V2-R5) |
| EX-U05 | This scheme has been a failure from day one. | **Unclear / AMBIGUOUS_TARGET** | Q6 `target_unclear` | A verdict whose target could be another scheme (V2-R10) |
| EX-U06 | I agree with the point made by the previous commenter and would extend it to state data. | **Unclear / MISSING_CONTEXT** | Q6 `refers_to_unseen` | The position depends on a comment you cannot see (V2-R10) |
| EX-U07 | With reference to the draft licence placed for public comment, I wish to submit the following points regarding | **Unclear / TRUNCATED** | Q6 `cut_off` | Cut off before any verdict (V2-R10) |
| EX-U08 | The draft is a welcome first step; however, the section on liability puts the entire | **Unclear / TRUNCATED** | Q6 `cut_off` | Cut off inside a clause opened by 'however', so the verdict may be qualified in the missing text (V2-R10) |
| EX-U09 | An 'open' licence for 'open' data. What a time to be alive. | **Unclear / SARCASM_UNRESOLVED** | Q6 `draft_level` → Q7 `yes` → Q8 `sarcasm_unresolved` | Scare quotes signal irony, but the comment does not settle which way it points (V2-R11) |
<!-- END GENERATED: examples:Unclear -->

**Common mistakes:**
- Using Unclear to mean "I'm not sure". Your own uncertainty belongs in `confidence` and `needs_review`.
- Using Unclear for support with suggestions.
- Using `MISSING_CONTEXT` for a bare "agreed", which is `NON_SUBSTANTIVE`.
- Using `TRUNCATED` when a verdict is readable before the cut.
- Leaving `unclear_reason` blank.

## 4. Boundary rules

| Rule | Statement | Examples |
|---|---|---|
| **V2-R1** Target levels | The stance is about the proposal as a whole. Count draft-level verdicts; if there are none, count aim-level verdicts. Part-level remarks never set the stance. A draft-level verdict outranks an aim-level one. | EX-S05, EX-O05 |
| **V2-R2** Verdict test | Only verdicts set the stance: stance acts, and judgments of the proposal's overall worth or effect. Amendable remarks, concerns, suggestions and requests do not, however positive or negative. | EX-S02, EX-N02, EX-N03, EX-O06 |
| **V2-R3** Explicitness | A verdict counts only if the comment itself expresses it: in words, an imperative, a rhetorical question, or irony whose intent the comment makes clear. Never infer one from outside knowledge of the draft or from the commenter's presumed motive. | EX-N09 |
| **V2-R4** Mixed | When verdicts point both ways at the level used, an explicit overall verdict ("overall", "on balance", a closing recommendation) or an explicit minimisation ("minor", "apart from", "a small price") decides. Otherwise the label is Unclear / `MIXED`. Amendable remarks never create Mixed. Intensity, order and length never decide. | EX-S11, EX-S12, EX-O10, EX-U01 |
| **V2-R5** Conditions | Requests and safeguards attached to a verdict do not change it. A verdict withheld until a change, or a rejection of the draft "as it stands" or "in its present form", is Oppose. A verdict that depends on a condition the comment leaves open, or a hypothetical rejection, is Unclear / `CONDITIONAL_UNRESOLVED`. **Do not check the draft yourself.** | EX-S03, EX-O03, EX-O08, EX-U03, EX-U04 |
| **V2-R6** Questions | A genuine question asks for information and is not a verdict. A rhetorical question counts as the statement it implies. A question mark is never a cue on its own. | EX-N01, EX-S06, EX-O04 |
| **V2-R7** Uncertainty and hedges | Hedges ("probably", "I think", "I fear") lower confidence, not direction. "I cannot decide" alongside a verdict → Unclear / `MIXED`. Undecided with no verdict → Neutral. | EX-S09, EX-U02, EX-N11 |
| **V2-R8** Language without a verdict | Politeness, thanks, remarks about the consultation or website, general remarks about data or government, and distrust without a verdict are not verdicts. Tone never decides. | EX-N04, EX-N07, EX-N08, EX-N10 |
| **V2-R9** Short reactions | A one- or two-word evaluative reaction on the consultation ("Excellent!") is a draft-level verdict, with confidence 2 at most. Pure acknowledgements or pointers ("ok", "noted", "+1", "same as above") are `NON_SUBSTANTIVE`. | EX-S10, EX-X03 |
| **V2-R10** Context, target and truncation | Use `MISSING_CONTEXT` only when a position is signalled but depends on unseen text. Use `AMBIGUOUS_TARGET` only when a verdict is present but its target may not be this proposal. Use `TRUNCATED` only when the text is cut before any verdict, or inside a contrast clause. Otherwise label the readable verdict. | EX-U05, EX-U06, EX-U07, EX-U08 |
| **V2-R11** Irony | Treat wording as sincere unless the comment itself contains an irony cue: scare quotes around a positive word, "yeah right", or praise contradicted within the comment. Clear intent → label that direction. A cue without a settled direction → Unclear / `SARCASM_UNRESOLVED`. | EX-O09, EX-U09 |
| **V2-R12** Exclusions and deferral | Exclusion codes are applied in the existing protocol's order (Q1–Q5). `WITHHELD_PRIVACY` is the steward's code. If you cannot read the language, defer (§6). | EX-X01 – EX-X07 |
| **V2-R13** Negation (kept from the 14 Nov rule R13) | Negation is a cue only when it negates a verdict. Negation inside a description, a fact or a question is not a stance cue. | EX-N08, EX-O07 |

### 4.1 Support vs Unclear

- **Explicit endorsement** → Support (V2-R2).
- **Conditional endorsement** → depends on the condition (V2-R5):
  - a safeguard or request attached to support given now → Support;
  - acceptance withheld until the draft is changed → Oppose;
  - a condition the comment leaves open → Unclear / `CONDITIONAL_UNRESOLVED`.
- **Mixed statements** → only verdicts count (V2-R4).
  - A verdict plus amendable criticism → that verdict.
  - Verdicts both ways → an overall verdict or a minimisation decides; otherwise Unclear / `MIXED`.
- **Questions and requests for information** are not verdicts (V2-R6), so they never make a comment Unclear.
- **Uncertainty** (V2-R7):
  - hedges keep the direction;
  - "I can't decide", alongside a verdict → Unclear / `MIXED`;
  - undecided with no verdict → Neutral.

### 4.2 Support vs Neutral

- **Factual observations** → Neutral.
- **Descriptive statements** → Neutral.
- **Requests without a verdict** → Neutral.
- **Positive language without a verdict** → Neutral (V2-R8). This covers politeness, thanks, and praise of the consultation or of open data in general.
- **Praise of the proposal itself**, even a single word → Support (V2-R9).

### 4.3 Oppose

- **Explicit rejection** → Oppose.
- **Direct disagreement** → Oppose.
- **Replacement** ("… instead") → Oppose.
- **Rejection of the draft as it stands**, even with a fix attached → Oppose (V2-R5).
- **Policy criticism without actual opposition**, i.e. amendable criticism → not Oppose. It is Neutral, or Support when a verdict for is also present.
- **Concerns and suggested improvements** → not Oppose on their own.

### 4.4 Neutral vs Unclear

- **Clear factual or descriptive comments** → Neutral.
- **Insufficient context** → Unclear / `MISSING_CONTEXT` only when a position is signalled. Otherwise Neutral, or `NON_SUBSTANTIVE` for a bare acknowledgement.
- **Ambiguous positions** → Unclear with the matching reason: `AMBIGUOUS_TARGET`, `MIXED`, `SARCASM_UNRESOLVED` or `CONDITIONAL_UNRESOLVED`.
- **Unintelligible text** → `UNREADABLE`. Text that only *you* cannot read → defer.

## 5. Unclear reasons

| Reason | Use when | Do not use when (use instead) |
|---|---|---|
| `MIXED` | Verdicts point both ways and the commenter does not settle them; or they give a verdict and say they cannot decide | Praise of the proposal plus clause criticism (Support); undecided with no verdict (Neutral) |
| `CONDITIONAL_UNRESOLVED` | The verdict depends on a condition the comment leaves open ("only if", "if", "depends on"); or a rejection is only hypothetical | A safeguard attached to support given now (Support); acceptance withheld until a stated change (Oppose) |
| `AMBIGUOUS_TARGET` | A verdict is present but may be about another scheme or government in general | Clearly about another policy (`OFF_TOPIC`) |
| `MISSING_CONTEXT` | A position is signalled but depends on a comment, attachment or point you cannot see | A bare "agreed"/"+1" (`NON_SUBSTANTIVE`); a position stated in the comment's own words (label it) |
| `TRUNCATED` | Cut off before any verdict, or inside a clause opened by "but", "however", "although", "yet" or "except" | A readable verdict with the cut elsewhere (label the verdict) |
| `SARCASM_UNRESOLVED` | An irony cue is present and the comment does not settle which way it points | No irony cue (read it as sincere); clear ironic intent (label that direction) |

## 6. Exclusion codes and the language deferral

The codes and their meanings are unchanged from the 14 Nov proposal (D2). Q1–Q5 of the tree apply them in this order:

| Q | Outcome | Use when |
|---|---|---|
| Q1 | `WITHHELD_PRIVACY` | **Steward only.** The text is withheld. The annotator leaves the row blank. |
| Q2 | **Defer (LANGUAGE)** | You cannot read the comment's language. Leave `stance`, `exclusion_code`, `confidence` and `unclear_reason` blank, set `needs_review = yes` with reason `LANGUAGE`, and write a rationale. The item goes to an annotator who reads the language. No machine translation. |
| Q3 | `UNREADABLE` | Garbled text or broken encoding that nobody could read |
| Q4 | `ATTACHMENT_ONLY` | The content is only in an attachment or link that was not saved, and the visible text carries no position |
| Q4 | `NON_SUBSTANTIVE` | Only an acknowledgement or a pointer to another comment: "ok", "noted", "+1", "agreed", "same as above" |
| Q5 | `OFF_TOPIC` | Clearly about something other than the draft licence, government data release or reuse, or this consultation, however strong the opinion |

<!-- BEGIN GENERATED: examples:Exclusion -->
| ID | SYNTHETIC comment | Label | Tree path | Why |
|---|---|---|---|---|
| EX-X01 | Please repair the street lights in our colony first. | **EXCLUDE OFF_TOPIC** | Q5 `no` | About something other than the proposal (V2-R12) |
| EX-X02 | The new tax rules are a disaster for small shops. | **EXCLUDE OFF_TOPIC** | Q5 `no` | A strong opinion on another subject is still off topic (V2-R12) |
| EX-X03 | Noted. +1 | **EXCLUDE NON_SUBSTANTIVE** | Q4 `acknowledgement_only` | Only an acknowledgement (V2-R9; V2-R12) |
| EX-X04 | My detailed comments are in the attached file. | **EXCLUDE ATTACHMENT_ONLY** | Q4 `attachment_only` | The content is only in an attachment that was not saved (V2-R12) |
| EX-X05 | ksj@@ 7 7 ;; mnnq xx | **EXCLUDE UNREADABLE** | Q3 `no` | Garbled text (V2-R12) |
| EX-X06 | (no text shown: withheld by the data steward) | **EXCLUDE WITHHELD_PRIVACY** | Q1 `withheld` | Steward-only code; the annotator leaves the row blank (V2-R12) |
| EX-X07 | (a comment in a script you cannot read) | **DEFER (LANGUAGE)** | Q2 `cannot_read` | Defer to an annotator who reads the language; no label is given (V2-R12) |
<!-- END GENERATED: examples:Exclusion -->

## 7. Recording each item

| Field | Rule |
|---|---|
| Label | **Exactly one** of: a stance, an exclusion code, or a LANGUAGE deferral |
| `unclear_reason` | Required for Unclear, and blank otherwise |
| `confidence` | **3** if an explicit cue decided every answer. **2** if you needed a precedence or settling rule (draft over aim, Q9), a hedge, a short reaction, a rhetorical question or clear irony. **1** if any answer was a coin flip. Leave it blank for deferrals. |
| `needs_review` | `yes`/`no` for every item. Reasons: `BORDERLINE` (set it whenever confidence is 1), `LANGUAGE`, `PRIVACY` (an identifier is still visible), `GUIDELINE_GAP` (no rule fits) and `OTHER`. A confident label can still need review. |
| `rationale` | **Required for every item**: at least 3 words, in your own words. Give the question(s) that decided the label and the cue, for example `Q8 for: 'welcome'; Q10 none`. Quote at most a few cue words, and never names, emails, phone numbers or ID numbers. |
| `clause_referenced` | Clause numbers (`2;5`), `general` or `none` |
| `concern_type` | One primary code: `attribution_terms`, `restrictions_scope`, `liability_warranty`, `privacy_security`, `formats_access`, `data_quality`, `rights_ip_licensing`, `commercial_use_fees`, `governance_enforcement`, `awareness_capacity`, `other` or `none` |
| `requested_action` | A verb phrase of up to 20 words, `none` or `unclear`, filled only if the text asks for something. This is where suggestions and amendments are kept. |
| `annotator_id` | Your own ID, on every row |

## 8. Annotation procedure

| # | Rule |
|---|---|
| P1 | **Work independently.** Don't see or discuss the other annotator's labels, rationales or sheet, or any model output, until both sheets are submitted and validated. |
| P2 | **Same approved text.** Both annotators receive sheets that `materialize_text` made from the same steward-approved export. `agreement measure` refuses any item whose text differs between the sheets. |
| P3 | **No discussion of labels before submission.** Questions about the rules go to the codebook owner, who answers both annotators in writing and logs the answer in `ANNOTATION_CHANGELOG.md`. |
| P4 | **One primary label per comment** (§7). |
| P5 | **Rationale for every item.** |
| P6 | **`confidence` and `needs_review` for every item.** |
| P7 | **`unclear_reason` for every Unclear.** |
| P8 | **Exclusion codes only as in §6.** `WITHHELD_PRIVACY` is the steward's. |
| P9 | **Use only the comment.** Don't look up the draft, the web or other comments. |
| P10 | **Two different people.** Record your own `annotator_id` on every row. Each sheet has one person, and the two sheets come from two different people; `agreement` refuses the same ID on both sides. |
| P11 | **Validate before submitting:** `python -m ml.indian_stance.validate_annotations <sheet>`. Fix every error. |
| P12 | **Disagreements go to adjudication after both have submitted.** The adjudicator records `adjudicator_id`. Never change a submitted sheet afterwards. |

## 9. Privacy

- Annotate only steward-approved, redacted text.
- Never type identifiers into any field. If you see one in the approved text, set `needs_review = yes` with reason `PRIVACY`.
- Never paste comment text into chat or AI tools, email or cloud folders.
- Documents and tests use synthetic examples only.

## 10. Summary of changes from the 14 Nov proposal

| Topic | 14 Nov proposal | v2 revision |
|---|---|---|
| Clause criticism plus a fix (old R1) | Support ("keeps the licence") | No verdict → Neutral; with a verdict for → Support (V2-R2) |
| Mixed (old R2/R3) | Overall verdict or minor framing, otherwise MIXED | Same signals; only verdicts count; draft level outranks aim level (V2-R1, V2-R4) |
| Conditions (old R4–R6) | Decided by knowledge of the draft ("already met", "core objection") | Decided by the comment's own wording; no outside lookup (V2-R5) |
| Explicitness, questions, hedges, short reactions, irony cue | Not stated | V2-R3, V2-R6, V2-R7, V2-R9, V2-R11 |
| Truncation (old R11) | Label the visible position | Also `TRUNCATED` when the cut falls inside a contrast clause (V2-R10) |
| Rationale | Required for Oppose, Unclear, exclusions and `needs_review = yes` | Required for every item; the validator enforces it |
| Language | "Leave the labels blank; `needs_review = LANGUAGE`", which the validator rejected | The same deferral, now accepted by the validator |
| Procedure | Independent, no discussion | Adds: same approved text, annotator IDs, single label, no outside lookup, written rule clarifications (P1–P12) |

The full rationale and the evidence are in [ANNOTATION_PROTOCOL_REVISION_v2.md](../../reports/ANNOTATION_PROTOCOL_REVISION_v2.md).

## 11. Relation to the existing decisions D1–D8

v2 keeps every existing decision that applies to MyGov. None of them is taken, reversed or pre-empted here. The decision register is in [INDIAN_STANCE_CODEBOOK_REVIEW.md](INDIAN_STANCE_CODEBOOK_REVIEW.md) and [ANNOTATION_CHANGELOG.md](ANNOTATION_CHANGELOG.md).

| Decision | Subject | How v2 treats it |
|---|---|---|
| **D1** | Four classes; `Mixed` folded into a net direction or Unclear / `MIXED` | **Kept.** Four labels only; mixed comments follow V2-R4. |
| **D2** | Off-topic comments are an exclusion, not Neutral | **Kept.** Q5 → `OFF_TOPIC`; Neutral is only for on-topic comments without a verdict (§6). |
| **D3** | One representative per duplicate group, with member IDs kept | **Kept.** Label each item once; `member_comment_ids` lists every source comment. |
| **D4** | No `sentiment` field in the stance batch | **Kept.** No sentiment is collected, and tone never decides a label (V2-R8). |
| **D5** | Tweet stance targets | **Not applicable.** This codebook is for MyGov only; tweets keep their own guide and remain blocked. |
| **D6** | Adopt the codebook after the pilot | **Pending.** This document is the candidate for adoption. |
| **D7** | Adopt the v2 tweet sampling plan | **Not applicable** (tweets). |
| **D8** | The duplicate pair inside the tweet locked test | **Not applicable** (tweets). |

The new decisions this revision needs (D9–D12) are listed in [ANNOTATION_PROTOCOL_REVISION_v2.md](../../reports/ANNOTATION_PROTOCOL_REVISION_v2.md) §7.
