"""The Note control in a real Firefox: shown only while the recorder is there, a remark that was not recorded stays in the line, a condition stays in view."""

import json
import secrets
import socket
import threading
import time

import uvicorn

from acquire import addresses, notes
from acquire.commissioning import Refused
from acquire.user_controls import UserControls
from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline


class Recorder:
    """The notes IOC and the worker's note_set, as far as Finch can see them."""

    def __init__(self):
        self.here, self.calls, self.failure, self.recent, self.condition = False, [], None, [], ""

    def values(self, table):
        if not self.here:
            return {}
        info = "since 31 Dec 10:25 by AB" if self.condition else ""
        return {"note_beat": time.time(), "note_condition": self.condition, "note_condition_info": info,
                "note_recent": json.dumps(self.recent), "note_pending": float(len(self.recent))}

    async def get(self, path, body=None):
        return dict(status="completed", result=dict(success=self.failure is None, msg=self.failure, return_value="remark accepted"))

    async def post(self, path, body):
        item = body["item"]
        self.calls.append(dict(item["kwargs"], name=item["name"]))
        if self.failure is None and item["kwargs"]["kind"] == "remark":
            self.recent.insert(0, dict(n=len(self.recent) + 1, time=time.time(), who=item["kwargs"]["who"], text=item["kwargs"]["text"]))
        if self.failure is None and item["kwargs"]["kind"] == "condition":
            self.condition = item["kwargs"]["text"]
        return dict(task_uid="t")


def test_note_control(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    app.state.acquisition = acq = beamline.service
    recorder = Recorder()
    acq.controls = UserControls(acq.backend, recorder.get, recorder.post)
    beamline.allowed["functions/allowed"] = {"functions_allowed": {"note_set": {}, "note_status": {}}}
    monkeypatch.setattr(addresses.BOOK, "table", {"note_beat": "sim:beat"})
    monkeypatch.setattr(notes, "read_values", recorder.values)

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text, dialog=False):
        find = "const b=[...document.querySelectorAll('button')].find(b => (b.textContent.trim().startsWith(arguments[0]) || b.getAttribute('aria-label')?.startsWith(arguments[0])) && !b.disabled && b.offsetParent);"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)
        if dialog:
            until(asked)
            firefox("AcceptAlert", {})

    def asked():
        try:
            return bool(firefox("GetAlertText", {})["value"])
        except AssertionError:
            return False

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def has_button(text):
        return js("return [...document.querySelectorAll('.note-button')].some(b => b.getAttribute('aria-label').startsWith(arguments[0]))", text)

    def fill(label, value):
        js("""const n = document.querySelector(`[aria-label="${arguments[0]}"]`);
            Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(n, arguments[1]);
            n.dispatchEvent(new Event('input', { bubbles: true }))""", label, value)

    def field(label):
        return js("return document.querySelector(`[aria-label=\"${arguments[0]}\"]`).value", label)

    def disabled(text):
        return js("return [...document.querySelectorAll('.note-panel button')].find(b => b.textContent === arguments[0]).disabled", text)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1440, height=1000))
        firefox("Navigate", {"url": f"{home}?window=control"})
        until(lambda: shows("Cameras and sample position"))
        time.sleep(4)
        assert not js("return document.querySelectorAll('.note-box').length")  # no recorder: not shown to a user
        press("Staff tools", dialog=True)
        until(lambda: has_button("Note"))
        press("Note")
        until(lambda: shows("Notes are off. The notes recorder does not answer."))
        assert not js("return document.querySelectorAll('.note-panel input').length")
        press("Hide staff tools")
        until(lambda: not js("return document.querySelectorAll('.note-box').length"))

        recorder.here = True
        until(lambda: has_button("Note. No condition"))
        press("Note")
        until(lambda: shows("Kept once, with the time and your name, with the next scan."))
        assert disabled("Send") and disabled("Set") and disabled("End")

        fill("Remark", "the film delaminated now")
        press("Send")
        until(lambda: shows("Recorded."))
        assert recorder.calls == [dict(name="note_set", text="the film delaminated now", kind="remark", who="someone")]
        assert field("Remark") == ""
        until(lambda: shows("the film delaminated now") and shows("someone"))

        recorder.failure = "ValueError: the notes IOC is away, nothing was recorded"
        fill("Remark", "-0.5 V now")
        press("Send")
        until(lambda: shows("The notes recorder is away, so nothing was recorded. Your text is still in the line."))
        assert field("Remark") == "-0.5 V now" and not shows("Recorded.")
        recorder.failure = None

        fill("Remark", "x" * 401)
        until(lambda: shows("Too long by 1 letter"))
        assert disabled("Send")
        fill("Remark", "")

        fill("Condition", "-0.5 V")
        press("Set")
        until(lambda: has_button("Note. Condition: -0.5 V"))
        assert recorder.calls[-1] == dict(name="note_set", text="-0.5 V", kind="condition", who="someone")
        until(lambda: shows("Condition since 31 Dec 10:25 by AB."))
        press("End")
        until(lambda: has_button("Note. No condition"))
        assert recorder.calls[-1]["text"] == "" and recorder.calls[-1]["kind"] == "condition"

        # the recorder goes away while somebody is typing: the text is not taken from them
        fill("Remark", "syringe pump started")
        recorder.here = False
        until(lambda: shows("Notes are off. The notes recorder does not answer."))
        assert field("Remark") == "syringe pump started" and disabled("Send")
