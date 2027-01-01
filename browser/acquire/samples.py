"""Shared samples and holders: the db=2 records that worker plans also read (smi_plans.SampleStore)."""

from collections import Counter
from copy import deepcopy
import json
import math
import re
from threading import Lock
import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter
from redis.exceptions import WatchError
from smi_plans import Holder, Position, Sample, SampleStore
from smi_plans._store import SCHEMA_VERSION

from .fill_bar import beyond, pose_of, propose
from .sample_sheet import conversions, proposal_id, read_rows

PREFIX = "swaxssamples"  # RedisJSONDict joins it to the key without a separator
LOOSE = "index:unassigned"  # samples on no holder; SampleStore skips keys it does not know
PIEZO, STAGE = ("x", "y", "z", "th"), ("x", "y", "z", "theta", "chi", "phi")
REMEMBERED = 20
SAMPLES_AT_ONCE = 5000

ID = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Text = Annotated[str, StringConstraints(max_length=2000)]
Number = Annotated[float, Field(allow_inf_nan=False)]
# Run documents cannot hold keys with a dot or a leading dollar sign.
Column = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^.$][^.]*$", max_length=128)]
Columns = Annotated[dict[Column, bool | int | Number | Text], Field(max_length=100)]


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pose(Spec):
    piezo_x: Number
    piezo_y: Number
    piezo_z: Number
    piezo_th: Number | None = None
    piezo_chi: Number | None = None
    stage_x: Number | None = None
    stage_y: Number | None = None
    stage_z: Number | None = None
    stage_theta: Number | None = None
    stage_chi: Number | None = None
    stage_phi: Number | None = None


class Version(Spec):
    """A sample as the user saw it. An edit is refused when the record has changed since."""
    sample_id: ID
    updated: Number


class AddHolder(Spec):
    op: Literal["holder"]
    name: Name


class RenameHolder(Spec):
    op: Literal["rename_holder"]
    holder_id: ID
    name: Name


class RemoveHolder(Spec):
    op: Literal["remove_holder"]
    holder_id: ID


class Mount(Spec):
    op: Literal["mount"]
    holder_id: ID
    previous: ID | None


class Unmount(Spec):
    op: Literal["unmount"]
    previous: ID | None


class Homing(Spec):
    """Whether the stage motors (SmarActs) were homed after a bar was loaded by hand. `done` None takes the question away."""
    op: Literal["homing"]
    done: bool | None
    by: Name = "staff"


class BarPlace(Spec):
    """Which place of the sample exchanger (1 to 8) a bar is kept in, or none."""
    op: Literal["bar_place"]
    holder_id: ID
    place: Annotated[int, Field(ge=1, le=8)] | None


class Order(Spec):
    op: Literal["order"]
    holder_id: ID
    sample_ids: list[ID] = Field(max_length=SAMPLES_AT_ONCE)


class Add(Spec):
    op: Literal["add"]
    name: Name
    notes: Text = ""
    holder_id: ID | None = None
    new_holder: Name | None = None
    pose: Pose | None = None
    mount: bool = False


class Place(Version):
    op: Literal["place"]
    pose: Pose


class Edit(Version):
    op: Literal["edit"]
    name: Name
    notes: Text = ""
    project: Text = ""
    proposal: Text | None = None  # left alone unless given
    priority: int | None = Field(None, ge=-1000000, le=1000000)
    columns: Columns = {}


class SetXYZ(Version):
    op: Literal["position"]
    xyz: tuple[Number, Number, Number]


class Duplicate(Version):
    op: Literal["duplicate"]
    name: Name


class Active(Version):
    op: Literal["active"]


class Assign(Spec):
    op: Literal["assign"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)
    holder_id: ID | None


class Confirm(Spec):
    """Someone looked at positions that were worked out, and they are right."""
    op: Literal["confirm"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)
    how: Literal["seen", "taken"] = "seen"  # someone looked at the film in the beam, or took the position over from those that were looked at


class Realign(Spec):
    """The stored alignments of a holder, or of single samples, no longer count."""
    op: Literal["realign"]
    holder_id: ID | None = None
    samples: list[ID] = Field([], max_length=SAMPLES_AT_ONCE)


class Shift(Spec):
    """A bar that was put back sits a little differently: the same step for all these positions."""
    op: Literal["shift"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)
    by: dict[Literal["piezo_x", "piezo_y", "piezo_z", "stage_x", "stage_y", "stage_z"], Number] = Field(min_length=1)


class Swap(Spec):
    op: Literal["swap"]
    samples: list[Version] = Field(min_length=2, max_length=2)


class Remove(Spec):
    op: Literal["remove"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)


class PhotoRow(Spec):
    name: Name
    pose: Pose


class PhotoFill(Spec):
    """Positions worked out from a photo of the bar and two clicks on the camera. They stay marked until someone looked at them."""
    op: Literal["photo_fill"]
    holder_id: ID
    rows: list[PhotoRow] = Field(min_length=1, max_length=400)
    overwrite: bool = False  # also replace positions that were confirmed
    seen: list[Name] = Field([], max_length=20)  # the films that somebody looked at in the beam while checking the photo: their place counts as seen


class Unplace(Spec):
    """Samples lose their position; it is kept in their history."""
    op: Literal["unplace"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)


class Import(Spec):
    op: Literal["import"]
    headers: list[str] = Field(max_length=100)
    rows: list[list] = Field(max_length=SAMPLES_AT_ONCE)
    roles: dict[Literal["name", "holder", "notes", "project", "proposal", "owner", "piezo_x", "piezo_y", "piezo_z", "piezo_th", "stage_x", "stage_y", "stage_z"], int]
    holder: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] = ""  # for rows that name none
    owner: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] = ""  # whose samples these are, for rows that name none
    base: Pose | None = None  # where the stages are now, for the axes that the list does not give
    limits: dict[str, tuple[Number, Number]] = {}
    skip: list[Text] = Field([], max_length=200)  # proposals whose rows are left out
    units: dict[str, str] = {}  # the unit that a heading names, by column number
    bars: dict[str, Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]] = {}  # for a bar that exists already: "add" to it, or the name of a new one
    names: Literal["", "update", "new"] = ""  # a name that is in the list already: its sample is updated, or this one is added as a new sample. Asked when the list's bar is another one
    dry_run: bool = True


