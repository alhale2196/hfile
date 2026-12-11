import os
import sys
import logging
from datetime import datetime


class HLogger:
    """
    Logs to console and file, and tracks counts for a final summary.
    """
    def __init__(self, log_file=None, console_level=logging.INFO):
        self.counts = {
            "done": 0,
            "renamed": 0,
            "skipped": 0,
            "dir_deleted": 0,
            "errors": 0
        }

        if log_file is None:
            log_file = f"hfile_log_{datetime.now():%Y%m%d_%H%M%S}.log"
        self.log_path = os.path.abspath(log_file)

        self.logger = logging.getLogger("hfile")
        self.logger.setLevel(logging.DEBUG)
        self.logger.handlers.clear()

        fmt = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S"
        )

        console = logging.StreamHandler(sys.stdout)
        console.setLevel(console_level)
        console.setFormatter(fmt)
        self.logger.addHandler(console)

        file_handler = logging.FileHandler(self.log_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(fmt)
        self.logger.addHandler(file_handler)


    def info(self, msg):
        self.logger.info(msg)


    def done(self, verb, src, dest, renamed=False):
        self.counts["done"] += 1
        if renamed:
            self.counts["renamed"] += 1
        tag = f"{verb.upper()} (renamed)" if renamed else verb.upper()
        self.logger.info(f"{tag}: {src} -> {dest}")


    def dry_run(self, verb, src, dest):
        self.counts["done"] += 1
        self.logger.info(f"[DRY RUN] {verb}: {src} -> {dest}")


    def skipped(self, path, reason):
        self.counts["skipped"] += 1
        self.logger.debug(f"SKIPPED: {path} ({reason})")


    def dir_deleted(self, path, dry_run=False):
        self.counts["dir_deleted"] += 1
        if dry_run:
            self.logger.info(f"[DRY RUN] REMOVED DIR: {path}")
        else:
            self.logger.info(f"REMOVED DIR: {path}")


    def error(self, path, exc):
        self.counts["errors"] += 1
        self.logger.error(f"FAILED: {path} ({exc})")


    def summary(self, dry_run):
        c = self.counts
        label = "Would process" if dry_run else "Processed"
        self.logger.info(
            f"Done. {label}: {c['done']} (renamed: {c['renamed']}), "
            f"skipped: {c['skipped']}, Directories Deleted: {c['dir_deleted']}, "
            f"errors: {c['errors']}"
        )
