"""The photon shutter and the exchanges of the waiting queue. Pure.

An exchange needs the photon shutter closed, and scans after it need it open. Neither may depend on what happens to stand next to
it in the queue, because a person moves, removes and adds bars. So every exchange_holder carries its own close step directly before
it and its own open step directly after it: the three move, stay and go together (`fates.blocks_of` counts the close step as part of
the exchange's bar). `mend` returns the steps that are missing; `problems` says, in words, what a queue would still do wrong.
"""

from .describe import describe

ALIGNS = ("align_sample", "align_samples")
EXCHANGE = "exchange_holder"


def needs_beam(item):
    return item.get("name") in ALIGNS or bool(describe(item)["data"])


def name(item):
    return item.get("name") if item else None


def mend(items):
    """The steps to add: [dict(item, before=uid, why)]. Every exchange gets a close step directly before it, and an open step directly after it
    if something that needs the beam follows before the next exchange (an exchange that ends the night leaves the shutter closed)."""
    fixes = []
    for i, item in enumerate(items):
        if name(item) != EXCHANGE:
            continue
        if name(items[i - 1] if i else None) != "shclose":
            fixes.append(dict(item=dict(item_type="plan", name="shclose"), before=item["item_uid"], why="closes the photon shutter before an exchange"))
        later = next((j for j in range(i + 1, len(items)) if name(items[j]) == EXCHANGE or needs_beam(items[j])), None)
        if later is not None and name(items[later]) != EXCHANGE and name(items[i + 1]) != "shopen" \
                and not any(name(items[j]) == "shopen" for j in range(i + 1, later)):
            fixes.append(dict(item=dict(item_type="plan", name="shopen"), before=items[i + 1]["item_uid"], why="opens the photon shutter after an exchange"))
    return fixes


def problems(items, now=None):
    """What these waiting steps would still get wrong: [dict(level, text, uid)]. `now` is the photon shutter as it is read: open, closed or None."""
    found, state, own = [], now, False
    for item in items:
        step = name(item)
        if step in ("shopen", "shclose"):
            state, own = "open" if step == "shopen" else "closed", True
        elif step == EXCHANGE:
            if state != "closed":
                found.append(dict(level="stop", uid=item["item_uid"], text="An exchange comes while the photon shutter may be open: the exchanger refuses then, and the night stops there"))
            state, own = "closed", True
        elif state == "closed" and needs_beam(item):
            found.append(dict(level="stop" if own else "warn", uid=item["item_uid"],
                              text="Scans come behind a closed photon shutter: the images would be empty" if own
                              else "The photon shutter is closed now and nothing in the queue opens it: the first images would be empty"))
            state = "open"
    return found
