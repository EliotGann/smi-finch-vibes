"""Shared sample records: Finch writes them, and worker plans read the same ones through smi_plans."""

from io import BytesIO
import shutil
import subprocess
import time

from pydantic import ValidationError
import pytest
from redis import Redis
from redis.exceptions import ConnectionError
from redis_json_dict import RedisJSONDict
from smi_plans import Position, SampleStore
from smi_plans._samples import ScanRecord

from acquire.sample_sheet import parse
from acquire.samples import PREFIX, SampleBook
from acquire.tests.memory_redis import MemoryRedis

POSE = dict(piezo_x=1500., piezo_y=100., piezo_z=60., piezo_th=0.5, piezo_chi=5., stage_x=1., stage_y=2., stage_phi=3.)


@pytest.fixture(params=["memory", "redis"])
def client(request, tmp_path):
    if request.param == "memory":
        yield MemoryRedis()
        return
    exe = shutil.which("redis-server")
    if not exe:
        pytest.skip("redis-server is not installed")
    path = str(tmp_path / "redis.sock")
    server = subprocess.Popen([exe, "--port", "0", "--unixsocket", path, "--save", "", "--appendonly", "no"],
                              cwd=tmp_path, stdout=subprocess.DEVNULL)
    client = Redis(unix_socket_path=path, db=2, socket_timeout=1)
    try:
        for _ in range(40):
            try:
                client.ping()
                break
            except ConnectionError:
                time.sleep(0.05)
        yield client
    finally:
        client.close()
        server.terminate()
        server.wait(timeout=5)


@pytest.fixture
def lab(client):
    return Lab(client)


class Lab:
    def __init__(self, client):
        self.client = client
        self.book, self.worker = SampleBook(client), SampleStore(RedisJSONDict(client, PREFIX))

    def do(self, op, proposal="pass-1", **spec):
        return self.book.edit(dict(op=op, **spec), proposal)

    def on(self, op, sid, **spec):
        return self.do(op, sample_id=sid, updated=self.worker.get_sample(sid).updated, **spec)

    def versions(self, *ids):
        return [dict(sample_id=i, updated=self.worker.get_sample(i).updated) for i in ids]

    def bring(self, text, **spec):
        table = parse(text.encode())
        return self.do("import", headers=table["headers"], rows=table["rows"], roles={**table["likely"], **table["roles"]}, **spec)

    def names(self, holder):
        return [self.worker.get_sample(i).name for i in self.worker.get_holder(holder).sample_ids]


def test_a_clicked_sample_is_what_the_worker_reads(lab):
    made = lab.do("add", name=" Film A ", notes="annealed", new_holder="Bar 1", mount=True, pose=POSE)
    sample = lab.worker.find_sample("Film A")
    assert sample.id == made["sample_id"] and lab.worker.get_holder(made["holder_id"]).sample_ids == [sample.id]
    assert lab.worker.magazine().measurement_holder_id == made["holder_id"]
    pose = sample.runnable_position()
    assert (pose.frame, pose.piezo_x, pose.stage_phi) == ("lab", 1500, 3) and sample.piezo_moves()["x"] == 1500
    assert sample.md == dict(notes="annealed", proposal="pass-1", capture_piezo_chi=5.)
    shown = made["catalogue"]
    assert shown["samples"][0]["holder"] == "Bar 1" and shown["mounted"] == made["holder_id"]


def test_names_are_unique_within_a_proposal(lab):
    hid = lab.do("add", name="A", new_holder="Bar", mount=True, pose=POSE)["holder_id"]
    with pytest.raises(ValueError, match="already"):
        lab.do("add", name="A", holder_id=hid, pose=POSE)
    lab.do("add", name="A", proposal="pass-2", holder_id=None)
    other = lab.do("holder", name="Other")["holder_id"]
    with pytest.raises(ValueError, match="not recorded"):
        lab.do("add", name="B", holder_id=other, pose=POSE)
    for spec in (dict(name=" "), dict(name="C", pose=dict(POSE, piezo_x=float("nan"))), dict(name="C", extra=1)):
        with pytest.raises(ValidationError):
            lab.do("add", holder_id=hid, **spec)
    assert lab.names(hid) == ["A"]


