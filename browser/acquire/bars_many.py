"""Many samples on many bars: spreading a list over bars, turning a bar round, a sample that fell off, and the places of the exchanger in one go.

These edits are separate from `SampleBook.edit` and use its lock and its transactions.
"""

import time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints, TypeAdapter
from smi_plans import Sample, SampleStore

from . import spread
from .fill_bar import finite, pose_of, slot_of
from .samples import SAMPLES_AT_ONCE, LOOSE, Column, ID, Name, Number, Pose, Spec, Version, remember, set_pose


class Spread(Spec):
    op: Literal["spread"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)
    by: Literal["list", "column", "name"] = "list"
    column: Column | None = None
    descending: bool = False
    first_ids: list[ID] = Field([], max_length=SAMPLES_AT_ONCE)  # these go to the front
    pitch: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    axis: Literal["piezo_x", "piezo_y", "piezo_z", "stage_x", "stage_y", "stage_z"] = "stage_x"
    per_bar: int | None = Field(None, ge=1, le=2000)
    prefix: Name = "Bar"
    number: int = Field(1, ge=1, le=9999)
    reserve: Literal["none", "first", "last"] = "none"
    blank: Name = "Blank"
    first: Number | None = None  # where the first sample is, in the unit of `axis`
    direction: Literal["auto", "down", "up"] = "auto"
    places: bool = False  # the first bars go into the free places of the sample exchanger
    base: Pose | None = None  # where the stages are now, for the axes that are not spread
    limits: dict[str, tuple[Number, Number]] = {}
    dry_run: bool = True


class Reverse(Spec):
    """The bar sits the other way round: the same samples, at the other end."""
    op: Literal["reverse"]
    holder_id: ID


class Gone(Spec):
    """A sample fell off or is missing: its slot stays empty and nothing is renumbered. `gone` False puts it back."""
    op: Literal["gone"]
    samples: list[Version] = Field(min_length=1, max_length=SAMPLES_AT_ONCE)
    gone: bool = True


class Places(Spec):
    """Each of these bars goes into the place of the same position in `places` (1 to 8)."""
    op: Literal["places"]
    bars: list[ID] = Field(min_length=1, max_length=8)
    places: list[Annotated[int, Field(ge=1, le=8)]] = Field(min_length=1, max_length=8)


class Whose(Spec):
    """Whose samples these are: a group or a person. For a bar, also for the samples that are on it. Empty takes the name away."""
    op: Literal["whose"]
    owner: Annotated[str, StringConstraints(strip_whitespace=True, max_length=128)]
    holder_id: ID | None = None
    with_samples: bool = True
    samples: list[Version] = Field([], max_length=SAMPLES_AT_ONCE)


MANY = TypeAdapter(Annotated[Spread | Reverse | Gone | Places | Whose, Field(discriminator="op")])


def edit(book, body, proposal=None):
    spec = MANY.validate_python(body)
    with book.lock:
        if time.monotonic() - book.read_at > 2:
            book.load()
        reply = {Spread: spreading, Reverse: reversing, Gone: going, Places: placing, Whose: owning}[type(spec)](book, spec, proposal) or {}
        return dict(reply, catalogue=book.catalogue)


