# Labelling sprint guide: 250 MyGov comments (codebook v2)

One page for annotators A and B. The rules are in [STANCE_CODEBOOK_v2.md](STANCE_CODEBOOK_v2.md) (proposed v2). The questions in order are in [ANNOTATOR_QUICK_REFERENCE_v2.md](ANNOTATOR_QUICK_REFERENCE_v2.md). **Every example below is synthetic**, taken from [STANCE_CODEBOOK_v2_EXAMPLES.csv](STANCE_CODEBOOK_v2_EXAMPLES.csv); none is a MyGov comment.

**The sample.** 250 comments on the draft Government Open Data Use License – India (2016), drawn with a fixed seed by `python -m ml.indian_stance.labelling_sprint prepare`:
- The 49 pilot items are left out.
- Every Devanagari, mixed-script and other-script item is included.
- The rest is a stratified sample of the English-script items by length, and by whether the comment is cut off, has an attachment or was submitted more than once.

You see the text after a steward has removed names and identifiers.

**Target.** The writer's position on the draft licence and on releasing government data under it. Tone is not stance.

| Label | Use when | Synthetic example |
|---|---|---|
| **Support** | The comment gives a verdict *for* the proposal, even alongside criticism or a safeguard ("as long as…"). | "I welcome this draft licence and hope it is notified soon." (EX-S01)<br>"यह लाइसेंस एक अच्छी पहल है, इसे जल्द लागू किया जाना चाहिए।" (EX-S08) |
| **Oppose** | A verdict *against* it, including "withdraw", "use X instead", or acceptance withheld until something changes. | "This draft should be withdrawn; it protects departments rather than the public." (EX-O01)<br>"Adopt CC BY 4.0 instead of creating a new licence." (EX-O06) |
| **Neutral** | No verdict: questions, suggestions, clause criticism, facts, thanks, remarks about the consultation. | "Clause 7 should say who handles complaints about inaccurate datasets." (EX-N02) |
| **Unclear** + reason | There is a verdict, but you cannot settle its direction: `MIXED`, `CONDITIONAL_UNRESOLVED`, `AMBIGUOUS_TARGET`, `MISSING_CONTEXT`, `TRUNCATED`, `SARCASM_UNRESOLVED`. | "Acceptable to me only if commercial reuse is free of charge." (EX-U03, CONDITIONAL_UNRESOLVED) |
| **Exclusion code** instead of a stance | `OFF_TOPIC`, `NON_SUBSTANTIVE`, `ATTACHMENT_ONLY`, `UNREADABLE` (`WITHHELD_PRIVACY` is set by the steward). | "Please repair the street lights in our colony first." (EX-X01, OFF_TOPIC)<br>"Noted. +1" (EX-X03, NON_SUBSTANTIVE) |

**Four rules that decide most cases:**
1. Only verdicts count.
2. Criticism is not opposition, and a suggestion is not support.
3. "Only once clause X goes" means Oppose. "Only if Y", where you can't tell whether the draft does Y, means Unclear / CONDITIONAL_UNRESOLVED.
4. Your own doubt goes in `confidence` (1–3) and `needs_review`, never in Unclear.

**Hindi and other scripts.** If you cannot read a comment, do not guess. Defer it: set `needs_review = yes` with reason `LANGUAGE`, write a rationale, and leave the labels blank. Deferred items get a label only when a reader of that language annotates them, so the sprint needs at least one annotator who reads Hindi.

**Every row needs:**
- one stance **or** one exclusion code;
- `unclear_reason` with every Unclear;
- `confidence`;
- `needs_review`;
- a rationale of at least 3 words that names the deciding cue (for example `Q8 for: 'welcome'; Q10 none`);
- your `annotator_id`.

Validate before handing in: `python -m ml.indian_stance.validate_annotations <your sheet>`.

**Never:**
- discuss items before both sheets are in;
- look at the other sheet or at any model output;
- look anything up;
- type names or contact details into a field;
- paste comment text into chat, AI tools, email or cloud folders.

**After both sheets are in:**
1. `python -m ml.indian_stance.labelling_sprint agree --a <A sheet> --b <B sheet>` reports Cohen's kappa and lists the items to adjudicate, by ID only.
2. The adjudicator fills `adjudication_sheet.csv`.
3. `python -m ml.indian_stance.labelling_sprint finetune --a … --b … --adjudication <filled sheet>` builds the label file and compares fine-tuned MuRIL with zero-shot by macro-F1.
