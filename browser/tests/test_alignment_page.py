"""The Alignment page in a real Firefox: a scan is read, a position of its analysis chosen, and the stage moved only by a press."""

import json
import secrets
import socket
import threading
from types import SimpleNamespace

import uvicorn

from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline

RESULT = dict(version=1, updated="2026-12-30T21:00:00Z", uid="u1", scan_id=7, sample_name="alignment", result=dict(
    motor="piezo_y", detector="pin_diode", profile_kind="edge", model_name="erf", fit_success=True, cen=-340.0 + 25, peak=None, com=None,
    x=[-440.0 + 10 * i for i in range(21)], y=[(1 + (i - 12) / (1 + abs(i - 12))) * 1e5 for i in range(21)], yerr=[300.0] * 21))


def test_alignment_page(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    app.state.acquisition = beamline.service
    tree = beamline.allowed["devices/allowed"]["devices_allowed"]
    tree.update({n: {"is_movable": False} for n in ("pin_diode", "xbpm2", "xbpm3")} | {"cslit.h": {"is_movable": True}})
    beamline.allowed["plans/allowed"]["plans_allowed"].update({p: {"name": p} for p in ("scan", "rel_scan")})
    published, direct, old = {}, {}, beamline.service.store.read
    beamline.service.store = SimpleNamespace(read=lambda db, *keys: [
        published.get(k) if k.startswith("swaxsconfig:") else direct.get(k) if k.startswith("swaxsstatus:direct") else old(db, k)[0] for k in keys])

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text):
        find = "const b=[...document.querySelectorAll('button')].find(b => b.textContent.trim().startsWith(arguments[0]) && !b.disabled);"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1400, height=1000))
        firefox("Navigate", {"url": f"{home}?window=control"})
        until(lambda: shows("Cameras and sample position"))
        press("Alignment")
        until(lambda: shows("Nothing has been published so far"))
        until(lambda: js("return [...document.querySelectorAll('[aria-label=\"Motor to scan\"] option')].map(o => o.textContent)")[:2] == ["Fine stage X", "Fine stage Y"])
        assert not shows("cslit")  # slits are for staff tools

        published["swaxsconfig:alignment.pf.latest"] = RESULT
        until(lambda: shows("Scan 7 · Fine stage Y read by Pin diode"))
        assert js("return document.querySelectorAll('.peak-plot circle').length") == 21
        assert js("return [...document.querySelectorAll('.peak-view button')].find(b => b.textContent.startsWith('Peak')).disabled")
        sent = len(beamline.sent)
        press("Edge")
        until(lambda: shows("Move to the edge"))
        assert len(beamline.sent) == sent  # nothing moves before the press
        press("Move to the edge")
        until(lambda: len(beamline.sent) > sent)
        assert (beamline.sent[-1]["name"], beamline.sent[-1]["args"]) == ("mv", ["sample_piezo_y", -315.0])

        click = """const svg=document.querySelector('.peak-plot svg'), r=svg.getBoundingClientRect();
            setTimeout(() => svg.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: r.left + r.width / 2, clientY: r.top + 100})));"""
        until(lambda: js(click) or shows("Move to this position"))
        press("Scan again from here")
        until(lambda: shows("Starts by moving Fine stage Y to"))
        press("Add to the queue")
        until(lambda: beamline.posted and beamline.posted[-1] == "queue/item/add/batch")
        assert [i["name"] for i in beamline.batch] == ["mv", "rel_scan"] and beamline.batch[1]["args"][:2] == [["pin_diode"], "sample_piezo_y"]

        direct["swaxsstatus:direct_beam"] = dict(active=True)
        until(lambda: shows("The direct beam is on"))
        assert js("return [...document.querySelectorAll('[aria-label=\"What to read\"] option')].filter(o => o.disabled).map(o => o.value)") == ["saxs", "waxs"]

        # What the browser kept must never leave the window blank: first a half finished custom scan, then nonsense.
        kept = '[{"type":"energy","params":{"settle":2,"flux_reseek":false,"grid":{"boundaries":[7000,7100],"steps":"1"}}}]'
        for axes, found in ((kept, "Compose acquisition"), ('[{"type":"energy","params":{}}]', "This page has a problem")):
            js("localStorage.setItem('smi.custom.step', '2'); localStorage.setItem('smi.custom.axes', arguments[0]); setTimeout(() => location.reload())", axes)
            threading.Event().wait(1)
            until(lambda: shows("Nothing is running or waiting") or shows("Show the queue"))
            press("Experiment")
            until(lambda: shows(found) or js("return [...document.querySelectorAll('legend')].some(l => l.textContent === arguments[0])", found))
