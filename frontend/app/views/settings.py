"""Account (change password), staff accounts (administrators) and system information."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from frontend.app import state, ui


def page() -> None:
    api = state.client()
    ui.header("Settings", eyebrow="Account")
    tabs = st.tabs(["My account", "Staff accounts", "System"] if state.is_admin() else ["My account", "System"])
    with tabs[0]:
        _account(api)
    if state.is_admin():
        with tabs[1]:
            _users(api)
    with tabs[-1]:
        _system(api)


def _account(api) -> None:
    u = state.user()
    st.markdown(f"Signed in as **{u['username']}** ({u['role']}).")
    with st.form("change_pw", clear_on_submit=True):
        st.markdown("**Change password**")
        cur = st.text_input("Current password", type="password", autocomplete="current-password")
        new1 = st.text_input("New password", type="password", help="At least 10 characters.", autocomplete="new-password")
        new2 = st.text_input("Repeat new password", type="password", autocomplete="new-password")
        go = st.form_submit_button("Change password")
    if go:
        if new1 != new2:
            st.error("The new passwords do not match.")
        elif state.ok(api.change_password, cur, new1):
            state.sign_out()
            state.flash("success", "Password changed. Please sign in with the new password.")
            st.rerun()


def _users(api) -> None:
    users = state.call(api.users) or []
    st.dataframe(pd.DataFrame([{"ID": u["id"], "Username": u["username"], "Name": u.get("display_name") or "",
                                "Role": u["role"], "Active": u["is_active"], "Last sign-in": ui.when(u.get("last_login_at"))}
                               for u in users]), hide_index=True, width="stretch")
    left, right = st.columns(2, gap="large")
    with left, st.form("new_user", clear_on_submit=True):
        st.markdown("**Add a staff account**")
        username = st.text_input("Username")
        display = st.text_input("Display name (optional)")
        role = st.selectbox("Role", ["reviewer", "admin"],
                            help="Reviewers read analytics and download reports. Administrators also manage "
                                 "consultations, imports, analysis and accounts.")
        pw = st.text_input("Initial password", type="password", help="At least 10 characters; share it securely.")
        go = st.form_submit_button("Create account", type="primary")
    if go and state.call(api.create_user, username.strip(), pw, role, display):
        state.flash("success", f"Account '{username.strip().lower()}' created.")
        st.rerun()
    with right:
        st.markdown("**Change an account**")
        others = {u["id"]: u for u in users}
        if not others:
            return
        uid = st.selectbox("Account", list(others), format_func=lambda i: f"{others[i]['username']} ({others[i]['role']})")
        target = others[uid]
        c1, c2 = st.columns(2)
        new_role = "admin" if target["role"] == "reviewer" else "reviewer"
        if c1.button(f"Make {new_role}", width="stretch") and state.call(api.update_user, uid, role=new_role):
            state.flash("success", f"{target['username']} is now {new_role}.")
            st.rerun()
        label = "Disable" if target["is_active"] else "Enable"
        if c2.button(label, width="stretch") and state.call(api.update_user, uid, is_active=not target["is_active"]):
            state.flash("success", f"{target['username']} {'disabled' if target['is_active'] else 'enabled'}.")
            st.rerun()
        with st.form("reset_pw", clear_on_submit=True):
            npw = st.text_input(f"New password for {target['username']}", type="password")
            if st.form_submit_button("Reset password") and state.ok(api.reset_password, uid, npw):
                st.success(f"Password reset; {target['username']} was signed out everywhere.")
        st.caption("Disabling an account or resetting its password signs it out everywhere. The last active "
                   "administrator cannot be disabled or demoted.")


def _system(api) -> None:
    info = state.call(api.system_info)
    if not info:
        return
    ui.show_badges(ui.kv("Authentication", info["auth_mode"]), ui.kv("Database", info["database"]),
                   ui.kv("Consultations", info["consultations"]),
                   ui.kv("Model downloads", "allowed" if info["model_downloads_allowed"] else "off (local cache only)"))
    st.dataframe(pd.DataFrame([{"Component": m["component"], "Model": m["model"],
                                "Available": "yes" if m["available"] else "NO", "Kind": m["kind"],
                                "If unavailable": m["if_unavailable"]} for m in info["models"]]),
                 hide_index=True, width="stretch")
    st.caption("PolicyLens runs on this computer only (it listens on 127.0.0.1). It has not had the security review "
               "an internet-facing deployment needs.")