def test_placing_again_keeps_the_old_position(lab):
    made = lab.do("add", name="A", new_holder="Bar", mount=True, pose=POSE)
    sid = made["sample_id"]
    lab.worker.update_refined(sid, Position(frame="lab", piezo_x=1.))
    lab.on("place", sid, pose=dict(POSE, piezo_x=7.))
    sample = lab.worker.get_sample(sid)
    assert sample.runnable_position().piezo_x == 7
    (past,) = sample.md["past_positions"]
    assert past["nominal"]["piezo_x"] == 1500 and past["refined"]["piezo_x"] == 1 and past["holder"] == "Bar"
    for i in range(25):
        lab.on("place", sid, pose=dict(POSE, piezo_x=float(i)))
    assert len(lab.worker.get_sample(sid).md["past_positions"]) == 20


def test_another_holder_clears_the_position_and_remembers_it(lab):
    made = lab.do("add", name="A", new_holder="Bar 1", mount=True, pose=POSE)
    sid, first = made["sample_id"], made["holder_id"]
    second = lab.do("holder", name="Bar 2")["holder_id"]
    lab.do("assign", samples=lab.versions(sid), holder_id=second)
    sample = lab.worker.get_sample(sid)
    assert sample.holder_id == second and sample.runnable_position().is_empty() and not sample.piezo_moves()
    assert sample.md["past_positions"][0]["holder"] == "Bar 1" and "capture_piezo_chi" not in sample.md
    assert lab.names(first) == [] and lab.names(second) == ["A"]
    with pytest.raises(ValueError, match="not recorded"):
        lab.on("place", sid, pose=POSE)
    shown = lab.do("assign", samples=lab.versions(sid), holder_id=None)["catalogue"]
    assert lab.names(second) == [] and shown["samples"][0]["holder_id"] is None
    lab.do("remove_holder", holder_id=second)
    assert [h["name"] for h in SampleBook(lab.client).read()["holders"]] == ["Bar 1"]


def test_stale_and_simultaneous_edits(lab):
    sid = lab.do("add", name="A", holder_id=None)["sample_id"]
    seen = lab.versions(sid)[0]
    lab.do("edit", **seen, name="A2", notes="mine", columns={"Thickness (nm)": 20})
    with pytest.raises(ValueError, match="someone else"):
        lab.do("edit", **seen, name="A3")
    assert lab.worker.find_sample("A") is None and lab.worker.find_sample("A2").md["columns"] == {"Thickness (nm)": 20}
    if isinstance(lab.client, MemoryRedis):
        # A scan ends and is recorded while an edit is under way: the edit sees it, and loses nothing.
        lab.client.interrupt = lambda: lab.worker.append_scan_record(sid, ScanRecord(run_uid="r"))
        with pytest.raises(ValueError, match="someone else"):
            lab.on("edit", sid, name="A4")
        assert lab.worker.get_sample(sid).history[0].run_uid == "r"
        lab.client.interrupt = lambda: lab.worker.set_measurement_holder(None)
        lab.do("holder", name="Bar")
        assert len(lab.worker.magazine().holder_ids) == 1
    else:
        lab.worker.append_scan_record(sid, ScanRecord(run_uid="r"))
    with pytest.raises(ValueError, match="is kept"):
        lab.do("remove", samples=lab.versions(sid))


