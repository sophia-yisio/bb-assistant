# Evidence-backed reviews and local history

When the user supplies a brief or changed instructions, **the agent extracts the rules**. The Python command verifies literal quotations and evaluates the recorded constraints. It cannot decide whether the interpretation of each sentence is correct or the list is complete.

## Form an evidence-backed manifest

1. Read only the chosen materials. Use UTF-8 Markdown or plain-text snapshots alongside the manifest. For a PDF or web page, save a faithful text excerpt with page or section information. Describe the limits of partial or OCR text. A snapshot hash covers the provided bytes.
2. Keep one rule per independently testable obligation. Record the exact quoted passage, a stable source key, and the rule's applicable section. Preserve separate source dates such as `published_at`, `effective_at`, `due_at` and `late_until` with an explicit timezone if known. Such fields are context for the agent. The checker does not infer dates, scope or precedence.
3. Preserve the original ID and bump the positive integer revision if the obligation changes. Write the full current list, carrying unaffected rules forward. Include an applicable rule even if the target seems to satisfy it. For new material, compare your list against the original text before recording. Account separately for every instruction you could not encode.
4. For conflicting authorities, add a second citation in `conflict` on the same rule. For confirmed full removal of an earlier obligation, move its ID and withdrawal evidence to `withdrawn`. For a partial exemption revise `applies_if`. Omitted items are pending. Disputed or omitted items prevent advancing the history head. An unexplained revision rollback fails validation.

```json
{
  "schema": 1, "course": "DATA3020", "assignment": "a3",
  "sources": {"brief": "brief.md", "update": "notice.md"},
  "rules": [
    {"id":"report","revision":1,"strength":"required","deliverable":"submission",
     "check":{"type":"zip_entry","path":"report.pdf"},
     "evidence":{"source_id":"brief","quote":"Submit report.pdf."}},
    {"id":"predictions","revision":1,"strength":"required","deliverable":"submission",
     "applies_if":{"section":"B"},
     "check":{"type":"zip_entry","path":"predictions.csv"},
     "evidence":{"source_id":"update","quote":"Section B must include predictions.csv."}}
  ]
}
```

A quote must match exactly. Include a one-based `line` for repeated passages. Rules may be required, suggested or bonus. Report a missing mandatory item even if another item remains unresolved.

## Run and interpret

```sh
python scripts/review_project.py --manifest RULES.json --target PACKAGE.zip --workdir WORK --scope section=B --history PROJECT/.delivery/history
```

Use absolute paths from the skill directory. The default is read-only. Omit `--history` for a one-off check. To save a baseline or verified revision, add `--record` only when the user requested retention. Source text and rules persist in the selected history directory, separated by course, assignment and exact scope. Keep this local directory outside submissions. Missing history means a first baseline. Integrity failures need investigation. The script checks the same current ZIP against both rule versions.

Exit codes are 0 for pass or no applicable requirements, 1 for a confirmed failure, 2 for invalid input or a history problem, and 3 for an unresolved verdict. A saved snapshot reflects the rules, independently of whether the student's work passed. Surface the latest relevant change, evidence location, observed result and recommended fix for each blocking item.

## Content checks

The default CLI result is JSON. Add `--format markdown` for a Chinese action list with file hashes, source lines and separate sections for blockers, open questions, suggestions, passes and exemptions.

Each check object names a relative `path`. Content checks read the named ZIP member by default. Set `"in":"workdir"` for an explicitly separate document. The checker reads at most 32 MiB per inspected document and does not extract ZIP entries to disk. Duplicate names and inaccessible documents return UNKNOWN.

| Check | Parameters and limits |
| --- | --- |
| `pdf_pages` | `max_pages` counts all pages including appendices. Set `exclude_appendix` when exempt pages require manual identification. |
| `pdf_size` | `width_mm`, `height_mm`, optional `tolerance_mm` (default 1), optional `orientation` of portrait or landscape. Uses visible crop boxes with page rotation and user units. Order is flexible when orientation is unspecified. |
| `pdf_heading` | `heading` must appear as a complete extracted line after whitespace normalization. No OCR, structure or quality judgement. Unreadable pages make an absent match uncertain. |
| `notebook_cell` | Use exactly one of `cell_id`, `tag` or `heading`. Headings are case-sensitive Markdown ATX headings. Code output checks require an explicit `require_output` or `forbid_errors`. Select a unique code cell for those checks. |

The optional PDF dependency is `pypdf` (tested with 6.19.0). Missing dependencies and encrypted PDFs produce UNKNOWN. Notebook inspection supports nbformat 4 JSON without running cells. Output presence cannot prove execution correctness. When a source doesn't specify a threshold or file format, don't infer it from these examples.
