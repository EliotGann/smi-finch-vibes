"""The sample exchanger as Finch sees it: its readings (read only), what to tell users about them, the notes kept in Redis, and the refusals before a command.

The commands are the worker's plans and functions (`exchange_holder`, `return_holder`, `exchange_hold`, ...). The readings come from the
address table (neutral names, see addresses.py); without them the page says so to staff and users do not see it.
"""

import asyncio
import json
import re
import time

from . import readbacks
from .addresses import BOOK, EXCHANGER
from .describe import describe
from .fates import TAIL
from .samples import PREFIX

PLACES, COLUMNS = 8, 2  # four rows of two, row 0 on top; place 1 is row 0 column 0
NOTES = PREFIX + "exchanger_notes"  # db 2: {stage: {by, at}, vented_at, homing: {pending, since, by, at}, now: {...}}
MOVING = ("loading", "returning", "held")
STOPPED = ("aborted", "fault")
TOLD_FOR = 180  # seconds that "it was said ..., but the exchanger measured ..." is shown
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
        control=flag(raw["exchanger_control"]), homed=flag(raw["exchanger_homed"]), looked=number(raw["exchanger_looked"]) or None,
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
        elif state in ("pumping", "pumped") and self.read().get("vented_since"):
            self.edit(lambda n: n.pop("vented_since", None))

    def confirm_stage(self, by):
        return self.edit(lambda n: (n.update(stage=dict(by=by, at=time.time())), n.pop("stage_unknown", None)))

    def not_known(self, by):
        return self.edit(lambda n: (n.pop("stage", None), n.update(stage_unknown=dict(by=by, at=time.time()))))

    def set_now(self, record):
        self.edit(lambda n: n.update(now=record) if record else n.pop("now", None))


def stage_confirmed(notes):
    """The confirmation that no special stage is installed holds until the chamber was vented after it."""
    stage = notes.get("stage")
    return bool(stage) and not (notes.get("vented_at") and notes["vented_at"] > stage["at"]) and not notes.get("vented_since")


def stage_unknown(notes):
    """Somebody said that they do not know whether a special stage is installed; venting voids that too."""
    said = notes.get("stage_unknown")
    return bool(said) and not (notes.get("vented_at") and notes["vented_at"] > said["at"]) and not notes.get("vented_since")


def clock(seconds):
    return time.strftime("%H:%M", time.localtime(seconds))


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
        self.key = self.fraction = self.started = self.step_since = self.step = self.held_since = None

    def update(self, reading, phases, now=None):
        now = time.time() if now is None else now
        moving = reading["state"] in MOVING
        if not moving and reading["state"] not in STOPPED:
            self.key = self.fraction = self.started = self.held_since = None
            return None
        self.held_since = (now if self.held_since is None else self.held_since) if reading["state"] == "held" else None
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
        return dict(fraction=self.fraction, left=left, left_words=time_words(left), half=half, total=total, held_for=now - self.held_since if self.held_since is not None else 0)


def holders_by_place(catalogue):
    return {h["place"]: h for h in (catalogue or {}).get("holders", []) if h.get("place")}


def name_of(catalogue, holder_id, fallback="a bar"):
    return next((h["name"] for h in (catalogue or {}).get("holders", []) if h["id"] == holder_id), fallback)


GOES = ("load_sample", "align_sample", "align_samples")
FRESH = 900  # a look that somebody asked for counts for a quarter of an hour


def has_position(sample):
    pose = sample.get("refined") or sample.get("nominal") or {}
    return pose.get("frame") == "lab" and all(isinstance(pose.get(k), (int, float)) for k in ("piezo_x", "piezo_y"))


def item_bar(item, owner):
    """The bar a queue step belongs to, from a step as the queue server has it or as Finch summarises it."""
    name, args = item.get("name"), item.get("args") or []
    if item.get("holder_id"):
        return item["holder_id"]
    if name in (*GOES, "exchange_holder") and args:
        return args[0]
    spec = args[0] if args and isinstance(args[0], dict) else {}
    return owner.get(item.get("sample_id") or (spec.get("md") or {}).get("sample_id"))


def segments(items, owner):
    """The waiting steps cut at every exchange: what is left of the bar that is loaded, then one block for each bar that comes."""
    segs = [dict(bar=None, exchange=False, uids=[], scans=0, aligns=0, films=set())]
    before = None
    for item in items:
        if item.get("name") == "exchange_holder":
            closer = segs[-1]["uids"].pop() if before and before.get("name") == "shclose" and segs[-1]["uids"] else None  # the close step belongs to the exchange
            segs.append(dict(bar=item_bar(item, owner), exchange=True, uids=[closer] if closer else [], scans=0, aligns=0, films=set()))
        before = item
        seg = segs[-1]
        seg["uids"].append(item.get("item_uid") or item.get("uid"))
        seg["bar"] = seg["bar"] or item_bar(item, owner)
        info = item if "data" in item else describe(item)
        if info.get("data"):
            seg["scans"] += 1
            seg["films"].add(info.get("sample_id") or item.get("sample_id"))
        if item.get("name") in ("align_sample", "align_samples"):
            seg["aligns"] += 1
    return [seg for seg in segs if seg["uids"]]


