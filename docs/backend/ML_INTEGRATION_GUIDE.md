# ML Integration Guide

`backend/app/ml_interfaces/` defines five abstract contracts so the API,
database, and tests can all be built and exercised **today**, before any
real model exists, and so a trained component can be wired in **later**
without redesigning anything around it.

## The five interfaces

| Interface | File | Real implementation exists today? |
|---|---|---|
| `StanceClassifier` | `stance_classifier.py` | No — `NotYetTrainedStanceClassifier` raises `MLComponentNotImplemented`. See `docs/experiments/STANCE_CLASSIFICATION_EXPERIMENT_PLAN.md`. |
| `EmbeddingProvider` | `embedding_provider.py` | No — `NotYetConfiguredEmbeddingProvider` raises. Loading any real model (e.g. `all-MiniLM-L6-v2`) must be explicit, never implicit, since it can trigger a one-time download. |
| `ConcernGrouper` | `concern_grouping.py` | No — `NotYetConfiguredConcernGrouper` raises. See `docs/experiments/SEMANTIC_GROUPING_EXPERIMENT_PLAN.md`. Signature deliberately takes embeddings only, never a stance label — the independence principle enforced at the interface level. |
| `RepresentativeSelector` | `representative_selector.py` | **Yes** — `CentroidSimilarityRepresentativeSelector` is a real, working implementation (cosine similarity to the group centroid). It needs no trained model and fabricates nothing, just arithmetic over embeddings the caller supplies. |
| `Summarizer` | `summarizer.py` | **Yes, for extractive** — `ExtractiveSummarizer` assembles representative comments verbatim (100% evidence coverage by construction). `NotYetConfiguredAbstractiveSummarizer` raises — abstractive summarization is explicitly out of scope until a faithfulness-evaluation methodology is separately scoped (`research/research_gaps/RESEARCH_GAP_ANALYSIS.md` gap 4). |

## Concrete implementations used by the reviewer demo (`ml/pipeline/`)

The placeholders above stay the backend defaults. `ml/pipeline/analyze_policy.py` wires concrete components in
explicitly and writes their output to the database with a `ModelVersion` row each:

| Interface / output | Implementation | Notes |
|---|---|---|
| `StanceClassifier` | `ml/pipeline/stance.py::TfidfLogRegProvisionalStanceClassifier` | Loads `models/stance/tfidf_logreg_v1` (SHA-256 verified; local only, git-ignored). Writes `source="model"` rows with a PROVISIONAL note and no confidence. The API flags every model stance as `provisional`. |
| `StanceClassifier` (option) | `ml/pipeline/stance.py::ZeroShotNliStanceClassifier` | `--stance-model zeroshot`: multilingual NLI (`MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7`), three fixed hypotheses about the policy, Unclear below p = 0.5; class probabilities go in the note. Default only for `run_demo.py --mygov`: higher kappa than tf-idf against both pilot annotators and labels Devanagari comments, though its accuracy only ties the majority baseline (`ml/pipeline/evaluate_stance_pilot.py`). Still provisional. |
| `EmbeddingProvider` | `ml/pipeline/embeddings.py::MiniLMEmbeddingProvider` | `all-MiniLM-L6-v2` via transformers + mean pooling. Falls back to TF-IDF + SVD when the weights are not cached; the run records which was used. |
| `ConcernGrouper` | `ml/pipeline/grouping.py::AdaptiveConcernGrouper` | HDBSCAN first; K-Means with k = sqrt(n/2) when HDBSCAN finds fewer than two groups or leaves more than half the comments as noise. |
| Off-topic group (no interface) | `ml/pipeline/analyze_policy.py::run_clusters` | Before clustering, comments whose best cosine similarity to any paragraph of the policy's uploaded document is below a threshold (uncalibrated; 0.20 for multilingual MiniLM, `--offtopic-threshold`) form one `ConcernGroup` with `is_off_topic=true`, `method="policy_relevance"`, no summary. Comments in a different script from the policy text are exempt. |
| `RepresentativeSelector`, `Summarizer` | the existing `CentroidSimilarityRepresentativeSelector` and `ExtractiveSummarizer` | Summary = top-3 representatives quoted verbatim (PII-redacted text). |
| Sentiment (no interface; new `sentiment_predictions` table) | `ml/pipeline/sentiment.py::PretrainedSentimentClassifier` | Default `cardiffnlp/twitter-roberta-base-sentiment-latest` (Positive / Neutral / Negative; trained on English tweets; override with `POLICYLENS_SENTIMENT_MODEL`). Tone only, never stance. Downloaded only with `--allow-download`. |

## Why placeholders raise instead of returning something

Every `NotYetConfigured*`/`NotYetTrained*` class raises
`MLComponentNotImplemented` rather than returning a hardcoded, random, or
otherwise fabricated result. This is a hard project-wide constraint ("do
not fabricate model predictions") enforced at the type level: there is no
code path in this backend that can silently substitute a fake prediction
for a real one. A caller either gets a real result or an explicit,
catchable error — never a convincing-looking guess.

## Wiring in a real implementation (future work, not done yet)

1. Implement the interface (e.g. `class TfidfLogRegClassifier(StanceClassifier): ...`)
   following the experiment design it corresponds to.
2. Construct a `ModelVersion` row recording its name/version/config/
   `source_data_hash` (see `docs/backend/DATABASE_SCHEMA.md`).
3. Inject the concrete instance wherever the interface type is currently
   used (FastAPI's `Depends()` is the natural mechanism — no router code
   in this backend currently depends on a concrete ML class, only on the
   abstract interface types, so this swap touches one wiring point, not
   every call site).
4. Any `StancePrediction`/`Summary` the new component produces must set
   `source="model"` / `method="abstractive"` and the corresponding
   `model_version_id` — enforced by the database's own `CHECK`
   constraints (see `DATABASE_SCHEMA.md`), so this isn't optional.

## Relationship to the annotation subsystem

Human-sourced `StancePrediction` rows (`source="human"`) are the only
kind that exist in a production flow until a classifier is trained and
validated. The actual source of human stance judgments right now is
`scripts/annotation/` (the CSV-based single-annotator tool), entirely
separate from this database — see `docs/backend/SETUP_GUIDE.md`'s note on
why these two systems don't share storage. A future, explicitly-scoped
step would import a `finalize.py` export into `Comment` +
`StancePrediction` rows here; that importer does not exist yet (there is
nothing finalized to import while annotation is still in progress).
