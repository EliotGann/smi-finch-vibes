"""The sample exchanger as Finch sees it: its readings (read only), what to tell users about them, the notes kept in Redis, and the refusals before a command.

The commands are the worker's plans and functions (`exchange_holder`, `return_holder`, `exchange_hold`, ...). The readings come from the
address table (neutral names, see addresses.py); without them the page says so to staff and users do not see it.
"""

import asyncio
import json
import time

from . import readbacks
from .addresses import BOOK, EXCHANGER
from .samples import PREFIX

PLACES, COLUMNS = 8, 2  # four rows of two, row 0 on top; place 1 is row 0 column 0
NOTES = PREFIX + "exchanger_notes"  # db 2: {stage: {by, at}, vented_at, homing: {pending, since, by, at}, now: {...}}
MOVING = ("loading", "returning", "held")
STOPPED = ("aborted", "fault")
EXCHANGE_PLANS = ("exchange_holder", "return_holder")  # the only plans an exchange may start while nothing moves
SECONDS = 180  # what a plan with one exchange is counted as in the queue

# key, what is going on in words, seconds of the real sequence, the part of an exchange, words the controller may use for it
STEPS = (
    ("prepare", "Bringing the stages and the arc to their exchange positions", 20, "prepare", ("prepar", "exchange position")),
    ("return_under", "Moving the arm under the stage", 15, "return", ("move back", "back arm")),
    ("return_take", "Taking the bar off the stage", 15, "return", ("retrieve",)),
    ("return_put", "Putting the bar back in its place", 15, "return", ("put it back", "garage")),
    ("pick", "Picking the bar up from its place", 15, "load", ("pickup", "pick up", "picked")),
    ("over", "Moving the arm over the stage", 15, "load", ("over the",)),
    ("enable", "Handing the stage motors to the exchanger", 5, "load", ("enable",)),
    ("home", "Homing the stage motors", 25, "load", ("home", "homing")),
    ("place", "Putting the bar on the stage", 15, "load", ("place",)),
    ("fold", "Folding the arm away", 15, "load", ("fold",)),
    ("release", "Checking the stage and handing everything back", 10, "finish", ("check", "releas", "hand")),
)
# The order in which the controller's words are tried: "put it back on garage" must not be taken for "place".
TRY = ("return_put", "return_take", "return_under", "fold", "pick", "enable", "home", "over", "place", "prepare", "release")
TRUE = {"1", "true", "yes", "on", "safe", "ready", "homed", "ok", "high"}
FALSE = {"0", "false", "no", "off", "not safe", "not ready", "unsafe", "low"}


def step_key(text):
    """Which step of the sequence the controller's words describe, or None."""
    words = str(text or "").lower()
    found = {key: any(w in words for w in match) for key, _, _, _, match in STEPS}
    return next((k for k in TRY if found[k]), None)


def flag(raw):
    text = str(raw).strip().lower() if raw is not None else ""
    return True if text in TRUE else False if text in FALSE else None


def number(raw):
    value = readbacks.number(raw)
    return None if value is None else int(value) if float(value).is_integer() else value


def place_of(slot):
    """Row and column (from 0) of a place from 1 to 8."""
    return divmod(slot - 1, COLUMNS)


def read():
    """What the exchanger says now, from the address table. None when no address is known."""
    names = {name: BOOK.get(name) for name in EXCHANGER}
    if not names["exchanger_state"]:
        return None
    raw = readbacks.read_many(names)
    state = (raw["exchanger_state"] or "").strip().lower() or None
    slots = {}
    for n in range(1, PLACES + 1):
        text = (raw[f"exchanger_slot_{n}"] or "").strip().lower()
        slots[n] = "full" if text in ("full", "1", "occupied") else "empty" if text in ("empty", "0", "free") else "unknown"
    gripper = (raw["exchanger_gripper"] or "").strip().lower()
    result = str(raw["exchanger_result"] or "").strip()
    count, _, rest = result.partition(" ")
    return dict(
        state=state, step=(raw["exchanger_step"] or "").strip(), progress=number(raw["exchanger_progress"]),
        slot=number(raw["exchanger_slot"]),  # 0 is empty, None unknown
        gripper=None if gripper in ("", "unknown") else 0 if gripper in ("empty", "0") else number(gripper),
        slots=slots, safe=flag(raw["exchanger_safe"]), ready=flag(raw["exchanger_ready"]), why_not=(raw["exchanger_why_not"] or "").strip(),
        control=flag(raw["exchanger_control"]), homed=flag(raw["exchanger_homed"]),
        result=dict(count=count, ok=rest.strip().lower().startswith(("ok", "done")), reason=rest.partition(":")[2].strip()) if result else None)