def night_lines(cut, segs, catalogue):
    """What 'go on with the night' will do, one line for each bar, in the order of the queue."""
    names = {h["id"]: h["name"] for h in (catalogue or {}).get("holders", [])}
    films = lambda seg: f"{'align and measure' if seg['aligns'] else 'measure'} {len(seg['films']) or seg['scans']} {'film' if (len(seg['films']) or seg['scans']) == 1 else 'films'}"
    rest, lines = [seg for seg in segs if seg["exchange"] or seg["scans"]], []  # a stretch with no exchange and nothing to measure says nothing
    if not (rest and rest[0]["exchange"] and rest[0]["bar"] == cut):
        first = rest.pop(0) if rest and not rest[0]["exchange"] and rest[0]["scans"] else None
        lines.append((cut, f"Load {names.get(cut, 'the bar')} (about 3 minutes)" + (f", then {films(first)}" if first else "")))
    for seg in rest:
        text = f"{'Load' if seg['bar'] == cut else 'Change to'} {names.get(seg['bar'], 'the next bar')} (about 3 minutes)" + (f", then {films(seg)}" if seg["scans"] else "")
        if lines and lines[-1][0] == seg["bar"]:  # the same bar twice in a row is one line, not "Load Bar 4" and "Load Bar 4"
            if seg["scans"]:
                lines[-1] = (seg["bar"], text)
            continue
        lines.append((seg["bar"], text))
    lines = [text for _, text in lines]
    return lines[:6] + ([f"and {len(lines) - 6} more bars"] if len(lines) > 6 else [])


def identity_ok(notes, holder_id):
    said = (notes.get("identity") or {}).get(holder_id)
    return bool(said) and not (notes.get("vented_at") and notes["vented_at"] > said["at"]) and not notes.get("vented_since")


def bar_check(catalogue, holder):
    """What to compare after a bar was loaded by hand: Finch cannot see which bar is in a place."""
    films = {s["id"]: s for s in (catalogue or {}).get("samples", [])}
    ids = holder.get("sample_ids") or []
    first = films.get(ids[0]) if ids else None
    return dict(holder_id=holder["id"], name=holder["name"], place=holder.get("place"), films=len(ids), first=first["name"] if first else None,
                first_notes=((first or {}).get("md") or {}).get("notes") or "",
                others=[dict(id=h["id"], name=h["name"], place=h.get("place")) for h in catalogue["holders"] if h["id"] != holder["id"]])


def look_of(reading, notes, now=None):
    """When the sensors of the places were last read, by the exchanger or because somebody asked, and whether that is recent."""
    now = time.time() if now is None else now
    at = max(reading.get("looked") or 0, (notes.get("rescan") or {}).get("at") or 0)
    return dict(at=at or None, fresh=bool(at) and now - at < FRESH)


def bar_name(catalogue, place):
    return (holders_by_place(catalogue).get(place) or {}).get("name") or f"The bar of place {place}"


def bar_where(reading, holder):
    """Where one bar is, from what the exchanger measured, or that nobody knows."""
    n = holder.get("place")
    if n and reading["gripper"] == n:
        return f"{holder['name']} is in the gripper"
    if n and reading["slot"] == n:
        return f"{holder['name']} is on the stage"
    if n and reading["gripper"] is not None and reading["slot"] is not None and reading["slots"].get(n) == "full":
        return f"{holder['name']} is in its place {n}"
    return f"{holder['name']}: not known, staff must look"


def where_is_it(reading, catalogue, ids=()):
    """What is known about the bars of an exchange that stopped, and about the gripper: after a fault this is what staff want first."""
    holders = (catalogue or {}).get("holders", [])
    parts = [bar_where(reading, h) for i in ids for h in holders if h["id"] == i and h.get("place")]
    if reading["gripper"] is None:
        parts.append("Nobody knows whether the gripper holds a bar")
    elif reading["gripper"] and not any("in the gripper" in p for p in parts):
        parts.append(f"{bar_name(catalogue, reading['gripper'])} is in the gripper")
    if reading["slot"] is None:
        parts.append("Nobody knows which bar is on the stage")
    elif reading["slot"] == 0:
        parts.append("The stage is empty")
    elif not any("on the stage" in p for p in parts):
        parts.append(f"{bar_name(catalogue, reading['slot'])} is on the stage")
    return ". ".join(dict.fromkeys(parts))


def mismatches(reading, catalogue, on_stage_place, notes=None, now=None):
    """Places where the exchanger and the sample list disagree. 'Looked at again' and 'not looked at since' are different words."""
    found, look = [], look_of(reading, notes or {}, now)
    since = f"the sensors were last read at {clock(look['at'])}" if look["at"] else "nobody has asked the sensors since the exchanger started"
    for n, holder in ((n, holders_by_place(catalogue).get(n)) for n in range(1, PLACES + 1)):
        seen = reading["slots"][n]
        if holder and seen == "empty" and n != on_stage_place and reading["gripper"] != n:
            found.append(f"Place {n} is empty: looked at again {clock(look['at'])}, but {holder['name']} is kept there. Find the bar, or take it out of this place in the list"
                         if look["fresh"] else f"Place {n} looks empty, but {since}, and {holder['name']} is kept there. Press Look again (it moves nothing)")
        elif not holder and seen == "full":
            found.append(f"Place {n} holds something, but no bar is kept in it. Choose the bar for this place")
    return found