def test_order_duplicate_position_active_and_remove(lab):
    hid = lab.do("add", name="A", new_holder="Bar", mount=True, pose=POSE)["holder_id"]
    a, b = lab.worker.get_holder(hid).sample_ids[0], lab.do("add", name="B", holder_id=hid)["sample_id"]
    lab.do("order", holder_id=hid, sample_ids=[b, a])
    assert lab.names(hid) == ["B", "A"]
    with pytest.raises(ValueError, match="changed"):
        lab.do("order", holder_id=hid, sample_ids=[a])
    copy = lab.on("duplicate", a, name="A copy")["sample_id"]
    lab.on("position", copy, xyz=[0, -5, 2.5])
    assert lab.worker.get_sample(copy).nominal.piezo_y == -5 and lab.worker.get_sample(a).nominal.piezo_y == 100
    lab.on("active", copy)
    lab.do("remove", samples=lab.versions(copy, b))
    assert lab.names(hid) == ["A"] and lab.worker.get_active_sample() is None and lab.worker.find_sample("B") is None


SHEET = "Sample,Bar,Comments,Thickness (nm),Solvent\nS1,Bar 1,first,20,CB\nS2,Bar 1,,30,\nS3,,,40,DCB\n"


def test_import_then_correct_the_list(lab):
    check = lab.bring(SHEET)
    assert (check["new"], check["new_holders"]) == (3, ["Bar 1"]) and not lab.book.read()["samples"]
    lab.bring(SHEET, dry_run=False)
    hid = lab.book.read()["holders"][0]["id"]
    s1, s3 = lab.worker.find_sample("S1"), lab.worker.find_sample("S3")
    assert lab.names(hid) == ["S1", "S2"] and s3.holder_id is None
    assert s1.md == dict(proposal="pass-1", notes="first", columns={"Thickness (nm)": 20, "Solvent": "CB"})
    lab.do("mount", holder_id=hid, previous=None)
    lab.on("place", s1.id, pose=POSE)
    placed = lab.worker.get_sample(s1.id).updated
    # S1 keeps its position and holder, S2 is untouched, S3 joins a holder, S4 is new.
    again = "Name,Holder,Thickness (nm),Solvent\nS1,Bar 2,21,\nS2,Bar 1,30,\nS3,Bar 1,40,DCB\nS4,Bar 2,1,x\n"
    before = lab.worker.find_sample("S2").updated
    done = lab.bring(again, names="update", dry_run=False)
    assert (done["new"], done["changed"], done["same"], done["kept_holder"]) == (1, 2, 1, 1)
    s1 = lab.worker.get_sample(s1.id)
    assert s1.nominal.piezo_x == 1500 and s1.holder_id == hid and s1.updated > placed
    assert s1.md["columns"] == {"Thickness (nm)": 21} and s1.md["notes"] == "first"
    assert lab.worker.find_sample("S2").updated == before
    assert lab.names(hid) == ["S1", "S2", "S3"]
    assert all(s["holder_id"] for s in SampleBook(lab.client).read()["samples"])


def test_import_refuses_repeats_and_keeps_proposals_apart(lab):
    with pytest.raises(ValueError, match="Repeated: S1"):
        lab.bring("Name,x\nS1,1\nS1,2\n")
    lab.bring("Name\nS1\n", dry_run=False)
    assert lab.bring("Name\nS1\n", proposal="pass-2")["new"] == 1


def test_each_row_can_name_its_proposal(lab):
    sheet = "sample_name,proposal_id,project_name,holder\nA,2,p,Rack\nA,pass-3,q,Rack\nB,,r,Rack\n"
    done = lab.bring(sheet, dry_run=False)
    assert done["proposals"] == {"pass-2": 1, "pass-3": 1, "pass-1": 1} and done["new_holders"] == ["Rack"]
    assert lab.bring(sheet)["same"] == 3
    found = {(s["name"], s["md"]["proposal"]): s for s in lab.book.read()["samples"]}
    a = found["A", "pass-2"]
    assert a["md"]["project_name"] == "p" and not a["md"].get("columns")
    assert lab.book.proposals([a["id"]]) == {a["id"]: ("A", "pass-2")}
    with pytest.raises(ValueError, match="already"):
        lab.book.edit(dict(op="edit", **lab.versions(a["id"])[0], name="A", proposal="3"))
    lab.book.edit(dict(op="edit", **lab.versions(a["id"])[0], name="A", proposal="4"))
    assert lab.worker.get_sample(a["id"]).md["proposal"] == "pass-4"
    with pytest.raises(ValueError, match="not a proposal number"):
        lab.bring("sample_name,proposal_id\nA,maybe\n")


