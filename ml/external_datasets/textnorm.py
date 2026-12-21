"""Meaning-preserving normalisation, script detection and negation tracking.

`normalize` is the text meant for modelling: HTML entities decoded, Unicode NFC, control characters removed,
whitespace collapsed. Case, punctuation, emoji, hashtags, mentions, URLs, every word and the zero-width (non-)
joiners Devanagari needs are kept; nothing is translated or transliterated.

The `*_key` functions are for comparing texts only and are never stored as text."""
from __future__ import annotations

import html
import re
import unicodedata

from ml.indian_stance.common import MENTION_RE, URL_RE, norm_text

_ZW_KEEP = {"\u200c", "\u200d"}  # ZWNJ, ZWJ
_CONTEST_TAG = re.compile(r"#semst\b", re.I)  # SemEval appended this tag to every tweet
_ENTITY = re.compile(r"&(?:#\d+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")
_ZWSP = "\u200b"  # separates words, so it becomes a space

NEGATIONS = {
    "en": {"not", "never", "no", "nor", "none", "neither", "nothing", "nobody", "cannot", "without"},
    "hi-Latn": {"nahi", "nahin", "nahii", "nhi", "nai", "mat", "na", "bina"},
    "hi-Deva": {"नहीं", "नही", "मत", "न", "ना", "बिना"},
    "de": {"nicht", "kein", "keine", "keinen", "keiner", "keinem", "keines", "nie", "nein", "ohne", "weder"},
    "fr": {"ne", "pas", "non", "jamais", "aucun", "aucune", "sans", "ni", "rien"},
    "it": {"non", "no", "mai", "nessun", "nessuna", "senza", "né", "niente"},
}
_NEG_ALL = {unicodedata.normalize("NFC", w) for ws in NEGATIONS.values() for w in ws}


def normalize(text: str | None) -> str:
    # Only complete entities: html.unescape alone also turns a bare "&not" into "¬" and loses the negation.
    t = unicodedata.normalize("NFC", _ENTITY.sub(lambda m: html.unescape(m[0]), text or ""))
    t = "".join(" " if c.isspace() or c == _ZWSP or unicodedata.category(c) == "Cc" else c for c in t
                if c in _ZW_KEEP or c == _ZWSP or unicodedata.category(c) != "Cf")
    return re.sub(r" +", " ", t).strip()


def words(text: str) -> list[str]:
    """Lower-cased words with their combining marks (Python's \\w leaves Devanagari vowel signs out)."""
    out, cur = [], []
    for c in unicodedata.normalize("NFC", text).lower():
        if unicodedata.category(c)[0] in "LM" or c in _ZW_KEEP or (c in "'’" and cur):
            cur.append(c)
        elif unicodedata.category(c) == "Cf" and c != _ZWSP:
            continue  # soft hyphen and the like: invisible inside a word
        elif cur:
            out.append("".join(cur).strip("'’"))
            cur = []
    if cur:
        out.append("".join(cur).strip("'’"))
    return [w for w in out if w]


def negation_count(text: str, languages: tuple[str, ...] | None = None) -> int:
    """Negation words, of every lexicon (to prove that none was lost) or of the named ones (to describe a corpus:
    the French "ne" is also a Hindi case marker)."""
    lex = _NEG_ALL if languages is None else set().union(*(NEGATIONS[x] for x in languages))
    english = languages is None or "en" in languages
    return sum(w in lex or (english and w.endswith(("n't", "n’t"))) for w in words(text))


def text_key(text: str) -> str:
    """Normalised duplicate key: NFKC, whitespace, lower case (the project's existing definition)."""
    return norm_text(normalize(text))


def masked_key(text: str) -> str:
    """Also ignores mentions, URLs, SemEval's contest tag, a leading RT and punctuation: near-identical reposts."""
    t = MENTION_RE.sub(" ", URL_RE.sub(" ", _CONTEST_TAG.sub(" ", normalize(text))))
    toks = words(unicodedata.normalize("NFKC", t))
    nums = re.findall(r"\d+", t)
    return " ".join([*(toks[1:] if toks[:1] == ["rt"] else toks), *nums])


_SCRIPTS = (("Deva", "DEVANAGARI"), ("Latn", "LATIN"), ("Arab", "ARABIC"), ("Cyrl", "CYRILLIC"), ("Grek", "GREEK"),
            ("Beng", "BENGALI"), ("Taml", "TAMIL"), ("Telu", "TELUGU"), ("Gujr", "GUJARATI"), ("Guru", "GURMUKHI"))


def detect_script(text: str) -> str | None:
    """Writing system of the letters (ISO 15924), 'Mixed' when a second script has at least 10% of them, None
    without letters. A script is not a language: Hinglish in Latin letters is 'Latn'. A few stray letters of
    another script are left to the counts in the audit."""
    n: dict[str, int] = {}
    for c in text:
        if c.isalpha():
            if c.isascii():
                code = "Latn"
            else:
                name = unicodedata.name(c, "")
                code = next((k for k, prefix in _SCRIPTS if name.startswith(prefix)), "Other")
            n[code] = n.get(code, 0) + 1
    if not n:
        return None
    ranked = sorted(n.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(ranked) > 1 and ranked[1][1] >= 0.1 * sum(n.values()):
        return "Mixed"
    return ranked[0][0]
