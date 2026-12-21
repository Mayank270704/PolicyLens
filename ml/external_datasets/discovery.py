"""Finds each dataset's files by name anywhere below its folder (archives nest them differently)."""
from __future__ import annotations

from pathlib import Path


class DiscoveryError(RuntimeError):
    pass


def discover(root: Path, required: list[str], optional: list[str] = ()) -> dict[str, Path]:
    """file name -> path. A missing required file, or a name found twice, is an error: the audit never guesses
    which copy is the real one."""
    root = Path(root)
    if not root.is_dir():
        raise DiscoveryError(f"dataset folder {root.name!r} not found")
    found: dict[str, list[Path]] = {}
    wanted = {n.lower(): n for n in [*required, *optional]}
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.parts and p.name.lower() in wanted:
            found.setdefault(wanted[p.name.lower()], []).append(p)
    missing = [n for n in required if n not in found]
    if missing:
        raise DiscoveryError(f"{root.name}: missing {', '.join(missing)}")
    twice = [n for n, ps in found.items() if len(ps) > 1]
    if twice:
        raise DiscoveryError(f"{root.name}: found more than once: {', '.join(twice)}")
    return {n: ps[0] for n, ps in found.items()}
