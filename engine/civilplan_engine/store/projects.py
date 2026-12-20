# Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
# No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
"""Local project storage.

<data dir>/projects/<id>/
    building.json     current state (also the head snapshot)
    history.db        SQLite: every revision with the command that produced it
    source/<file>     the original upload, never modified
    cache/            derived files (model-<rev>.glb), safe to delete

Undo/redo moves a head pointer through the stored revisions; a new command
after an undo drops the undone future (like every editor).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

from platformdirs import user_data_dir

from ..cbr.commands import apply_command
from ..cbr.models import Building, now_iso

MAX_SNAPSHOTS = 500


def data_dir() -> Path:
    d = Path(os.environ.get("CIVILPLAN_HOME") or user_data_dir("CivilPlan", appauthor=False))
    (d / "projects").mkdir(parents=True, exist_ok=True)
    return d


class ProjectNotFound(KeyError):
    pass


class ProjectStore:
    def __init__(self, root: Path | None = None):
        self.root = (root or data_dir())
        self.projects = self.root / "projects"
        self.projects.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    # -- helpers ---------------------------------------------------------------
    def _lock(self, pid: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(pid, threading.Lock())

    def _dir(self, pid: str) -> Path:
        if not pid.isalnum():
            raise ProjectNotFound(pid)
        d = self.projects / pid
        if not (d / "building.json").exists():
            raise ProjectNotFound(pid)
        return d

    def _db(self, d: Path) -> sqlite3.Connection:
        con = sqlite3.connect(d / "history.db")
        con.execute(
            "CREATE TABLE IF NOT EXISTS revisions (rev INTEGER PRIMARY KEY, op TEXT, params TEXT, ts TEXT, actor TEXT, data TEXT)"
        )
        con.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, rev INTEGER, "
                    "ts TEXT, data TEXT)")
        return con

    @staticmethod
    def _head(con) -> int:
        row = con.execute("SELECT value FROM meta WHERE key='head'").fetchone()
        return int(row[0]) if row else 0

    def _write_current(self, d: Path, b: Building) -> None:
        tmp = d / "building.json.tmp"
        tmp.write_text(b.model_dump_json(indent=1))
        tmp.replace(d / "building.json")

    # -- API -------------------------------------------------------------------
    def create(self, b: Building, source_file: Path | None = None, op: str = "import") -> Building:
        d = self.projects / b.id
        d.mkdir(parents=True, exist_ok=False)
        (d / "cache").mkdir()
        if source_file is not None:
            (d / "source").mkdir()
            shutil.copy2(source_file, d / "source" / (b.source.filename or source_file.name))
        with closing(self._db(d)) as con, con:
            con.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?)",
                        (b.revision, op, json.dumps({"file": b.source.filename}), now_iso(), "user", b.model_dump_json()))
            con.execute("INSERT OR REPLACE INTO meta VALUES ('head', ?)", (str(b.revision),))
        self._write_current(d, b)
        return b

    def list(self) -> list[dict]:
        out = []
        for d in self.projects.iterdir():
            f = d / "building.json"
            if not f.exists():
                continue
            try:
                b = Building.model_validate_json(f.read_text())
            except Exception:
                continue
            out.append({
                "id": b.id, "name": b.name, "updated_at": b.updated_at, "created_at": b.created_at,
                "walls": len(b.walls), "rooms": len(b.rooms), "source": b.source.kind,
                "area_m2": round(sum(r.area_m2 for r in b.rooms), 1),
                "open_issues": sum(1 for i in b.issues if i.severity != "info"),
                "floors": len(b.levels), "branch_of": b.branch_of,
            })
        return sorted(out, key=lambda p: p["updated_at"], reverse=True)

    def get(self, pid: str) -> Building:
        return Building.model_validate_json((self._dir(pid) / "building.json").read_text())

    def apply(self, pid: str, op: str, params: dict | None, actor: str = "user") -> Building:
        return self._commit(pid, lambda cur: apply_command(cur, op, params), op, params, actor)

    def _commit(self, pid: str, make, op: str, params: dict | None, actor: str = "user") -> Building:
        """Store a new revision made by make(current building)."""
        d = self._dir(pid)
        with self._lock(pid):
            cur = self.get(pid)
            with closing(self._db(d)) as con, con:
                head = self._head(con)
                nb = make(cur)
                # A new edit after undo drops the undone future; its numbers get reused,
                # so drop anything cached for them too.
                for (rev,) in con.execute("SELECT rev FROM revisions WHERE rev > ?", (head,)).fetchall():
                    for f in (d / "cache").glob(f"*-{rev}.*"):
                        f.unlink(missing_ok=True)
                con.execute("DELETE FROM revisions WHERE rev > ?", (head,))
                nb.revision = head + 1
                con.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?)",
                            (nb.revision, op, json.dumps(params or {}), now_iso(), actor, nb.model_dump_json()))
                con.execute("INSERT OR REPLACE INTO meta VALUES ('head', ?)", (str(nb.revision),))
                # keep history bounded
                con.execute("DELETE FROM revisions WHERE rev IN (SELECT rev FROM revisions ORDER BY rev DESC LIMIT -1 OFFSET ?)",
                            (MAX_SNAPSHOTS,))
            self._write_current(d, nb)
            return nb

    def _move(self, pid: str, direction: int) -> Building:
        d = self._dir(pid)
        with self._lock(pid), closing(self._db(d)) as con, con:
            head = self._head(con)
            q = ("SELECT rev, data FROM revisions WHERE rev < ? ORDER BY rev DESC LIMIT 1" if direction < 0
                 else "SELECT rev, data FROM revisions WHERE rev > ? ORDER BY rev ASC LIMIT 1")
            row = con.execute(q, (head,)).fetchone()
            if not row:
                raise ValueError("nothing to undo" if direction < 0 else "nothing to redo")
            con.execute("INSERT OR REPLACE INTO meta VALUES ('head', ?)", (str(row[0]),))
            b = Building.model_validate_json(row[1])
            self._write_current(d, b)
            return b

    def undo(self, pid: str) -> Building:
        return self._move(pid, -1)

    def redo(self, pid: str) -> Building:
        return self._move(pid, +1)

    def history(self, pid: str) -> dict:
        d = self._dir(pid)
        with closing(self._db(d)) as con:
            head = self._head(con)
            rows = con.execute("SELECT rev, op, params, ts, actor FROM revisions ORDER BY rev").fetchall()
        items = [{"rev": r, "op": op, "params": json.loads(p or "{}"), "ts": ts, "actor": a} for r, op, p, ts, a in rows]
        return {
            "head": head,
            "can_undo": any(i["rev"] < head for i in items),
            "can_redo": any(i["rev"] > head for i in items),
            "items": items,
        }

    # -- named versions ------------------------------------------------------------
    def save_version(self, pid: str, name: str) -> dict:
        name = name.strip()[:60]
        if not name:
            raise ValueError("give the version a name")
        d = self._dir(pid)
        with self._lock(pid), closing(self._db(d)) as con, con:
            b = self.get(pid)
            cur = con.execute("INSERT INTO versions (name, rev, ts, data) VALUES (?,?,?,?)",
                              (name, b.revision, now_iso(), b.model_dump_json()))
            return {"id": cur.lastrowid, "name": name, "rev": b.revision, "ts": now_iso()}

    def versions(self, pid: str) -> list[dict]:
        d = self._dir(pid)
        with closing(self._db(d)) as con:
            rows = con.execute("SELECT id, name, rev, ts, data FROM versions ORDER BY id DESC").fetchall()
        out = []
        for i, n, r, ts, data in rows:
            b = Building.model_validate_json(data)
            out.append({"id": i, "name": n, "rev": r, "ts": ts, "rooms": len(b.rooms), "floors": len(b.levels),
                        "area_m2": round(sum(x.area_m2 for x in b.rooms), 1)})
        return out

    def version(self, pid: str, vid: int) -> Building:
        d = self._dir(pid)
        with closing(self._db(d)) as con:
            row = con.execute("SELECT data FROM versions WHERE id=?", (vid,)).fetchone()
        if not row:
            raise KeyError(f"version {vid} not found")
        return Building.model_validate_json(row[0])

    def delete_version(self, pid: str, vid: int) -> None:
        d = self._dir(pid)
        with self._lock(pid), closing(self._db(d)) as con, con:
            con.execute("DELETE FROM versions WHERE id=?", (vid,))

    def restore_version(self, pid: str, vid: int) -> Building:
        """Go back to a saved version as a new edit (so it can be undone)."""
        old = self.version(pid, vid)

        def make(cur: Building) -> Building:
            nb = old.model_copy(deep=True, update={"id": cur.id, "name": cur.name, "branch_of": cur.branch_of,
                                                   "updated_at": now_iso()})
            nb.next_id = max(nb.next_id, cur.next_id)
            return nb

        return self._commit(pid, make, "restore_version", {"version": vid})

    # -- options (branches) -------------------------------------------------------------
    def branch(self, pid: str, name: str, vid: int | None = None) -> Building:
        import uuid

        name = name.strip()[:40] or "Option"
        src = self.get(pid) if vid is None else self.version(pid, vid)
        parent = self.get(pid)
        nb = src.model_copy(deep=True)
        nb.id = uuid.uuid4().hex[:12]
        nb.name = f"{parent.name} – {name}"
        nb.revision = 0
        nb.created_at = nb.updated_at = now_iso()
        nb.branch_of = {"parent_id": pid, "parent_name": parent.name, "option": name,
                        "from": f"version {vid}" if vid is not None else f"revision {src.revision}"}
        srcfile = self.projects / pid / "source" / (src.source.filename or "")
        return self.create(nb, srcfile if src.source.filename and srcfile.is_file() else None, op="branch")

    def adopt(self, branch_pid: str) -> Building:
        """Make the parent project match this option (a new, undoable edit in the parent)."""
        br = self.get(branch_pid)
        if not br.branch_of:
            raise ValueError("this project isn't an option of another project")
        parent_id = br.branch_of["parent_id"]

        def make(cur: Building) -> Building:
            nb = br.model_copy(deep=True, update={"id": cur.id, "name": cur.name, "branch_of": cur.branch_of,
                                                  "updated_at": now_iso()})
            nb.next_id = max(nb.next_id, cur.next_id)
            return nb

        return self._commit(parent_id, make, "adopt_option", {"option": br.branch_of.get("option"), "from": branch_pid})

    def cache_path(self, pid: str, name: str) -> Path:
        return self._dir(pid) / "cache" / name

    def delete(self, pid: str) -> None:
        shutil.rmtree(self._dir(pid))
