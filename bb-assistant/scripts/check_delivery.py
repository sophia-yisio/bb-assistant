"""Check a delivery against a JSON rule list and report evidence per rule.

Each rule binds one obligation to its evidence and one supported check:

    check: {"type": "file_exists", "path": "data.csv"}       (relative to --workdir)
    check: {"type": "zip_entry",   "path": "predictions.csv"} (exact file entry in the ZIP)
    check: {"type": "zip_entry",   "path": "results/"}        (directory entry; a trailing
                                                              "/" means a directory and may
                                                              be satisfied by entries nested
                                                              under it)

Rule fields and boundaries are documented in references/rules.md. The checker
proves file or entry presence only; it never proves content quality, and it
never claims the work was submitted or graded.
"""

import argparse
import json
import sys
import zipfile
from pathlib import Path, PureWindowsPath

STRENGTHS = ("required", "suggested", "bonus")
CHECK_TYPES = ("file_exists", "zip_entry")
VERDICT_EXIT = {"pass": 0, "na": 0, "fail": 1, "unknown": 3}


def load_rules(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict) and "rules" in payload:
        payload = payload["rules"]
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not payload:
        raise ValueError("规则清单应为规则对象或规则数组")
    ids = set()
    for index, rule in enumerate(payload):
        validate_rule(rule, index)
        if rule["id"] in ids:
            raise ValueError("Duplicate obligation ID: " + rule["id"])
        ids.add(rule["id"])
    return payload


def rule_path(path):
    # Check both native and foreign paths before consulting the filesystem.
    rel = path.replace("\\", "/")
    if (not rel.strip() or rel.startswith("/") or PureWindowsPath(rel).drive
            or ":" in rel or "\0" in rel or ".." in rel.split("/")
            or not any(part not in ("", ".") for part in rel.split("/"))):
        raise ValueError("Expected a project-relative file or ZIP member")
    return rel


def validate_rule(rule, index):
    label = f"rules[{index}]"
    if not isinstance(rule, dict):
        raise ValueError(f"{label} 应为对象")
    for key in ("id", "strength"):
        if not isinstance(rule.get(key), str) or not rule[key]:
            raise ValueError(f"{label} 缺少字符串字段 {key!r}")
    if rule["strength"] not in STRENGTHS:
        raise ValueError(f"{label} strength 应为 {STRENGTHS} 之一")
    if "revision" in rule and (type(rule["revision"]) is not int or rule["revision"] < 1):
        raise ValueError(f"{label} revision 应为整数")
    conditions = rule.get("applies_if")
    if conditions is not None:
        if not isinstance(conditions, dict) or not conditions:
            raise ValueError(f"{label} applies_if 应为非空对象")
        for key, value in conditions.items():
            if not isinstance(value, (str, list)) or (
                    isinstance(value, list) and (
                        not value or not all(isinstance(item, str) for item in value))):
                raise ValueError(f"{label} applies_if.{key} 应为字符串或字符串数组")
    check = rule.get("check")
    if not isinstance(check, dict):
        raise ValueError(f"{label} check 应为对象")
    if check.get("type") not in CHECK_TYPES:
        raise ValueError(f"{label} check.type 应为 {CHECK_TYPES} 之一")
    if not isinstance(check.get("path"), str) or not check["path"]:
        raise ValueError(f"{label} check.path 应为非空字符串")
    rule_path(check["path"])
    evidence = rule.get("evidence")
    if evidence is not None and not isinstance(evidence, dict):
        raise ValueError(f"{label} evidence 应为对象")


def scope_applies(rule, scope):
    """Return (True, []) when the rule applies, (False, []) when it is excluded,
    or (None, [missing keys]) when the given scope cannot decide."""
    conditions = rule.get("applies_if") or {}
    missing = []
    for key, expected in conditions.items():
        if key not in scope:
            missing.append(key)
            continue
        accepted = expected if isinstance(expected, list) else [expected]
        if scope[key] not in accepted:
            return False, []
    return (None, missing) if missing else (True, [])


def normalize_entry(name):
    """Normalise a ZIP entry name: backslashes become "/" and a leading "./"
    is removed. A trailing "/" is kept so directory entries stay visible; a
    ZIP may also imply a directory only through entries nested under it."""
    name = name.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    return name


def entry_name(name):
    """Backwards-compatible normalised name without a trailing slash."""
    return normalize_entry(name).rstrip("/")


def zip_requirement_satisfied(entries, wanted):
    """Match a rule path against normalised ZIP entry names.

    A rule path ending with "/" requires a directory: an explicit directory
    entry or any entry nested under it (a legal ZIP may omit explicit
    directory entries). Otherwise the rule requires a real file entry with
    exactly that name; a directory entry or a nested entry under the same
    name does not satisfy it."""
    if not wanted:
        return False
    if wanted.endswith("/"):
        return any(entry == wanted or entry.startswith(wanted) for entry in entries)
    return any(entry == wanted and not entry.endswith("/") for entry in entries)


def check_file_exists(path, workdir):
    relative = rule_path(path)
    root = Path(workdir).resolve()
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("File outside selected work directory")
    observed = str(candidate)
    if candidate.is_file():
        return {"status": "PASS", "observed_path": observed}
    return {"status": "FAIL", "observed_path": observed,
            "action": f"把 {relative} 加入工作目录 {workdir} 后复查。"}