@pytest.mark.parametrize("headers, roles, likely", [
    (["sample_name", "Project Name", "Proposal ID"], dict(name=0, project=1, proposal=2), {}),
    (["Sample", "Project", "Proposal"], {}, dict(name=0, project=1, proposal=2)),
    (["Name", "My project title", "Proposal no.", "Sample thickness"], {}, dict(name=0, project=1, proposal=2)),
    (["Sample holder", "Sample code", "project_id"], {}, dict(holder=0, name=1, proposal=2)),
    (["sample_name", "Sample thickness"], dict(name=0), {}),
])
def test_headings_are_known_or_suggested(headers, roles, likely):
    table = parse(",".join(headers).encode() + b"\n" + b",".join([b"1"] * len(headers)))
    assert (table["roles"], table["likely"]) == (roles, likely)


def test_five_hundred_samples_are_quick(lab):
    lab.bring("Name,Holder,T\n" + "".join(f"S{i},Bar {i // 50},{i}\n" for i in range(500)), dry_run=False)
    started = time.monotonic()
    shown = SampleBook(lab.client).read()
    assert len(shown["samples"]) == 500 and len(shown["holders"]) == 10 and time.monotonic() - started < 1


def test_reading_sends_only_news(lab):
    first = lab.book.read()
    seen = dict(session=first["session"], number=first["number"])
    assert lab.book.read(**seen) == seen
    lab.do("holder", name="Bar")
    assert lab.book.read(**seen)["holders"]


def test_sheets_from_excel_and_paste():
    openpyxl = pytest.importorskip("openpyxl")
    from datetime import datetime

    book = openpyxl.Workbook()
    book.active.append(["My samples"])
    book.active.append(["Sample name", "Made", "Dose.2", None, "Code"])
    book.active.append(["12", datetime(2026, 12, 1), 5.0, None, "007"])
    book.create_sheet("Empty")
    out = BytesIO()
    book.save(out)
    table = parse(out.getvalue())
    assert table["headers"] == ["Sample name", "Made", "Dose_2", "Column 4", "Code"]
    assert table["rows"] == [["12", "2026-12-01", 5, None, "007"]] and table["roles"] == {"name": 0} and not table["likely"]
    assert table["sheets"] == ["Sheet", "Empty"]
    with pytest.raises(ValueError, match="Nothing"):
        parse(out.getvalue(), "Empty")
    pasted = parse("Name\tNote\r\nA, B\t\"two\nlines\"\r\n".encode())
    assert pasted["rows"] == [["A, B", "two\nlines"]] and pasted["likely"] == dict(name=0, notes=1)
    assert parse("Film 1\nFilm 2\n".encode())["rows"] == [["Film 1"], ["Film 2"]]
    assert parse("Nom;Épaisseur\nA;1,5\n".encode("cp1252"))["headers"] == ["Nom", "Épaisseur"]


@pytest.mark.parametrize("data, reason", [(b"", "Nothing"), (b"PK\x03\x04junk", "Excel"), (b"\xd0\xcf\x11\xe0", "xls")])
def test_unreadable_files_say_why(data, reason):
    if data.startswith(b"PK"):
        pytest.importorskip("openpyxl")
    with pytest.raises(ValueError, match=reason):
        parse(data)


