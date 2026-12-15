"""Review a specific ZIP against a traceable manifest. History writes are opt-in."""
import argparse
import importlib
import json
from pathlib import Path
import sys
import sqlite3
import zipfile

import check_delivery as checks
import check_update as update
from rule_history import History, evidence_bundle, relative

MODULES = {"pdf_pages": "inspect_pdf", "pdf_heading": "inspect_pdf",
           "pdf_size": "inspect_pdf", "notebook_cell": "inspect_notebook"}
MAX_BYTES = 32 * 1024 * 1024


def base_rule(rule):
    check = rule["check"]
    area = check.get("in", "zip")
    if area not in ("zip", "workdir"):
        raise ValueError("Expected zip or workdir")
    if check["type"] in MODULES:
        return {**rule, "check": {**check, "type": "zip_entry" if area == "zip" else "file_exists"}}
    if "in" in check and (check["type"] == "zip_entry") != (area == "zip"):
        raise ValueError("Conflicting artifact locations")
    return rule


def validate(doc):
    for i, rule in enumerate(doc["rules"]):
        if type(rule.get("revision")) is not int or rule["revision"] < 1:
            raise ValueError("Provide a positive rule revision")
        if not isinstance(rule.get("deliverable"), str) or not rule["deliverable"].strip():
            raise ValueError("Identify the deliverable")
        checks.validate_rule(base_rule(rule), i)
        spec = rule["check"]
        spec["path"] = relative(spec["path"])
        if spec["type"] in MODULES and spec["path"].endswith("/"):
            raise ValueError("A content check needs a file")
    if any("conflict" in row for row in doc.get("withdrawn", [])):
        raise ValueError("Disputed withdrawals belong in rules with conflict evidence")


def read_artifact(rule, root, target):
    basic = base_rule(rule)["check"]
    name = basic["path"]
    if basic["type"] == "zip_entry":
        with zipfile.ZipFile(target) as z:
            hits = [i for i in z.infolist() if checks.normalize_entry(i.filename) == name]
            if len(hits) != 1 or hits[0].file_size > MAX_BYTES:
                raise ValueError("Expected one unambiguous entry within the size limit")
            with z.open(hits[0]) as f:
                data = f.read(MAX_BYTES + 1)
    else:
        with update.local_file(root, name).open("rb") as f:
            data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Artifact exceeds the content review limit")
    return data


def inspect(rule, scope, target, root):
    applicable, missing = checks.scope_applies(rule, scope)
    if applicable is False:
        return dict(status="N/A")
    if applicable is None:
        return dict(status="UNKNOWN", missing_scope=missing, reason="Confirm the applicable group.")
    if "conflict" in rule:
        return dict(status="UNKNOWN", conflict=rule["conflict"], reason="Resolve the conflicting sources.")
    basic, spec = base_rule(rule), rule["check"]
    result = update.inspect(basic, scope, target, root)
    if result["status"] == "FAIL" and basic["check"]["type"] == "zip_entry":
        candidate = update.local_file(root, spec["path"])
        if candidate and candidate.is_file() and not spec["path"].endswith("/"):
            result.update(in_workdir=True, action="Repack the working copy at the required ZIP path and recheck.")
        elif result.get("other_locations"):
            result["action"] = "Check the existing copy and move it to the required ZIP path."
    if result["status"] != "PASS" or spec["type"] not in MODULES:
        return result
    try:
        module = importlib.import_module(MODULES[spec["type"]])
        data = read_artifact(rule, root, target)
        report = module.inspect_bytes(data, spec)
        if report["status"] not in ("PASS", "FAIL", "UNKNOWN"):
            raise ValueError("Invalid inspector status")
        return {k: report[k] for k in ("status", "observed", "reason")}
    except ImportError:
        return dict(status="UNKNOWN", reason="The requested inspector or dependency is unavailable.")
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, zipfile.BadZipFile, EOFError):
        return dict(status="UNKNOWN", reason="Cannot safely inspect a unique readable document within 32 MiB.")


