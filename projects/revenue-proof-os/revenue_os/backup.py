"""Backup and restore: the workspace's memory, ledger, approval queue and audit log, with their key.

A backup is one folder holding a consistent copy of the database, the workspace key and a manifest
of their sha256s. It is checked by opening the copy before it counts as a backup. The client files
and deliverables are left out on purpose: they are deleted within 7 days of receipt, and a copy in a
backup would outlive that promise. After a restore, a file still being worked on is run again.

`backup` purges first and keeps the newest copies, so one scheduled command does both daily jobs.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .approvals import APPROVED, BLOCKED, PENDING, AuditLog, now_utc
from .engine import RunError, Workspace, purge, write_queue_page
from .rhns.graph import from_ts, ts
from .rhns.store import file_digest

DB, KEY, MANIFEST = "revenue_os.db", "secret.key", "manifest.json"
NAME = re.compile(r"revenue-os-\d{8}-\d{6}")
KEEP = 14


def workspace_id(secret: bytes) -> str:
    """Names the workspace a backup came from without giving anything of its key away."""
    return hmac.new(secret, b"workspace", hashlib.sha256).hexdigest()[:16]


def backup_folder(ws: Workspace) -> Path:
    return Path(ws.setting("backup_folder") or ws.home / "backups").expanduser()


def backup(ws: Workspace, *, to=None, keep: int = KEEP, at: datetime | None = None) -> dict:
    """Purge, copy, check the copy, then drop the oldest copies beyond `keep`."""
    if keep < 1:
        raise RunError("Keep at least one backup.")
    at = (at or now_utc()).astimezone(timezone.utc)
    purged = purge(ws, at)
    root = Path(to).expanduser() if to else backup_folder(ws)
    if (ws.home / "engagements").resolve() in [root.resolve(), *root.resolve().parents]:
        raise RunError("Backups can't go in the engagements folder: the purge deletes what is in it.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = at
    while (path := root / stamp.strftime("revenue-os-%Y%m%d-%H%M%S")).exists():
        stamp += timedelta(seconds=1)
    part = root / (".%s.part" % path.name)  # a half-written copy never looks like a backup
    if part.exists():
        shutil.rmtree(part)
    part.mkdir(mode=0o700)
    try:
        copy = sqlite3.connect(str(part / DB))
        try:
            ws.db.backup(copy)
        finally:
            copy.close()
        _private_copy(ws.home / KEY, part / KEY)
        os.chmod(part / DB, 0o600)
        intact, bad, entries = ws.queue.audit.verify()
        manifest = {"workspace": workspace_id(ws.secret), "made_at": ts(at), "audit_entries": entries,
                    "audit_intact": intact, "engagements": len(ws.ledger.engagements()),
                    "files": {name: file_digest(part / name) for name in (DB, KEY)}}
        (part / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        check(part)
        part.rename(path)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    # A broken log means something changed the workspace: keep every older copy to compare with.
    removed = _drop(copies(ws, root)[keep:]) if intact else []
    ws.queue.audit.append(ts(at), "system", "backup", "workspace", {"folder": str(root.resolve()), "name": path.name})
    ws.db.commit()
    return {"path": str(path), "audit_intact": intact, "first_bad": bad, "audit_entries": entries,
            "removed": removed, "engagements_purged": purged["engagements_purged"]}


def check(path) -> dict:
    """Open a backup and prove it is whole. Returns its manifest."""
    path = Path(path)
    try:
        manifest = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
        files = {name: manifest["files"][name] for name in (DB, KEY)}
    except (OSError, ValueError, KeyError, TypeError):
        raise RunError("%s is not a backup: its manifest is missing or unreadable." % path) from None
    for name, digest in files.items():
        if not (path / name).is_file() or file_digest(path / name) != digest:
            raise RunError("%s is damaged: %s is missing or changed since the backup." % (path, name))
    db = sqlite3.connect((path / DB).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RunError("%s is damaged: the database does not pass its integrity check." % path)
        intact, _, entries = AuditLog(db).verify()
    except sqlite3.DatabaseError:
        raise RunError("%s is damaged: the database can't be read." % path) from None
    finally:
        db.close()
    if entries != manifest["audit_entries"] or intact != manifest["audit_intact"]:
        raise RunError("%s is damaged: its audit log is not the one that was backed up." % path)
    return manifest


def copies(ws: Workspace, root) -> list:
    """This workspace's backups in a folder, newest first. Anything else there is never touched."""
    out = []
    root = Path(root)
    for path in sorted(root.iterdir(), reverse=True) if root.is_dir() else []:
        if path.is_symlink() or not path.is_dir() or not NAME.fullmatch(path.name):
            continue
        try:
            manifest = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(manifest, dict) and manifest.get("workspace") == workspace_id(ws.secret):
            out.append(path)
    return out


def folders_used(ws: Workspace) -> list:
    """Every folder this workspace was ever backed up to."""
    used = [Path(e["detail"]["folder"]) for e in ws.queue.audit.entries("workspace") if e["event"] == "backup"]
    return list(dict.fromkeys([*used, backup_folder(ws).resolve()]))


def last_backup(ws: Workspace) -> datetime | None:
    made = [e["at"] for e in ws.queue.audit.entries("workspace") if e["event"] == "backup"]
    return from_ts(max(made)) if made else None


def restore(home, source, *, at: datetime | None = None) -> dict:
    """Rebuild a workspace from a backup, in a folder that has none."""
    at = (at or now_utc()).astimezone(timezone.utc)
    home, source = Path(home).expanduser(), Path(source).expanduser()
    manifest = check(source)
    for name in (DB, KEY):
        if (home / name).exists():
            raise RunError("%s already holds a workspace. Restore to an empty folder with --home, or move that one "
                           "away first." % home)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in (KEY, DB):
        _private_copy(source / name, home / name)
    with Workspace(home) as ws:
        purge(ws, at)
        again = []
        for e in ws.ledger.engagements():
            if (ws.home / e["folder"]).exists():
                continue
            for p in ws.queue.list(engagement=e["id"]):
                if p["payload"].get("files") and p["status"] in (PENDING, APPROVED, BLOCKED):
                    ws.queue.expire_one(p["id"], at=at, why="restored without its files")
                    again.append(e["id"])
        ws.queue.audit.append(ts(at), "system", "restored", "workspace", {"name": source.name})
        ws.db.commit()
        write_queue_page(ws)
        intact, bad, entries = ws.queue.audit.verify()
    return {"home": str(home), "made_at": manifest["made_at"], "engagements": manifest["engagements"],
            "run_again": sorted(set(again)), "audit_intact": intact, "first_bad": bad, "audit_entries": entries}


def _drop(paths: list) -> list:
    for path in paths:
        shutil.rmtree(path)
    return [str(p) for p in paths]


def _private_copy(source: Path, target: Path):
    fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out, open(source, "rb") as f:
        shutil.copyfileobj(f, out)
