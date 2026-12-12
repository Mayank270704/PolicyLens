"""Local steward review of MyGov pilot text: selection, no automatic approval, storage safeguards, export format,
and hand-off to the materialiser. Synthetic fixtures only (shared with test_indian_data_prep)."""
import json

import pandas as pd
import pytest

from ml.indian_stance import materialize_text
from ml.indian_stance import steward_review as SR
from test_indian_data_prep import _mygov_batch, source_root  # noqa: F401  (fixture re-export)


@pytest.fixture
def wb(source_root, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(SR, "synced_roots", lambda: [])
    out = _mygov_batch(source_root, tmp_path)
    sheet = out / "mygov_batch_v2_annotator_A.csv"
    d = tmp_path / "local" / "review_v1"
    res = SR.prepare(sheet, d, source_root, "pilot_50")
    full = pd.read_csv(sheet, dtype=str, keep_default_na=False)
    return {"dir": d, "res": res, "sheet": sheet, "batch": out, "source_root": source_root, "full": full,
            "pilot": full[full.legacy_annotation_batch == "pilot_50"].item_id.tolist()}


def _approve_all(wb, text="Synthetic redacted text, contact [EMAIL]."):
    for i in wb["pilot"]:
        SR.approve(wb["dir"], i, text, "Test Steward")


def test_prepare_selects_only_pilot_items_and_approves_nothing(wb):
    df = SR.read_workbench(wb["dir"])
    assert df.item_id.tolist() == wb["pilot"] and wb["res"]["items"] == len(wb["pilot"])
    assert set(df.status) == {"PENDING"} and not df.redacted_text.str.strip().any()
    assert not df.reviewed_by.str.strip().any() and not df.approved_text_sha256.str.strip().any()
    assert "someone@example.org" in df.original_text.iloc[0]               # steward sees the original...
    assert "[EMAIL]" in df.suggested_redaction.iloc[0]                    # ...and a suggestion, not an approval
    assert "harmful" not in " ".join(df.original_text) and "Ravi" not in " ".join(df.original_text)  # main excluded
    man = json.loads((wb["dir"] / "prepare_manifest.json").read_text(encoding="utf-8"))
    assert man["contains_comment_text"] and man["do_not_share"] and man["item_ids"] == wb["pilot"]
    assert "someone@example.org" not in json.dumps(man)                    # manifest holds no text
    assert sorted(p.name for p in wb["dir"].iterdir()) == ["prepare_manifest.json", "review_workbench.csv"]


def test_prepare_leaves_sources_untouched_and_never_overwrites(wb):
    before = {p.name: p.read_bytes() for p in wb["batch"].iterdir()}
    clean = wb["source_root"] / "processed" / "mygov_comments_clean.csv"
    clean_bytes = clean.read_bytes()
    with pytest.raises(FileExistsError):
        SR.prepare(wb["sheet"], wb["dir"], wb["source_root"], "pilot_50")
    assert {p.name: p.read_bytes() for p in wb["batch"].iterdir()} == before and clean.read_bytes() == clean_bytes


def test_storage_refuses_synced_folders_and_unignored_repo_paths(source_root, tmp_path, monkeypatch):  # noqa: F811
    out = _mygov_batch(source_root, tmp_path)
    sheet = out / "mygov_batch_v2_annotator_A.csv"
    synced = tmp_path / "OneDrive"
    monkeypatch.setattr(SR, "synced_roots", lambda: [synced.resolve()])
    with pytest.raises(SR.ReviewError, match="cloud-synced"):
        SR.prepare(sheet, synced / "Desktop" / "review", source_root, "pilot_50")
    assert not (synced / "Desktop" / "review").exists()
    SR.prepare(sheet, synced / "approved", source_root, "pilot_50", allow_synced=True)   # explicit override only
    monkeypatch.setattr(SR, "synced_roots", lambda: [])
    with pytest.raises(SR.ReviewError, match="not gitignored"):
        SR.check_storage(SR.REPO_ROOT / "docs" / "steward_review_probe")
    SR.check_storage(SR.REPO_ROOT / "data" / "annotations" / "indian" / "steward_probe")  # gitignored: allowed
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    assert SR.default_out_dir("pilot_50") == tmp_path / "AppData" / "Local" / "PolicyLens" / "steward_review" / \
        "mygov_pilot_50_review_v1"


def test_unknown_subset_refused(source_root, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(SR, "synced_roots", lambda: [])
    out = _mygov_batch(source_root, tmp_path)
    with pytest.raises(SR.ReviewError, match="not found"):
        SR.prepare(out / "mygov_batch_v2_annotator_A.csv", tmp_path / "r", source_root, "pilot_999")


def test_export_refused_until_every_item_human_approved(wb):
    with pytest.raises(SR.ReviewError, match="not APPROVED"):
        SR.export(wb["dir"])
    assert not (wb["dir"] / SR.EXPORT).exists()


@pytest.mark.parametrize("text,steward,match", [
    ("Fine text", "", "steward"),
    ("   ", "Test Steward", "empty"),
    ("Mail me at a@b.org", "Test Steward", "email"),
    ("Call 9876543210", "Test Steward", "phone_like"),
    ("see www.example.org", "Test Steward", "url"),
    ("Good idea. Regards, Ravi", "Test Steward", "named_signoff"),
])
def test_approval_requires_steward_and_identifier_free_text(wb, text, steward, match):
    with pytest.raises(SR.ReviewError, match=match):
        SR.approve(wb["dir"], wb["pilot"][0], text, steward)
    assert SR.read_workbench(wb["dir"]).status.iloc[0] == "PENDING"


def test_text_edited_after_approval_blocks_export(wb):
    _approve_all(wb)
    df = SR.read_workbench(wb["dir"])
    df.loc[0, "redacted_text"] = "Edited later in a spreadsheet, Ravi Kumar"
    SR.write_workbench(wb["dir"], df)
    with pytest.raises(SR.ReviewError, match="changed after approval"):
        SR.export(wb["dir"])


def test_tampered_workbench_rows_block_export(wb):
    _approve_all(wb)
    df = SR.read_workbench(wb["dir"])
    SR.write_workbench(wb["dir"], pd.concat([df, df.assign(item_id="MYG2-9999")]))
    with pytest.raises(SR.ReviewError, match="differ from the prepared selection"):
        SR.export(wb["dir"])


def test_changed_workbench_columns_are_refused(wb):
    p = wb["dir"] / SR.WORKBENCH
    df = pd.read_csv(p, dtype=str, keep_default_na=False).assign(stance="Support")
    df.to_csv(p, index=False)
    with pytest.raises(SR.ReviewError, match="columns were changed"):
        SR.read_workbench(wb["dir"])


def test_held_item_blocks_export(wb):
    _approve_all(wb)
    SR.hold(wb["dir"], wb["pilot"][0], "Test Steward", "cannot de-identify")
    st = SR.status(wb["dir"])
    assert st["held_item_ids"] == [wb["pilot"][0]]
    with pytest.raises(SR.ReviewError, match="not APPROVED"):
        SR.export(wb["dir"])


def test_export_is_two_columns_write_once_and_accepted_by_materialiser(wb, tmp_path, monkeypatch):
    _approve_all(wb)
    out = SR.export(wb["dir"])
    exp = pd.read_csv(out, dtype=str, keep_default_na=False)
    assert list(exp.columns) == ["item_id", "redacted_text"] and exp.item_id.tolist() == wb["pilot"]
    assert "someone@example.org" not in out.read_text(encoding="utf-8")
    man = json.loads((wb["dir"] / "export_manifest.json").read_text(encoding="utf-8"))
    assert man["rows"] == len(wb["pilot"]) and man["reviewers"] == ["Test Steward"]
    with pytest.raises(FileExistsError):
        SR.export(wb["dir"])
    # hand-off: the materialiser accepts it for the pilot, labels stay blank
    monkeypatch.setattr(materialize_text, "is_gitignored", lambda p: True)
    s = materialize_text.materialize(wb["sheet"], tmp_path / "m", wb["source_root"], out, subset="pilot_50")
    assert s["items"] == len(wb["pilot"]) and s["annotation_started"] is False


def test_interactive_review_needs_typed_approve(wb):
    lines = []
    answers = iter(["e", "no", "q"])     # edit, decline to approve, quit
    st = SR.review(wb["dir"], "Test Steward", ask=lambda _: next(answers), out=lines.append,
                   editor=lambda text, d: "Reviewed text without identifiers.")
    assert st["status"] == {"PENDING": len(wb["pilot"])}
    answers = iter(["s", "APPROVE"] + ["n"] * len(wb["pilot"]))
    edited = []
    SR.review(wb["dir"], "Test Steward", ask=lambda _: next(answers), out=lines.append,
              editor=lambda text, d: edited.append(text) or text.replace("Contact me at", "Contact"))
    df = SR.read_workbench(wb["dir"])
    assert edited and "[EMAIL]" in edited[0]                       # 's' starts from the regex suggestion
    assert df.status.iloc[0] == "APPROVED" and df.reviewed_by.iloc[0] == "Test Steward"


def test_interactive_review_rejects_text_with_identifiers(wb):
    answers = iter(["e", "q"])
    lines = []
    SR.review(wb["dir"], "Test Steward", ask=lambda _: next(answers), out=lines.append,
              editor=lambda text, d: text)          # steward leaves the email in
    assert any("still matches identifier patterns" in l for l in lines)
    assert SR.read_workbench(wb["dir"]).status.iloc[0] == "PENDING"


def test_review_requires_steward_name(wb):
    with pytest.raises(SR.ReviewError, match="--steward"):
        SR.review(wb["dir"], " ", ask=lambda _: "q", out=lambda _: None)


def test_status_cli_prints_no_text(wb, capsys):
    assert SR.main(["status", "--workbench", str(wb["dir"])]) == 0
    out = capsys.readouterr().out
    assert "someone@example.org" not in out and "support the licence" not in out and "PENDING" in out


def test_editor_buffer_is_deleted(wb, monkeypatch):
    monkeypatch.setenv("EDITOR", "python -c pass")
    assert SR.edit_in_editor("buffer text", wb["dir"]) == "buffer text"
    assert not list(wb["dir"].glob("edit_*.txt"))
