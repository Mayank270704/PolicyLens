"""English-Hindi code-mixed stance corpus (Swami et al. 2018; tweets on demonetisation, "notebandi").

Three plain-text files, none of them CSV:
  tweets     id line, text line, blank line
  stance     id line, label line (the README announces a blank line after each; blank lines are accepted, not needed)
  language   id line, one "token <spaces> en|hi|rest" line per token, blank line
Identifiers are joined as exact strings. Five were damaged upstream by a spreadsheet ("8.1E+17" style): they stay as
they are and are flagged, because the original digits cannot be recovered."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .encoding import lines
from .parsed import ParseError, Parsed
from .schema import Record, finish, flag

DATASET = "hinglish_stance"
TWEETS, STANCE, LANGUAGE = "Notebandi_tweets.txt", "Notebandi_tweets_stance.txt", "Notebandi_tweets_with_language.txt"
REQUIRED = [TWEETS, STANCE, LANGUAGE]
OPTIONAL = ["README.md", "LICENSE"]
ID_RE = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
SCIENTIFIC_RE = re.compile(r"\d+(?:\.\d+)?[eE][+-]?\d+")
TOKEN_RE = re.compile(r"(\S.*?)\s+(en|hi|rest)\s*")


def _blocks(rows: list[str]) -> list[tuple[int, list[str]]]:
    """(line number, lines) of each group of non-blank lines."""
    out: list[tuple[int, list[str]]] = []
    cur: list[str] = []
    for n, line in enumerate([*rows, ""], 1):
        if line.strip():
            cur.append(line)
        elif cur:
            out.append((n - len(cur), cur))
            cur = []
    return out


def _stance(out: Parsed, path: Path) -> dict[str, list[str]]:
    rows = [(n, x.strip()) for n, x in enumerate(lines(out.read(path).text), 1) if x.strip()]
    labels: dict[str, list[str]] = {}
    i = 0
    while i < len(rows):
        n, sid = rows[i]
        if not ID_RE.fullmatch(sid):
            out.issue(path.name, n, "label without an identifier")
            i += 1
        elif i + 1 < len(rows) and not ID_RE.fullmatch(rows[i + 1][1]):
            labels.setdefault(sid, []).append(rows[i + 1][1])
            i += 2
        else:
            out.issue(path.name, n, "identifier without a label")
            i += 1
    return labels


def _language(out: Parsed, path: Path) -> dict[str, list[tuple[str, str]]]:
    tokens: dict[str, list[tuple[str, str]]] = {}
    for n, block in _blocks(lines(out.read(path).text)):
        sid = block[0].strip()
        if not ID_RE.fullmatch(sid):
            out.issue(path.name, n, "token block without an identifier")
            continue
        if sid in tokens:
            out.issue(path.name, n, "identifier repeated")
            continue
        tokens[sid] = []
        for k, line in enumerate(block[1:], 1):
            m = TOKEN_RE.fullmatch(line)
            if m:
                tokens[sid].append((m[1], m[2]))
            else:
                out.issue(path.name, n + k, "token line without a language tag")
    return tokens


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def parse(files: dict[str, Path], provenance: str | None = None, restrictions: str | None = None,
          target: str | None = "Notebandi") -> Parsed:
    """`target`: the corpus has one implicit target, named in its file names and its paper, not in its rows."""
    out = Parsed(DATASET)
    blocks = _blocks(lines(out.read(files[TWEETS]).text))
    if not blocks or not ID_RE.fullmatch(blocks[0][1][0].strip()):
        raise ParseError(f"{TWEETS}: expected an identifier on the first line")
    stance, language = _stance(out, files[STANCE]), _language(out, files[LANGUAGE])
    ids: set[str] = set()
    for n, block in blocks:
        sid = block[0].strip()
        ok = bool(ID_RE.fullmatch(sid))
        labels = stance.get(sid, []) if ok else []
        toks = language.get(sid)
        tags = Counter(t for _, t in toks or [])
        text = "\n".join(block[1:]) or None
        r = Record(record_id=f"{DATASET}:{sid}" if ok else f"{DATASET}:line{n}", source_dataset=DATASET,
                   source_record_id=sid if ok else "", original_text=text,
                   language={(1, 1): "hi-en", (1, 0): "hi", (0, 1): "en"}.get((int(tags["hi"] > 0), int(tags["en"] > 0))),
                   target=target, target_id=target, original_stance_label=labels[0] if len(labels) == 1 else None,
                   annotation_provenance=provenance, usage_restrictions=restrictions,
                   source_metadata={"token_language_counts": {k: tags[k] for k in ("hi", "en", "rest")} if toks else None,
                                    "language_source": "token-level annotation" if toks else None})
        if not ok:
            out.issue(TWEETS, n, "text block without an identifier")
            flag(r, "malformed_row")
        if len(labels) > 1:
            flag(r, "several_labels_for_id")
        if toks is None:
            flag(r, "missing_language_annotation")
        elif text and _squash("".join(t for t, _ in toks)) != _squash(text):
            flag(r, "tokens_differ_from_text")
        if SCIENTIFIC_RE.fullmatch(sid):
            flag(r, "scientific_notation_id")
        ids.add(sid)
        out.records.append(r)
    out.alignment = {"texts": len(blocks), "labels": sum(map(len, stance.values())), "language_blocks": len(language),
                     "texts_without_label": len(ids - set(stance)), "labels_without_text": len(set(stance) - ids),
                     "texts_without_language": len(ids - set(language)),
                     "language_without_text": len(set(language) - ids),
                     "token_tags": dict(sorted(Counter(t for ts in language.values() for _, t in ts).items()))}
    finish(out.records)
    return out
