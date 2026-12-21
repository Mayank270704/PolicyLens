"""Per-browser-session state: the API client with this session's sign-in token, the signed-in user, and
the consultation selected for the staff pages. The token lives in Streamlit's server-side session only;
it is never put in the URL, a cookie or browser storage, so reloading the page signs the user out."""
from __future__ import annotations

from typing import Any, Callable, Optional

import streamlit as st

from frontend.dashboard.api_client import ApiError, PolicyLensClient


def client() -> PolicyLensClient:
    if "api" not in st.session_state:
        st.session_state["api"] = PolicyLensClient()
    c: PolicyLensClient = st.session_state["api"]
    c.token = st.session_state.get("token")
    return c


def user() -> Optional[dict]:
    return st.session_state.get("user")


def role() -> str:
    u = user()
    return u["role"] if u else "public"


def is_admin() -> bool:
    return role() == "admin"


def is_staff() -> bool:
    return role() in ("reviewer", "admin")


def sign_in(token: str, user_info: dict) -> None:
    st.session_state["token"] = token
    st.session_state["user"] = user_info


def sign_out(message: Optional[str] = None) -> None:
    for k in ("token", "user"):
        st.session_state.pop(k, None)
    if message:
        st.session_state["flash"] = ("warning", message)


def flash(kind: str, message: str) -> None:
    """A message shown once, at the top of the next page render."""
    st.session_state["flash"] = (kind, message)


def show_flash() -> None:
    item = st.session_state.pop("flash", None)
    if item:
        kind, message = item
        getattr(st, kind, st.info)(message)


def call(fn: Callable[..., Any], *args, quiet: bool = False, **kwargs) -> Any:
    """Calls the API. On an expired session signs out and reruns to the sign-in page; on any other error
    shows the API's message and returns None (or re-raises when quiet=False is not wanted)."""
    try:
        return fn(*args, **kwargs)
    except ApiError as e:
        if e.status_code == 401 and st.session_state.get("token"):
            sign_out("Your session has ended. Please sign in again.")
            st.rerun()
        if not quiet:
            st.error(_friendly(e))
        return None


_FAILED = object()


def ok(fn: Callable[..., Any], *args, **kwargs) -> bool:
    """For calls with no response body (204): True on success; on failure shows the error, returns False."""
    def wrapped():
        try:
            fn(*args, **kwargs)
            return True
        except ApiError as e:
            if e.status_code == 401 and st.session_state.get("token"):
                raise
            st.error(_friendly(e))
            return _FAILED
    return call(wrapped) is True


def _friendly(e: ApiError) -> str:
    msg = str(e)
    # "POST /path -> 409: message" -> "message"
    return msg.split(": ", 1)[1] if " -> " in msg and ": " in msg else msg


def selected_pid() -> Optional[int]:
    return st.session_state.get("pid")


def select_pid(pid: Optional[int]) -> None:
    st.session_state["pid"] = pid
