import json

import pytest
import yaml

from acquire.settings import KEY, PREVIOUS, FileSettings, Settings

MICROSCOPE = dict(
    epics=dict(camera_prefix="cam:", image_protocol="pva", image_pv="Pva1:Image", piezo_motors={"x": "px"}),
    beam=dict(center_px=[525, 333]), calibration=dict(matrix=[[-0.1, 0], [0, -0.1]], huber_matrix=[[-100, 0], [0, -100]]),
    ui=dict(motor_units="um", poll_hz=10), scripts=dict(anything=1))
TOP = dict(piezo=dict(matrix=[[0.05, 0], [0, 0.05]], made="today"))


class Redis:
    def __init__(self, other=None):
        self.data, self.other = {}, other

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value if isinstance(value, bytes) else value.encode()

    def close(self):
        pass

    def transaction(self, attempt, key):
        """As redis-py: run again when the watched key changed before the write."""
        while True:
            seen, writes, pipe = self.data.get(key), [], self
            pipe = type("Pipe", (), dict(get=lambda _, k: self.get(k), multi=lambda _: None,
                                         set=lambda _, k, v: writes.append((k, v))))()
            attempt(pipe)
            if self.other:
                other, self.other = self.other, None
                other(self)
            if self.data.get(key) == seen:
                for item in writes:
                    self.set(*item)
                return


@pytest.fixture
def files(tmp_path):
    paths = tmp_path / "microscope.local.yaml", tmp_path / "top_camera_calibration.json"
    paths[0].write_text(yaml.safe_dump(MICROSCOPE))
    paths[1].write_text(json.dumps(TOP))
    return lambda: paths


def test_first_use_copies_the_old_files_once(files):
    redis = Redis()
    settings = Settings(lambda db: redis, files)
    config = settings.config()
    assert config.calibration.huber_matrix == ((-100, 0), (0, -100)) and config.epics.piezo_motors == {"x": "px"}
    assert settings.read() == TOP
    saved = json.loads(redis.data[KEY])
    assert "beam" not in saved["microscope"] and "scripts" not in saved["microscope"]
    files()[0].write_text("changed: later")
    assert Settings(lambda db: redis, files).config() == config


def test_saving_a_calibration_keeps_the_rest_and_the_previous_version(files):
    redis = Redis()
    settings = Settings(lambda db: redis, files)
    before = settings.config()
    settings.save("huber", dict(matrix=[[50, 0], [0, 50]]))
    assert settings.config() == before and set(settings.read()) == {"piezo", "huber"}
    assert set(json.loads(redis.data[PREVIOUS])["top_calibration"]) == {"piezo"}


def test_two_workstations_saving_together_lose_nothing(files):
    redis = Redis()
    settings = Settings(lambda db: redis, files)
    settings.document()
    redis.other = lambda r: Settings(lambda db: r, files).save("piezo", dict(matrix=[[9, 0], [0, 9]]))
    settings.save("huber", dict(matrix=[[50, 0], [0, 50]]))
    assert settings.read()["piezo"]["matrix"][0][0] == 9 and "huber" in settings.read()


def test_an_unreachable_or_unknown_store_never_falls_back_to_files(files):
    def refuse(db):
        raise ConnectionError("no redis")
    with pytest.raises(ConnectionError):
        Settings(refuse, files).config()
    redis = Redis()
    redis.set(KEY, json.dumps(dict(version=99)))
    with pytest.raises(ValueError, match="another version"):
        Settings(lambda db: redis, files).config()
    assert json.loads(redis.data[KEY]) == dict(version=99)


def test_nothing_to_copy_is_explained(tmp_path):
    missing = tmp_path / "none.yaml"
    with pytest.raises(ValueError, match="No camera settings"):
        Settings(lambda db: Redis(), lambda: (missing, missing)).config()


def test_a_named_file_is_used_alone(files):
    settings = FileSettings(files()[0])
    assert settings.config().epics.camera_prefix == "cam:" and settings.read()["piezo"]["matrix"] == TOP["piezo"]["matrix"]