def test_a_listed_name_typed_at_the_camera_gets_the_position(lab):
    hid = lab.do("holder", name="Bar")["holder_id"]
    lab.do("mount", holder_id=hid, previous=None)
    sid = lab.do("add", name="Film A")["sample_id"]
    pose = dict(piezo_x=1., piezo_y=2., piezo_z=3.)
    with pytest.raises(ValueError, match="in the list already"):
        lab.do("add", name="film a", holder_id=hid, pose=pose, notes="x")
    assert lab.do("add", name="film a", holder_id=hid, pose=pose)["sample_id"] == sid
    saved = lab.worker.get_sample(sid)
    assert saved.holder_id == hid and saved.runnable_position().piezo_x == 1
    with pytest.raises(ValueError, match="already a sample"):
        lab.do("add", name="Film A", holder_id=hid, pose=pose)
    loose = lab.do("add", name="Film B")["sample_id"]
    placed = lab.do("add", name="Film B", new_holder="Second bar", mount=True, pose=pose)
    assert placed["sample_id"] == loose and lab.names(placed["holder_id"]) == ["Film B"]


def test_swapped_samples_trade_their_slots_too(lab):
    hid = lab.do("holder", name="Bar")["holder_id"]
    lab.do("mount", holder_id=hid, previous=None)
    ids = [lab.do("add", name=f"F{i}", holder_id=hid, pose=dict(piezo_x=float(i), piezo_y=0., piezo_z=0.))["sample_id"] for i in (4, 5)]
    for i, sid in zip((4, 5), ids):
        lab.on("edit", sid, name=f"F{i}", columns={"Slot on bar": i, "Thickness": i * 10})
    lab.do("swap", samples=lab.versions(*ids))
    one, two = map(lab.worker.get_sample, ids)
    assert (one.md["columns"], two.md["columns"]) == ({"Slot on bar": 5, "Thickness": 40}, {"Slot on bar": 4, "Thickness": 50})
    assert one.runnable_position().piezo_x == 5


def test_positions_in_a_list_are_kept_to_be_confirmed(lab):
    from acquire.sample_sheet import parse

    table = parse(b"name,x_piezo,y (um),z_piezo,x_hexa\nA,-54000,2700,3000,-12\nB,\xe2\x88\x9244000,2700,3000,0\nC,,,,\nD,99000,0,0,0\n")
    assert {**table["roles"], **table["likely"]} == dict(name=0, piezo_x=1, piezo_y=2, piezo_z=3, stage_x=4) and [*table["likely"]] == ["name"]
    assert parse(b"sample,x,y\nA,1000,2\n")["likely"].keys() == {"name", "piezo_x", "piezo_y"}
    base = dict(piezo_x=0, piezo_y=0, piezo_z=1, stage_x=5, stage_y=6, stage_z=7)
    ask = dict(op="import", headers=table["headers"], rows=table["rows"], roles={**table["roles"], "name": 0}, base=base, limits=dict(piezo_x=(-65000, 65000)))
    check = lab.book.edit(dict(ask), "pass-1")
    assert (check["new"], check["positions"], check["millimetres"]) == (4, 2, False) and "D: Fine stage X 99000" in check["beyond"][0]
    lab.book.edit(dict(ask, dry_run=False), "pass-1")
    found = {s["name"]: s for s in lab.book.read(fresh=True)["samples"]}
    a = found["A"]["nominal"]
    assert not found["A"]["holder_id"]
    assert (a["piezo_x"], a["stage_x"], a["stage_y"]) == (-54000, -12, 6) and found["A"]["md"]["to_confirm"] and not found["C"]["nominal"].get("piezo_x")

    ask["rows"][0][3] = 3050  # a corrected list replaces what nobody has looked at yet, and nothing else
    lab.book.edit(dict(op="confirm", samples=[dict(sample_id=found["B"]["id"], updated=found["B"]["updated"])]), "pass-1")
    ask["rows"][1][3] = 9
    check = lab.book.edit(dict(ask, dry_run=False), "pass-1")
    found = {s["name"]: s for s in lab.book.read(fresh=True)["samples"]}
    assert found["A"]["nominal"]["piezo_z"] == 3050 and found["B"]["nominal"]["piezo_z"] == 3000 and check["positions_kept"] == 1
    with pytest.raises(ValueError, match="cannot be read now"):
        lab.book.edit(dict(ask, base=None), "pass-1")
    with pytest.raises(ValueError, match="is not a position"):
        lab.book.edit(dict(ask, rows=[["A", "left", 1, 1, 1]]), "pass-1")