def reconcile(reading, catalogue, notes, now=None):
    """What the exchanger measured beats what somebody clicked. Returns (edit, told): the change of the sample list that makes it say what
    was measured, or None, and the sentence for the person whose statement was overruled, or None. Nothing is decided while it moves or
    when nothing was measured; a stage that the exchanger calls empty leaves a bar that somebody said they put there by hand."""
    slot, mounted, last = reading["slot"], (catalogue or {}).get("mounted"), notes.get("truth") or {}
    if reading["state"] in MOVING or slot is None:
        return None, None, None
    here = holders_by_place(catalogue).get(slot) if slot else None
    want = here["id"] if here else None
    if slot == 0 and mounted and last.get("slot") == 0:
        return None, None, dict(slot=0, mounted=mounted)  # nothing moved since: it was put there by hand
    if mounted == want:
        return None, None, dict(slot=slot, mounted=want)
    edit = dict(op="mount", holder_id=want, previous=mounted) if want else dict(op="unmount", previous=mounted)
    changed = last.get("slot") == slot or not last  # the exchanger did not move: somebody said otherwise
    said = name_of(catalogue, mounted, "a bar") if mounted else "nothing"
    measured = f"{here['name']} (place {slot})" if here else f"a bar from place {slot} that no bar is kept for" if slot else "nothing: the stage is empty"
    told = dict(at=now or time.time(), holder_id=want, slot=slot,
                text=f"{'It was said that ' + said + ' is on the stage' if mounted else 'It was said that no bar is on the stage'}, but the exchanger measured {measured}. "
                f"Finch goes by the exchanger, so there is nothing to press. If you did put a bar there by hand, tell staff: the exchanger has to be corrected first.") if changed else None
    return edit, told, dict(slot=slot, mounted=want)


def stage_truth(reading, catalogue, notes, now=None):
    """ONE statement about what is on the stage, for every page: kind, the bar, and a sentence. The sample list was made to agree before."""
    mounted, holders = (catalogue or {}).get("mounted"), (catalogue or {}).get("holders", [])
    here = next((h for h in holders if h["id"] == mounted), None)
    slot, told = reading["slot"], notes.get("told")
    placed = holders_by_place(catalogue).get(slot) if slot else None
    # A correction is news for a few minutes. It goes when it is stale: when the place or the bar it names is not the one on the stage any more.
    fresh = told and (now or time.time()) - told["at"] < TOLD_FOR and told.get("slot", slot) == slot and told.get("holder_id", (placed or {}).get("id")) == (placed or {}).get("id")
    told = told["text"] if fresh else ""
    if slot:
        here = placed  # the bar that the exchanger names beats the list; reconcile makes the list say the same
    out = lambda kind, text, **more: dict(kind=kind, holder_id=(here or {}).get("id") if kind in ("bar", "hand", "claimed", "conflict") else None, name=(here or {}).get("name"), place=slot or None,
                                          text=text, told=told, **more)
    if reading["state"] in MOVING:
        return out("moving", "The exchanger is moving: where the bar is will be known when it stops.")
    if slot is None:
        if here:
            return out("claimed", f"{here['name']} was said to be on the stage, but the exchanger cannot tell. Ask staff.")
        return out("unknown", "Nobody knows which bar is on the stage. Ask staff.")
    if slot == 0:
        if here:
            return out("hand", f"{here['name']} is on the stage, put there by hand: the exchanger does not know it.")
        return out("empty", "The stage is empty (the exchanger measured it).")
    if placed and mounted and placed["id"] != mounted:
        said = next((h["name"] for h in holders if h["id"] == mounted), "another bar")
        return out("conflict", f"The exchanger says {placed['name']} (place {slot}) is on the stage, but the sample list has {said}. Ask staff.")
    if here:
        return out("bar", f"{here['name']} is on the stage (place {slot}), as the exchanger measured.")
    return out("nameless", f"A bar from place {slot} is on the stage, but no bar is kept in place {slot}. Choose the bar for this place.")


def safety_words(status):
    """Vacuum, detectors and shutters in a sentence, for after a fault. '' when it is not known what they are."""
    if not status:
        return ""
    chamber, shutters = (status.get("chamber") or {}).get("state"), status.get("shutters") or {}
    photon, fast = shutters.get("photon"), shutters.get("fast")
    if chamber == "pumped" and photon == "closed" and fast != "open":
        return "The chamber is pumped and the photon shutter is closed: vacuum, detectors and beam are as they should be."
    vacuum = ("The chamber state is not known: keep the detectors off." if not chamber else f"The chamber is {chamber}: keep the detectors off." if chamber != "pumped" else "The chamber is pumped.")
    beam = {"open": "The photon shutter is OPEN: close it.", "closed": "The photon shutter is closed."}.get(photon, "The photon shutter state is not known.")
    return f"{vacuum} {beam}" + (" The fast shutter is open." if fast == "open" else "")


