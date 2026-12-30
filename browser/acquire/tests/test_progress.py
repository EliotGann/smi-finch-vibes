import asyncio
from unittest.mock import AsyncMock

from acquire.progress import Progress
from acquire.workstation import QueueMonitor

HEAD = "Transient Scan ID: 7     Time: 2026-12-30 12:00:00\n"


def row(n):
    return f"|{n:>10} | 12:00:{n:02} | 1.0 |\n"


def test_the_count_is_the_last_table_row_of_the_scan_that_began_after_the_item():
    p = Progress()
    p.item("old")
    p.feed("Transient Scan ID: 6\n" + row(1) + row(2), "1")  # what was there before: only the last line
    assert p.count is None and p.state()["line"].startswith("|") and p.state()["uid"] == "old"
    p.item("new")
    p.feed(row(3), "2")  # rows of an earlier scan, no header seen since the item began
    assert p.count is None
    p.feed(HEAD + row(1) + row(2), "3")
    assert (p.state()["scan"], p.state()["count"]) == (7, 2)
    p.feed(row(3)[:12], "4")  # half a line
    assert p.count == 2
    p.feed(row(3)[12:], "5")
    assert p.count == 3 and p.cursor == "5"
    p.item("next")
    assert p.state() == dict(uid="next", scan=None, count=None, line=p.line)


def test_other_text_gives_no_number():
    p = Progress()
    p.feed("", "1")
    p.item("a")
    p.feed("Moving sample_piezo_x\nMotor moves: 50%|#####     | 5/10\n| seq_num | time |\n", "2")
    assert p.count is None and p.line == "| seq_num | time |"


def test_the_monitor_follows_the_console_and_gives_up_for_a_while_when_it_cannot_read_it():
    async def scenario():
        replies = iter([dict(last_msg_uid="1", console_output_msgs=[dict(msg="old\n")]),
                        dict(last_msg_uid="2", console_output_msgs=[dict(msg=HEAD + row(1))])])
        calls = []

        async def get(path, body=None):
            calls.append((path, body))
            return next(replies)
        monitor = QueueMonitor(get)
        await monitor.follow_console("u")
        await monitor.follow_console("u")
        assert calls[1] == ("console_output_update", {"last_msg_uid": "1"}) and monitor.state["progress"]["count"] == 1
        monitor.get = AsyncMock(side_effect=OSError)
        await monitor.follow_console("u")
        assert monitor.state["progress"] is None and monitor.progress.cursor == "ALL"
        await monitor.follow_console("u")
        assert monitor.get.await_count == 1  # not asked again at once
    asyncio.run(scenario())
