"""
Argument parsing and output. Logic lives in core.py.
"""
from __future__ import annotations

import sys
import json
import argparse
from pathlib import Path
from collections.abc import Sequence

from hfile import __version__
from hfile.errors import HFileError, UsageError
from hfile.fsutils import human_size, iter_files, parse_size
from hfile.core import (
    KEEP_STRATEGIES,
    RenameOptions,
    choose_keeper,
    execute_renames,
    find_duplicates,
    plan_renames,
)


def _size_arg(text: str) -> int:
    try:
        return parse_size(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _confirm(prompt: str) -> bool:
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _warn(message: str) -> None:
    print(f"hfile: warning: {message}", file=sys.stderr)


# ---------------------------------------------------------------- dupes
def cmd_dupes(args: argparse.Namespace) -> int:
    if args.json and args.delete:
        raise UsageError("--json cannot be combined with --delete")

    groups = find_duplicates(
        args.paths,
        min_size=args.min_size,
        recursive=not args.no_recursive,
        include_hidden=args.hidden,
        on_error=lambda p, e: _warn(f"{p}: {e.strerror or e}"),
    )

    if args.json:
        print(json.dumps(
            [{"size": g.size, "digest": g.digest, "paths": [str(p) for p in g.paths]}
             for g in groups],
            indent=2,
        ))
        return 0

    if not groups:
        print("No duplicates found.")
        return 0

    for i, g in enumerate(groups, 1):
        print(f"[{i}] {len(g.paths)} files, {human_size(g.size)} each")
        for p in g.paths:
            print(f"    {p}")
    reclaimable = sum(g.wasted for g in groups)
    print(f"\n{len(groups)} group(s), {human_size(reclaimable)} reclaimable.")

    if not args.delete:
        return 0

    victims = []
    for g in groups:
        keeper = choose_keeper(g, args.keep)
        victims.extend(p for p in g.paths if p != keeper)

    print(f"\nWould delete {len(victims)} file(s) (keeping '{args.keep}' in each group):")
    for p in victims:
        print(f"    {p}")
    if args.dry_run:
        return 0
    if not args.yes and not _confirm("Delete these files?"):
        print("Aborted.")
        return 1

    failures = 0
    for p in victims:
        try:
            p.unlink()
        except OSError as exc:
            failures += 1
            _warn(f"could not delete {p}: {exc.strerror or exc}")
    print(f"Deleted {len(victims) - failures} file(s).")
    return 1 if failures else 0


# --------------------------------------------------------------- rename
def cmd_rename(args: argparse.Namespace) -> int:
    opts = RenameOptions(
        find=args.find,
        replace=args.replace,
        regex=args.regex,
        prefix=args.prefix,
        suffix=args.suffix,
        case=args.case,
        template=args.template,
        start=args.start,
    )

    files: set[Path] = set()
    for root in args.paths:
        files.update(iter_files(root, recursive=args.recursive, include_hidden=args.hidden))

    ops = plan_renames(files, opts)
    if not ops:
        print("Nothing to rename.")
        return 0

    for op in ops:
        print(f"{op.src}  ->  {op.dst.name}")
    print(f"\n{len(ops)} file(s) would be renamed.")

    if args.dry_run:
        return 0
    if not args.yes and not _confirm("Proceed?"):
        print("Aborted.")
        return 1
    execute_renames(ops)
    print(f"Renamed {len(ops)} file(s).")
    return 0


# --------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hfile", description="Custom file and directory utilities written by Andrew Hale.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    d = sub.add_parser("dupes", help="find (and optionally delete) duplicate files")
    d.add_argument("paths", nargs="+", type=Path, help="files or directories to scan")
    d.add_argument("--min-size", type=_size_arg, default=1, metavar="SIZE", help="ignore files smaller than SIZE, e.g. 10K, 5M (default: 1 byte)")
    d.add_argument("--no-recursive", action="store_true", help="do not descend into subdirectories")
    d.add_argument("--hidden", action="store_true", help="include hidden files and directories")
    d.add_argument("--json", action="store_true", help="machine-readable output")
    d.add_argument("--delete", action="store_true", help="delete all but one file per group")
    d.add_argument("--keep", choices=KEEP_STRATEGIES, default="first", help="which file to keep with --delete (default: first)")
    d.add_argument("-n", "--dry-run", action="store_true", help="show what --delete would do")
    d.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
    d.set_defaults(func=cmd_dupes)

    r = sub.add_parser("rename", help="bulk-rename files")
    r.add_argument("paths", nargs="+", type=Path, help="files or directories")
    r.add_argument("--find", metavar="TEXT", help="text (or regex) to look for in the file stem")
    r.add_argument("--replace", default="", metavar="TEXT", help="replacement for --find")
    r.add_argument("--regex", action="store_true", help="treat --find as a regular expression")
    r.add_argument("--prefix", default="", help="add to the start of the name")
    r.add_argument("--suffix", default="", help="add to the end of the stem (before the extension)")
    r.add_argument("--case", choices=("lower", "upper", "title"), help="change the stem's case")
    r.add_argument("--template", metavar="FMT", help="final name, e.g. 'img_{n:03d}{ext}'. Fields: {stem} {ext} {n} {parent}")
    r.add_argument("--start", type=int, default=1, help="first value of {n} (default: 1)")
    r.add_argument("-r", "--recursive", action="store_true", help="descend into subdirectories")
    r.add_argument("--hidden", action="store_true", help="include hidden files")
    r.add_argument("-n", "--dry-run", action="store_true", help="preview only")
    r.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
    r.set_defaults(func=cmd_rename)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except HFileError as exc:
        print(f"hfile: error: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
