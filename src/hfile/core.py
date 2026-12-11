"""
Business logic. Takes plain arguments, returns data, never prints.
"""
from __future__ import annotations

import os
import re
import uuid
from pathlib import Path
from dataclasses import dataclass
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence

from hfile.fsutils import hash_file, iter_files
from hfile.errors import HFileError, RenameConflict, UsageError

PARTIAL_BYTES = 64 * 1024
KEEP_STRATEGIES = ("first", "oldest", "newest", "shortest")

ErrorCallback = Callable[[Path, OSError], None]


# --------------------------------------------------------------------------
# Duplicate finder
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class DuplicateGroup:
    size: int
    digest: str
    paths: tuple[Path, ...]

    @property
    def wasted(self) -> int:
        return self.size * (len(self.paths) - 1)


def find_duplicates(
        roots: Iterable[Path],
        *,
        min_size: int = 1,
        recursive: bool = True,
        include_hidden: bool = False,
        on_error: ErrorCallback | None = None
    ) -> list[DuplicateGroup]:
    """
    Find files with identical content.

    Narrows candidates in three passes so big unique files are never fully read:
    size -> hash of first 64 KB -> hash of whole file.

    :param roots:
    :param min_size:
    :param recursive:
    :param include_hidden:
    :param on_error:
    :return:
    """
    def report(path: Path, exc: OSError) -> None:
        if on_error:
            on_error(path, exc)


    # Pass 1: group by size, skipping hardlinks to the same inode.
    by_size: dict[int, list[Path]] = defaultdict(list)
    seen_inodes: set[tuple[int, int]] = set()
    seen_paths: set[Path] = set()
    for root in roots:
        for path in iter_files(root, recursive=recursive, include_hidden=include_hidden):
            try:
                real = path.resolve()
                if real in seen_paths:
                    continue
                seen_paths.add(real)
                st = path.stat()
            except OSError as exc:
                report(path, exc)
                continue
            if st.st_size < min_size:
                continue
            if st.st_ino:
                key = (st.st_dev, st.st_ino)
                if key in seen_inodes:
                    continue
                seen_inodes.add(key)
            by_size[st.st_size].append(path)


    def split(paths: Sequence[Path], limit: int | None) -> dict[str, list[Path]]:
        buckets: dict[str, list[Path]] = defaultdict(list)
        for p in paths:
            try:
                buckets[hash_file(p, limit=limit)].append(p)
            except OSError as exc:
                report(p, exc)
        return buckets

    groups: list[DuplicateGroup] = []
    for size, same_size in by_size.items():
        if len(same_size) < 2:
            continue
        for partial_group in split(same_size, PARTIAL_BYTES).values():
            if len(partial_group) < 2:
                continue
            if size <= PARTIAL_BYTES:  # the partial hash already covered everything
                full = {hash_file(partial_group[0]): partial_group}
            else:
                full = split(partial_group, None)
            for digest, members in full.items():
                if len(members) > 1:
                    groups.append(DuplicateGroup(size, digest, tuple(sorted(members))))

    groups.sort(key=lambda g: (-g.wasted, g.paths[0]))
    return groups


def choose_keeper(group: DuplicateGroup, strategy: str = "first") -> Path:
    if strategy == "first":
        return group.paths[0]
    if strategy == "shortest":
        return min(group.paths, key=lambda p: (len(str(p)), str(p)))
    if strategy in ("oldest", "newest"):
        pick = min if strategy == "oldest" else max
        return pick(group.paths, key=lambda p: (p.stat().st_mtime, str(p)))
    raise UsageError(f"unknown keep strategy: {strategy}")


# --------------------------------------------------------------------------
# Bulk renamer
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class RenameOptions:
    find: str | None = None
    replace: str = ""
    regex: bool = False
    prefix: str = ""
    suffix: str = ""
    case: str | None = None  # "lower" | "upper" | "title"
    template: str | None = None  # fields: {stem} {ext} {n} {parent}
    start: int = 1

    def is_noop(self) -> bool:
        return not (
            self.find or self.prefix or self.suffix or self.case or self.template
        )


@dataclass(frozen=True)
class RenameOp:
    src: Path
    dst: Path


def _new_name(src: Path, n: int, opts: RenameOptions) -> str:
    stem, ext = src.stem, src.suffix

    if opts.find:
        try:
            if opts.regex:
                stem = re.sub(opts.find, opts.replace, stem)
            else:
                stem = stem.replace(opts.find, opts.replace)
        except re.error as exc:
            raise UsageError(f"invalid regex {opts.find!r}: {exc}") from None

    if opts.case == "lower":
        stem = stem.lower()
    elif opts.case == "upper":
        stem = stem.upper()
    elif opts.case == "title":
        stem = stem.title()
    elif opts.case is not None:
        raise UsageError(f"unknown case option: {opts.case}")

    stem = f"{opts.prefix}{stem}{opts.suffix}"

    if opts.template is None:
        return stem + ext
    try:
        return opts.template.format(stem=stem, ext=ext, n=n, parent=src.parent.name)
    except (KeyError, IndexError, ValueError) as exc:
        raise UsageError(f"bad template {opts.template!r}: {exc!r}") from None


def plan_renames(paths: Iterable[Path], opts: RenameOptions) -> list[RenameOp]:
    """
    Compute renames without touching the disk. Raises RenameConflict if unsafe.

    :param paths:
    :param opts:
    :return:
    """
    if opts.is_noop():
        raise UsageError("nothing to do: give at least one of --find, --prefix, --suffix, --case or --template")

    ordered = sorted(set(paths))
    ops: list[RenameOp] = []
    problems: list[str] = []

    for i, src in enumerate(ordered, start=opts.start):
        name = _new_name(src, i, opts)
        if not name or name in (".", "..") or "/" in name or os.sep in name:
            problems.append(f"{src}: invalid new name {name!r}")
            continue
        dst = src.with_name(name)
        if dst != src:
            ops.append(RenameOp(src, dst))

    moving = {op.src for op in ops}  # only files that actually vacate their name
    targets: dict[Path, Path] = {}
    for op in ops:
        if op.dst in targets:
            problems.append(f"{op.src} and {targets[op.dst]} would both become {op.dst}")
        targets[op.dst] = op.src
        if op.dst.exists() and op.dst not in moving:
            try:
                same_file = op.dst.samefile(op.src)  # case-only rename on case-insensitive FS
            except OSError:
                same_file = False
            if not same_file:
                problems.append(f"{op.src}: target already exists: {op.dst}")

    if problems:
        raise RenameConflict(problems)
    return ops


def execute_renames(ops: Sequence[RenameOp]) -> None:
    """
    Apply a plan. Handles chains and swaps (a->b, b->a) via temporary names.

    :param ops:
    :return:
    """
    sources = {op.src for op in ops}
    staged: list[tuple[Path, Path]] = []  # (current location, final destination)

    try:
        for op in ops:
            if op.dst in sources or op.dst.exists():
                tmp = op.src.with_name(f".{op.src.name}.{uuid.uuid4().hex}.tmp")
                op.src.rename(tmp)
                staged.append((tmp, op.dst))
            else:
                staged.append((op.src, op.dst))
        for current, final in staged:
            current.rename(final)
    except OSError as exc:
        raise HFileError(f"rename failed: {exc}") from exc
