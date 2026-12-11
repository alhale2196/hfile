"""
Low-level filesystem helpers. No printing, no argument parsing.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from collections.abc import Iterator

from hfile.errors import HFileError


def iter_files(
        root: Path,
        *,
        recursive: bool = True,
        include_hidden: bool = False
    ) -> Iterator[Path]:
    """
    Yield regular files under `root`. Symlinks are skipped.

    :param root:
    :param recursive:
    :param include_hidden:
    :return:
    """
    if not root.exists():
        raise HFileError(f"no such file or directory: {root}")
    if root.is_file():
        yield root
        return

    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            entries = sorted(directory.iterdir())
        except PermissionError:
            continue

        for entry in entries:
            if not include_hidden and entry.name.startswith("."):
                continue
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if recursive:
                    stack.append(entry)
            elif entry.is_file():
                yield entry


def hash_file(
        path: Path,
        *,
        limit: int | None = None,
        algo: str = "sha256",
        chunk: int = 1 << 20
    ) -> str:
    """
    Hex digest of a file. If `limit` is set, only hash the first `limit` bytes.

    :param path:
    :param limit:
    :param algo:
    :param chunk:
    :return:
    """
    h = hashlib.new(algo)
    remaining = limit
    with path.open("rb") as f:
        while True:
            size = chunk if remaining is None else min(chunk, remaining)
            if size == 0:
                break
            data = f.read(size)
            if not data:
                break
            h.update(data)
            if remaining is not None:
                remaining -= len(data)
    return h.hexdigest()


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    raise AssertionError("unreachable")


def parse_size(text: str) -> int:
    """
    '10', '10K', '2.5M', '1G' -> bytes.

    :param text:
    :return:
    """
    units = {
        "K": 1 << 10,
        "M": 1 << 20,
        "G": 1 << 30,
        "T": 1 << 40
    }
    s = text.strip().upper().removesuffix("B")
    try:
        if s and s[-1] in units:
            return int(float(s[:-1]) * units[s[-1]])
        return int(s)
    except ValueError:
        raise ValueError(f"invalid size: {text!r}") from None
