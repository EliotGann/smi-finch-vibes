"""Finding scans: which proposals someone sees, and that a slow count holds nothing up."""

import threading
import time

import httpx
import pytest

import catalog


def eq(key, value):
    return ["exact", key, value]


@pytest.fixture
def proposals():
    def person(name, pi=False):
        return dict(first_name=name, last_name="X", is_pi=pi, email="secret@x", bnl_id="999")

    answers = {
        "/data-session/user": dict(data_sessions=["pass-100001", "pass-100002", "pass-900000"], beamline_all_access=[]),
        "/data-session/staff": dict(data_sessions=["pass-100001"], beamline_all_access=["smi"]),
        "/proposals/recent/1000": dict(proposals=[dict(proposal_id=n, title="T" + n) for n in
                                                  ("100001", "100002", "100003", "300001", "300002")]),
        "/proposals/commissioning": dict(commissioning_proposals=["300001", "300002"]),
        "/facility/nsls2/cycle/2026-3/proposals": dict(proposals=["100001", "100003", "900000"]),
        **{"/proposal/" + n: dict(proposal=dict(title="T" + n, data_session="pass-" + n, cycles=c, users=[person("Ann", True), person("Bo")]))
           for n, c in (("100001", ["2026-3"]), ("100002", ["2026-2"]), ("100003", ["2026-3"]), ("300001", ["2026-3"]), ("300002", ["2024-1"]))},
    }
    return catalog.Proposals(httpx.MockTransport(lambda r: httpx.Response(200, json=answers[r.url.path.removeprefix("/v1")])))


def test_users_see_only_their_own_and_staff_see_all(proposals):
    def ids(user, cycle):
        return [p["id"] for p in proposals.listing(user, cycle)["proposals"]]

    assert ids("user", "2026-3") == ["100001"]  # 900000 is of another beamline
    assert ids("user", None) == ["100002", "100001"]
    assert ids("staff", "2026-3") == ["100001", "300001", "100003"]  # the commissioning one of this cycle too
    assert ids("staff", "commissioning") == ["300002", "300001"]
    row = proposals.listing("user", "2026-3")["proposals"][0]
    assert (row["pi"], row["team"]) == ("Ann X", ["Bo X"]) and "secret" not in str(row) and "999" not in str(row)


def test_questions_are_narrowed(proposals):
    proposals.listing("staff", "2026-3")
    cycle = eq("cycle", "2026-3")
    assert proposals.narrow([cycle], "2026-3") == []  # the newest of all
    assert proposals.narrow([eq("cycle", "2026-2")], "2026-3") == [eq("cycle", "2026-2")]
    assert proposals.narrow([cycle, eq("data_session", "pass-100001")], "2026-3") == [cycle, eq("data_session", "pass-100001")]
    # Commissioning scans carry the cycle "commissioning", so the real one would hide them.
    assert proposals.narrow([cycle, eq("data_session", "pass-300001"), eq("project_name", "a")], "2026-3") == [
        eq("data_session", "pass-300001"), eq("project_name", "a")]


def test_counts_arrive_one_by_one_and_failures_are_tried_again():
    slow, tries = threading.Event(), []

    def count(key):
        cycle, session = key
        tries.append(key)
        if session == "slow":
            slow.wait(5)
        if session == "fails" or (session == "second" and tries.count(key) == 1):
            raise TimeoutError
        return 7

    def wait(check):
        end = time.monotonic() + 5
        while not check():
            assert time.monotonic() < end
            time.sleep(0.01)

    counts, sessions = catalog.Counts(count, workers=2), ["slow", "second", "fails", "quick"]
    begun = time.monotonic()
    assert counts.get(("me", "c1"), sessions) == dict(counts={}, done=False)
    assert time.monotonic() - begun < 0.5
    wait(lambda: counts.get(("me", "c1"), sessions)["counts"] == dict(second=7, quick=7))
    assert not counts.get(("me", "c1"), sessions)["done"]
    slow.set()
    wait(lambda: counts.get(("me", "c1"), sessions)["done"])
    assert counts.get(("me", "c1"), sessions)["counts"] == dict(slow=7, second=7, quick=7)
    assert tries.count(("c1", "fails")) == 2  # and then left unknown
    counts.clear()
    assert counts.get(("me", "c1"), ["quick"])["counts"] in ({}, dict(quick=7))


