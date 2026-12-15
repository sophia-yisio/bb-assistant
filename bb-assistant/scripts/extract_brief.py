"""Conservative import of a small English brief format. Never infer free-form obligations."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

from rule_history import relative

SCOPE = r"(?:(Section|Batch) ([A-Za-z0-9_-]+) only: )?"
FILE = re.compile(SCOPE + r"(Required|Recommended|Bonus) (?:at the ZIP root|inside the ZIP): " +
                  r"\x60([^\x60]+)\x60\.?")
TIME = re.compile(SCOPE + r"(Posted|Effective|Due|Late until): (.+)")
KINDS = {"Posted": "published", "Effective": "effective", "Due": "deadline", "Late until": "late_until"}
CLOCK = re.compile(r"(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?)(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?")


def extract(course, assignment, sources, *, base=None):
    """Paths are relative to the output manifest. Unmatched lines survive for review."""
    out = dict(schema=1, course=course, assignment=assignment, sources={}, rules=[], events=[], unresolved=[])
    seen = {}
    base = (base or Path.cwd()).resolve()
    for i, path in enumerate(sources):
        sid = "brief" if i == 0 else f"notice{i}"
        path = path.resolve()
        out["sources"][sid] = relative(path.relative_to(base).as_posix())
        for line, text in enumerate(path.read_text("utf-8-sig").splitlines(), 1):
            body = text.strip()
            if not body:
                continue
            ref = dict(source_id=sid, line=line, quote=body)
            if body.startswith("- "):
                body = body[2:]
            entry = FILE.fullmatch(body)
            when = TIME.fullmatch(body)
            if not entry and not when:
                out["unresolved"].append(ref)
                continue
            key, group, kind, value = (entry or when).groups()
            scope = {key.lower(): group} if key else {}
            row = {"evidence": ref}
            if scope:
                row["applies_if"] = scope
            if when:
                out["events"].append(dict(row, kind=KINDS[kind], value=value))
                continue
            value = relative(value)
            if "at the ZIP root:" in body and "/" in value:
                out["unresolved"].append(ref)
                continue
            strength = {"Required":"required", "Recommended":"suggested", "Bonus":"bonus"}[kind]
            rid = ("all" if not key else f"{key.lower()}.{group}") + "/" + value
            if rid in seen:
                prior = seen[rid]
                if prior["strength"] != strength:
                    if "conflict" in prior:
                        out["unresolved"].append(ref)
                    else:
                        prior["conflict"] = ref
                        prior["strength"] = "required" if "required" in (strength,prior["strength"]) else "suggested"
                        prior["revision"] += 1
                continue
            row.update(id=rid, revision=1, strength=strength, deliverable="submission",
                       check=dict(type="zip_entry", path=value))
            out["rules"].append(row)
            seen[rid] = row
    if not seen:
        raise ValueError("No supported file requirements. Read the sources manually.")
    return out


def timeline(events, scope):
    """Times are information for the reviewer, never proof of timely submission."""
    from check_delivery import scope_applies
    rows = []
    for event in events:
        kind, value = event["kind"], event["value"]
        match = CLOCK.fullmatch(value)
        if kind not in KINDS.values() or value not in event["evidence"]["quote"]:
            raise ValueError("Unknown event or time absent from its source")
        applies, _ = scope_applies(event, scope)
        row = dict(event, status="N/A" if applies is False else "UNKNOWN", utc=None, offset=None)
        if applies is True and match and match[2] and match[2] != "-00:00":
            try:
                instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
                utc = instant.astimezone(timezone.utc).isoformat()
                row.update(utc=utc, offset=match[2], status="observed")
            except (ValueError, OverflowError):
                pass
        rows.append(row)
    # A later posting alone does not establish which of two deadlines governs.
    for kind in ("deadline", "late_until"):
        subset = [r for r in rows if r["kind"] == kind and r["status"] != "N/A"]
        if len({r["utc"] for r in subset}) > 1:
            for row in subset:
                row["status"] = "UNKNOWN"
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--course", required=True)
    parser.add_argument("--assignment", required=True)
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(extract(args.course, args.assignment, args.sources), indent=2))
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
