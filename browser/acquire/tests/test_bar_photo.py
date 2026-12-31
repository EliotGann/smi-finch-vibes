"""A bar from a photo: the geometry of the photo (a turned bar, a photo at an angle), the two clicks on the camera (tilt, swapped ends, the stages' limits)
and what is kept and never replaced."""

import asyncio
import base64
from io import BytesIO
import math

from PIL import Image
import pytest

from acquire import bar_photo
from acquire.bar_photo import Camera, Marks, Photos, homography, near, plan, solve
from acquire.commissioning import Refused
from acquire.samples import SampleBook
from acquire.tests.memory_redis import MemoryRedis
from test_samples import client  # noqa: F401 - the fixture

LENGTH, WIDTH = 100.0, 12.0
TRUE = {f"Film {i}": 6 + 8 * i for i in range(1, 12) if i != 8}  # mm from end A; one place is empty, so the bar is not the same seen from the other end
CAMERA = Camera(matrix=((0.2, 0), (0, 0.2)), huber_matrix=((200, 0), (0, 200)))
LIMITS = dict(piezo_x=(-65000., 5000.), piezo_y=(-5000., 5000.), stage_x=(-50., 50.), stage_y=(-50., 50.))


def camera_of(angle=0.0, tilt=0.0, scale=20.0, centre=(1200., 900.), turn=0.0, k1=0.0):
    """A photo of the plane of the bar as pixels: a view from `angle` degrees off the normal across the bar and `tilt` along it, then turned by `turn`."""
    a, t, r = math.radians(angle), math.radians(tilt), math.radians(turn)

    def project(s, y):
        x, y = s - LENGTH / 2, y
        z = 1000.0 + x * math.sin(a) + y * math.sin(t)  # distance from the lens, mm
        u, v = x * math.cos(a) / z * 1000 * scale / 1.0, -y * math.cos(t) / z * 1000 * scale / 1.0
        u, v = u * 1, v * 1
        q = 1 + k1 * (u * u + v * v) / 1e6
        u, v = u * q, v * q
        return (centre[0] + u * math.cos(r) - v * math.sin(r), centre[1] + u * math.sin(r) + v * math.cos(r))
    return project


def marked(project, corners=False, **more):
    """Marks as a person would click them: the two corners on the top edge, perhaps the other two, and each film."""
    base = dict(length=LENGTH, width=WIDTH, outboard="A", edge="top", a=project(0, WIDTH / 2), b=project(LENGTH, WIDTH / 2))
    if corners:
        base["corners"] = [project(0, -WIDTH / 2), project(LENGTH, -WIDTH / 2)]
    films = [dict(id=f"m{i}", name=n, c=project(s, 0), e=(project(s - 3, 0), project(s + 3, 0))) for i, (n, s) in enumerate(TRUE.items())]
    return Marks.model_validate(dict(base, samples=films, **more))


def worst(found):
    return max(abs(r["s"] - TRUE[r["name"]]) for r in found["rows"])


def test_a_turned_photo_gives_the_millimetres_along_the_bar():
    for turn in (0, 17, 90, 180, 203):
        found = solve(marked(camera_of(turn=turn)))
        assert worst(found) < 0.01 and found["mode"] == "line" and abs(found["rows"][0]["t"] + 6) < 0.01 and found["a_left"] is True
        assert found["rows"][0]["width"] == pytest.approx(6, abs=0.01) and found["rows"][1]["pitch"] == pytest.approx(8, abs=0.01)


def test_the_two_ends_alone_miss_an_angled_photo_and_the_corners_straighten_it():
    project = camera_of(angle=25, tilt=8)
    plain, straightened = solve(marked(project)), solve(marked(project, corners=True))
    assert worst(plain) > 1.0 and worst(straightened) < 0.01 and straightened["mode"] == "corners"
    assert straightened["skew"] > 1.03 and any("angle" in w for w in straightened["warnings"])
    assert not any("angle" in w for w in plain["warnings"])


def test_the_other_corners_are_found_whatever_the_order_and_the_way_the_photo_is_held():
    for turn in (0, 90, 180, 270):
        project = camera_of(angle=15, turn=turn)
        shuffled = marked(project, corners=True)
        shuffled.corners.reverse()
        assert worst(solve(shuffled)) < 0.01 and solve(shuffled)["a_left"] is True