class Notes:
    """What staff said and what was seen, kept in Redis so that every window and every restart agrees."""

    def __init__(self, client):
        self.client = client

    def read(self):
        raw = self.client.get(NOTES)
        return json.loads(raw) if raw else {}

    def edit(self, change):
        notes = self.read()
        change(notes)
        self.client.set(NOTES, json.dumps(notes))
        return notes

    def watch_chamber(self, state):
        """A venting makes the confirmation about the stage void."""
        if state in ("venting", "vented") and not self.read().get("vented_since"):
            self.edit(lambda n: n.update(vented_since=time.time(), vented_at=time.time()))
        elif state == "pumped" and self.read().get("vented_since"):
            self.edit(lambda n: n.pop("vented_since", None))

    def confirm_stage(self, by):
        return self.edit(lambda n: n.update(stage=dict(by=by, at=time.time())))

    def set_now(self, record):
        self.edit(lambda n: n.update(now=record) if record else n.pop("now", None))


def stage_confirmed(notes):
    """The confirmation that no special stage is installed holds until the chamber was vented after it."""
    stage = notes.get("stage")
    return bool(stage) and not (notes.get("vented_at") and notes["vented_at"] > stage["at"]) and not notes.get("vented_since")


def time_words(seconds):
    if seconds < 10:
        return "a few seconds left"
    if seconds < 60:
        return "less than a minute left"
    minutes = round(seconds / 60)
    return "about 1 minute left" if minutes <= 1 else f"about {minutes} minutes left"


class Tracker:
    """The progress of one exchange over the whole of it, never going back, and the time left."""

    def __init__(self):
        self.key = self.fraction = self.started = self.step_since = self.step = None

    def update(self, reading, phases, now=None):
        now = time.time() if now is None else now
        moving = reading["state"] in MOVING
        if not moving and reading["state"] not in STOPPED:
            self.key = self.fraction = self.started = None
            return None
        if self.started is None:
            self.started, self.fraction = now, 0.0
        step = step_key(reading["step"])
        if step != self.step:
            self.step, self.step_since = step, now
        order = [s for s in STEPS if s[3] in phases]
        total = sum(s[2] for s in order) or 1
        guess = 0.0
        if step in {s[0] for s in order}:
            before = sum(s[2] for s in order[:[s[0] for s in order].index(step)])
            weight = next(s[2] for s in order if s[0] == step)
            guess = (before + min(0.9, (now - self.step_since) / weight) * weight) / total
        fraction = reading["progress"] / 100 if isinstance(reading["progress"], (int, float)) and 0 <= reading["progress"] <= 100 else guess
        self.fraction = min(0.99, max(self.fraction or 0.0, fraction))
        elapsed = now - self.started
        left = elapsed * (1 - self.fraction) / self.fraction if elapsed > 15 and self.fraction >= 0.1 else total * (1 - self.fraction)
        half = sum(s[2] for s in order if s[3] in ("prepare", "return")) / total if {"return", "load"} <= phases else None
        return dict(fraction=self.fraction, left=left, left_words=time_words(left), half=half, total=total)


def holders_by_place(catalogue):
    return {h["place"]: h for h in (catalogue or {}).get("holders", []) if h.get("place")}


