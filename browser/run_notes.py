"""What people noted around a scan: the start document's user_notes and, while it ran, the rows of the user_notes stream."""

import math

STREAM = "user_notes"


def seconds(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def text(value):
    return value.decode(errors="replace") if isinstance(value, bytes) else "" if value is None or value != value else str(value)


def noted(raw):
    """One note of the start document, or None."""
    if not isinstance(raw, dict) or not isinstance(raw.get("text"), str):
        return None
    return dict(text=raw["text"], who=text(raw.get("who")), time=seconds(raw.get("time")), n=raw.get("n"))


def rows(table):
    """The stream's rows as dictionaries, whether Tiled gave a table or a dataset; none when there is nothing to read."""
    if table is None:
        return []
    if hasattr(table, "to_dataframe"):
        table = table.to_dataframe()
    return table.to_dict("records")


def during(table):
    """Remarks typed while the run ran, and the condition changes. Row 1 is the condition at the start."""
    remarks, changes, last = [], [], None
    for number, row in enumerate(rows(table)):
        condition = text(row.get("note_condition"))
        if number and condition != last:
            changes.append(dict(text=condition, who=text(row.get("note_condition_who")),
                                time=seconds(row.get("ts_note_condition")) or seconds(row.get("time"))))
        last = condition
        if text(row.get("note_remark")):
            remarks.append(dict(text=text(row["note_remark"]), who=text(row.get("note_remark_who")),
                                time=seconds(row.get("ts_note_remark")) or seconds(row.get("time")), n=row.get("note_remark_n")))
    return remarks, changes


def read(start, table=None):
    """{condition, before, during, changes, waiting} or None when the run has no notes. Times are epoch seconds."""
    given = (start or {}).get("user_notes")
    if not isinstance(given, dict) and table is None:
        return None
    given = given if isinstance(given, dict) else {}
    remarks, changes = during(table)
    before = [n for n in map(noted, given.get("remarks") or []) if n]
    condition = noted(given.get("condition"))
    waiting = given.get("waiting") if isinstance(given.get("waiting"), int) else 0
    if not (condition or before or remarks or changes):
        return None
    return dict(condition=condition, before=before, during=remarks, changes=changes, waiting=waiting)


def of_run(run, tb):
    """The notes of one run; `tb` reads its streams. A run without the stream is read from its start document alone."""
    table = tb.stream_fields_fast(run, STREAM)[1] if STREAM in tb.stream_names(run) else None
    return read(run.metadata.get("start"), table)