def test_across_the_bar_is_positive_to_the_left_of_the_way_from_a_to_b_and_a_mirror_image_flips_it():
    project = camera_of()
    up = marked(project)
    up.samples[0].c = project(14, 4)
    assert solve(up)["rows"][0]["t"] == pytest.approx(-2, abs=0.01)  # 2 mm below the top edge
    up.mirrored = True
    assert solve(up)["rows"][0]["t"] == pytest.approx(2, abs=0.01) and solve(up)["a_left"] is False


def test_bad_marks_are_refused_in_words():
    project = camera_of()
    with pytest.raises(ValueError, match="both of the other corners"):
        solve(marked(project, corners=True, width=None))
    two = marked(project)
    two.b = two.a
    with pytest.raises(ValueError, match="same place"):
        solve(two)
    crossed = marked(project, corners=True)
    crossed.corners = [project(0, -WIDTH / 2), project(LENGTH, 3 * WIDTH)]
    with pytest.raises(ValueError, match="same side"):
        solve(crossed)


def test_overlap_outside_and_names_are_noticed():
    project = camera_of()
    marks = marked(project)
    marks.samples[1].e = (project(TRUE["Film 2"] - 7, 0), project(TRUE["Film 2"] + 7, 0))  # 14 wide at a pitch of 8
    marks.samples[2].name = ""
    marks.samples.append(marks.samples[3].model_copy(update=dict(id="x", c=project(LENGTH + 5, 0), e=None)))
    marks.outboard = None
    words = " ".join(solve(marks)["warnings"])
    assert "overlap by" in words and "outside the bar" in words and "Used twice" in words and "without a name" in words and "outboard" in words
    assert solve(marked(project))["inboard"] == "B"


def stage(x, y, z=5000.0):
    """The stages when the beam is at a place, x and y in µm: the coarse stage takes whole millimetres up to its limit, the fine one the rest."""
    big = max(-50.0, min(50.0, round(x / 1000)))
    return dict(piezo_x=x - 1000 * big, piezo_y=y, piezo_z=z, stage_x=big, stage_y=0.0, stage_z=0.0, piezo_th=0.0)


def at(pose):
    return pose["piezo_x"] + 1000 * pose["stage_x"]


def bar_on_stage(tilt=0.0, shift=(0.0, 0.0), length=LENGTH):
    """Where the two ends are for the stages: A at the left of the camera picture (high x, as the camera's matrix is positive), B to the right, 100 mm away."""
    sin, cos = math.sin(math.radians(tilt)), math.cos(math.radians(tilt))
    return stage(46000 + shift[0], 200 + shift[1]), stage(46000 + shift[0] - length * 1000 * cos, 200 + shift[1] - length * 1000 * sin)


def test_the_clicks_agree_with_the_photo_and_the_tilt_is_said():
    marks = marked(camera_of(turn=12))
    a, b = bar_on_stage(tilt=0.2)
    found = plan(marks, a, b, CAMERA, LIMITS)
    assert found["ok"] and found["agree"]["tilt"] == pytest.approx(0.2, abs=0.005) and abs(found["agree"]["difference"]) < 0.01
    rows = {r["name"]: r for r in found["rows"]}
    assert at(rows["Film 1"]["pose"]) == pytest.approx(at(a) - 14000, abs=40) and (rows["Film 11"]["pose"]["piezo_y"] + 1000 * rows["Film 11"]["pose"]["stage_y"]) == pytest.approx(  # the coarse stage takes what the fine one cannot reach
        a["piezo_y"] - 6000 - 94000 * math.tan(math.radians(0.2)), abs=40)
    assert found["check"] in {r["id"] for r in found["rows"]}


