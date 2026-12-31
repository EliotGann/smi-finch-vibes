"""Notes for the scans: a condition (true now, until changed) and remarks (once). The worker records them through a small IOC.

Finch reads the IOC's live values and never writes them. Text goes only through the worker's note_set.
"""

import asyncio
import json
import math
import time

from epics import ca, caget_many

from .addresses import BOOK, NOTES
from .beamline_status import login_records
from .commissioning import Refused, Rejected
from .readbacks import number

LIMITS = dict(remark=400, condition=200)  # bytes of UTF-8
ALIVE_S = 30  # the IOC's clock changes every 10 s
ALIGNING = ("align", "setup", "quickalign", "camera_snapshot")  # runs that only prepare the measurement: they do not take the waiting remarks
MEASURING = ("acquire_from_spec", "count")


def text_of(raw):
    """A character waveform, however it arrives: bytes up to the first NUL, read as UTF-8."""
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw.split("\0", 1)[0]
    try:
        data = bytes(int(v) & 255 for v in (raw if hasattr(raw, "__iter__") else [raw]))
    except (TypeError, ValueError, OverflowError):
        return None
    return data.split(b"\0", 1)[0].decode("utf-8", "replace")


def read_values(addresses):
    """Blocking. Whole waveforms, not the first element that the other status readings take."""
    ca.use_initial_context()
    names = [n for n in NOTES if addresses.get(n)]
    values = caget_many([addresses[n] for n in names], as_string=False, count=None, connection_timeout=0.7, timeout=0.5)
    return dict(zip(names, values, strict=True))


def remark(raw):
    n, at = raw.get("n"), raw.get("time", raw.get("t"))  # the IOC's list says t, the worker's says time
    if not (isinstance(raw.get("text"), str) and isinstance(n, int) and isinstance(at, (int, float)) and math.isfinite(at)):
        raise ValueError("not a remark")
    return dict(n=n, time=at, who=str(raw.get("who") or ""), text=raw["text"])


def recent_of(text):
    """The remarks, newest first, or None when the text is not a list of them (for instance because it was cut)."""
    try:
        found = json.loads(text) if text else []
        return [remark(r) for r in found] if isinstance(found, list) else None
    except (ValueError, TypeError, AttributeError):
        return None


def snapshot(raw, now):
    """What the IOC says, or None when it is away: its clock is not recent."""
    beat = number(raw.get("note_beat"))
    if beat is None or abs(now - beat) > ALIVE_S:
        return None
    pending = number(raw.get("note_pending"))
    return dict(condition=text_of(raw.get("note_condition")) or "", info=text_of(raw.get("note_condition_info")) or "",
                recent=recent_of(text_of(raw.get("note_recent"))), pending=None if pending is None else int(pending))


def keeps(state):
    """Where a remark typed now goes. A measurement scan records it itself; with nothing running, or only an alignment or setup run, it waits for the next one."""
    item = state.get("running_item")
    if not state.get("connected"):
        return "either"
    if not item:
        return "next" if state.get("re") in (None, "idle") else "either"  # a run of the console is not in the queue
    name = str(item.get("name"))
    if not item.get("data") or name.startswith(ALIGNING):
        return "next"
    return "scan" if name in MEASURING else "either"


def explain(message):
    if "nothing was recorded" in message:
        return "The notes recorder is away, so nothing was recorded"
    if "has not finished" in message:
        return "No answer yet, so it is not known whether this was recorded. Look at the last remarks before you send it again"
    return f"Not recorded: {message}"


class Notes:
    def __init__(self, acquisition):
        self.acq, self.lock = acquisition, asyncio.Lock()
        self.live, self.read_at = None, -math.inf
        self.offers, self.offers_at = None, -math.inf  # whether the worker has note_set: True, False, or None when unknown
        self.listed, self.listed_at = None, -math.inf

    async def worker_offers(self):
        if time.monotonic() - self.offers_at > 30:
            try:
                allowed = (await self.acq.backend.read("functions/allowed")).get("functions_allowed")
                self.offers = "note_set" in allowed if isinstance(allowed, dict) else None
            except Exception:
                self.offers = None
            self.offers_at = time.monotonic()
        return self.offers

    async def look(self):
        """The IOC's values, read at most every 2 s, or every 10 s while it is away."""
        async with self.lock:
            if time.monotonic() - self.read_at >= (2 if self.live else 10):
                try:
                    self.live = await asyncio.to_thread(lambda: snapshot(read_values(BOOK.load()), time.time()))
                except Exception:
                    self.live = None
                self.read_at = time.monotonic()
            return self.live

    async def from_worker(self):
        """The remarks as the worker lists them, when the waveform could not be read as a list."""
        if time.monotonic() - self.listed_at > 10:
            try:
                found = ((await self.acq.controls.call("note_status", timeout=10)) or {}).get("recent")
                self.listed = [remark(r) for r in found]
            except Exception:
                self.listed = None
            self.listed_at = time.monotonic()
        return self.listed

    async def state(self):
        offers, live = await self.worker_offers(), await self.look()
        recent = live and live["recent"]
        if live and recent is None and offers and self.acq.controls:
            recent = await self.from_worker()
        return dict(
            set_up=bool(BOOK.get("note_beat")), ioc=live is not None, worker=offers,
            usable=live is not None and offers is not False and bool(self.acq.controls),
            condition=live and live["condition"] and dict(text=live["condition"], info=live["info"]) or None,
            recent=recent, recent_unreadable=bool(live) and recent is None, pending=live and live["pending"],
            keeps=keeps(self.acq.backend.state), limits=LIMITS)

    async def send(self, body):
        kind, text = body.get("kind", "remark"), body.get("text")
        if kind not in LIMITS or not isinstance(text, str) or "\0" in text:
            raise Refused("Choose a remark or a condition, and type its text")
        text = text.strip()
        if not text and kind == "remark":
            raise Refused("Type the remark first")
        if len(text.encode()) > LIMITS[kind]:
            raise Refused(f"Too long: a {kind} can have at most {LIMITS[kind]} letters (fewer with accents or symbols)")
        if not self.acq.controls:
            raise Refused("Notes need the connection to the queue, so nothing was recorded")
        if await self.worker_offers() is False:
            raise Refused("This beamline's worker cannot take notes yet, so nothing was recorded")
        try:
            who = (await asyncio.to_thread(login_records, self.acq.store, "username"))[0]
        except Exception:
            who = None  # recorded without a name rather than not at all
        try:
            reply = await self.acq.controls.call("note_set", timeout=20, text=text, kind=kind, who=who if isinstance(who, str) else "")
        except (Refused, Rejected) as exc:
            raise Refused(explain(str(exc))) from None
        self.read_at = -math.inf
        return dict(message=str(reply or "")[:200], cut="cut" in str(reply))