EDITS = TypeAdapter(Annotated[
    AddHolder | RenameHolder | RemoveHolder | Mount | Unmount | BarPlace | Homing | Order | Add | Place | Edit | SetXYZ | Duplicate | Active
    | Assign | Confirm | Realign | Shift | Swap | Remove | PhotoFill | Unplace | Import, Field(discriminator="op")])


class Recall(Version):
    """Names one version of a sample for the worker's load_sample plan."""
    holder_id: ID


class Row(Spec):
    name: Name
    holder: Annotated[str, StringConstraints(max_length=128)] = ""
    owner: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)] = ""
    notes: Text | None = None
    project: Text | None = None
    proposal: Text | None = None
    columns: dict[Column, bool | int | Number | Text | None] = Field({}, max_length=100)
    position: dict[str, Number] = {}


def set_pose(sample, pose, proposed=False):
    """A proposed position was worked out, not seen, and stays marked until someone confirms it."""
    sample.md.pop("checked", None)
    sample.md.pop("from_photo", None)  # a place from a photo says so only when the photo fill sets it again
    if proposed:
        sample.md["to_confirm"] = True
    else:
        sample.md.pop("to_confirm", None)
    values = pose.model_dump(exclude={"piezo_chi"})
    sample.nominal = Position(frame="lab", incident_angles=sample.nominal.incident_angles, **values)
    sample.refined = None
    # Older plans still read these flat coordinates.
    for axis in PIEZO:
        setattr(sample, f"piezo_{axis}", values[f"piezo_{axis}"])
    for flat, axis in dict(x="x", y="y", z="z", th="theta").items():
        setattr(sample, f"hexa_{flat}", values[f"stage_{axis}"])
    if pose.piezo_chi is None:
        sample.md.pop("capture_piezo_chi", None)
    else:
        sample.md["capture_piezo_chi"] = pose.piezo_chi


def clear_pose(sample):
    sample.nominal = Position(frame="holder", incident_angles=sample.nominal.incident_angles)
    sample.refined = sample.slot = None
    for axis in PIEZO:
        setattr(sample, f"piezo_{axis}", None)
        setattr(sample, f"hexa_{axis}", None)
    sample.md.pop("capture_piezo_chi", None)
    sample.md.pop("to_confirm", None)
    sample.md.pop("from_photo", None)


def remember(sample, holder):
    """Keep the position a sample is about to lose, with the holder it was measured on."""
    kept = {kind: {k: v for k, v in position.to_dict().items() if v not in (None, [])}
            for kind, position in (("nominal", sample.nominal), ("refined", sample.refined))
            if position is not None and not position.is_empty()}
    if kept:
        past = [*sample.md.get("past_positions", []), dict(
            kept, holder_id=sample.holder_id, holder=holder and holder.name, until=time.time())]
        sample.md["past_positions"] = past[-REMEMBERED:]


def summary(record):
    """What the pages need of a sample; its scan history can be large and stays behind."""
    md = record.get("md") or {}
    return dict(
        id=record["id"], name=record.get("name"), updated=record.get("updated"), holder_id=record.get("holder_id"),
        nominal=record.get("nominal"), refined=record.get("refined"),
        aligned=record.get("aligned"),
        scans=len(record.get("history") or []) + len(record.get("alignments") or []),
        md={k: md[k] for k in ("notes", "priority", "project_name", "proposal", "columns", "capture_piezo_chi",
                               "past_positions", "to_confirm", "gone", "owner", "checked", "from_photo") if k in md})


