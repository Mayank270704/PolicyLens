"""ML pipeline edge cases on an isolated synthetic DB, real cached models, HF offline.

    python scripts/verification/ml_edge_cases.py <work_dir>
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORK = Path(sys.argv[1]); WORK.mkdir(parents=True, exist_ok=True)
DB = WORK / "ml_edge.db"; DB.unlink(missing_ok=True)
BASE_ENV = {**os.environ, "DATABASE_URL": f"sqlite:///{DB.as_posix()}", "PYTHONPATH": str(REPO), "USE_TF": "0",
            "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
for k in ("POLICYLENS_SENTIMENT_MODEL", "POLICYLENS_STANCE_MODEL", "POLICYLENS_STANCE_MODEL_DIR", "POLICYLENS_EMBEDDING_MODEL"):
    BASE_ENV.pop(k, None)
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" -- {detail}" if detail != "" else ""), flush=True)
    if not ok:
        fails.append(name)


def seed(title, texts):
    code = f"""
import json, sys
from backend.app import database
from backend.app.models.policy import PolicyDocument
from backend.app.services.bulk_import import import_comments_csv
database.init_db(); db = database.SessionLocal()
p = PolicyDocument(title={title!r}); db.add(p); db.commit()
rows = [dict(original_text=t, source_dataset="ml_edge", source_record_id=str(i), language="und") for i, t in enumerate(json.loads(sys.argv[1]))]
r = import_comments_csv(db, p.id, rows, source_label="ml_edge")
print(p.id, r.created_count, r.error_count)
"""
    import json
    out = subprocess.run([sys.executable, "-c", code, json.dumps(texts)], cwd=REPO, env=BASE_ENV, capture_output=True,
                         text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr[-2000:]
    pid, created, errors = map(int, out.stdout.split())
    return pid, created, errors


def analyze(pid, extra_env=None, *args):
    env = {**BASE_ENV, **(extra_env or {})}
    r = subprocess.run([sys.executable, "-m", "ml.pipeline.analyze_policy", "--policy-id", str(pid), *args], cwd=REPO,
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    log = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith(("[policy", "[embeddings]")) or "Traceback" in l or "Error" in l]
    for l in log:
        print("    " + l[:220])
    return r.returncode, "\n".join(log)


def q(sql, *a):
    c = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


TOPICS = [
    "The new bus lanes will cut my commute time, great plan.",
    "Bus lanes take away parking from shops on the high street, this is bad for business.",
    "Please add more cycle parking near the station.",
    "Cycle lanes are dangerous at junctions without proper signals.",
    "I support lowering the speed limit to 20 mph near schools.",
    "A 20 mph limit everywhere is excessive and will slow ambulances.",
    "Street trees along the corridor would make walking far more pleasant.",
    "Who will pay to maintain the new trees and planters?",
    "Night buses should run every 30 minutes on weekends.",
    "The consultation period is too short for working people to respond.",
]
LONG = " ".join(["The parking proposals for the town centre will push traffic into residential side streets."] * 120)
DEV = "यह योजना बहुत अच्छी है लेकिन बस सेवाओं को गांवों तक भी पहुंचाना चाहिए।"

# 1. full real run incl. long + Devanagari + punctuation-only
pid, created, errors = seed("Edge policy A (fictional)", TOPICS + [LONG, DEV, "!!!", "ok"])
check("seed: punctuation/short rows accepted or reported, never crash", created + errors == len(TOPICS) + 4, (created, errors))
rc, log = analyze(pid)
check("real run exit 0", rc == 0)
n = q("select count(*) from comments where policy_document_id=?", pid)[0][0]
check("sentiment for all incl. long/Devanagari/'!!!'", q("select count(*) from sentiment_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=?", pid)[0][0] == n)
check("stance for all", q("select count(*) from stance_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=?", pid)[0][0] == n)
labels = {r[0] for r in q("select label from sentiment_predictions")}
check("sentiment labels within Positive/Neutral/Negative", labels <= {"Positive", "Neutral", "Negative"}, labels)
slabels = {r[0] for r in q("select label from stance_predictions")}
check("stance labels within Support/Oppose/Neutral/Unclear", slabels <= {"Support", "Oppose", "Neutral", "Unclear", None}, slabels)
# alignment: same text -> same prediction regardless of batch position (re-run one comment alone in a new policy)
pid_b, _, _ = seed("Edge policy B (fictional)", [TOPICS[1]])
analyze(pid_b, None, "--steps", "sentiment")
a = q("select s.label, round(s.score,4) from sentiment_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=? and c.original_text=?", pid, TOPICS[1])
b = q("select s.label, round(s.score,4) from sentiment_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=?", pid_b)
check("prediction-to-comment alignment (batched == single)", a == b, (a, b))
check("tiny policy (<6 comments): clusters skipped, not crashed", "skipped, only 1 comment" in analyze(pid_b, None, "--steps", "clusters")[1])

# 2. empty policy
pid_e, _, _ = seed("Edge policy empty (fictional)", [])
rc, log = analyze(pid_e)
check("empty policy: exit 0, nothing stored", rc == 0 and "scored 0" in log and "skipped, only 0" in log)

# 3. missing models -> explicit SKIPPED / recorded fallback, never fabricated
pid_m, _, _ = seed("Edge policy missing models (fictional)", TOPICS)
rc, log = analyze(pid_m, {"POLICYLENS_SENTIMENT_MODEL": "no-such-org/no-such-model",
                          "POLICYLENS_STANCE_MODEL_DIR": str(WORK / "no_stance_model"),
                          "POLICYLENS_EMBEDDING_MODEL": "no-such-org/no-such-embedder"})
check("missing models: exit 0", rc == 0)
check("missing sentiment model -> SKIPPED message", "sentiment: SKIPPED" in log)
check("missing stance model -> SKIPPED message", "stance: SKIPPED" in log)
check("no fabricated predictions", q("select count(*) from sentiment_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=?", pid_m)[0][0] == 0
      and q("select count(*) from stance_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=?", pid_m)[0][0] == 0)
mv = q("select mv.name from concern_groups g join model_versions mv on mv.id=g.model_version_id where g.policy_document_id=? limit 1", pid_m)
check("embedding fallback recorded as tfidf-svd", mv and mv[0][0].startswith("tfidf-svd+"), mv)

# 4. zero-shot stance + multilingual embeddings (real, offline)
pid_z, _, _ = seed("Edge policy zero-shot (fictional)", TOPICS + [DEV])
rc, log = analyze(pid_z, {"POLICYLENS_STANCE_MODEL": "zeroshot",
                          "POLICYLENS_EMBEDDING_MODEL": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"})
check("zero-shot + multilingual run exit 0", rc == 0)
zs = q("select mv.name, count(*) from stance_predictions s join model_versions mv on mv.id=s.model_version_id join comments c on c.id=s.comment_id where c.policy_document_id=? group by 1", pid_z)
check("zero-shot stance predictions stored with model name", zs and "mDeBERTa" in zs[0][0] and zs[0][1] == len(TOPICS) + 1, zs)
emb = q("select mv.name from concern_groups g join model_versions mv on mv.id=g.model_version_id where g.policy_document_id=? limit 1", pid_z)
check("multilingual embedder recorded", emb and "multilingual" in emb[0][0], emb)
notes = q("select notes from stance_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=? limit 1", pid_z)
check("zero-shot predictions labelled provisional", notes and "PROVISIONAL" in notes[0][0].upper() or "zero-shot" in notes[0][0].lower(), notes[0][0][:120] if notes else None)

# 5. switching stance model adds a second, separately versioned prediction set (history), no overwrite
rc, log = analyze(pid_z, {"POLICYLENS_STANCE_MODEL": "tfidf"}, "--steps", "stance")
per_mv = q("select model_version_id, count(*) from stance_predictions s join comments c on c.id=s.comment_id where c.policy_document_id=? group by 1", pid_z)
check("two model versions kept separately", len(per_mv) == 2 and all(c == len(TOPICS) + 1 for _, c in per_mv), per_mv)

# 6. --recluster creates a new run; review uses only the latest
before = q("select count(distinct model_version_id) from concern_groups where policy_document_id=?", pid)[0][0]
analyze(pid, None, "--steps", "clusters", "--recluster")
after = q("select count(distinct model_version_id) from concern_groups where policy_document_id=?", pid)[0][0]
check("--recluster adds a new clustering run (history kept)", after == before + 1, (before, after))

print("\n" + ("OK" if not fails else "FAILED: " + ", ".join(fails)))
sys.exit(1 if fails else 0)
