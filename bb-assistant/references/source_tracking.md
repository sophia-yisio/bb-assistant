# Tracking teacher copies and reading timed notices

These commands work offline. Use a **separate directory for each course**. Retain instructor material only when the user requests a local archive.

## Keep the instructor copy separate from the student's edits

From the installed skill directory, use the [standard save command](blackboard.md) for hash-only tracking. To keep originals, supply both new options for every download you want to retain. Use a short stable source title and keep links containing credentials out of the index.

```sh
python scripts/sync_attachment.py save COURSE NEW.ipynb assignments/template.ipynb --course DATA3020 --source-label Week3
python scripts/sync_attachment.py versions COURSE assignments/template.ipynb
python scripts/sync_attachment.py compare COURSE assignments/template.ipynb 1 2 MY_WORK.ipynb
python scripts/sync_attachment.py history COURSE
```

The archive resides inside the local `.bb-study.sqlite3` database next to the old attachment index. A version stores the course, logical item, revision, source, UTC observation time and SHA-256. Observation time records when the tool saw the file. It says nothing about the instructor's publication date. The legacy history response keeps its original three columns.

- Identical content reuses a blob. A return to an earlier version creates a new chronological entry. Reading or reusing a blob verifies its digest. Ordinary updates and deletes to archive rows are blocked. A database owner could change the database. This local history offers no proof of authorship.
- A failed save rolls back the version and attachment pointers together. The filesystem and SQLite do not share a transaction. If a crash leaves a verified side copy, a retry can reuse it. Existing student files are never replaced.
- A legacy hash without original bytes is marked `hash_only`. If the same material is downloaded again, a fresh, verified observation can be recorded. The tool never promotes a local edit to teacher evidence on the basis of a filename.
- Notebook comparison uses unique stable cell IDs, cell type and source. It lists changes on each side and flags divergent edits to the same ID. Review the flagged cells. Outputs, metadata and the meaning of the changes require separate assessment. No cell is run.
- Keep the database, journals, work and downloaded files local. Back up before migration. To stop retention, omit both options on future saves. Earlier archived material remains in the database.

For a retained UTF-8 text or Markdown brief, replace the corresponding manifest source path with the exact `teacher_version` object returned by save (`item`, `revision`, `sha256`). Run `review_project.py` with `--course-root COURSE`. Its manifest course must match the archived course. The quote must be present in that exact revision. Missing or damaged originals and incorrect references stop review. Without a course root the tool will never look up local teacher snapshots.

## Import a narrow, auditable subset of instructions

The agent still reads prose. For briefs written in the small format below, the optional helper can prepare an initial manifest. Use UTF-8 text files under the current directory. Save the JSON in that directory. On Windows PowerShell 5.1 use UTF-8 output rather than the shell's default UTF-16.

```text
Posted: 2026-12-01 09:00+08:00
Required at the ZIP root: `report.pdf`.
Section B only: Required at the ZIP root: `predictions.csv`.
Section B only: Due: 2026-12-17 17:00+08:00
Recommended at the ZIP root: `notes.txt`.
```

```sh
python PATH_TO_SKILL/scripts/extract_brief.py --course DATA3020 --assignment A1 brief.md notice.md > manifest.json
python PATH_TO_SKILL/scripts/review_project.py --manifest manifest.json --target submission.zip --scope section=B --format markdown
```

Each nonblank line must supply one clause. Exact supported prefixes are `Posted`, `Effective`, `Due`, `Late until`, `Required`, `Recommended` and `Bonus`. File clauses use `at the ZIP root` or `inside the ZIP`, followed by one backtick-quoted path. Scope can start with `Section NAME only: ` or `Batch NAME only: `. An import without any supported file rules is rejected. Unmatched prose prevents clearance. An unmatched line is retained with its source and line number. A confirmed mandatory failure still blocks. Conflicting strengths for a path in the same scope need clarification.

The importer starts each file obligation at revision 1 and derives its ID from scope and path. Retain that ID and increment the revision manually for a genuine path or scope amendment. Explicitly review cross-scope overrides and withdrawals. Write a reviewed manifest for complex prose. Compare it against the original sources before accepting the result.

Times accept an explicit numeric UTC offset or Z. A date without a timezone, conflicting applicable deadlines or an unknown section stay unresolved. The effective date is displayed for a reviewer to check against the intended review date. No machine clock, file date, announcement date or late window determines whether a submission was on time. The verdict only covers file rules. Submission timing remains unverified.