class SampleBook:
    """All samples in one read, kept so that every window can ask often. Edits are single transactions."""

    def __init__(self, client):
        self.client = client
        self.lock = Lock()
        self.records = {}
        self.catalogue, self.session, self.number = None, uuid4().hex[:8], 0
        self.read_at, self.read_time = -float("inf"), 0.0

    def close(self):
        self.client.close()

    def values(self, keys):
        found = []
        for i in range(0, len(keys), 200):  # short requests, so running plans are not held up
            found += self.client.mget([PREFIX + k for k in keys[i:i + 200]])
        return {k: json.loads(v) for k, v in zip(keys, found) if v is not None}

    def load(self):
        started = time.monotonic()
        records = self.values(["schema_version", "magazine", LOOSE])
        if records.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
            raise ValueError("Unsupported sample store schema")
        holders = self.values(["holder:" + h for h in (records.get("magazine") or {}).get("holder_ids", [])])
        ids = [s for h in holders.values() for s in h.get("sample_ids", [])] + records.get(LOOSE, [])
        samples = self.values(["sample:" + s for s in dict.fromkeys(ids)])
        asked = self.values(["align_again:" + k.partition(":")[2] for k in (*holders, *samples)])
        # The worker keeps the result of an alignment beside the sample. A new position ends it, or somebody asking for a new one.
        for key, found in self.values(["aligned:" + s.removeprefix("sample:") for s in samples]).items():
            sample = samples["sample:" + key.removeprefix("aligned:")]
            if found.get("place") == {k: v for k, v in (sample.get("refined") or sample.get("nominal") or {}).items()
                                      if isinstance(v, (int, float)) and not isinstance(v, bool)} \
                    and (found.get("at") or 0) >= max(asked.get(f"align_again:{i}", 0) for i in (sample.get("holder_id"), sample.get("id"))):
                sample["aligned"] = {k: found.get(k) for k in ("ok", "at", "axes", "problem", "angle", "routine", "runs")}
        self.records = {**records, **holders, **{k: summary(v) for k, v in samples.items()}}
        self.read_at = time.monotonic()
        self.read_time = self.read_at - started
        self.publish()

    def publish(self):
        records = self.records
        magazine = records.get("magazine") or {}
        holders, samples, missing = [], [], 0
        for hid in [*magazine.get("holder_ids", []), None]:
            holder = records.get(f"holder:{hid}") if hid else {}
            if holder is None:
                missing += 1
                continue
            listed = holder.get("sample_ids", []) if hid else records.get(LOOSE, [])
            found = [s for s in (records.get("sample:" + i) for i in listed) if s and s["holder_id"] == hid]
            missing += len(listed) - len(found)
            samples += [dict(s, holder=holder.get("name")) for s in found]
            if hid:
                slot = holder.get("magazine_slot")
                holders.append(dict(id=hid, name=holder.get("name"), sample_ids=[s["id"] for s in found],
                                    proposal=(holder.get("md") or {}).get("proposal"), layout=(holder.get("md") or {}).get("layout"), owner=(holder.get("md") or {}).get("owner"),
                                    place=int(slot) if isinstance(slot, str) and slot.isdecimal() else None))
        content = dict(holders=holders, samples=samples, missing=missing,
                       mounted=magazine.get("measurement_holder_id"), active=magazine.get("active_sample_id"), homing=magazine.get("homing"))
        if self.catalogue is None or any(self.catalogue[k] != v for k, v in content.items()):
            self.number += 1
            self.catalogue = dict(content, session=self.session, number=self.number)

    def read(self, session=None, number=None, fresh=False):
        with self.lock:
            # A large store is read less often, so watching it stays a small part of Redis' work.
            if fresh or time.monotonic() - self.read_at > max(4, 30 * self.read_time):
                self.load()
            if session == self.session and number == self.number:
                return dict(session=session, number=number)
            return self.catalogue

    def transact(self, keys, edit):
        """Apply an edit to these records and nothing else, or start again if another program changed them."""
        keys = list(dict.fromkeys(["schema_version", *keys]))
        names = [PREFIX + k for k in keys]
        for _ in range(4):
            with self.client.pipeline() as pipe:
                try:
                    pipe.watch(*names)
                    before = {k: json.loads(v) for k, v in zip(keys, pipe.mget(names)) if v is not None}
                    if before.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
                        raise ValueError("Unsupported sample store schema")
                    after = deepcopy(before)
                    try:
                        edit(after)
                    except KeyError as exc:
                        raise ValueError("That sample or holder no longer exists") from exc
                    if after.keys() - set(keys):
                        raise ValueError("Unexpected sample-store key")
                    pipe.multi()
                    for k in keys:
                        if k in after and after[k] != before.get(k):
                            pipe.set(PREFIX + k, json.dumps(after[k], allow_nan=False))
                        elif k in before and k not in after:
                            pipe.delete(PREFIX + k)
                    pipe.execute()
                    break
                except WatchError:
                    continue
        else:
            raise ValueError("The samples are being changed by another program. Try again")
        for k in keys:
            if k not in after:
                self.records.pop(k, None)
            elif not k.startswith("index:name"):
                self.records[k] = summary(after[k]) if k.startswith("sample:") else after[k]
        self.publish()

    def proposals(self, ids):
        """The name and own proposal of each of these samples. Without one, a sample belongs to whoever measures it."""
        with self.lock:
            if time.monotonic() - self.read_at > 2:
                self.load()
            found = [self.records.get("sample:" + i) for i in ids]
        return {s["id"]: (s["name"], s["md"].get("proposal")) for s in found if s}

    def looked_at(self, ids):
        """[(id, name, holder id, holder name, state)] where state is none, seen, worked or taken: whether somebody looked at the position."""
        with self.lock:
            self.load()
            found = [self.records.get("sample:" + i) for i in ids]
            names = {h["id"]: h["name"] for h in self.catalogue["holders"]}
        out = []
        for s in found:
            if s:
                pose = s.get("refined") or s.get("nominal") or {}
                has = pose.get("frame") == "lab" and isinstance(pose.get("piezo_x"), (int, float))
                out.append((s["id"], s["name"], s["holder_id"], names.get(s["holder_id"]), "none" if not has else "worked" if s["md"].get("to_confirm") else "taken" if s["md"].get("checked") == "taken" else "seen"))
        return out

    def fallen(self, ids):
        """The names of those samples that fell off their bar."""
        with self.lock:
            found = [self.records.get("sample:" + i) for i in ids]
        return [s["name"] for s in found if s and s["md"].get("gone")]

    def whereabouts(self, sample_id):
        """Holder, version and piezo X and Y of a placed sample on the holder on the stage, else None."""
        with self.lock:
            self.load()
            s, mounted = self.records.get("sample:" + sample_id), self.catalogue["mounted"]
        pose = (s and (s.get("refined") or s.get("nominal"))) or {}
        if not s or s.get("holder_id") != mounted or pose.get("frame") != "lab" or not isinstance(pose.get("piezo_x"), (int, float)):
            return None
        return dict(holder_id=mounted, updated=s["updated"], at=[pose["piezo_x"], pose["piezo_y"]], aligned=s.get("aligned"))

    def present(self):
        """{id: (holder, version, piezo X and Y or None)} of every sample."""
        with self.lock:
            self.load()
            found = {}
            for key, s in self.records.items():
                if key.startswith("sample:"):
                    pose = s.get("refined") or s.get("nominal") or {}
                    at = [pose.get("piezo_x"), pose.get("piezo_y")]
                    found[s["id"]] = (s.get("holder_id"), s["updated"], at if all(isinstance(v, (int, float)) for v in at) else None)
            return found

    def bars(self):
        """Which holder is on the stage, and all names."""
        with self.lock:
            if self.catalogue is None or time.monotonic() - self.read_at > 2:
                self.load()
            return dict(mounted=self.catalogue["mounted"], names={h["id"]: h["name"] for h in self.catalogue["holders"]},
                        places={h["id"]: h.get("place") for h in self.catalogue["holders"]})

    def aligned(self):
        """The samples whose surface was aligned at their present position."""
        with self.lock:
            self.load()
            return {s["id"] for k, s in self.records.items() if k.startswith("sample:") and (s.get("aligned") or {}).get("ok")}

    def saved_with(self, ids):
        """Name, coarse stage position and whether the position was only worked out, for each of these samples."""
        with self.lock:
            if time.monotonic() - self.read_at > 2:
                self.load()
            found = [self.records.get("sample:" + i) for i in ids]
        return [(s["name"], {k: v for k, v in (s.get("refined") or s.get("nominal") or {}).items()
                             if k in ("stage_x", "stage_y", "stage_z") and isinstance(v, (int, float))},
                 "worked" if s["md"].get("to_confirm") else "taken" if s["md"].get("checked") == "taken" else "") for s in found if s]

    def edit(self, body, proposal=None):
        spec = EDITS.validate_python(body)
        with self.lock:
            if time.monotonic() - self.read_at > 2:
                self.load()
            method = {"edit": self.rewrite, "import": self.bring_in}.get(spec.op) or getattr(self, spec.op)
            reply = method(spec, proposal) or {}
            return dict(reply, catalogue=self.catalogue)

    # Helpers for the edits below

    def key_of(self, holder_id):
        return "holder:" + holder_id if holder_id else LOOSE

    def refuse_repeat(self, name, proposal, but=None):
        if any(s["name"] == name and s["md"].get("proposal") == proposal and s["id"] != but
               for s in self.catalogue["samples"]):
            raise ValueError(f"There is already a sample named “{name}”. Choose another name")

    def member(self, records, version):
        """The sample as it is now, if it is still what the user saw."""
        sample = SampleStore(records).get_sample(version.sample_id)
        if sample.updated != version.updated:
            raise ValueError(f"“{sample.name}” was changed by someone else. Look again before editing")
        return sample

    def change(self, spec, update, *more):
        def edit(records):
            sample = self.member(records, spec)
            update(records, sample)
            SampleStore(records).put_sample(sample)
        self.transact(["sample:" + spec.sample_id, "index:name", "magazine", *more], edit)
        return dict(sample_id=spec.sample_id)

    @staticmethod
    def join(records, holder_id, ids):
        if holder_id:
            records["holder:" + holder_id]["sample_ids"] += ids
        elif ids:
            records[LOOSE] = records.get(LOOSE, []) + ids

    @staticmethod
    def leave(records, holder_id, ids):
        gone = set(ids)
        if holder_id:
            holder = records["holder:" + holder_id]
            holder["sample_ids"] = [i for i in holder["sample_ids"] if i not in gone]
        else:
            records[LOOSE] = [i for i in records.get(LOOSE, []) if i not in gone]

    @staticmethod
    def new_holder(records, holder_id, name, proposal):
        store = SampleStore(records)
        store.put_holder(Holder(id=holder_id, name=name, md={"proposal": proposal} if proposal else {}))
        magazine = store.magazine()
        magazine.holder_ids.append(holder_id)
        records["magazine"] = magazine.to_dict()

    # One method for each kind of edit

    def holder(self, spec, proposal):
        hid = uuid4().hex
        self.transact(["magazine", "holder:" + hid], lambda r: self.new_holder(r, hid, spec.name, proposal))
        return dict(holder_id=hid)

    def rename_holder(self, spec, proposal):
        self.transact(["holder:" + spec.holder_id], lambda r: r["holder:" + spec.holder_id].update(
            name=spec.name, updated=time.time()))

    def remove_holder(self, spec, proposal):
        key = "holder:" + spec.holder_id

        def edit(records):
            if records[key]["sample_ids"]:
                raise ValueError("Take the samples off this holder first")
            del records[key]
            magazine = records["magazine"]
            magazine["holder_ids"].remove(spec.holder_id)
            if magazine.get("measurement_holder_id") == spec.holder_id:
                magazine["measurement_holder_id"] = None
            magazine["slots"] = {k: v for k, v in magazine.get("slots", {}).items() if v != spec.holder_id}
        self.transact(["magazine", key], edit)

    def mount(self, spec, proposal):
        def edit(records):
            magazine = records["magazine"]
            if magazine.get("measurement_holder_id") != spec.previous or spec.holder_id not in magazine["holder_ids"]:
                raise ValueError("Someone else changed which holder is on the stage. Look again")
            magazine["measurement_holder_id"] = spec.holder_id
        self.transact(["magazine"], edit)

    def unmount(self, spec, proposal):
        def edit(records):
            magazine = records["magazine"]
            if magazine.get("measurement_holder_id") != spec.previous:
                raise ValueError("Someone else changed which holder is on the stage. Look again")
            magazine["measurement_holder_id"] = None
        self.transact(["magazine"], edit)

    def homing(self, spec, proposal):
        def edit(records):
            if spec.done is None:
                records["magazine"].pop("homing", None)
            else:
                records["magazine"]["homing"] = dict(pending=not spec.done, by=spec.by, at=time.time())
        self.transact(["magazine"], edit)

    def bar_place(self, spec, proposal):
        """A place holds one bar. The bar that is in it must be moved first, so that nothing is lost by a click."""
        key, wanted = "holder:" + spec.holder_id, None if spec.place is None else str(spec.place)

        def edit(records):
            slots = records["magazine"].setdefault("slots", {})
            there = slots.get(wanted) if wanted else None
            if there and there != spec.holder_id:
                raise ValueError(f"Place {wanted} is kept for {(self.records.get('holder:' + there) or {}).get('name', 'another bar')}. Take it out of that place first")
            for slot in [k for k, v in slots.items() if v == spec.holder_id]:
                del slots[slot]
            if wanted:
                slots[wanted] = spec.holder_id
            records[key]["magazine_slot"] = wanted
            records[key]["updated"] = time.time()
        self.transact(["magazine", key], edit)

    def realign(self, spec, proposal):
        keys = ["align_again:" + i for i in ([spec.holder_id] if spec.holder_id else spec.samples)]
        if not keys:
            raise ValueError("Choose a holder or samples")
        self.transact(keys, lambda records: records.update(dict.fromkeys(keys, time.time())))
        self.load()

    def order(self, spec, proposal):
        def edit(records):
            holder = records["holder:" + spec.holder_id]
            if Counter(holder["sample_ids"]) != Counter(spec.sample_ids):
                raise ValueError("The samples on this holder changed. Look again before moving them")
            holder.update(sample_ids=spec.sample_ids, updated=time.time())
        self.transact(["holder:" + spec.holder_id], edit)

    def add(self, spec, proposal):
        listed = next((s for key, s in self.records.items() if key.startswith("sample:") and s["name"].casefold() == spec.name.casefold()
                       and (s["md"].get("proposal") or None) in (proposal, None) and not any(isinstance((s.get(k) or {}).get("piezo_x"), (int, float)) for k in ("refined", "nominal"))), None)
        if spec.pose and listed:
            return self.place_listed(spec, listed["id"], proposal)
        self.refuse_repeat(spec.name, proposal)
        sid, hid = uuid4().hex, uuid4().hex if spec.new_holder else spec.holder_id

        def edit(records):
            store = SampleStore(records)
            if spec.new_holder:
                self.new_holder(records, hid, spec.new_holder, proposal)
            if spec.pose:
                self.check_on_stage(records, hid, spec.mount)
            sample = Sample(id=sid, name=spec.name, holder_id=hid, md={"notes": spec.notes} if spec.notes else {})
            if proposal:
                sample.md["proposal"] = proposal
            if spec.pose:
                set_pose(sample, spec.pose)
            store.put_sample(sample)
            self.join(records, hid, [sid])
        self.transact(["magazine", self.key_of(hid), "sample:" + sid, "index:name"], edit)
        return dict(sample_id=sid, holder_id=hid)

    def place_listed(self, spec, sid, proposal):
        """A name typed at the camera that is in the list and has no position yet: the listed sample gets it."""
        if spec.notes:
            raise ValueError(f"“{spec.name}” is in the list already. Leave the details empty to give it this position")
        hid = spec.holder_id
        if spec.new_holder:
            hid = self.holder(AddHolder(op="holder", name=spec.new_holder), proposal)["holder_id"]
        mounted = (self.records.get("magazine") or {}).get("measurement_holder_id")
        if spec.mount and mounted != hid:
            self.mount(Mount(op="mount", holder_id=hid, previous=mounted), proposal)

        def version():
            return dict(sample_id=sid, updated=self.records["sample:" + sid]["updated"])
        if self.records["sample:" + sid].get("holder_id") != hid:
            self.assign(Assign(op="assign", samples=[version()], holder_id=hid), proposal)
        self.place(Place(op="place", pose=spec.pose, **version()), proposal)
        return dict(sample_id=sid, holder_id=hid)

    def check_on_stage(self, records, holder_id, mount=False):
        magazine = records.get("magazine") or {}
        if not holder_id or holder_id not in magazine.get("holder_ids", []):
            raise ValueError("Choose the holder that is on the stage")
        if magazine.get("measurement_holder_id") != holder_id:
            if not mount:
                raise ValueError("This holder is not recorded as the one on the stage")
            magazine["measurement_holder_id"] = holder_id

    def place(self, spec, proposal):
        key = "sample:" + spec.sample_id
        holder_key = self.key_of(self.records.get(key, {}).get("holder_id"))

        def update(records, sample):
            self.check_on_stage(records, sample.holder_id)
            remember(sample, SampleStore(records).get_holder(sample.holder_id))
            set_pose(sample, spec.pose)
        return self.change(spec, update, holder_key)

    def rewrite(self, spec, proposal):
        own = self.records.get("sample:" + spec.sample_id, {}).get("md", {}).get("proposal")
        if spec.proposal is not None:
            own = proposal_id(spec.proposal.strip(), spec.name)
        self.refuse_repeat(spec.name, own, but=spec.sample_id)

        def update(records, sample):
            if spec.name != sample.name and records.get("index:name", {}).get(sample.name) == sample.id:
                del records["index:name"][sample.name]
            sample.name = spec.name
            for k, v in dict(notes=spec.notes, project_name=spec.project, priority=spec.priority, columns=spec.columns,
                             proposal=own).items():
                if v in (None, "", {}):
                    sample.md.pop(k, None)
                else:
                    sample.md[k] = v
        return self.change(spec, update)

    def position(self, spec, proposal):
        def update(records, sample):
            if sample.refined is not None or sample.nominal.frame != "lab":
                raise ValueError("Only a position saved here, and not refined by an alignment, can be typed in")
            for axis, value in zip("xyz", spec.xyz):
                setattr(sample.nominal, "piezo_" + axis, value)
                setattr(sample, "piezo_" + axis, value)
            sample.md.pop("to_confirm", None)  # typed by someone who knows it
        return self.change(spec, update)

    def active(self, spec, proposal):
        def edit(records):
            self.member(records, spec)
            SampleStore(records).set_active_sample(spec.sample_id)  # a label only; nothing moves
        self.transact(["magazine", "sample:" + spec.sample_id], edit)

    def duplicate(self, spec, proposal):
        source = self.records.get("sample:" + spec.sample_id)
        if source is None:
            raise ValueError("That sample no longer exists")
        self.refuse_repeat(spec.name, source["md"].get("proposal"))
        sid = uuid4().hex

        def edit(records):
            sample = self.member(records, spec)
            md = {k: v for k, v in sample.md.items() if k != "past_positions"}
            copy = Sample(id=sid, holder_id=sample.holder_id, name=spec.name, md=md,
                          nominal=sample.runnable_position(), incident_angles=list(sample.incident_angles))
            SampleStore(records).put_sample(copy)
            self.join(records, sample.holder_id, [sid])
        self.transact(["sample:" + spec.sample_id, "sample:" + sid, self.key_of(source["holder_id"]), "index:name"], edit)
        return dict(sample_id=sid)

    def many(self, versions):
        """The holders these samples are on, from the last read; the transaction checks them again."""
        homes = {}
        for version in versions:
            record = self.records.get("sample:" + version.sample_id)
            if record is None:
                raise ValueError("Some of these samples no longer exist")
            homes[version.sample_id] = record["holder_id"]
        return homes

    def assign(self, spec, proposal):
        homes = self.many(spec.samples)
        moving = [v for v in spec.samples if homes[v.sample_id] != spec.holder_id]

        def edit(records):
            if spec.holder_id:
                records["holder:" + spec.holder_id]["updated"] = time.time()
            store = SampleStore(records)
            for version in moving:
                sample = self.member(records, version)
                if sample.holder_id != homes[sample.id]:
                    raise ValueError(f"“{sample.name}” was changed by someone else. Look again before editing")
                remember(sample, store.get_holder(sample.holder_id) if sample.holder_id else None)
                clear_pose(sample)
                sample.holder_id = spec.holder_id
                store.put_sample(sample)
            for home in set(homes[v.sample_id] for v in moving):
                self.leave(records, home, [v.sample_id for v in moving])
            self.join(records, spec.holder_id, [v.sample_id for v in moving])
        self.transact(["index:name", self.key_of(spec.holder_id), *map(self.key_of, homes.values()),
                       *("sample:" + v.sample_id for v in moving)], edit)
        return dict(moved=len(moving))

    def confirm(self, spec, proposal):
        self.many(spec.samples)

        def edit(records):
            store = SampleStore(records)
            for version in spec.samples:
                sample = self.member(records, version)
                sample.md.pop("to_confirm", None)
                sample.md["checked"] = spec.how
                store.put_sample(sample)
        self.transact(["index:name", *("sample:" + v.sample_id for v in spec.samples)], edit)

    def shift(self, spec, proposal):
        homes = self.many(spec.samples)

        def edit(records):
            store = SampleStore(records)
            for version in spec.samples:
                sample = self.member(records, version)
                here = sample.runnable_position().to_dict()
                pose = {k: here.get(k) for k in Pose.model_fields if k != "piezo_chi"}
                if any(pose.get(f"piezo_{a}") is None for a in "xyz"):
                    raise ValueError(f"“{sample.name}” has no position to shift")
                pose.update({k: round(pose[k] + v, 4) for k, v in spec.by.items() if pose.get(k) is not None})
                remember(sample, store.get_holder(sample.holder_id) if sample.holder_id else None)
                set_pose(sample, Pose(**pose, piezo_chi=sample.md.get("capture_piezo_chi")), proposed=True)
                store.put_sample(sample)
        self.transact(["index:name", *map(self.key_of, {h for h in homes.values() if h}), *("sample:" + v.sample_id for v in spec.samples)], edit)

    def swap(self, spec, proposal):
        """Two samples of one holder trade places, with what says how far the position can be trusted."""
        homes = self.many(spec.samples)
        if len(homes) != 2 or len(set(homes.values())) != 1 or not next(iter(homes.values())):
            raise ValueError("Only two samples of the same holder can trade places")
        fields = ["nominal", "refined", *(f"piezo_{a}" for a in PIEZO), *(f"hexa_{a}" for a in ("x", "y", "z", "th"))]

        def edit(records):
            store = SampleStore(records)
            holder = store.get_holder(next(iter(homes.values())))
            a, b = (self.member(records, v) for v in spec.samples)
            remember(a, holder)
            remember(b, holder)
            for field in fields:
                value = getattr(a, field)
                setattr(a, field, getattr(b, field))
                setattr(b, field, value)
            one, other = (s.md.get("columns") or {} for s in (a, b))
            for column in {*one, *other}:  # the number of the place stays with the place
                if re.search(r"slot|place|position", column, re.I):
                    one[column], other[column] = other.get(column), one.get(column)
            for key in ("capture_piezo_chi", "to_confirm"):
                one, other = a.md.pop(key, None), b.md.pop(key, None)
                for sample, value in ((a, other), (b, one)):
                    if value is not None:
                        sample.md[key] = value
            store.put_sample(a)
            store.put_sample(b)
        self.transact(["index:name", *map(self.key_of, homes.values()), *("sample:" + v.sample_id for v in spec.samples)], edit)

    def fill_bar(self, holder_id, limits, spacing=None, slot=None, submit=False):
        """Positions for the samples of the holder on the stage that have none, and with `submit` saved as to be confirmed."""
        with self.lock:
            if time.monotonic() - self.read_at > 2:
                self.load()
            holder = self.records.get("holder:" + holder_id)
            if holder is None or self.catalogue["mounted"] != holder_id:
                raise ValueError("Choose the holder that is on the stage")
            samples = [self.records[k] for k in ("sample:" + i for i in holder["sample_ids"]) if k in self.records]
            plan = propose(samples, spacing, slot, limits)
            if submit:
                rows, versions = [r for r in plan["rows"] if r["ok"]], {s["id"]: s["updated"] for s in samples}

                def edit(records):
                    self.check_on_stage(records, holder_id)
                    store = SampleStore(records)
                    for row in rows:
                        sample = self.member(records, Version(sample_id=row["id"], updated=versions[row["id"]]))
                        set_pose(sample, Pose(**row["pose"]), proposed=True)
                        store.put_sample(sample)
                self.transact(["magazine", "index:name", *("sample:" + r["id"] for r in rows)], edit)
                plan["placed"] = len(rows)
            return dict(plan, catalogue=self.catalogue)

    def photo_fill(self, spec, proposal):
        """Samples of the holder on the stage get the positions for their names. A confirmed position is kept unless `overwrite`; a listed
        sample on no holder joins it; a name that is not listed is added; a name that is on another holder is left alone."""
        if (self.records.get("holder:" + spec.holder_id) is None) or self.catalogue["mounted"] != spec.holder_id:
            raise ValueError("Choose the holder that is on the stage")
        hid, done = spec.holder_id, dict(placed=0, added=0, joined=0, seen=0, kept=[], skipped=[])
        mine = lambda s: (s["md"].get("proposal") or None) in (proposal, None)  # noqa: E731
        by_name = {}
        for s in self.catalogue["samples"]:
            if s["holder_id"] in (hid, None) and mine(s):
                by_name.setdefault(s["name"].casefold(), s)
        elsewhere = {s["name"].casefold(): s for s in self.catalogue["samples"] if s["holder_id"] not in (hid, None) and mine(s)}
        wanted = []
        for row in spec.rows:
            found, key = by_name.get(row.name.casefold()), row.name.casefold()
            if found is None and key in elsewhere:
                done["skipped"].append(f"{row.name} is on {elsewhere[key]['holder']}")
            elif found is not None and pose_of(found) and not found["md"].get("to_confirm") and not spec.overwrite:
                done["kept"].append(row.name)
            else:
                wanted.append((row, found))
        loose = [f for _, f in wanted if f is not None and f["holder_id"] is None]
        if loose:
            self.assign(Assign(op="assign", samples=[Version(sample_id=f["id"], updated=f["updated"]) for f in loose], holder_id=hid), proposal)
            done["joined"] = len(loose)
        wanted = [(row, f and self.records["sample:" + f["id"]]) for row, f in wanted]
        new = {row.name: uuid4().hex for row, f in wanted if f is None}
        for name in new:
            self.refuse_repeat(name, proposal)

        stamp = time.time()

        def edit(records):
            self.check_on_stage(records, hid)
            store = SampleStore(records)
            for row, f in wanted:
                if f is None:
                    sample = Sample(id=new[row.name], name=row.name, holder_id=hid, md={"proposal": proposal} if proposal else {})
                    self.join(records, hid, [sample.id])
                else:
                    sample = self.member(records, Version(sample_id=f["id"], updated=f["updated"]))
                    remember(sample, store.get_holder(hid))
                looked = row.name.casefold() in {n.casefold() for n in spec.seen}
                set_pose(sample, row.pose, proposed=not looked)
                if looked:
                    sample.md["checked"] = "seen"
                sample.md["from_photo"] = stamp
                store.put_sample(sample)
        self.transact(["magazine", "holder:" + hid, "index:name", *("sample:" + f["id"] for _, f in wanted if f), *("sample:" + i for i in new.values())], edit)
        done.update(placed=len(wanted) - len(new), added=len(new), seen=sum(row.name.casefold() in {n.casefold() for n in spec.seen} for row, _ in wanted))
        placed = {r.name.casefold() for r in spec.rows}
        done["leftover"] = [s["name"] for s in self.catalogue["samples"] if s["holder_id"] == hid and s["md"].get("from_photo") and s["name"].casefold() not in placed]
        return done

    def unplace(self, spec, proposal):
        homes = self.many(spec.samples)

        def edit(records):
            store = SampleStore(records)
            for version in spec.samples:
                sample = self.member(records, version)
                remember(sample, store.get_holder(sample.holder_id) if sample.holder_id else None)
                clear_pose(sample)
                store.put_sample(sample)
        self.transact(["index:name", *map(self.key_of, set(homes.values())), *("sample:" + v.sample_id for v in spec.samples)], edit)

    def remove(self, spec, proposal):
        homes = self.many(spec.samples)

        def edit(records):
            store = SampleStore(records)
            for version in spec.samples:
                sample = self.member(records, version)
                if sample.history or sample.alignments:
                    raise ValueError(f"“{sample.name}” has scans or alignments recorded, so it is kept")
                store.delete_sample(sample.id)
                if records.get("magazine", {}).get("active_sample_id") == sample.id:
                    records["magazine"]["active_sample_id"] = None
            for home in set(homes.values()):
                self.leave(records, home, homes)
        self.transact(["magazine", "index:name", *map(self.key_of, homes.values()),
                       *("sample:" + s for s in homes)], edit)
        return dict(removed=len(homes))

    def bar_clashes(self, rows, known):
        """Bars named in the list that have samples already, and that samples new to the store would join."""
        have = {h["name"]: len(h["sample_ids"]) for h in self.catalogue["holders"]}
        joining = Counter(r.holder for r in rows if r.holder and have.get(r.holder) and (r.name, r.proposal) not in known)
        return [dict(name=name, have=have[name], new=n) for name, n in joining.items()]

    def bring_in(self, spec, proposal):
        """Match rows to their proposal's samples by name. Present holders, and positions that someone saved or confirmed, are never touched."""
        rows = [Row.model_validate(r) for r in read_rows(spec.headers, spec.rows, spec.roles, spec.units)]
        if not rows:
            raise ValueError("No sample names were found in that column")
        for row in rows:
            row.proposal = row.proposal or proposal
            row.holder = row.holder.strip() or spec.holder
            row.owner = row.owner.strip() or spec.owner
        proposals = dict(Counter(r.proposal or "" for r in rows))
        rows = [r for r in rows if r.proposal not in spec.skip]
        repeated = [name for (name, _), n in Counter((r.name, r.proposal) for r in rows).items() if n > 1]
        if repeated:
            raise ValueError("Each name can appear once. Repeated: " + ", ".join(repeated[:8]) + ("…" if repeated[8:] else ""))
        known = {(s["name"], s["md"].get("proposal")): s for s in self.catalogue["samples"]}
        def goes_to(row):  # the bar the list means, after the user said that a bar of that name is a new one
            answer = spec.bars.get(row.holder, "")
            return answer if answer and answer != "add" else row.holder
        def another(row, old):
            return bool(goes_to(row) and old.get("holder") and goes_to(row) != old["holder"]) or bool(
                row.owner and old["md"].get("owner") and row.owner.casefold() != old["md"]["owner"].casefold())
        matched = [dict(name=r.name, bar=known[(r.name, r.proposal)].get("holder") or "", owner=known[(r.name, r.proposal)]["md"].get("owner") or "",
                        foreign=another(r, known[(r.name, r.proposal)])) for r in rows if (r.name, r.proposal) in known]
        foreign = [m for m in matched if m["foreign"]]
        if not spec.dry_run and foreign and not spec.names:
            raise ValueError(f"Say whether the {len(foreign)} names that are on other bars are the same samples or other ones: {', '.join(m['name'] for m in foreign[:3])}{'…' if foreign[3:] else ''}")
        renamed = []
        if spec.names == "new":  # the same name again is another sample
            taken = {k[0] for k in known} | {r.name for r in rows}
            for row in rows:
                if (row.name, row.proposal) in known:
                    n = 2
                    while f"{row.name} ({n})" in taken:
                        n += 1
                    renamed.append([row.name, f"{row.name} ({n})"])
                    row.name = f"{row.name} ({n})"
                    taken.add(row.name)
        clashes = self.bar_clashes(rows, known)
        for clash in clashes:  # a bar that has samples already: add to it, or a new bar with another name
            answer = spec.bars.get(clash["name"], "")
            if answer and answer != "add":
                if any(h["name"] == answer for h in self.catalogue["holders"]):
                    raise ValueError(f"There is a bar called “{answer}” already. Choose another name for the new one")
                for row in rows:
                    if row.holder == clash["name"] and (row.name, row.proposal) not in known:
                        row.holder = answer
            clash["answered"] = bool(answer)
        made = [a for a in (spec.bars.get(c["name"], "") for c in clashes) if a and a != "add"]
        if len(set(made)) != len(made):
            raise ValueError(f"Two bars would get the same new name, “{next(a for a in made if made.count(a) > 1)}”. Give each its own")
        if not spec.dry_run and any(not c["answered"] for c in clashes):
            raise ValueError(f"Say for {', '.join(c['name'] for c in clashes if not c['answered'])} whether to add to the bar that is there, or make a new bar")
        # One rack can carry samples of several proposals, so a holder is shared by all in the list.
        holders = {}
        for own in (None, *sorted({r.proposal for r in rows if r.proposal}), proposal):
            holders.update({h["name"]: h["id"] for h in self.catalogue["holders"] if h["proposal"] == own})
        added_holders = {n: uuid4().hex for n in dict.fromkeys(r.holder.strip() for r in rows) if n and n not in holders}
        holders.update(added_holders)
        plan, kept, stays, beyond_reach = [], 0, 0, []
        located = [r for r in rows if r.position]
        if located and not {"piezo_x", "stage_x"} & spec.roles.keys():
            raise ValueError("A position needs at least X, of the fine or the coarse stage. Say which column it is, or keep the others as information only")
        if located and spec.base is None:
            raise ValueError("The stage positions cannot be read now, so positions cannot be imported. Try again, or keep these columns as information only")
        for row in rows:
            old, home = known.get((row.name, row.proposal)), holders.get(row.holder.strip())
            md = dict((old or {}).get("md", {}))
            columns = {**md.get("columns", {}), **row.columns}
            md["columns"] = {k: v for k, v in columns.items() if v is not None}
            md.update({k: v for k, v in (("notes", row.notes), ("project_name", row.project)) if v})
            if row.owner and not md.get("owner"):
                md["owner"] = row.owner  # whose a sample is changes only by saying so, not by a list that names it again
            fields = [k for k, v in columns.items() if v != (old or {}).get("md", {}).get("columns", {}).get(k)]
            fields += [k for k in ("notes", "project_name", "owner") if old and md.get(k) != old["md"].get(k)]
            pose, had = None, (old or {}).get("refined") or (old or {}).get("nominal") or {}
            if {"piezo_x", "stage_x"} & row.position.keys():
                pose = dict(spec.base.model_dump(exclude_none=True), **row.position)
                same = isinstance(had.get("piezo_x"), (int, float)) and all(abs((had.get(k) if isinstance(had.get(k), (int, float)) else math.inf) - v) < 0.01 for k, v in row.position.items())
                if same or (isinstance(had.get("piezo_x"), (int, float)) and not md.get("to_confirm")):
                    stays += not same  # someone has seen that one on the camera
                    pose = None
                elif problem := beyond(pose, row.position, spec.limits):
                    beyond_reach.append(f"{row.name}: {problem}")
                    pose = None
                else:
                    fields.append("position")
            joins = bool(home and (not old or not old["holder_id"]))
            if old and home and old["holder_id"] not in (None, home):
                kept += 1
            plan.append(dict(
                id=old["id"] if old else uuid4().hex, updated=old and old["updated"], name=row.name, proposal=row.proposal,
                holder_id=home if joins or not old else old["holder_id"], joins=joins, md=md, fields=fields, pose=pose,
                what="new" if not old else "changed" if fields or joins else "same"))
        counts = Counter(p["what"] for p in plan)
        home = holders.get(spec.holder)
        xs = [abs(r.position[k]) for r in located for k in ("piezo_x", "piezo_y") if k in r.position]
        wide = bool(beyond_reach) and max(xs, default=0) > 10000 and "stage_x" not in spec.roles
        reply = dict(limits={k: list(v) for k, v in spec.limits.items()}, clashes=clashes, matched=len(matched), matched_rows=matched[:8], foreign=len(foreign), need_names=bool(foreign and not spec.names), renamed=renamed[:8], converted=conversions(spec.headers, spec.roles, spec.units), home=home, positions=sum(bool(p["pose"]) for p in plan), positions_kept=stays, beyond=beyond_reach[:200], wide=wide,
                     millimetres=len(xs) > 2 and 0 < max(xs) <= 100, new=counts["new"], changed=counts["changed"], same=counts["same"], kept_holder=kept,
                     proposals=proposals,
                     new_holders=list(added_holders), rows=[
                         {k: p[k] for k in ("name", "what", "fields")} for p in plan if p["what"] == "changed"][:200])
        if spec.dry_run:
            return reply
        writes = [p for p in plan if p["what"] != "same"]

        def edit(records):
            store = SampleStore(records)
            for name, hid in added_holders.items():
                owners = {r.proposal for r in rows if r.holder.strip() == name}
                self.new_holder(records, hid, name, owners.pop() if len(owners) == 1 else proposal)
                whose = {r.owner for r in rows if r.holder.strip() == name}
                if len(whose) == 1 and (owner := whose.pop()):
                    records["holder:" + hid]["md"] = dict(records["holder:" + hid].get("md") or {}, owner=owner)
            for p in writes:
                if p["what"] == "new":
                    sample = Sample(id=p["id"], name=p["name"], holder_id=p["holder_id"],
                                    md=dict(p["md"], **({"proposal": p["proposal"]} if p["proposal"] else {})))
                else:
                    sample = self.member(records, Version(sample_id=p["id"], updated=p["updated"]))
                    sample.holder_id = p["holder_id"]
                    sample.md.update({k: p["md"][k] for k in ("columns", "notes", "project_name", "owner") if k in p["md"]})
                if p["pose"]:
                    set_pose(sample, Pose(**p["pose"]), proposed=True)
                store.put_sample(sample)
            self.leave(records, None, [p["id"] for p in writes if p["joins"]])
            for hid in dict.fromkeys(p["holder_id"] for p in writes if p["joins"] or p["what"] == "new"):
                self.join(records, hid, [p["id"] for p in writes if p["holder_id"] == hid and (p["joins"] or p["what"] == "new")])
        self.transact(["magazine", LOOSE, "index:name", *("sample:" + p["id"] for p in writes),
                       *("holder:" + p["holder_id"] for p in writes if p["holder_id"]),
                       *("holder:" + h for h in added_holders.values())], edit)
        return reply
