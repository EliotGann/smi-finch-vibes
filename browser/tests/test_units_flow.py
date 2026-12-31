"""Positions in micrometres along a long bar are refused with an offer to convert, and the answers are remembered for the next list, in Firefox."""

from test_browser import firefox, until  # noqa: F401 - pytest fixture
from flowkit import control_window

BUTTON = "return [...document.querySelectorAll('.unit-offers button')].map(b => b.textContent)"


def test_micrometres_along_a_long_bar_are_offered_in_millimetres_and_remembered(monkeypatch, tmp_path, firefox):  # noqa: F811
    with control_window(monkeypatch, tmp_path, firefox) as page:
        page.press("Samples")
        page.press("Import a spreadsheet…")
        page.paste("name\tx\ty\nA\t10000\t100\nB\t45000\t100\n")
        until(lambda: page.shows("Answer the"))
        page.press("Yes to all 3") if page.shows("Yes to all 3") else page.press("Yes")
        until(lambda: page.js(BUTTON))
        offer = page.js(BUTTON)[0]
        assert "coarse stage" in offer and "converted to mm" in offer and "all of them fit" in offer
        assert page.shows("outside what the stage can reach")
        page.js("document.querySelector('.unit-offers button').click()")
        until(lambda: page.shows("Converted:"))
        assert not page.shows("outside what the stage can reach")
        until(lambda: page.js("return [...document.querySelectorAll('button')].some(b => /^Import \\d/.test(b.textContent) && !b.disabled)"))
        page.press("Import 2 samples")
        until(lambda: {n: s["nominal"]["stage_x"] for n, s in page.samples().items()} == {"A": 10.0, "B": 45.0})
        # The same headings in the next list: the answers of last time are used, and the refusal does not come back.
        page.press("Import a spreadsheet…")
        page.paste("name\tx\ty\nC\t20000\t100\n")
        until(lambda: page.shows("The answers of last time were used for"))
        until(lambda: page.shows("Converted:"))
        assert not page.js(BUTTON)


def test_millimetres_that_are_beyond_the_travel_are_not_offered_as_micrometres(monkeypatch, tmp_path, firefox):  # noqa: F811
    with control_window(monkeypatch, tmp_path, firefox) as page:
        page.press("Samples")
        page.press("Import a spreadsheet…")
        page.paste("name\tX [mm]\nA\t59\nB\t5\n")
        until(lambda: page.shows("Answer the"))
        page.press("Yes")
        until(lambda: page.shows("outside what the stage can reach"))
        assert not page.js(BUTTON)  # 59 mm is 59 mm: the list is longer than the stage, nothing to convert
