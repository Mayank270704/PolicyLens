"""Chart helpers and colours shared by the reviewer dashboard (frontend/dashboard/app.py) and the
application (frontend/app/). Colours follow a class, never its position, and stance and sentiment use
different hues so tone is never read as stance."""
from __future__ import annotations

import altair as alt
import pandas as pd

STANCE_ORDER = ["Support", "Oppose", "Neutral", "Unclear"]
STANCE_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # reference categorical slots 1-4 (validated)
# Deliberately different hues from stance, so tone is never read as stance.
SENTIMENT_ORDER = ["Positive", "Neutral", "Negative"]  # positive pole, midpoint, negative pole
# Colour follows the class, never its position; this order validated as adjacent pairs.
SENTIMENT_COLOR = {"Positive": "#6a4ce2", "Neutral": "#f2a600", "Negative": "#ee7fac"}


# Stance filter values that are not labels. "needs_review": a model asked a person to decide (experimental
# providers); "Unclear" stays a label: the historical four-class annotation, shown as recorded.
STANCE_FILTER_NAMES = {"needs_review": "Needs review", "excluded": "Excluded", "pending": "Pending (not analysed)",
                       "Unclear": "Unclear (legacy)"}


def stance_bucket_caption(stance: dict) -> str:
    """One line with the buckets outside the stance chart; every comment is in exactly one bucket."""
    reasons = stance.get("review_reason_distribution") or {}
    review = stance.get("needs_review_count", 0)
    why = (" (" + ", ".join(f"{k} {v}" for k, v in sorted(reasons.items())) + ")") if reasons else ""
    return (f"Needs review: {review}{why}. Excluded: {sum(stance['exclusion_distribution'].values())}. "
            f"Pending (not analysed): {stance['pending_count']}. Stance is the position on the policy, not the tone.")


def pct(n: int, total: int) -> str:
    return f"{(100 * n / total):.0f}%" if total else "–"


NEEDS_REVIEW = "Needs review"


def stance_badge(label: str | None, provisional: bool | None) -> str:
    if not label:
        return "—"
    if label == NEEDS_REVIEW:  # a review status, not a stance, so it is never marked provisional
        return label
    return f"{label} (provisional)" if provisional else label


def resolved_stance_badge(rs: dict | None, pending: str = "Pending") -> str:
    """Badge for a comment detail's resolved_stance. A model row flagged for review shows Needs review even
    when it kept a tentative label; a human decision clears the flag server-side. Exclusion codes,
    provisional marks and the legacy Unclear label display as before."""
    if not rs:
        return pending
    if rs.get("needs_review"):
        return NEEDS_REVIEW
    return stance_badge(rs.get("label") or rs.get("exclusion_code"), rs.get("provisional"))


def bar_chart(df: pd.DataFrame, category: str, order: list[str], colors: list[str], title: str,
              opacity_field: str | None = None) -> alt.Chart:
    """Horizontal bars, one per category, direct-labelled with count and share."""
    total = df["count"].sum()
    totals = df.groupby(category, as_index=False)["count"].sum()
    totals["label"] = totals["count"].map(lambda n: f"{n}  ({pct(n, total)})")
    y = alt.Y(f"{category}:N", sort=order, title=None, axis=alt.Axis(labelFontSize=13, ticks=False, domain=False))
    x = alt.X("count:Q", title="Comments", stack="zero",
              axis=alt.Axis(grid=True, gridOpacity=0.35, tickMinStep=1, domain=False),
              scale=alt.Scale(domainMax=float(totals["count"].max()) * 1.25 if len(totals) else 1))
    color = alt.Color(f"{category}:N", scale=alt.Scale(domain=order, range=colors), legend=None)
    enc = {"y": y, "x": x, "color": color,
           "tooltip": [alt.Tooltip(f"{category}:N"), alt.Tooltip("count:Q", title="comments")]}
    if opacity_field:
        enc["opacity"] = alt.Opacity(f"{opacity_field}:N", scale=alt.Scale(domain=["Human-labelled", "Provisional (model)"], range=[1.0, 0.45]),
                                     legend=alt.Legend(title=None, orient="top"))
        enc["tooltip"].append(alt.Tooltip(f"{opacity_field}:N", title="source"))
        enc["order"] = alt.Order(f"{opacity_field}:N")
    bars = alt.Chart(df).mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2).encode(**enc)
    text = alt.Chart(totals).mark_text(align="left", dx=6, fontSize=12, color="#444").encode(
        y=alt.Y(f"{category}:N", sort=order), x="count:Q", text="label:N"
    )
    # Step sizing: each category gets a fixed 44px band (bar ~ 60% of it) whatever the container does.
    return (bars + text).properties(title=title, height=alt.Step(44)).configure_scale(bandPaddingInner=0.4)
