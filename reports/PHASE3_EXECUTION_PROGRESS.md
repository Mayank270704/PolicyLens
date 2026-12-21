# Phase 3 execution progress

This is a resumable checkpoint, updated after each experiment. All numbers are measured unless they are marked as estimates. These are research experiments on external and Canadian data, not PolicyLens accuracy on MyGov comments.

## Environment

- Python 3.13.7, scikit-learn 1.9.0 and torch 2.8.0+cpu. CUDA is not used.
- Models come from the `M:\hf_cache` cache with no downloads. The embedding cache is `M:\cache\policylens_phase3\emb` and holds vectors only.
- Run outputs go to `M:\dataset\phase3_runs\<task>_vN\`. They are write-once and outside Git, holding ids and labels but no text.
- Code is in `ml/experiments/phase3/`: data, leakage, metrics, models, run, transformer, collect. Tests are in `tests/unit/test_phase3_experiments.py`.

## Completed (artifacts in `M:\dataset\phase3_runs\` unless noted)

| Run | Content | Headline (dev) | Wall time / peak memory |
|---|---|---|---|
| `M:\dataset\phase3a_vast_01` | Phase3A VAST (unchanged script) | pair 54.9% / mF1 0.368; reload OK | 48 s / 0.55 GB |
| `canada_smoke_01` | smoke test (classical and CV5) | superseded by canada_v1 | — |
| `canada_v1` | baselines, classical, embeddings, zero-shot app/v2, CV5 | emb pair CV5 mF1 0.493; target only 0.473 | ~10 min / 3.16 GB |
| `vast_v1` | baselines, classical, embeddings, zero-shot (600 sample) | emb pair mF1 0.403; TF-IDF pair acc 0.570 | 16 min / 3.37 GB |
| `vast_synth_v1` | **INVALID**: synthetic rows used `new_topic` | superseded by vast_synth_v2 | — |
| `semeval_v1` | baselines, classical, embeddings, aux sentiment, zero-shot, leave-one-target-out | emb pair mF1 0.631; unseen target ≈ 0.35 | 8.5 min / 2.53 GB |
| `sentiment_v1` | baselines, classical, embeddings | emb pair mF1 0.646 | 1.3 min / 0.87 GB |
| `xstance_v1` | baselines, classical, embeddings, zero-shot (400 sample) | TF-IDF pair SVM 0.742 | 79 min (emb_text encoding 61 min) / 2.63 GB |
| `canada_muril_v1` | MuRIL pair fine-tune, 3 epochs (bounded pilot) | all Support: acc 0.368, mF1 0.135. Reload OK | 9.6 min / 4.39 GB |
| `vast_v2` | primary rerun with the corrected synthetic-dev side metric | identical dev metrics to vast_v1 | 10.5 min |
| `vast_synth_v2` | +2,305 synthetic neutrals in training (corrected) | real-dev mF1 change ≤ 0.01; synthetic-dev acc up to 0.885 | 11.7 min |
| `canada_zs_v2` | zero-shot review-flag rerun | app 21.1%, v2 55.3% flagged | 2.4 min |
| `vast_zs_v2` | zero-shot review-flag rerun (600) | app 4.0%, v2 6.5% flagged; predictions identical | 26 min |
| `reports/PHASE3_METRICS.json` | collect over all runs (aggregates, validity flags, no ids) | written | — |

## Defects found and fixed during the run

1. **Zero-shot review-flag rate.** The single-item latency calls overwrote it, so `canada_v1` and `vast_v1` recorded wrong flag rates. Fixed in `run.py`, with a regression test, and rerun as `canada_zs_v2` and `vast_zs_v2`. SemEval and X-Stance started after the fix and are correct. X-Stance is trivially 0, because two hypotheses always give a top probability of at least 0.5.
2. **VAST type-4 target.** A synthetic neutral pair's borrowed topic is in `topic_str`, while `new_topic` is the post's own topic. In this CSV, 2,275 of 2,276 synthetic keys duplicate a real (post, new_topic) pair. Fixed in `data.py`, with a test. The primary VAST split excludes type 4 and is unaffected. The `dev_synthetic_neutral` side metric in `vast_v1` and the whole `vast_synth_v1` run are invalid and rerun as `vast_v2` and `vast_synth_v2`.
3. **Embedding speed.** Batches were alphabetically ordered, so each padded to its longest text. The encoder now sorts by length; the cache content is unchanged.

## Active

None.

## Exact commands (run one at a time; `--resume` continues a run folder)

```powershell
Set-Location "M:\PolicyLens"
$env:PYTHONDONTWRITEBYTECODE = "1"
python -B -m ml.experiments.phase3.run --task canada --experiments baselines classical embeddings zeroshot --cv 5 --out M:\dataset\phase3_runs\canada_v1
python -B -m ml.experiments.phase3.run --task vast --experiments baselines classical embeddings zeroshot --zs-sample 600 --out M:\dataset\phase3_runs\vast_v1
python -B -m ml.experiments.phase3.run --task semeval --experiments baselines classical embeddings aux zeroshot --loto --out M:\dataset\phase3_runs\semeval_v1
python -B -m ml.experiments.phase3.run --task sentiment --experiments baselines classical embeddings --out M:\dataset\phase3_runs\sentiment_v1
python -B -m ml.experiments.phase3.run --task xstance --noncommercial --experiments baselines classical embeddings zeroshot --zs-sample 400 --out M:\dataset\phase3_runs\xstance_v1
python -B -m ml.experiments.phase3.transformer --task canada --epochs 3 --out M:\dataset\phase3_runs\canada_muril_v1
# corrections
python -B -m ml.experiments.phase3.run --task vast --experiments baselines classical embeddings --out M:\dataset\phase3_runs\vast_v2
python -B -m ml.experiments.phase3.run --task vast --synthetic-train --experiments baselines classical embeddings --out M:\dataset\phase3_runs\vast_synth_v2
python -B -m ml.experiments.phase3.run --task canada --experiments zeroshot --out M:\dataset\phase3_runs\canada_zs_v2
python -B -m ml.experiments.phase3.run --task vast --experiments zeroshot --zs-sample 600 --out M:\dataset\phase3_runs\vast_zs_v2
# aggregate (write-once)
python -B -m ml.experiments.phase3.collect --runs M:\dataset\phase3_runs --out reports\PHASE3_METRICS.json
```

## Failed

None. Two runs are marked invalid and superseded (see defects above).

## Remaining

- Nothing in Phase 3 scope is left to run. The next step is in section 8 of `PHASE3_MODEL_COMPARISON.md`.
- `collect` is write-once. To regenerate it, write to a new name, for example `reports\PHASE3_METRICS_v2.json`.
