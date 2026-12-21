"""Citizen portal: browse published consultations, read the policy document, submit feedback. No
account, no technical knowledge needed. Never shows anyone's feedback; a citizen sees only their own
receipt."""
from __future__ import annotations

import uuid
from html import escape

import streamlit as st

from frontend.app import state, ui

MAX_CHARS = 5000
LANGUAGES = {"": "Prefer not to say", "en": "English", "hi": "Hindi", "other": "Another language"}


def page() -> None:
    api = state.client()
    open_id = st.session_state.get("portal_open")
    if open_id is not None:
        _detail(api, open_id)
        return
    ui.header("Public consultations", "Read draft policies and tell the consultation team what you think.",
              eyebrow="Have your say")
    items = state.call(api.public_consultations)
    if items is None:
        return
    if not items:
        ui.empty("There are no public consultations at the moment.", "Please check again later.")
        return
    open_items = [c for c in items if c["accepting_feedback"]]
    other = [c for c in items if not c["accepting_feedback"]]
    for title, group in (("Open for feedback", open_items), ("Not accepting feedback", other)):
        if not group:
            continue
        st.subheader(f"{title} ({len(group)})")
        for c in group:
            with st.container(border=True):
                left, right = st.columns([0.78, 0.22], vertical_alignment="center")
                left.markdown(f"#### {c['title']}")
                badges = [ui.badge(c["status"])]
                if c.get("jurisdiction"):
                    badges.append(ui.kv("Issued by", c["jurisdiction"]))
                if c.get("closes_at") and c["status"] == "published":
                    badges.append(ui.kv("Closes", ui.when(c["closes_at"])))
                with left:
                    ui.show_badges(*badges)
                    if c.get("description"):
                        st.caption(c["description"][:300] + ("…" if len(c["description"]) > 300 else ""))
                    if not c["accepting_feedback"]:
                        st.caption(c["feedback_status"])
                label = "Read and respond" if c["accepting_feedback"] else "Read"
                if right.button(label, key=f"open-{c['id']}", type="primary" if c["accepting_feedback"] else "secondary",
                                width="stretch"):
                    st.session_state["portal_open"] = c["id"]
                    st.rerun()


def _detail(api, pid: int) -> None:
    if st.button("← All consultations", type="tertiary"):
        st.session_state.pop("portal_open", None)
        st.rerun()
    c = state.call(api.public_consultation, pid)
    if c is None:
        return
    ui.header(c["title"], eyebrow="Public consultation")
    badges = [ui.badge(c["status"])]
    if c.get("jurisdiction"):
        badges.append(ui.kv("Issued by", c["jurisdiction"]))
    if c.get("opens_at"):
        badges.append(ui.kv("Opens", ui.when(c["opens_at"])))
    if c.get("closes_at") and c["status"] == "published":
        badges.append(ui.kv("Closes", ui.when(c["closes_at"])))
    ui.show_badges(*badges)
    if c.get("description"):
        st.markdown(c["description"])
    if c.get("source_url"):
        st.caption(f"Source: {c['source_url']}")

    doc_col, form_col = st.columns([0.55, 0.45], gap="large")
    with doc_col:
        st.subheader("Policy document")
        doc = c.get("document")
        if not doc:
            st.info("No policy document has been published for this consultation; the description above is the "
                    "full text available.")
        else:
            st.caption(f"{doc['filename']} · version {doc['version_number']} · {len(doc['sections'])} section(s)")
            if len(doc["sections"]) > 1:
                for s in doc["sections"]:
                    with st.expander(s["label"]):
                        st.text(s["text"])
            else:
                with st.container(height=520, border=True):
                    st.text(doc["text"])
    with form_col:
        st.subheader("Your feedback")
        if not c["accepting_feedback"]:
            st.warning(c["feedback_status"])
        else:
            _form(api, c)
        with st.expander("How your feedback is used (privacy)"):
            st.markdown(c["privacy_notice"])


def _form(api, c: dict) -> None:
    key = f"portal_token_{c['id']}"
    if key not in st.session_state:
        st.session_state[key] = uuid.uuid4().hex
    receipt = st.session_state.get(f"portal_receipt_{c['id']}")
    if receipt:
        st.html(f"<div class='pl-receipt' role='status'><div><b>{escape(receipt['message'])}</b></div>"
                f"<div>Your reference: <span class='ref'>{escape(receipt['reference'])}</span></div>"
                f"<div class='pl-muted'>Received {ui.when(receipt['received_at'])}. Keep the reference if you want "
                f"to ask about your submission.</div></div>")
        if st.button("Submit another response"):
            st.session_state.pop(f"portal_receipt_{c['id']}", None)
            st.rerun()
        return
    sections = (c.get("document") or {}).get("sections") or []
    with st.form(f"feedback-{c['id']}", clear_on_submit=False):
        section_id = None
        if len(sections) > 1:
            options = [None] + [s["id"] for s in sections]
            labels = {s["id"]: s["label"][:90] for s in sections}
            section_id = st.selectbox("Which part of the document is this about? (optional)", options,
                                      format_func=lambda v: "The whole consultation / general" if v is None else labels[v])
        text = st.text_area("Your comments", height=220, max_chars=MAX_CHARS,
                            placeholder="Tell the team what you think and why. Please do not include personal "
                                        "details such as phone numbers or addresses.")
        language = st.selectbox("Language of your comment", list(LANGUAGES), format_func=LANGUAGES.get)
        with st.expander("Contact details (optional)"):
            st.caption("Only if you want the consultation team to be able to contact you about your feedback. Stored "
                       "separately from your comments and never published.")
            name = st.text_input("Name")
            email = st.text_input("Email")
            consent = st.checkbox("I agree that the consultation team may contact me about this feedback.")
        sent = st.form_submit_button("Submit feedback", type="primary", width="stretch")
    if not sent:
        return
    if len(text.strip()) < 10:
        st.error("Please write at least 10 characters of feedback.")
        return
    res = state.call(api.submit_feedback, c["id"], text=text, submission_token=st.session_state[key],
                     section_id=section_id, language=language or None, contact_name=name or None,
                     contact_email=email or None, consent_to_contact=consent)
    if res:
        st.session_state[f"portal_receipt_{c['id']}"] = res
        st.session_state[key] = uuid.uuid4().hex  # the next response is a new submission
        st.rerun()


def about_page() -> None:
    ui.header("About PolicyLens and your privacy", eyebrow="About")
    st.markdown("""
PolicyLens helps a consultation team read and understand every response to a public consultation.

**What happens to your feedback**
- It is stored by the consultation team and read by authorised staff reviewers. Other members of the public cannot
  see it.
- Automated tools help staff read large numbers of responses: they estimate the *tone* of each comment
  (sentiment), its *position* on the proposal (stance) and group similar comments together. These estimates are
  aids for staff, not decisions, and some are explicitly marked as provisional.
- An automatic check hides email addresses and phone numbers from reviewers, but it cannot find every personal
  detail, so please do not include personal information in your comments.
- Contact details are optional, kept separately from your comments, used only to contact you about your
  feedback, and stored only if you tick the consent box.

**Submitting the same response twice** — if you press *Submit* again for the same response, it is recognised and
not counted twice.
""")
