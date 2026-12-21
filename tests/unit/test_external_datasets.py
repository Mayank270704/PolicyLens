"""External dataset ingestion and audit. Every text, identifier and author below is invented."""
import json
import shutil
from pathlib import Path

import pytest

from ml.external_datasets import audit, duplicates, hinglish, leakage, quality, semeval, xstance
from ml.external_datasets.config import DEFAULT_CONFIG, REPO_ROOT, ConfigError, load_config
from ml.external_datasets.discovery import DiscoveryError, discover
from ml.external_datasets.encoding import decode, lines
from ml.external_datasets.labels import map_sentiment, map_stance
from ml.external_datasets.parsed import ParseError
from ml.external_datasets.schema import COLUMNS, Record, finish
from ml.external_datasets.textnorm import detect_script, masked_key, negation_count, normalize, text_key, words

SEM_HEADER = "ID\tTarget\tTweet\tStance\tOpinion towards\tSentiment"
SEM_ROWS = {
    "trainingdata": [
        "1\tTopic One\tThe moon station must not be closed this year\tFAVOR\tTARGET\tPOSITIVE",
        "2\tTopic One\t\"Quoted start, plain text about trams and bells\tAGAINST\tOTHER\tNEGATIVE",
        "3\tTopic Two\tI never liked the purple lamps near the canal\tNONE\tNO ONE\tNEITHER"],
    "trialdata": ["4\tTopic One\tTrial sentence about a wooden bridge and boats\tFAVOR\tTARGET\tPOSITIVE"],
    "testdata-taskA": ["5\tTopic Two\tTest sentence about a glass tower and clouds\tAGAINST\tTARGET\tNEGATIVE"],
    "testdata-taskB": ["6\tTopic New\tUnseen topic sentence about paper kites\tNONE\tOTHER\tPOSITIVE"],
}
HIN = [("700000000000000001", "ye naya niyam nahi chahiye humko bilkul bhi", "AGAINST", "ye hi|naya hi|niyam hi|nahi hi|chahiye hi|humko hi|bilkul hi|bhi hi"),
       ("7.12345E+17", "great step sarkar ka good work", "FAVOR", "great en|step en|sarkar hi|ka hi|good en|work en"),
       ("700000000000000003", "यह नियम मत बदलो ok", "NONE", "यह hi|नियम hi|मत hi|बदलो hi|ok en")]


def _sem(folder: Path, rows=None, header=SEM_HEADER, ids=None, raw_train: bytes | None = None) -> Path:
    folder.mkdir(parents=True)
    for stem, rs in (rows or SEM_ROWS).items():
        data = "\r\n".join([header, *rs, ""]).encode("utf-8")
        (folder / f"{stem}-all-annotations.txt").write_bytes(raw_train if raw_train and stem == "trainingdata" else data)
        pairs = (ids or {}).get(stem) or [f"{r.split(chr(9))[0]}\t60000000000000000{r.split(chr(9))[0]}" for r in rs]
        (folder / f"{stem}-ids.txt").write_text("\n".join(["ID\tTweetID", *pairs, ""]), encoding="utf-8")
    return folder


def _hin(folder: Path, rows=HIN, stance: str | None = None, language: str | None = None) -> Path:
    folder.mkdir(parents=True)

    def w(name, text):
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    w(hinglish.TWEETS, "".join(f"{i}\n{t}\n\n" for i, t, _, _ in rows))
    w(hinglish.STANCE, "".join(f"{i}\n{s}\n" for i, _, s, _ in rows) if stance is None else stance)
    w(hinglish.LANGUAGE, "".join("\n".join([i, *(x.replace(" ", "    ") for x in k.split("|"))]) + "\n\n" for i, _, _, k in rows)
      if language is None else language)
    return folder


def _x(i, q, text, label, lang="de", author="a1", **kw) -> dict:
    return {"id": i, "language": lang, "question_id": q, "question": f"Frage {q} ({lang})?", "comment": text, "label": label,
            "numerical_label": {"FAVOR": 100, "AGAINST": 0}.get(label, 0), "author": author, "topic": "Thema", **kw}