def fault_report(reading, catalogue, notes, status, queue, truth):
    """After a fault, in this order: what happened, where the bar is, what is safe, what you may do now, what became of the queue."""
    record, holders = notes.get("now") or {}, (catalogue or {}).get("holders", [])
    result = reading["result"] or {}
    step = next((s[1] for s in STEPS if s[0] == (step_key(reading["step"]) or record.get("step"))), "")
    happened = {"aborted": "The exchange was stopped by somebody.", "held": "The exchange is on hold."}.get(reading["state"]) or f"{(result.get('reason') or 'The exchanger stopped').rstrip('.').capitalize()}."
    if step and reading["state"] == "fault":
        happened += f" It was: {step[0].lower() + step[1:]}."
    ids = [i for i in (record.get("to"), record.get("back")) if i]
    held_now = reading["state"] == "held"
    nothing = "no bar was gripped" in (result.get("reason") or "").lower() and record.get("to")
    where = where_is_it(reading, catalogue, [i for i in ids if i != nothing])
    if nothing:  # the sensor of the place may be wrong: it said full, and the arm found nothing
        where = (f"Nothing was found in the place of {name_of(catalogue, nothing)}. {name_of(catalogue, nothing)}: not known, staff must look" + (f". {where}" if where else ""))
    if held_now:
        where = f"The arm is parked half way. {where or 'Where the bar is is not known'}. Do not trust 'on the stage' until it ends"
    queue = queue or {}
    waits = queue.get("scans") or 0
    cut = (notes.get("interrupted") or {}).get("to")
    cut_text = f" The exchange to {name_of(catalogue, cut)} was cut off; Finch keeps it and offers to go on after recovery." if cut else ""
    queue_text = ("The queue waits for the exchange." if held_now else
                  (f"The queue stopped: {waits} {'scan waits' if waits == 1 else 'scans wait'} and none starts by itself." if waits else "Nothing waits in the queue.") + cut_text)
    return [dict(label="What happened", text=happened), dict(label="Where the bar is", text=where + "."),
            dict(label="Vacuum, detectors, shutter", text=safety_words(status) or "Their state is not known."), dict(label="The queue", text=queue_text)]


def broken(reading, why):
    """What the page gets when the notes or the sample list cannot be read: all of its parts, and nothing that may be trusted."""
    seen = (reading or {}).get("slots") or {}
    return dict(configured=True, state=None, slot=None, gripper=None, homed=None, problem=why, mounted=None, homing=None, stage_confirmed=False, stage=None, result=None, mismatches=[],
                places=[dict(place=n, row=place_of(n)[0], column=place_of(n)[1], seen=seen.get(n, "unknown"), holder_id=None, on_stage=False) for n in range(1, PLACES + 1)],
                on_stage=dict(kind="unknown", holder_id=None, name=None, place=None, text="Nobody knows which bar is on the stage.", told=""),
                safe=dict(ok=False, level="bad", text="Not safe to run: the sample exchanger cannot be read."))


