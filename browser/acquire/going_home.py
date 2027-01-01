"""Going home: stop after this film or let the night run, close the photon shutter, bring the bar back, and leave a note that stays
for the next person until it has been read. The note is kept in Redis (db 2) with who and when.
"""

import asyncio
import json
import time

from .beam_setup import who
from . import night_check
from .commissioning import Refused
from .queue_controls import ANY
from .samples import PREFIX

KEY = PREFIX + "handover"  # db 2: {note: {text, who, at, left, steps, read_by, read_at}, history: [...]}
WORDS = {"completed": "done", "measured": "done", "failed": "failed", "stopped": "stopped", "aborted": "stopped", "skipped": "not aligned"}
KEEP = 10
POLL = 3
RETRIES = 6
LIMIT = 14 * 3600


def left_over(samples, fates, waiting):
    """What is still to do on the bars: counts by state, and the names of some that failed or were cut. `samples` are the catalogue's, `fates` {id: {outcome}}."""
    counts, names = {}, {}
    for s in samples:
        if not s.get("holder_id") or (s.get("md") or {}).get("gone"):
            continue
        word = "waiting" if s["id"] in waiting else WORDS.get((fates.get(s["id"]) or {}).get("outcome")) or ("never planned" if s["id"] not in fates else (fates[s["id"]]["outcome"]))
        counts[word] = counts.get(word, 0) + 1
        if word in ("failed", "stopped", "not aligned"):
            names.setdefault(word, []).append(s["name"])
    return dict(counts=counts, names={k: v[:5] for k, v in names.items()})


class Handover:
    """The note for the morning. A new note does not replace one that nobody read: both stay, the newest first."""

    def __init__(self, client):
        self.client = client

    def read(self):
        raw = self.client.get(KEY)
        return json.loads(raw) if raw else {}

    def write(self, data):
        self.client.set(KEY, json.dumps(data))

    def leave(self, text, by, left, steps):
        data = self.read()
        old = [data["note"]] if data.get("note") else []
        data = dict(note=dict(text=text.strip(), who=by, at=time.time(), left=left, steps=steps, read_by=None, read_at=None), history=(old + data.get("history", []))[:KEEP])
        self.write(data)
        return data["note"]

    def update(self, **fields):
        data = self.read()
        if data.get("note"):
            data["note"].update(fields)
            self.write(data)

    def mark_read(self, by):
        data = self.read()
        if data.get("note") and not data["note"].get("read_by"):
            data["note"].update(read_by=by, read_at=time.time())
            self.write(data)
        return data.get("note")


async def state(acq):
    """The note and what going home is doing now. Every window sees the same."""
    note = await asyncio.to_thread(acq.handover().read)
    return dict(note=note.get("note"), unread=len([n for n in [note.get("note"), *note.get("history", [])] if n and not n.get("read_by")]), home=acq.home or None,
                exchanger=bool((await acq.exchange_view()).get("configured")))


async def act(acq, body):
    action = body.get("action")
    if action == "read":
        await asyncio.to_thread(acq.handover().mark_read, await who(acq))
        return await state(acq)
    if action != "go":
        raise Refused("Unknown action")
    if acq.home and acq.home.get("running"):
        raise Refused("Going home is under way already")
    mode, shutter, bar = body.get("stop", "after"), body.get("shutter") is True, body.get("bar") is True
    if mode not in ("after", "run"):
        raise Refused("Choose whether to stop after this film or to let the night run")
    text = str(body.get("note") or "")[:1000]
    by = await who(acq)
    how = body.get("waits") if mode == "run" else None
    if how not in (None, "", "skip", "time", "leave"):
        raise Refused("Choose what the waits for Go do")
    steps = [dict(text="Stop after this film" if mode == "after" else "Let the night run, then stop", done=False)]
    if how in ("skip", "time"):  # nobody will press Go: the waits go, or end by themselves, before anything else
        seconds = body.get("seconds") if isinstance(body.get("seconds"), int) and 60 <= body["seconds"] <= 86400 else 600
        expected = (await acq.backend.read("status")).get("plan_queue_uid")
        done = await night_check.release(acq, expected, how, seconds)
        steps.insert(1, dict(text=done["message"].rstrip("."), done=True))
    elif how == "leave":
        line = (await night_check.waits(acq))["line"]
        steps.insert(1, dict(text=(line.rstrip(".") + ": left as it is") if line else "No waits for Go", done=True))
    steps += [dict(text="Close the photon shutter", done=False)] * shutter + [dict(text="Bring the bar back to its place", done=False)] * bar
    acq.home = dict(running=True, since=time.time(), steps=steps, message="", by=by)
    left = await asyncio.to_thread(acq.samples().read)
    await asyncio.to_thread(acq.handover().leave, text, by, left_over(left["samples"], acq.backend.state.get("fates") or {}, set(acq.backend.state.get("waiting_ids") or [])), [s["text"] for s in steps])
    acq.home_task = asyncio.create_task(run(acq, mode, shutter, bar))
    return await state(acq)


def finish(acq, index, message=""):
    acq.home["steps"][index]["done"] = True
    if message:
        acq.home["steps"][index]["message"] = message


async def run(acq, mode, shutter, bar):
    """In the background, so that it goes on when the window is closed. Each step waits for what must be over before it."""
    steps, home = acq.home["steps"], acq.home
    try:
        if mode == "after" and acq.backend.queue_controls:
            try:
                await acq.backend.queue_controls.run("stop-after", ANY)
            except Exception as exc:
                home["message"] = f"The queue did not stop after this film: {exc}"
        finish(acq, 0)
        deadline = time.monotonic() + LIMIT
        while time.monotonic() < deadline:
            status = await acq.backend.read("status")
            if mode == "after" and (acq.backend.state.get("running_item") or {}).get("waits"):
                try:  # a wait for somebody at a bar's first film: nobody comes, and the queue is meant to stop
                    await acq.controls.go({})
                except Exception:
                    pass
            busy = status.get("running_item_uid") or status.get("manager_state") not in ("idle", None)
            waiting = status.get("items_in_queue", 0) > 0
            if not busy and (mode == "after" or not waiting):
                break
            await asyncio.sleep(POLL)
        else:
            home["message"] = "The queue was still running after 14 hours. Nothing more was done."
            return
        index = sum(s["done"] for s in steps)  # the stop, and the waits that were dealt with when it began
        if shutter:
            try:
                await acq.controls.call("shutter_close_now")
                finish(acq, index)
            except Exception as exc:
                steps[index]["message"] = f"The photon shutter may still be open: {exc}"
            index += 1
        if bar:
            from . import exchanger
            for attempt in range(RETRIES):  # what the exchanger sees of the shutter and the queue is a few seconds old
                try:
                    await exchanger.act(acq, dict(action="return"))
                    finish(acq, index, "The bar is on its way back.")
                    break
                except Exception as exc:
                    steps[index]["message"] = f"The bar was not returned: {exc}"
                    await asyncio.sleep(POLL)
        left = await asyncio.to_thread(acq.samples().read)
        acq.handover().update(left=left_over(left["samples"], acq.backend.state.get("fates") or {}, set(acq.backend.state.get("waiting_ids") or [])),
                              steps=[s["text"] + (" ✓" if s["done"] else f" (not done{': ' + s['message'] if s.get('message') else ''})") for s in steps], finished=time.time())
    except Exception as exc:
        home["message"] = f"Going home stopped: {exc}"
    finally:
        home["running"] = False