def test_another_cycle_stops_the_first():
    go, tries = threading.Event(), []

    def count(key):
        tries.append(key)
        go.wait(5)
        return 1

    counts = catalog.Counts(count, workers=1)
    counts.get(("me", "old"), ["a", "b", "c"])
    counts.get(("me", "new"), ["a"])
    go.set()
    end = time.monotonic() + 5
    while not counts.get(("me", "new"), ["a"])["done"]:
        assert time.monotonic() < end
        time.sleep(0.01)
    assert ("old", "b") not in tries


def test_without_the_facility_api(monkeypatch):
    """At home: the list comes from Tiled, a typed proposal works at once, and slowness is said."""
    asked, slow = [], []

    def distinct(cat, *, key, unified_filters, **_):
        asked.append(unified_filters[0][2])
        return None if slow else [dict(value={"2026-3": "pass-100001", "commissioning": "pass-300001"}[unified_filters[0][2]], count=5)]

    monkeypatch.setattr(catalog.nsls2api, "api_reachable", lambda: asked.append("probe") or False)
    monkeypatch.setattr(catalog.tb, "distinct_values", distinct)
    monkeypatch.setattr(catalog.tb, "_apply_filters", lambda *_: None)  # so titles cannot be read
    here = catalog.Proposals()
    assert not here.online() and not here.online() and asked == ["probe"]  # found out once
    found = here.from_tiled(None, "me", "2026-3", "2026-3")
    assert [p["id"] for p in found["proposals"]] == ["300001", "100001"]
    assert found["counts"] == {"pass-100001": 5, "pass-300001": 5} and found["tiled"]
    assert here.from_tiled(None, "me", "2026-3", "2026-3") is found
    slow.append(True)
    assert here.from_tiled(None, "me", "2026-2", "2026-3")["failed"]

    typed = [eq("cycle", "2026-3"), eq("data_session", "pass-318826")]
    here.learn(typed, lambda filters: 803 if filters[1][2] == "commissioning" else 0)
    here.learn(typed, None)  # known now
    assert here.narrow(typed, "2026-3") == [eq("data_session", "pass-318826")]


def test_cycles_by_the_calendar():
    from datetime import date

    assert catalog.cycles_until(date(2026, 12, 30))[:3] == ["2026-3", "2026-2", "2026-1"]
    assert catalog.cycles_until(date(2027, 1, 2))[:2] == ["2027-1", "2026-3"]


def test_log_out_forgets_the_user_at_once(monkeypatch):
    """Also when another request asks who it is in the middle of it."""
    import server

    who, asking = ["reader"], []
    ws = server.Workstation()
    monkeypatch.setattr(server.auth, "tiled_whoami", lambda _: who[0])

    def logout(_):
        asking.append(threading.Thread(target=ws.user))
        asking[0].start()
        time.sleep(0.1)
        who[0] = None

    monkeypatch.setattr(server.auth, "tiled_logout", logout)
    assert ws.user() == "reader"
    ws.dispatch("logout", {})
    asking[0].join(5)
    assert ws.user() is None


def test_filters_on_numbers():
    asked = []

    class Catalog:
        def search(self, query):
            asked.append(query)
            return self

    _, rest = catalog.special(Catalog(), [eq("cycle", "2026-3"), ["scan", "scan_id", "1169706"], ["since", "time", "100"], ["before", "time", "200.5"]])
    assert rest == [eq("cycle", "2026-3")]
    assert [(q.key, q.value) for q in asked] == [("scan_id", 1169706), ("time", 100.0), ("time", 200.5)]


def test_rows_carry_what_the_overview_and_the_filter_need(monkeypatch):
    asked = []
    start = dict(uid="u1", scan_id=7, time=1.0, plan_name="rel_scan", sample_name="S1", detectors=["pil2M"], motors=["piezo_y"], num_points=21, energy_ev=16100.0)

    class Reply:
        def raise_for_status(self):
            return self

        def json(self):
            return dict(data=[dict(id="u1", attributes=dict(metadata=dict(selected=dict(start=start, stop=dict(exit_status="success", num_events=dict(primary=21))))))])

    class Client:
        def get(self, link, params):
            asked.append(params)
            return Reply()

    node = type("Node", (), dict(context=type("C", (), dict(http_client=Client()))(), item=dict(links=dict(search="/s"))))()
    monkeypatch.setattr(catalog.tb, "_apply_filters", lambda cat, filters: node)
    (row,) = catalog.page(None, [], 600, 300)
    assert (row["motors"], row["num_points"], row["energy_ev"], row["n_steps"]) == (["piezo_y"], 21, 16100.0, 21)
    assert asked[0]["page[offset]"] == "600" and asked[0]["page[limit]"] == "300"
    assert "energy_ev: start.beamline_attenuators.energy_eV" in asked[0]["select_metadata"]
