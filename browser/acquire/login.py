"""The data collection login: runs the beamline's own sync-experiment and shows its Microsoft code.

Every rule about who may use which proposal stays in that command; here are only the list to choose
from and its progress. It prints no secret, and nothing it prints is logged.
"""

import asyncio
import os
from pathlib import Path
import re
import signal
import time

import httpx

from .commissioning import Refused
from .proposals import API, BEAMLINE

MINUTES = 16  # the Microsoft code itself lasts 15
LISTED = 1000


def command(*args):
    profile = Path(os.environ.get("SMI_PROFILE_SOURCE", Path.home() / ".ipython/profile_collection"))
    if not (profile / "pixi.toml").is_file():
        raise Refused(f"The beamline profile was not found in {profile}. Set SMI_PROFILE_SOURCE and restart Finch")
    return ["pixi", "run", "--frozen", "--manifest-path", str(profile / "pixi.toml"), "-e", "terminal",
            "sync-experiment", *args]


def environment():
    """Without what belongs to Finch's own Python, and with no browser opened on this computer."""
    keep = ("PIXI_HOME", "PIXI_CACHE_DIR")
    env = {k: v for k, v in os.environ.items()
           if k in keep or not k.startswith(("PIXI_", "CONDA_", "PYTHON", "TILED_", "QSERVER_"))}
    return dict(env, PYTHONUNBUFFERED="1", BROWSER="true")


def card(record):
    """What to show of a proposal. E-mail addresses and BNL numbers in the record are left out."""
    def name(user):
        return f"{user.get('first_name') or ''} {user.get('last_name') or ''}".strip() or user.get("username") or ""

    users = record.get("users") or []
    safs = [dict(id=s.get("saf_id"), status=(s.get("status") or "unknown").lower(), here=BEAMLINE in (s.get("instruments") or []))
            for s in record.get("safs") or []]
    return dict(
        id=str(record["proposal_id"]), title=record.get("title") or "", type=record.get("type") or "",
        pi=", ".join(name(u) for u in users if u.get("is_pi")), team=[name(u) for u in users if not u.get("is_pi")],
        safs=safs, saf_ok=any(s["here"] and s["status"] == "approved" for s in safs),
        cycles=record.get("cycles") or [], locked=bool(record.get("locked")))


class Login:
    def __init__(self, transport=None):
        self.transport = transport
        self.process = self.task = None
        self.state = dict(state="none", message="")
        self.options, self.options_at = None, -float("inf")

    @property
    def busy(self):
        return self.task is not None and not self.task.done()

    async def choices(self):
        """This cycle's proposals of the beamline, and its commissioning proposals, newest change first."""
        if time.monotonic() - self.options_at > 600:
            async with httpx.AsyncClient(base_url=API, timeout=15, transport=self.transport) as client:
                async def get(path):
                    return (await client.get(path)).raise_for_status().json()

                tla = BEAMLINE.lower()
                recent, current, special = await asyncio.gather(
                    get(f"proposals/recent/{LISTED}?beamline={tla}"), get("facility/nsls2/cycles/current"),
                    get(f"proposals/commissioning?beamline={tla}"))
                cycle = current["cycle"]
                valid = set((await get(f"facility/nsls2/cycle/{cycle}/proposals"))["proposals"])
                special = set(special["commissioning_proposals"])
                titles = {p["proposal_id"]: p.get("title") or "" for p in recent["proposals"]}
                wanted = [n for n in titles if n in valid or n in special] + sorted(special - set(titles))
                slots = asyncio.Semaphore(8)

                async def one(number):
                    async with slots:
                        try:
                            return card((await get(f"proposal/{number}"))["proposal"])
                        except (httpx.HTTPError, KeyError, TypeError, ValueError):
                            return dict(id=number, title=titles.get(number, ""))  # still good enough to choose
                rows = await asyncio.gather(*map(one, wanted))
            self.options = dict(cycle=cycle, proposals=[r for r in rows if r["id"] not in special],
                                commissioning=[r for r in rows if r["id"] in special])
            self.options_at = time.monotonic()
        return self.options

    async def details(self, number):
        """One proposal in full, with its data folders at this beamline, newest first."""
        if not re.fullmatch(r"\d{6}", number):
            raise ValueError("Not a proposal number")
        async with httpx.AsyncClient(base_url=API, timeout=15, transport=self.transport) as client:
            record, folders = await asyncio.gather(client.get(f"proposal/{number}"), client.get(f"proposal/{number}/directories"))
        found = card(record.raise_for_status().json()["proposal"])
        listed = folders.json().get("directories") or [] if folders.is_success else []
        return dict(found, folders=[d["path"] for d in sorted(
            (d for d in listed if d.get("beamline") == BEAMLINE), key=lambda d: d.get("cycle") or "", reverse=True)])

    def start(self, numbers=None):
        """Log in for these proposals, the first one active, or log out without any."""
        if self.busy:
            raise Refused("A login is already under way")
        words = command(*(["--proposals", *numbers] if numbers else ["--unsync"]))
        self.state = dict(state="starting", message="Starting…", proposals=numbers or [])
        self.task = asyncio.create_task(self.run(words, bool(numbers)))

    async def run(self, words, login):
        lines = []
        try:
            self.process = await asyncio.create_subprocess_exec(
                *words, env=environment(), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, start_new_session=True)
            async with asyncio.timeout(MINUTES * 60):
                async for raw in self.process.stdout:
                    line = raw.decode(errors="replace").strip()
                    if not line:
                        continue
                    previous = lines[-1] if lines else ""
                    lines = [*lines[-40:], line]
                    if "visit this URL" in previous and line.startswith("https://"):
                        self.state.update(url=line)
                    elif "enter the code" in previous and re.fullmatch(r"[A-Za-z0-9-]{4,20}", line):
                        self.state.update(state="waiting", code=line, message="Waiting for the Microsoft sign-in")
                    elif self.state["state"] == "waiting" and line.startswith("Waiting") is False:
                        self.state.update(state="saving", message="Signed in. Saving…")
                code = await self.process.wait()
            if self.state["state"] == "cancelled":
                return
            done = next((x for x in reversed(lines) if x.startswith("Activated " if login else "Deactivated ")), None)
            if code or not done:
                error = re.sub(r"^[\w.]*(Error|Exception): ", "", lines[-1]) if lines else "it printed nothing"
                self.finish("failed", f"Not {'logged in' if login else 'logged out'}: {error}")
            else:
                self.finish("done", done.rstrip("."))
        except TimeoutError:
            self.stop()
            self.finish("failed", "The code ran out before anyone signed in. The previous login is unchanged")
        except asyncio.CancelledError:
            self.stop()
            raise
        except OSError as exc:
            self.finish("failed", f"sync-experiment could not be started: {exc}")

    def finish(self, state, message):
        self.state = dict(state=state, message=message[:600], proposals=self.state.get("proposals", []))

    def stop(self):
        if self.process and self.process.returncode is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def cancel(self):
        """Only before the sign-in: after it, the old login may already be gone."""
        if self.state["state"] not in ("starting", "waiting"):
            raise Refused("It is too late to cancel. Wait for the result")
        self.finish("cancelled", "Cancelled. The previous login is unchanged")
        self.stop()

    def close(self):
        if self.busy:
            self.stop()
            self.task.cancel()
