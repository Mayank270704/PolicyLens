"""X-Stance (Vamvas & Sennrich 2020): JSON Lines, one file per official split, and the questions in four languages."""
from __future__ import annotations

import json
from pathlib import Path

from .encoding import lines
from .parsed import ParseError, Parsed
from .schema import Record, finish, flag

DATASET = "xstance"
SPLITS = ("train", "valid", "test")
QUESTION_LANGUAGES = ("de", "en", "fr", "it")
REQUIRED = [f"{s}.jsonl" for s in SPLITS] + [f"questions.{x}.jsonl" for x in QUESTION_LANGUAGES]
OPTIONAL = ["LICENSE"]
FIELDS = {"id": int, "language": str, "question_id": int, "question": str, "comment": str, "label": str,
          "numerical_label": int, "author": str, "topic": str}


def _rows(out: Parsed, path: Path, fields: dict[str, type]):
    """(line, object, problem); a bad line is reported, never fatal."""
    total = good = 0
    for n, line in enumerate(lines(out.read(path).text), 1):
        if not line.strip():
            continue
        total += 1
        try:
            d = json.loads(line)
        except ValueError:
            out.issue(path.name, n, "invalid JSON")
            continue
        if not isinstance(d, dict):
            out.issue(path.name, n, "not a JSON object")
            continue
        bad = [k for k, t in fields.items() if not isinstance(d.get(k), t) or isinstance(d.get(k), bool)]
        if bad:
            out.issue(path.name, n, "missing or mistyped: " + ", ".join(bad))
        good += not bad
        yield n, d, bool(bad)
    if total and not good:
        raise ParseError(f"{path.name}: no line has the documented fields")


def _str(v) -> str | None:
    return v if isinstance(v, str) else None


def parse(files: dict[str, Path], provenance: str | None = None, restrictions: str | None = None) -> Parsed:
    out = Parsed(DATASET)
    questions: dict[str, dict[str, dict]] = {}
    for lang in QUESTION_LANGUAGES:
        name = f"questions.{lang}.jsonl"
        questions[lang] = {str(d["id"]): d for _, d, bad in _rows(out, files[name], {"id": int, "text": str, "topic": str})
                           if not bad}
    all_q = sorted(set().union(*questions.values()), key=int)
    out.extra_tables["questions"] = [
        {"target_id": q, "topic": next(questions[x][q]["topic"] for x in QUESTION_LANGUAGES if q in questions[x]),
         **{f"text_{x}": questions[x].get(q, {}).get("text") for x in QUESTION_LANGUAGES}} for q in all_q]
    counts = dict.fromkeys(("unknown_question", "question_text_differs", "topic_differs", "label_contradicts_score"), 0)
    for split in SPLITS:
        path = files[f"{split}.jsonl"]
        for n, d, bad in _rows(out, path, FIELDS):
            sid = str(d["id"]) if isinstance(d.get("id"), (int, str)) and not isinstance(d["id"], bool) else ""
            qid = str(d["question_id"]) if isinstance(d.get("question_id"), int) else None
            lang, label, score = _str(d.get("language")), _str(d.get("label")), d.get("numerical_label")
            r = Record(record_id=f"{DATASET}:{sid or f'{split}-line{n}'}", source_dataset=DATASET, source_record_id=sid,
                       original_text=_str(d.get("comment")), language=lang, target=_str(d.get("question")), target_id=qid,
                       topic=_str(d.get("topic")), original_stance_label=label, split=split,
                       annotation_provenance=provenance, usage_restrictions=restrictions,
                       source_metadata={"numerical_label": score, "author": d.get("author"), "test_set": d.get("test_set"),
                                        "language_source": "source field"})
            if bad:
                flag(r, "malformed_row")
            ref = questions.get(lang or "", {}).get(qid or "")
            if ref is None:
                flag(r, "unresolved_target")
                counts["unknown_question"] += 1
            else:
                if ref["text"] != r.target:
                    flag(r, "question_text_differs")
                    counts["question_text_differs"] += 1
                counts["topic_differs"] += ref["topic"] != r.topic
            if isinstance(score, int) and label in ("FAVOR", "AGAINST") and (score > 50) != (label == "FAVOR"):
                flag(r, "label_contradicts_score")
                counts["label_contradicts_score"] += 1
            out.records.append(r)
    out.alignment = {"questions": len(all_q),
                     "questions_missing_a_translation": sum(any(q not in questions[x] for x in QUESTION_LANGUAGES) for q in all_q),
                     "questions_used": len({r.target_id for r in out.records}), **counts}
    finish(out.records)
    return out