def test_a_list_without_holders_goes_on_one_bar(lab):
    found = lab.book.edit(dict(op="import", headers=["n", "h"], rows=[["A", None], ["B", "Bar 2"]], roles=dict(name=0, holder=1), holder="Bar 1", dry_run=False), "pass-1")
    homes = {h["id"]: h["name"] for h in found["catalogue"]["holders"]}
    assert {s["name"]: homes[s["holder_id"]] for s in found["catalogue"]["samples"]} == dict(A="Bar 1", B="Bar 2") and homes[found["home"]] == "Bar 1"


def test_a_bar_that_was_put_back_shifts_as_a_whole(lab):
    pose = dict(piezo_x=1.0, piezo_y=2.0, piezo_z=3.0, stage_x=4.0)
    for n in "AB":
        lab.book.edit(dict(op="add", name=n, pose=pose, mount=True, **({"new_holder": "Bar"} if n == "A" else {"holder_id": lab.book.catalogue["mounted"]})), "pass-1")
    lab.book.edit(dict(op="shift", samples=[dict(sample_id=s["id"], updated=s["updated"]) for s in lab.book.catalogue["samples"]], by=dict(piezo_x=100, stage_y=1)), "pass-1")
    for s in lab.book.read(fresh=True)["samples"]:
        assert (s["nominal"]["piezo_x"], s["nominal"]["piezo_y"], s["nominal"]["stage_x"]) == (101, 2, 4) and s["nominal"].get("stage_y") is None
        assert s["md"]["to_confirm"] and s["md"]["past_positions"][-1]["nominal"]["piezo_x"] == 1


def test_small_numbers_are_millimetres_of_the_coarse_stage():
    from acquire.sample_sheet import parse
    likely = lambda rows: set(parse(("name,x,y\n" + rows).encode())["likely"]) - {"name"}
    assert likely("S1,-2.0,0.3\nS2,-7.5,0.3\n") == {"stage_x", "stage_y"}
    assert likely("S1,-2000,300\nS2,-7500,300\n") == {"piezo_x", "piezo_y"} == likely("S1,,\n")


def test_a_bar_that_exists_is_asked_about_and_never_merged_silently(lab):
    lab.bring("name,bar\nA1,Bar 1\nA2,Bar 1\n", dry_run=False)
    chen = "name,bar\nC1,Bar 1\nC2,Bar 1\nC3,Bar 9\n"
    check = lab.bring(chen)
    assert check["clashes"] == [dict(name="Bar 1", have=2, new=2, answered=False)] and check["new_holders"] == ["Bar 9"]
    with pytest.raises(ValueError, match="Say for Bar 1 whether"):
        lab.bring(chen, dry_run=False)
    asked = lab.bring(chen, bars={"Bar 1": "Chen 1"})
    assert asked["new_holders"] == ["Chen 1", "Bar 9"] and asked["clashes"][0]["answered"]
    with pytest.raises(ValueError, match="There is a bar called “Bar 1”"):
        lab.bring(chen, bars={"Bar 1": "Bar 1"}, dry_run=False)
    lab.bring(chen, bars={"Bar 1": "Chen 1"}, dry_run=False)
    found = {h["name"]: len(h["sample_ids"]) for h in lab.book.read(fresh=True)["holders"]}
    assert found == {"Bar 1": 2, "Chen 1": 2, "Bar 9": 1}
    lab.bring("name,bar\nC1,Bar 1\nC4,Bar 1\n", bars={"Bar 1": "add"}, names="update", dry_run=False)  # one known sample and one new: add to it
    assert {h["name"]: len(h["sample_ids"]) for h in lab.book.read(fresh=True)["holders"]}["Bar 1"] == 3