def name_of(catalogue, holder_id, fallback="a bar"):
    return next((h["name"] for h in (catalogue or {}).get("holders", []) if h["id"] == holder_id), fallback)


def where_is_it(reading, catalogue):
    """What is known about the bar, in words: after a fault this is what staff want first."""
    here = holders_by_place(catalogue)
    gripper, slot = reading["gripper"], reading["slot"]
    held = None if gripper in (None, 0) else (here.get(gripper) or {}).get("name") or f"the bar of place {gripper}"
    parts = []
    if gripper is None:
        parts.append("Nobody knows whether the gripper holds a bar")
    elif held:
        parts.append(f"{held} is in the gripper")
    if slot is None:
        parts.append("Nobody knows which bar is on the stage")
    elif slot == 0:
        parts.append("The stage is empty")
    elif slot:
        parts.append(f"{(here.get(slot) or {}).get('name') or f'The bar of place {slot}'} is on the stage")
    return ". ".join(parts)


def mismatches(reading, catalogue, on_stage_place):
    """Places where the exchanger and the sample list disagree."""
    found = []
    for n, holder in ((n, holders_by_place(catalogue).get(n)) for n in range(1, PLACES + 1)):
        seen = reading["slots"][n]
        if holder and seen == "empty" and n != on_stage_place and reading["gripper"] != n:
            found.append(f"Place {n} looks empty to the exchanger, but {holder['name']} is kept there. Look in the garage, or take the bar out of this place")
        elif not holder and seen == "full":
            found.append(f"Place {n} holds something, but no bar is kept in it. Choose the bar for this place")
    return found


def view(reading, catalogue, notes, running=None, tracker=None, started=None, now=None):
    """Everything the page and the banner need. `running` is the exchange_holder item of the queue, if one runs; `started` what Finch sent."""
    if reading is None:
        return dict(configured=False)
    by_place, mounted = holders_by_place(catalogue), (catalogue or {}).get("mounted")
    on_stage = next((h for h in (catalogue or {}).get("holders", []) if h["id"] == mounted), None)
    state, slot = reading["state"], reading["slot"]
    moving, stopped = state in MOVING, state in STOPPED
    record = notes.get("now") or {}
    out = dict(configured=True, state=state, slot=slot, gripper=reading["gripper"], homed=reading["homed"], result=reading["result"],
               stage_confirmed=stage_confirmed(notes), stage=notes.get("stage"), homing=(catalogue or {}).get("homing"), mounted=mounted,
               places=[dict(place=n, row=place_of(n)[0], column=place_of(n)[1], seen=reading["slots"][n], holder_id=(by_place.get(n) or {}).get("id"),
                            on_stage=n == slot) for n in range(1, PLACES + 1)])
    out["mismatches"] = mismatches(reading, catalogue, slot)
    if tracker and not (moving or stopped):
        tracker.update(reading, set(), now)  # idle: the next exchange starts at 0
    if moving or stopped:
        back_id, to_id = record.get("back"), record.get("to") or (running or {}).get("holder_id")
        back, coming = name_of(catalogue, back_id) if back_id else None, name_of(catalogue, to_id) if to_id else None
        # An exchange returns the bar that is on the stage, then loads the next one; a plain return does not load.
        phases = {"prepare", "finish"} | ({"return"} if back_id or state == "returning" or reading["slot"] and not record.get("only_return") else set()) \
            | (set() if record.get("only_return") else {"load"})
        progress = tracker.update(reading, phases, now) if tracker else None
        step = step_key(reading["step"])
        words = next((s[1] for s in STEPS if s[0] == step), reading["step"] or "Working")
        title = "The sample exchanger is changing the bar" if {"load", "return"} <= phases else "The sample exchanger is " + ("returning" if "return" in phases else "loading") + " the bar"
        if stopped:
            title = title.replace("is changing", "stopped while changing").replace("is returning", "stopped while returning").replace("is loading", "stopped while loading")
        if back and coming:
            title += f": {back} goes back, {coming} comes"
        elif back:
            title += f": {back} goes back"
        elif coming:
            title += f": {coming} comes"
        sentence = {"held": "Paused. Press Resume to go on, or Stop.", "aborted": "Stopped. Nothing moves until staff have looked at it.",
                    "fault": f"Something went wrong: {(reading['result'] or {}).get('reason') or 'the exchanger stopped'}."}.get(state, f"{words}…")
        out["exchange"] = dict(title=title, sentence=sentence, back=back, coming=coming, step=step, step_words=words, progress=progress, held=state == "held", stopped=stopped,
                               known=where_is_it(reading, catalogue) if stopped else "",
                               owns="The stages and the WAXS arc belong to the exchanger until it is done.")
    out["safe"] = safe_sentence(reading, catalogue, notes, on_stage, out)
    return out


