from acquire.lights import Lights


def test_a_scan_is_marked_only_when_most_of_it_had_no_beam():
    lights = Lights()
    for at in range(0, 400, 5):
        lights.see(at, 0 if 100 <= at < 200 else 400, "closed" if 200 <= at < 300 else "open")
    lights.see(150, None, "open")
    assert lights.dark(10, 90) is None and lights.dark(110, 190) == "no beam in the ring"
    assert lights.dark(210, 290) == "photon shutter closed" and lights.dark(10, 120) is None and lights.dark(150, 250)
    assert lights.dark(-100, -50) is None and lights.dark(None, 5) is None  # before Finch looked, it does not know
    assert lights.dark(211, 214) is None  # opened and closed between two looks
