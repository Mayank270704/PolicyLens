# Indian annotation batches — instructions (PROPOSED — NOT ADOPTED)

## Current state: annotation cannot start yet

Both batches are **metadata-only**: no comment or tweet text has been copied.

**MyGov:** the **rights permission has been received** (2026-11-14). It is conditional; see [MYGOV_PERMISSION_CLEARANCE.md](MYGOV_PERMISSION_CLEARANCE.md) and [CLEARANCE_RECORD.json](CLEARANCE_RECORD.json). **The tweets remain blocked:** they have no permission evidence.

Before MyGov annotation can start:

1. **Ethics:** an institutional `ethics_approval` or `ethics_exemption` is recorded from a real written decision ([ETHICS_REVIEW_PACKAGE.md](ETHICS_REVIEW_PACKAGE.md)).
2. **Email metadata:** the MyGov email's actual date is entered in `CLEARANCE_RECORD.json`. The gate refuses `NOT_SUPPLIED`.
3. **Identifier review (MyGov condition 1):** a named data steward reviews **every item that will be materialised**, not only those marked `MANUAL_REVIEW`, and supplies `--steward-redactions` covering each one. The gate refuses partial coverage of the selected items.
   - For the pilot (`--subset pilot_50`) that means the **49 pilot items**.
   - The 492 main items need review only before they are materialised.

   **Steward review workflow** (`ml/indian_stance/steward_review.py`). Files stay local, outside the repo and outside OneDrive, in `%LOCALAPPDATA%\PolicyLens\steward_review\`.
   1. `prepare --subset pilot_50`: write the workbench. All items start PENDING with blank text.
   2. `review --workbench <dir> --steward "<name>"`: show each comment and its regex suggestion, edit in Notepad, and approve only by typing `APPROVE`. Use `hold` for an item that can't be de-identified.
   3. `status --workbench <dir>`: show counts only, never text.
   4. `export --workbench <dir>`: refuses until every item is approved and unchanged since approval. Writes `steward_redactions.csv`.

   Never paste workbench text into chat or AI tools, email, or cloud folders.

   **Steward CSV format:** columns `item_id,redacted_text` only. Replace names with `[NAME]`. The gate refuses label columns, unknown or repeated IDs, and named sign-offs such as "Regards, Ravi".
4. **Codebook:** decisions D1–D6 (MyGov) or D5 (tweets) are taken.

Do not ask MyGov for the same permission again. Only a scope change needs new written approval.

## Batches (gitignored)

| Batch | Files | Items |
|---|---|---|
| MyGov | `data/annotations/indian/mygov_batch_v2/` with `mygov_batch_v2_annotator_{A,B}.csv`, `..._items.csv`, `manifest.json` | 541: pilot 49, then main 492 |
| Tweets | `data/annotations/indian/tweets_batch_v2/` with `tweets_batch_v2_annotator_{A,B}.csv`, `..._items.csv`, `manifest.json` | 1,500: pilot 200, main 1,000, locked test 300 |

Rows are already in annotation order (`annotation_order`). Do not re-sort.

## Steps once cleared

1. **Add redacted text** to an annotator's sheet:
   ```
   python -m ml.indian_stance.materialize_text --sheet <annotator sheet> \
       --out-dir data/annotations/indian/<new_folder> [--steward-redactions <reviewed.csv>]
   ```
   MyGov text needs steward-reviewed text for every selected item, and the command writes only to gitignored folders.

   **MyGov pilot (49 items).** Run once per annotator, each into its **own new** folder; a folder is never reused.
   ```
   python -m ml.indian_stance.materialize_text --sheet data/annotations/indian/mygov_batch_v2/mygov_batch_v2_annotator_A.csv \
       --subset pilot_50 --steward-redactions <pilot_reviewed.csv> --out-dir data/annotations/indian/mygov_pilot_50_A_v1
   ```
   Repeat with `..._annotator_B.csv` and `--out-dir data/annotations/indian/mygov_pilot_50_B_v1`. Give each annotator only their own file.

   The command only prepares sheets; it does not start annotation.
2. **Annotate** using the post-pilot revision once it is adopted (D6): [STANCE_CODEBOOK_v2.md](STANCE_CODEBOOK_v2.md), [STANCE_DECISION_TREE_v2.md](STANCE_DECISION_TREE_v2.md) and [ANNOTATOR_QUICK_REFERENCE_v2.md](ANNOTATOR_QUICK_REFERENCE_v2.md). It replaces the 14 Nov codebook and [ANNOTATOR_DECISION_GUIDE.md](ANNOTATOR_DECISION_GUIDE.md). Fill only the label columns, with a rationale for every item. Never edit item or provenance columns.
3. **Validate** before handing in, and fix every error it reports:
   ```
   python -m ml.indian_stance.validate_annotations <sheet.csv>
   ```
4. **Compute agreement on the pilot**, revise the codebook (log it in `ANNOTATION_CHANGELOG.md`), then continue.
5. **Adjudicate** disagreements. Export **only** adjudicated or agreed labels, in the training format described in `docs/experiments/INDIAN_MODEL_TRAINING_PLAN.md`, with `label_source = human_adjudicated`.

Never share sheets with text outside the annotation team.
