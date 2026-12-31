"""Reads a sample list from Excel, CSV or text pasted from a spreadsheet. Pure: no Redis, no hardware."""

import csv
from datetime import date, datetime, time
from io import BytesIO, StringIO
import math
import re

ROWS, COLUMNS, BYTES = 5000, 100, 10_000_000
# Headings that already are the metadata name, give or take capitals and spaces.
EXACT = dict(name=("samplename",), project=("projectname",), proposal=("proposalid", "datasession"),
             holder=("holder", "holdername"), notes=("notes", "details"))
# Likely ones, best first. "*" matches anywhere in the heading; the user confirms each.
LIKELY = dict(
    holder=("sampleholder", "holderid", "bar", "plate"),
    proposal=("proposal", "proposalnumber", "projectid", "*proposal"),
    project=("project", "*project"),
    name=("name", "sample", "sampleid", "samplenumber", "sampleno", "*sample"),
    notes=("note", "comments", "comment", "description"))
# Where the samples are: fine stage in micrometres, coarse stage in millimetres, angle in degrees.
PLACES = dict(piezo_x=("piezox", "xpiezo", "xum", "xm", "finex", "piezoxum", "piezoxm"), piezo_y=("piezoy", "ypiezo", "yum", "ym", "finey", "piezoyum", "piezoym"),
              piezo_z=("piezoz", "zpiezo", "zum", "zm", "finez", "piezozum", "piezozm"), piezo_th=("piezoth", "piezotheta", "thpiezo"),
              stage_x=("stagex", "xstage", "hexax", "xhexa", "huberx", "xhuber", "xmm", "coarsex", "hubersx", "sx", "hubersxmm", "sxmm", "huberxmm", "stagexmm", "hexaxmm"),
              stage_y=("stagey", "ystage", "hexay", "yhexa", "hubery", "yhuber", "ymm", "coarsey", "hubersy", "sy", "hubersymm", "symm", "huberymm", "stageymm", "hexaymm"),
              stage_z=("stagez", "zstage", "hexaz", "zhexa", "huberz", "zhuber", "zmm", "coarsez", "hubersz", "sz", "huberszmm", "szmm", "huberzmm", "stagezmm", "hexazmm"))
EXACT.update(PLACES)
LIKELY.update(piezo_x=("x",), piezo_y=("y",), piezo_z=("z",), piezo_th=("th", "theta"))
NUMBER = re.compile(r"[-+]?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?")


def guess(headers):
    """Columns with a known meaning, and those that probably have one."""
    plain = [re.sub(r"[^a-z]", "", h.lower()) for h in headers]
    roles, likely = {}, {}
    for found, table in ((roles, EXACT), (likely, LIKELY)):
        for role, words in table.items():
            for word in words if role not in roles else ():
                free = [i for i, h in enumerate(plain) if i not in (*roles.values(), *likely.values())
                        and (word[1:] in h if word[0] == "*" else word == h)]
                if free:
                    found[role] = free[0]
                    break
    return roles, likely


def cell(value):
    if isinstance(value, (datetime, date, time)):
        text = value.isoformat()
        return text.removesuffix("T00:00:00")
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return int(value)
    return value.strip() if isinstance(value, str) else value