XROWS = {
    "train": [_x(1, 10, "Das ist nicht sinnvoll für unsere kleine Stadt", "AGAINST"),
              _x(2, 10, "Eine gute Sache für alle Menschen im Tal", "FAVOR", author="a2"),
              _x(3, 11, "Je ne veux pas de cette règle au village", "AGAINST", "fr", author="a3"),
              _x(4, 10, "Der gleiche Satz steht auch im Test drin", "FAVOR", author="a4")],
    "valid": [_x(5, 10, "Validierung mit einem ganz eigenen Satz hier", "FAVOR", author="a5")],
    "test": [_x(6, 10, "Der gleiche  Satz steht auch im Test drin", "FAVOR", author="a6", test_set="new_comments_defr"),
             _x(7, 11, "Non voglio questa regola nel mio paese", "AGAINST", "it", author="a1", test_set="new_comments_it")],
}


def _xst(folder: Path, rows=None, questions=(10, 11), raw_extra: dict | None = None) -> Path:
    folder.mkdir(parents=True)
    for split, rs in (rows or XROWS).items():
        body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rs) + (raw_extra or {}).get(split, "")
        (folder / f"{split}.jsonl").write_text(body, encoding="utf-8")
    for lang in xstance.QUESTION_LANGUAGES:
        (folder / f"questions.{lang}.jsonl").write_text(
            "".join(json.dumps({"id": q, "text": f"Frage {q} ({lang})?", "topic": "Thema"}) + "\n" for q in questions), encoding="utf-8")
    return folder


def _parse(mod, folder):
    return mod.parse(discover(folder, mod.REQUIRED, mod.OPTIONAL))


@pytest.fixture
def world(tmp_path, monkeypatch):
    for v in ("POLICYLENS_EXTERNAL_DATA_ROOT", "POLICYLENS_EXTERNAL_OUTPUT_ROOT"):
        monkeypatch.delenv(v, raising=False)
    src = tmp_path / "src"
    _sem(src / "semeval2016" / "nested" / "deep")
    _hin(src / "hinglish_stance" / "repo")
    _xst(src / "xstance" / "v1")
    return src, tmp_path / "out"


def _run(world, *extra):
    return audit.main(["--input-root", str(world[0]), "--output-root", str(world[1]), *extra])


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").split("\n") if x]


# --- parsing -----------------------------------------------------------------------------------------------------

def test_semeval_keeps_splits_labels_and_quotes(tmp_path):
    p = _parse(semeval, _sem(tmp_path / "s"))
    assert [(r.source_record_id, r.split) for r in p.records] == [("1", "train"), ("2", "train"), ("3", "train"),
                                                                  ("4", "trial"), ("5", "test_a"), ("6", "test_b")]
    a, b, c = p.records[:3]
    assert (a.target, a.original_stance_label, a.mapped_stance_label) == ("Topic One", "FAVOR", "Support")
    assert (a.original_sentiment_label, a.sentiment_label, a.source_metadata["opinion_towards"]) == ("POSITIVE", "Positive", "TARGET")
    assert a.source_metadata["tweet_id"] == "600000000000000001"
    assert b.original_text.startswith('"Quoted')  # an unbalanced quote does not swallow the next rows
    assert (c.mapped_stance_label, c.original_stance_label, c.sentiment_label) == (None, "NONE", None)
    assert a.language is None and a.topic is None  # not stated by the source, so not invented
    assert not p.issues


def test_semeval_malformed_rows_are_reported_not_dropped(tmp_path):
    rows = {**SEM_ROWS, "trainingdata": [*SEM_ROWS["trainingdata"], "7\tTopic One\tonly three fields",
                                        "8\tTopic One\tNo label on this invented row\t\tTARGET\tPOSITIVE"]}
    p = _parse(semeval, _sem(tmp_path / "s", rows))
    short, unlabelled = p.records[3], p.records[4]
    assert "malformed_row" in short.quality_flags and short.original_text is None
    assert "missing_stance_label" in unlabelled.quality_flags and unlabelled.mapped_stance_label is None
    assert p.issues == [{"file": "trainingdata-all-annotations.txt", "line": 5, "problem": "3 fields instead of 6"}]


def test_semeval_missing_column_is_fatal(tmp_path):
    with pytest.raises(ParseError, match="header"):
        _parse(semeval, _sem(tmp_path / "s", header="ID\tTarget\tTweet\tStance"))


