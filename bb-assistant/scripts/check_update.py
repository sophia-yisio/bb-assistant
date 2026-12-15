"""Review one package under two complete obligation lists. Never edit the target."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

import check_delivery as checks


def digest(path):
    if path is None or not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def rules_at(path):
    entries = checks.load_rules(path)
    result = {}
    for r in entries:
        r["check"]["path"] = checks.rule_path(r["check"]["path"])
        result[r["id"]] = r
    return result


def local_file(root, path):
    if root is None:
        return None
    f = (root/path).resolve()
    if not f.is_relative_to(root):
        raise ValueError("File outside selected work directory")
    return f


def zip_status(path, target):
    try:
        with zipfile.ZipFile(target) as z:
            names = [checks.normalize_entry(name) for name in z.namelist()]
            found = checks.zip_requirement_satisfied(names, checks.normalize_entry(path))
            if found:
                return {"status":"PASS", "matched":path}
            alternatives = [name for name in names if not path.endswith("/")
                            and not name.endswith("/") and name.split("/")[-1] == path.split("/")[-1]]
            return {"status":"FAIL", "missing_entry":path, "other_locations":alternatives}
    except (OSError, RuntimeError, zipfile.BadZipFile):
        return {"status":"UNKNOWN", "reason":"Target unavailable or unreadable"}


def inspect(rule, scope, target, root):
    applies, missing = checks.scope_applies(rule, scope)
    if applies is False:
        return {"status":"N/A"}
    if applies is None:
        return {"status":"UNKNOWN", "missing_scope":missing}
    if "conflict" in rule:
        return {"status":"UNKNOWN", "conflict":rule["conflict"], "reason":"Resolve the conflicting sources."}
    path = rule["check"]["path"]
    if rule["check"]["type"] == "zip_entry":
        return zip_status(path, target)
    f = local_file(root,path)
    if f is None:
        return {"status":"UNKNOWN","reason":"Separate file needs --workdir"}
    return {"status":"PASS" if f.is_file() else "FAIL"}


def review(previous, current, target, scope, workdir=None):
    root = workdir.resolve() if workdir else None
    if root and not root.is_dir():
        raise ValueError("Work directory unavailable")
    before = rules_at(previous) if previous else {}
    now = rules_at(current)
    initial = digest(target)
    rows, changed = [], []
    for rid,rule in now.items():
        old = before.get(rid)
        fields = ["check","strength","applies_if","deliverable","conflict"]
        diff = [k for k in fields if old and old.get(k)!=rule.get(k)]
        if old:
            prior, current_revision = old.get("revision", 1), rule.get("revision", 1)
            if current_revision < prior or (diff and current_revision == prior):
                raise ValueError("Increment the revision for modified rule " + rid)
        status = inspect(rule,scope,target,root)
        old_status = inspect(old,scope,target,root)["status"] if old else None
        change = ("initial" if not previous else "added" if not old else "modified" if diff else "unchanged")
        path = rule["check"]["path"]
        row = dict(rule_id=rid, change=change, fields=diff, strength=rule["strength"],
                   path=path, evidence=rule.get("evidence",{}), previous_status=old_status, **status)
        if old and diff:
            row.update(previous_path=old["check"]["path"], previous_source=old.get("evidence",{}))
        if change in ("added","modified"):
            changed.append(rid)
        if row["status"]=="FAIL":
            if rule["strength"]!="required":
                row["action"]="Optional. No change required."
            elif rule["check"]["type"]=="file_exists":
                row["action"]=f"Provide {path} as a separate file."
            else:
                candidate = local_file(root,path)
                available = bool(candidate and candidate.is_file())
                row["in_workdir"]=available if root else None
                if available:
                    row["action"]=f"Repack {path} from the work directory and recheck the new archive."
                elif row.get("other_locations"):
                    row["action"]=f"Check the existing copy, place it at {path} and recheck."
                else:
                    row["action"]=f"Include {path} in the package and recheck."
        if row["status"]=="UNKNOWN":
            row["action"]="Resolve the missing evidence before clearing this requirement."
        rows.append(row)
    unconfirmed = sorted(before.keys()-now.keys())
    summary = checks.summarize(rows,scope)
    if unconfirmed and summary["verdict"]!="fail":
        summary.update(verdict="unknown", note="Confirm whether omitted requirements were withdrawn.")
    if digest(target)!=initial:
        raise ValueError("Target changed during inspection. Run again.")
    return {"target_name":target.name, "target_sha256":initial,
            "changed_rules":changed, "omitted_rules_to_confirm":unconfirmed,
            "summary":summary, "rules":rows}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--previous",type=Path)
    p.add_argument("--rules",required=True,type=Path)
    p.add_argument("--scope",action="append",default=[])
    p.add_argument("--target",required=True,type=Path)
    p.add_argument("--workdir",type=Path)
    args=p.parse_args()
    try:
        result=review(args.previous,args.rules,args.target,checks.parse_scope(args.scope),args.workdir)
        print(json.dumps(result,ensure_ascii=True,indent=2))
        return checks.VERDICT_EXIT[result["summary"]["verdict"]]
    except (ValueError,TypeError,KeyError,OSError) as exc:
        print(json.dumps({"error":str(exc)}),file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
