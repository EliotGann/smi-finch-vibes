import pytest

from acquire import addresses


@pytest.fixture(autouse=True)
def book(monkeypatch):
    """Made-up addresses; no test reads Redis."""
    table = {name: f"sim:{name}" for name in addresses.NAMES}
    table.update(foil="sim:foil:%s", on_axis_route="side:Pva1:NDArrayPort", top_camera="above:")
    monkeypatch.setattr(addresses.BOOK, "table", addresses.check(table))
    return table
