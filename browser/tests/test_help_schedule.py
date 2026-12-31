"""The calendar of the Help page. Every name, number and phone in here is made up."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pytest

from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application as beamline_application
from examples import fixture_app
import help_schedule
from help_schedule import Schedule, check, parse, summary, view
from server import application as analysis_application

NEW_YORK = ZoneInfo("America/New_York")
DOCUMENT = dict(
    format=1, cycle="2031-2", timezone="America/New_York", note="Days run 08:00 to 08:00.",
    contacts=dict(ann=dict(name="Ann Example", email="ann@example.org", phone="x1111", role="Lead"),
                  bo=dict(name="Bo Sample", email="bo@example.org", phone="x2222"),
                  cy=dict(name="Cy Test", email="", phone="")),
    standing=["ann"],
    periods=[
        dict(start="2031-05-05T08:00", end="2031-05-06T08:00", kind="beamtime", contact="bo", setup="Hard", proposal="900001", title="Doe"),
        dict(start="2031-05-06T08:00", end="2031-05-06T22:00", kind="beamtime", contact="cy", setup="Hard", proposal="900002", title="Roe"),
        dict(start="2031-05-06T22:00", end="2031-05-07T08:00", kind="commissioning", title="Commissioning"),
        dict(start="2031-05-07T08:00", end="2031-05-08T08:00", kind="maintenance"),
    ],
    notes=[dict(at="2031-05-06T08:00", text="Remove the pipe")])


def at(text, zone=NEW_YORK):
    return datetime.fromisoformat(text).replace(tzinfo=zone)


def store(now="2031-05-05T12:00", connect=None):
    memory = MemoryRedis()
    return memory, Schedule(connect or (lambda db: memory), now=lambda: at(now))


def test_a_complete_file_is_accepted_and_a_wrong_one_says_where():
    good = check(deepcopy(DOCUMENT))
    assert good["periods"][2]["contact"] == "" and good["contacts"]["cy"]["phone"] == ""
    for change, words in [
        (lambda d: d.update(extra=1), "unknown field: extra"),
        (lambda d: d.update(format=2), "format must be 1"),
        (lambda d: d.update(cycle="27-1"), "cycle must look like"),
        (lambda d: d.update(timezone="Mars/Base"), "timezone must be"),
        (lambda d: d["periods"][0].update(contact="zed"), 'the contact "zed" is not in contacts'),
        (lambda d: d["periods"][0].update(kind="party"), "kind must be one of"),
        (lambda d: d["periods"][0].update(end="2031-05-05T07:00"), "ends before it starts"),
        (lambda d: d["periods"][1].update(start="2031-05-05T20:00"), "overlap"),
        (lambda d: d["periods"][0].update(start="2031-05-05 08:00"), "must look like 2027-01-19T08:00"),
        (lambda d: d["periods"][0].update(start="2031-13-05T08:00"), "not a real date"),
        (lambda d: d["contacts"]["ann"].update(email="ann"), "not an address"),
        (lambda d: d["contacts"]["ann"].update(phone="x" * 40), "at most 30"),
        (lambda d: d.update(standing=["nobody"]), "standing must list"),
        (lambda d: d.update(periods=[]), "1 to 500"),
        (lambda d: d["periods"][3].update(end="2032-05-08T08:00"), "more than 200 days"),
        (lambda d: d["notes"][0].update(text=""), "is empty"),
    ]:
        bad = deepcopy(DOCUMENT)
        change(bad)
        with pytest.raises(ValueError, match=words):
            check(bad)
    with pytest.raises(ValueError, match="not JSON"):
        parse("{nope")
    with pytest.raises(ValueError, match="too large"):
        parse(" " * 400_000)


def test_the_day_changes_at_eight_and_not_at_midnight():
    document = check(DOCUMENT)
    assert view(document, at("2031-05-06T07:59"))["today"] == "2031-05-05"
    assert view(document, at("2031-05-06T08:00"))["today"] == "2031-05-06"
    assert view(document, at("2031-05-06T23:59"))["today"] == "2031-05-06"
    assert view(document, at("2031-05-07T02:00"))["today"] == "2031-05-06"


def test_a_browser_in_another_time_zone_sees_new_york_time():
    document = check(DOCUMENT)
    tokyo = view(document, at("2031-05-06T21:30", ZoneInfo("Asia/Tokyo")))
    assert tokyo["now"] == "2031-05-06T08:30" and tokyo["today"] == "2031-05-06"
    utc = view(document, datetime(2031, 5, 6, 12, 30, tzinfo=timezone.utc))
    assert utc["now"] == "2031-05-06T08:30"


def test_today_names_the_contact_and_marks_the_present_period():
    shown = view(check(DOCUMENT), at("2031-05-06T15:00"))
    today = next(day for day in shown["days"] if day["date"] == shown["today"])
    assert [(s["from"], s["to"], s["contact"], s["now"]) for s in today["segments"]] == [
        ("08:00", "22:00", "cy", True), ("22:00", "08:00", "ann", False)]
    assert today["notes"] == ["Remove the pipe"]
    assert shown["contacts"]["cy"]["name"] == "Cy Test" and shown["standing"][0]["phone"] == "x1111"


def test_a_dark_day_says_so():
    shown = view(check(DOCUMENT), at("2031-05-07T10:00"))
    day = next(day for day in shown["days"] if day["date"] == "2031-05-07")
    assert [(s["kind"], s["dark"]) for s in day["segments"]] == [("maintenance", True)]


def test_outside_the_cycle_no_old_name_is_shown():
    for moment in ("2031-05-05T07:59", "2031-05-08T08:00", "2032-01-01T12:00"):
        shown = view(check(DOCUMENT), at(moment))
        assert shown["state"] != "within" and shown["days"] == [] and shown["today"] is None
        assert shown["contacts"] == {} and "Bo Sample" not in json.dumps(shown)
        assert [p["name"] for p in shown["standing"]] == ["Ann Example"]


def test_the_summary_says_what_is_in_the_file():
    found = summary(check(DOCUMENT))
    assert found["cycle"] == "2031-2" and found["periods"] == 4 and found["days_by_kind"]["maintenance"] == 1.0
    assert found["proposals"] == ["900001", "900002"] and found["contacts_of_days"] == ["Bo Sample", "Cy Test"]


def client_for(app, schedule, password="pw"):
    app.state.schedule = schedule
    return TestClient(app), {"Authorization": f"Bearer {password}"}


@pytest.mark.parametrize("factory", [analysis_application, beamline_application])
def test_only_an_unlocked_window_can_read_or_load_a_schedule(monkeypatch, factory):
    app, _ = fixture_app(monkeypatch, "pw", factory)
    memory, schedule = store()
    client, headers = client_for(app, schedule)
    for path in ("help-schedule", "help-schedule-preview", "help-schedule-load", "help-text"):
        assert client.post(f"/api/{path}", json={}).status_code == 403
        assert client.post(f"/api/{path}", json={}, headers={"Authorization": "Bearer other"}).status_code == 403
    assert memory.data == {}
    assert client.post("/api/help-schedule", json={}, headers=headers).json() == {"state": "none"}


def test_nothing_is_loaded_until_the_cycle_is_confirmed(monkeypatch):
    app, _ = fixture_app(monkeypatch, "pw")
    memory, schedule = store()
    client, headers = client_for(app, schedule)
    raw = json.dumps(DOCUMENT)
    preview = client.post("/api/help-schedule-preview", json={"text": raw}, headers=headers)
    assert preview.status_code == 200 and preview.json()["cycle"] == "2031-2" and preview.json()["replaces"] is None
    assert memory.data == {}
    for confirm in (None, "", "2031-3", "2031"):
        refused = client.post("/api/help-schedule-load", json={"text": raw, "confirm": confirm}, headers=headers)
        assert refused.status_code == 400 and "2031-2" in refused.json()["detail"]
    assert memory.data == {}
    assert client.post("/api/help-schedule-load", json={"text": raw, "confirm": "2031-2"}, headers=headers).json() == {"loaded": "2031-2"}
    assert set(memory.data) == {help_schedule.KEY}
    shown = client.post("/api/help-schedule", json={}, headers=headers).json()
    assert shown["state"] == "within" and shown["cycle"] == "2031-2" and shown["loaded"]
    assert shown["contacts"]["bo"]["phone"] == "x2222"


def test_a_new_file_keeps_the_one_before_it_and_the_preview_names_it(monkeypatch):
    app, _ = fixture_app(monkeypatch, "pw")
    memory, schedule = store()
    client, headers = client_for(app, schedule)
    first = json.dumps(DOCUMENT)
    client.post("/api/help-schedule-load", json={"text": first, "confirm": "2031-2"}, headers=headers)
    second = deepcopy(DOCUMENT)
    second["cycle"] = "2031-3"
    preview = client.post("/api/help-schedule-preview", json={"text": json.dumps(second)}, headers=headers).json()
    assert preview["replaces"]["cycle"] == "2031-2"
    client.post("/api/help-schedule-load", json={"text": json.dumps(second), "confirm": "2031-3"}, headers=headers)
    assert json.loads(memory.data[help_schedule.PREVIOUS])["schedule"]["cycle"] == "2031-2"
    assert json.loads(memory.data[help_schedule.KEY])["schedule"]["cycle"] == "2031-3"


def test_a_bad_file_is_refused_in_words_and_nothing_is_written(monkeypatch):
    app, _ = fixture_app(monkeypatch, "pw")
    memory, schedule = store()
    client, headers = client_for(app, schedule)
    bad = deepcopy(DOCUMENT)
    bad["periods"][0]["kind"] = "party"
    reply = client.post("/api/help-schedule-load", json={"text": json.dumps(bad), "confirm": "2031-2"}, headers=headers)
    assert reply.status_code == 400 and "kind must be one of" in reply.json()["detail"]
    assert client.post("/api/help-schedule-preview", json={"text": 5}, headers=headers).status_code == 400
    assert memory.data == {}


def test_two_windows_loading_at_once_do_not_overwrite_each_other_silently():
    memory, schedule = store()
    memory.interrupt = lambda: memory.set(help_schedule.KEY, "{}")
    with pytest.raises(ValueError, match="same moment"):
        schedule.save(check(DOCUMENT), "2031-2")
    assert memory.data[help_schedule.KEY] == b"{}"


def test_without_redis_the_page_says_why(monkeypatch):
    app, _ = fixture_app(monkeypatch, "pw", analysis_application)

    def no_secret(db):
        raise FileNotFoundError("/etc/bluesky/redis.secret")

    client, headers = client_for(app, Schedule(no_secret))
    shown = client.post("/api/help-schedule", json={}, headers=headers).json()
    assert shown["state"] == "unavailable" and "Redis" in shown["reason"] and "secret" not in shown["reason"]
    refused = client.post("/api/help-schedule-load", json={"text": json.dumps(DOCUMENT), "confirm": "2031-2"}, headers=headers)
    assert refused.status_code == 503


def test_the_help_text_and_its_pictures_are_served_and_only_by_plain_name(monkeypatch):
    app, _ = fixture_app(monkeypatch, "pw")
    client, headers = client_for(app, Schedule(lambda db: MemoryRedis()))
    text = client.post("/api/help-text", json={}, headers=headers).json()
    assert text["words"] and text["walkthroughs"]
    for walk in text["walkthroughs"]:
        for step in walk["steps"]:
            if step.get("picture"):
                assert client.get(f"/help-pictures/{step['picture']}").status_code == 200
    for name in ("../help.json", "..%2Fhelp.json", "x.txt", "missing.png", "A.png"):
        assert client.get(f"/help-pictures/{name}").status_code == 404


def test_the_help_text_is_complete_small_and_has_no_schedule_in_it():
    root = Path(__file__).resolve().parents[1] / "help"
    text = json.loads((root / "help.json").read_text())
    ids = [entry["id"] for entry in text["words"] + text["walkthroughs"]]
    assert len(ids) == len(set(ids)) and all(re.fullmatch(r"[a-z0-9-]+", i) for i in ids)
    pictures = {step["picture"] for walk in text["walkthroughs"] for step in walk["steps"] if step.get("picture")}
    assert all((root / "pictures" / name).is_file() for name in pictures)
    assert {p.name for p in (root / "pictures").iterdir()} == pictures
    assert sum(p.stat().st_size for p in (root / "pictures").iterdir()) < 1_500_000
    assert all(step.get("alt") for walk in text["walkthroughs"] for step in walk["steps"] if step.get("picture"))
    assert all(isinstance(w["text"], str) or all(isinstance(line, str) for line in w["text"]) for w in text["words"])
    assert not re.search(r"@[a-z0-9.-]+\.[a-z]{2,}|\bx\d{4}\b|\b3\d{5}\b", json.dumps(text))


def test_the_first_standing_contact_covers_times_without_a_name():
    document = deepcopy(DOCUMENT)
    assert document["standing"][0] == "ann"
    document["periods"][0]["contact"] = ""
    shown = view(check(document), datetime(2031, 5, 5, 12, tzinfo=NEW_YORK))
    segments = [s for d in shown["days"] for s in d["segments"]]
    assert next(s for s in segments if s["now"])["contact"] == "ann" and shown["contacts"]["ann"]["phone"] == "x1111"
    assert all(s["contact"] == "" for s in segments if s["dark"])
