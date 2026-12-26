"""Compare video content only for files of the same size."""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path


def _digest(path: Path) -> bytes:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def find_duplicate_videos(
    paths: list[Path],
) -> tuple[list[Path], list[tuple[Path, Path]]]:
    """Prefer categorized titles. Keep empty and unreadable files for diagnostics."""
    candidates = []
    for path in sorted(paths, key=lambda p: (not p.name.startswith("【"), p.name, p)):
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        candidates.append((path, size))

    counts = Counter(size for _, size in candidates)
    first: dict[bytes, Path] = {}
    unique: list[Path] = []
    skipped: list[tuple[Path, Path]] = []
    for path, size in candidates:
        if size and counts[size] > 1:
            try:
                key = _digest(path)
            except OSError:
                unique.append(path)
                continue
            if key in first:
                skipped.append((path, first[key]))
                continue
            first[key] = path
        unique.append(path)
    return unique, skipped
