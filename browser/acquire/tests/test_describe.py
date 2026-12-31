from acquire.describe import describe


def spec(**more):
    return dict(name="acquire_from_spec", args=[dict(name="FePS-03", detectors=["pil2M"], exposure_s=1.0, **more)])


def test_items_in_plain_words():
    edge = describe(spec(axes=[dict(type="energy", values=[7050, 7112, 7200])], md=dict(sample_id="s3")))
    assert edge == dict(sample="FePS-03", sample_id="s3", owner=None, data=True, goes=False, points=3, grazing=False, seconds=3.0, what="SAXS · energy 7050, 7112, 7200 eV")
    both = dict(name="acquire_from_spec", args=[dict(name="A", detectors=["pil2M", "pil900KW"], exposure_s=2, axes=[
        dict(type="motor", device="waxs", values=[0, 20]), dict(type="spatial", x=[0, 1, 2], y=[0, 1])])])
    assert describe(both)["what"] == "SAXS + WAXS · WAXS arc 0, 20 °, 3 × 2 spots" and describe(both)["seconds"] == 24
    assert describe(spec())["what"] == "SAXS · one image"
    assert describe(dict(name="load_sample", args=["h", "s3", 1.0, 100]))["sample_id"] == "s3"
    assert describe(dict(name="mv", args=["energy", 7112]))["what"] == "Move energy to 7112"
    assert describe(dict(name="rel_grid_scan", args=[["pil2M"], "sample_piezo_y", -5, 5, 3, "sample_piezo_x", -5, 5, 4]))["what"] == "SAXS · 4 × 3 spots"
    assert describe(dict(name="scan", args=[["pil2M"], "sample_piezo_x", 0, 100, "sample_piezo_y", 1, 1], kwargs=dict(num=6)))["what"] == "SAXS · 6 spots along X, 100 µm"
    assert describe(dict(name="count", args=[["pil2M"]], kwargs=dict(md=dict(sample_name="snapshot"))))["what"] == "SAXS · count"


def test_an_item_from_elsewhere_never_breaks_the_list():
    for item in (dict(name="acquire_from_spec"), dict(name="mv", args=[]), dict(name="load_sample", args=["h"]), dict(name="x", kwargs=None),
                 dict(name="acquire_from_spec", args=[dict(axes=[dict(type="time")])]), dict(name=None), {}):
        found = describe(item)
        assert found["what"] and not found["data"]


def test_scans_of_angles_and_slits_have_their_own_units():
    def what(motor, **md):
        return describe(dict(name="rel_scan", args=[["pin_diode"], motor, -0.25, 0.25], kwargs=dict(num=21, md=md)))["what"]
    assert what("sample_piezo_th", purpose="alignment") == "Pin diode · scan of the fine stage angle, 21 points over 0.5 °"
    assert what("cslit.h") == "Pin diode · scan of cslit.h, 21 points over 0.5"


def test_the_time_of_an_energy_scan_includes_what_it_waits():
    spec = dict(name="a", detectors=["pil2M"], exposure_s=1, scan_name="energy_scan_back",
                axes=[dict(type="temperature", values=[30], soak=100), dict(type="energy", values=[1, 2, 3], settle=2)], spots=dict(x=[0, 1, 2]))
    said = describe(dict(name="acquire_from_spec", args=[spec]))
    assert said["seconds"] == 3 + 6 + 100 and said["again"] is True
