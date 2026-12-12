"""Word cloud rendered as HTML (font size ~ how many comments use a term).

Built without the `wordcloud` package so the demo needs no new dependency;
words stay real, selectable text with a hover tooltip, which a rendered
image would not give. Terms are laid out alphabetically so a reviewer can
scan for a word; size and colour both encode frequency.
"""
from __future__ import annotations

import html
import math

MIN_REM, MAX_REM = 0.8, 2.8
# Sequential blue ramp, dark steps only so every word clears text contrast on
# a light surface (reference palette steps 450 -> 700).
RAMP = ["#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]


def term_cloud_html(terms: list[dict], max_terms: int = 80) -> str:
    terms = [t for t in terms if t.get("count", 0) > 0][:max_terms]
    if not terms:
        return '<p style="color:#666">No terms to show for the current filters.</p>'
    lo = min(t["count"] for t in terms)
    hi = max(t["count"] for t in terms)
    span = math.sqrt(hi) - math.sqrt(lo) or 1.0
    spans = []
    for t in sorted(terms, key=lambda t: t["term"]):
        w = (math.sqrt(t["count"]) - math.sqrt(lo)) / span if hi != lo else 0.5
        size = MIN_REM + w * (MAX_REM - MIN_REM)
        color = RAMP[min(len(RAMP) - 1, int(w * len(RAMP)))]
        word = html.escape(t["term"])
        noun = "comment" if t["count"] == 1 else "comments"
        spans.append(
            f'<span title="{word}: {t["count"]} {noun}" '
            f'style="font-size:{size:.2f}rem;color:{color};font-weight:{500 if w < 0.5 else 650};'
            f'line-height:1.15;margin:0.15rem 0.45rem;display:inline-block">{word}</span>'
        )
    return (
        '<div role="img" aria-label="Word cloud of the most frequent terms" '
        'style="text-align:center;padding:1rem 0.5rem;border:1px solid rgba(128,128,128,0.25);border-radius:8px">'
        + "".join(spans) + "</div>"
    )