def test_length_off_a_little_is_a_note_and_off_by_a_few_percent_is_refused():
    marks = marked(camera_of())
    a, b = bar_on_stage(length=LENGTH + 0.9)
    found = plan(marks, a, b, CAMERA, LIMITS)
    assert found["ok"] and any("off by +0.9 mm" in n for n in found["notes"])
    assert at(found["rows"][-1]["pose"]) == pytest.approx(at(a) - 94 / 100 * 100900, abs=2)  # the samples are spread over what was measured
    a, b = bar_on_stage(length=LENGTH * 1.06)
    found = plan(marks, a, b, CAMERA, LIMITS)
    assert not found["ok"] and "mm apart" in found["problems"][0] and "+6.0%" in found["problems"][0]


def test_a_steep_bar_is_refused_for_its_tilt():
    found = plan(marked(camera_of()), *bar_on_stage(tilt=4.0), CAMERA, LIMITS)
    assert not found["ok"] and "tilted by 4.0°" in found["problems"][0]


def test_swapped_ends_are_caught_by_the_photo_and_by_the_last_time_and_the_check_sample_tells_them_apart():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    earlier = dict(a=a, b=b)
    found = plan(marks, b, a, CAMERA, LIMITS)
    assert not found["ok"] and "A is on the left" in found["problems"][0] and "swapped" in found["problems"][0]
    marks.edge = None  # without the photo's word the last time still tells
    assert plan(marks, b, a, CAMERA, LIMITS)["ok"]
    found = plan(marks, b, a, CAMERA, LIMITS, earlier=earlier)
    assert not found["ok"] and "swapped" in found["problems"][0]
    marks.edge = "bottom"  # the corners were on the bottom edge: the same clicks are then right the other way round
    assert "A is on the right" in plan(marks, a, b, CAMERA, LIMITS)["problems"][0]
    marks.edge = "top"
    assert plan(marks, a, b, CAMERA, LIMITS, earlier=earlier)["ok"]
    here = plan(marks, a, b, CAMERA, LIMITS)
    pick = next(r for r in here["rows"] if r["id"] == here["check"])
    mirror = LENGTH - pick["s"]
    assert min(abs(mirror - r["s"]) for r in here["rows"] if r is not pick) > 1.5  # swapped, it would be beside no sample


def test_the_across_offset_follows_the_camera_and_the_bars_direction():
    project = camera_of()
    marks = marked(project)
    marks.samples[0].c = project(14, 4)
    a, b = bar_on_stage()
    up = plan(marks, a, b, CAMERA, LIMITS)["rows"][0]["pose"]
    assert up["piezo_y"] - a["piezo_y"] == pytest.approx(-2000, abs=5)  # 2 mm below the top edge: the left of A to B in the picture is up, which is +y here
    flipped = Camera(matrix=((0.2, 0), (0, -0.2)), huber_matrix=((200, 0), (0, -200)))
    low = plan(marks, a, b, flipped, LIMITS)["rows"][0]["pose"]
    assert low["piezo_y"] - a["piezo_y"] == pytest.approx(2000, abs=5)


def test_a_long_bar_is_divided_between_the_stages_and_every_place_is_inside_the_limits():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    assert (a["stage_x"], b["stage_x"], b["piezo_x"]) == (46.0, -50.0, -4000.0)  # the coarse stage did the long way, the fine one the rest
    found = plan(marks, a, b, CAMERA, LIMITS)
    totals = [at(r["pose"]) for r in found["rows"]]
    assert found["ok"] and all(r["ok"] for r in found["rows"]) and all(-50 <= r["pose"]["stage_x"] <= 50 for r in found["rows"])
    assert totals == sorted(totals, reverse=True) and totals[0] - totals[-1] == pytest.approx(80000, abs=2)
    tight = plan(marks, a, b, CAMERA, dict(LIMITS, stage_x=(-10., 10.)))
    assert not tight["rows"][0]["ok"] and "beyond the limit" in tight["rows"][0]["why"] and tight["rows"][5]["ok"]


