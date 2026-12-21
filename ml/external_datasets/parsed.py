"""What every parser returns."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .encoding import Decoded, decode
from .schema import Record


class ParseError(ValueError):
    """The file is not the documented format (as opposed to one bad row, which is recorded and skipped)."""


@dataclass
class Parsed:
    dataset: str
    records: list[Record] = field(default_factory=list)
    encodings: dict[str, dict] = field(default_factory=dict)
    issues: list[dict] = field(default_factory=list)      # {file, line, problem}: positions, never text
    alignment: dict = field(default_factory=dict)         # joins between files
    extra_tables: dict[str, list[dict]] = field(default_factory=dict)

    def read(self, path: Path) -> Decoded:
        d = decode(Path(path).read_bytes())
        self.encodings[Path(path).name] = d.info()
        return d

    def issue(self, file: str, line: int, problem: str) -> None:
        self.issues.append({"file": file, "line": line, "problem": problem})
