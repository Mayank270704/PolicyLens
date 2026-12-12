"""Deterministic stance decision tree — MyGov stance codebook v2 (post-pilot revision, PROPOSED).

A human annotator answers the questions in docs/annotation/STANCE_DECISION_TREE_v2.md in order. Every
combination of answers leads to exactly one outcome: a stance (with an unclear_reason for Unclear), an
exclusion code, or a language deferral. This module mirrors the documents so the rules can be tested for
consistency (tests/unit/test_stance_codebook_v2.py) and so the documents' generated blocks stay in sync.

It never labels a comment: the answers are always a person's. The synthetic examples it loads are written for
the codebook and are not MyGov comments.

    python -m ml.indian_stance.stance_decision_tree --block tree          # print the generated question table
    python -m ml.indian_stance.stance_decision_tree --block examples:Support
    python -m ml.indian_stance.stance_decision_tree --fill docs/annotation/STANCE_CODEBOOK_v2.md   # regenerate blocks
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ml.indian_stance.common import REPO_ROOT

CODEBOOK_VERSION = "mygov_stance_codebook_v2_post_pilot (2026-11-25, PROPOSED - adoption pending, D6)"
EXAMPLES_PATH = REPO_ROOT / "docs" / "annotation" / "STANCE_CODEBOOK_v2_EXAMPLES.csv"
QUESTION_IDS = tuple(f"Q{i}" for i in range(1, 11))
EXAMPLE_GROUPS = ("Support", "Oppose", "Neutral", "Unclear", "Exclusion")


class DecisionError(ValueError):
    pass


@dataclass(frozen=True)
class Outcome:
    stance: str = ""
    unclear_reason: str = ""
    exclusion_code: str = ""
    defer: str = ""                 # "LANGUAGE": no label is given; the item goes to an annotator who reads it
    set_by: str = "annotator"       # "steward" for WITHHELD_PRIVACY

    @property
    def label(self) -> str:
        if self.defer:
            return f"DEFER ({self.defer})"
        if self.exclusion_code:
            return f"EXCLUDE {self.exclusion_code}"
        return f"{self.stance} / {self.unclear_reason}" if self.unclear_reason else self.stance


@dataclass(frozen=True)
class Option:
    code: str
    text: str
    goto: "str | Outcome"


@dataclass(frozen=True)
class Question:
    qid: str        # the ID annotators see (Q1-Q10)
    title: str
    text: str
    options: tuple


SUPPORT, OPPOSE, NEUTRAL = Outcome(stance="Support"), Outcome(stance="Oppose"), Outcome(stance="Neutral")


def unclear(reason: str) -> Outcome:
    return Outcome(stance="Unclear", unclear_reason=reason)


def exclude(code: str, set_by: str = "annotator") -> Outcome:
    return Outcome(exclusion_code=code, set_by=set_by)


_Q10_TEXT = "Is the verdict made to depend on a condition?"
TREE: dict[str, Question] = {
    "Q1": Question("Q1", "Text shown", "Is the comment's text shown in your sheet?", (
        Option("shown", "Yes", "Q2"),
        Option("withheld", "No: the data steward withheld it (leave the row blank; the steward records the code)",
               exclude("WITHHELD_PRIVACY", set_by="steward")))),
    "Q2": Question("Q2", "Language", "Can you read the language(s) the comment is written in?", (
        Option("readable", "Yes", "Q3"),
        Option("cannot_read", "No: defer (stance and exclusion blank; needs_review = yes, LANGUAGE; rationale)",
               Outcome(defer="LANGUAGE")))),
    "Q3": Question("Q3", "Intelligible", "Can anyone make sense of the text (more than garbled characters or broken "
                   "encoding)?", (
        Option("yes", "Yes", "Q4"),
        Option("no", "No", exclude("UNREADABLE")))),
    "Q4": Question("Q4", "Own content", "Does the comment say something of its own?", (
        Option("yes", "Yes: any statement, question, request or evaluation, even one evaluative word", "Q5"),
        Option("attachment_only", "Only points to an attachment or a link", exclude("ATTACHMENT_ONLY")),
        Option("acknowledgement_only", "Only acknowledges or points to another comment ('ok', 'noted', '+1', "
               "'agreed', 'same as above')", exclude("NON_SUBSTANTIVE")))),
    "Q5": Question("Q5", "On topic", "Could any part be about the draft licence, releasing or reusing government "
                   "data, or this consultation?", (
        Option("yes", "Yes (including 'possibly about the proposal')", "Q6"),
        Option("no", "No: clearly about something else, however strong the opinion", exclude("OFF_TOPIC")))),
    "Q6": Question("Q6", "Verdict present", "Does the comment contain a verdict on the proposal, stated or implied? "
                   "A verdict is a stance act (support, welcome, adopt / oppose, reject, withdraw, replace) or a "
                   "judgment of the proposal's overall worth or effect (good, much-needed, will help / bad, harmful, "
                   "useless, will hurt). Remarks an amendment could meet (a feature, clause, wording, scope, "
                   "procedure or implementation), concerns, suggestions, requests, genuine questions, facts and "
                   "process remarks are not verdicts.", (
        Option("draft_level", "Yes, about the draft or 'this' proposal, initiative or step", "Q7"),
        Option("aim_level", "Yes, but only about its aim: opening up government data for reuse", "Q7"),
        Option("none", "No verdict", NEUTRAL),
        Option("refers_to_unseen", "A position is signalled but depends on text you cannot see",
               unclear("MISSING_CONTEXT")),
        Option("target_unclear", "A verdict is present but you cannot tell whether its target is this proposal",
               unclear("AMBIGUOUS_TARGET")),
        Option("cut_off", "The text is cut off before any verdict, or inside a clause opened by a contrast word "
               "('but', 'however', 'although')", unclear("TRUNCATED")))),
    "Q7": Question("Q7", "Explicit", "Is the verdict expressed by the comment itself: in its words, an imperative, a "
                   "rhetorical question, or sarcasm whose intent the comment makes clear?", (
        Option("yes", "Yes", "Q8"),
        Option("inferred_only", "No: it could only be inferred from outside knowledge of the draft or by guessing "
               "the commenter's motive", NEUTRAL))),
    "Q8": Question("Q8", "Direction", "Counting only verdicts at the level chosen in Q6 (draft level outranks aim "
                   "level), which way do they point?", (
        Option("for", "For only", "Q10F"),
        Option("against", "Against only", "Q10A"),
        Option("both", "Both", "Q9"),
        Option("depends", "The commenter says the verdict depends on something not yet known",
               unclear("CONDITIONAL_UNRESOLVED")),
        Option("torn", "The commenter says they cannot decide", unclear("MIXED")),
        Option("sarcasm_unresolved", "An irony cue is present but the comment does not settle which way it points",
               unclear("SARCASM_UNRESOLVED")))),
    "Q9": Question("Q9", "Resolution", "Does the commenter settle the conflict between the two directions?", (
        Option("verdict_for", "An explicit overall verdict for ('overall', 'on balance', a closing 'please adopt it')",
               "Q10F"),
        Option("verdict_against", "An explicit overall verdict against", "Q10A"),
        Option("against_minimised", "The negative side is called minor or set aside ('a small issue', 'apart from')",
               "Q10F"),
        Option("for_minimised", "The positive side is called minor or set aside", "Q10A"),
        Option("unresolved", "No (intensity, order and length do not settle it)", unclear("MIXED")))),
    "Q10F": Question("Q10", "Condition", _Q10_TEXT + " (after a verdict FOR)", (
        Option("none", "No; or only requests or safeguards attached to it ('please add X', 'as long as privacy is "
               "protected'); or the comment says the condition is already met", SUPPORT),
        Option("fails_as_written", "Yes, and the comment says or presupposes the draft as it stands fails it "
               "(worded as a change: 'once clause 4 is removed', 'only if the fee is dropped')", OPPOSE),
        Option("status_unknown", "Yes, and the comment does not say whether the draft meets it ('only if reuse is "
               "free', 'if personal data is excluded')", unclear("CONDITIONAL_UNRESOLVED")))),
    "Q10A": Question("Q10", "Condition", _Q10_TEXT + " (after a verdict AGAINST)", (
        Option("none", "No", OPPOSE),
        Option("fails_as_written", "A rejection of the draft as it stands ('unacceptable unless clause 4 goes', "
               "'cannot accept it in its present form')", OPPOSE),
        Option("status_unknown", "The rejection is only hypothetical ('if it ever charged fees, I would oppose it')",
               unclear("CONDITIONAL_UNRESOLVED")))),
}
ROOT = "Q1"


def decide(answers: dict, strict: bool = True) -> tuple[Outcome, list[tuple[str, str]]]:
    """Follow the tree with a person's answers ({'Q1': 'shown', ...}). Returns (outcome, path).

    Refuses a missing answer on the path, an answer that is not an option, and (strict) answers recorded for
    questions that are not on the path, which would mean the record is internally inconsistent."""
    node, path = ROOT, []
    while True:
        q = TREE[node]
        code = str(answers.get(q.qid, "") or "").strip()
        if not code:
            raise DecisionError(f"{q.qid} ({q.title}) must be answered on this path")
        opt = next((o for o in q.options if o.code == code), None)
        if opt is None:
            raise DecisionError(f"{q.qid}: '{code}' is not an option here; choose one of {[o.code for o in q.options]}")
        path.append((q.qid, code))
        if isinstance(opt.goto, Outcome):
            if strict:
                asked = {qid for qid, _ in path}
                extra = sorted(k for k, v in answers.items() if str(v or "").strip() and k not in asked)
                if extra:
                    raise DecisionError(f"answers recorded for questions not on this path: {extra}")
            return opt.goto, path
        node = opt.goto


def walk(node: str = ROOT, path: tuple = ()):
    """Yield (path, outcome) for every route through the tree."""
    q = TREE[node]
    for o in q.options:
        p = path + ((q.qid, o.code),)
        if isinstance(o.goto, Outcome):
            yield p, o.goto
        else:
            yield from walk(o.goto, p)


def _goto_text(goto) -> str:
    if isinstance(goto, Outcome):
        return f"**{goto.label}**" + (" (set by the steward)" if goto.set_by == "steward" else "")
    return TREE[goto].qid + (" (for)" if goto == "Q10F" else " (against)" if goto == "Q10A" else "")


def render_tree_table() -> str:
    rows = ["| Q | Question | Answer | Go to / outcome |", "|---|---|---|---|"]
    for key, q in TREE.items():
        for i, o in enumerate(q.options):
            head = f"**{q.qid}** {q.title}" + (" (for)" if key == "Q10F" else " (against)" if key == "Q10A" else "")
            rows.append(f"| {head if i == 0 else ''} | {q.text if i == 0 else ''} | `{o.code}`: {o.text} | "
                        f"{_goto_text(o.goto)} |")
    return "\n".join(rows)


# ---- synthetic examples ---------------------------------------------------------------------------------

EXAMPLE_FIELDS = ["example_id", "group", "text", "expected_stance", "expected_unclear_reason",
                  "expected_exclusion_code", "expected_defer", *QUESTION_IDS, "rules", "tags", "why"]


def load_examples(path: Path = EXAMPLES_PATH) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and list(rows[0]) != EXAMPLE_FIELDS:
        raise DecisionError(f"{path.name} columns differ from {EXAMPLE_FIELDS}")
    return rows


def expected_outcome(ex: dict) -> Outcome:
    code = ex["expected_exclusion_code"]
    return Outcome(stance=ex["expected_stance"], unclear_reason=ex["expected_unclear_reason"], exclusion_code=code,
                   defer=ex["expected_defer"], set_by="steward" if code == "WITHHELD_PRIVACY" else "annotator")


def example_answers(ex: dict) -> dict:
    return {q: ex[q] for q in QUESTION_IDS if ex[q].strip()}


def _path_text(path) -> str:
    keep = [(q, c) for q, c in path if q not in ("Q1", "Q2", "Q3", "Q4", "Q5") or c not in
            ("shown", "readable", "yes")]
    return " → ".join(f"{q} `{c}`" for q, c in keep)


def render_examples(group: str, path: Path = EXAMPLES_PATH) -> str:
    rows = ["| ID | SYNTHETIC comment | Label | Tree path | Why |", "|---|---|---|---|---|"]
    for ex in load_examples(path):
        if ex["group"] != group:
            continue
        outcome, route = decide(example_answers(ex))
        rows.append(f"| {ex['example_id']} | {ex['text']} | **{outcome.label}** | {_path_text(route)} | "
                    f"{ex['why']} ({ex['rules']}) |")
    return "\n".join(rows)


def block(name: str) -> str:
    if name == "tree":
        return render_tree_table()
    if name.startswith("examples:") and name.split(":", 1)[1] in EXAMPLE_GROUPS:
        return render_examples(name.split(":", 1)[1])
    raise DecisionError(f"unknown block '{name}'")


BLOCK_RE = re.compile(r"<!-- BEGIN GENERATED: (?P<name>\S+) -->\n(?P<body>.*?)<!-- END GENERATED: (?P=name) -->", re.S)


def fill_blocks(text: str) -> str:
    """Replace every generated block in a document with the current rendering (nothing else is touched)."""
    return BLOCK_RE.sub(lambda m: f"<!-- BEGIN GENERATED: {m['name']} -->\n{block(m['name'])}\n"
                                  f"<!-- END GENERATED: {m['name']} -->", text)


def stale_blocks(text: str) -> list[str]:
    """Names of generated blocks whose content no longer matches the code and the examples file."""
    return [m["name"] for m in BLOCK_RE.finditer(text) if m["body"] != block(m["name"]) + "\n"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--block", help="print one block: tree | examples:<Support|Oppose|Neutral|Unclear|Exclusion>")
    g.add_argument("--fill", help="regenerate the generated blocks of this Markdown file in place")
    a = ap.parse_args(argv)
    try:
        if a.block:
            print(block(a.block))
        else:
            p = Path(a.fill)
            p.write_text(fill_blocks(p.read_text(encoding="utf-8")), encoding="utf-8")
            print(f"filled {p}")
    except DecisionError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