def test_the_same_name_again_updates_that_sample_or_adds_another(lab):
    lab.bring("name,Thickness\nF1,10\nF2,20\n", dry_run=False)
    check = lab.bring("name,Thickness\nF1,11\nF3,30\n")
    assert (check["matched"], [m["name"] for m in check["matched_rows"]], check["new"], check["changed"]) == (1, ["F1"], 1, 1)
    lab.bring("name,Thickness\nF1,11\nF3,30\n", names="new", dry_run=False)
    assert sorted(s["name"] for s in lab.book.read(fresh=True)["samples"]) == ["F1", "F1 (2)", "F2", "F3"]


@pytest.mark.parametrize("head, role, unit, factor", [
    ("X [mm]", "stage_x", "mm", 1), ("Pos X (um)", "piezo_x", "um", 1), ("y position (µm)", "piezo_y", "um", 1), ("Z_mm", "stage_z", "mm", 1),
    ("X pos (cm)", "stage_x", "cm", 10), ("hexa x (um)", "stage_x", "um", 0.001), ("piezo Y [mm]", "piezo_y", "mm", 1000), ("Stage X [m]", "stage_x", "m", 1000)])
def test_headings_that_say_their_unit_are_understood_and_converted(head, role, unit, factor):
    from acquire.sample_sheet import conversions, read_rows
    table = parse(f"name,{head}\nA,2\n".encode())
    assert table["roles"] == dict(name=0, **{role: 1}) or table["likely"].get("name") == 0 and table["roles"] == {role: 1}
    assert table["units"] == {"1": unit}
    roles = {"name": 0, role: 1}
    made = conversions(table["headers"], roles, table["units"])
    assert (made[0]["factor"] if made else 1) == factor
    row = read_rows(table["headers"], table["rows"], roles, table["units"])[0]
    assert row["position"] == {role: round(2 * factor, 6)}


def test_bar_and_holder_have_many_spellings():
    for head in ("Bar", "Bar name", "Bar/Holder", "Holder no."):
        table = parse(f"Sample,{head}\nA,B1\n".encode())
        assert table["roles"].get("holder") == 1 or table["likely"].get("holder") == 1, head


def test_a_name_on_another_bar_is_asked_about_and_nothing_is_chosen_for_the_user(lab):
    lab.bring("name,bar\nPS-ref,B1\nF1,B1\n", dry_run=False)
    ortiz = "name,bar\nPS-ref,Ort\nO2,Ort\n"
    check = lab.bring(ortiz)
    assert check["foreign"] == 1 and check["need_names"] and check["matched_rows"] == [dict(name="PS-ref", bar="B1", owner="", foreign=True)]
    with pytest.raises(ValueError, match="Say whether the 1 names that are on other bars"):
        lab.bring(ortiz, dry_run=False)
    kept = lab.bring(ortiz, names="update")
    assert not kept["need_names"] and kept["renamed"] == []
    done = lab.bring(ortiz, names="new", dry_run=False)
    assert done["renamed"] == [["PS-ref", "PS-ref (2)"]]
    found = {s["name"]: s["holder"] for s in lab.book.read(fresh=True)["samples"]}
    assert found == {"PS-ref": "B1", "F1": "B1", "PS-ref (2)": "Ort", "O2": "Ort"}
    own = lab.bring("name,bar\nF1,B1\n")  # the same bar again: the same samples, no question
    assert own["foreign"] == 0 and not own["need_names"]


def test_two_new_bars_cannot_get_one_name(lab):
    lab.bring("name,bar\nA1,X\nA2,Y\n", dry_run=False)
    with pytest.raises(ValueError, match="same new name, “O”"):
        lab.bring("name,bar\nC1,X\nC2,Y\n", bars={"X": "O", "Y": "O"})