def check_zip_entry(path, target):
    rule_path(path)
    if not target:
        return {"status": "UNKNOWN", "reason": "未提供 --target，无法检查 ZIP 条目"}
    if not Path(target).exists():
        return {"status": "UNKNOWN", "reason": f"目标不可读：{target} 不存在"}
    if not Path(target).is_file():
        return {"status": "UNKNOWN", "reason": f"目标不可读：{target} 不是文件"}
    try:
        with zipfile.ZipFile(target) as archive:
            entries = archive.namelist()
    except (OSError, RuntimeError, zipfile.BadZipFile) as error:
        return {"status": "UNKNOWN", "reason": f"目标不可读：{error}"}
    wanted = normalize_entry(path)
    if zip_requirement_satisfied([normalize_entry(entry) for entry in entries], wanted):
        return {"status": "PASS", "observed_entries": sorted(entries)}
    shown = wanted.rstrip("/") or wanted
    return {"status": "FAIL", "observed_entries": sorted(entries),
            "missing_entry": shown,
            "action": f"把 {shown} 加入压缩包后，再复查新包。"}


def evaluate_rule(rule, scope, target, workdir):
    result = {
        "rule_id": rule["id"],
        "strength": rule["strength"],
        "target": str(target) if target else None,
    }
    for key in ("revision", "deliverable"):
        if key in rule:
            result[key] = rule[key]
    evidence = rule.get("evidence") or {}
    if evidence.get("source_id"):
        result["source_id"] = evidence["source_id"]
    applies, missing = scope_applies(rule, scope)
    if applies is False:
        result["status"] = "N/A"
        result["detail"] = f"条件 {rule.get('applies_if')} 与给定范围 {scope} 不符"
        return result
    if applies is None:
        result["status"] = "UNKNOWN"
        result["detail"] = f"给定范围缺少键 {missing}，无法判断该条是否适用"
        return result
    if "conflict" in rule:
        result.update(status="UNKNOWN", reason="Resolve the conflicting sources.")
        return result
    check = rule["check"]
    if check["type"] == "file_exists":
        result.update(check_file_exists(check["path"], workdir))
    else:
        result.update(check_zip_entry(check["path"], target))
    return result


def summarize(results, scope):
    blocking, pending, advisory = [], [], []
    applicable_required = passed_required = 0
    for item in results:
        if item["strength"] != "required":
            if item["status"] in ("FAIL", "UNKNOWN"):
                advisory.append(item["rule_id"])
            continue
        if item["status"] == "N/A":
            continue
        if item["status"] == "UNKNOWN":
            pending.append(item["rule_id"])
            continue
        applicable_required += 1
        if item["status"] == "PASS":
            passed_required += 1
        else:
            blocking.append(item["rule_id"])
    if blocking:
        verdict, note = "fail", "存在已证实的必交项缺失，见 blocking_failures；未决项见 pending_required。"
    elif pending:
        verdict, note = "unknown", "存在未决必交项：补充范围信息或可读的目标后再判。"
    elif applicable_required:
        verdict, note = "pass", "本次检查范围内通过；清单覆盖之外的要求不在本结论内。"
    else:
        verdict, note = "na", "没有适用的必交项，本结论不构成通过证明。"
    return {
        "verdict": verdict,
        "note": note,
        "scope": scope,
        "applicable_required": applicable_required,
        "passed_required": passed_required,
        "blocking_failures": blocking,
        "pending_required": pending,
        "advisory": advisory,
    }


def parse_scope(pairs):
    scope = {}
    for pair in pairs:
        if "=" not in pair or not pair.split("=", 1)[0].strip():
            raise ValueError(f"--scope 应为 KEY=VALUE 形式，收到 {pair!r}")
        key, _, value = pair.partition("=")
        if key.strip() in scope or not value.strip():
            raise ValueError("Scope needs unique keys and nonempty values")
        scope[key.strip()] = value.strip()
    return scope


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules", required=True, type=Path, help="规则清单 JSON 文件")
    parser.add_argument("--target", default=None, help="交付物路径；zip_entry 规则读取其 ZIP 条目")
    parser.add_argument("--scope", action="append", default=[], metavar="KEY=VALUE",
                        help="适用范围的键值对，可重复，如 --scope section=B")
    parser.add_argument("--workdir", default=None, help="file_exists 规则的工作目录，缺省为当前目录")
    args = parser.parse_args()
    try:
        scope = parse_scope(args.scope)
        workdir = Path(args.workdir).resolve() if args.workdir else Path.cwd()
        rules = load_rules(args.rules)
        results = [evaluate_rule(rule, scope, args.target, workdir) for rule in rules]
        summary = summarize(results, scope)
        payload = {"target": args.target, "scope": scope, "workdir": str(workdir),
                   "rules": results, "summary": summary}
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        print(json.dumps({"status": "error", "reason": str(error)}), file=sys.stderr)
        return 2
    print(json.dumps(payload, ensure_ascii=False))
    return VERDICT_EXIT[summary["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