def test_semeval_id_files_are_joined_by_id_not_position(tmp_path):
    p = _parse(semeval, _sem(tmp_path / "s", ids={"trainingdata": ["3\t333", "1\t111", "9\t999"]}))
    assert [r.source_metadata["tweet_id"] for r in p.records[:3]] == ["111", None, "333"]
    assert "no_tweet_id" in p.records[1].quality_flags
    assert p.alignment["train"]["tweet_ids_without_annotation"] == 1


def test_invalid_utf8_falls_back_is_recorded_and_flagged(tmp_path):
    raw = (SEM_HEADER + "\r\n1\tTopic One\tcaf").encode() + b"\xe9 \x91quoted\x92 not closed\tFAVOR\tTARGET\tPOSITIVE\r\n"
    p = _parse(semeval, _sem(tmp_path / "s", raw_train=raw))
    enc = p.encodings["trainingdata-all-annotations.txt"]
    assert (enc["encoding"], enc["fallback"], enc["non_ascii_bytes"]) == ("cp1252", True, 3)
    assert p.records[0].original_text == "café ‘quoted’ not closed"
    assert "legacy_encoding_non_ascii" in p.records[0].quality_flags
    assert leakage.assign_eligibility(p.records)[p.records[0].record_id] == ("needs_review", ["damaged_characters"])


def test_decode_variants():
    assert decode("\ufeffनहीं".encode("utf-8")).text == "नहीं" and decode("\ufeffx".encode("utf-8")).bom
    assert decode(b"\x81\xff").encoding == "latin-1"  # 0x81 is undefined in cp1252
    assert lines("a\u2028b\r\nc\n") == ["a\u2028b", "c"]  # separators inside text do not split a row


def test_hinglish_exact_string_ids_and_language(tmp_path):
    p = _parse(hinglish, _hin(tmp_path / "h"))
    assert [r.source_record_id for r in p.records] == [i for i, *_ in HIN]
    sci = p.records[1]
    assert sci.source_record_id == "7.12345E+17" and "scientific_notation_id" in sci.quality_flags
    assert [r.language for r in p.records] == ["hi", "hi-en", "hi-en"]
    assert [r.script for r in p.records] == ["Latn", "Latn", "Mixed"]
    assert p.records[0].split is None and p.records[0].original_sentiment_label is None
    assert p.records[0].source_metadata["token_language_counts"] == {"hi": 8, "en": 0, "rest": 0}
    assert all("tokens_differ_from_text" not in r.quality_flags for r in p.records) and not p.issues


def test_hinglish_scientific_ids_that_are_numerically_equal_stay_apart(tmp_path):
    rows = [("7.1E+17", "pehla vakya yahan hai", "FAVOR", "pehla hi|vakya hi|yahan hi|hai hi"),
            ("710000000000000000", "doosra vakya wahan hai", "AGAINST", "doosra hi|vakya hi|wahan hi|hai hi")]
    p = _parse(hinglish, _hin(tmp_path / "h", rows))
    assert [(r.source_record_id, r.original_stance_label) for r in p.records] == [("7.1E+17", "FAVOR"), ("710000000000000000", "AGAINST")]


def test_hinglish_missing_and_repeated_annotations(tmp_path):
    ids = [i for i, *_ in HIN]
    p = _parse(hinglish, _hin(tmp_path / "h", stance=f"{ids[0]}\nAGAINST\n\n{ids[0]}\nFAVOR\n{ids[1]}\n{ids[2]}\nNONE\n99\nFAVOR\n",
                              language=f"{ids[0]}\nye    hi\n"))
    a, b, c = p.records
    assert a.original_stance_label is None and {"several_labels_for_id", "missing_stance_label"} <= set(a.quality_flags)
    assert b.original_stance_label is None and "missing_stance_label" in b.quality_flags
    assert c.original_stance_label == "NONE" and c.language is None and "missing_language_annotation" in c.quality_flags
    assert p.alignment["labels_without_text"] == 1
    assert {"file": hinglish.STANCE, "line": 6, "problem": "identifier without a label"} in p.issues


