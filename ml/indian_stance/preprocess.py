"""Text preprocessing shared by training and prediction (stored inside the saved model, so both use the same code).

Deliberately light, because stance cues are easy to destroy:
- Unicode NFKC normalisation (ligatures, full-width forms), lower-casing, whitespace collapsed to single spaces;
- NO stop-word removal: negations such as "not", "never", "no", "nahin"/"नहीं" are kept;
- NO stemming or lemmatisation (no experiment has justified it; it also mangles Hindi and policy terms);
- placeholders inserted by redaction ([EMAIL], [URL], [PHONE], [ID_NUMBER], [NAME]) become single tokens.
"""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

PLACEHOLDER_RE = re.compile(r"\[(EMAIL|URL|PHONE|ID_NUMBER|NAME|ORGANISATION|USER)\]", re.I)
WS_RE = re.compile(r"\s+")
NEGATION_CONTRACTION_RE = re.compile(r"n['’]t\b", re.I)
# Keeps Devanagari words whole (vowel signs are not \w in Python's regex) and keeps 2+ character tokens.
TOKEN_PATTERN = r"(?u)[\wऀ-ॣ०-ॿ]{2,}"
NEGATIONS = ("not", "no", "never", "nor", "none", "nothing", "cannot", "without", "nahin", "nahi", "नहीं", "मत", "न")


def normalise_for_model(text) -> str:
    """Model-side normalisation. Module-level so a pickled vectoriser can find it after a restart."""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    t = PLACEHOLDER_RE.sub(lambda m: f" ph{m.group(1).lower()} ", t)
    t = NEGATION_CONTRACTION_RE.sub(" not", t)  # "don't"/"don’t" -> "do not": the negation stays its own token
    return WS_RE.sub(" ", t).strip().lower()


def clean_input_rows(df: pd.DataFrame, id_col: str, text_col: str) -> tuple[pd.DataFrame, dict]:
    """Validate a batch of comments for prediction. Returns the frame with a `_problem` column (blank = usable)
    and a summary. Rows are never dropped silently: unusable rows stay in the output, flagged for review."""
    missing = [c for c in (id_col, text_col) if c not in df.columns]
    if missing:
        raise ValueError(f"input is missing required column(s) {missing}; expected '{id_col}' and '{text_col}'")
    out = df[[id_col, text_col]].copy()
    out[id_col] = out[id_col].fillna("").astype(str).str.strip()
    out[text_col] = out[text_col].fillna("").astype(str)
    problem = pd.Series("", index=out.index, dtype=object)
    problem[out[text_col].map(normalise_for_model) == ""] = "EMPTY_TEXT"
    problem[out[id_col] == ""] = "MISSING_ID"
    out["_problem"] = problem
    summary = {"rows": int(len(out)), "usable": int((problem == "").sum()),
               "empty_text": int((problem == "EMPTY_TEXT").sum()), "missing_id": int((problem == "MISSING_ID").sum())}
    return out, summary
