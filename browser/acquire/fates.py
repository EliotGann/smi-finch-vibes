"""What the whole queue and its history say about each sample and each bar, beyond the first hundred items that the page lists. Pure."""

TAIL = ("shclose", "mv", "linkam_off", "lakeshore_off")  # what ends the last bar, and stays at the end of the queue


def blocks_of(items, known):
    """The bars that wait in the queue, in order: the one on the stage already (no exchange, holder None) and one for each exchange.

    A block is the steps from its exchange to the next; the steps that tidy up after the last one stay where they are.
    `items` are queue items, `known` their descriptions.
    """
    blocks = [dict(holder_id=None, uids=[], scans=0, seconds=0, owners=[])]
    for item, info in zip(items, known):
        if item.get("name") == "exchange_holder" and item.get("args"):
            blocks.append(dict(holder_id=item["args"][0], uids=[], scans=0, seconds=0, owners=[]))
        block = blocks[-1]
        block["uids"].append(item["item_uid"])
        block["scans"] += bool(info["data"])
        if info.get("owner") and info["owner"] not in block["owners"]:
            block["owners"].append(info["owner"])
        block["seconds"] += info["seconds"] or 0
    last = blocks[-1]
    tail = []
    while last["uids"] and items[len(items) - len(tail) - 1].get("name") in TAIL and len(tail) < len(last["uids"]):
        tail.append(last["uids"].pop())
    return blocks if len(blocks) > 1 else []


def fates_of(done):
    """{sample id: how its last scan ended} from finished items, oldest first, in the form of `summarize`."""
    found = {}
    for item in done:
        if item.get("data") and item.get("sample_id"):
            found[item["sample_id"]] = dict(outcome=item["outcome"], at=item["finished"], uid=item["uid"], run=(item.get("run_uids") or [None])[0])
    return found
