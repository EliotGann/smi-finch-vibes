import asyncio

import httpx
import pytest

from acquire.proposals import ProposalAccess

PROPOSALS = {
    "111111": dict(title="Films", instruments=["SMI"], cycles=["2026-3"]),
    "222222": dict(title="Old", instruments=["SMI"], cycles=["2025-1"]),
    "333333": dict(title="Elsewhere", instruments=["CHX"], cycles=["2026-3"]),
    "444444": dict(title="Commissioning", instruments=["SMI"], cycles=["2023-1"]),
}


class Api:
    def __init__(self, access=None, failures=0):
        self.access = dict(dict(facility_all_access=[], beamline_all_access=[], data_sessions=[]), **(access or {}))
        self.failures, self.asked = failures, []

    def __call__(self, request):
        path = request.url.path.removeprefix("/v1/")
        self.asked.append(path)
        if self.failures:
            self.failures -= 1
            return httpx.Response(500)
        if path.startswith("data-session/"):
            return httpx.Response(200, json=self.access)
        if path.startswith("proposal/"):
            found = PROPOSALS.get(path.split("/")[1])
            return httpx.Response(200, json={"proposal": found}) if found else httpx.Response(404)
        return httpx.Response(200, json=dict(cycle="2026-3", commissioning_proposals=["444444"]))


def check(api, *sessions, user="someone", named=None):
    access = ProposalAccess(lambda: (user, named), httpx.MockTransport(api))
    return asyncio.run(access.check(sessions)), access


def test_each_question_the_switch_asks():
    found, _ = check(Api(dict(data_sessions=["pass-111111", "pass-222222", "pass-333333"])),
                     "pass-111111", "pass-222222", "pass-333333", "pass-444444", "pass-999001")
    assert found["pass-111111"] == dict(ok=True, exists=True, title="Films", reason="", elsewhere=False)
    assert found["pass-222222"]["elsewhere"] and not found["pass-444444"]["elsewhere"]
    assert "present cycle, 2026-3" in found["pass-222222"]["reason"] and "for CHX" in found["pass-333333"]["reason"]
    assert "present login, someone" in found["pass-444444"]["reason"]
    assert found["pass-999001"]["exists"] is False


@pytest.mark.parametrize("access", [dict(facility_all_access=["nsls2"]), dict(beamline_all_access=["smi"])])
def test_staff_may_use_every_proposal_of_the_beamline(access):
    found, _ = check(Api(access), "pass-111111", "pass-444444")
    assert all(v["ok"] for v in found.values())


def test_newer_logins_name_their_proposals():
    staff = Api(dict(facility_all_access=["nsls2"]))
    found, _ = check(staff, "pass-111111", "pass-444444", named=["pass-111111"])
    assert found["pass-111111"]["ok"] and "login of its own" in found["pass-444444"]["reason"]
    found, _ = check(staff, "pass-111111", named=[])
    assert "Log in again" in found["pass-111111"]["reason"]


def test_nobody_logged_in():
    api = Api(dict(facility_all_access=["nsls2"]))
    found, _ = check(api, "pass-111111", user=None)
    assert "nobody" in found["pass-111111"]["reason"] and not any(p.startswith("data-session") for p in api.asked)


def test_a_passing_failure_is_retried_and_a_lasting_one_is_not_a_verdict():
    staff = dict(facility_all_access=["nsls2"])
    assert check(Api(staff, failures=2), "pass-111111")[0]["pass-111111"]["ok"]
    found, access = check(Api(staff, failures=99), "pass-111111")
    assert found["pass-111111"]["exists"] is None and not access.found


def test_answers_are_kept_for_a_while_and_per_login():
    api = Api(dict(facility_all_access=["nsls2"]))
    _, access = check(api, "pass-111111")
    asked = len(api.asked)
    asyncio.run(access.check(["pass-111111"]))
    assert len(api.asked) == asked
    access.login = lambda: ("other", None)
    asyncio.run(access.check(["pass-111111"]))
    assert len(api.asked) > asked
