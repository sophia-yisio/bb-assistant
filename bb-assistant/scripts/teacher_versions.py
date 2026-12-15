"""Append-only teacher versions in the existing per-course SQLite database.

The database is local. Read-only here means immutable through the API and
SQL triggers, with re-hashing on use. It does not authenticate the teacher.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

DB = ".bb-study.sqlite3"


def _schema(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS teacher_objects "
                 "(digest TEXT PRIMARY KEY, content BLOB NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS teacher_versions ("
                 "item TEXT, revision INTEGER, course TEXT, source TEXT, observed_utc TEXT,"
                 "sha256 TEXT NOT NULL, PRIMARY KEY(item,revision))")
    for table in ("teacher_objects", "teacher_versions"):
        for op in ("UPDATE", "DELETE"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS guard_{table}_{op} BEFORE {op} "
                         f"ON {table} BEGIN SELECT RAISE(ABORT,'Archived teacher data is read only'); END")


def _read(conn, digest):
    obj = conn.execute("SELECT content FROM teacher_objects WHERE digest=?", (digest,)).fetchone()
    if obj is None or hashlib.sha256(obj[0]).hexdigest() != digest:
        raise ValueError("Teacher snapshot missing or damaged. Recover from a verified original.")
    return obj[0]


def _put(conn, data, digest):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Source changed during verification")
    conn.execute("INSERT OR IGNORE INTO teacher_objects VALUES (?,?)", (digest, data))
    _read(conn, digest)


def record(conn, item, course, source, download, digest, previous):
    """Called under the same transaction as the editable-copy pointer."""
    if not course or not course.strip() or not source or not source.strip():
        raise ValueError("Give a course and a source label to retain teacher copies")
    _schema(conn)
    if conn.execute("SELECT 1 FROM teacher_versions WHERE course<>? LIMIT 1", (course,)).fetchone():
        raise ValueError("Use a separate directory for each course")
    last = conn.execute("SELECT revision, sha256 FROM teacher_versions WHERE item=? "
                        "ORDER BY revision DESC LIMIT 1", (item,)).fetchone()
    revision = last[0] if last else 0
    if last:
        _read(conn, last[1])
    # An old installation (or a save without retention) may have only a hash.
    # Preserve that observation without claiming it was a verified original.
    if previous and previous != digest and (not last or previous != last[1]):
        revision += 1
        conn.execute("INSERT INTO teacher_versions VALUES (?,?,?,?,?,?)",
                     (item, revision, course, None, None, previous))
    _put(conn, download.read_bytes(), digest)
    if not last or digest != last[1] or revision != last[0]:
        revision += 1
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.execute("INSERT INTO teacher_versions VALUES (?,?,?,?,?,?)",
                     (item, revision, course, source, stamp, digest))
    return {"item": item, "revision": revision, "sha256": digest}


def _open(root):
    path = Path(root).resolve() / DB
    if path.is_symlink() or not path.is_file():
        raise ValueError("Teacher history is unavailable")
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def versions(root, item):
    with closing(_open(root)) as conn:
        current = conn.execute("SELECT teacher_sha256 FROM attachments WHERE item=?", (item,)).fetchone()
        rows = []
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='teacher_versions'").fetchone():
            for record in conn.execute("SELECT * FROM teacher_versions WHERE item=? ORDER BY revision", (item,)):
                entry = dict(record)
                if entry["observed_utc"] is None:
                    entry["state"] = "hash_only"
                else:
                    _read(conn, entry["sha256"])
                    entry["state"] = "verified"
                rows.append(entry)
        if current and (not rows or rows[-1]["sha256"] != current[0]):
            rows.append(dict(item=item, revision=None, sha256=current[0], state="hash_only"))
        return rows


def original(root, ref, course):
    if root is None:
        raise ValueError("Use an explicit course root for a teacher source")
    if not isinstance(ref, dict) or type(ref.get("revision")) is not int or ref["revision"] < 1:
        raise ValueError("Specify an archived revision, item and SHA-256")
    if not all(isinstance(ref.get(k), str) and ref[k] for k in ("item","sha256")):
        raise ValueError("Incomplete teacher reference")
    with closing(_open(root)) as conn:
        row = conn.execute("SELECT * FROM teacher_versions WHERE item=? AND revision=? AND course=?",
                           (ref["item"], ref["revision"], course)).fetchone()
        if not row or row["sha256"] != ref["sha256"] or row["observed_utc"] is None:
            raise ValueError("No matching verified version. A hash alone cannot recover an original.")
        return _read(conn, row["sha256"])


def _cells(data):
    doc = json.loads(data.decode("utf-8-sig"))
    result = {}
    for cell in doc["cells"]:
        key = cell.get("id")
        if not isinstance(key, str) or not key.strip() or key in result:
            raise ValueError("Notebook comparison requires unique cell IDs")
        code = cell["source"]
        if isinstance(code, list):
            code = "".join(code)
        if not isinstance(code, str):
            raise ValueError("Cannot read cell source")
        result[key] = (cell["cell_type"], code)
    return result


def compare(root, item, prior, current, working):
    """Three-way comparison of notebook source. Never evaluate notebook code."""
    if not item.lower().endswith(".ipynb") or not 0 < prior < current:
        raise ValueError("Choose two ordered notebook revisions")
    rows = {row["revision"]: row for row in versions(root, item)}
    def load(number):
        row = rows.get(number)
        if not row or row["state"] != "verified":
            raise ValueError("No original available for this revision")
        return _cells(original(root, row, row["course"]))
    base, teacher, student = load(prior), load(current), _cells(working.read_bytes())
    keys = sorted(set(base) | set(teacher) | set(student))
    changed = [k for k in keys if base.get(k) != teacher.get(k)]
    edited = [k for k in keys if base.get(k) != student.get(k)]
    return dict(teacher_changes=changed, working_changes=edited,
                conflicts=[k for k in changed if k in edited and teacher.get(k) != student.get(k)],
                order_changed=list(base) != list(teacher), compared="cell type and source by ID")
