"""In which order the bars of a batch are visited, and how many exchanges that costs. Pure: no Redis, no hardware."""


def bar_order(holders, present, order=()):
    """The bars as they will come: the wished order first, else the one on the stage, then the rest as they were chosen."""
    wished = [h for h in dict.fromkeys(order) if h in holders]
    rest = [h for h in holders if h not in wished]
    if not wished and present in rest:
        rest.remove(present)
        rest.insert(0, present)
    return wished + rest


def visits(places, mounted, important=(), order=()):
    """[(holder, [places])] in the order the bars are visited. Without wishes each bar is visited once, the one on the stage first, which is the fewest exchanges.

    `important` are samples to measure first: their bars come before the rest, and a bar with both is visited twice.
    """
    def group(chosen, present):
        found = {}
        for place in chosen:
            found.setdefault(place.holder_id, []).append(place)
        return [(h, found[h]) for h in bar_order(list(found), present, order)]

    special = [p for p in places if p.id in set(important)]
    if not special or len(special) == len(places):
        return group(places, mounted)
    first = group(special, mounted)
    rest = group([p for p in places if p.id not in set(important)], first[-1][0])
    if rest[0][0] == first[-1][0]:  # the bar it ends on goes on without an exchange
        first[-1] = (first[-1][0], first[-1][1] + rest.pop(0)[1])
    return first + rest


def exchanges(sequence, mounted):
    """How many times a bar has to be changed."""
    count, present = 0, mounted
    for holder, _ in sequence:
        count += holder != present
        present = holder
    return count


def last_bar(waiting):
    """The bar that is on the stage when what already waits in the queue has run, or None if the queue names none."""
    for item in reversed(waiting):
        if item.get("name") in ("exchange_holder", "load_sample", "align_sample", "align_samples") and item.get("args"):
            return item["args"][0]
    return None