def decode(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def text_rows(text):
    first = next((line for line in text.splitlines() if line.strip()), "")
    mark = max("\t;,", key=first.count)
    return csv.reader(StringIO(text), delimiter=mark)


def parse(data, sheet=None):
    """Headers, rows and the columns that name samples, projects, proposals, holders and notes."""
    if len(data) > BYTES:
        raise ValueError("That file is larger than 10 MB")
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError("This is an old .xls or a password-protected file. Save it as .xlsx or CSV and try again")
    sheets, book = [], None
    if data.startswith(b"PK"):
        from openpyxl import load_workbook

        try:
            book = load_workbook(BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise ValueError("This file could not be read as an Excel workbook") from exc
        sheets = [s.title for s in book.worksheets]
        if sheet is not None and sheet not in sheets:
            raise ValueError("That sheet is not in the workbook")
        chosen = book[sheet or sheets[0]]
        chosen.reset_dimensions()  # some programs store a wrong size
        source = chosen.iter_rows(values_only=True)
    else:
        source = text_rows(decode(data))
    rows = []
    try:
        for raw in source:
            row = [None if v == "" else v for v in map(cell, raw)]
            while row and row[-1] is None:
                row.pop()
            if any(v is not None for v in row):
                rows.append(row)
            if len(rows) > ROWS + 1:
                raise ValueError(f"Use at most {ROWS} samples at a time")
    except csv.Error as exc:
        raise ValueError(f"This text could not be read as a table: {exc}") from exc
    finally:
        if book:
            book.close()
    if not rows:
        raise ValueError("Nothing was found in this sheet" if sheets else "Nothing was found in this file")
    width = max(map(len, rows))
    if width > COLUMNS:
        raise ValueError(f"Use at most {COLUMNS} columns")
    # A title above the table fills one cell; a plain list of names needs no heading.
    start = next((i for i, r in enumerate(rows) if width == 1 or sum(v is not None for v in r) > 1), 0)
    rows = rows[start:]
    headers = [str(v) if v is not None else "" for v in rows[0]]
    if width == 1 and not any(guess(headers)):
        headers = ["sample_name"]
    else:
        rows = rows[1:]
    headers = unique([*headers, *[""] * (width - len(headers))])
    roles, likely = guess(headers)
    # A plain x or y with small numbers is in millimetres, so it means the coarse stage.
    sizes = [abs(float(r[i])) for k, i in likely.items() if k in ("piezo_x", "piezo_y") for r in rows
             if i < len(r) and re.fullmatch(r"[-+\u2212]?\d+(\.\d+)?", str(r[i] if r[i] is not None else "").replace("\u2212", "-"))]
    if sizes and max(sizes) <= 150:
        likely = {(k.replace("piezo_", "stage_") if k in ("piezo_x", "piezo_y", "piezo_z") else k): i for k, i in likely.items()}
    return dict(headers=headers, rows=[r + [None] * (width - len(r)) for r in rows], roles=roles, likely=likely,
                sheets=sheets, sheet=(sheet or sheets[0]) if sheets else None)


def unique(headers):
    """Headings become metadata names, so each is distinct and allowed in a run document."""
    seen = []
    for i, header in enumerate(headers):
        name = base = " ".join(header.replace(".", "_").lstrip("$ ").split())[:120] or f"Column {i + 1}"
        n = 1
        while name in seen:
            n += 1
            name = f"{base} {n}"
        seen.append(name)
    return seen


def value(raw):
    """Text that is plainly a number becomes one; 007 and 1,5 stay as written."""
    if not isinstance(raw, str) or not NUMBER.fullmatch(raw) or len(raw) > 15:  # longer ones are bar codes
        return raw
    number = float(raw) if re.search(r"[.eE]", raw) else int(raw)
    return number if math.isfinite(number) else raw


def proposal_id(text, name):
    """The data session that a proposal number means: 123456, pass-123456 and 123456.0 are the same."""
    if not text:
        return None
    found = re.fullmatch(r"(?:pass-)?(\d{1,10})(?:\.0+)?", text.lower())
    if not found:
        raise ValueError(f"“{text[:40]}” for “{name}” is not a proposal number such as 123456")
    return "pass-" + found[1]


def read_rows(headers, rows, roles):
    if "name" not in roles or len(set(roles.values())) != len(roles) or not all(
            0 <= i < len(headers) for i in roles.values()):
        raise ValueError("Choose a different column for each of sample, project, proposal, holder, details and position")
    if any(len(r) != len(headers) for r in rows):
        raise ValueError("The table is uneven. Load it again")

    def text(row, role):
        found = row[roles[role]] if role in roles else None
        return "" if found is None else str(found).strip()

    def position(row):
        found = {}
        for role in PLACES:
            if text(row, role):
                try:
                    found[role] = float(text(row, role).replace("\u2212", "-"))
                except ValueError:
                    found[role] = math.nan
                if not math.isfinite(found[role]):
                    raise ValueError(f"“{text(row, role)[:40]}” for “{text(row, 'name')}” is not a position. Correct it, or keep that column as information only")
        return found

    used = set(roles.values())
    return [dict(name=text(r, "name"), holder=text(r, "holder"), notes=text(r, "notes") or None,
                 project=text(r, "project") or None, position=position(r), proposal=proposal_id(text(r, "proposal"), text(r, "name")),
                 columns={h: value(v) for i, (h, v) in enumerate(zip(headers, r)) if i not in used})
            for r in rows if text(r, "name")]
