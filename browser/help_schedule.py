"""The SMI calendar for the Help page: who the local contact is and what is scheduled.

Names, proposal numbers and phone numbers are never in the repository. Staff load one file per cycle
(format in README.md); it is kept in the beamline's shared Redis next to the other Finch settings, and
only a window that is unlocked with the workstation password can read it.
"""

from datetime import datetime, time as clock, timedelta
import json
from pathlib import Path
import re
import socket
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from redis.exceptions import WatchError

from acquire.shared_redis import redis_client

DB = 3
KEY = "swaxsconfig:finch.schedule"
PREVIOUS = KEY + ".previous"
VERSION = 1
DAY_STARTS = clock(8)
KINDS = ("beamtime", "commissioning", "development", "maintenance", "studies", "interlock", "holiday", "other")
DARK = ("maintenance", "studies", "interlock", "holiday")
MOMENT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d$")
NAME = re.compile(r"^[a-z0-9_-]{1,30}$")
LARGEST = 300_000
TEXT = Path(__file__).parent / "help" / "help.json"


class Unavailable(Exception):
    """Redis cannot be reached from this computer."""


def text(value, where, longest=120, *, required=False):
    if not isinstance(value, str) or len(value) > longest or any(ord(c) < 32 for c in value):
        raise ValueError(f"{where} must be text of at most {longest} characters")
    value = value.strip()
    if required and not value:
        raise ValueError(f"{where} is empty")
    return value


def fields(item, where, allowed, required=()):
    if not isinstance(item, dict):
        raise ValueError(f"{where} must be an object {{...}}")
    unknown = sorted(set(item) - set(allowed))
    if unknown:
        raise ValueError(f"{where} has an unknown field: {', '.join(unknown)}. Allowed: {', '.join(allowed)}")
    missing = [name for name in required if name not in item]
    if missing:
        raise ValueError(f"{where} lacks: {', '.join(missing)}")


def moment(value, where):
    if not isinstance(value, str) or not MOMENT.match(value):
        raise ValueError(f"{where} must look like 2027-01-19T08:00 (local time, no zone)")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{where} is not a real date and time") from None


def check_contacts(found):
    if not isinstance(found, dict) or len(found) > 60:
        raise ValueError("contacts must be an object with at most 60 people")
    contacts = {}
    for key, who in found.items():
        if not NAME.match(key):
            raise ValueError(f'The contact key "{key}" must be 1 to 30 lower-case letters, digits, - or _')
        fields(who, f"Contact {key}", ("name", "email", "phone", "role"), ("name",))
        email = text(who.get("email", ""), f"The e-mail of {key}", 120)
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError(f"The e-mail of {key} is not an address")
        contacts[key] = dict(name=text(who["name"], f"The name of {key}", 80, required=True), email=email,
                             phone=text(who.get("phone", ""), f"The phone of {key}", 30),
                             role=text(who.get("role", ""), f"The role of {key}", 80))
    return contacts


def check_periods(found, contacts):
    if not isinstance(found, list) or not 0 < len(found) <= 500:
        raise ValueError("periods must be a list of 1 to 500 periods")
    periods, previous = [], None
    for number, period in enumerate(found, 1):
        where = f"Period {number}"
        fields(period, where, ("start", "end", "kind", "contact", "setup", "proposal", "title"), ("start", "end", "kind"))
        start, end = moment(period["start"], f"{where}: start"), moment(period["end"], f"{where}: end")
        if end <= start:
            raise ValueError(f"{where} ends before it starts")
        if previous and start < previous:
            raise ValueError(f"{where} starts before the one above it ends; list periods in order without overlap")
        previous = end
        if period["kind"] not in KINDS:
            raise ValueError(f"{where}: kind must be one of {', '.join(KINDS)}")
        contact = text(period.get("contact", ""), f"{where}: contact", 30)
        if contact and contact not in contacts:
            raise ValueError(f'{where}: the contact "{contact}" is not in contacts')
        periods.append(dict(start=period["start"], end=period["end"], kind=period["kind"], contact=contact,
                            **{name: text(period.get(name, ""), f"{where}: {name}") for name in ("setup", "proposal", "title")}))
    return periods


