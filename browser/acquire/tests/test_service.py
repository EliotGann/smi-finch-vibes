from unittest.mock import AsyncMock, Mock

from fastapi.testclient import TestClient

from acquire.samples import SampleBook
from acquire.service import Acquisition
from beamline_server import application
from acquire.tests.memory_redis import MemoryRedis


def test_a_click_saves_where_the_stage_would_have_to_be(monkeypatch):
    poses = [dict(piezo_x=100.0, piezo_y=200.0, piezo_z=5.0, stage_x=1.0)] * 2
    monkeypatch.setattr("acquire.service.read_pose", lambda camera: poses.pop(0))
    monkeypatch.setattr("acquire.service.beamline_status", lambda store: dict(proposal="pass-1"))
    app = application("offline")
    service = Acquisition(Mock(), {"bookmarks": True})
    service.camera = Mock()
    service.camera.preview.return_value = dict(dx=10.0, dy=-20.0, units="um")
    service.bookmarks = SampleBook(MemoryRedis())
    app.state.acquisition = service
    headers = {"Authorization": "Bearer offline"}
    with TestClient(app) as client:
        pose = client.get("/api/acquire/click-position?x=5&y=4&width=20&height=20", headers=headers).json()
        assert (pose["piezo_x"], pose["piezo_y"], pose["piezo_z"], pose["stage_x"]) == (110, 180, 5, 1)
        poses += [dict(piezo_y=0.0)] * 2
        assert client.get("/api/acquire/click-position", headers=headers).status_code == 409
        poses += [dict(piezo_x=x, piezo_y=0.0, piezo_z=0.0) for x in (0.0, 50.0)]
        moving = client.get("/api/acquire/click-position", headers=headers)
        assert moving.status_code == 409 and "still moving" in moving.json()["detail"]
        url = "/api/acquire/bookmark"
        spec = dict(op="add", name="Film", new_holder="Bar", mount=True, pose=pose)
        assert client.post(url, json=spec).status_code == 403
        reply = client.post(url, json=spec, headers=headers).json()
        assert reply["catalogue"]["samples"][0]["md"]["proposal"] == "pass-1"
        assert client.post(url, json=spec, headers=headers).status_code == 409
        assert client.post(url, json=dict(op="other"), headers=headers).status_code == 400
        table = client.post("/api/acquire/sample-sheet", json={"text": "Name\tT\nA\t1"}, headers=headers).json()
        assert table["rows"] == [["A", "1"]]
        service.options["bookmarks"] = False
        assert client.post(url, json=spec, headers=headers).status_code == 405
        assert client.get("/api/acquire/bookmarks", headers=headers).json()["samples"]


def test_protected_acquire_routes_send_named_plans_and_require_review():
    app = application("offline")
    backend = Mock()
    send = backend.controls.submit_named = AsyncMock(return_value={"state": "accepted"})
    service = Acquisition(backend, {"bookmarks": True, "click_move_max_um": 10})
    service.bookmarks = SampleBook(MemoryRedis())
    camera = Mock()
    camera.preview.side_effect = lambda stack, x, y, w, h: dict(
        stack=stack, x=x, y=y, chi=0.0, dx=1.0, dy=-2.0, units="um"
    )
    camera.read_xy.return_value = [100.0, 200.0]
    service.camera = camera
    app.state.acquisition = service
    headers = {"Authorization": "Bearer offline"}
    with TestClient(app) as client:
        url = "/api/acquire/bookmark"
        goto = dict(op="goto", holder_id="h", sample_id="s", updated=4.0)
        assert client.post(url, json=goto, headers=headers).status_code == 409
        service.options["bookmark_goto_max_um"] = 5.0
        assert client.post(url, json=goto, headers=headers).status_code == 200
        send.assert_awaited_with("load_sample", ["h", "s", 4.0, 5.0], value="goto piezo XYZ")
        reply = client.get(
            "/api/acquire/click-preview?stack=piezo&x=5&y=4&width=20&height=20", headers=headers
        )
        assert reply.status_code == 200 and send.await_count == 1
        move = {"move_id": reply.json()["move_id"]}
        assert client.post("/api/acquire/click-move", json=move, headers=headers).status_code == 200
        send.assert_awaited_with(
            "move_piezo_xy", [100.0, 200.0, 1.0, -2.0], value="ΔX +1.0000, ΔY -2.0000 µm"
        )
        assert client.post("/api/acquire/click-move", json=move, headers=headers).status_code == 409
        assert send.await_count == 2


def test_sample_batch_checks_cap_and_queue_mode_before_adding():
    app = application("offline")
    backend = Mock()
    backend.read = AsyncMock(return_value={"plan_queue_mode": {"ignore_failures": True}})
    service = Acquisition(backend, {"bookmarks": True, "bookmark_goto_max_um": 5.0})
    service.bookmarks = SampleBook(MemoryRedis())
    service.add_batch = AsyncMock(return_value={"success": True})
    app.state.acquisition = service
    items = [
        dict(name="load_sample", item_type="plan", args=["h", "s", 1.0, 5.0]),
        dict(name="count", item_type="plan", args=[["pil2M"]], kwargs={"num": 1}),
    ]
    with TestClient(app) as client:

        def submit():
            return client.post(
                "/api/acquire/queue-samples",
                headers={"Authorization": "Bearer offline"},
                json={"items": items},
            )

        assert submit().status_code == 409
        backend.read.return_value = {"plan_queue_mode": {"ignore_failures": False}}
        items[0]["args"][3] = 100.0
        assert submit().status_code == 409
        service.add_batch.assert_not_awaited()
        items[0]["args"][3] = 5.0
        assert submit().status_code == 200
        service.add_batch.assert_awaited_once_with({"items": items, "pos": "back"})