def test_hinglish_duplicate_ids_are_invalid_and_record_ids_stay_unique(tmp_path):
    p = _parse(hinglish, _hin(tmp_path / "h", [HIN[0], (HIN[0][0], "alag vakya wahi id", "AGAINST", "alag hi|vakya hi|wahi hi|id en")]))
    assert all("duplicate_id" in r.quality_flags for r in p.records)
    assert len({r.record_id for r in p.records}) == 2
    assert {s for s, _ in leakage.assign_eligibility(p.records).values()} == {"excluded_invalid"}


def test_hinglish_wrong_format_is_fatal(tmp_path):
    f = _hin(tmp_path / "h")
    (f / hinglish.TWEETS).write_text("id,text\n1,hello\n", encoding="utf-8")
    with pytest.raises(ParseError):
        _parse(hinglish, f)


def test_xstance_binary_labels_questions_and_metadata(tmp_path):
    p = _parse(xstance, _xst(tmp_path / "x"))
    assert {r.mapped_stance_label for r in p.records} == {"Support", "Oppose"}
    r = p.records[2]
    assert (r.language, r.target_id, r.target, r.topic) == ("fr", "11", "Frage 11 (fr)?", "Thema")
    assert p.records[-1].source_metadata["test_set"] == "new_comments_it"
    assert p.extra_tables["questions"][0] == {"target_id": "10", "topic": "Thema", **{f"text_{x}": f"Frage 10 ({x})?" for x in ("de", "en", "fr", "it")}}
    assert all(r.sentiment_label is None and r.original_sentiment_label is None for r in p.records)


def test_xstance_bad_lines_missing_fields_and_unknown_questions(tmp_path):
    rows = {**XROWS, "valid": [_x(8, 99, "Frage fehlt in der Liste der Fragen", "FAVOR"),
                               {k: v for k, v in _x(9, 10, "Label fehlt in dieser erfundenen Zeile", "FAVOR").items() if k != "label"},
                               _x(12, 10, "Label passt nicht zur Zahl daneben", "FAVOR", numerical_label=0)]}
    p = _parse(xstance, _xst(tmp_path / "x", rows, raw_extra={"valid": "{broken\n[1]\n"}))
    unknown, unlabelled, contradictory = (r for r in p.records if r.split == "valid")
    assert "unresolved_target" in unknown.quality_flags
    assert {"malformed_row", "missing_stance_label"} <= set(unlabelled.quality_flags) and unlabelled.mapped_stance_label is None
    assert "label_contradicts_score" in contradictory.quality_flags
    assert [i["problem"] for i in p.issues] == ["missing or mistyped: label", "invalid JSON", "not a JSON object"]
    assert not any("erfunden" in json.dumps(i) for i in p.issues)


def test_discovery_finds_nested_files_and_never_guesses(tmp_path):
    folder = _sem(tmp_path / "root" / "any" / "depth").parents[1]
    assert set(discover(folder, semeval.REQUIRED)) == set(semeval.REQUIRED)
    shutil.copytree(folder / "any", folder / "copy")
    with pytest.raises(DiscoveryError, match="more than once"):
        discover(folder, semeval.REQUIRED)
    with pytest.raises(DiscoveryError, match="missing"):
        discover(folder, ["absent.txt"])


# --- text and labels ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "I do not agree, never, no!", "don't close it; can’t wait", "ye nahi chahiye, nahin bhai", "यह नहीं चाहिए", "ऐसा मत करो",
    "tax&not relief", "Das ist nicht gut, kein Plan", "Je ne veux pas", "not\u200bnow", "not\x00now", "no\u00adtable"])
def test_negations_survive_normalization(text):
    assert negation_count(normalize(text)) == negation_count(text)


def test_normalization_keeps_meaning_and_is_idempotent():
    raw = "  RT @someone: नहीं\u00a0चाहिए &amp; not  OK!!! 😀 #Tag https://example.org/a\t\u200e"
    out = normalize(raw)
    assert out == "RT @someone: नहीं चाहिए & not OK!!! 😀 #Tag https://example.org/a"
    assert normalize(out) == out
    assert normalize("e\u0301") == "é" and normalize("क्\u200dष") == "क्\u200dष"  # NFC; the joiner is kept
    assert normalize(None) == ""


