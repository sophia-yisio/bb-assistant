"""Local, content-addressed history for complete evidence-backed rule sets."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def relative(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("A nonempty project-relative path is required")
    name = name.replace("\\", "/")
    if (name.startswith("/") or PureWindowsPath(name).drive or ":" in name
            or any(part in ("", ".", "..") for part in name.rstrip("/").split("/"))):
        raise ValueError("Invalid relative path")
    return name


def evidence_bundle(filename, course_root=None):
    """Read UTF-8 source snapshots alongside the rule manifest. Verify exact quotes."""
    parent = filename.resolve().parent
    doc = json.loads(filename.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("schema") != 1:
        raise ValueError("Expected a schema 1 manifest")
    for field in ("course", "assignment"):
        if not isinstance(doc.get(field), str) or not doc[field].strip():
            raise ValueError("Missing " + field)
    sources = doc.get("sources")
    if not isinstance(sources, dict) or not sources:
        raise ValueError("Provide a mapping of source IDs to relative text paths")
    raw, text = {}, {}
    for sid, name in sources.items():
        if not sid:
            raise ValueError("Source ID required")
        if isinstance(name, dict):
            from teacher_versions import original
            if Path(str(name.get("item"))).suffix.lower() not in (".txt", ".md"):
                raise ValueError("Use an archived text or Markdown source")
            data = original(course_root, name, doc["course"])
        else:
            path = (parent / relative(name)).resolve()
            if not path.is_relative_to(parent) or path.suffix.lower() not in (".txt", ".md"):
                raise ValueError("Only local .txt and .md source snapshots are accepted")
            data = path.read_bytes()
        raw[sid] = data
        text[sid] = data.decode("utf-8-sig").replace("\r\n", "\n")
    archived = {sid: {"item": src["item"], "revision": src["revision"]}
                for sid, src in sources.items() if isinstance(src, dict)}
    doc["sources"] = {sid: fingerprint(data) for sid, data in raw.items()}
    def locate(ref):
        if not isinstance(ref, dict):
            raise ValueError("Missing source evidence")
        sid, quote = ref.get("source_id"), ref.get("quote")
        body = text.get(sid, "")
        if not isinstance(quote, str) or not quote.strip() or quote not in body:
            raise ValueError(f"Cannot verify quote in {sid}")
        line = ref.get("line")
        if line is None:
            if body.count(quote) != 1:
                raise ValueError(f"Ambiguous quotation in {sid}. Supply its starting line.")
            line = body.count("\n", 0, body.index(quote)) + 1
        if type(line) is not int or line < 1:
            raise ValueError("Source line numbers start at 1")
        lines = body.split("\n")
        if line > len(lines) or quote not in "\n".join(lines[line-1:line+quote.count("\n")]):
            raise ValueError(f"Quotation does not start on line {line} in {sid}")
        ref["line"], ref["sha256"] = line, doc["sources"][sid]
        ref.pop("teacher_version", None)
        if sid in archived:
            ref["teacher_version"] = archived[sid]
    if not isinstance(doc.get("rules"), list) or not isinstance(doc.get("withdrawn", []), list):
        raise ValueError("Expected rules and optional withdrawn arrays")
    if not doc["rules"] and not doc.get("withdrawn"):
        raise ValueError("An empty extraction cannot clear a submission")
    seen = set()
    for rule in doc["rules"] + doc.get("withdrawn", []):
        rid = rule.get("id")
        if not isinstance(rid, str) or not rid.strip() or rid in seen:
            raise ValueError("Missing or repeated rule ID")
        seen.add(rid)
        locate(rule.get("evidence"))
        if "conflict" in rule:
            locate(rule["conflict"])
    if not isinstance(doc.get("events", []), list) or not isinstance(doc.get("unresolved", []), list):
        raise ValueError("Expected lists of events and unresolved text")
    for event in doc.get("events", []):
        locate(event["evidence"])
        if not isinstance(event.get("value"), str) or not event["value"].strip():
            raise ValueError("Missing event value")
        scope = event.get("applies_if", {})
        if not isinstance(scope, dict) or any(not k or not isinstance(v, str) or not v for k,v in scope.items()):
            raise ValueError("Invalid event scope")
    for ref in doc.get("unresolved", []):
        locate(ref)
    return doc, raw


def read_object(folder, key):
    if not isinstance(key, str) or len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Bad history key")
    data = (folder / key).read_bytes()
    if fingerprint(data) != key:
        raise ValueError("History failed integrity check. Restore the last verified snapshot.")
    return data


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def ordered_rules(document):
    # Presentation order is immaterial. Keep the original order in the report.
    result = document.copy()
    for key in ("rules", "withdrawn"):
        if key in result:
            result[key] = sorted(result[key], key=lambda rule: rule["id"])
    return result


class History:
    """One head per course, assignment and scope. Content hashes link earlier versions."""
    def __init__(self, root, doc, scope):
        self.key = [doc["course"], doc["assignment"], scope]
        # A deeply nested Windows temp folder plus two digests can exceed MAX_PATH.
        if os.name == "nt" and len(str(root.resolve())) + 148 >= 260:
            resolved = str(root.resolve())
            if not resolved.startswith("\\\\?\\"):
                root = Path("\\\\?\\UNC\\" + resolved[2:] if resolved.startswith("\\\\")
                            else "\\\\?\\" + resolved)
        self.directory = root / fingerprint(canonical(self.key))
        self.objects = self.directory / "objects"
        self.head = self.directory / "HEAD"

    def current(self):
        if not self.head.exists():
            if self.objects.exists() and any(self.objects.iterdir()):
                raise ValueError("No verified history head. Restore the index before recording.")
            return None, None
        sha = self.head.read_text("ascii").strip()
        snapshot = json.loads(read_object(self.objects, sha))
        if snapshot["context"] != self.key:
            raise ValueError("History context mismatch")
        for key in snapshot["document"]["sources"].values():
            read_object(self.objects, key)
        return sha, snapshot["document"]

    def record(self, doc, raw, expected):
        self.directory.mkdir(parents=True, exist_ok=True)
        lock = self.directory / "writing.lock"
        handle = lock.open("xb")
        try:
            with handle:
                previous, old = self.current()
                if previous != expected:
                    raise ValueError("History changed during the review. Retry.")
                doc = ordered_rules(doc)
                if old is not None and ordered_rules(old) == doc:
                    return previous
                def put(data):
                    digest = fingerprint(data)
                    path = self.objects / digest
                    if not path.exists():
                        write_atomic(path, data)
                    read_object(self.objects, digest)
                    return digest
                for data in raw.values():
                    put(data)
                sha = put(canonical(dict(context=self.key, parent=previous, document=doc)))
                write_atomic(self.head, (sha + "\n").encode("ascii"))
                return sha
        finally:
            lock.unlink(missing_ok=True)
