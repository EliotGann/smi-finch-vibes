"""The import asks about names and bars, in Firefox: a field keeps its focus while it is typed in, and nothing is chosen for the user."""

import pytest

from test_browser import firefox, until  # noqa: F401 - pytest fixture
from flowkit import control_window


def test_a_new_bar_name_can_be_typed_and_equal_names_are_asked_about(monkeypatch, tmp_path, firefox):  # noqa: F811
    with control_window(monkeypatch, tmp_path, firefox) as page:
        page.book.edit(dict(op="import", headers=["name", "bar"], rows=[["PS-ref", "B1"], ["F1", "B1"]], roles=dict(name=0, holder=1), dry_run=False), "pass-123")
        page.press("Samples")
        page.press("Import a spreadsheet…")
        page.paste("name\tbar\nPS-ref\tB1\nO2\tB1\nO3\tOrt\n")
        until(lambda: page.shows("Answer the yellow column"))
        page.press("Yes")
        until(lambda: page.shows("has 2 samples already"))
        until(lambda: page.js("return !!document.querySelector('[aria-label=\"Name of the new bar for B1\"]')"))
        page.js("document.querySelector('[aria-label=\"Name of the new bar for B1\"]').focus(); document.querySelector('[aria-label=\"Name of the new bar for B1\"]').select()")
        page.type_keys("Ortiz-B1")
        until(lambda: page.js("return document.querySelector('[aria-label=\"Name of the new bar for B1\"]').value") == "Ortiz-B1")
        assert page.js("return document.activeElement.getAttribute('aria-label')") == "Name of the new bar for B1"
        until(lambda: page.shows("Creates 1 holder: Ortiz-B1") or page.shows("Ortiz-B1"))
        # Nothing is chosen for the user when a name is on another bar.
        until(lambda: page.shows("on another bar or another person’s than the list says"))
        assert page.js("return [...document.querySelectorAll('[name=same-names]')].every(r => !r.checked)")
        assert page.js("return [...document.querySelectorAll('button')].find(b => /^Import \\d/.test(b.textContent)).disabled")
        page.js("document.querySelector('[name=same-names]').click()")
        until(lambda: not page.js("return [...document.querySelectorAll('button')].find(b => /^Import \\d/.test(b.textContent)).disabled"))
        assert page.shows("on another bar or another person’s than the list says")
