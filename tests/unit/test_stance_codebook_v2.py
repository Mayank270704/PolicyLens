"""Codebook v2 (post-pilot revision): the decision tree is deterministic and complete, every synthetic example
reaches its stated label, the documents match the code, the four-label taxonomy is unchanged, the validator
accepts every outcome the tree can produce, and the old versions are preserved. SYNTHETIC DATA ONLY."""
import re
from collections import Counter

import pandas as pd
import pytest

from ml.indian_stance import agreement, validate_annotations
from ml.indian_stance import annotation_schema as S
from ml.indian_stance import stance_decision_tree as T
from ml.indian_stance.common import REPO_ROOT

DOCS = REPO_ROOT / "docs" / "annotation"
CODEBOOK, TREE_DOC, QUICK = DOCS / "STANCE_CODEBOOK_v2.md", DOCS / "STANCE_DECISION_TREE_v2.md", \
    DOCS / "ANNOTATOR_QUICK_REFERENCE_v2.md"
REPORT = REPO_ROOT / "reports" / "ANNOTATION_PROTOCOL_REVISION_v2.md"
IAA = REPO_ROOT / "reports" / "INTER_ANNOTATOR_AGREEMENT_MYGOV_PILOT_49.md"
PATHS = list(T.walk())
EXAMPLES = T.load_examples()
OUTCOMES = {o for _, o in PATHS}


def read(p):
    return p.read_text(encoding="utf-8")


# ---- taxonomy -----------------------------------------------------------------------------------------------

def test_four_label_taxonomy_and_codes_are_unchanged():
    assert S.STANCE_LABELS == ("Support", "Oppose", "Neutral", "Unclear")
    assert S.UNCLEAR_REASONS == ("MIXED", "AMBIGUOUS_TARGET", "CONDITIONAL_UNRESOLVED", "MISSING_CONTEXT",
                                 "TRUNCATED", "SARCASM_UNRESOLVED")
    assert S.EXCLUSION_CODES == ("OFF_TOPIC", "NON_SUBSTANTIVE", "ATTACHMENT_ONLY", "UNREADABLE", "WITHHELD_PRIVACY")
    assert {o.stance for o in OUTCOMES} - {""} == set(S.STANCE_LABELS)          # no fifth class anywhere


# ---- the tree is deterministic and complete ---------------------------------------------------------------

def test_every_route_ends_in_exactly_one_valid_outcome():
    for path, out in PATHS:
        kinds = [bool(out.stance), bool(out.exclusion_code), bool(out.defer)]
        assert sum(kinds) == 1, (path, out)
        assert (out.stance == "Unclear") == bool(out.unclear_reason), (path, out)
        if out.stance:
            assert out.stance in S.STANCE_LABELS
        if out.unclear_reason:
            assert out.unclear_reason in S.UNCLEAR_REASONS
        if out.exclusion_code:
            assert out.exclusion_code in S.EXCLUSION_CODES
        if out.defer:
            assert out.defer == S.DEFERRAL_REASON
        assert T.decide(dict(path)) == (out, list(path))                     # walking and deciding agree


def test_questions_are_asked_in_order_without_repeats():
    for path, _ in PATHS:
        nums = [int(q[1:]) for q, _ in path]
        assert nums == sorted(set(nums)) and nums[0] == 1, path
    assert {q for path, _ in PATHS for q, _ in path} == set(T.QUESTION_IDS)
    assert len(PATHS) == 56


def test_every_label_reason_code_and_the_deferral_are_reachable():
    assert {o.stance for o in OUTCOMES if o.stance} == set(S.STANCE_LABELS)
    assert {o.unclear_reason for o in OUTCOMES if o.unclear_reason} == set(S.UNCLEAR_REASONS)
    assert {o.exclusion_code for o in OUTCOMES if o.exclusion_code} == set(S.EXCLUSION_CODES)
    assert {o.defer for o in OUTCOMES if o.defer} == {"LANGUAGE"}
    assert [o for o in OUTCOMES if o.set_by == "steward"] == [T.exclude("WITHHELD_PRIVACY", set_by="steward")]


def test_every_node_is_reachable_and_options_are_unique():
    seen, todo = set(), [T.ROOT]
    while todo:
        k = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        codes = [o.code for o in T.TREE[k].options]
        assert len(codes) == len(set(codes)), k
        todo += [o.goto for o in T.TREE[k].options if isinstance(o.goto, str)]
    assert seen == set(T.TREE)


