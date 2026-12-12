"""Comment sources the demo can load (scripts/run_demo.py).

MyGov GODL consultation (real data, LOCAL ONLY)
-----------------------------------------------
Public comments on the 2016 MyGov consultation "Government Open Data Use
License - India", read from the local Indian source root
(<root>/processed/mygov_comments_clean.csv, never from git). MyGov gave
"no objection" to non-commercial academic research under seven conditions
(docs/annotation/MYGOV_PERMISSION_CLEARANCE.md). This loader keeps to them:

- The clean file has no usernames, and only comment_id + text are loaded.
- Emails, phone numbers, URLs and ID-like numbers are replaced with tokens by
  the project's redaction (ml/indian_stance/materialize_text.redact).
- Comments flagged for a named sign-off / "on behalf of" or an @mention are
  left out: names in running text cannot be removed automatically (the same
  14 items the annotation workflow holds for MANUAL_REVIEW).
- The policy record carries the MyGov/NIC attribution and the non-endorsement
  disclaimer (conditions 3 and 4), and says the data must stay local:
  aggregate-only publication, no sharing of text, screenshots or the database
  (conditions 2 and 5).
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from pathlib import Path

MYGOV_SOURCE_DATASET = "mygov_godl_india_2016"
MYGOV_TITLE = "Government Open Data Use License – India (MyGov consultation, 2016)"
MYGOV_DESCRIPTION = (
    "Public comments from the MyGov consultation on the draft Government Open Data Use License – India (2016). "
    "Source: MyGov / National Informatics Centre (NIC). Used for non-commercial academic research with MyGov's "
    "permission; MyGov/NIC do not endorse these findings. LOCAL USE ONLY: publish aggregates only, and do not share "
    "comment text, screenshots or this database. Contact details are redacted automatically and comments with named "
    "sign-offs are left out, but names in running text may remain."
)
EXCLUDE_FLAGS = ("signoff_or_on_behalf_of", "at_mention")


class SourceNotFound(RuntimeError):
    pass


@dataclass
class PolicySource:
    title: str
    rows: list[dict]
    description: str | None = None
    jurisdiction: str | None = None
    source_url: str | None = None
    source_label: str = ""
    stats: dict = field(default_factory=dict)


def _truthy(v) -> bool:
    return str(v).strip().lower() in {"true", "1", "yes"}


def default_indian_source_root() -> Path:
    from ml.indian_stance.common import DEFAULT_SOURCE_ROOT, SOURCE_ROOT_ENV

    return Path(os.environ.get(SOURCE_ROOT_ENV) or DEFAULT_SOURCE_ROOT)


def load_csv_source(path: Path, title: str, description: str | None = None, jurisdiction: str | None = None) -> PolicySource:
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    return PolicySource(title=title, rows=rows, description=description, jurisdiction=jurisdiction,
                        source_label=Path(path).name)


def load_mygov_source(source_root: Path | None = None) -> PolicySource:
    from ml.indian_stance.materialize_text import redact

    root = Path(source_root) if source_root else default_indian_source_root()
    clean, flags = root / "processed" / "mygov_comments_clean.csv", root / "processed" / "mygov_pii_review_flags.csv"
    for p in (clean, flags):
        if not p.is_file():
            raise SourceNotFound(
                f"{p} not found. Pass --mygov-root <Indian source root> or set POLICYLENS_INDIAN_SOURCE_ROOT "
                "(the folder that contains processed/mygov_comments_clean.csv)."
            )
    with flags.open(newline="", encoding="utf-8-sig") as f:
        excluded = {r["comment_id"] for r in csv.DictReader(f) if any(_truthy(r.get(k)) for k in EXCLUDE_FLAGS)}

    rows, redacted, skipped_blank, archive_url = [], 0, 0, None
    script_counts: dict[str, int] = {}
    with clean.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            archive_url = archive_url or r.get("consultation_archive_url")
            if r["comment_id"] in excluded:
                continue
            text, hits = redact(r.get("comment_text") or "")
            if not text.strip():
                skipped_blank += 1
                continue
            redacted += bool(hits)
            script = (r.get("script_detected") or "unknown").strip().lower()
            script_counts[script] = script_counts.get(script, 0) + 1
            rows.append({
                "original_text": text,
                "source_dataset": MYGOV_SOURCE_DATASET,
                "source_record_id": r["comment_id"],
                # The file has no language field; record the detected script rather than guess a language.
                "language": f"script:{script}"[:20],
            })
    return PolicySource(
        title=MYGOV_TITLE, rows=rows, description=MYGOV_DESCRIPTION, jurisdiction="India", source_url=archive_url,
        source_label=f"{MYGOV_SOURCE_DATASET}:{clean.name}",
        stats={"loaded": len(rows), "excluded_signoff_or_mention": len(excluded), "redacted": redacted,
               "skipped_blank": skipped_blank, "scripts": script_counts},
    )
