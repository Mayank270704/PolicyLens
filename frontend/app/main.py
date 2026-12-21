"""PolicyLens application (Streamlit).

    python scripts/run_app.py                 # starts the API and this app, opens the browser
    streamlit run frontend/app/main.py        # API must already run; set POLICYLENS_API_URL

Navigation depends on who is using it:
  public    Consultations (read, give feedback), About & privacy, Staff sign-in
  reviewer  Dashboard, Feedback explorer, Reports, Consultations, Documents, Analysis, Settings
  admin     everything a reviewer sees, plus Data imports and the management controls on each page
Hiding pages is only for clarity: the API enforces every permission itself.
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from frontend.app import nav as registry  # noqa: E402
from frontend.app import state, ui  # noqa: E402

st.set_page_config(page_title="PolicyLens", page_icon=":material/policy:", layout="wide",
                   initial_sidebar_state="expanded")
ui.inject_css()

api = state.client()
if not api.health():
    ui.brand("Public consultation analysis")
    st.title("PolicyLens is starting or unavailable")
    st.error(f"The PolicyLens service is not reachable at `{api.base_url}`.")
    st.markdown("Start the application with `python scripts/run_app.py`. If it is already running, wait a few "
                "seconds and reload this page.")
    st.stop()


def _page(url: str, title: str, icon: str, default: bool = False) -> st.Page:
    """Pages are thin scripts screens/<url>.py (each calls one views/ module). The file is named after the URL
    path so that Streamlit's testing harness (AppTest.switch_page) finds the same page."""
    pg = st.Page(f"screens/{url}.py", title=title, icon=f":material/{icon}:", url_path=url, default=default)
    registry.PAGES[url] = pg
    return pg


portal_page = _page("consultations", "Consultations" if not state.is_staff() else "Public portal", "campaign",
                    default=not state.is_staff())
about_page = _page("about", "About & privacy", "shield")
if state.is_staff():
    pages = {
        "Analytics": [
            _page("dashboard", "Dashboard", "insights", default=True),
            _page("feedback", "Feedback", "forum"),
            _page("reports", "Reports", "description"),
        ],
        "Manage": [
            _page("manage", "Consultations", "folder_open"),
            _page("documents", "Documents", "article"),
            *([_page("imports", "Data imports", "upload_file")] if state.is_admin() else []),
            _page("analysis", "Analysis", "model_training"),
        ],
        "Account": [_page("settings", "Settings", "settings")],
        "Public site": [portal_page, about_page],
    }
else:
    pages = {"Public": [portal_page, about_page],
             "Staff": [_page("signin", "Staff sign-in", "login")]}

nav = st.navigation(pages, position="sidebar")

with st.sidebar:
    ui.brand("Public consultation analysis")
    if state.is_staff():
        u = state.user()
        st.caption(f"Signed in as **{u.get('display_name') or u['username']}** · {u['role']}")
        policies = state.call(api.policies) or []
        if policies:
            by_id = {p["id"]: p for p in policies}
            current = state.selected_pid()
            if current not in by_id:
                current = policies[-1]["id"]
                state.select_pid(current)
            chosen = st.selectbox("Consultation", list(by_id), index=list(by_id).index(current),
                                  format_func=lambda i: f"#{i} · {by_id[i]['title'][:60]}",
                                  help="The consultation shown on the analytics and management pages.")
            if chosen != current:
                state.select_pid(chosen)
                for k in [k for k in st.session_state if str(k).startswith("x_")]:
                    del st.session_state[k]  # per-consultation widget state (filters, pages)
        else:
            state.select_pid(None)
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            state.call(api.logout, quiet=True)
            state.sign_out()
            st.rerun()

state.show_flash()
nav.run()
