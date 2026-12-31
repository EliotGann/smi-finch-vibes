"""EPICS addresses by name. They are kept in Redis with the camera settings, never in this repository."""

import json
import time

from .shared_redis import redis_client

DB = 3
KEY = "swaxsconfig:finch.addresses"
STATUS = ("ring_current", "ring_mode", "front_end", "photon", "fast", "beam_monitor", "pressure",
          "waxs_arc", "saxs_detector", "waxs_detector", "bragg")
LINKAM = ("temperature", "setpoint", "rate", "heating")
OTHERS = ("foil", "huber_phi", "on_axis_route", "top_camera")
LAKESHORE = ("temperature", "setpoint", "range")  # in C, in K, 0 is off
SETUP = ("xbpm2_sum", "xbpm3_sum", "feedback_pitch", "feedback_roll",
         "saxs_z", "saxs_moving")  # the feedback ones are the disable signals: 0 is on; the 2M in Z, in mm, and its done-moving flag: 0 is moving
NOTES = ("note_condition", "note_condition_info", "note_recent", "note_pending", "note_beat")  # the notes IOC: text, text, JSON text, count, its clock
# The sample exchanger: state, step in words, progress of the whole command, slot on the stage (0 is empty), what the gripper holds,
# each of the 8 places, safe to measure, ready to exchange, why not, exchanger has control, result of the last command, SmarActs homed,
# and when the sensors of the places were last read (seconds since 1970, 0 when never).
EXCHANGER = ("exchanger_state", "exchanger_step", "exchanger_progress", "exchanger_slot", "exchanger_gripper",
             *(f"exchanger_slot_{n}" for n in range(1, 9)), "exchanger_safe", "exchanger_ready", "exchanger_why_not",
             "exchanger_control", "exchanger_result", "exchanger_homed", "exchanger_looked")
PICTURES = ("saxs_picture", "waxs_picture")  # pva://… for an NTNDArray, else a waveform
OPTIONAL = (*PICTURES, *(f"lakeshore_{name}" for name in LAKESHORE), *SETUP, *EXCHANGER, *NOTES)  # a table without them stays valid
NAMES = (*STATUS, *(f"linkam_{name}" for name in LINKAM), *OTHERS)


def check(addresses):
    """A complete table of plain names, or an explanation."""
    if not isinstance(addresses, dict):
        raise ValueError('Expected {"addresses": {name: address}}')
    missing, unknown = sorted(set(NAMES) - set(addresses)), sorted(set(addresses) - set(NAMES) - set(OPTIONAL))
    if missing or unknown:
        raise ValueError(f"Missing: {', '.join(missing) or 'none'}. Unknown: {', '.join(unknown) or 'none'}")
    for name, value in addresses.items():
        if not isinstance(value, str) or not value or value != "".join(value.split()):
            raise ValueError(f"{name} is not an address")
    if addresses["foil"].count("%s") != 1:
        raise ValueError("foil needs one %s where the bank and foil number go")
    return addresses


class Book:
    def __init__(self, connect=redis_client):
        self.connect, self.table, self.tried = connect, None, None

    def load(self):
        """Read once; while there is nothing to read, look again every ten seconds."""
        if self.table is None and (self.tried is None or time.monotonic() - self.tried > 10):
            self.tried = time.monotonic()
            try:
                client = self.connect(DB)
                try:
                    raw = client.get(KEY)
                finally:
                    client.close()
                self.table = check(json.loads(raw)) if raw else None
            except Exception:
                self.table = None  # every reading then shows as unknown
        return self.table or {}

    def get(self, name):
        return self.load().get(name)

    @property
    def missing(self):
        return not self.load()


BOOK = Book()