def test_decide_refuses_incomplete_unknown_or_inconsistent_answers():
    ok = {"Q1": "shown", "Q2": "readable", "Q3": "yes", "Q4": "yes", "Q5": "yes", "Q6": "none"}
    assert T.decide(ok)[0] == T.NEUTRAL
    with pytest.raises(T.DecisionError, match="Q6"):
        T.decide({k: v for k, v in ok.items() if k != "Q6"})
    with pytest.raises(T.DecisionError, match="not an option"):
        T.decide({**ok, "Q6": "probably"})
    with pytest.raises(T.DecisionError, match="not on this path"):
        T.decide({**ok, "Q9": "verdict_for"})                     # Q9 is never asked on a Neutral route
    assert T.decide({**ok, "Q9": "verdict_for"}, strict=False)[0] == T.NEUTRAL


@pytest.mark.parametrize("tag,must_include", [
    ("question", {"Neutral", "Support", "Oppose"}),       # questions are not automatically Neutral
    ("criticism", {"Neutral", "Support"}),                # criticism is not automatically Oppose
    ("conditional", {"Support", "Oppose", "Unclear"}),    # conditions do not map to one label
    ("mixed", {"Support", "Oppose", "Unclear"}),          # mixed wording is not automatically Unclear
])
def test_no_automatic_shortcuts_in_the_examples(tag, must_include):
    labels = {e["expected_stance"] for e in EXAMPLES if tag in [t.strip() for t in e["tags"].split(";")]}
    assert must_include <= labels, (tag, labels)


def test_criticism_without_a_verdict_is_never_oppose():
    for e in EXAMPLES:
        tags = [t.strip() for t in e["tags"].split(";")]
        if "criticism" in tags and e["Q6"] == "none":
            assert e["expected_stance"] == "Neutral", e["example_id"]


# ---- synthetic examples -------------------------------------------------------------------------------------

@pytest.mark.parametrize("ex", EXAMPLES, ids=[e["example_id"] for e in EXAMPLES])
def test_each_example_reaches_its_stated_label(ex):
    assert T.decide(T.example_answers(ex))[0] == T.expected_outcome(ex)


def test_examples_cover_every_class_reason_and_code():
    groups = Counter(e["group"] for e in EXAMPLES)
    assert all(groups[c] >= 5 for c in S.STANCE_LABELS), groups          # at least five per class
    for e in EXAMPLES:
        if e["group"] in S.STANCE_LABELS:
            assert e["expected_stance"] == e["group"], e["example_id"]
    assert {e["expected_unclear_reason"] for e in EXAMPLES} - {""} == set(S.UNCLEAR_REASONS)
    assert {e["expected_exclusion_code"] for e in EXAMPLES} - {""} == set(S.EXCLUSION_CODES)
    assert any(e["expected_defer"] == "LANGUAGE" for e in EXAMPLES)


def test_examples_are_unique_labelled_synthetic_and_table_safe():
    ids, texts = [e["example_id"] for e in EXAMPLES], [e["text"] for e in EXAMPLES]
    assert len(set(ids)) == len(ids) and len(set(texts)) == len(texts)
    assert all(re.fullmatch(r"EX-[SONUX]\d\d", i) for i in ids)
    assert all("|" not in e["text"] and "|" not in e["why"] for e in EXAMPLES)
    rule_ids = {r.strip() for e in EXAMPLES for r in e["rules"].split(";")}
    defined = set(re.findall(r"\*\*(V2-R\d+)\*\*", read(CODEBOOK)))
    assert rule_ids <= defined, rule_ids - defined
    assert "SYNTHETIC" in read(CODEBOOK) and "SYNTHETIC" in T.render_examples("Support")


# ---- documents match the code -------------------------------------------------------------------------------

@pytest.mark.parametrize("doc,blocks", [
    (CODEBOOK, ["examples:Support", "examples:Oppose", "examples:Neutral", "examples:Unclear", "examples:Exclusion"]),
    (TREE_DOC, ["tree"]),
])
def test_generated_blocks_in_the_documents_are_current(doc, blocks):
    text = read(doc)
    assert [m["name"] for m in T.BLOCK_RE.finditer(text)] == blocks
    assert T.stale_blocks(text) == []


def test_documents_define_every_rule_and_question():
    codebook = read(CODEBOOK)
    assert set(re.findall(r"\*\*(V2-R\d+)\*\*", codebook)) == {f"V2-R{i}" for i in range(1, 14)}
    for doc in (TREE_DOC, QUICK):
        assert all(f"| {q} |" in read(doc) or f"**{q}**" in read(doc) for q in T.QUESTION_IDS), doc
    for p in ("P1", "P2", "P3", "P10", "P11", "P12"):
        assert f"| {p} |" in codebook


# ---- the validator agrees with the tree -------------------------------------------------------------------

def _row_for(out: T.Outcome) -> dict:
    row = {f: "" for f in S.label_fields("mygov")}
    row.update(annotator_id="annotator_A", rationale="decided by the tree path")
    if out.defer:
        row.update(needs_review="yes", needs_review_reason="LANGUAGE")
    else:
        row.update(stance=out.stance, unclear_reason=out.unclear_reason, exclusion_code=out.exclusion_code,
                   confidence="2", needs_review="no")
    return row


