"""Inspect an in-memory notebook as JSON. No kernel or renderer is used."""
import json
import re


def report(status, reason, **observed):
    return dict(status=status, reason=reason, observed=observed)


def lines(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(part, str) for part in value):
        return "".join(value)
    raise ValueError("Expected notebook text")


def _meaningful(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        if value and all(isinstance(part, str) for part in value):
            return bool("".join(value).strip())
        return any(_meaningful(part) for part in value)
    if isinstance(value, dict):
        return any(_meaningful(part) for part in value.values())
    return value not in ("", None, [], {})


def headings(source):
    fence = None
    for line in lines(source).splitlines():
        mark = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if mark:
            delim = mark.group(1)
            if not fence:
                fence = delim
            elif delim.startswith(fence) and not line[mark.end():].strip():
                fence = None
        elif not fence:
            match = re.match(r"^ {0,3}#{1,6}\s+(.+)$", line)
            if match:
                yield re.sub(r"\s+#+\s*$", "", match.group(1)).strip()


def _inspect(data, check):
    doc = json.loads(data.decode("utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("nbformat") != 4 or not isinstance(doc.get("cells"),list):
        raise ValueError("Expected nbformat 4")
    fields = [f for f in ("cell_id", "heading", "tag") if f in check]
    if len(fields) != 1:
        raise ValueError("Choose a single selector")
    field = fields[0]
    wanted = check[field]
    if not isinstance(wanted,str) or not wanted.strip():
        raise ValueError("Empty selector")
    require, forbid = (check.get(f, False) for f in ("require_output","forbid_errors"))
    if type(require) is not bool or type(forbid) is not bool:
        raise ValueError("Output flags must be booleans")
    hits, matches = [], 0
    for index, cell in enumerate(doc["cells"],1):
        if not isinstance(cell,dict) or cell.get("cell_type") not in ("code","markdown","raw"):
            raise ValueError("Invalid cell")
        source = lines(cell["source"])
        metadata = cell.get("metadata", {})
        tags = metadata.get("tags", [])
        if not isinstance(tags,list) or any(not isinstance(tag,str) for tag in tags):
            raise ValueError("Invalid tag metadata")
        if field == "cell_id":
            occurrences = int(cell.get("id") == wanted)
        elif field == "tag":
            occurrences = int(wanted in tags)
        else:
            occurrences = (sum(1 for item in headings(source) if item == wanted.strip())
                           if cell["cell_type"] == "markdown" else 0)
        if occurrences:
            hits.append((index,cell))
            matches += occurrences
    details = {"selector":field, "value":wanted, "positions":[i for i,_ in hits]}
    if not hits:
        if field == "cell_id":
            ids = [cell.get("id") for cell in doc["cells"]]
            identifiable = [value for value in ids if isinstance(value,str) and value]
            if (not identifiable or len(identifiable) != len(ids)
                    or len(set(identifiable)) != len(identifiable)):
                return report("UNKNOWN","Cell IDs are unavailable or incomplete in this notebook. Select the cell by tag or heading.",**details)
        return report("FAIL","No cell matches the required selector.",**details)
    if matches>1:
        if field == "heading" and len(hits)==1:
            return report("UNKNOWN","The heading appears more than once. Identify a unique cell.",**details)
        return report("UNKNOWN","More than one cell matches. Identify a unique cell.",**details)
    _, cell = hits[0]
    details["cell_type"] = cell["cell_type"]
    if not (require or forbid):
        return report("PASS","Located the required cell.",**details)
    if cell["cell_type"]!="code":
        return report("UNKNOWN","Output constraints need a code cell selector.",**details)
    outputs = cell.get("outputs")
    if not isinstance(outputs,list):
        raise ValueError("No readable output list")
    kinds = [o["output_type"] for o in outputs]
    if any(k not in ("stream","display_data","execute_result","error") for k in kinds):
        raise ValueError("Unknown output format")
    details.update(output_count=len(kinds),errors=kinds.count("error"))
    if forbid and details["errors"]:
        return report("FAIL","Remove or resolve the saved error output.",**details)
    if require:
        for out in outputs:
            if out["output_type"] == "stream" and lines(out["text"]).strip():
                break
            if out["output_type"] in ("display_data","execute_result"):
                if not isinstance(out.get("data"),dict):
                    raise ValueError("Invalid display data")
                if _meaningful(out["data"]):
                    break
        else:
            return report("FAIL","Save the requested output with the notebook.",**details)
    return report("PASS","The requested static output checks passed.",**details)


def inspect_bytes(data, check):
    try:
        if check.get("type")!="notebook_cell":
            raise ValueError("Unsupported check")
        return _inspect(data,check)
    except (ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return report("UNKNOWN","Check the cell selector and the notebook JSON.")
