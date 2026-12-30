import asyncio
from unittest.mock import AsyncMock

import pytest

from acquire.commissioning import Refused
from acquire.describe import describe
from acquire.queue_controls import QueueControls


def queue(revision="q1", waiting=("a", "b", "c", "d")):
    replies = {"status": dict(plan_queue_uid=revision), "queue/get": dict(items=[dict(item_uid=u) for u in waiting])}
    post = AsyncMock(return_value={"success": True})
    return QueueControls(AsyncMock(side_effect=replies.__getitem__), post, type("C", (), dict(lock=asyncio.Lock(), pending=False))()), post


def edit(controls, *args, **kwargs):
    return asyncio.run(controls.edit(*args, **kwargs))


def test_a_move_keeps_the_order_inside_the_group_and_names_the_place():
    controls, post = queue()
    assert edit(controls, "move", ["c", "d"], "q1", before="a") == "Moved."
    post.assert_awaited_once_with("queue/item/move/batch", {"uids": ["c", "d"], "reorder": True, "before_uid": "a"})
    post.reset_mock()
    edit(controls, "move", ["a"], "q1", after="d")
    assert post.await_args.args[1]["after_uid"] == "d"
    edit(controls, "remove", ["a", "b"], "q1")
    post.assert_awaited_with("queue/item/remove/batch", {"uids": ["a", "b"]})


@pytest.mark.parametrize("args, kwargs, revision", [
    (("move", ["a"], "q0"), dict(before="b"), "q1"),  # the queue changed since it was shown
    (("move", ["x"], "q1"), dict(before="b"), "q1"),  # a step that no longer waits
    (("move", ["a"], "q1"), dict(before="x"), "q1"),
    (("move", ["a"], "q1"), dict(before="a"), "q1"),
    (("move", ["a"], "q1"), {}, "q1"),
    (("move", ["a"], "q1"), dict(before="b", after="c"), "q1"),
    (("remove", ["a"], "q1"), dict(before="b"), "q1"),
    (("remove", [], "q1"), {}, "q1"),
    (("remove", ["a", "a"], "q1"), {}, "q1"),
    (("shred", ["a"], "q1"), {}, "q1"),
    (("move", ["a"], None), dict(before="b"), "q1"),
])
def test_edits_that_do_not_match_the_queue_send_nothing(args, kwargs, revision):
    controls, post = queue(revision)
    with pytest.raises(Refused):
        edit(controls, *args, **kwargs)
    post.assert_not_awaited()


def test_a_go_to_step_is_told_from_other_moves():
    load = describe(dict(name="load_sample", args=["h", "s1", 1.0, 1e6]))
    assert load["goes"] and load["sample_id"] == "s1" and not load["data"]
    assert describe(dict(name="mv", args=["sample_piezo_x", 10, "sample_piezo_y", 5]))["goes"]
    assert not describe(dict(name="mv", args=["energy", 12000]))["goes"] and not describe(dict(name="mvr", args=["sample_piezo_x", 10]))["goes"]
    assert not describe(dict(name="shopen"))["goes"] and not describe(dict(name="count", args=[["pil2M"]], kwargs={}))["goes"]