def test_hindi_words_are_whole_and_lexicons_can_be_scoped():
    assert words("नहीं, हिंदी!") == ["नहीं", "हिंदी"]
    assert negation_count("sarkar ne kiya", ("en", "hi-Latn")) == 0  # "ne": Hindi case marker, French negation
    assert negation_count("je ne sais", ("fr",)) == 1


def test_script_is_not_language():
    assert [detect_script(t) for t in ("ye nahi chahiye", "यह नहीं", "यह rule", "123 !!", "что")] == ["Latn", "Deva", "Mixed", None, "Cyrl"]


def test_comparison_keys():
    assert text_key("Hello   WORLD") == text_key("hello world") != text_key("hello world!")
    assert masked_key("RT @a Hello, world 5 https://x.y/z") == masked_key("hello world @b 5")
    assert masked_key("plan 5 works") != masked_key("plan 6 works")


def test_label_map_is_conservative():
    assert [map_stance(x) for x in ("FAVOR", "AGAINST", "NONE", None, "favor")] == ["Support", "Oppose", None, None, None]
    assert [map_sentiment(x) for x in ("POSITIVE", "NEGATIVE", "NEITHER", None)] == ["Positive", "Negative", None, None]


# --- duplicates, leakage, eligibility ----------------------------------------------------------------------------

def _rec(i, text, label="FAVOR", split="train", target="t", **meta) -> Record:
    return Record(record_id=f"semeval2016:{i}", source_dataset="semeval2016", source_record_id=str(i), original_text=text,
                  target=target, target_id=target, original_stance_label=label, split=split, source_metadata=meta)


def _status(records):
    duplicates.analyse(records, 0.8)
    return [leakage.assign_eligibility(records)[r.record_id][0] for r in records]


def test_duplicates_conflicts_and_near_duplicates():
    rs = finish([_rec(1, "Open the old library again soon"), _rec(2, "open the old  library again soon"),
                 _rec(3, "Build more parks in the city centre", "FAVOR"), _rec(4, "build more parks in the city centre", "AGAINST"),
                 _rec(5, "@x build more parks in the city centre!", "AGAINST"),
                 _rec(6, "Open the old library again soon", target="other"), _rec(7, "Yes"), _rec(8, "No")])
    d = duplicates.analyse(rs, 0.8)
    assert d["exact_text"]["groups"] == 1 and d["normalized_text"] == {"groups": 2, "records": 5, "surplus_records": 3}
    assert d["normalized_text_and_target"]["records"] == 4 and d["same_text_different_target_groups"] == 1
    assert d["conflicting_label_groups"]["groups"] == 1
    assert d["near_duplicates"]["groups"] == 2 and d["near_duplicates"]["groups_with_different_labels"] == 1
    assert rs[0].duplicate_group == rs[1].duplicate_group == rs[5].duplicate_group and rs[6].duplicate_group is None
    assert "near_duplicate_label_conflict" in rs[4].quality_flags and "conflicting_duplicate_labels" not in rs[4].quality_flags


def test_near_pairs_equal_brute_force():
    import random
    rnd = random.Random(3)
    items = [(f"{i:03}", frozenset(rnd.sample("abcdefghijkl", rnd.randint(3, 10)))) for i in range(150)]
    big = [(i, s) for i, s in items if len(s) >= duplicates.MIN_NEAR_TOKENS]
    want = {frozenset((i, j)) for n, (i, a) in enumerate(big) for j, b in big[:n] if len(a & b) / len(a | b) >= 0.8}
    got = duplicates.near_pairs(items, 0.8)
    assert want and {frozenset(p) for p in got} == want and len(got) == len(want)


def test_eligibility_never_touches_held_out_records():
    rs = finish([_rec(1, "Exact copy of a held out sentence here"), _rec(2, "exact copy of a held out sentence here", split="test_a"),
                 _rec(3, "@b almost the trial sentence about boats"), _rec(4, "Almost the trial sentence about boats!", split="trial"),
                 _rec(5, "A clean training sentence about trees"), _rec(6, "a clean training sentence about trees"),
                 _rec(7, "Labels disagree on this short line", "FAVOR"), _rec(8, "labels disagree on this short line", "AGAINST"),
                 _rec(9, None), _rec(10, "A sentence whose label is unknown", "MAYBE")])
    assert _status(rs) == ["excluded_overlaps_held_out", "reserved_test", "excluded_overlaps_held_out", "reserved_validation",
                           "train_candidate", "surplus_duplicate", "needs_review", "needs_review", "excluded_invalid", "excluded_invalid"]
    assert [r.split for r in rs][:4] == ["train", "test_a", "train", "trial"]