def review(manifest, target, scope, workdir=None, history=None, record=False, course_root=None):
    if record and history is None:
        raise ValueError("Recording needs a history directory")
    if workdir:
        workdir = workdir.resolve()
        if not workdir.is_dir():
            raise ValueError("Working folder is unavailable")
    doc, raw = evidence_bundle(manifest, course_root)
    validate(doc)
    store = History(history, doc, scope) if history else None
    previous, old_doc = store.current() if store else (None, None)
    before = {r["id"]: r for r in old_doc["rules"]} if old_doc else {}
    active = {r["id"]: r for r in doc["rules"]}
    withdrawn = {r["id"]: r for r in doc.get("withdrawn", [])}
    missing = sorted(set(before)-set(active)-set(withdrawn))
    initial = update.digest(target)
    rows = []
    for rid, rule in active.items():
        old = before.get(rid)
        fields = [f for f in ("check", "strength", "applies_if", "deliverable", "conflict")
                  if old and old.get(f) != rule.get(f)]
        if old and (rule["revision"] < old["revision"] or
                    (fields and rule["revision"] == old["revision"])):
            raise ValueError("Increment the revision for modified rule " + rid)
        change = ("baseline" if not previous else "added" if not old else
                  "modified" if fields else "unchanged")
        outcome = inspect(rule, scope, target, workdir)
        row = dict(rule_id=rid, change=change, fields=fields, strength=rule["strength"],
                   path=rule["check"]["path"], evidence=rule["evidence"], **outcome)
        if old:
            row.update(previous_status=inspect(old, scope, target, workdir)["status"],
                       previous_path=old["check"]["path"], previous_evidence=old["evidence"])
        if "conflict" in rule and row["status"] == "UNKNOWN":
            row["change"] = "conflict"
        if row["status"] in ("UNKNOWN", "FAIL"):
            if row["strength"] != "required":
                row["action"] = "Optional item. No blocking change needed."
            else:
                row.setdefault("action", row.get("reason") if row["status"] == "UNKNOWN" else
                               "Review the required item at the specified path and recheck.")
        rows.append(row)
    for rid in missing:
        old = before[rid]
        prior = inspect(old, scope, target, workdir)["status"]
        rows.append(dict(rule_id=rid, change="omitted", strength=old["strength"],
                         path=old["check"]["path"], previous_status=prior,
                         previous_evidence=old["evidence"],
                         status="N/A" if prior=="N/A" else "UNKNOWN",
                         action="Confirm whether the earlier rule was withdrawn."))
    for rid, withdrawal in withdrawn.items():
        old = before.get(rid)
        if old is None and (old_doc is None or rid not in {r["id"] for r in old_doc.get("withdrawn", [])}):
            raise ValueError("No prior obligation to withdraw: " + rid)
        if withdrawal.get("applies_if"):
            raise ValueError("Represent partial withdrawals with revised applicability.")
        row = dict(rule_id=rid, change="withdrawn" if old else "unchanged",
                   status="N/A", evidence=withdrawal["evidence"], strength=old["strength"] if old else "required")
        if old:
            row.update(previous_evidence=old["evidence"], path=old["check"]["path"],
                       previous_status=inspect(old, scope, target, workdir)["status"])
        rows.append(row)
    if update.digest(target) != initial:
        raise ValueError("The selected ZIP changed during review")
    summary = checks.summarize(rows, scope)
    from extract_brief import timeline
    events = timeline(doc.get("events", []), scope)
    pending = doc.get("unresolved", [])
    if pending and summary["verdict"] != "fail":
        summary.update(verdict="unknown", note="Read the unresolved source lines before clearance.")
    confirmed = not pending and not missing and not any("conflict" in r for r in doc["rules"])
    saved = store.record(doc, raw, previous) if record and confirmed else None
    return dict(course=doc["course"], assignment=doc["assignment"], target=target.name,
                target_sha256=initial, previous_snapshot=previous, recorded_snapshot=saved,
                history_status=("read_only" if not record else "held_for_review" if not confirmed
                                else "unchanged" if saved == previous else "recorded"),
                summary=summary, rules=rows,
                **({"events": events, "timeliness": "unverified"} if events else {}),
                **({"unresolved": pending} if pending else {}))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--target", type=Path, required=True)
    p.add_argument("--workdir", type=Path)
    p.add_argument("--history", type=Path)
    p.add_argument("--course-root", type=Path)
    p.add_argument("--record", action="store_true")
    p.add_argument("--format", choices=("json","markdown"), default="json")
    p.add_argument("--scope", action="append", default=[])
    args = p.parse_args()
    try:
        scope = checks.parse_scope(args.scope)
        if len(scope) != len(args.scope) or any(not v for v in scope.values()):
            raise ValueError("Use one non-empty value per scope field")
        out = review(args.manifest, args.target, scope, args.workdir, args.history, args.record, args.course_root)
        if args.format == "markdown":
            from project_report import format_report
            sys.stdout.reconfigure(encoding="utf-8")
            print(format_report(out), end="")
        else:
            print(json.dumps(out, ensure_ascii=True, indent=2))
        return checks.VERDICT_EXIT[out["summary"]["verdict"]]
    except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
