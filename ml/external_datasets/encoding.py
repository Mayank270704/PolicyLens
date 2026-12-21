"""Strict decoding with a recorded, justified fallback.

UTF-8 is tried first. A file that is not valid UTF-8 falls back to Windows-1252 (tab-separated files exported on
Windows, as SemEval's are) and then to Latin-1, which maps every byte and so cannot fail. The fallback makes the
file readable; it does not prove the non-ASCII characters are right, so the parsers flag every record that
contains one (`legacy_encoding_non_ascii`)."""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Decoded:
    text: str
    encoding: str
    fallback: bool
    bom: bool
    non_ascii_bytes: int
    first_invalid_utf8_offset: int | None

    def info(self) -> dict:
        d = asdict(self)
        d.pop("text")
        return d


def decode(raw: bytes) -> Decoded:
    bom = raw.startswith(b"\xef\xbb\xbf")
    high = sum(b >= 0x80 for b in raw)
    try:
        return Decoded(raw.decode("utf-8-sig"), "utf-8", False, bom, high, None)
    except UnicodeDecodeError as e:
        offset = e.start
    for enc in ("cp1252", "latin-1"):
        try:
            return Decoded(raw.decode(enc), enc, True, bom, high, offset)
        except UnicodeDecodeError:
            continue
    raise AssertionError("latin-1 decodes every byte")


def lines(text: str) -> list[str]:
    """Splits on CRLF / LF only. str.splitlines() also splits on U+0085, U+2028, ... which occur inside text."""
    out = text.replace("\r\n", "\n").split("\n")
    return out[:-1] if out and out[-1] == "" else out