def test_confirmed_leakage_is_separate_from_suspicious_overlap():
    rs = finish([_rec(1, "The very same sentence in both splits", author="p"), _rec(2, "the very same sentence in both splits", split="test", author="q"),
                 _rec(3, "One text used for two different targets", target="u", author="p"),
                 _rec(4, "One text used for two different targets", target="v", split="test", author="p"),
                 _rec(5, "@k nearly equal sentence about quiet rivers", author="r"),
                 _rec(6, "Nearly equal sentence about quiet rivers!", split="test", author="s")])
    duplicates.analyse(rs, 0.8)
    out = leakage.analyse(rs)["pairs"]["train|test"]
    assert out["confirmed_leakage"]["groups"] == 1 and out["confirmed_leakage"]["records_test"] == 1
    s = out["suspicious"]
    assert s["same_text_other_target"] == {"records_train": 1, "records_test": 1}
    assert s["near_duplicate_only"] == {"records_train": 1, "records_test": 1}
    assert s["shared_authors"] == {"authors": 1, "records_train": 2, "records_test": 1}


def test_a_shared_source_id_across_splits_is_counted():
    rs = finish([_rec(1, "first invented line of text"), _rec(1, "second invented line of text", split="test")])
    assert leakage.analyse(rs)["ids_in_more_than_one_split"] == 1


# --- configuration, privacy, whole run ---------------------------------------------------------------------------

def test_default_config_is_portable_and_outputs_stay_outside_git(monkeypatch, tmp_path):
    raw = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    assert not Path(raw["input_root"]).is_absolute() and not Path(raw["output_root"]).is_absolute()
    for p in (REPO_ROOT / "ml" / "external_datasets").glob("*.py"):
        assert "M:" not in p.read_text(encoding="utf-8")
    with pytest.raises(ConfigError, match="outside the Git"):
        load_config(output_root=str(REPO_ROOT / "data" / "x"))
    with pytest.raises(ConfigError, match="source"):
        load_config(input_root=str(tmp_path), output_root=str(tmp_path / "o"))
    monkeypatch.setenv("POLICYLENS_EXTERNAL_DATA_ROOT", str(tmp_path / "in"))
    monkeypatch.setenv("POLICYLENS_EXTERNAL_OUTPUT_ROOT", str(tmp_path / "o"))
    c = load_config()
    assert (c.input_root, c.output_root) == ((tmp_path / "in").resolve(), (tmp_path / "o").resolve())


def test_aggregate_guard_refuses_text_ids_and_authors():
    rs = finish([_rec(1, "A private looking sentence nobody should publish", author="deadbeef")])
    quality.assert_aggregate_only({"total": 1, "label": {"FAVOR": 1}}, {"semeval2016": rs})
    for bad in ({"example": "A private looking sentence nobody should publish"}, {"x": ["see: A private looking sentence nobody should publish"]},
                {"700000000000000001": 1}, {"n": 700000000000000001}, {"id": "7.12345E+17"}, {"deadbeef": 4}):
        with pytest.raises(quality.PrivacyError):
            quality.assert_aggregate_only(bad, {"semeval2016": rs})


