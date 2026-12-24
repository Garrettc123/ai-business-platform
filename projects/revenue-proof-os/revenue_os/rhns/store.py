"""Workspace storage: one SQLite file for memory, and a per-workspace secret for pseudonyms.

Long-term memory never holds a customer's raw phone numbers, names or invoice numbers. Subjects
are stored as keyed hashes (HMAC-SHA256 with a random per-workspace secret), so the engine can
recognise the same caller or job across runs without keeping who it is. Raw records live only in
an engagement's own folder, which the retention purge deletes.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1


class Database(sqlite3.Connection):
    """A connection whose `together` block is saved whole or not at all, whatever commits inside it."""
    held = 0

    def commit(self):
        if not self.held:
            super().commit()

    @contextmanager
    def together(self):
        self.held += 1
        try:
            yield self
        except BaseException:
            self.held -= 1
            if not self.held:
                self.rollback()
            raise
        self.held -= 1
        self.commit()


def private(path, mode: int = 0o600):
    """Take away other accounts' access to one of our own files or folders. A disk that keeps no permissions
    (a USB stick, a phone's shared storage) has none to change."""
    try:
        if os.stat(path).st_mode & 0o077:
            os.chmod(path, mode)
    except OSError:
        pass


def connect(path) -> Database:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), factory=Database)
    private(path)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA secure_delete=ON")  # deleted rows are overwritten, not just unlinked
    con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
    return con


def workspace_secret(home) -> bytes:
    """Read or create the workspace's pseudonym secret (never committed, never printed)."""
    path = Path(home) / "secret.key"
    if not path.exists():
        if (path.parent / "revenue_os.db").exists():
            raise ValueError("%s is missing, but this workspace already has records. Restore it from a backup: a new "
                             "key could not recognise earlier subjects." % path)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = secrets.token_hex(32)
        try:  # only one command can create it; another one starting now reads the key that won
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(raw + "\n")
            return bytes.fromhex(raw)
    for wait in (0.05,) * 20 + (0,):
        raw = path.read_text(encoding="utf-8").strip()
        if raw or not wait:
            break
        time.sleep(wait)  # created a moment ago by another command, and not written yet
    try:
        if len(raw) == 64:
            return bytes.fromhex(raw)
    except ValueError:
        pass
    raise ValueError("%s is damaged. Restore it from a backup: without it, memory cannot recognise "
                     "earlier subjects." % path)


def pseudonym(secret: bytes, kind: str, value: str) -> str:
    """A stable keyed hash: the same value gives the same subject id in one workspace only."""
    digest = hmac.new(secret, ("%s\x00%s" % (kind, value)).encode("utf-8"), hashlib.sha256).hexdigest()
    return "%s:%s" % (kind, digest[:20])


def file_digest(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()
