"""Verify a downloaded Blackboard attachment and publish it without overwriting."""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(path, suffix):
    size = path.stat().st_size
    if size == 0:
        raise ValueError("Empty attachment")
    with path.open("rb") as stream:
        header = stream.read(512)
        if suffix == ".pdf":
            stream.seek(max(0, size - 1024))
            if not header.startswith(b"%PDF-") or b"%%EOF" not in stream.read():
                raise ValueError("Missing PDF header or end marker")
    if suffix in {".zip", ".pptx", ".docx", ".xlsx"}:
        main_part = {".pptx": "ppt/presentation.xml", ".docx": "word/document.xml",
                     ".xlsx": "xl/workbook.xml"}.get(suffix)
        with zipfile.ZipFile(path) as archive:
            if main_part and main_part not in archive.namelist():
                raise ValueError(f"Missing Office document part: {main_part}")
            bad = archive.testzip()
            if bad is not None:
                raise ValueError(f"Damaged ZIP entry: {bad}")
    elif suffix == ".ipynb":
        notebook = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
            raise ValueError("Missing notebook cells")
    elif suffix not in {".htm", ".html"}:
        if header.lstrip().lower().startswith((b"<!doctype html", b"<html")):
            raise ValueError("Downloaded an HTML page in place of an attachment")


def save(source, target):
    if not source.is_file():
        raise ValueError("Browser download file is missing")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Stage on the destination filesystem so a partially copied file never
    # appears under the requested name, even if another run finishes first.
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stage:
        staged = Path(stage.name)
    try:
        shutil.copyfile(source, staged)
        verify(staged, target.suffix.lower())
        digest = sha256(staged)
        try:
            if os.name == "nt":
                os.rename(staged, target)  # On Windows an existing target raises.
            else:
                os.link(staged, target)
            status = "saved"
        except FileExistsError:
            if not target.is_file() or sha256(target) != digest:
                raise ValueError(f"Different content already exists at {target}")
            status = "reused"
        return {"status": status, "path": str(target.absolute()), "sha256": digest}
    finally:
        staged.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Completed browser download")
    parser.add_argument("target", type=Path, help="Desired path including the filename")
    args = parser.parse_args()
    try:
        result = save(args.source, args.target)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
        print(json.dumps({"status": "error", "reason": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