def check(document):
    """The document in its plain, complete form, or the first thing that is wrong in words."""
    fields(document, "The file", ("format", "cycle", "timezone", "note", "contacts", "standing", "periods", "notes"),
           ("format", "cycle", "timezone", "contacts", "periods"))
    if document["format"] != VERSION:
        raise ValueError(f"format must be {VERSION}")
    cycle = document["cycle"]
    if not isinstance(cycle, str) or not re.fullmatch(r"\d{4}-[1-3]", cycle):
        raise ValueError('cycle must look like "2027-1"')
    try:
        ZoneInfo(document["timezone"])
    except (ZoneInfoNotFoundError, ValueError, TypeError, OSError):
        raise ValueError('timezone must be a name such as "America/New_York"') from None
    contacts = check_contacts(document["contacts"])
    standing = document.get("standing", [])
    if not isinstance(standing, list) or len(standing) > 6 or any(k not in contacts for k in standing):
        raise ValueError("standing must list at most 6 keys that are in contacts")
    periods = check_periods(document["periods"], contacts)
    if moment(periods[-1]["end"], "") - moment(periods[0]["start"], "") > timedelta(days=200):
        raise ValueError("The periods cover more than 200 days: one file is for one cycle")
    notes = document.get("notes", [])
    if not isinstance(notes, list) or len(notes) > 200:
        raise ValueError("notes must be a list of at most 200 notes")
    clean = []
    for number, note in enumerate(notes, 1):
        fields(note, f"Note {number}", ("at", "text"), ("at", "text"))
        moment(note["at"], f"Note {number}: at")
        clean.append(dict(at=note["at"], text=text(note["text"], f"Note {number}: text", 120, required=True)))
    return dict(format=VERSION, cycle=cycle, timezone=document["timezone"], note=text(document.get("note", ""), "note", 300),
                contacts=contacts, standing=standing, periods=periods, notes=clean)


def parse(raw):
    if len(raw) > LARGEST:
        raise ValueError("The file is too large for a schedule")
    try:
        return check(json.loads(raw))
    except json.JSONDecodeError as exc:
        raise ValueError(f"This is not JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}") from None


def schedule_day(local):
    """The date a moment belongs to: the day changes at 08:00, not at midnight."""
    return (local - timedelta(hours=DAY_STARTS.hour)).date()


def bounds(document):
    return datetime.fromisoformat(document["periods"][0]["start"]), datetime.fromisoformat(document["periods"][-1]["end"])


def summary(document):
    first, last = bounds(document)
    days = {}
    for period in document["periods"]:
        length = datetime.fromisoformat(period["end"]) - datetime.fromisoformat(period["start"])
        days[period["kind"]] = round(days.get(period["kind"], 0) + length / timedelta(days=1), 1)
    named = {document["contacts"][p["contact"]]["name"] for p in document["periods"] if p["contact"]}
    return dict(cycle=document["cycle"], first=first.isoformat(timespec="minutes"), last=last.isoformat(timespec="minutes"),
                periods=len(document["periods"]), days_by_kind=days, people=len(document["contacts"]),
                standing=[document["contacts"][k]["name"] for k in document["standing"]], contacts_of_days=sorted(named),
                proposals=sorted({p["proposal"] for p in document["periods"] if p["proposal"]}))


