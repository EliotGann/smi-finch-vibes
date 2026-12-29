"""Reads a sample list from Excel, CSV or text pasted from a spreadsheet. Pure: no Redis, no hardware."""

import csv
from datetime import date, datetime, time
from io import BytesIO, StringIO
import math
import re

ROWS, COLUMNS, BYTES = 5000, 100, 10_000_000
KNOWN = dict(
    name=("name", "sample", "samplename", "sampleid", "sampleno", "samplenumber"),
    holder=("holder", "holdername", "sampleholder", "bar", "plate", "holderid"),
    notes=("notes", "note", "details", "comment", "comments", "description"),
    project=("project", "projectname"))
NUMBER = re.compile(r"[-+]?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?")


def guess(headers):
    plain = [re.sub(r"[^a-z]", "", h.lower()) for h in headers]
    found = {role: next((plain.index(w) for w in words if w in plain), None) for role, words in KNOWN.items()}
    return {role: i for role, i in found.items() if i is not None}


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
    """Headers, rows and the columns that look like names, holders, notes and projects."""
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
    if width == 1 and not guess(headers):
        headers = ["Name"]
    else:
        rows = rows[1:]
    headers = unique([*headers, *[""] * (width - len(headers))])
    return dict(headers=headers, rows=[r + [None] * (width - len(r)) for r in rows], roles=guess(headers),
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


def read_rows(headers, rows, roles):
    if "name" not in roles or len(set(roles.values())) != len(roles) or not all(
            0 <= i < len(headers) for i in roles.values()):
        raise ValueError("Choose a different column for each of name, holder, details and project")
    if any(len(r) != len(headers) for r in rows):
        raise ValueError("The table is uneven. Load it again")

    def text(row, role):
        found = row[roles[role]] if role in roles else None
        return "" if found is None else str(found).strip()

    used = set(roles.values())
    return [dict(name=text(r, "name"), holder=text(r, "holder"), notes=text(r, "notes") or None,
                 project=text(r, "project") or None,
                 columns={h: value(v) for i, (h, v) in enumerate(zip(headers, r)) if i not in used})
            for r in rows if text(r, "name")]
