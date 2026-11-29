# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""saud.fixdb -- SAUD Fix Database: persistent SQLite engineering knowledge base (findings, fixes, tests, fingerprints).

Design
  * Every record ("finding") has a stable key and a version history: an update never overwrites, it adds version n+1;
    `rollback KEY` re-activates the previous content (recorded as a new version, so history is append-only).
  * Kinds: bug, fix, failed_experiment, performance, system_library, graphics, audio, conversion (PPU/SPU), compatibility,
    tool, test_result. Status: verified | candidate | failed | rejected | info.
  * A 'verified' record must carry evidence or tests. Provenance (source, licence, author) is mandatory on every record.
  * Reuse is gated: `match(profile)` offers a verified fix to another game only with the list of its `requires`
    conditions (architecture, engine/library fingerprint, runtime version) that hold and that do not; it never applies
    anything. Similar-looking code alone is never a reason to apply a fix.
CLI: python -m saud fixdb {add,update,show,search,history,rollback,export,import,match,stats}
"""
import datetime, hashlib, json, os, sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS finding (
  key TEXT NOT NULL, version INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1,
  kind TEXT NOT NULL, status TEXT NOT NULL, title TEXT NOT NULL,
  arch TEXT, component TEXT, game TEXT, engine TEXT,
  symptom TEXT, root_cause TEXT, fix TEXT, result TEXT,
  requires TEXT, evidence TEXT, tests TEXT, fingerprints TEXT, tags TEXT,
  source TEXT NOT NULL, licence TEXT NOT NULL, author TEXT NOT NULL,
  created TEXT NOT NULL, note TEXT,
  PRIMARY KEY (key, version));
CREATE INDEX IF NOT EXISTS finding_active ON finding(key, active);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""
KINDS = {"bug", "fix", "failed_experiment", "performance", "system_library", "graphics", "audio", "conversion",
         "compatibility", "tool", "test_result"}
STATUS = {"verified", "candidate", "failed", "rejected", "info"}
JSONF = ("requires", "evidence", "tests", "fingerprints", "tags")
FIELDS = ("kind", "status", "title", "arch", "component", "game", "engine", "symptom", "root_cause", "fix", "result",
          "requires", "evidence", "tests", "fingerprints", "tags", "source", "licence", "author", "note")
DEFAULT_DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "db", "saud_fixdb.sqlite")


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class FixDB:
    def __init__(self, path=DEFAULT_DB):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.c = sqlite3.connect(path)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)
        self.c.execute("INSERT OR IGNORE INTO meta VALUES ('schema', '1')")
        self.c.commit()

    # ---- validation / rows ----
    @staticmethod
    def check(rec):
        if rec.get("kind") not in KINDS:
            raise ValueError(f"kind must be one of {sorted(KINDS)}")
        if rec.get("status") not in STATUS:
            raise ValueError(f"status must be one of {sorted(STATUS)}")
        for f in ("title", "source", "licence", "author"):
            if not rec.get(f):
                raise ValueError(f"field '{f}' is required (provenance and licence are mandatory)")
        if rec["status"] == "verified" and not (rec.get("evidence") or rec.get("tests")):
            raise ValueError("a 'verified' record needs evidence or tests")

    @staticmethod
    def _dict(r):
        d = dict(r)
        for f in JSONF:
            d[f] = json.loads(d[f]) if d.get(f) else ({} if f == "requires" else [])
        return d

    def _row(self, key, version=None):
        if version:
            r = self.c.execute("SELECT * FROM finding WHERE key=? AND version=?", (key, version)).fetchone()
        else:
            r = self.c.execute("SELECT * FROM finding WHERE key=? AND active=1", (key,)).fetchone()
        return self._dict(r) if r else None

    def _insert(self, key, rec, note):
        self.check(rec)
        v = (self.c.execute("SELECT MAX(version) FROM finding WHERE key=?", (key,)).fetchone()[0] or 0) + 1
        vals = []
        for f in FIELDS:
            x = rec.get(f)
            vals.append(json.dumps(x, ensure_ascii=False) if f in JSONF and x is not None else x)
        vals[FIELDS.index("note")] = note or rec.get("note")
        with self.c:
            self.c.execute("UPDATE finding SET active=0 WHERE key=?", (key,))
            self.c.execute(f"INSERT INTO finding (key, version, active, {', '.join(FIELDS)}, created) "
                           f"VALUES (?, ?, 1, {', '.join('?' * len(FIELDS))}, ?)", [key, v] + vals + [now()])
        return v

    # ---- API ----
    def add(self, key, rec, note="created"):
        if self._row(key):
            raise KeyError(f"{key} exists; use update")
        return self._insert(key, rec, note)

    def update(self, key, changes, note):
        cur = self._row(key)
        if not cur:
            raise KeyError(key)
        rec = {f: cur.get(f) for f in FIELDS}
        rec.update(changes)
        return self._insert(key, rec, note)

    def upsert(self, key, rec, note="import"):
        cur = self._row(key)
        norm = lambda x: x if x not in ({}, [], "") else None     # absent == empty (stored JSON reads back as {} / [])
        if cur and all(norm(cur.get(f)) == norm(rec.get(f)) for f in FIELDS if f != "note"):
            return cur["version"]      # unchanged: no new version
        return self._insert(key, rec, note)

    def rollback(self, key):
        rows = self.history(key)
        act = [r for r in rows if r["active"]]
        idx = rows.index(act[0]) if act else len(rows) - 1
        if idx < 1:
            raise ValueError("no previous version")
        prev = rows[idx - 1]
        return self._insert(key, {f: prev.get(f) for f in FIELDS}, f"rollback to v{prev['version']}")

    def get(self, key, version=None):
        return self._row(key, version)

    def history(self, key):
        return [self._dict(r) for r in self.c.execute("SELECT * FROM finding WHERE key=? ORDER BY version", (key,))]

    def search(self, text="", kind=None, status=None, arch=None, component=None, game=None):
        q, a = "SELECT * FROM finding WHERE active=1", []
        for col, val in (("kind", kind), ("status", status), ("arch", arch), ("component", component), ("game", game)):
            if val:
                q += f" AND {col}=?"
                a.append(val)
        if text:
            cols = ("key", "title", "symptom", "root_cause", "fix", "result", "tags", "component")
            q += " AND (" + " OR ".join(f"{c} LIKE ?" for c in cols) + ")"
            a += [f"%{text}%"] * len(cols)
        return [self._dict(r) for r in self.c.execute(q + " ORDER BY key", a)]

    def export(self, path, all_versions=False):
        q = "SELECT * FROM finding" + ("" if all_versions else " WHERE active=1") + " ORDER BY key, version"
        rows = [self._dict(r) for r in self.c.execute(q)]
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"schema": 1, "exported": now(), "records": rows}, f, indent=1, ensure_ascii=False)
        return len(rows)

    def import_(self, path):
        d = json.load(open(path, encoding="utf-8"))
        n = 0
        for r in d["records"]:
            v0 = (self.get(r["key"]) or {}).get("version")
            v = self.upsert(r["key"], {f: r.get(f) for f in FIELDS}, "import " + os.path.basename(path))
            n += v != v0
        return n

    def match(self, profile):
        """Verified fixes whose `requires` can be checked against a target profile.
        Returns [(record, satisfied_keys, missing_keys)]: an offer with evidence, never an action."""
        out = []
        for r in self.search(status="verified"):
            req = r.get("requires") or {}
            if not req:
                continue
            sat, miss = [], []
            for k, want in req.items():
                have = profile.get(k)
                ok = set(want) <= set(have or []) if isinstance(want, list) else have == want
                (sat if ok else miss).append(k)
            out.append((r, sat, miss))
        return sorted(out, key=lambda t: (len(t[2]), t[0]["key"]))

    def stats(self):
        return {f"{k}/{s}": n for k, s, n in
                self.c.execute("SELECT kind, status, COUNT(*) FROM finding WHERE active=1 GROUP BY kind, status")}