def view(document, now):
    """What the page shows at this moment (an aware time): the standing contacts, and while the cycle runs, every day."""
    local = now.astimezone(ZoneInfo(document["timezone"])).replace(tzinfo=None, second=0, microsecond=0)
    first, last = bounds(document)
    shown = dict(cycle=document["cycle"], timezone=document["timezone"], note=document["note"],
                 state="before" if local < first else "after" if local >= last else "within",
                 first=first.isoformat(timespec="minutes"), last=last.isoformat(timespec="minutes"),
                 now=local.isoformat(timespec="minutes"), today=None, days=[], contacts={},
                 standing=[document["contacts"][k] for k in document["standing"]])
    if shown["state"] != "within":
        return shown
    notes = [(datetime.fromisoformat(n["at"]), n["text"]) for n in document["notes"]]
    # A time with beam and no name belongs to the first of the standing contacts.
    first_name = (document["standing"] or [""])[0]
    periods = [(datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"]),
                dict(p, contact=p["contact"] or ("" if p["kind"] in DARK else first_name))) for p in document["periods"]]
    day = schedule_day(first)
    while datetime.combine(day, DAY_STARTS) < last:
        begin = datetime.combine(day, DAY_STARTS)
        end = begin + timedelta(days=1)
        segments = [dict(p, **{"from": max(a, begin).strftime("%H:%M"), "to": min(b, end).strftime("%H:%M"),
                               "dark": p["kind"] in DARK, "now": a <= local < b})
                    for a, b, p in periods if a < end and b > begin]
        shown["days"].append(dict(date=day.isoformat(), segments=segments, notes=[t for at, t in notes if begin <= at < end]))
        day += timedelta(days=1)
    shown["today"] = schedule_day(local).isoformat()
    used = {s["contact"] for d in shown["days"] for s in d["segments"] if s["contact"]}
    shown["contacts"] = {k: document["contacts"][k] for k in used}
    return shown


class Schedule:
    """The schedule in Redis: one document for the cycle, the one before it kept beside it."""

    def __init__(self, connect=redis_client, now=lambda: datetime.now().astimezone()):
        self.connect, self.now, self.cached, self.read_at = connect, now, None, -1e9

    def client(self):
        try:
            return self.connect(DB)
        except Exception as exc:
            raise Unavailable("This computer cannot reach the beamline's shared Redis.") from exc

    def stored(self, fresh=False):
        """The loaded record, or None when nothing was loaded."""
        if not fresh and time.monotonic() - self.read_at < 20:
            return self.cached
        client = self.client()
        try:
            raw = client.get(KEY)
        except Exception as exc:
            raise Unavailable("The beamline's shared Redis did not answer.") from exc
        finally:
            client.close()
        try:
            self.cached, self.read_at = (json.loads(raw) if raw else None), time.monotonic()
        except ValueError as exc:
            raise Unavailable("The loaded schedule cannot be read. Load it again.") from exc
        return self.cached

    def save(self, document, confirm):
        if confirm != document["cycle"]:
            raise ValueError(f"To load this file, confirm the cycle by typing {document['cycle']}")
        record = json.dumps(dict(version=VERSION, saved=time.strftime("%Y-%m-%d %H:%M:%S"), host=socket.gethostname(),
                                 schedule=document), sort_keys=True)
        client = self.client()
        try:
            with client.pipeline() as pipe:
                pipe.watch(KEY)
                before = pipe.mget([KEY])[0]
                pipe.multi()
                if before is not None:
                    pipe.set(PREVIOUS, before)
                pipe.set(KEY, record)
                pipe.execute()
        except WatchError:
            raise ValueError("Someone loaded a schedule at the same moment. Look at it, then try again") from None
        except Exception as exc:
            raise Unavailable("The beamline's shared Redis did not take the schedule.") from exc
        finally:
            client.close()
        self.cached, self.read_at = json.loads(record), time.monotonic()


def routes():
    router = APIRouter()

    def reply(value):
        return JSONResponse(value, headers={"Cache-Control": "no-store"})

    @router.post("/api/help-text")
    def words():
        return reply(json.loads(TEXT.read_text()))

    @router.post("/api/help-schedule")
    def read(request: Request):
        store = request.app.state.schedule
        try:
            record = store.stored()
        except Unavailable as exc:
            return reply(dict(state="unavailable", reason=str(exc)))
        return reply(dict(state="none") if record is None else dict(view(record["schedule"], store.now()), loaded=record["saved"]))

    @router.post("/api/help-schedule-preview")
    @router.post("/api/help-schedule-load")
    def load(request: Request, data: dict):
        store = request.app.state.schedule
        try:
            document = parse(data["text"] if isinstance(data.get("text"), str) else "")
            if request.url.path.endswith("-load"):
                store.save(document, data.get("confirm"))
                return reply(dict(loaded=document["cycle"]))
            old = store.stored(fresh=True)
            return reply(dict(summary(document), replaces=old and dict(cycle=old["schedule"]["cycle"], saved=old["saved"])))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except Unavailable as exc:
            raise HTTPException(503, str(exc)) from None

    return router
