# Permission request — MyGov consultation comments (SUPERSEDED — DO NOT SEND)

> **SUPERSEDED 2026-11-14 — DO NOT SEND.** MyGov has already replied with "no objection" to non-commercial academic research, subject to seven conditions. See [MYGOV_PERMISSION_CLEARANCE.md](MYGOV_PERMISSION_CLEARANCE.md). This draft is kept unchanged below for the record only. Do not ask MyGov for the same permission again. Only a **scope change** needs a new request (condition 7).

> **Status: DRAFT — NOT SENT. No permission has been requested, granted or refused.** Fields in `[square brackets]` must be completed by the principal investigator from real information. None has been filled in with assumed details.
>
> **Separate from ethics:** this letter asks the **platform / rights holder** for permission. It does **not** replace institutional ethics review ([ETHICS_REVIEW_CHECKLIST.md](ETHICS_REVIEW_CHECKLIST.md)). Annotation text stays blocked until **both** written decisions exist (see §6).
>
> **Evidence base:** [reports/INDIAN_DATA_PROVENANCE_AND_RIGHTS.md](../../reports/INDIAN_DATA_PROVENANCE_AND_RIGHTS.md) and `OLD:indian/reports/source_rights_corpus_freeze_audit_v1/source_rights_audit.md`.

---

**To:** [Recipient office at MyGov / Ministry of Electronics and Information Technology / National Informatics Centre. The PI must take this from MyGov's official contact or grievance page; no address is assumed here.]
**From:** [PI name, title, department, institution, official email]
**Date:** [date of sending]
**Subject:** Request for permission to use public comments from the 2016 MyGov consultation "Government Open Data Use License – India" for non-commercial academic research

Dear [title / office],

## 1. Who we are and what we are asking

[Institution] is conducting non-commercial academic research on automatically identifying the **stance** (support, opposition, neutrality, or unclear position) that public comments take toward a government policy proposal. We ask for written permission, or written guidance on whom to approach, to use comments submitted to the MyGov consultation **"Government Open Data Use License – India" (2016)** for the limited purposes in §3.

## 2. The material, and what has already been done with it

- **Source:** comments displayed on the MyGov consultation page and its static archive (`static.mygov.in/archive/mygov/en/public/group-issue/public-consultation-government-open-data-use-license-india/`).
- **How it was obtained:** 56 archived pages (page indices 0–54, one saved twice) were saved with the HTTrack website copier; the recorded mirror timestamps run from 6 to 8 May 2026. [PI to confirm who saved them, and that no login, API or non-public area was used. This is not evidenced in the local records.]
- **Extent:** 550 unique comments (560 records including repeats), about 48.6% of the 1,132 submissions the page displays. Attachments and replies were not saved.
- **Processing already carried out locally, which we disclose:**
  - text extraction and cleaning;
  - counts and quality checks;
  - automated flagging of possible personal information;
  - an exploratory topic-grouping experiment.
  
  Nothing has been published or shared outside the project, and no comment has been annotated.

## 3. Uses for which permission is requested

| # | Activity | Requested |
|---|---|---|
| A | Keep the saved copy and process it locally for research (cleaning, counting, de-duplication) | Yes |
| B | **Blinded human annotation** of stance by named members of the research team, on redacted text, under confidentiality | Yes |
| C | Train and evaluate research classification models on the annotated comments, kept internally | Yes |
| D | Publish **aggregate** results only (counts, agreement statistics, model accuracy figures) in academic outputs | Yes |
| E | Publish verbatim comments, excerpts, usernames or comment identifiers | **No; not requested** |
| F | Redistribute the comments, or datasets or models containing them, to third parties | **No; not requested** |
| G | Any commercial use | **No; not requested** |

## 4. Safeguards we will apply

1. **Redaction:** emails, phone numbers, identity-number patterns and URLs are replaced by placeholders. Comments containing sign-offs or names are withheld until reviewed by hand.
2. **Minimisation:** usernames are excluded from annotation files.
3. **Restricted access:** only named project members, on access-controlled storage, under confidentiality terms.
4. **Retention:** retained only for the project's duration plus [period set by the institution], then deleted.
5. **Ethics:** we will not proceed without our institution's ethics decision ([approval / exemption reference — pending]).

## 5. Questions on which we need your written answer

1. What terms of use, consent notice and privacy notice applied to people submitting comments to this consultation in 2016?
2. Do those terms, or MyGov's current copyright policy, permit the uses A–D? Is MyGov able to authorise them? Or, because the comments are user-submitted content, must permission come from the individual commenters?
3. If MyGov can authorise them, may we have written permission for A–D, together with any conditions (attribution, retention, notice)?
4. If MyGov cannot authorise them, is there an alternative route you would recommend, such as an official dataset release or a data-sharing request?

We would be grateful for a written reply. We will not process the comments further until we have one.

Yours sincerely,
[PI name, signature]

---

## 6. How the reply is recorded (internal; not part of the letter)

- **Recording the reply:** transcribe the written reply, verbatim in meaning, into a clearance record (`CLEARANCE_RECORD_TEMPLATE.json`) with:
  - `decision_type = rights_permission`;
  - `decided_by` = the replying office;
  - `decision_date` = the reply's date;
  - `evidence_reference` = the reply's reference number, or its storage location;
  - `permitted_activities` = exactly the activities granted;
  - `conditions` = any conditions attached.
- **Storage:** store the record and the reply outside git.
- **A refusal or no reply** is recorded as `status = NOT_CLEARED`, or not recorded at all. **Text materialisation remains blocked.**
- **Ethics is separate:** a rights permission alone does not unblock anything. `materialize_text.py` also requires a separate `ethics_approval` or `ethics_exemption` record.
