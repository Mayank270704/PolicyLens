"""The complete external-dataset audit, one command:

    python -m ml.external_datasets.audit                      # audit, write <output root>/<version>/, print totals
    python -m ml.external_datasets.audit --verify             # recompute and compare with the stored version
    python -m ml.external_datasets.audit --stats-out reports/external_dataset_audit_stats.json

Sources are opened read-only and hashed before and after. Third-party text is written only to the output folder,
which must be outside the repository; the statistics contain aggregates only and are checked for text before they
are written. An existing version folder is never overwritten."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from ml.indian_stance.common import git_commit, sha256_file, sha256_text, utc_now, write_json

from . import duplicates, hinglish, labels, leakage, quality, semeval, xstance
from .config import AuditConfig, ConfigError, load_config
from .discovery import DiscoveryError, discover
from .parsed import Parsed, ParseError
from .schema import Record
from .textnorm import text_key

PARSERS = {m.DATASET: m for m in (semeval, hinglish, xstance)}


def _claims(reported: dict, prof: dict) -> dict:
    """Counts someone reported earlier (configuration) next to what this run observed."""
    observed = {"records": prof["total_records"], "stance": prof["stance_labels_original"], "languages": prof["languages"]}
    return {k: {"reported": v, "observed": {x: observed[k].get(x, 0) for x in v} if isinstance(v, dict) else observed[k],
                "matches": ({x: observed[k].get(x, 0) for x in v} == v) if isinstance(v, dict) else observed[k] == v}
            for k, v in reported.items()}


def audit_dataset(name: str, cfg: AuditConfig) -> tuple[Parsed, dict, dict[str, Path]]:
    d, mod = cfg.raw["datasets"][name], PARSERS[name]
    files = discover(cfg.input_root / d["folder"], mod.REQUIRED, mod.OPTIONAL)
    parsed = mod.parse(files, d["annotation_provenance"], d["rights"]["summary"])
    recs = parsed.records
    block = (lambda r: (r.target_id, r.language)) if name == "xstance" else (lambda r: r.target_id)
    dup = duplicates.analyse(recs, cfg.raw["near_duplicate_jaccard"], block)
    leak = leakage.analyse(recs)
    elig = leakage.assign_eligibility(recs, d["rights"]["processing"] == "local_research")
    prof = quality.profile(recs)
    lost = prof["quality_flags"].get("negation_lost", 0)
    if lost:
        raise ParseError(f"{name}: normalisation lost a negation in {lost} record(s)")
    by_status: dict[str, dict] = {}
    for r in recs:
        status, reasons = elig[r.record_id]
        s = by_status.setdefault(status, {"records": 0, "by_stance": {}, "by_language": {}, "reasons": {}})
        s["records"] += 1
        for part, value in (("by_stance", r.original_stance_label), ("by_language", r.language or "(not stated)")):
            s[part][str(value)] = s[part].get(str(value), 0) + 1
        for x in reasons:
            s["reasons"][x] = s["reasons"].get(x, 0) + 1
    stats = {"status": "audited", "rights": d["rights"], "encodings": parsed.encodings,
             "file_alignment": parsed.alignment, "issues": {"count": len(parsed.issues), "first": parsed.issues[:20]},
             "comparison_with_reported_counts": _claims(d.get("previously_reported", {}), prof),
             "profile": prof, "duplicates": dup, "split_overlap": leak, "eligibility": by_status}
    parsed.extra_tables["eligibility"] = [{"record_id": i, "status": s, "reasons": rs} for i, (s, rs) in elig.items()]
    return parsed, stats, files


def cross_dataset(datasets: dict[str, list[Record]]) -> dict:
    """Compares hashes of normalised texts in memory. Counts only: nothing is joined or written."""
    keys = {n: {sha256_text(text_key(r.original_text)) for r in rs if r.original_text} for n, rs in datasets.items()}
    names = sorted(keys)
    return {f"{a}|{b}": {"shared_normalized_texts": len(keys[a] & keys[b])} for i, a in enumerate(names) for b in names[i + 1:]}


def _jsonl(path: Path, rows) -> None:
    with open(path, "x", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _public_row(r: Record, with_text: bool) -> dict:
    d = r.to_dict()
    if not with_text:  # inspection only: identifiers, labels and flags, no text
        d["original_text"] = d["normalized_text"] = d["target"] = None
        d["quality_flags"] = [*d["quality_flags"], "text_withheld_rights_unresolved"]
    return d


def build(cfg: AuditConfig, out: Path, only: list[str] | None = None) -> dict:
    """Writes everything except the manifest into `out` (new, empty). Deterministic: the same inputs and code give
    the same bytes."""
    stats: dict = {"schema_version": 1, "config_version": cfg.version, "label_map": {
        "stance": labels.STANCE_MAP, "sentiment": labels.SENTIMENT_MAP,
        "unmapped": {"stance": ["NONE"], "sentiment": ["NEITHER"]}}, "datasets": {}}
    data: dict[str, list[Record]] = {}
    inputs: dict[str, Path] = {}
    for name in only or PARSERS:
        try:
            parsed, st, files = audit_dataset(name, cfg)
        except (DiscoveryError, ParseError) as e:
            stats["datasets"][name] = {"status": "blocked", "reason": str(e)}
            continue
        stats["datasets"][name], data[name] = st, parsed.records
        inputs |= {f"{name}/{k}": v for k, v in files.items()}
        folder = out / name
        folder.mkdir()
        with_text = cfg.rights(name)["processing"] == "local_research"
        _jsonl(folder / "records.jsonl", (_public_row(r, with_text) for r in parsed.records))
        for table, rows in parsed.extra_tables.items():
            if with_text or table == "eligibility":
                _jsonl(folder / f"{table}.jsonl", rows)
    stats["cross_dataset_overlap"] = cross_dataset(
        {n: rs for n, rs in data.items() if cfg.rights(n)["processing"] == "local_research"})
    quality.assert_aggregate_only(stats, data)
    write_json(out / "audit_stats.json", stats)
    return {"stats": stats, "inputs": inputs}


def _hashes(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): sha256_file(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != "manifest.json"}


def _code_hash() -> dict[str, str]:
    return {p.name: sha256_text(p.read_text(encoding="utf-8")) for p in sorted(Path(__file__).parent.glob("*.py"))}


def run(cfg: AuditConfig, version: str, verify: bool = False, only: list[str] | None = None) -> dict:
    final = cfg.output_root / version
    if verify and not (final / "manifest.json").is_file():
        raise ConfigError(f"nothing to verify: version {version!r} has no manifest")
    if not verify and final.exists():
        raise FileExistsError(f"version {version!r} already exists; outputs are write-once. Use --version, or --verify.")
    work = cfg.output_root / f".{version}.partial-{os.getpid()}"
    work.mkdir(parents=True)
    try:
        before = {p: sha256_file(p) for p in _source_files(cfg)}
        res = build(cfg, work, only)
        if before != {p: sha256_file(p) for p in before}:
            raise RuntimeError("a source file changed during the audit")
        outputs = _hashes(work)
        if verify:
            stored = json.loads((final / "manifest.json").read_text(encoding="utf-8"))
            res["differences"] = sorted(k for k in outputs.keys() | stored["outputs"].keys()
                                        if outputs.get(k) != stored["outputs"].get(k))
            res["stored_files_changed"] = sorted(k for k, v in _hashes(final).items() if stored["outputs"].get(k) != v)
            return res
        write_json(work / "manifest.json", {
            "version": version, "datasets": sorted(only or PARSERS), "created_utc": utc_now(), "command": "python -m ml.external_datasets.audit",
            "python": sys.version.split()[0], "code_git_commit": git_commit(), "code_sha256": _code_hash(),
            "config": {"name": cfg.path.name, "sha256": sha256_file(cfg.path)},
            "inputs": {k: {"path": p.relative_to(cfg.input_root).as_posix(), "bytes": p.stat().st_size, "sha256": before[p]}
                       for k, p in sorted(res["inputs"].items())},
            "outputs": outputs,
            "notice": "Contains third-party text. Local non-commercial research only; do not commit, share or upload."})
        work.rename(final)
        return res
    finally:
        if work.exists():
            shutil.rmtree(work)


def _source_files(cfg: AuditConfig) -> list[Path]:
    return [p for d in cfg.raw["datasets"].values() if (cfg.input_root / d["folder"]).is_dir()
            for p in sorted((cfg.input_root / d["folder"]).rglob("*")) if p.is_file() and ".git" not in p.parts]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path)
    ap.add_argument("--input-root", help="default: POLICYLENS_EXTERNAL_DATA_ROOT, then the config")
    ap.add_argument("--output-root", help="default: POLICYLENS_EXTERNAL_OUTPUT_ROOT, then the config")
    ap.add_argument("--version", help="output folder name (default: the config version)")
    ap.add_argument("--dataset", action="append", choices=sorted(PARSERS), help="repeatable; default: all")
    ap.add_argument("--verify", action="store_true", help="recompute and compare; keeps no new files")
    ap.add_argument("--stats-out", type=Path, help="also write the aggregate statistics here (never overwrites)")
    a = ap.parse_args(argv)
    if a.dataset and not a.version:
        ap.error("--dataset audits part of the data: name it with --version")
    try:
        cfg = load_config(a.config, a.input_root, a.output_root)
        if a.stats_out and a.stats_out.exists():
            raise FileExistsError(f"{a.stats_out} already exists")
        res = run(cfg, a.version or cfg.version, a.verify, a.dataset)
    except (ConfigError, FileExistsError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    blocked = 0
    for name, st in res["stats"]["datasets"].items():
        if st["status"] == "blocked":
            blocked += 1
            print(f"{name}: BLOCKED ({st['reason']})")
            continue
        p = st["profile"]
        print(f"{name}: {p['total_records']} records, {p['invalid_records']} invalid, {st['issues']['count']} issues, "
              + ", ".join(f"{k} {v['records']}" for k, v in st["eligibility"].items()))
    if a.verify:
        bad = res["differences"] + res["stored_files_changed"]
        print("REPRODUCED: identical outputs" if not bad else f"DIFFERENT: {', '.join(sorted(set(bad)))}")
        return 1 if bad or blocked else 0
    if a.stats_out:
        write_json(a.stats_out, res["stats"])
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
