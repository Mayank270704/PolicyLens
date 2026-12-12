"""Analysis pipeline that fills the backend database with model output for
the reviewer dashboard: pretrained sentiment, provisional stance, embedding-
based concern groups and extractive summaries. Entry point:
`python -m ml.pipeline.analyze_policy --policy-id N`."""
import os

# transformers otherwise probes TensorFlow, and the installed Keras 3 makes
# that import fail. This pipeline is PyTorch-only.
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")
os.environ.setdefault("USE_TORCH", "1")
# Some models (e.g. the default sentiment model) ship only pytorch_model.bin;
# without this, transformers may ask the Hub to open a safetensors-conversion PR.
os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "true")
