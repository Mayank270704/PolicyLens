"""What this installation can run: model availability (checked in the local cache only; no network, no
model loading), database location and auth mode. Staff only."""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.database import get_db
from backend.app.models.policy import PolicyDocument
from backend.app.services.analysis_jobs import downloads_allowed
from backend.app.services.authz import auth_mode, require_reviewer

router = APIRouter(tags=["system"], dependencies=[Depends(require_reviewer)])


def _hf_cached(repo_id: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache

        path = try_to_load_from_cache(repo_id, "config.json")
        return isinstance(path, str) and os.path.isfile(path)
    except Exception:  # noqa: BLE001 -- unavailable means "not usable here"
        return False


def model_inventory() -> list[dict]:
    from ml.pipeline.embeddings import MINILM
    from ml.pipeline.sentiment import DEFAULT_SENTIMENT_MODEL
    from ml.pipeline.stance import DEFAULT_STANCE_MODEL, DEFAULT_STANCE_MODEL_DIR, DEFAULT_ZEROSHOT_MODEL

    sentiment = os.environ.get("POLICYLENS_SENTIMENT_MODEL", DEFAULT_SENTIMENT_MODEL)
    embedding = os.environ.get("POLICYLENS_EMBEDDING_MODEL") or MINILM
    stance_kind = (os.environ.get("POLICYLENS_STANCE_MODEL") or DEFAULT_STANCE_MODEL).lower()
    stance_dir = os.environ.get("POLICYLENS_STANCE_MODEL_DIR", str(DEFAULT_STANCE_MODEL_DIR))
    zs_name = os.environ.get("POLICYLENS_ZEROSHOT_MODEL") or DEFAULT_ZEROSHOT_MODEL
    if stance_kind == "ollama":
        from ml.pipeline.ollama_stance import ollama_status

        st = ollama_status()
        stance = {"component": "Stance (EXPERIMENTAL)", "model": f"ollama:{st['model']} ({st['url']})",
                  "available": st["available"],
                  "kind": "local LLM, V2 prompt; development-tested only. " + st["message"]}
    elif stance_kind == "zeroshot":
        stance = {"component": "Stance (provisional)", "model": zs_name, "available": _hf_cached(zs_name),
                  "kind": "zero-shot NLI, no stance training data"}
    else:
        stance = {"component": "Stance (provisional)", "model": f"TF-IDF + logistic regression ({os.path.basename(stance_dir)})",
                  "available": os.path.isdir(stance_dir), "kind": "trained on single-annotator, non-adjudicated labels"}
    emb_ok = _hf_cached(embedding)
    return [
        {"component": "Sentiment (tone)", "model": sentiment, "available": _hf_cached(sentiment),
         "kind": "pretrained (English tweets)", "if_unavailable": "step skipped; no sentiment shown"},
        {**stance, "if_unavailable": "step skipped; no stance shown"},
        {"component": "Embeddings for concern groups", "model": embedding, "available": emb_ok,
         "kind": "pretrained sentence embeddings",
         "if_unavailable": "documented fallback: TF-IDF + SVD vectors (word overlap), recorded on the clustering run"},
        {"component": "Clustering", "model": "HDBSCAN, K-Means fallback (scikit-learn)", "available": True,
         "kind": "unsupervised", "if_unavailable": ""},
        {"component": "Summaries", "model": "extractive (representative comments quoted verbatim)", "available": True,
         "kind": "no generative model", "if_unavailable": ""},
    ]


@router.get("/system/info")
def system_info(db: Session = Depends(get_db)):
    url = get_settings().database_url
    return {
        "auth_mode": auth_mode(),
        "database": url.split("/")[-1] if url.startswith("sqlite") else url.split("@")[-1],
        "consultations": db.execute(select(func.count(PolicyDocument.id))).scalar_one(),
        "model_downloads_allowed": downloads_allowed(),
        "hf_offline": os.environ.get("HF_HUB_OFFLINE") == "1",
        "models": model_inventory(),
    }