def view(reading, catalogue, notes, running=None, tracker=None, started=None, now=None, status=None, queue=None):
    """Everything the page and the banner need. `running` is the exchange_holder item of the queue, if one runs; `started` what Finch sent."""
    if reading is None:
        return dict(configured=False)
    by_place, mounted = holders_by_place(catalogue), (catalogue or {}).get("mounted")
    state, slot = reading["state"], reading["slot"]
    moving, stopped = state in MOVING, state in STOPPED
    record = notes.get("now") or {}
    truth = stage_truth(reading, catalogue, notes, now)
    out = dict(configured=True, state=state, slot=slot, gripper=reading["gripper"], homed=reading["homed"], stage_confirmed=stage_confirmed(notes), stage=notes.get("stage"),
               homing=(catalogue or {}).get("homing"), mounted=mounted, on_stage=truth, ready=reading["ready"], why_not=reading["why_not"],
               result=dict(reading["result"], shown=reading["ready"] is not True or stopped) if reading["result"] and not reading["result"]["ok"] else reading["result"],
               places=[dict(place=n, row=place_of(n)[0], column=place_of(n)[1], seen=reading["slots"][n], holder_id=(by_place.get(n) or {}).get("id"),
                            on_stage=n == slot) for n in range(1, PLACES + 1)],
               bars=[dict(id=h["id"], name=h["name"], place=h.get("place")) for h in (catalogue or {}).get("holders", [])], look=look_of(reading, notes, now), stage_unknown=stage_unknown(notes) and notes["stage_unknown"], gripper_check=notes.get("gripper_check") if reading["gripper"] is not None else None,
               waiting={seg["bar"]: dict(steps=len(seg["uids"]), scans=seg["scans"]) for seg in (queue or {}).get("segments", []) if seg["bar"]})
    out["mismatches"] = mismatches(reading, catalogue, slot, notes, now)
    if tracker and not (moving or stopped):
        tracker.update(reading, set(), now)  # idle: the next exchange starts at 0
    if moving or stopped:
        back_id, to_id = record.get("back"), record.get("to") or (running or {}).get("holder_id")
        back, coming = name_of(catalogue, back_id) if back_id else None, name_of(catalogue, to_id) if to_id else None
        # An exchange returns the bar that is on the stage, then loads the next one; a plain return does not load.
        phases = {"prepare", "finish"} | ({"return"} if back_id or state == "returning" or reading["slot"] and not record.get("only_return") else set()) \
            | (set() if record.get("only_return") else {"load"})
        progress = tracker.update(reading, phases, now) if tracker else None
        step = step_key(reading["step"]) or (record.get("step") if stopped else None)  # a controller may clear its step at the fault: the last one seen is kept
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
        if stopped and step:  # the bar that really failed: the pick of Bar 1, not the return of Bar 3
            part = next(s[3] for s in STEPS if s[0] == step)
            failing = back if part == "return" else coming if part == "load" else None
            title = f"The sample exchanger stopped while {words[0].lower() + words[1:]}" + (f": {failing}" if failing else "")
        held_for = (progress or {}).get("held_for", 0)
        sentence = {"held": "On hold: the arm stands where it is. Resume goes on, Stop ends it." + (f" It has been on hold for {time_words(held_for).replace(' left', '')}: the stage is parked half way and nothing can be measured." if held_for >= 120 else ""),
                    "aborted": "Stopped. Nothing moves until staff have looked at it.",
                    "fault": f"Something went wrong: {(reading['result'] or {}).get('reason') or 'the exchanger stopped'}."}.get(state, f"{words}…")
        ids = [i for i in (record.get("to"), record.get("back")) if i]
        out["exchange"] = dict(title=title, sentence=sentence, back=back, coming=coming, step=step, step_words=words, progress=progress, held=state == "held", stopped=stopped,
                               held_for=held_for, loud=state == "held" and held_for >= 120,
                               known=where_is_it(reading, catalogue, ids) if stopped else "",
                               report=fault_report(reading, catalogue, notes, status, queue, truth) if (stopped or state == "held") else [],
                               may=dict(user="Do not press Start. Ask beamline staff: only they can bring the arm home." if stopped else "Resume to go on, or Stop. The queue's own Pause does not hold the arm.",
                                        staff="Look that nothing is in the arm's way, then Recover brings the arm home." if stopped else "Resume to go on, or Stop. The queue's own Pause does not hold the arm."),
                               owns="The stages and the WAXS arc belong to the exchanger until it is done.")
    out["open"] = open_points(reading, catalogue, notes, truth, out)
    out["check"] = bar_check(catalogue, next(h for h in catalogue["holders"] if h["id"] == truth["holder_id"])) if truth["kind"] == "bar" and truth["holder_id"] and not (moving or stopped) \
        and not identity_ok(notes, truth["holder_id"]) and any(h["id"] == truth["holder_id"] for h in catalogue["holders"]) else None
    out["safe"] = safe_sentence(reading, catalogue, notes, truth, out, status)
    cut = notes.get("interrupted")
    if cut and not (moving or stopped) and not (truth["kind"] == "bar" and truth["holder_id"] == cut.get("to")) and any(h["id"] == cut.get("to") for h in (catalogue or {}).get("holders", [])):
        waits = (queue or {}).get("scans") or 0
        name = name_of(catalogue, cut["to"])
        place = next((h.get("place") for h in catalogue["holders"] if h["id"] == cut["to"]), None)
        gone = f"The exchanger says place {place} is empty, so {name} cannot be picked up. Look in the garage; only staff can correct a place." if place and reading["slots"].get(place) == "empty" else ""
        out["resume"] = dict(to=cut["to"], name=name, waiting=waits, why=gone, steps=night_lines(cut["to"], (queue or {}).get("segments", []), catalogue), reason=re.sub(r"^\d+ failed: ", "", str(cut.get("reason") or "")),
                             text=f"Go on with the night: load {name}, then the {waits} waiting {'scan' if waits == 1 else 'scans'}" if waits else f"Load {name} again")
    return out


def open_points(reading, catalogue, notes, truth, summary):
    """What Finch knows is still open although the arm is out of the way."""
    points = []
    if truth["kind"] in ("bar", "hand") and truth["holder_id"]:
        placed = [s for s in (catalogue or {}).get("samples", []) if s.get("holder_id") == truth["holder_id"] and has_position(s)]
        unsure = [s for s in placed if (s.get("md") or {}).get("to_confirm")]
        if unsure:
            points.append(f"{len(unsure)} of {len(placed)} positions were never looked at")
    if not stage_confirmed(notes):
        points.append("you said you do not know whether a special stage is installed" if summary.get("stage_unknown") else "the question about a special stage was not answered")
    if (summary.get("homing") or {}).get("pending"):
        points.append("the stage motors (SmarActs) were not homed after a bar was loaded by hand")
    if truth["kind"] == "bar" and truth["holder_id"] and not identity_ok(notes, truth["holder_id"]):
        points.append(f"nobody has checked that this is {truth['name']}")
    return points


def safe_sentence(reading, catalogue, notes, truth, summary, status=None):
    """What the state of the exchanger means, and what is still open. `level`: ok (nothing open), open, info (no bar) or bad. Only ok is green."""
    bad = lambda text: dict(ok=False, level="bad", text=f"Not safe to run: {text}")
    state = reading["state"]
    if state is None:
        return bad("the sample exchanger cannot be read.")
    if state in MOVING:
        return bad("the sample exchanger is moving.")
    if state in STOPPED:
        return bad("the sample exchanger stopped. Ask staff.")
    if reading["control"]:
        return bad("the sample exchanger still has control of the stages.")
    if reading["safe"] is False:
        return bad(f"{reading['why_not'] or 'the arm may still reach the stage'}.")
    if reading["safe"] is None:
        return bad("it is not known whether the arm is folded away. Ask staff.")
    if reading["gripper"] is None:
        return bad("nobody knows whether the gripper holds a bar. Ask staff.")
    if reading["gripper"]:
        return bad(f"{bar_name(catalogue, reading['gripper'])} is in the gripper. Ask staff.")
    chamber = (status.get("chamber") or {}).get("state") if status else "pumped"
    if chamber != "pumped":
        return bad(f"the chamber is {chamber or 'in an unknown state'}. Pump it first.")
    kind = truth["kind"]
    if kind == "unknown":
        return bad("nobody knows which bar is on the stage. Ask staff.")
    if kind in ("nameless", "conflict"):
        return bad(truth["text"][0].lower() + truth["text"][1:])
    if kind == "claimed":
        return bad(truth["text"])
    if kind == "empty":
        return dict(ok=False, level="info", text="The exchanger is ready, but no bar is on the stage. Load one." + (f" Still open: {'; '.join(summary['open'])}." if summary.get("open") else ""))
    text = f"The exchanger is out of the way. {truth['name']} is on the stage." + (" It was put there by hand." if kind == "hand" else "")
    if summary.get("open"):
        return dict(ok=False, level="open", text=f"{text} Still open: {'; '.join(summary['open'])}.")
    return dict(ok=True, level="ok", text=text)


