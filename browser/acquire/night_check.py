"""Before the queue starts: how many positions nobody looked at, how often it will stop and wait, and the ways to look first.

A tour brings every bar with unseen positions to the stage, one after the other, and stops at its first film; the stops put the same look
into a queue that is made already. Both only add steps to the queue.
"""

import asyncio
import time

from . import shutters
from .commissioning import Refused
from .describe import describe
from .fates import blocks_of
from .planner import EXCHANGE_SECONDS

LOADS = ("load_sample", "align_sample", "align_samples")
HOLDS = ("queue_stop", "wait_for_go")


def first_load(items):
    """Holder, sample id, version and reach of the first go-to step of these items, or None."""
    for item in items:
        if item.get("name") in LOADS and len(item.get("args") or []) >= 4:
            a = item["args"]
            return (a[0], a[1][0][0], a[1][0][1], a[2]) if item["name"] == "align_samples" else (a[0], a[1], a[2], a[3])
    return None


async def read(acq, positions=True):
    """The waiting queue, its bars as blocks (the one on the stage first, without an exchange), and what is known of their positions."""
    items = (await acq.backend.get("queue/get"))["items"]
    known = [describe(i) for i in items]
    by_uid = {i["item_uid"]: i for i in items}
    blocks = blocks_of(items, known) or [dict(holder_id=None, uids=[i["item_uid"] for i in items], scans=0, seconds=0, owners=[])]
    ids = list(dict.fromkeys(d["sample_id"] for d in known if d["data"] and d["sample_id"]))
    looked = await asyncio.to_thread(acq.samples().looked_at, ids) if ids and positions else []
    mine = []
    for block in blocks:
        part = [by_uid[u] for u in block["uids"]]
        load = first_load(part)
        mine.append(dict(block, items=part, load=load, holder=block["holder_id"] or (load or [None])[0],
                         samples={d["sample_id"] for i, d in zip(items, known) if i["item_uid"] in block["uids"] and d["sample_id"]}))
    return items, mine, looked


async def summary(acq):
    """What the waiting queue would do about positions, for the question at Start."""
    items, blocks, looked = await read(acq)
    placed = [row for row in looked if row[4] != "none"]
    never = [row for row in placed if row[4] in ("worked", "taken")]
    bars = []
    for block in blocks:
        unseen = [row for row in never if row[0] in block["samples"]]
        if unseen and block["load"]:
            bars.append(dict(holder_id=block["holder"], name=unseen[0][3] or "the bar on the stage", unseen=len(unseen), total=sum(row[0] in block["samples"] for row in placed)))
    lead = blocks[0]["holder"] if blocks and not blocks[0]["holder_id"] else None
    back = bool(bars and lead and bars[-1]["holder_id"] != lead)
    holds = [i for i in items if i.get("name") in HOLDS]
    caps = acq.backend.controls.caps or {}
    limit = caps.get("wait_timeout", "")
    exchanges = len(bars) - (1 if bars and lead and bars[0]["holder_id"] == lead else 0) + back
    return dict(positions=len(placed), never=len(never), worked=sum(r[4] == "worked" for r in never), taken=sum(r[4] == "taken" for r in never), bars=bars,
                exchanges=sum(i.get("name") == "exchange_holder" for i in items), stops=len(holds), tour=dict(exchanges=exchanges, seconds=exchanges * EXCHANGE_SECONDS),
                by_itself=sorted({(i.get("kwargs") or {}).get(limit) for i in holds if limit and (i.get("kwargs") or {}).get(limit)}),
                can_wait="wait_for_go" in (caps.get("plans") or []), can_time_out=bool(limit))


def hold(caps, message, seconds):
    """What makes the queue wait for a person: the worker's wait for Go, ending by itself after `seconds` if it can, else a stop."""
    if "wait_for_go" not in (caps.get("plans") or []):
        return dict(item_type="instruction", name="queue_stop")
    limit = {caps["wait_timeout"]: seconds} if caps.get("wait_timeout") and seconds else {}
    return dict(item_type="plan", name="wait_for_go", args=[message], **({"kwargs": limit} if limit else {}))


async def checked(acq, expected):
    status = await acq.backend.read("status")
    if not expected or expected != status.get("plan_queue_uid"):
        raise Refused("The queue changed. Look at it again")