def safe_sentence(reading, catalogue, notes, on_stage, summary):
    """'Safe to run: Bar 3 is on the stage.' or the first reason why not, in plain words."""
    state, slot = reading["state"], reading["slot"]
    if state is None:
        return dict(ok=False, text="Not safe to run: the sample exchanger cannot be read.")
    if state in MOVING:
        return dict(ok=False, text="Not safe to run: the sample exchanger is moving.")
    if state in STOPPED:
        return dict(ok=False, text="Not safe to run: the sample exchanger stopped. Ask staff.")
    if reading["control"]:
        return dict(ok=False, text="Not safe to run: the sample exchanger still has control of the stages.")
    if reading["safe"] is False:
        return dict(ok=False, text=f"Not safe to run: {reading['why_not'] or 'the arm may still reach the stage'}.")
    if slot is None:
        return dict(ok=False, text="Not safe to run: nobody knows which bar is on the stage. Ask staff.")
    if slot == 0:
        return dict(ok=True, text="Safe to run, but no bar is on the stage. Load one.")
    here = holders_by_place(catalogue).get(slot)
    if here and on_stage and here["id"] != on_stage["id"]:
        return dict(ok=False, text=f"Not safe to run: the exchanger says place {slot} ({here['name']}) is on the stage, but the sample list has {on_stage['name']} there. Ask staff.")
    if not here:
        return dict(ok=False, text=f"Not safe to run: place {slot} is on the stage, but no bar is kept in it. Choose the bar for this place.")
    if reading["gripper"] is None:
        return dict(ok=True, text=f"Safe to run: {here['name']} is on the stage. Whether the gripper holds a bar is not known: ask staff.")
    if summary.get("homing", {}) and summary["homing"].get("pending"):
        return dict(ok=True, text=f"Safe to run: {here['name']} is on the stage. The stage motors were not homed after loading by hand: ask staff.")
    return dict(ok=True, text=f"Safe to run: {here['name']} is on the stage.")


def blocker(summary):
    """Why nothing may be moved by anybody else now, or ''."""
    if not summary.get("configured"):
        return ""
    if summary.get("exchange"):
        e = summary["exchange"]
        return (f"{e['title']}. {e['owns']}".strip() if not e["stopped"] else f"The sample exchanger stopped, and the stages and the WAXS arc are still its. Ask staff.")
    return ""


def preflight(summary, status, queue_idle, holder=None):
    """The first reason why a bar may not be loaded now, in plain words. '' when it may."""
    if not summary.get("configured"):
        return "The sample exchanger is not set up here."
    state = summary["state"]
    if state in STOPPED:
        return "The sample exchanger stopped. Ask staff."
    if summary.get("exchange"):
        return "The sample exchanger is moving."
    if state is None:
        return "The sample exchanger cannot be read."
    if not summary["stage_confirmed"]:
        return "Confirm first that no special stage is on the sample stage and the nanopositioner is in place."
    chamber = (status.get("chamber") or {}).get("state")
    if chamber != "pumped":
        return f"The sample chamber must be pumped first (it is {chamber or 'unknown'})."
    if status.get("scan") or not queue_idle:
        return "A scan or the queue is running. Wait until it has finished."
    shutters = status.get("shutters") or {}
    if shutters.get("photon") != "closed":
        return "The photon shutter must be closed first."
    if shutters.get("fast") == "open":
        return "The fast shutter must be closed first."
    if (status.get("direct_beam") or {}).get("active"):
        return "The fast shutter is held open by hand. Close it first."
    return ""