def blocker(summary):
    """Why nothing may be moved by anybody else now, or ''."""
    if not summary.get("configured"):
        return ""
    if summary.get("exchange"):
        e = summary["exchange"]
        return (f"{e['title']}. {e['owns']}".strip() if not e["stopped"] else f"The sample exchanger stopped, and the stages and the WAXS arc are still its. Ask staff.")
    return ""


def preflight(summary, status, queue_idle, holder=None, closing=False):
    """The first reason why a bar may not be loaded now, in plain words. '' when it may. `closing`: as if the shutters were closed first."""
    if not summary.get("configured"):
        return "The sample exchanger is not set up here."
    state = summary["state"]
    if state in STOPPED:
        return "The sample exchanger stopped. Ask staff."
    if summary.get("exchange"):
        return "The sample exchanger is moving."
    if state is None:
        return "The sample exchanger cannot be read."
    if summary.get("ready") is False:
        return f"The exchanger is not ready: {summary.get('why_not') or 'it does not say why'}. Nothing was moved. Ask staff."
    chamber = (status.get("chamber") or {}).get("state")
    if chamber != "pumped":
        return f"The sample chamber must be pumped first (it is {chamber or 'unknown'})."
    if not summary["stage_confirmed"]:
        if summary.get("stage_unknown"):
            on = summary.get("on_stage") or {}
            return ("You said you do not know whether a special stage is installed, so nothing is loaded. Ask the beamline staff or your local contact (the Help page says who)."
                    + (f" {on['name']} is on the stage and can still be measured." if on.get("kind") == "bar" else ""))
        return "Confirm first that no special stage is on the sample stage and the nanopositioner is in place."
    if status.get("scan") or not queue_idle:
        return "A scan or the queue is running. Wait until it has finished."
    shutters = status.get("shutters") or {}
    if shutters.get("photon") != "closed" and not closing:
        return "The photon shutter must be closed first."
    if shutters.get("fast") == "open" and not closing:
        return "The fast shutter must be closed first."
    if (status.get("direct_beam") or {}).get("active"):
        return "The fast shutter is held open by hand. Close it first."
    if summary["gripper"] is None:
        return "Nobody knows whether the gripper holds a bar. Ask staff."
    if summary["gripper"]:
        return "The gripper holds a bar. Ask staff."
    if holder:
        place = next((p for p in summary.get("places", []) if p["place"] == holder.get("place")), None)
        look = summary.get("look") or {}
        if place and place["seen"] == "empty":
            if look.get("fresh"):
                return f"Place {place['place']} is empty: the sensors looked again at {clock(look['at'])}, so there is no bar to pick up for {holder['name']}. Look in the garage; only staff can correct a place."
            return (f"Place {place['place']} looks empty, but the sensors were {'last read at ' + clock(look['at']) if look.get('at') else 'not asked since the exchanger started'}. "
                    f"Press Look again (it moves nothing) before loading {holder['name']}.")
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
    shutters = status.get("shutters") or {}
    only_shutter = bool(why) and not preflight(view, status, idle, closing=True) and shutters.get("fast") != "open"
    return dict(view, why_not_load=why, shutter_only=only_shutter, shutter=shutters.get("photon"), chamber=(status.get("chamber") or {}).get("state"),
                why_not_return=why or ("" if view.get("slot") else "No bar is on the stage." if view.get("slot") == 0 else "Nobody knows which bar is on the stage."),
                holders=[dict(id=h["id"], name=h["name"], place=h.get("place")) for h in catalogue.get("holders", [])])


