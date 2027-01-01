"""A bar from a photo: the geometry of the photo (a turned bar, a photo at an angle), the two clicks on the camera (tilt, swapped ends, the stages' limits)
and what is kept and never replaced."""

import asyncio
import base64
from io import BytesIO
import math

from PIL import Image
import pytest

from acquire import bar_photo
from acquire.bar_photo import Camera, Marks, Photos, homography, near, plan, solve, strays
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
    base = dict(length=LENGTH, width=WIDTH, a=project(0, WIDTH / 2), b=project(LENGTH, WIDTH / 2))
    if corners:
        base["corners"] = [project(0, -WIDTH / 2), project(LENGTH, -WIDTH / 2)]
    films = [dict(id=f"m{i}", name=n, c=project(s, 0), e=(project(s - 3, 0), project(s + 3, 0))) for i, (n, s) in enumerate(TRUE.items())]
    return Marks.model_validate(dict(base, samples=films, **more))


def worst(found):
    return max(abs(r["s"] - TRUE[r["name"]]) for r in found["rows"])


def test_a_turned_photo_gives_the_millimetres_along_the_bar():
    for turn in (0, 17, 90, 180, 203):
        found = solve(marked(camera_of(turn=turn)))
        assert worst(found) < 0.01 and found["mode"] == "line" and abs(found["rows"][0]["t"] + 6) < 0.01 and found["body_right"] is True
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
        assert worst(solve(shuffled)) < 0.01 and solve(shuffled)["body_right"] is True


def test_across_the_bar_is_positive_to_the_left_of_the_way_from_a_to_b_and_a_mirror_image_flips_it():
    project = camera_of()
    up = marked(project)
    up.samples[0].c = project(14, 4)
    assert solve(up)["rows"][0]["t"] == pytest.approx(-2, abs=0.01)  # 2 mm below the top edge
    up.mirrored = True
    assert solve(up)["rows"][0]["t"] == pytest.approx(2, abs=0.01) and solve(up)["body_right"] is False


def test_bad_marks_are_refused_in_words():
    project = camera_of()
    with pytest.raises(ValueError, match="needs the width"):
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
    words = " ".join(solve(marks)["warnings"])
    assert "overlap by" in words and "outside the bar" in words and "Used twice" in words and "without a name" in words and "other two corners" in words
    assert "outboard" not in words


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
    assert len(found["check_ids"]) == 3 and found["checks"] == []


def test_length_off_a_little_is_a_note_and_off_by_a_few_percent_is_refused():
    marks = marked(camera_of())
    a, b = bar_on_stage(length=LENGTH + 0.9)
    found = plan(marks, a, b, CAMERA, LIMITS)
    assert found["ok"] and any("+0.9 mm from the length you gave" in n for n in found["notes"])
    assert at(found["rows"][-1]["pose"]) == pytest.approx(at(a) - 94 / 100 * 100900, abs=2)  # the samples are spread over what was measured
    a, b = bar_on_stage(length=LENGTH * 1.06)
    found = plan(marks, a, b, CAMERA, LIMITS)
    assert not found["ok"] and "mm apart" in found["problems"][0] and "+6.0%" in found["problems"][0]


def test_a_steep_bar_is_refused_for_its_tilt():
    found = plan(marked(camera_of()), *bar_on_stage(tilt=4.0), CAMERA, LIMITS)
    assert not found["ok"] and "tilted by 4.0°" in found["problems"][0]


def test_the_order_of_the_clicks_and_the_old_edge_and_outboard_answers_change_nothing():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    one, two = plan(marks, a, b, CAMERA, LIMITS), plan(marks, b, a, CAMERA, LIMITS)
    assert one["ok"] and [r["pose"] for r in one["rows"]] == [r["pose"] for r in two["rows"]] and two["left"] == one["left"]
    old = Marks.model_validate(dict(marks.model_dump(mode="json"), edge="bottom", outboard="B"))  # kept by an older version: nothing reads them
    assert [r["pose"] for r in plan(old, a, b, CAMERA, LIMITS)["rows"]] == [r["pose"] for r in one["rows"]] and "edge" not in old.model_dump()


