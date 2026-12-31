"""Finding scans quickly: proposals come from the facility API, and Tiled is asked only small questions.

Measured on smi/migration (3 million runs): counting one cycle takes 23 s and its newest page 10 s, while
the newest page of everything, or of one proposal in one cycle, takes 0.1 to 1 s. The first request for a
proposal nobody has read lately can still take half a minute. So nothing waits for a count.

Outside the lab there is Tiled but no facility API. Then someone can type a proposal number at once, while
Tiled is asked for the list, which takes 10 s for the current cycle and may fail for an older one.
"""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import threading
import time

import httpx
from smi_browser import _tiled as tb, nsls2api

COMMISSIONING = "commissioning"
FIELDS = "{start: {%s}, stop: {exit_status: stop.exit_status, num_events: stop.num_events}}" % ", ".join(
    [f"{k}: start.{k}" for k in ("uid", "scan_id", "time", "plan_name", "sample_name", "sample", "Sample",
                                 "data_session", "institution", "proposal_id", "detectors", "motors", "num_points", "sample_id", "background")]
    + ["project: start.project_name"]
    + ["energy_ev: start.beamline_attenuators.energy_eV"])


def special(cat, filters):
    """Apply the filters on numbers, which the shared helpers would search as text, and return the others."""
    from tiled.queries import Comparison, Eq

    rest = []
    for kind, key, value in filters:
        if kind == "scan":
            cat = cat.search(Eq("scan_id", int(value)))
        elif kind in ("since", "before"):
            cat = cat.search(Comparison("ge" if kind == "since" else "lt", "time", float(value)))
        else:
            rest.append([kind, key, value])
    return cat, rest


def page(cat, filters, offset, limit):
    """Newest first. Without a total, which would cost far more than the rows."""
    node = tb._apply_filters(cat, filters)
    reply = node.context.http_client.get(node.item["links"]["search"], params={
        **getattr(node, "_queries_as_params", {}), "sort": "-", "page[offset]": str(offset), "page[limit]": str(limit),
        "fields": "metadata", "select_metadata": FIELDS, "omit_links": "true"})
    reply.raise_for_status()
    rows = []
    for item in reply.json()["data"]:
        found = item["attributes"]["metadata"]["selected"]
        kept = {part: {k: v for k, v in (found.get(part) or {}).items() if v is not None} for part in ("start", "stop")}
        row = tb._summary_from_rest_item({"id": item["id"], "attributes": {"metadata": kept}})
        start = kept["start"]
        rows.append(dict(row, motors=start.get("motors") or [], num_points=start.get("num_points"), energy_ev=start.get("energy_ev"),
                         sample_id=start.get("sample_id"), background=start.get("background"), project=start.get("project")))
    return rows


def find(cat, numbers):
    """The runs of these scan numbers, newest first. One question, not one for each number."""
    from tiled.queries import In

    return page(cat.search(In("scan_id", [int(n) for n in numbers])), [], 0, 100)


def cycles_until(day):
    """The current cycle by the calendar, and those before it, for when the facility cannot be asked."""
    year, part = day.year, (day.month - 1) // 4 + 1
    return [f"{y}-{p}" for y in range(year, 2016, -1) for p in (3, 2, 1) if (y, p) <= (year, part)]


def name(user):
    return f"{user.get('first_name') or ''} {user.get('last_name') or ''}".strip()


