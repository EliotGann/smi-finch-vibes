import threading

from fastapi.testclient import TestClient

from examples import fixture_app
import launch


def test_unlock_does_not_wait_for_a_slow_catalog(monkeypatch):
    app, ws = fixture_app(monkeypatch, "pw")
    held, release = threading.Event(), threading.Event()

    def slow():
        with ws.lock:
            held.set()
            release.wait(20)

    worker = threading.Thread(target=slow)
    worker.start()
    held.wait(5)
    replies = []
    with TestClient(app) as client:
        unlock = threading.Thread(target=lambda: replies.append(
            client.post("/api/unlock", json={}, headers={"Authorization": "Bearer pw"}).status_code))
        unlock.start()
        unlock.join(5)
        try:
            assert replies == [200]
        finally:
            release.set()
            unlock.join()
            worker.join()
        assert client.post("/api/unlock", json={}, headers={"Authorization": "Bearer no"}).status_code == 403


def test_the_key_survives_a_restart_but_not_a_loose_file(tmp_path):
    key = launch.workstation_key(tmp_path)
    path = tmp_path / "workstation-key"
    assert launch.workstation_key(tmp_path) == key and path.stat().st_mode & 0o777 == 0o600
    assert launch.workstation_key(tmp_path, new=True) != key
    path.write_text("short")
    assert len(launch.workstation_key(tmp_path)) == 32
    path.chmod(0o644)
    loose = path.read_text()
    assert launch.workstation_key(tmp_path) != loose and path.stat().st_mode & 0o777 == 0o600
