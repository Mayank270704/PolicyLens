"""Design system for the application: a restrained public-sector analytics look (navy, slate and one
amber accent for warnings), consistent spacing and type, and small components used by every page."""
from __future__ import annotations

from datetime import datetime, timezone
from html import escape
from typing import Optional

import streamlit as st

NAVY = "#14325c"
INK = "#1d2733"
SLATE = "#4a5868"
LINE = "#d5dde8"
SURFACE = "#f3f6fa"

STATUS_STYLE = {
    # consultation lifecycle
    "draft": ("#4a5868", "#eef1f5", "Draft"),
    "published": ("#0b6b3a", "#e3f4ea", "Published"),
    "closed": ("#7a3b00", "#fbeee0", "Closed"),
    # analysis jobs and stages
    "queued": ("#4a5868", "#eef1f5", "Queued"),
    "running": ("#0e4a96", "#e4eefb", "Running"),
    "completed": ("#0b6b3a", "#e3f4ea", "Completed"),
    "partial": ("#7a5200", "#fff4d6", "Partial"),
    "failed": ("#a1221c", "#fde8e7", "Failed"),
    "interrupted": ("#a1221c", "#fde8e7", "Interrupted"),
    "skipped": ("#7a5200", "#fff4d6", "Skipped"),
    "pending": ("#4a5868", "#eef1f5", "Pending"),
    "processed": ("#0b6b3a", "#e3f4ea", "Processed"),
}

_CSS = f"""
<style>
  .block-container {{padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1240px;}}
  h1, h2, h3 {{color: {NAVY}; letter-spacing: -0.01em;}}
  h1 {{font-size: 1.85rem !important; font-weight: 700 !important;}}
  h2 {{font-size: 1.35rem !important;}}
  h3 {{font-size: 1.1rem !important;}}
  [data-testid="stSidebar"] {{background: {SURFACE}; border-right: 1px solid {LINE};}}
  .pl-brand {{display:flex; align-items:center; gap:.6rem; padding:.2rem 0 .8rem 0;}}
  .pl-brand-mark {{width:34px; height:34px; border-radius:8px; background:{NAVY}; color:#fff; display:flex;
                   align-items:center; justify-content:center; font-weight:700; font-size:1rem;}}
  .pl-brand-name {{font-weight:700; color:{NAVY}; font-size:1.05rem; line-height:1.1;}}
  .pl-brand-sub {{color:{SLATE}; font-size:.75rem;}}
  .pl-eyebrow {{color:{SLATE}; font-size:.78rem; text-transform:uppercase; letter-spacing:.06em; font-weight:600;
                margin-bottom:.15rem;}}
  .pl-sub {{color:{SLATE}; font-size:.95rem; margin-top:-.4rem; margin-bottom:1rem;}}
  .pl-badge {{display:inline-block; padding:.12rem .55rem; border-radius:999px; font-size:.78rem; font-weight:600;
              border:1px solid rgba(0,0,0,.06); white-space:nowrap;}}
  .pl-kv {{color:{SLATE}; font-size:.85rem;}}
  .pl-kv b {{color:{INK}; font-weight:600;}}
  .pl-receipt {{border:1px solid #9cc9ad; background:#f1faf4; border-radius:10px; padding:1rem 1.2rem;}}
  .pl-receipt .ref {{font-family:Consolas, monospace; font-size:1.25rem; font-weight:700; color:#0b6b3a;}}
  .pl-quote {{border-left:3px solid #9fb3cc; padding:.35rem .8rem; margin:.35rem 0; color:{INK}; background:#fafbfd;}}
  .pl-muted {{color:{SLATE}; font-size:.85rem;}}
  div[data-testid="stMetric"] {{background:#fff;}}
  div[data-testid="stMetricLabel"] p {{color:{SLATE}; font-weight:600;}}
  .stTabs [data-baseweb="tab-list"] {{gap: .25rem;}}
  .stTabs [data-baseweb="tab"] {{padding: .4rem .9rem;}}
</style>
"""


def inject_css() -> None:
    st.html(_CSS)


def brand(subtitle: str) -> None:
    st.html(f"<div class='pl-brand'><div class='pl-brand-mark' aria-hidden='true'>PL</div>"
            f"<div><div class='pl-brand-name'>PolicyLens</div><div class='pl-brand-sub'>{escape(subtitle)}</div></div></div>")


def header(title: str, subtitle: Optional[str] = None, eyebrow: Optional[str] = None) -> None:
    if eyebrow:
        st.html(f"<div class='pl-eyebrow'>{escape(eyebrow)}</div>")
    st.title(title)
    if subtitle:
        st.html(f"<div class='pl-sub'>{escape(subtitle)}</div>")


def badge(status: Optional[str], text: Optional[str] = None) -> str:
    fg, bg, label = STATUS_STYLE.get((status or "").lower(), (SLATE, "#eef1f5", status or "—"))
    return f"<span class='pl-badge' style='color:{fg};background:{bg}'>{escape(text or label)}</span>"


def show_badges(*items: str) -> None:
    st.html(" ".join(items))


def when(value: Optional[str], with_time: bool = True) -> str:
    """ISO timestamp -> '20 Dec 2026, 14:05 UTC' (or '—')."""
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%d %b %Y, %H:%M UTC") if with_time else dt.strftime("%d %b %Y")


def kv(label: str, value) -> str:
    return f"<span class='pl-kv'>{escape(label)}: <b>{escape(str(value))}</b></span>"


def empty(message: str, hint: Optional[str] = None) -> None:
    st.info(message + (f"\n\n{hint}" if hint else ""), icon=":material/info:")


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "—"
