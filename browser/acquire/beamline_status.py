"""One read-only snapshot of the beamline for the status bar. Nothing here writes."""

import json
from time import time

from . import readbacks
from .addresses import BOOK, LAKESHORE, LINKAM, SETUP, STATUS
from .readbacks import attenuation, foils, number, photon_energy
from .shared_redis import redis_client

HEATERS = "swaxsconfig:finch.heaters"  # {"linkam": in use, "lakeshore": in use}, for all windows
HEATERS_USED = dict(linkam=True, lakeshore=False)
DIRECT_BEAM = "swaxsstatus:direct_beam"  # staff hold the fast shutter open; the worker writes and ends it
VENTED_TORR, PUMPED_TORR = 700, 0.007


def use_heater(store, heater, used):
    now = store.ask(3, HEATERS)[0] or {}
    store.clients[3].set(HEATERS, json.dumps({**now, heater: used}))


def direct_beam(store, sure=False):
    """The mode while staff hold the fast shutter open. `sure` raises when Redis does not answer, instead of saying no."""
    read = getattr(store, "ask", store.read) if store and sure else store and store.read
    mode = read(3, DIRECT_BEAM)[0] if store else None
    return mode if mode and mode.get("active") else None


class StatusStore:
    """Flags the worker publishes, and the metadata every new run will carry."""

    def __init__(self, connect=None):
        self.connect = connect or redis_client
        self.clients = {}

    def read(self, db, *keys):
        try:
            return self.ask(db, *keys)
        except Exception:
            return [None] * len(keys)  # shown as unknown

    def ask(self, db, *keys):
        return [json.loads(v) if v is not None else None for v in self.raw(db, *keys)]

    def raw(self, db, *keys):
        if db not in self.clients:
            self.clients[db] = self.connect(db)
        return self.clients[db].mget(keys)

    def chamber(self):
        return self.read(3, "swaxsstatus:chamber")[0]

    def close(self):
        for client in self.clients.values():
            client.close()


LOGIN = "smi-md-"  # where nslsii 0.14 and later keep the RunEngine's metadata; before, there was no prefix


def login_records(store, *names):
    """The login and proposal of the worker, whichever nslsii it runs. The new records count if there are any."""
    new = store.read(0, *(LOGIN + n for n in ("start_datetime", *names)))
    return new[1:] if new[0] is not None else store.read(0, *names)


def position(raw, opened, closed):
    return "open" if raw in opened else "closed" if raw in closed else "unknown"


def pressure_torr(raw):
    """The gauge reports text, with its own forms for under and over range."""
    text = str(raw or "").strip()
    return 1e-3 if text.startswith("LO") else number(text.lstrip("<>"))


def chamber_state(pressure, published):
    state = (published or {}).get("state")
    if state in ("pumping", "venting", "failed", "cancelled"):
        return state
    if pressure is None:
        return "unknown"
    return "vented" if pressure >= VENTED_TORR else "pumped" if pressure <= PUMPED_TORR else "between"


def beamline_status(store):
    raw = readbacks.read_many({**{name: BOOK.get(name) for name in STATUS}, **foils()})
    # A controller that nobody uses can still answer now and then, which would come and go on every page.
    use = {**HEATERS_USED, **(store.read(3, HEATERS)[0] or {})}
    linkam = readbacks.read_numbers({name: BOOK.get(f"linkam_{name}") for name in LINKAM if use["linkam"]})
    lakeshore = readbacks.read_numbers({name: BOOK.get(f"lakeshore_{name}") for name in LAKESHORE if use["lakeshore"]})
    setup = readbacks.read_numbers({name: BOOK.get(name) for name in SETUP})
    chamber, busy, down = store.read(3, "swaxsstatus:chamber", "swaxsstatus:re_busy", "swaxsstatus:beam_down")
    # The RunEngine's own metadata, which every new run carries.
    proposal, project, about, cycle = login_records(store, "data_session", "project_name", "proposal", "cycle")
    about = about if isinstance(about, dict) else {}
    energy, pressure, fast = photon_energy(raw), pressure_torr(raw["pressure"]), number(raw["fast"])
    return dict(
        ring_current=number(raw["ring_current"]),
        # The worker's suspenders wait for the ring, unless it was started for work without beam.
        waits_for_beam=not (isinstance(down, dict) and down.get("beam_down")),
        ring_mode=raw["ring_mode"],
        beam_monitor=number(raw["beam_monitor"]),
        energy=energy,
        attenuation=attenuation(raw, energy),
        waxs_arc=number(raw["waxs_arc"]),
        shutters=dict(
            front_end=position(raw["front_end"], ("Open",), ("Closed",)),
            photon=position(raw["photon"], ("Open",), ("Not Open", "Closed")),
            # The controller output is 0 V when open and 7 V when closed.
            fast="unknown" if fast is None else "open" if abs(fast) < 0.1
            else "closed" if abs(fast - 7) < 0.1 else "unknown",
        ),
        chamber=dict(
            state=chamber_state(pressure, chamber),
            pressure=pressure,
            **{k: (chamber or {}).get(k) for k in ("step", "error", "warning", "elapsed_s")},
        ),
        direct_beam=direct_beam(store),
        xbpm2=setup["xbpm2_sum"],
        xbpm3=setup["xbpm3_sum"],
        # The signals disable the loops: 0 is on.
        saxs_z=setup["saxs_z"],
        saxs_moving=None if setup["saxs_moving"] is None else setup["saxs_moving"] == 0,
        feedback=dict(pitch=None if setup["feedback_pitch"] is None else setup["feedback_pitch"] == 0,
                      roll=None if setup["feedback_roll"] is None else setup["feedback_roll"] == 0),
        linkam=dict({**dict.fromkeys(LINKAM), **linkam}, heating=linkam.get("heating") == 1, used=use["linkam"]),
        # Without a sensor it reports absolute zero.
        lakeshore=dict(temperature=t if (t := lakeshore.get("temperature")) is not None and -270 < t < 1000 else None,
                       setpoint=None if lakeshore.get("setpoint") is None else round(lakeshore["setpoint"] - 273.15, 2), heating=bool(lakeshore.get("range")), used=use["lakeshore"]),
        detectors=dict(saxs=raw["saxs_detector"], waxs=raw["waxs_detector"]),
        scan={k: busy.get(k) for k in ("plan", "scan_id", "sample_name", "since")} if busy else None,
        proposal=proposal,
        project=project,
        proposal_title=about.get("title"),
        proposal_pi=about.get("pi_name"),
        cycle=cycle,
        problem="The beamline addresses are not in Redis, so readings are unknown. Ask staff to import them."
        if BOOK.missing else None,
        timestamp=time(),
    )
