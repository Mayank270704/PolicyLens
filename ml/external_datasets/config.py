"""Configuration. Paths come from the command line, then environment variables, then the config file, whose
relative paths are resolved against the folder that contains the repository."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "external_datasets" / "audit_v1.json"
INPUT_ENV = "POLICYLENS_EXTERNAL_DATA_ROOT"
OUTPUT_ENV = "POLICYLENS_EXTERNAL_OUTPUT_ROOT"
PROCESSING = ("local_research", "inspection_only")


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class AuditConfig:
    raw: dict
    path: Path
    input_root: Path
    output_root: Path

    @property
    def version(self) -> str:
        return self.raw["config_version"]

    def rights(self, dataset: str) -> dict:
        return self.raw["datasets"][dataset]["rights"]


def _resolve(value: str) -> Path:
    p = Path(value)
    return (p if p.is_absolute() else REPO_ROOT.parent / p).resolve()


def load_config(path: Path | None = None, input_root: str | None = None, output_root: str | None = None) -> AuditConfig:
    path = Path(path or DEFAULT_CONFIG)
    raw = json.loads(path.read_text(encoding="utf-8"))
    for name, d in raw["datasets"].items():
        if d["rights"].get("processing") not in PROCESSING:
            raise ConfigError(f"{name}: rights.processing must be one of {PROCESSING}")
    out = _resolve(output_root or os.environ.get(OUTPUT_ENV) or raw["output_root"])
    if out.is_relative_to(REPO_ROOT):
        raise ConfigError("The processed output folder must be outside the Git repository (third-party text).")
    src = _resolve(input_root or os.environ.get(INPUT_ENV) or raw["input_root"])
    if out.is_relative_to(src):
        raise ConfigError("The output folder must not be inside the source dataset folder.")
    return AuditConfig(raw, path, src, out)
