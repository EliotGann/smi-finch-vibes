"""A film that somebody looked at is seen from then on: in the photo's check of three films, at the stop in front of a film, and on the tour."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from acquire.service import Acquisition
from acquire.tests.test_bar_photo import CAMERA, LIMITS, bar_on_stage, camera_of, fill_book, marked, plan, rows_for


def test_the_films_that_were_looked_at_while_the_photo_was_checked_are_seen_and_the_others_are_not():
    book, hid = fill_book()
    found = plan(marked(camera_of()), *bar_on_stage(), CAMERA, LIMITS)
    names = [r["name"] for r in found["rows"]]
    book.edit(dict(op="photo_fill", holder_id=hid, rows=rows_for(found), seen=names[:3]), "pass-1")
    by = {s["name"]: s for s in book.catalogue["samples"]}
    assert all(by[n]["md"]["checked"] == "seen" and not by[n]["md"].get("to_confirm") for n in names[:3])
    assert all(by[n]["md"]["to_confirm"] and "checked" not in by[n]["md"] for n in names[3:])
    states = {row[1]: row[4] for row in book.looked_at([s["id"] for s in book.catalogue["samples"]])}
    assert [states[n] for n in names[:3]] == ["seen"] * 3 and {states[n] for n in names[3:]} == {"worked"}


def watching(history, held, asked=(), found=None):
    sample = dict(id="a1", updated=2.0, md=found if found is not None else dict(to_confirm=True))
    book = SimpleNamespace(read=lambda: dict(samples=[sample]), edit=MagicMock())
    acq = SimpleNamespace(backend=SimpleNamespace(state=dict(running_item=held, history=history)), looks_asked=set(asked), samples=lambda: book, proposal=AsyncMock(return_value="pass-1"))
    return acq, book


def count(acq, by_go):
    asyncio.run(Acquisition.count_look(acq, by_go))


def test_go_at_the_wait_in_front_of_a_film_counts_as_a_look_at_that_film():
    acq, book = watching([dict(name="load_sample", sample_id="a1", outcome="completed")], dict(waits=True))
    count(acq, True)
    spec = book.edit.call_args.args[0]
    assert spec["op"] == "confirm" and spec["how"] == "seen" and spec["samples"] == [dict(sample_id="a1", updated=2.0)]


def test_go_that_waits_for_something_else_or_a_film_that_is_seen_already_changes_nothing():
    acq, book = watching([dict(name="load_sample", sample_id="a1", outcome="completed")], {})
    count(acq, True)
    acq, book = watching([dict(name="mv", outcome="completed")], dict(waits=True))
    count(acq, True)
    acq, book = watching([dict(name="load_sample", sample_id="a1", outcome="completed")], dict(waits=True), found={})
    count(acq, True)
    acq, book = watching([dict(name="load_sample", sample_id="a1", outcome="failed")], dict(waits=True))
    count(acq, True)
    assert not book.edit.call_count


def test_start_after_a_stop_that_finds_asked_for_counts_and_a_start_after_any_other_stop_does_not():
    acq, book = watching([dict(name="load_sample", sample_id="a1", outcome="completed")], {}, asked={"a1"})
    count(acq, False)
    book.edit.assert_called_once()
    assert not acq.looks_asked
    acq, book = watching([dict(name="load_sample", sample_id="a1", outcome="completed")], {})
    count(acq, False)
    assert not book.edit.call_count