def test_validator_accepts_every_outcome_the_tree_can_produce():
    for out in OUTCOMES:
        assert S.validate_label_row(_row_for(out), "mygov") == [], out


@pytest.mark.parametrize("stance", S.STANCE_LABELS)
def test_validator_requires_a_rationale_for_every_label(stance):
    row = _row_for(T.Outcome(stance=stance, unclear_reason="MIXED" if stance == "Unclear" else ""))
    row["rationale"] = ""
    assert any("rationale" in p for p in S.validate_label_row(row, "mygov"))


def _sheet(tmp_path, name, annotator, decisions):
    rows = []
    for i, d in enumerate(decisions):
        r = {f: "" for f in S.MYGOV_BATCH_FIELDS}
        r.update(item_id=f"MYG2-{i + 1:04d}", source="mygov", batch_version="synthetic", annotation_order=str(i + 1),
                 legacy_annotation_batch="main", representative_comment_id=str(100 + i),
                 member_comment_ids=str(100 + i), group_size="1", normalised_text_sha256=f"h{i}",
                 stance_target=S.MYGOV_STANCE_TARGET, annotator_id=annotator, rationale="synthetic rationale here")
        if d == "DEFER":
            r.update(needs_review="yes", needs_review_reason="LANGUAGE")
        else:
            r.update(stance=d, confidence="2", needs_review="no")
        rows.append(r)
    p = tmp_path / f"{name}.csv"
    pd.DataFrame(rows, columns=S.MYGOV_BATCH_FIELDS).to_csv(p, index=False)
    return p


def test_language_deferral_is_valid_but_never_counted_or_paired(tmp_path):
    labels = ["Support", "Oppose", "Neutral"] * 4
    a = _sheet(tmp_path, "a", "ann_A", ["DEFER"] + labels[1:])
    b = _sheet(tmp_path, "b", "ann_B", labels)
    res = validate_annotations.validate(a, None)
    assert res["ok"], res["errors"]
    assert res["deferred_language_rows"] == 1 and res["annotated_rows"] == len(labels) - 1
    s = agreement.measure([a], [b], tmp_path / "agr")
    assert s["coverage"]["items_both"] == len(labels) - 1 and s["coverage"]["only_b"] == 1


# ---- old versions preserved; the report quotes the real pilot figures ---------------------------------------

def test_old_guide_and_proposal_are_preserved_with_a_banner():
    guide, old = read(DOCS / "ANNOTATOR_DECISION_GUIDE.md"), read(DOCS / "PROPOSED_INDIAN_STANCE_CODEBOOK_v2.md")
    assert "## The four questions, in order" in guide and "| **Criticism with a fix** |" in guide
    assert "| R1 | Criticism of a clause **plus** a request to improve it, keeping the licence | Support |" in old
    assert all("Superseded on adoption (D6)" in t and "STANCE_CODEBOOK_v2.md" in t for t in (guide, old))


def test_rule_ids_referenced_in_all_four_deliverables_are_defined_in_the_codebook():
    defined = set(re.findall(r"\*\*(V2-R\d+)\*\*", read(CODEBOOK)))
    for doc in (CODEBOOK, TREE_DOC, QUICK, REPORT):
        used = set(re.findall(r"V2-R\d+", read(doc)))
        assert used <= defined, (doc.name, used - defined)


def test_codebook_states_how_it_treats_every_existing_decision_d1_to_d8():
    section = read(CODEBOOK).split("## 11. Relation to the existing decisions D1–D8", 1)
    assert len(section) == 2, "codebook §11 is missing"
    for d in range(1, 9):
        assert f"| **D{d}** |" in section[1], f"D{d}"
    assert "**Kept.**" in section[1] and "Four labels only" in section[1]


def test_decisions_named_in_the_report_are_registered_in_the_changelog():
    registered = set(re.findall(r"\*\*(D\d+):\*\*", read(DOCS / "ANNOTATION_CHANGELOG.md"))) | {f"D{i}" for i in range(1, 6)}
    used = set(re.findall(r"\bD\d+\b", read(REPORT)))
    assert used <= registered, used - registered


def test_all_four_deliverables_use_exactly_the_four_labels():
    for doc in (CODEBOOK, TREE_DOC, QUICK, REPORT):
        text = read(doc)
        assert all(lab in text for lab in S.STANCE_LABELS), doc.name


def test_revision_report_quotes_the_pilot_figures_of_the_agreement_report():
    iaa, rep = read(IAA), read(REPORT)
    assert "| Cohen's κ | **0.576** |" in iaa and "**0.374 to 0.759**" in iaa and "Total: **13** of 49" in iaa
    for fig in ("0.576", "0.374", "0.759", "36/49", "13"):
        assert fig in rep, fig
