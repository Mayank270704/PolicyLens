"""Staff sign-in, and the one-time creation of the first administrator."""
from __future__ import annotations

import streamlit as st

from frontend.app import state, ui


def page() -> None:
    api = state.client()
    status = state.call(api.auth_status) or {}
    if status.get("setup_required"):
        _first_admin(api, status)
        return
    ui.header("Staff sign-in", "For consultation administrators and reviewers. Citizens do not need an account.")
    left, _ = st.columns([0.55, 0.45])
    with left, st.form("signin"):
        username = st.text_input("Username", autocomplete="username")
        password = st.text_input("Password", type="password", autocomplete="current-password")
        go = st.form_submit_button("Sign in", type="primary", width="stretch")
    if go:
        if not username or not password:
            st.error("Enter your username and password.")
            return
        res = state.call(api.login, username.strip(), password)
        if res:
            state.sign_in(res["token"], res["user"])
            st.rerun()
    st.caption("Forgotten password: ask an administrator to reset it (Settings → Users), or run "
               "`python scripts/manage_users.py reset-password <username>` on the server.")


def _first_admin(api, status: dict) -> None:
    ui.header("Set up PolicyLens", "Create the first administrator account.", eyebrow="First run")
    if not status.get("setup_via_web"):
        st.warning("Web setup is not enabled for this server. Create the first administrator on the server with "
                   "`python scripts/manage_users.py create-admin <username>`, then reload this page.")
        return
    st.markdown("Enter the **setup code** printed in the window where PolicyLens was started "
                "(`python scripts/run_app.py`). The code works once, only while no account exists.")
    left, _ = st.columns([0.6, 0.4])
    with left, st.form("setup"):
        code = st.text_input("Setup code", type="password")
        username = st.text_input("Administrator username", help="3–64 characters: lowercase letters, digits, . _ -")
        display = st.text_input("Display name (optional)")
        pw1 = st.text_input("Password", type="password", help="At least 10 characters.", autocomplete="new-password")
        pw2 = st.text_input("Repeat password", type="password", autocomplete="new-password")
        go = st.form_submit_button("Create administrator", type="primary", width="stretch")
    if go:
        if pw1 != pw2:
            st.error("The two passwords do not match.")
            return
        res = state.call(api.setup_admin, username.strip(), pw1, code, display)
        if res:
            state.sign_in(res["token"], res["user"])
            state.flash("success", "Administrator created. Next: create a consultation under Manage → Consultations.")
            st.rerun()