async def act(acq, body):
    """The commands. A command that is not possible is refused with the reason, and nothing is sent."""
    from .beam_setup import who
    from .commissioning import Refused
    action = body.get("action")
    if action == "stage_ok":
        if body.get("confirmed") is not True:
            raise Refused("Confirm first")
        chamber = ((await acq.beamline_state(max_age=1)).get("chamber") or {}).get("state")
        if chamber in ("vented", "venting"):
            raise Refused(f"The chamber is {chamber}. Confirm after the stage is as it will be and the chamber is closed and pumping: venting voids the answer")
        await asyncio.to_thread(acq.exchange_notes().confirm_stage, await who(acq))
        acq.exchange_time = -float("inf")
        return dict(message="Thank you. This holds until the chamber is vented.")
    if action == "homed":
        await asyncio.to_thread(acq.samples().edit, dict(op="homing", done=body.get("done") is True, by=await who(acq)))
        acq.beamline_time = acq.exchange_time = -float("inf")
        return dict(message="Noted.")
    if action == "told_read":
        await asyncio.to_thread(acq.exchange_notes().edit, lambda n: n.pop("told", None))
        acq.exchange_time = -float("inf")
        return dict(message="Noted.")
    if action == "stage_unknown":
        await asyncio.to_thread(acq.exchange_notes().not_known, await who(acq))
        acq.exchange_time = -float("inf")
        return dict(message="Noted: nothing is loaded until somebody who knows has answered the question.")
    if action == "gripper_checked":
        if acq.controls is None:
            raise Refused("Functions of the worker cannot be called from here")
        holds = body.get("holds")
        if holds not in range(0, PLACES + 1):
            raise Refused("Say what the gripper holds: nothing, or the bar of a place")
        try:
            await acq.controls.call("exchange_gripper_checked", holds=holds)
        except Refused as exc:
            raise Refused(f"The exchanger does not offer this ({exc}). Tell it in its own screen that the gripper was looked at") from None
        by = await who(acq)
        await asyncio.to_thread(acq.exchange_notes().edit, lambda n: n.update(gripper_check=dict(by=by, at=time.time(), holds=holds)))
        acq.exchange_time = -float("inf")
        return dict(message="Noted.")
    if action in ("bar_ok", "bar_other"):
        return await bar_identity(acq, body)
    if action == "leave_out":
        return await leave_out(acq, body)
    if action in ("hold", "resume", "abort", "recover", "rescan"):
        if acq.controls is None:
            raise Refused("Functions of the worker cannot be called from here")
        if action == "rescan":
            try:
                await acq.controls.call("exchange_rescan")
            except Refused as exc:
                raise Refused(f"The exchanger does not offer this ({exc}). Only staff can correct a place, in the exchanger's own screen") from None
            by = await who(acq)
            await asyncio.to_thread(acq.exchange_notes().edit, lambda n: n.update(rescan=dict(by=by, at=time.time())))
        else:
            await acq.controls.call(f"exchange_{action}")
        acq.exchange_time = -float("inf")
        return dict(message={"hold": "Paused.", "resume": "Going on.", "abort": "Stopped.", "recover": "The arm is being brought home.", "rescan": "The places were looked at again."}[action])
    if action == "forget":
        await asyncio.to_thread(acq.exchange_notes().edit, lambda n: n.pop("interrupted", None))
        acq.exchange_time = -float("inf")
        return dict(message="The exchange that was cut off is forgotten.")
    if action not in ("load", "return", "go_on"):
        raise Refused("Unknown exchanger action")
    acq.exchange_time = -float("inf")  # a command goes by what the exchanger says now, not by what it said a moment ago
    view = await state(acq)
    catalogue, notes = acq.samples().read(), acq.exchange_notes()
    mounted, slot = catalogue.get("mounted"), view.get("slot")
    by_place = holders_by_place(catalogue)
    if action == "go_on":
        cut = (view.get("resume") or {}).get("to")
        if not cut:
            raise Refused("No exchange was cut off")
        body = dict(body, holder_id=cut)
    holder = next((h for h in catalogue["holders"] if h["id"] == body.get("holder_id")), None) if action != "return" else None
    if action != "return":
        if not holder:
            raise Refused("This bar is no longer in the list")
        if not holder.get("place"):
            raise Refused(f"{holder['name']} is in no place of the exchanger. Choose its place first")
        if holder["id"] == mounted and slot == holder["place"] and view["on_stage"]["kind"] == "bar":  # nothing to do is not a failure
            if action == "go_on":
                await asyncio.to_thread(notes.edit, lambda n: n.pop("interrupted", None))
            return dict(message=f"{holder['name']} is on the stage already. Nothing to do.")
    why = preflight(view, await acq.beamline_state(max_age=1), acq.backend.state.get("idle") is not False, holder, closing=body.get("close_shutter") is True)
    if why or (action == "return" and view.get("why_not_return")):
        raise Refused(why or view["why_not_return"])
    if action == "go_on" and (view.get("safe") or {}).get("level") == "bad":
        raise Refused(view["safe"]["text"])
    record = dict(at=time.time(), by=await who(acq), back=(by_place.get(slot) or {}).get("id") or mounted if slot != 0 else None)
    if action != "return":
        if record["back"] and not by_place.get(slot) and not next((h for h in catalogue["holders"] if h["id"] == record["back"] and h.get("place")), None):
            raise Refused("The bar on the stage has no place to go back to. Give it a place, or return it by hand")
        record["to"] = holder["id"]
    if body.get("close_shutter") is True:
        await acq.controls.shutter(dict(action="close"))
    if action == "go_on":
        return await go_on(acq, holder, record)
    await asyncio.to_thread(notes.set_now, record if action != "return" else dict(record, only_return=True))
    try:
        if action == "load":
            await acq.backend.controls.submit_named("exchange_holder", [holder["id"]], value=holder["name"])
        else:
            await acq.backend.controls.submit_named("return_holder", [], value="return")
    except Exception:
        await asyncio.to_thread(notes.set_now, None)
        raise
    acq.exchange_time = -float("inf")
    return dict(message="Sent.")