def spreading(book, spec, proposal):
    """Deal the samples that are on no bar out over new bars, a slot each, with positions if the first one is known."""
    found = {s["id"]: s for s in book.catalogue["samples"]}
    chosen = []
    for v in spec.samples:
        s = found.get(v.sample_id)
        if s is None:
            raise ValueError("Some of these samples no longer exist")
        if s["updated"] != v.updated:
            raise ValueError(f"“{s['name']}” was changed by someone else. Look again")
        if s["holder_id"]:
            raise ValueError(f"“{s['name']}” is on {s['holder']} already. Take it off its bar first")
        chosen.append(s)
    holders = book.catalogue["holders"]
    taken_places = {h["place"] for h in holders if h.get("place")}
    free = [p for p in range(1, spread.PLACES + 1) if p not in taken_places]
    base = spec.base.model_dump(exclude_none=True) if spec.base else None
    plan = spread.spread(
        spread.ordered(chosen, spec.by, spec.column, spec.descending, spec.first_ids), pitch=spec.pitch, axis=spec.axis, per_bar=spec.per_bar,
        prefix=spec.prefix, number=spec.number, taken=[h["name"] for h in holders], reserve=spec.reserve, blank=spec.blank, first=spec.first,
        direction=spec.direction, limits=spec.limits, base=base, free_places=len(free) if spec.places else spread.PLACES)
    for i, bar in enumerate(plan["bars"]):
        bar["place"] = free[i] if spec.places and i < len(free) else None
    if spec.first is not None and base is None:
        plan["problems"].append("The positions of the stages cannot be read now, so no positions are worked out")
    if spec.dry_run:
        return plan
    if plan["problems"]:
        raise ValueError(plan["problems"][0])
    ids = {b["name"]: uuid4().hex for b in plan["bars"]}
    blanks = {(b["name"], r["slot"]): uuid4().hex for b in plan["bars"] for r in b["slots"] if r["blank"]}
    versions = {v.sample_id: v for v in spec.samples}
    layout = dict(axis=spec.axis, unit=plan["unit"], pitch=plan["pitch"], direction=plan["direction"], reserve=spec.reserve, made=time.time())

    def run(records):
        store = SampleStore(records)
        for bar in plan["bars"]:
            hid = ids[bar["name"]]
            book.new_holder(records, hid, bar["name"], proposal)
            magazine = records["magazine"]
            holder = records["holder:" + hid]
            whose = {(found.get(r["id"]) or {}).get("md", {}).get("owner") or "" for r in bar["slots"] if r["id"]}
            holder["md"] = dict(holder.get("md") or {}, layout=dict(layout, slots=len(bar["slots"])), **({"owner": next(iter(whose))} if len(whose) == 1 and next(iter(whose)) else {}))
            if bar["place"]:
                magazine.setdefault("slots", {})[str(bar["place"])] = hid
                holder["magazine_slot"] = str(bar["place"])
            members = []
            for row in bar["slots"]:
                if row["blank"]:
                    sample = Sample(id=blanks[(bar["name"], row["slot"])], name=row["name"], holder_id=hid, md={"notes": "Blank or reference"})
                    if proposal:
                        sample.md["proposal"] = proposal
                else:
                    sample = book.member(records, versions[row["id"]])
                    sample.holder_id = hid
                sample.md["columns"] = {**(sample.md.get("columns") or {}), spread.SLOT: row["slot"]}
                if row.get("pose") and sample.nominal.frame != "lab" and sample.refined is None:
                    set_pose(sample, Pose(**row["pose"]), proposed=True)
                store.put_sample(sample)
                members.append(sample.id)
            book.join(records, hid, members)
        book.leave(records, None, [v.sample_id for v in spec.samples])
    keys = ["magazine", LOOSE, "index:name", *("sample:" + v.sample_id for v in spec.samples), *("sample:" + i for i in blanks.values()),
            *("holder:" + i for i in ids.values())]
    book.transact(keys, run)
    return dict(plan, made=len(ids))


def slots_of(book, holder):
    """Each sample of a bar with its slot number (its order on the bar if the list gave none) and its position."""
    rows = []
    for n, sid in enumerate(holder["sample_ids"], 1):
        s = book.records.get("sample:" + sid)
        if s:
            pose = pose_of(s)
            rows.append(dict(id=sid, slot=slot_of(s, spread.SLOT) or n, pose={k: v for k, v in pose.items() if k in Pose.model_fields and k != "piezo_chi" and finite(v)} if pose else None))
    return rows


