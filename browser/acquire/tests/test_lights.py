from acquire.lights import Lights


def test_a_scan_is_marked_only_when_most_of_it_had_no_beam():
    lights = Lights()
    for at, ring, shutter in ((0, 400, "open"), (100, 0, "open"), (130, None, "open"), (200, 400, "closed"), (300, 400, "open")):
        lights.see(at, ring, shutter)
    assert lights.dark(10, 90) is None and lights.dark(110, 190) == "no beam in the ring"
    assert lights.dark(210, 290) == "photon shutter closed" and lights.dark(50, 110) is None
    assert lights.dark(150, 250) and lights.dark(400, 500) is None
    assert lights.dark(-100, -50) is None and lights.dark(None, 5) is None  # before Finch looked, it does not know