def test_the_bar_turned_half_a_round_is_decided_by_looking_and_flip_puts_every_film_at_the_other_end():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    straight, turned = plan(marks, a, b, CAMERA, LIMITS), plan(marks, a, b, CAMERA, LIMITS, flip=True)
    by = lambda found: {r["name"]: at(r["pose"]) for r in found["rows"]}  # noqa: E731
    assert by(straight)["Film 1"] == pytest.approx(at(a) - 14000, abs=40) and by(turned)["Film 1"] == pytest.approx(at(a) - 86000, abs=40)
    far = straight["check_ids"]
    names = {r["id"]: r["name"] for r in straight["rows"]}
    assert [names[i] for i in far][0] == "Film 1" and [names[i] for i in far][-1] == "Film 11" and len(far) == 3
    # the person finds Film 10 (86 mm from A) where the first film was meant to be, 14 mm from the left end: the opposite order, and flipping explains it
    said = plan(marks, a, b, CAMERA, LIMITS, looked=[dict(id=far[0], answer="other", name="Film 10")])
    assert not said["ok"] and said["suggest_flip"] and "opposite order" in said["problems"][0]
    now = plan(marks, a, b, CAMERA, LIMITS, flip=True)
    first = {r["name"]: r for r in now["rows"]}["Film 10"]["pose"]
    assert at(first) == pytest.approx(at(a) - 14000, abs=40)  # Film 10 is where it was looked at
    # a film that is not on the photo's list of places is another bar
    other = plan(marks, a, b, CAMERA, LIMITS, looked=[dict(id=far[0], answer="other", name="")])
    assert not other["suggest_flip"] and "another bar" in other["problems"][0]
    # the two ends are told apart across the bar too: turned, the bar's top edge in the camera is the photo's other edge, so the width is needed
    marks.width = None
    assert "width" in plan(marks, a, b, CAMERA, LIMITS, flip=True)["problems"][0] and plan(marks, a, b, CAMERA, LIMITS)["ok"]


def test_three_looks_say_the_error_found_improve_the_fit_and_name_the_likely_cause():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    base = plan(marks, a, b, CAMERA, LIMITS)
    far, rows = base["check_ids"], {r["id"]: r for r in base["rows"]}

    def look(errors):
        """Clicks where the films really are: the planned place plus an error in µm for each of the three."""
        return [dict(id=i, answer="click", pose=dict(rows[i]["base"], piezo_x=rows[i]["base"]["piezo_x"] + e[0], piezo_y=rows[i]["base"]["piezo_y"] + e[1])) for i, e in zip(far, errors)]
    good = plan(marks, a, b, CAMERA, LIMITS, looked=look([(100, 0), (-200, 50), (100, 0)]))
    assert good["summary"] == "The 3 films were 0.1, 0.2 and 0.1 mm off" and good["checked"] == 3 and good["ok"]
    assert good["accuracy"]["likely"] < 0.3 and "looking at 3 films" in good["accuracy"]["text"]
    # a common shift: every place moves by it, and the cause says so
    shifted = plan(marks, a, b, CAMERA, LIMITS, looked=look([(600, 0)] * 3))
    assert "differently" in shifted["cause"] and shifted["fitted"]
    assert at(shifted["rows"][0]["pose"]) == pytest.approx(at(base["rows"][0]["pose"]) + 600, abs=1) and at(shifted["rows"][-1]["pose"]) == pytest.approx(at(base["rows"][-1]["pose"]) + 600, abs=1)
    # a drift along the bar (a wrong length): the fit follows it, the places at both ends and in the middle end within 0.05 mm
    drift = plan(marks, a, b, CAMERA, LIMITS, looked=look([(0, 0), (-1000 * 0.5 * 0.9, 0), (-1000, 0)]))
    assert "grows along the bar" in drift["cause"]
    assert abs(at(drift["rows"][-1]["pose"]) - (at(base["rows"][-1]["pose"]) - 1000 * rows_f(base, -1))) < 60
    # an error that bends in the middle is a slanted photo
    bend = plan(marks, a, b, CAMERA, LIMITS, looked=look([(0, 0), (-900, 0), (0, 0)]))
    assert "slanted" in bend["cause"] and "other two corners" in bend["cause"]
    mid = {r["id"]: r for r in bend["rows"]}[far[1]]
    assert at(mid["pose"]) == pytest.approx(at(rows[far[1]]["base"]) - 900, abs=2)  # a curve through the three: the middle one is where it was looked at
    # several millimetres, a film's width: another bar
    wrong = plan(marks, a, b, CAMERA, LIMITS, looked=look([(4000, 0), (-3500, 0), (5000, 0)]))
    assert "another bar" in wrong["cause"]