def test_full_audit_outputs_privacy_and_sources_untouched(world, tmp_path, capsys):
    before = {p: p.read_bytes() for p in world[0].rglob("*") if p.is_file()}
    stats_file = tmp_path / "stats.json"
    assert _run(world, "--version", "v1", "--stats-out", str(stats_file)) == 0
    assert {p: p.read_bytes() for p in world[0].rglob("*") if p.is_file()} == before
    out = world[1] / "v1"
    assert [p.name for p in world[1].iterdir()] == ["v1"]
    recs = {n: _rows(out / n / "records.jsonl") for n in audit.PARSERS}
    assert {n: len(r) for n, r in recs.items()} == {"semeval2016": 6, "hinglish_stance": 3, "xstance": 7}
    assert all(list(r) == COLUMNS for rs in recs.values() for r in rs)
    assert recs["hinglish_stance"][1]["source_record_id"] == "7.12345E+17"
    assert recs["hinglish_stance"][2]["normalized_text"] == HIN[2][1]
    published = stats_file.read_text(encoding="utf-8") + (out / "manifest.json").read_text(encoding="utf-8") + capsys.readouterr().out
    for r in (r for rs in recs.values() for r in rs):
        assert r["original_text"] not in published
        assert len(r["source_record_id"]) < 5 or r["source_record_id"] not in published
    assert str(tmp_path) not in published and tmp_path.as_posix() not in published
    st = json.loads(stats_file.read_text(encoding="utf-8"))["datasets"]
    assert st["semeval2016"]["comparison_with_reported_counts"]["records"] == {"reported": 4870, "observed": 6, "matches": False}
    leak = st["xstance"]["split_overlap"]["pairs"]["train|test"]
    assert leak["confirmed_leakage"]["groups"] == 1 and leak["suspicious"]["shared_authors"]["authors"] == 1
    elig = {r["record_id"]: r["status"] for r in _rows(out / "xstance" / "eligibility.jsonl")}
    assert elig["xstance:4"] == "excluded_overlaps_held_out" and elig["xstance:6"] == "reserved_test"
    assert st["hinglish_stance"]["eligibility"]["unsplit_candidate"]["records"] == 3


def test_run_is_reproducible_write_once_and_detects_changes(world, capsys):
    assert _run(world, "--version", "v1") == 0
    assert _run(world, "--version", "v1") == 2  # never overwritten
    assert _run(world, "--version", "v1", "--verify") == 0
    assert "REPRODUCED" in capsys.readouterr().out
    assert _run(world, "--version", "v2") == 0
    a, b = (json.loads((world[1] / v / "manifest.json").read_text(encoding="utf-8")) for v in ("v1", "v2"))
    assert a["outputs"] == b["outputs"] and a["inputs"] == b["inputs"]
    with open(world[1] / "v1" / "xstance" / "records.jsonl", "a", encoding="utf-8") as f:
        f.write("{}\n")
    assert _run(world, "--version", "v1", "--verify") == 1
    assert _run(world, "--version", "none", "--verify") == 2
    assert sorted(p.name for p in world[1].iterdir()) == ["v1", "v2"]  # no partial folders left


def test_one_broken_dataset_is_blocked_and_the_others_continue(world, capsys):
    next(world[0].rglob("questions.it.jsonl")).unlink()
    assert _run(world, "--version", "v1") == 1
    assert "xstance: BLOCKED" in capsys.readouterr().out
    st = json.loads((world[1] / "v1" / "audit_stats.json").read_text(encoding="utf-8"))["datasets"]
    assert st["xstance"]["status"] == "blocked" and st["semeval2016"]["status"] == "audited"
    assert not (world[1] / "v1" / "xstance").exists()


def test_unresolved_rights_withhold_text_and_training_eligibility(world, tmp_path):
    raw = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    raw["datasets"]["hinglish_stance"]["rights"]["processing"] = "inspection_only"
    raw["datasets"]["xstance"]["rights"]["processing"] = "inspection_only"
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps(raw), encoding="utf-8")
    assert _run(world, "--version", "v1", "--config", str(cfg)) == 0
    out = world[1] / "v1"
    for name in ("hinglish_stance", "xstance"):
        rs = _rows(out / name / "records.jsonl")
        assert all(r["original_text"] is r["normalized_text"] is r["target"] is None for r in rs)
        assert {r["status"] for r in _rows(out / name / "eligibility.jsonl")} == {"blocked_by_rights"}
    assert not (out / "xstance" / "questions.jsonl").exists()
    st = json.loads((out / "audit_stats.json").read_text(encoding="utf-8"))
    assert st["cross_dataset_overlap"] == {} and st["datasets"]["hinglish_stance"]["profile"]["total_records"] == 3


def test_config_requires_a_rights_decision(tmp_path):
    raw = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    del raw["datasets"]["xstance"]["rights"]["processing"]
    (tmp_path / "c.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ConfigError, match="xstance"):
        load_config(tmp_path / "c.json")