async def tour(acq, expected):
    """In front of the queue: each bar with unseen positions comes to the stage and the queue stops at its first film. Then the bar the queue starts with comes back."""
    await checked(acq, expected)
    items, blocks, looked = await read(acq)
    found = await summary(acq)
    if not found["bars"]:
        raise Refused("There is nothing to look at: every position was looked at")
    lead = blocks[0]["holder"] if blocks and not blocks[0]["holder_id"] else None
    by_holder = {b["holder"]: b for b in blocks}
    steps, here = [], lead
    for bar in found["bars"]:
        if bar["holder_id"] != here:
            steps.append(dict(item_type="plan", name="exchange_holder", args=[bar["holder_id"]]))
        steps += [dict(item_type="plan", name="load_sample", args=list(by_holder[bar["holder_id"]]["load"])), dict(item_type="instruction", name="queue_stop")]
        here = bar["holder_id"]
    if lead and here != lead:
        steps.append(dict(item_type="plan", name="exchange_holder", args=[lead]))
    await acq.add_batch({"items": steps, "pos": "front"})
    acq.looks_asked.update(by_holder[b["holder_id"]]["load"][1] for b in found["bars"])
    return dict(added=len(steps), bars=len(found["bars"]), exchanges=sum(s["name"] == "exchange_holder" for s in steps), expected=(await acq.backend.read("status")).get("plan_queue_uid"))


async def stops(acq, expected, seconds):
    """After the exchange of each bar with unseen positions: go to its first film and wait for the person."""
    await checked(acq, expected)
    items, blocks, looked = await read(acq)
    found = await summary(acq)
    unseen = {b["holder_id"]: b for b in found["bars"]}
    caps, added = acq.backend.controls.caps or {}, 0
    for block in blocks:
        part = block["items"]
        if block["holder"] not in unseen or any(i.get("name") in HOLDS for i in part[:3]):
            continue
        after = next((n + 1 for n, i in enumerate(part) if i.get("name") == "exchange_holder"), 0)  # behind the exchange and the step that opens the shutter
        after += after < len(part) and part[after].get("name") == "shopen"
        words = f"Look on the camera: is {unseen[block['holder']]['name']} the right bar, and is its first film in the beam? Press Go. If it went in the other way round, say so on Camera or Samples"
        steps = [dict(item_type="plan", name="load_sample", args=list(block["load"])), hold(caps, words, seconds)]
        acq.looks_asked.add(block["load"][1])
        await acq.add_batch({"items": steps, **({"before_uid": part[after]["item_uid"]} if after < len(part) else {"pos": "back"})})
        added += 1
    return dict(added=added, expected=(await acq.backend.read("status")).get("plan_queue_uid"))


async def bar_now(acq, expected, uids):
    """For a change at midnight: the film that runs is finished, then this bar. What is left of the bar that runs waits behind it, and the bar comes back for it."""
    await checked(acq, expected)
    items, blocks, _ = await read(acq)
    lead = blocks[0] if blocks and not blocks[0]["holder_id"] else None
    mine = next((b for b in blocks if b["holder_id"] and b["uids"] == uids), None)
    if mine is None:
        raise Refused("The queue changed. Look at it again")
    before = (lead or blocks[0])["uids"][0] if (lead or blocks[0])["uids"] else None
    if lead and lead["uids"]:
        if not lead["holder"]:
            raise Refused("Finch cannot tell which bar is on the stage from what waits, so it cannot bring it back. Use Next instead")
        await acq.add_batch({"items": [dict(item_type="plan", name="exchange_holder", args=[lead["holder"]])], "before_uid": lead["uids"][0]})
        again = (await acq.backend.get("queue/get"))["items"]
        at = next(n for n, i in enumerate(again) if i["item_uid"] == lead["uids"][0])
        while at > 0 and again[at - 1].get("name") in ("shopen", "exchange_holder", "shclose"):  # the exchange back, with its shutter steps, stays together
            at -= 1
        before = again[at]["item_uid"]
    status = await acq.backend.read("status")
    return dict(message=await acq.backend.queue_controls.edit("move", uids, status.get("plan_queue_uid"), before=before))


def clock(t):
    return time.strftime("%H:%M", time.localtime(t))


def timeline(items, known, names, mounted, begin, limit=""):
    """The waits for a person in the waiting queue, with the time each is reached if nobody is slow: [dict(uid, kind, bar, at, seconds, look, text)].

    A wait after a go-to step is the look at a bar's first film (the tour, the stops, the check of a bar put in by hand). A stop that stands
    alone is somebody's change of bar by hand, or a stop he put there himself: going home cannot cancel that.
    """
    found, at, bar, before = [], begin, mounted, None
    for item, info in zip(items, known):
        if item.get("name") == "exchange_holder" and item.get("args"):
            bar = item["args"][0]
        if item.get("name") in HOLDS:
            wait = (item.get("kwargs") or {}).get(limit) if limit and item.get("name") == "wait_for_go" else None
            where = names.get(bar, "the bar on the stage")
            found.append(dict(uid=item["item_uid"], kind="go" if item["name"] == "wait_for_go" else "stop", bar=where, at=at, seconds=wait, look=bool(before and before.get("name") in LOADS),
                              text=f"It will wait at {where} about {clock(at)} " + (f"for up to {round(wait / 60)} min, then it goes on" if wait else
                                                                                       f"until somebody presses {'Go' if item['name'] == 'wait_for_go' else 'Start'}")))
            at += wait or 0
        at += info["seconds"] or 0
        before = item
    return found