def rows_f(found, i):
    return found["rows"][i]["f"]


def test_the_figure_for_samples_says_what_it_is_good_for_and_asks_for_a_look_at_small_ones():
    big, small = marked(camera_of()), marked(camera_of())
    small.samples[0].e = (camera_of()(TRUE["Film 1"] - 0.6, 0), camera_of()(TRUE["Film 1"] + 0.6, 0))  # 1.2 mm wide
    a, b = bar_on_stage()
    assert "scan across" not in plan(big, a, b, CAMERA, LIMITS)["accuracy"]["text"]
    text = plan(small, a, b, CAMERA, LIMITS)["accuracy"]["text"]
    assert "1.2 mm wide" in text and "scan across" in text and "about 0.4 mm" in text and "not looked at" in text
    assert "up to 1.5 mm" in text and "up to 1.5 mm" not in plan(marked(camera_of(), corners=True), a, b, CAMERA, LIMITS)["accuracy"]["text"]


def test_one_more_corner_says_whether_the_photo_is_slanted_before_it_is_used():
    slanted, straight = marked(camera_of(angle=30)), marked(camera_of())
    for marks in (slanted, straight):
        marks.corners = [camera_of(angle=30 if marks is slanted else 0)(0, -WIDTH / 2)]
    assert any("looks slanted" in w for w in solve(slanted)["warnings"]) and not any("slanted" in w for w in solve(straight)["warnings"])
    assert solve(straight)["mode"] == "line"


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