def test_near_goes_where_the_bar_was_before_or_only_the_way_that_fits():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    assert near("A", marks, CAMERA, LIMITS)["pose"] is None
    assert near("A", marks, CAMERA, LIMITS, found=dict(a=a, b=b))["pose"]["piezo_x"] == a["piezo_x"]
    one_way = near("B", marks, CAMERA, LIMITS, a_pose=a)
    assert (one_way["pose"]["stage_x"], one_way["pose"]["piezo_x"]) == (-50.0, -4000.0) and "to the right" in one_way["why"]  # the coarse stage to its limit, the fine one the rest
    marks.edge = None
    either = near("B", marks, CAMERA, dict(LIMITS, piezo_x=(-65000., 65000.)), a_pose=stage(0.0, 0.0))
    assert {c["side"] for c in either["candidates"]} == {"left", "right"} and either["pose"] is None
    with pytest.raises(Refused, match="reach"):
        near("B", marks, CAMERA, dict(LIMITS, stage_x=(-1., 1.), piezo_x=(-1000., 1000.)), a_pose=dict(a, stage_x=0.0, piezo_x=0.0))
    with pytest.raises(Refused, match="Click corner A"):
        near("B", marks, CAMERA, LIMITS)


def photo(size=(800, 600), kind="JPEG"):
    out = BytesIO()
    Image.new("RGB", size, "#8a8a90").save(out, kind)
    return base64.b64encode(out.getvalue()).decode()


def test_photos_are_kept_for_a_bar_and_refused_in_words(client):  # noqa: F811
    store = Photos(MemoryRedis())
    assert not store.info("bar1")["has"]
    meta = store.put_image("bar1", photo())
    assert meta["size"] == [800, 600] and store.image("bar1")[1] == "image/jpeg" and store.put_image("bar2", photo(kind="PNG"))["mime"] == "image/png"
    for refused, words in ((base64.b64encode(b"\x00\x00\x00\x18ftypheic" + bytes(100)).decode(), "HEIC"), (base64.b64encode(b"nonsense").decode(), "not a JPEG"),
                           (photo((3200, 100)), "3000"), (base64.b64encode(bytes(bar_photo.MAX_BYTES + 1)).decode(), "MB"), ("%%%", "whole")):
        with pytest.raises(Refused, match=words):
            store.put_image("bar3", refused)
    with pytest.raises(Refused, match="Choose a photo"):
        store.put_marks("bar3", Marks())
    store.put_marks("bar1", Marks(length=100, kind="Long bar", width=12))
    assert store.info("bar1")["marks"]["length"] == 100 and store.kinds() == [dict(name="Long bar", length=100.0, width=12.0)]
    store.put_image("bar1", photo())
    assert store.info("bar1")["marks"] is None  # other pixels: the old marks are not about this picture
    store.remove("bar1")
    assert not store.info("bar1")["has"] and store.client.get(bar_photo.PREFIX + "index") == b'["bar2"]'
    for n in range(bar_photo.MOST_PHOTOS):
        try:
            store.put_image(f"x{n}", photo((10, 10)))
        except Refused as why:
            assert "40 bars" in str(why)
            break
    else:
        raise AssertionError("no limit")


def fill_book():
    book = SampleBook(MemoryRedis())
    hid = book.edit(dict(op="holder", name="Bar 1"))["holder_id"]
    book.edit(dict(op="mount", holder_id=hid, previous=None))
    return book, hid


def rows_for(found):
    return [dict(name=r["name"], pose=r["pose"]) for r in found["rows"]]


