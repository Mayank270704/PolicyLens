# Stance model experiment plan

Which models to compare later, in what order, and how to score them. Nothing was trained for use, downloaded or installed, and the application's
model selection is unchanged. Timings were measured on 2026-12-20 on synthetic sentences; **no accuracy is claimed.**

**Recommendation:** first score the two existing models and simple baselines on an independently labelled evaluation set. Fine-tune MuRIL only when
every class has enough examples.

## Machine

| | |
|---|---|
| Processor | Intel i5-12450H, 8 cores, 12 threads |
| Memory | 15.7 GB, about 5 GB free during the check |
| Graphics | NVIDIA RTX 3050 Laptop, 4 GB, **not usable now**: the installed PyTorch 2.8.0 is CPU-only |
| Model cache | `M:\hf_cache` |

## Candidates

| Model | Available locally? | Load | One comment | Peak memory | Verdict |
|---|---|---:|---:|---:|---|
| Majority class | – | – | – | – | Always include |
| TF-IDF + logistic regression (in the app) | Yes | 5.5 s | 2 ms | 0.15 GB | Include. Its training texts contain no MyGov comment, so testing it on MyGov is fair |
| Zero-shot mDeBERTa (in the app) | Yes | 31 s | 1,224 ms | 2.1 GB | Include; needs no training labels |
| MuRIL | Yes | 23 s | 44 ms | 2.2 GB | First choice for fine-tuning: built for Indian languages, including Romanised text |
| Multilingual MiniLM embeddings + logistic regression | Yes | not timed | not timed | not timed | Cheap middle step |
| XLM-RoBERTa base | **No** | – | – | – | Second fine-tuning choice; needs a download you approve |
| IndicBERT | **No** | – | – | – | Only if MuRIL disappoints; needs a download, and Romanised Hindi support should be checked first |
| Cardiff and SST-2 models | Yes | – | – | – | Not suitable: they predict sentiment, not stance |

Speeds are medians on sentences of about 11 words, with some background load. Real comments are longer (median about 50 words) and slower. mDeBERTa reads
each comment once per possible label. MuRIL's figure uses an untrained output layer.

**Training time for MuRIL on this machine:** 73 s per pass over 100 short examples, at 3 GB of memory. Five folds of four passes on about 180 labels would
take roughly 35–40 minutes, and longer with real comments. This is practical on the CPU. A CUDA build of PyTorch could be faster, but 4 GB of video
memory is tight, and installing it needs your approval.

Earlier diagnostics reported to this phase (TF-IDF 25% accuracy, zero-shot 50%) came from a small synthetic set. They were not re-run and should not be
used to choose a model.

## Order

| Step | Run | Start when |
|---|---|---|
| 1 | Majority, TF-IDF and zero-shot on the 120-item evaluation set | It has two independent annotators and adjudication |
| 2 | Majority, TF-IDF and embeddings on Support vs Neutral, 5-fold grouped, as a rehearsal of the pipeline | The sprint has an annotator B and adjudication |
| 3 | Source-specific tests on X-Stance and SemEval, each with its own labels and official splits | Any time; independent of the Indian data |
| 4 | MuRIL, fine-tuned, four classes | Every class has at least 63 training items, and 30 evaluation items |
| 5 | MuRIL pre-trained on one external dataset, then fine-tuned on Indian data | Step 4 is done and rights allow it |
| 6 | XLM-RoBERTa | You approve the download, and step 4 leaves room for improvement |

## External datasets (from the [Phase 1 audit](EXTERNAL_DATASET_AUDIT.md), 75,686 records)

| Use | SemEval-2016 (4,870) | Hinglish (3,545) | X-Stance (67,271) |
|---|---|---|---|
| Extra stance training | Possible; a fifth of its labels are inferred, which PolicyLens calls Neutral | **On hold** until rights are confirmed | Possible, two classes only |
| Transfer to Indian data | Weak match: US topics, tweets | Best match in language | Good match in task: a comment and a policy question |
| Multilingual learning | No | Romanised Hindi and English | German, French, Italian; no Hindi |
| Separate experiment | Yes | On hold | Yes |
| Adapting to the domain | Little value | One Indian policy, tweets | Policy language, but Swiss |

- Keep original labels and official splits. NONE is neither Neutral nor Unclear. No dataset fills the Unclear gap.
- Use one dataset at a time; merging them needs your approval.
- SemEval is for research and may not be redistributed. X-Stance is CC BY-NC 4.0, with attribution. Being non-commercial does not by itself permit
  every use: publishing a model trained on this data, or using it in a service, needs its own check.

## Evaluation protocol

1. **Evaluation labels:** two people working independently, without AI suggestions, then adjudication. Report κ.
   Sprint labels do not qualify today.
2. **Lock the evaluation set** (record its SHA-256) before any model sees it. Score each final model once.
3. **Splits:** keep identical and near-identical texts (Jaccard ≥ 0.8) and, where known, the same author together. Use
   `splits.check_leakage`, and `stance_audit.check_cv`, which refuses folds that lack a class.
4. **Main measure:** macro-F1 over the four classes, with a 95% bootstrap interval. If a class has fewer than 30 evaluation items, say so and do
   not draw conclusions from the macro-F1.
5. **Also report:** accuracy, precision, recall and F1 per class, the confusion matrix, and the majority baseline.
6. **Comparing models:** same items, paired bootstrap of the difference. If the interval includes zero, call it no demonstrated difference.
7. **By language:** only where a person has recorded the language. Otherwise report by *script* and name it so.
8. **Calibration:** reliability curve and expected calibration error, only with at least 200 evaluation items. Until then show no confidence values.
9. **Cost:** load time, time per comment (median and 95th percentile) and peak memory, one model per process.
10. **Fixed settings:** use the pre-set MuRIL parameters; tune only inside training folds.
11. **Report everything that was run**, including poor results.

```
python -m ml.indian_stance.model_timing --model zeroshot      # or tfidf, muril
python -m ml.indian_stance.labelling_sprint throughput --n 100
```
