"""Whose samples these are, in Firefox: the owner is typed once at the import, "Only ours" hides the others' and the choice is remembered, and a change of others' is asked about."""

from test_browser import firefox, until  # noqa: F401 - pytest fixture
from flowkit import control_window


def test_owner_at_import_only_ours_and_the_question_before_deleting_others(monkeypatch, tmp_path, firefox):  # noqa: F811
    with control_window(monkeypatch, tmp_path, firefox) as page:
        page.book.edit(dict(op="import", headers=["name", "bar"], rows=[["Ortiz film", "O1"]], roles=dict(name=0, holder=1), owner="Ortiz", dry_run=False), "pass-123")
        page.press("Samples")
        page.press("Import a spreadsheet…")
        page.paste("name\tbar\nLee film 1\tL1\nLee film 2\tL1\n")
        until(lambda: page.shows("Answer the yellow column"))
        page.press("Yes")
        until(lambda: page.js("return !!document.querySelector('[aria-label=\"Whose samples\"]')"))
        page.js("document.querySelector('[aria-label=\"Whose samples\"]').focus()")
        page.type_keys("Lee group")
        until(lambda: page.js("return document.querySelector('[aria-label=\"Whose samples\"]').value") == "Lee group")
        until(lambda: page.js("return [...document.querySelectorAll('button')].some(b => /^Import \\d/.test(b.textContent) && !b.disabled)"))
        page.press("Import 2 samples")
        until(lambda: {s["name"]: s["md"].get("owner") for s in page.book.read(fresh=True)["samples"]} == {"Ortiz film": "Ortiz", "Lee film 1": "Lee group", "Lee film 2": "Lee group"})
        assert {h["name"]: h["owner"] for h in page.book.read()["holders"]} == {"O1": "Ortiz", "L1": "Lee group"}
        # The first import made "Lee group" ours; the switch hides what is not ours, and the choice is kept in this browser.
        until(lambda: page.js("return localStorage.getItem('smi.ours')") == "Lee group")
        until(lambda: page.shows("Ortiz film"))
        page.js("document.querySelector('.ours-switch input[type=checkbox]').click()")
        until(lambda: not page.shows("Ortiz film") and page.shows("Lee film 1"))
        assert page.js("return localStorage.getItem('smi.ours.only')") == "1"
        page.js("document.querySelector('.ours-switch input[type=checkbox]').click()")
        until(lambda: page.shows("Ortiz film"))
        # Everything chosen includes the others': it is asked, with the name.
        page.js("setTimeout(() => document.querySelector('[aria-label=\"Chosen samples\"] button').click())")
        until(page.alert)
        text = page.firefox("GetAlertText", {})["value"]
        assert "Ortiz (1)" in text and "by accident" in text
        page.firefox("DismissAlert", {})
        assert page.js("return document.body.innerText.includes('0 chosen')")