def test_near_goes_where_the_bar_was_before_or_by_the_length_the_way_that_fits():
    marks = marked(camera_of())
    a, b = bar_on_stage()
    assert near("first", marks, CAMERA, LIMITS)["pose"] is None
    found = dict(l=a, r=b, flip=False)
    assert near("first", marks, CAMERA, LIMITS, found=found)["pose"]["piezo_x"] == a["piezo_x"]
    assert near("other", marks, CAMERA, LIMITS, first=a, found=found)["pose"]["stage_x"] == b["stage_x"]  # from the left end to the right one
    assert near("other", marks, CAMERA, LIMITS, first=b, found=found)["pose"]["stage_x"] == a["stage_x"]  # and from the right one to the left
    one_way = near("other", marks, CAMERA, LIMITS, first=a)
    assert (one_way["pose"]["stage_x"], one_way["pose"]["piezo_x"]) == (-50.0, -4000.0) and "100 mm to the right" in one_way["why"]  # the coarse stage to its limit, the fine one the rest
    either = near("other", marks, CAMERA, dict(LIMITS, piezo_x=(-65000., 65000.)), first=stage(0.0, 0.0))
    assert {c["side"] for c in either["candidates"]} == {"left", "right"} and either["pose"] is None and "left or to the right" in either["why"]
    with pytest.raises(Refused, match="reach"):
        near("other", marks, CAMERA, dict(LIMITS, stage_x=(-1., 1.), piezo_x=(-1000., 1000.)), first=dict(a, stage_x=0.0, piezo_x=0.0))
    with pytest.raises(Refused, match="first corner"):
        near("other", marks, CAMERA, LIMITS)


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
    store.put_marks("bar3", Marks(length=80, a=(1, 2), names=["F1"]))  # without a photo only what is about the bar is kept
    assert store.info("bar3")["marks"] == dict(kind="", length=80.0, width=None, names=["F1"], absent=[])
    store.put_marks("bar1", Marks(length=100, kind="Long bar", width=12, names=["Film 1", "Film 2"], absent=["Film 2"], a=(10, 10), b=(300, 12)))
    assert store.info("bar1")["marks"]["length"] == 100 and store.kinds() == [dict(name="Long bar", length=100.0, width=12.0)]
    store.put_found("bar1", dict(piezo_x=1.0, piezo_y=2.0), dict(piezo_x=-99999.0, piezo_y=2.0), True)
    setup = dict(kind="Long bar", length=100.0, width=12.0, names=["Film 1", "Film 2"], absent=["Film 2"])
    store.put_image("bar1", photo())
    assert store.info("bar1")["marks"] == setup  # other pixels: the marks are not about this picture; the bar's own facts stay
    store.remove("bar1")
    info = store.info("bar1")
    assert not info["has"] and info["marks"] == setup and info["found"]["flip"] is True  # kind, size, names and the corners found at the camera stay
    assert store.client.get(bar_photo.PREFIX + "index") == b'["bar2"]'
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
    with pytest.raises(ValueError, match="length of the bar can be at most 2000 mm"):  # words, not the validator's
        run(dict(op="marks", holder_id=hid, marks=dict(marks, length=20000)))
    with pytest.raises(ValueError, match="width of the bar must be more than 0 mm"):
        run(dict(op="solve", marks=dict(marks, width=-1)))
    cam = dict(matrix=CAMERA.matrix, huber_matrix=CAMERA.huber_matrix)
    a, b = bar_on_stage()
    shown = run(dict(op="plan", holder_id=hid, p_pose=a, q_pose=b, camera=cam))
    assert shown["ok"] and not book.catalogue["samples"] and shown["renews"] == [] and shown["leftover"] == []  # looking changes nothing
    with pytest.raises(Refused, match="mm apart"):
        run(dict(op="fill", holder_id=hid, p_pose=a, q_pose=bar_on_stage(length=LENGTH * 1.1)[1], camera=cam))
    assert not book.catalogue["samples"]
    reply = run(dict(op="fill", holder_id=hid, p_pose=a, q_pose=b, camera=cam))
    assert reply["added"] == 10 and len(book.catalogue["samples"]) == 10 and reply["leftover"] == [] and "not looked at" in reply["accuracy"]
    found = Photos.info(service.photo_book, hid)["found"]
    assert found["l"]["piezo_x"] == a["piezo_x"] and found["flip"] is False
    assert run(dict(op="near", holder_id=hid, which="first", camera=cam))["pose"]["piezo_x"] == a["piezo_x"]
    # the same bar again: the places of the earlier fill are said to be renewed; one that this photo does not have is left over
    marks["samples"] = marks["samples"][1:]
    run(dict(op="marks", holder_id=hid, marks=marks))
    again = run(dict(op="plan", holder_id=hid, p_pose=a, q_pose=b, camera=cam))
    assert len(again["renews"]) == 9 and again["leftover"] == ["Film 1"]
    reply = run(dict(op="fill", holder_id=hid, p_pose=a, q_pose=b, camera=cam))
    assert reply["leftover"] == ["Film 1"]
    old = next(s for s in book.catalogue["samples"] if s["name"] == "Film 1")
    book.edit(dict(op="unplace", samples=[dict(sample_id=old["id"], updated=old["updated"])]), "pass-1")
    old = next(s for s in book.catalogue["samples"] if s["name"] == "Film 1")
    assert old["nominal"]["frame"] != "lab" and "from_photo" not in old["md"] and "to_confirm" not in old["md"]
    assert homography([[0, 0], [1, 0], [1, 1], [0, 1]], [[0, 0], [2, 0], [2, 2], [0, 2]]).shape == (3, 3)


# -- one mark far out of line