async def go_on(acq, holder, record):
    """After a recovery: the exchange that was cut off goes back in front of the waiting scans, and the queue starts. Nothing is measured under another bar."""
    from .commissioning import Refused
    waiting = (await acq.backend.get("queue/get"))["items"]
    first_bar = next((i["args"][0] for i in waiting if i.get("name") in ("load_sample", "align_sample", "align_samples") and i.get("args")), None)
    first = waiting[0] if waiting else None
    already = bool(first and first.get("name") == "exchange_holder" and (first.get("args") or [None])[0] == holder["id"])
    if first_bar and first_bar != holder["id"] and not already:
        name = name_of(acq.samples().read(), first_bar)
        raise Refused(f"The next waiting scans are on {name}, not on {holder['name']}. Finch does not go on by itself: look at the queue, or load {holder['name']} yourself")
    await asyncio.to_thread(acq.exchange_notes().set_now, record)
    if not already:
        await acq.add_batch({"items": [dict(item_type="plan", name="exchange_holder", args=[holder["id"]])], "pos": "front"})
    status = await acq.backend.read("status")
    await acq.backend.queue_controls.run("start", status.get("plan_queue_uid"))
    acq.exchange_time = -float("inf")
    return dict(message=f"Going on: {holder['name']} is loaded, then the waiting scans.")


async def bar_identity(acq, body):
    """Somebody compared the bar on the stage with its record. Another bar corrects the record of both places and renames nothing."""
    from .beam_setup import who
    from .commissioning import Refused
    catalogue, notes, book = acq.samples().read(), acq.exchange_notes(), acq.samples()
    holders = {h["id"]: h for h in catalogue["holders"]}
    holder = holders.get(body.get("holder_id"))
    if not holder:
        raise Refused("This bar is no longer in the list")
    by, now = await who(acq), time.time()
    if body["action"] == "bar_ok":
        await asyncio.to_thread(notes.edit, lambda n: n.setdefault("identity", {}).update({holder["id"]: dict(by=by, at=now)}))
        acq.exchange_time = -float("inf")
        return dict(message=f"Noted: this is {holder['name']}.")
    other = holders.get(body.get("other_id"))
    if not other or other["id"] == holder["id"]:
        raise Refused("Choose the bar that it really is")
    p, q = holder.get("place"), other.get("place")

    def swap():
        book.edit(dict(op="bar_place", holder_id=holder["id"], place=None))
        if q:
            book.edit(dict(op="bar_place", holder_id=other["id"], place=None))
        if p:
            book.edit(dict(op="bar_place", holder_id=other["id"], place=p))
        if q:
            book.edit(dict(op="bar_place", holder_id=holder["id"], place=q))
        if catalogue.get("mounted") == holder["id"]:
            book.edit(dict(op="mount", holder_id=other["id"], previous=holder["id"]), None)
        notes.edit(lambda n: (n.update(truth=dict(slot=p, mounted=other["id"])), n.setdefault("identity", {}).pop(holder["id"], None), n.setdefault("identity", {}).update({other["id"]: dict(by=by, at=now)})))
    await asyncio.to_thread(swap)
    acq.exchange_time = -float("inf")
    return dict(message=f"{other['name']} is now kept in place {p}" + (f" and {holder['name']} in place {q}" if q else f", and {holder['name']} in no place") + ". No sample was renamed.")


async def leave_out(acq, body):
    """A bar that is gone, or not wanted tonight: all its steps leave the queue at once, also when it is the one the exchanger was to bring next."""
    from .commissioning import Refused
    catalogue, notes = acq.samples().read(), acq.exchange_notes()
    holder = next((h for h in catalogue["holders"] if h["id"] == body.get("holder_id")), None)
    if not holder:
        raise Refused("This bar is no longer in the list")
    waiting = (await acq.backend.get("queue/get"))["items"]
    owner = {s["id"]: s["holder_id"] for s in catalogue.get("samples", [])}
    uids = [u for seg in segments(waiting, owner) if seg["bar"] == holder["id"] for u in seg["uids"]]
    by_uid = {i["item_uid"]: i for i in waiting}
    while uids and uids[-1] == waiting[-1]["item_uid"] and by_uid[uids[-1]].get("name") in TAIL and len(uids) > 1:  # what ends the night stays, whichever bar was last
        uids.pop()
        waiting = waiting[:-1]
    cut = (notes.read().get("interrupted") or {}).get("to") == holder["id"]
    if not uids and not cut:
        raise Refused(f"{holder['name']} has nothing waiting in the queue")
    if uids:
        status = await acq.backend.read("status")
        await acq.backend.queue_controls.edit("remove", uids, status.get("plan_queue_uid"))
    await asyncio.to_thread(notes.edit, lambda n: n.pop("interrupted", None) if (n.get("interrupted") or {}).get("to") == holder["id"] else None)
    acq.exchange_time = -float("inf")
    message = f"{holder['name']} is left out tonight: {len(uids)} {'step' if len(uids) == 1 else 'steps'} removed."
    if body.get("go_on"):
        rest = (await acq.backend.get("queue/get"))["items"]
        if not rest:
            return dict(message=message + " Nothing else waits.")
        view = await state(acq)
        if view.get("why_not_load"):
            return dict(message=f"{message} The queue was not started: {view['why_not_load']}")
        try:
            status = await acq.backend.read("status")
            await acq.backend.queue_controls.run("start", status.get("plan_queue_uid"))
            message += " The queue goes on with the next bar."
        except Refused as exc:
            message += f" The queue was not started: {exc}"
    return dict(message=message)
