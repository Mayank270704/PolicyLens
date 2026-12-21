"""Phase 3 stance experiments on external and Canadian research data.

Separate from the Indian (MyGov) training pipeline and from the production classifier: no module here
reads MyGov data, writes to the database or replaces a model the application loads. Every run writes to a
new folder outside Git (default M:/dataset/phase3_runs) and refuses to overwrite.

Tasks are never pooled: each has its own label set, splits and metrics.
"""