def test_filling_marks_the_places_to_be_confirmed_and_keeps_what_someone_confirmed():
    book, hid = fill_book()
    found = plan(marked(camera_of()), *bar_on_stage(), CAMERA, LIMITS)
    book.edit(dict(op="add", name="Film 3", holder_id=hid, pose=dict(piezo_x=1., piezo_y=2., piezo_z=3.)), "pass-1")  # confirmed by hand
    book.edit(dict(op="add", name="Film 4", holder_id=hid), "pass-1")  # listed, no place yet
    book.edit(dict(op="add", name="Film 5", holder_id=None), "pass-1")  # listed, on no bar
    other = book.edit(dict(op="holder", name="Bar 2"))["holder_id"]
    book.edit(dict(op="add", name="Film 6", holder_id=other), "pass-1")
    reply = book.edit(dict(op="photo_fill", holder_id=hid, rows=rows_for(found)), "pass-1")
    assert reply["kept"] == ["Film 3"] and reply["joined"] == 1 and reply["added"] == 6 and reply["placed"] == 2 and reply["skipped"] == ["Film 6 is on Bar 2"]
    samples = {s["name"]: s for s in book.catalogue["samples"]}
    assert samples["Film 3"]["nominal"]["piezo_x"] == 1 and not samples["Film 3"]["md"].get("to_confirm")
    assert samples["Film 4"]["md"]["to_confirm"] and samples["Film 5"]["holder_id"] == hid and samples["Film 5"]["md"]["to_confirm"]
    assert samples["Film 7"]["md"]["to_confirm"] and samples["Film 7"]["nominal"]["frame"] == "lab" and samples["Film 6"]["holder_id"] == other
    assert not samples["Film 6"]["nominal"].get("piezo_x")
    again = book.edit(dict(op="photo_fill", holder_id=hid, rows=rows_for(found), overwrite=True), "pass-1")
    assert again["kept"] == [] and again["placed"] == 9 and again["added"] == 0
    assert {s["name"]: s for s in book.catalogue["samples"]}["Film 3"]["nominal"]["piezo_x"] == pytest.approx(found["rows"][2]["pose"]["piezo_x"])
    with pytest.raises(ValueError, match="on the stage"):
        book.edit(dict(op="photo_fill", holder_id=other, rows=rows_for(found)), "pass-1")


def test_a_fill_does_not_touch_places_that_were_worked_out_when_the_rest_were_confirmed():
    book, hid = fill_book()
    found = plan(marked(camera_of()), *bar_on_stage(), CAMERA, LIMITS)
    book.edit(dict(op="photo_fill", holder_id=hid, rows=rows_for(found)), "pass-1")
    ids = [dict(sample_id=s["id"], updated=s["updated"]) for s in book.catalogue["samples"][:2]]
    book.edit(dict(op="confirm", samples=ids), "pass-1")
    moved = plan(marked(camera_of()), *bar_on_stage(shift=(500.0, 0.0)), CAMERA, LIMITS)
    reply = book.edit(dict(op="photo_fill", holder_id=hid, rows=rows_for(moved)), "pass-1")
    assert len(reply["kept"]) == 2 and reply["placed"] == 8


def test_the_service_refuses_nonsense_with_the_reason_and_fills_nothing(monkeypatch):
    from acquire.service import Acquisition
    service = Acquisition.__new__(Acquisition)
    service.options, service.photo_book, service.bookmarks = dict(bookmarks=True), Photos(MemoryRedis()), None
    book, hid = fill_book()
    service.bookmarks = book

    async def proposal():
        return "pass-1"
    service.proposal = proposal
    service.get_camera = lambda: None
    monkeypatch.setattr("acquire.service.read_limits", lambda camera: LIMITS)

    async def follow():
        return 0
    service.follow_samples = follow
    run = lambda body: asyncio.run(service.bar_photo(body))  # noqa: E731
    run(dict(op="image", holder_id=hid, data=photo()))
    project = camera_of()
    marks = marked(project).model_dump(mode="json")
    run(dict(op="marks", holder_id=hid, marks=marks))
    cam = dict(matrix=CAMERA.matrix, huber_matrix=CAMERA.huber_matrix)
    a, b = bar_on_stage()
    shown = run(dict(op="plan", holder_id=hid, a_pose=a, b_pose=b, camera=cam))
    assert shown["ok"] and not book.catalogue["samples"]  # looking changes nothing
    with pytest.raises(Refused, match="mm apart"):
        run(dict(op="fill", holder_id=hid, a_pose=a, b_pose=bar_on_stage(length=LENGTH * 1.1)[1], camera=cam))
    assert not book.catalogue["samples"]
    reply = run(dict(op="fill", holder_id=hid, a_pose=a, b_pose=b, camera=cam))
    assert reply["added"] == 10 and len(book.catalogue["samples"]) == 10 and Photos.info(service.photo_book, hid)["found"]["a"]["piezo_x"] == a["piezo_x"]
    assert run(dict(op="near", holder_id=hid, end="A", camera=cam))["pose"]["piezo_x"] == a["piezo_x"]
    assert homography([[0, 0], [1, 0], [1, 1], [0, 1]], [[0, 0], [2, 0], [2, 2], [0, 2]]).shape == (3, 3)
