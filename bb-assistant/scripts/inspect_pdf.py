"""Read explicit PDF constraints in memory. The pypdf dependency is optional."""
from io import BytesIO
import math
import re


PAGE_NUMBER = re.compile(
    r"^[\s\-–—\[\]()]*(?:(?:page|p\.)\s*)?\d{1,4}"
    r"(?:\s*(?:of|/)\s*\d{1,4})?[\s\-–—\[\]()]*$", re.IGNORECASE)


def report(status, reason, **observed):
    return dict(status=status, reason=reason, observed=observed)


def number(value, allow_zero=False):
    if type(value) not in (float,int) or not math.isfinite(value) or value < 0 or (not value and not allow_zero):
        raise ValueError("Invalid size or tolerance")
    return float(value)


def box_size(box):
    try:
        left, bottom, right, top = (float(value) for value in box)
    except Exception:
        raise ValueError("Invalid page box")
    if not all(math.isfinite(value) for value in (left, bottom, right, top)):
        raise ValueError("Invalid page box")
    return min(left, right), min(bottom, top), max(left, right), max(bottom, top)


def has_image(page):
    try:
        resources = page.get("/Resources")
        if resources is None and hasattr(page, "get_inherited"):
            resources = page.get_inherited(key="/Resources")
        if resources is not None and hasattr(resources, "get_object"):
            resources = resources.get_object()
        if resources is not None and hasattr(resources, "get"):
            xobjects = resources.get("/XObject")
            if xobjects is not None and hasattr(xobjects, "get_object"):
                xobjects = xobjects.get_object()
            if xobjects is not None and hasattr(xobjects, "values"):
                for reference in xobjects.values():
                    obj = (reference.get_object()
                           if hasattr(reference, "get_object") else reference)
                    if hasattr(obj, "get") and obj.get("/Subtype") == "/Image":
                        return True
    except Exception:
        pass
    try:
        contents = page.get_contents()
        if contents is not None:
            return any(operator == b"INLINE IMAGE"
                       for _, operator in contents.operations)
    except Exception:
        pass
    return False


def dimensions(pages, spec):
    width, height = number(spec["width_mm"]), number(spec["height_mm"])
    tolerance = number(spec.get("tolerance_mm",1), True)
    orientation = spec.get("orientation")
    if orientation not in (None, "portrait", "landscape"):
        raise ValueError("Unknown orientation")
    bad, sizes = [], []
    for index, page in enumerate(pages,1):
        unit = number(float(page.user_unit)) * 25.4 / 72
        left, bottom, right, top = box_size(page.cropbox)
        mleft, mbottom, mright, mtop = box_size(page.mediabox)
        left, right = max(left, mleft), min(right, mright)
        bottom, top = max(bottom, mbottom), min(top, mtop)
        if right <= left or top <= bottom:
            raise ValueError("Invalid visible page box")
        w,h = number(right-left)*unit, number(top-bottom)*unit
        raw_rotation = float(page.rotation)
        if not math.isfinite(raw_rotation) or raw_rotation % 90:
            raise ValueError("Nonstandard rotation")
        rotation = int(raw_rotation) % 360
        if rotation in (90,270):
            w,h=h,w
        sizes.append(dict(page=index,width_mm=round(w,2),height_mm=round(h,2),rotation=rotation))
        if (any(abs(a-b)>tolerance+1e-7 for a,b in zip(sorted((w,h)),sorted((width,height))))
            or (orientation=="portrait" and h<=w) or (orientation=="landscape" and w<=h)):
            bad.append(index)
    return report("FAIL" if bad else "PASS",
                  "Check page size and orientation." if bad else "All visible page sizes match.",
                  sizes=sizes, mismatched_pages=bad, tolerance_mm=tolerance)


def heading(pages, spec):
    wanted = " ".join(spec["heading"].split())
    if not wanted:
        raise ValueError("Empty heading")
    unknown, hits = [], []
    for index,page in enumerate(pages,1):
        try:
            text = page.extract_text() or ""
        except Exception:
            # A single unreadable page cannot invalidate a match on another page.
            unknown.append(index)
            continue
        if not text.strip() or "\ufffd" in text:
            unknown.append(index)
        if any(" ".join(line.split()) == wanted for line in text.splitlines()):
            hits.append(index)
        elif has_image(page) and PAGE_NUMBER.fullmatch(" ".join(text.split())):
            if index not in unknown:
                unknown.append(index)
    evidence = dict(matched_pages=hits, uncertain_pages=unknown)
    if hits:
        return report("PASS","Found the requested text on its own line.",**evidence)
    if unknown:
        return report("UNKNOWN","Some pages require OCR or manual inspection.",**evidence)
    return report("FAIL","Could not locate the specified heading line.",**evidence)


def inspect_bytes(data, check):
    try:
        from pypdf import PdfReader
    except ImportError:
        return report("UNKNOWN","Install the optional pypdf dependency to inspect PDFs.")
    try:
        reader=PdfReader(BytesIO(data),strict=True)
        if reader.is_encrypted:
            return report("UNKNOWN","Encrypted PDF. Request a readable copy.")
        pages = reader.pages
        if not len(pages):
            raise ValueError("Empty PDF")
        if check["type"] == "pdf_pages":
            limit = check["max_pages"]
            if type(limit) is not int or limit < 1:
                raise ValueError("Missing maximum")
            if check.get("exclude_appendix",False) is not False:
                return report("UNKNOWN","Confirm the appendix boundary before counting.",total_pages=len(pages))
            return report("PASS" if len(pages)<=limit else "FAIL",
                          "Counted all physical pages, including appendices.",
                          total_pages=len(pages), max_pages=limit)
        if check["type"] == "pdf_size":
            return dimensions(pages,check)
        if check["type"] == "pdf_heading":
            return heading(pages,check)
        return report("UNKNOWN","Unsupported PDF check.")
    except Exception:
        # PDF parser errors include library-specific exceptions. Do not leak raw file data.
        return report("UNKNOWN","Check PDF readability and the specified constraint.")