class Proposals:
    """The proposals someone may read, from the facility API, kept for ten minutes."""

    def __init__(self, transport=None):
        self.transport = transport
        self.lock, self.probing = threading.Lock(), threading.Lock()
        self.kept = {}
        self.special = set()
        self.asked = {}  # without the API: whether a proposal has commissioning scans
        self.reached = None

    def online(self):
        """Whether the facility API answers. A failure is remembered for a minute: finding out takes seconds."""
        with self.probing:
            if self.reached is None or time.monotonic() - self.reached[1] > (600 if self.reached[0] else 60):
                self.reached = nsls2api.api_reachable(), time.monotonic()
            return self.reached[0]

    def fetch(self, client, path):
        at, value = self.kept.get(path, (0, None))
        if value is None or time.monotonic() - at > 600:
            value = client.get(path).raise_for_status().json()
            self.kept[path] = time.monotonic(), value
        return value

    def listing(self, user, cycle):
        """Those the user is an experimenter on and, for beamline staff, all others of the beamline."""
        tla = nsls2api.BEAMLINE.lower()
        with self.lock, httpx.Client(base_url=nsls2api.API_BASE, timeout=15, transport=self.transport) as client, \
                ThreadPoolExecutor(8) as pool:
            def get(path):
                return self.fetch(client, path)

            paths = [f"/data-session/{user}", f"/proposals/recent/1000?beamline={tla}", f"/proposals/commissioning?beamline={tla}"]
            if cycle and cycle != COMMISSIONING:
                paths.append(f"/facility/nsls2/cycle/{cycle}/proposals")
            access, recent, special, *valid = pool.map(get, paths)
            staff = tla in [b.lower() for b in access.get("beamline_all_access") or []]
            own = {s.removeprefix("pass-") for s in access["data_sessions"]}
            self.special = set(special["commissioning_proposals"])
            titles = {p["proposal_id"]: p.get("title") or "" for p in recent["proposals"]}
            titles.update({n: "" for n in self.special - set(titles)})
            wanted = [n for n in titles if staff or n in own]
            if cycle == COMMISSIONING:
                wanted = [n for n in wanted if n in self.special]
            elif valid:
                wanted = [n for n in wanted if n in valid[0]["proposals"] or n in self.special]

            def one(number):
                row = dict(id=number, session="pass-" + number, title=titles[number], pi="", team=[],
                           own=number in own, commissioning=number in self.special)
                if not cycle and not row["own"]:
                    return row  # hundreds of them: the title is enough
                try:
                    record = get(f"/proposal/{number}")["proposal"]
                except (httpx.HTTPError, KeyError, ValueError):
                    return row
                users = record.get("users") or []
                if valid and row["commissioning"] and cycle not in (record.get("cycles") or []):
                    return None
                return dict(row, title=record.get("title") or row["title"], session=record.get("data_session") or row["session"],
                            pi=", ".join(name(u) for u in users if u.get("is_pi")), team=[name(u) for u in users if not u.get("is_pi")])
            rows = [r for r in pool.map(one, wanted) if r]
        return dict(staff=staff, proposals=sorted(rows, key=lambda r: (not r["own"], -int(r["id"]))))

    def from_tiled(self, cat, user, cycle, current):
        """The same list without the API: only proposals with scans, and slowly."""
        if not cycle:
            return dict(staff=False, tiled=True, proposals=[], counts={})
        at, value = self.kept.get((user, cycle), (0, None))
        if value and time.monotonic() - at < 600:
            return value

        def sessions(which):
            found = tb.distinct_values(cat, key="data_session", unified_filters=[("exact", "cycle", which)],
                                       counts=True, size_limit=0, timeout=60)
            if found is None:
                raise TimeoutError
            return [(str(v["value"]), v["count"], which) for v in found]

        def describe(entry):
            session, _, which = entry
            node = tb._apply_filters(cat, [("exact", "data_session", session), ("exact", "cycle", which)])
            try:
                reply = node.context.http_client.get(node.item["links"]["search"], params={
                    **node._queries_as_params, "sort": "-", "page[limit]": "1", "fields": "metadata",
                    "select_metadata": "{proposal: start.proposal}", "omit_links": "true"})
                record = reply.raise_for_status().json()["data"][0]["attributes"]["metadata"]["selected"]["proposal"] or {}
                title, pi = record.get("title") or "", record.get("pi_name") or ""
            except Exception:
                title = pi = ""  # the number and its scans are still worth showing
            return dict(id=session.removeprefix("pass-"), session=session, title=title, pi=pi, team=[], own=True,
                        commissioning=which == COMMISSIONING)
        try:
            with ThreadPoolExecutor(4) as pool:
                asked = [cycle, COMMISSIONING] if cycle == current else [cycle]
                entries = [e for part in pool.map(sessions, asked) for e in part]
                rows = list(pool.map(describe, entries))
        except Exception:
            return dict(staff=False, tiled=True, failed=True, proposals=[], counts={})
        self.special |= {r["id"] for r in rows if r["commissioning"]}
        value = dict(staff=False, tiled=True, proposals=sorted(rows, key=lambda r: r["id"], reverse=True),
                     counts={session: n for session, n, _ in entries})
        self.kept[user, cycle] = time.monotonic(), value
        return value

    def learn(self, filters, count):
        """Without the API's list, ask Tiled whether a typed proposal is a commissioning one."""
        session = next((f[2] for f in filters if f[1] == "data_session"), None)
        if not session or not any(f[1] == "cycle" for f in filters) or session in self.asked:
            return
        self.asked[session] = count([("exact", "data_session", session), ("exact", "cycle", COMMISSIONING)]) > 0
        if self.asked[session]:
            self.special.add(session.removeprefix("pass-"))

    def narrow(self, filters, current):
        """The same question in the form that Tiled answers fastest."""
        session = next((f[2] for f in filters if f[1] == "data_session"), None)
        # Their scans have the cycle "commissioning", whenever they were taken.
        if session and session.removeprefix("pass-") in self.special:
            return [f for f in filters if f[1] != "cycle"]
        # The newest scans of all are those of the current cycle.
        if [list(f) for f in filters] == [["exact", "cycle", current]]:
            return []
        return filters


class Counts:
    """Counts scans per proposal in the background, a few at a time, and tells what is known so far."""

    def __init__(self, count, workers=3):
        self.count, self.workers = count, workers
        self.lock = threading.Lock()
        self.kept = OrderedDict()
        self.running = None

    def get(self, key, sessions, max_age=120):
        with self.lock:
            entry = self.kept.get(key)
            if entry is None or entry["stop"] or (entry["done"] and time.monotonic() - entry["at"] > max_age):
                if self.running:
                    self.running["stop"] = not self.running["done"]
                known = entry["counts"] if entry else {}
                todo = sorted(sessions, key=lambda s: s in known)  # those still unknown first
                entry = self.kept[key] = self.running = dict(
                    cycle=key[1], counts=dict(known), todo=todo, left=len(todo), tried=set(), done=not todo, stop=False, at=time.monotonic())
                self.kept.move_to_end(key)
                while len(self.kept) > 12:
                    self.kept.popitem(last=False)
                for _ in range(min(self.workers, len(todo))):
                    threading.Thread(target=self.work, args=(entry,), daemon=True).start()
            return dict(counts=dict(entry["counts"]), done=entry["done"])

    def work(self, entry):
        while True:
            with self.lock:
                if entry["stop"] or not entry["todo"]:
                    return
                session = entry["todo"].pop(0)
            try:
                found = self.count((entry["cycle"], session))
            except Exception:
                found = None  # too slow or refused: once more at the end, when Tiled may have it at hand
            with self.lock:
                if found is None and session not in entry["tried"]:
                    entry["tried"].add(session)
                    entry["todo"].append(session)
                    continue
                if found is not None:
                    entry["counts"][session] = found
                entry["left"] -= 1
                entry["done"] = not entry["left"]
                entry["at"] = time.monotonic()

    def clear(self):
        with self.lock:
            if self.running:
                self.running["stop"] = True
            self.running = None
            self.kept.clear()
