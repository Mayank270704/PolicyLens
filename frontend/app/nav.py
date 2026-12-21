"""Page registry, filled by main.py on every run, so one page can send the user to another
(st.switch_page needs the page object)."""
from __future__ import annotations

PAGES: dict = {}