async def state(acq):
    """The page: the view, and why each command is not possible now."""
    status = await acq.beamline_state(max_age=2)
    view = await acq.exchange_view(status)
    if not view.get("configured"):
        return view
    catalogue = acq.samples().read()
    idle = acq.backend.state.get("idle") is not False
    why = preflight(view, status, idle)
    return dict(view, why_not_load=why, why_not_return=why or ("" if view.get("slot") else "No bar is on the stage." if view.get("slot") == 0 else "Nobody knows which bar is on the stage."),
                holders=[dict(id=h["id"], name=h["name"], place=h.get("place")) for h in catalogue.get("holders", [])])


async def act(acq, body):
    """The commands. A command that is not possible is refused with the reason, and nothing is sent."""
    from .beam_setup import who
    from .commissioning import Refused
    action = body.get("action")
    if action == "stage_ok":
        if body.get("confirmed") is not True:
            raise Refused("Confirm first")
        await asyncio.to_thread(acq.exchange_notes().confirm_stage, await who(acq))
        acq.exchange_time = -float("inf")
        return dict(message="Thank you. This holds until the chamber is vented.")
    if action == "homed":
        await asyncio.to_thread(acq.samples().edit, dict(op="homing", done=body.get("done") is True, by=await who(acq)))
        acq.beamline_time = acq.exchange_time = -float("inf")
        return dict(message="Noted.")
    if action in ("hold", "resume", "abort", "recover"):
        if acq.controls is None:
            raise Refused("Functions of the worker cannot be called from here")
        await acq.controls.call(f"exchange_{action}")
        acq.exchange_time = -float("inf")
        return dict(message={"hold": "Paused.", "resume": "Going on.", "abort": "Stopped.", "recover": "The arm is being brought home."}[action])
    if action not in ("load", "return"):
        raise Refused("Unknown exchanger action")
    view = await state(acq)
    if view.get("why_not_load") or (action == "return" and view.get("why_not_return")):
        raise Refused(view["why_not_load"] or view["why_not_return"])
    catalogue, notes = acq.samples().read(), acq.exchange_notes()
    mounted, slot = catalogue.get("mounted"), view.get("slot")
    by_place = holders_by_place(catalogue)
    record = dict(at=time.time(), by=await who(acq), back=(by_place.get(slot) or {}).get("id") or mounted if slot != 0 else None)
    if action == "load":
        holder = next((h for h in catalogue["holders"] if h["id"] == body.get("holder_id")), None)
        if not holder:
            raise Refused("This bar is no longer in the list")
        if not holder.get("place"):
            raise Refused(f"{holder['name']} is in no place of the exchanger. Choose its place first")
        if holder["id"] == mounted and slot == holder["place"]:
            raise Refused(f"{holder['name']} is on the stage already")
        if record["back"] and not by_place.get(slot) and not next((h for h in catalogue["holders"] if h["id"] == record["back"] and h.get("place")), None):
            raise Refused("The bar on the stage has no place to go back to. Give it a place, or return it by hand")
        record["to"] = holder["id"]
        await asyncio.to_thread(notes.set_now, record)
        try:
            await acq.backend.controls.submit_named("exchange_holder", [holder["id"]], value=holder["name"])
        except Exception:
            await asyncio.to_thread(notes.set_now, None)
            raise
    else:
        await asyncio.to_thread(notes.set_now, dict(record, only_return=True))
        try:
            await acq.backend.controls.submit_named("return_holder", [], value="return")
        except Exception:
            await asyncio.to_thread(notes.set_now, None)
            raise
    acq.exchange_time = -float("inf")
    return dict(message="Sent.")