def one_line(waits):
    """The waits of a night in one sentence, or ''."""
    hard = [w for w in waits if not w["seconds"]]
    if not hard:
        return ""
    more = len(hard) - 1
    return hard[0]["text"] + (f", and {more} more {'time' if more == 1 else 'times'} later" if more else "") + "."


async def waits(acq):
    """What will stop the night for a person, and when."""
    items, blocks, _ = await read(acq, positions=False)
    known = [describe(i) for i in items]
    held = acq.backend.state.get("running_item") or {}
    caps = acq.backend.controls.caps or {}
    marks = await asyncio.to_thread(acq.samples().bars)
    mounted = marks.get("mounted")
    found = timeline(items, known, marks["names"], mounted, time.time(), caps.get("wait_timeout", ""))
    now = dict(waiting=bool(held.get("waits")), text=f"It waits now for somebody to press Go." if held.get("waits") else "")
    return dict(waits=found, line=one_line(found), running=now, can_time_out=bool(caps.get("wait_timeout")), can_wait="wait_for_go" in (caps.get("plans") or []),
                hand=sum(1 for w in found if w["kind"] == "stop" and not w["look"]))


async def release(acq, expected, how, seconds=600):
    """Going home: nobody will press Go. `how` is "skip" (the waits at a first film go away), "time" (they end by themselves after `seconds`) or "leave"."""
    if how == "leave":
        return dict(message="The waits stay. The night will wait for Go.")
    if how not in ("skip", "time"):
        raise Refused("Choose: go on without looking, go on by itself after a time, or leave it")
    await checked(acq, expected)
    items, blocks, _ = await read(acq, positions=False)
    caps = acq.backend.controls.caps or {}
    if how == "time" and not caps.get("wait_timeout"):
        raise Refused("The worker cannot go on by itself after a time yet (its wait_for_go has no time limit). Choose to go on without looking, or leave it")
    known = [describe(i) for i in items]
    mounted = (await asyncio.to_thread(acq.samples().bars)).get("mounted")
    found = [w for w in timeline(items, known, {}, mounted, time.time(), caps.get("wait_timeout", "")) if w["kind"] == "go" or w["look"]]
    by_uid = {i["item_uid"]: n for n, i in enumerate(items)}
    changed = 0
    for w in found:
        n = by_uid[w["uid"]]
        if how == "time" and (w["seconds"] or 0) >= seconds:
            continue
        if how == "time":
            words = (items[n].get("args") or [""])[0] or "Look on the camera, then press Go"
            nxt = items[n + 1]["item_uid"] if n + 1 < len(items) else None
            await acq.raw_batch({"items": [hold(caps, words, seconds)], **({"before_uid": nxt} if nxt else {"pos": "back"})})
        changed += 1
    doomed = [w["uid"] for w in found if not (how == "time" and (w["seconds"] or 0) >= seconds)]
    if doomed:
        await acq.backend.queue_controls.post("queue/item/remove/batch", {"uids": doomed})
    held = acq.backend.state.get("running_item") or {}
    let_go = bool(held.get("waits"))
    if let_go:
        await acq.controls.go({})
    kept = await timeline_after(acq)
    return dict(message=f"{changed} {'wait' if changed == 1 else 'waits'} {'removed' if how == 'skip' else 'now end by themselves after ' + str(round(seconds / 60)) + ' min'}"
                        f"{'; the wait that runs was let go' if let_go else ''}." + (f" {kept}" if kept else ""), changed=changed)


async def timeline_after(acq):
    left = (await waits(acq))
    return one_line(left["waits"]) and f"Still: {one_line(left['waits'])}"


