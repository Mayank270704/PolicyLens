"""Public feedback submission (the citizen portal, routers/public.py).

- Only a published consultation inside its feedback window accepts feedback (services/consultations.py).
- Each submission form carries a random `submission_token`; it becomes the comment's source record id
  under the source dataset "citizen_portal". Sending the same token again (a double click, a retried
  request) returns the original receipt instead of counting the submission twice.
- A different citizen sending identical text is a real second submission: as everywhere else in
  PolicyLens, identical texts are merged into one comment whose `multiplicity` counts them, and the new
  submission is recorded as a source alias, with its own section, channel and date, so it stays
  traceable and counts under the section it was written about (services/comment_store.py).
- Concurrent submissions are safe: the count is one atomic SQL increment, and a submission that loses a
  race on the unique constraints is retried (503 "busy" only if the database stays locked).
- The PII heuristic runs at submission time, so reviewers see the redacted text from the start.
  It matches a few patterns only (services/privacy.py); it does not anonymise.
- Contact details are optional, stored only with explicit consent, in submitter_contacts (never joined
  into analytics, reports or exports), and readable by administrators only.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Optional

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.app.models.contact import SubmitterContact
from backend.app.models.policy import PolicyDocument, PolicySection
from backend.app.services import comment_store
from backend.app.services import consultations as lifecycle
from backend.app.services.validation import classify_comment_for_exclusion

PORTAL_DATASET = "citizen_portal"
PORTAL_CHANNEL = "web_portal"
MIN_CHARS, MAX_CHARS = 10, 5000
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
RATE_LIMIT, RATE_WINDOW = 20, 60.0  # submissions per client address per minute


class FeedbackRejected(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass
class Receipt:
    reference: str
    duplicate_request: bool
    merged_with_identical_text: bool
    received_at: str


class _RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if t > now - RATE_WINDOW]
            if len(hits) >= RATE_LIMIT:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


rate_limiter = _RateLimiter()


def reference_for(token: str) -> str:
    return f"PL-{token[:10].upper()}"


def submit(db: Session, policy: PolicyDocument, *, text: str, token: str, section_id: Optional[int] = None,
           language: Optional[str] = None, contact_name: Optional[str] = None, contact_email: Optional[str] = None,
           consent_to_contact: bool = False) -> Receipt:
    window = lifecycle.feedback_window(policy)
    if not window.accepting:
        raise FeedbackRejected(window.reason, status=409)
    if not TOKEN_RE.match(token or ""):
        raise FeedbackRejected("The form is missing its submission reference; reload the page and try again.")

    text = (text or "").strip()
    if len(text) < MIN_CHARS:
        raise FeedbackRejected(f"Please write at least {MIN_CHARS} characters of feedback.")
    if len(text) > MAX_CHARS:
        raise FeedbackRejected(f"Feedback is limited to {MAX_CHARS} characters; please shorten it.")
    if classify_comment_for_exclusion(text) == "UNINTELLIGIBLE":
        raise FeedbackRejected("The feedback must contain words, not only numbers or symbols.")

    name = (contact_name or "").strip()
    email = (contact_email or "").strip()
    if (name or email) and not consent_to_contact:
        raise FeedbackRejected("You entered contact details but did not agree to be contacted. "
                               "Tick the consent box, or remove the details.")
    if email and not EMAIL_RE.match(email):
        raise FeedbackRejected("The email address does not look valid.")
    if consent_to_contact and not (name or email):
        raise FeedbackRejected("You agreed to be contacted but gave no contact details.")

    if section_id is not None:
        latest = lifecycle.latest_processed_version(db, policy.id)
        section = db.get(PolicySection, section_id)
        if section is None or latest is None or section.policy_document_version_id != latest.id:
            raise FeedbackRejected("The selected section is not part of this consultation's current document.")

    received = lifecycle.now()
    policy_id = policy.id

    def attempt() -> Receipt:
        stored = comment_store.store_submission(
            db, policy_id, text, dataset=PORTAL_DATASET, record_id=token, section_id=section_id,
            language=language, channel=PORTAL_CHANNEL, submitted_at=received.isoformat(), screen_now=True)
        if stored.duplicate:
            return Receipt(reference_for(token), True, stored.comment.multiplicity > 1, received.isoformat())
        if consent_to_contact:
            db.add(SubmitterContact(comment_id=stored.comment.id, submission_ref=token, email=email or None,
                                    display_name=name[:200] or None, consent_to_contact=True))
        db.commit()
        return Receipt(reference_for(token), False, stored.merged, received.isoformat())

    try:
        # Concurrent submissions of the same text or token race on the unique constraints; the loser is
        # rolled back and tried again, and then merges into (or recognises) the winner's row.
        return comment_store.retrying(db, attempt)
    except (IntegrityError, OperationalError, comment_store.SourceConflict) as e:
        if comment_store.is_conflict(e):
            raise FeedbackRejected("The service is busy; please submit again in a moment.", status=503) from e
        raise