def row_of(n=12, pitch=8.0, across=0.0, off=None):
    off = off or {}
    """n marks pitch apart along a row at `across`; off = {index: (along shift, across shift)}. The jitter is a hand's."""
    out = []
    for i in range(n):
        ds, dt = off.get(i, (0.0, 0.0))
        out.append(dict(id=f"m{i}", name=f"Film {i + 1}", s=6 + pitch * i + ds + 0.2 * (-1) ** i, t=across + dt + 0.15 * (-1) ** (i // 2)))
    return out


def test_a_regular_bar_has_no_stray():
    assert strays(row_of()) == []
    assert strays(row_of(pitch=0.5)) == [] and strays([]) == []


def test_one_mark_far_across_is_a_stray_with_its_name_and_size():
    found = strays(row_of(9, across=-3.0))
    assert found == []
    found = strays(row_of(off={9: (0, 5.3)}))
    assert [x["id"] for x in found] == ["m9"] and found[0]["kind"] == "across" and found[0]["name"] == "Film 10"
    assert found[0]["text"].startswith("Film 10 is 5.") and found[0]["text"].endswith(" mm beside the row") and 5.0 < found[0]["mm"] < 5.6
    assert [x["id"] for x in strays(row_of(off={11: (0, -4.0)}))] == ["m11"]  # at the end of the bar as well
    assert [x["id"] for x in strays(row_of(off={0: (0, 3.0)}))] == ["m0"]


def test_a_row_that_is_a_little_slanted_against_the_corners_is_not_a_stray():
    slanted = [dict(r, t=r["t"] + 0.04 * r["s"]) for r in row_of()]  # 4 mm across 100 mm
    assert strays(slanted) == []
    slanted[9]["t"] += 5.0
    assert [x["id"] for x in strays(slanted)] == ["m9"]


def test_an_error_under_one_and_a_half_millimetres_is_not_pointed_out():
    assert strays(row_of(off={9: (0, 1.3)})) == []


def test_one_mark_out_of_place_along_the_bar_is_a_stray_but_a_missing_film_is_not():
    found = strays(row_of(off={5: (3.5, 0)}))
    assert [x["id"] for x in found] == ["m5"] and found[0]["kind"] == "along" and "along the bar" in found[0]["text"] and "Film 6" in found[0]["text"]
    gap = [r for r in row_of(13) if r["id"] != "m6"]  # a film is missing: one wide gap, nothing out of place
    assert strays(gap) == []
    assert strays(row_of(off={5: (1.2, 0)})) == []  # 1.2 mm is a hand's error
    assert strays(row_of(off={0: (4, 0)})) == [] and strays(row_of(off={11: (-4, 0)})) == []  # an end has one neighbour: cannot tell


def test_two_rows_made_on_purpose_are_each_judged_by_their_own_line():
    upper, lower = row_of(8, across=4.0), [dict(r, id="b" + r["id"], name="B" + r["name"]) for r in row_of(8, across=-4.0)]
    assert strays(upper + lower) == []
    staggered = [dict(r, s=r["s"] + 4.0) for r in lower]
    assert strays(upper + staggered) == []  # the rows interleave along the bar
    bad = row_of(8, across=4.0, off={3: (0, 3.0)})  # one mark of the upper row 3 mm beside its own row, far from the other row
    found = strays(bad + lower)
    assert [x["id"] for x in found] == ["m3"] and found[0]["kind"] == "across" and 2.5 < found[0]["mm"] < 3.5
    assert strays(row_of(8, across=4.0, off={3: (0, -3.0)}) + lower) == []  # half way between the rows: unclear, so nothing is asked
    uneven = row_of(10, across=4.0) + [dict(r, id="c" + r["id"]) for r in row_of(3, across=-4.0)]
    assert strays(uneven) == []  # a short second row is a row: nothing is asked


def test_three_marks_or_fewer_are_never_judged_and_a_pair_of_strays_is_doubtful_and_left_alone():
    assert strays(row_of(3, off={1: (0, 6.0)})) == [] and strays(row_of(2)) == []
    assert len(strays(row_of(4, off={3: (0, 6.0)}))) == 1
    assert strays(row_of(off={4: (0, 5.0), 5: (0, 5.0)})) == []  # two alike may be a second row


def test_solve_reports_strays_and_remembers_that_one_was_kept_until_it_is_moved():
    project = camera_of()
    marks = marked(project)
    assert solve(marks)["strays"] == []
    films = marks.samples
    films[5].c = project(TRUE[films[5].name], 5.3)
    first = solve(marks)["strays"]
    assert len(first) == 1 and first[0]["name"] == films[5].name and not first[0]["kept"] and first[0]["kind"] == "across"
    films[5].kept_at = films[5].c
    assert solve(marks)["strays"][0]["kept"] is True and not any("beside the row" in w for w in solve(marks)["warnings"])  # not a loud warning
    films[5].c = (films[5].c[0] + 3, films[5].c[1])  # moved: asked again
    assert solve(marks)["strays"][0]["kept"] is False


def test_the_plan_says_about_a_stray_quietly_and_never_refuses_for_it():
    project = camera_of()
    marks = marked(project)
    marks.samples[5].c = project(TRUE[marks.samples[5].name], 5.3)
    a, b = bar_on_stage()
    shown = plan(marks, a, b, CAMERA, LIMITS)
    assert shown["ok"] and any("beside the row" in n and "look at it on the photo" in n for n in shown["notes"])
    marks.samples[5].kept_at = marks.samples[5].c
    shown = plan(marks, a, b, CAMERA, LIMITS)
    assert shown["ok"] and any("you kept it" in n for n in shown["notes"]) and not any("look at it" in n for n in shown["notes"])
