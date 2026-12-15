"""Track the latest confirmed instructor copy in one local course directory."""

import argparse
import json
import os
import sqlite3
import sys
import zipfile
from contextlib import closing
from pathlib import Path

from save_attachment import save, sha256, verify


import teacher_versions as snapshots

DB = snapshots.DB


def read_history(root):
    database = root / DB
    if not database.exists():
        return []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute("SELECT * FROM attachments ORDER BY item")]


def course_path(root, relative):
    path = (root / relative).resolve()
    inside = path.relative_to(root)
    if Path(relative).is_absolute() or not inside.parts or inside.parts[0].lower().startswith(DB):
        raise ValueError("Expected a relative attachment path inside the course directory")
    return path


def item_key(root, relative):
    return os.path.normcase(str(course_path(root, relative).relative_to(root))).replace(os.sep, "/")


def sync(root, source, relative, *, course=None, source_label=None):
    root = root.resolve()
    if (root / DB).is_symlink():
        raise ValueError("Unexpected link in the course database path")
    target = course_path(root, relative)
    item = item_key(root, relative)
    verify(source, target.suffix.lower())
    remote = sha256(source)
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / DB, timeout=30)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS attachments "
                     "(item TEXT PRIMARY KEY, teacher_sha256 TEXT NOT NULL, saved_path TEXT NOT NULL)")
        prev = conn.execute("SELECT teacher_sha256, saved_path FROM attachments WHERE item=?",
                            (item,)).fetchone()
        extra = {}
        if course is not None or source_label is not None:
            ref = snapshots.record(conn, item, course, source_label, source, remote, prev[0] if prev else None)
            extra["teacher_version"] = ref
        prior_path = course_path(root, prev[1]) if prev else target
        local = sha256(prior_path) if prior_path.exists() else None
        locally_changed = bool(prev and local and local != prev[0])
        if prev and remote == prev[0] and local is not None:
            status = "local_edits_preserved" if locally_changed else "unchanged"
            return {"status": status, "path": str(prior_path), "teacher_sha256": remote, **extra}

        candidate = target
        occupied = candidate.exists() and sha256(candidate) != remote
        if occupied:
            candidate = target.with_name(f"{target.stem}.teacher-{remote[:12]}{target.suffix}")
            version_name = candidate.stem
            number = 2
            while candidate.exists() and sha256(candidate) != remote:
                candidate = target.with_name(f"{version_name}-{number}{target.suffix}")
                number += 1
        result = save(source, candidate)
        if result["sha256"] != remote:
            raise ValueError("Download changed during archiving; recheck the source file")
        conn.execute("INSERT OR REPLACE INTO attachments VALUES (?, ?, ?)",
                     (item, remote, candidate.relative_to(root).as_posix()))
        if prev:
            status = "restored" if remote == prev[0] else "updated"
        elif occupied:
            status = "existing_file_preserved"
        else:
            status = "added" if result["status"] == "saved" else "adopted_existing"
        return {"status": status, "path": str(candidate), "teacher_sha256": remote,
                "local_edits_preserved": locally_changed,
                "preserved_target": str(target) if occupied else None, **extra}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    history = actions.add_parser("history")
    history.add_argument("root", type=Path)
    write = actions.add_parser("save")
    write.add_argument("root", type=Path)
    write.add_argument("source", type=Path)
    write.add_argument("relative_target")
    write.add_argument("--course", help="Opt in to snapshots with --source-label")
    write.add_argument("--source-label", help="Stable course item title, never a signed URL")
    for operation in ("versions", "compare"):
        cmd = actions.add_parser(operation)
        cmd.add_argument("root", type=Path)
        cmd.add_argument("item")
        if operation == "compare":
            cmd.add_argument("prior", type=int)
            cmd.add_argument("current", type=int)
            cmd.add_argument("working", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        if args.action == "history":
            result = read_history(root)
        elif args.action == "versions":
            result = snapshots.versions(root, item_key(root, args.item))
        elif args.action == "compare":
            result = snapshots.compare(root, item_key(root, args.item), args.prior, args.current, args.working)
        else:
            result = sync(root, args.source, args.relative_target, course=args.course,
                          source_label=args.source_label)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RuntimeError, sqlite3.Error, zipfile.BadZipFile) as error:
        print(json.dumps({"status": "error", "reason": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
