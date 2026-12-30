"""The data collection login, with a stand-in for the sync-experiment command and the facility API."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from acquire.commissioning import Refused
from acquire.login import Login, environment
from acquire.service import Acquisition

COMMAND = r"""#!/bin/bash
echo "$@" > "$SMI_PROFILE_SOURCE/args"; env > "$SMI_PROFILE_SOURCE/env"
if [[ "$*" == *--unsync* ]]; then echo "Deactivated experiment with data session pass-111111 by someone."; exit; fi
printf 'Welcome to the SMI beamline\n\nYou have 15 minutes to visit this URL\n\nhttps://login.microsoft.com/device\n\nand enter the code:\n\nABCD-1234\n\nWaiting...'
until [ -e "$SMI_PROFILE_SOURCE/signed" ]; do sleep .05; printf .; done; echo; echo
if [ -s "$SMI_PROFILE_SOURCE/signed" ]; then echo 'Traceback (most recent call last):'; cat "$SMI_PROFILE_SOURCE/signed"; exit 1; fi
echo "Deactivated experiment with data session pass-999999 by before."
echo "Activated experiment with data session pass-222222 by someone."
"""


def record(number):
    return dict(proposal_id=number, title=f"T{number}", type="General User", cycles=["2026-3"], instruments=["SMI"],
                users=[dict(first_name="Ann", last_name="Lee", is_pi=True, email="a@b.c", bnl_id="1"), dict(first_name="Bo", last_name="Ek")],
                safs=[dict(saf_id="9", status="APPROVED", instruments=["CMS" if number == "222222" else "SMI"])])


def api(request):
    path = request.url.path.removeprefix("/v1/")
    if path.endswith("/directories"):
        return httpx.Response(200, json=dict(directories=[
            dict(path="/old/2026-2", beamline="SMI", cycle="2026-2"), dict(path="/new/2026-3", beamline="SMI", cycle="2026-3"), dict(path="/x", beamline="CMS")]))
    if path.startswith("proposal/"):
        number = path.split("/")[1]
        return httpx.Response(500) if number == "555555" else httpx.Response(200, json=dict(proposal=record(number)))
    rows = [dict(proposal_id=n, title=f"T{n}") for n in ("111111", "222222", "333333", "444444")]
    return httpx.Response(200, json={
        "proposals/recent/1000": dict(proposals=rows), "facility/nsls2/cycles/current": dict(cycle="2026-3"),
        "facility/nsls2/cycle/2026-3/proposals": dict(proposals=["111111", "222222", "444444", "777777"]),
        "proposals/commissioning": dict(commissioning_proposals=["444444", "555555"])}[path])


@pytest.fixture
def profile(tmp_path, monkeypatch):
    (tmp_path / "pixi.toml").touch()
    (tmp_path / "bin").mkdir()
    script = tmp_path / "bin" / "pixi"
    script.write_text(COMMAND)
    script.chmod(0o755)
    monkeypatch.setenv("SMI_PROFILE_SOURCE", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.setenv("TILED_API_KEY", "secret")
    return tmp_path


async def reach(login, state):
    async with asyncio.timeout(5):
        while login.state["state"] != state:
            await asyncio.sleep(0.02)


def test_the_list_has_this_cycle_and_commissioning_apart():
    choices = asyncio.run(Login(httpx.MockTransport(api)).choices())
    assert [p["id"] for p in choices["proposals"]] == ["111111", "222222"]
    assert [p["id"] for p in choices["commissioning"]] == ["444444", "555555"]
    assert choices["commissioning"][1] == dict(id="555555", title="")  # its record could not be read
    first, second = choices["proposals"]
    assert (first["pi"], first["team"], first["saf_ok"], second["saf_ok"]) == ("Ann Lee", ["Bo Ek"], True, False)
    assert "a@b.c" not in str(choices)


def test_details_have_the_data_folders_of_this_beamline():
    login = Login(httpx.MockTransport(api))
    assert asyncio.run(login.details("111111"))["folders"] == ["/new/2026-3", "/old/2026-2"]
    with pytest.raises(ValueError):
        asyncio.run(login.details("../x"))


def test_code_then_result(profile):
    async def run():
        login = Login()
        login.start(["222222", "111111"])
        await reach(login, "waiting")
        assert (login.state["url"], login.state["code"]) == ("https://login.microsoft.com/device", "ABCD-1234")
        with pytest.raises(Refused, match="under way"):
            login.start(["111111"])
        (profile / "signed").touch()
        await reach(login, "done")
        assert "pass-222222 by someone" in login.state["message"] and "code" not in login.state
    asyncio.run(run())
    args = (profile / "args").read_text()
    assert "--proposals 222222 111111" in args and str(profile / "pixi.toml") in args
    assert "TILED_API_KEY" not in (profile / "env").read_text() and "TILED_API_KEY" not in environment()


def test_a_refusal_is_shown_in_its_own_words(profile):
    async def run():
        login = Login()
        login.start(["222222"])
        await reach(login, "waiting")
        (profile / "signed").write_text("ValueError: You do not have permissions to authorize all proposal IDs: 222222\n")
        await reach(login, "failed")
        assert login.state["message"] == "Not logged in: You do not have permissions to authorize all proposal IDs: 222222"
    asyncio.run(run())


def test_cancel_and_log_out(profile):
    async def run():
        login = Login()
        login.start(["222222"])
        await reach(login, "waiting")
        login.cancel()
        await login.task
        assert login.state["state"] == "cancelled" and login.process.returncode
        with pytest.raises(Refused, match="too late"):
            login.cancel()
        login.start()
        await reach(login, "done")
        assert login.state["message"].startswith("Deactivated")
    asyncio.run(run())


def test_nothing_starts_without_the_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("SMI_PROFILE_SOURCE", str(tmp_path))
    with pytest.raises(Refused, match="SMI_PROFILE_SOURCE"):
        Login().start(["111111"])


@pytest.mark.parametrize("body, status, scan, reason", [
    (dict(proposals=[]), {}, None, "between one and 20"), (dict(proposals=["12345"]), {}, None, "between one and 20"),
    (dict(proposals=["111111", "111111"]), {}, None, "between one and 20"),
    (dict(proposals=["111111", "-b evil"]), {}, None, "between one and 20"),
    (dict(proposals=["111111"]), dict(manager_state="executing_queue"), None, "running"),
    (dict(proposals=["111111"]), dict(queue_autostart_enabled=True, items_in_queue=2), None, "running"),
    (dict(proposals=["111111"]), {}, dict(plan="count"), "running"), (dict(logout=True), {}, dict(plan="count"), "running"),
    (dict(proposals=["111111", "444444"]), {}, None, "alone"), (dict(proposals=["333333"]), {}, None, "not valid"),
])
def test_what_cannot_work_is_refused_before_anyone_signs_in(body, status, scan, reason):
    acquire = service(status, scan)
    with pytest.raises(Refused, match=reason):
        asyncio.run(acquire.post("login", body))
    assert not acquire.login.started


def service(status, scan=None):
    acquire = Acquisition(type("Backend", (), dict(controls=None, get=AsyncMock(return_value=status)))(), {})
    acquire.beamline_state = AsyncMock(return_value=dict(scan=scan))
    acquire.login = Login(httpx.MockTransport(api))
    acquire.login.started = []
    acquire.login.start = acquire.login.started.append

    async def check(sessions):
        bad = {"pass-333333"}
        return {s: dict(ok=False, exists=True, elsewhere=s in bad, reason="is not valid in the present cycle" if s in bad
                        else "is not open to the present login") for s in sessions}
    acquire.access = type("Access", (), dict(check=staticmethod(check)))()
    return acquire


def test_who_is_logged_in_now_does_not_matter_for_the_next_login():
    acquire = service({})
    asyncio.run(acquire.post("login", dict(proposals=["222222", "111111"])))
    asyncio.run(acquire.post("login", dict(logout=True)))
    assert acquire.login.started == [["222222", "111111"], []]


def test_a_login_works_while_queueserver_is_down():
    acquire = service({})
    acquire.backend.get.side_effect = OSError
    asyncio.run(acquire.post("login", dict(proposals=["111111"])))
    assert acquire.login.started