async def check(acq):
    """The dry run: everything Finch knows that could stop the night or spoil it, in one list. Changes nothing."""
    items, blocks, looked = await read(acq)
    known = [describe(i) for i in items]
    marks = await asyncio.to_thread(acq.samples().bars)
    names, places, mounted = marks["names"], marks["places"], marks["mounted"]
    found = await summary(acq)
    shown = await waits(acq)
    status = await acq.beamline_state(max_age=1) or {}
    view = await acq.exchange_view()
    lines = []

    def say(level, label, text):
        lines.append(dict(level=level, label=label, text=text))

    scans, seconds = sum(bool(k["data"]) for k in known), sum(k["seconds"] or 0 for k in known)
    begin, asked = time.time(), sum(w["seconds"] or 0 for w in shown["waits"])
    if not scans:
        say("stop", "Queue", "Nothing to measure waits in the queue.")
    else:
        say("ok", "Queue", f"{scans} {'scan waits' if scans == 1 else 'scans wait'}, at least {seconds / 3600:.1f} h. It ends about {clock(begin + seconds + asked)} if nobody is slow.")
    exchanges = [i for i in items if i.get("name") == "exchange_holder"]
    photon = (status.get("shutters") or {}).get("photon")
    missing = shutters.mend(items)
    bad = shutters.problems(items, photon if photon in ("open", "closed") else None)
    for problem in bad:
        say("stop" if problem["level"] == "stop" else "warn", "Photon shutter", problem["text"] + ".")
    if missing:
        say("warn", "Photon shutter", f"{len(missing)} shutter {'step is' if len(missing) == 1 else 'steps are'} missing around exchanges. Start puts them in.")
    if not bad and not missing:
        say("ok", "Photon shutter", f"Each of the {len(exchanges)} exchanges closes the photon shutter itself and opens it again." if exchanges else "No exchange comes: the shutter stays as it is.")
    wrong = acq.other_bar([dict(name=i.get("name"), holder_id=(i.get("args") or [None])[0]) for i in items], marks) if acq.bookmarks is not None else ""
    if wrong:
        say("stop", "Bar on the stage", wrong + ".")
    if exchanges or view.get("configured"):
        stage = (view.get("on_stage") or {})
        if stage.get("kind") == "bar":
            say("ok", "Bar on the stage", stage["text"])
        elif stage.get("kind") in ("hand", "moving") or not exchanges:
            say("warn", "Bar on the stage", stage.get("text") or "Not known.")
        elif stage.get("kind"):
            say("stop", "Bar on the stage", stage["text"])
        seen = {p["holder_id"]: p for p in view.get("places") or [] if p.get("holder_id")}
        lost = [names.get(i["args"][0], "a bar") for i in exchanges if not places.get(i["args"][0])]
        empty = [f"{names.get(h)} (place {places.get(h)})" for h in dict.fromkeys(i["args"][0] for i in exchanges) if (seen.get(h) or {}).get("seen") == "empty"]
        if lost:
            say("stop", "Bars in places", f"{', '.join(dict.fromkeys(lost))} {'has' if len(set(lost)) == 1 else 'have'} no place in the sample exchanger.")
        elif empty:
            say("stop", "Bars in places", f"The sensor says empty where {', '.join(empty)} should be kept. Press Look again on the Sample exchanger page.")
        elif exchanges:
            say("ok", "Bars in places", f"All {len(set(i['args'][0] for i in exchanges))} bars that come are in places of the exchanger.")
        safe = view.get("safe") or {}
        if view.get("configured") and exchanges and not view.get("stage_confirmed"):
            say("stop", "Special stage", "Nobody has answered the question whether a special stage is on the sample stage (Sample exchanger page). Nothing is loaded before it is answered.")
        elif view.get("configured") and safe.get("level") in ("bad",):
            say("stop", "Exchanger", safe["text"])
        elif view.get("configured") and safe.get("level") in ("open",):
            say("warn", "Exchanger", safe["text"])
        if (view.get("homing") or {}).get("pending"):
            say("stop" if exchanges else "warn", "Homing", "The stage motors (SmarActs) were not homed after a bar was loaded by hand.")
    hard = [w for w in shown["waits"] if not w["seconds"]]
    for w in shown["waits"]:
        if w["kind"] == "stop" and not w["look"]:
            say("stop", "Wait for a person", w["text"] + ". Somebody must change the bar by hand: going home cannot cancel it.")
        elif w["seconds"]:
            say("warn", "Wait for a person", w["text"] + ".")
        else:
            say("stop", "Wait for a person", w["text"] + ". Going home can cancel it.")
    if not hard:
        say("ok", "Wait for a person", "Nothing in the queue waits for somebody." if not shown["waits"] else "Every wait ends by itself.")
    if found["never"]:
        say("warn", "Positions", f"{found['never']} of {found['positions']} positions were never looked at ({found['worked']} worked out, {found['taken']} taken over). Films may be missed if a bar sits differently.")
    else:
        say("ok", "Positions", "Every position was looked at.")
    if status.get("ring_current") is not None and not status["ring_current"] >= 100:
        say("warn", "Beam", "There is no beam in the ring now." + (" The RunEngine waits for it by itself." if status.get("waits_for_beam") else " Images taken now are empty."))
    stops = sum(line["level"] == "stop" for line in lines)
    return dict(lines=lines, stops=stops, warns=sum(line["level"] == "warn" for line in lines), green=stops == 0, ends=begin + seconds + asked if scans else None,
                headline="Nothing that Finch knows of can stop this night." if not stops else f"{stops} {'thing' if stops == 1 else 'things'} will stop this night.")