def reversing(book, spec, proposal):
    key = "holder:" + spec.holder_id
    holder = book.records.get(key)
    if holder is None:
        raise ValueError("That bar no longer exists")
    layout = (holder.get("md") or {}).get("layout") or {}
    rows = slots_of(book, holder)
    moved = spread.mirror(rows, layout.get("slots", 0))
    now = {r["id"]: book.records["sample:" + r["id"]]["updated"] for r in rows}

    def run(records):
        store = SampleStore(records)
        records[key]["md"] = dict(records[key].get("md") or {}, layout=dict(layout, reversed=not layout.get("reversed")))
        for sid, pose in moved.items():
            sample = book.member(records, Version(sample_id=sid, updated=now[sid]))
            remember(sample, store.get_holder(spec.holder_id))
            set_pose(sample, Pose(**pose, piezo_chi=sample.md.get("capture_piezo_chi")), proposed=True)
            store.put_sample(sample)
    book.transact([key, "index:name", *("sample:" + i for i in moved)], run)
    return dict(moved=len(moved), reversed=not layout.get("reversed"))


def going(book, spec, proposal):
    book.many(spec.samples)

    def run(records):
        store = SampleStore(records)
        for version in spec.samples:
            sample = book.member(records, version)
            if spec.gone:
                sample.md["gone"] = time.time()
            else:
                sample.md.pop("gone", None)
            store.put_sample(sample)
    book.transact(["index:name", *("sample:" + v.sample_id for v in spec.samples)], run)


def placing(book, spec, proposal):
    if len(spec.bars) != len(spec.places) or len(set(spec.places)) != len(spec.places) or len(set(spec.bars)) != len(spec.bars):
        raise ValueError("Each bar needs a place of its own")
    slots = (book.records.get("magazine") or {}).get("slots", {})
    names = {h["id"]: h["name"] for h in book.catalogue["holders"]}
    if any(b not in names for b in spec.bars):
        raise ValueError("Some of these bars no longer exist")
    out = [b for p, b in slots.items() if int(p) in spec.places and b not in spec.bars]

    def run(records):
        taken = records["magazine"].setdefault("slots", {})
        for place, bar in list(taken.items()):
            if bar in spec.bars or bar in out:
                del taken[place]
                records["holder:" + bar]["magazine_slot"] = None
        for bar, place in zip(spec.bars, spec.places):
            taken[str(place)] = bar
            records["holder:" + bar].update(magazine_slot=str(place), updated=time.time())
    book.transact(["magazine", *("holder:" + b for b in {*spec.bars, *out})], run)
    return dict(placed=len(spec.bars), taken_out=[names[b] for b in out if b in names])



def owning(book, spec, proposal):
    """The owner goes on the bar, and on its samples unless `with_samples` is off, and on the samples listed."""
    keys = ["index:name"]
    holder = book.records.get("holder:" + spec.holder_id) if spec.holder_id else None
    if spec.holder_id and holder is None:
        raise ValueError("That bar no longer exists")
    members = [dict(sample_id=i, updated=book.records["sample:" + i]["updated"]) for i in (holder["sample_ids"] if holder and spec.with_samples else [])
               if "sample:" + i in book.records]
    versions = [Version(**m) for m in members] + list(spec.samples)
    book.many(spec.samples)

    def run(records):
        store = SampleStore(records)
        if spec.holder_id:
            records["holder:" + spec.holder_id]["md"] = {k: v for k, v in dict(records["holder:" + spec.holder_id].get("md") or {}, owner=spec.owner).items() if v or k != "owner"}
        for version in versions:
            sample = book.member(records, version)
            if spec.owner:
                sample.md["owner"] = spec.owner
            else:
                sample.md.pop("owner", None)
            store.put_sample(sample)
    if spec.holder_id:
        keys.append("holder:" + spec.holder_id)
    book.transact([*keys, *("sample:" + v.sample_id for v in versions)], run)
    return dict(named=len(versions))
