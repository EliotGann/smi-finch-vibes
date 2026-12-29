"""Camera settings and calibrations, kept in the beamline's shared Redis and not in any package.

They live with the other operator settings (db 3, ``swaxsconfig:``), so every workstation uses the
same ones. The document before the last change is kept beside it.
"""

import json
import os
from pathlib import Path
import socket
import time

import yaml

from .camera import AppConfig
from .shared_redis import redis_client

DB = 3
KEY = "swaxsconfig:finch.cameras"
PREVIOUS = KEY + ".previous"
VERSION = 1


def old_files():
    """Where these settings were kept before; read once, to fill an empty store."""
    path = Path(os.environ.get("BEAM_IMAGE_CONFIG") or "~/smi-acquire/config/microscope.local.yaml").expanduser()
    return path, path.with_name("top_camera_calibration.json")


def from_files(microscope, calibration):
    config = AppConfig.model_validate(yaml.safe_load(microscope.read_text()))
    top = json.loads(calibration.read_text()) if calibration.is_file() else {}
    # The beam position comes from the camera overlays, so no copy of it is kept.
    return dict(microscope=config.model_dump(mode="json", exclude={"beam"}), top_calibration=top)


class Settings:
    def __init__(self, connect=redis_client, files=old_files):
        self.connect, self.files, self.client = connect, files, None

    def close(self):
        if self.client is not None:
            self.client.close()

    def _redis(self):
        if self.client is None:
            self.client = self.connect(DB)
        return self.client

    @staticmethod
    def _parse(raw):
        if raw is None:
            return None
        document = json.loads(raw)
        if document.get("version") != VERSION:
            raise ValueError("The shared camera settings were saved by another version of Finch")
        return document

    def _change(self, edit):
        """Apply edit(document or None) if nobody else saves meanwhile; redis-py retries when they do."""
        def attempt(pipe):
            raw = pipe.get(KEY)
            document = edit(self._parse(raw))
            pipe.multi()
            if document is None:
                return
            document.update(version=VERSION, saved=time.strftime("%Y-%m-%d %H:%M:%S"), host=socket.gethostname())
            if raw is not None:
                pipe.set(PREVIOUS, raw)
            pipe.set(KEY, json.dumps(document, sort_keys=True))
        self._redis().transaction(attempt, KEY)

    def document(self):
        """The shared settings. An unreachable store is an error, never a reason to use old files."""
        found = self._parse(self._redis().get(KEY))
        if found is None:
            microscope, calibration = self.files()
            if not microscope.is_file():
                raise ValueError("No camera settings in Redis yet, and no microscope file to copy them from")
            imported = from_files(microscope, calibration)
            self._change(lambda present: None if present else imported)
            found = self._parse(self._redis().get(KEY))
            print(f"Copied the camera settings from {microscope} to Redis ({KEY}). The file is no longer used.")
        return found

    def config(self):
        return AppConfig.model_validate(self.document()["microscope"])

    # The top-down calibrations, as TopCamera and Calibrator use them.
    def read(self):
        return self.document().get("top_calibration") or {}

    def save(self, stack, record):
        def edit(document):
            if document is None:
                raise ValueError("The shared camera settings disappeared. Restart Finch")
            document["top_calibration"] = {**(document.get("top_calibration") or {}), stack: record}
            return document
        self._change(edit)


class FileSettings:
    """One explicitly named file, for a test bench or a camera that is not SMI's."""

    def __init__(self, path):
        from .top_calibration import store_for

        self.path, store = path, store_for(path)
        self.read, self.save = store.read, store.save

    def config(self):
        return AppConfig.model_validate(yaml.safe_load(self.path.read_text()))

    def close(self):
        pass
