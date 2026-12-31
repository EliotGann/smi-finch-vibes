"""Before the queue starts: how many positions nobody looked at, how often it will stop and wait, and the ways to look first.

A tour brings every bar with unseen positions to the stage, one after the other, and stops at its first film; the stops put the same look
into a queue that is made already. Both only add steps to the queue.
"""

import asyncio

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


async def read(acq):
    """The waiting queue, its bars as blocks (the one on the stage first, without an exchange), and what is known of their positions."""
    items = (await acq.backend.get("queue/get"))["items"]
    known = [describe(i) for i in items]
    by_uid = {i["item_uid"]: i for i in items}
    blocks = blocks_of(items, known) or [dict(holder_id=None, uids=[i["item_uid"] for i in items], scans=0, seconds=0, owners=[])]
    ids = list(dict.fromkeys(d["sample_id"] for d in known if d["data"] and d["sample_id"]))
    looked = await asyncio.to_thread(acq.samples().looked_at, ids) if ids else []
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
    return dict(added=len(steps), bars=len(found["bars"]), exchanges=sum(s["name"] == "exchange_holder" for s in steps))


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
        after = 1 if part and part[0].get("name") == "exchange_holder" else 0
        words = f"Look on the camera: is {unseen[block['holder']]['name']} the right bar, and is its first film in the beam? Press Go. If it went in the other way round, say so on Camera or Samples"
        steps = [dict(item_type="plan", name="load_sample", args=list(block["load"])), hold(caps, words, seconds)]
        await acq.add_batch({"items": steps, **({"before_uid": part[after]["item_uid"]} if after < len(part) else {"pos": "back"})})
        added += 1
    return dict(added=added)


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
        before = again[at - 1]["item_uid"]
    status = await acq.backend.read("status")
    return dict(message=await acq.backend.queue_controls.edit("move", uids, status.get("plan_queue_uid"), before=before))
