"""Photon shutter, chamber, Linkam and project name, through the worker's reviewed plans and functions."""

import asyncio
import math
import time

from .commissioning import Refused, Rejected

STOP_QUEUE = {"item_type": "instruction", "name": "queue_stop"}


class UserControls:
    def __init__(self, backend, get, post):
        self.backend, self.get, self.post = backend, get, post
        self.message = ""
        self.closing = None  # waits for the present step before it closes the shutter

    @property
    def state(self):
        return dict(message=self.message, closing=bool(self.closing and not self.closing.done()))

    def cancel(self):
        if self.closing:
            self.closing.cancel()

    async def call(self, name, /, *, background=True, timeout=40, **kwargs):
        """Run a worker function and wait for what it returns. Never repeats the request."""
        item = dict(item_type="function", name=name, kwargs=kwargs)
        reply = await self.post("function/execute", {"item": item, "run_in_background": background})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await asyncio.sleep(0.3)
            task = await self.get("task/result", {"task_uid": reply["task_uid"]})
            if task.get("status") == "completed":
                result = task.get("result") or {}
                if not result.get("success"):
                    raise Refused(str(result.get("msg") or f"{name} failed")[:500])
                return result.get("return_value")
        raise Refused(f"{name} has not finished after {timeout} s. Check the status before trying again")

    async def report(self, work):
        """Keep the outcome for every window, not only for the one that asked."""
        try:
            self.message = await work
        except (Refused, Rejected) as exc:
            self.message = str(exc)
            raise
        except Exception:
            self.message = "No clear answer from the queue. Check the status before trying again"
            raise
        return {"message": self.message}

    async def shutter(self, body):
        if body.get("action") == "open":
            return await self.report(self._open())
        if body.get("action") == "close":
            return await self.report(self._close(body.get("when"), body.get("expected")))
        raise Refused("Unknown shutter action")

    async def direct_beam(self, body):
        """Staff: the fast shutter held open by hand. The worker closes it after 30 minutes, whatever happens to this window."""
        action = body.get("action")
        if action == "open":
            if body.get("confirmed") is not True:
                raise Refused("Confirm first that the YAG is in, or that the beamline is safe for the direct beam")
            return dict(message=await self._simple("direct_beam_open", "The fast shutter is open", confirmed=True, by="finch"))
        if action == "renew":
            return dict(message=await self._simple("direct_beam_renew", "30 more minutes"))
        if action == "clear":  # after somebody looked at the shutter, when its readback is dead
            return dict(message=await self._simple("direct_beam_clear", "The direct beam mode has ended", seen_closed=True))
        if action == "close":
            return dict(message=await self._simple("direct_beam_close", "The fast shutter is closed"))
        raise Refused("Unknown direct beam action")

    async def _open(self):
        if self.closing and not self.closing.done():
            raise Refused("The shutter is about to close after this step")
        await self.call("shutter_open_now")
        return "Shutter open"

    async def _close(self, when, expected):
        status = await self.get("status")
        running = status.get("running_item_uid") and status.get("re_state") != "paused"
        if not running or when is None:
            await self.call("shutter_close_now")
            return "Shutter closed"
        if when == "after":
            await self.backend.queue_controls.run("pause-deferred", expected)
            self.cancel()
            self.closing = asyncio.create_task(self._close_when_paused(expected))
            return "The shutter closes after this step, and the scan then stays paused"
        if when != "now":
            raise Refused("Choose when to close the shutter")
        problem = None
        try:
            await self.backend.queue_controls.run("stop-plan", expected)
        except Exception as exc:  # whatever happened to the scan, still close the shutter
            problem = str(exc) or type(exc).__name__
        await self.call("shutter_close_now")
        return f"Shutter closed, but the scan was not stopped: {problem}" if problem else "Scan stopped and shutter closed"

    async def _close_when_paused(self, uid):
        try:
            while True:
                try:
                    status = await self.get("status")
                except Exception:
                    status = None  # keep waiting through a lost connection
                if status and (status.get("running_item_uid") != uid or status.get("re_state") == "paused"):
                    break
                await asyncio.sleep(0.5)
            await self.call("shutter_close_now")
            paused = status.get("running_item_uid") == uid
            self.message = "Shutter closed. " + ("The scan is paused" if paused else "The scan had finished")
        except Exception as exc:
            self.message = f"THE SHUTTER MAY STILL BE OPEN: {exc}"

    async def chamber(self, body):
        action = body.get("action")
        if action in ("cancel", "clear"):
            name, done = {"cancel": ("chamber_cancel_pump", "Pump cancelled: the turbo is stopping"),
                          "clear": ("chamber_clear", "Experiments are allowed again")}[action]
            return await self.report(self._simple(name, done))
        if action == "start_waxs":
            return await self.backend.controls.submit_named("startWAXS", [], value="Restart the WAXS detector")
        if action not in ("pump", "vent"):
            raise Refused("Unknown chamber action")
        plan = f"start_{action}"
        if body.get("queue"):
            return await self.report(self._queue([{"item_type": "plan", "name": plan}, STOP_QUEUE],
                                                 f"{action.capitalize()} added. The queue pauses after it"))
        return await self.backend.controls.submit_named(plan, [], value=action)

    async def _simple(self, name, done, **kwargs):
        await self.call(name, **kwargs)
        return done

    async def _queue(self, items, done):
        caps = await self.backend.controls.discover()
        if any(i["item_type"] == "plan" and i["name"] not in caps["plans"] for i in items):
            raise Refused("The worker does not offer this plan yet. Ask staff to reload the profile")
        await self.post("queue/item/add/batch", {"items": items, "pos": "back"})
        return done

    async def linkam(self, body):
        if body.get("off"):
            return await self.backend.controls.submit_named("linkam_off", [], value="off")
        target = [body.get("temperature"), body.get("rate")]
        if not all(type(v) in (int, float) and math.isfinite(v) for v in target) or target[1] <= 0:
            raise Refused("Enter a temperature and a rate above zero")
        if not -196 <= target[0] <= 600 or target[1] > 150:
            raise Refused("Heating stages go from -196 to 600 °C at most, by up to 150 °C a minute")
        if body.get("queue"):
            return await self.report(self._queue([{"item_type": "plan", "name": "linkam_set", "args": target}],
                                                 f"Linkam to {target[0]:g} °C added to the queue"))
        return await self.backend.controls.submit_named("linkam_set", target, value=f"{target[0]:g} °C")

    async def lakeshore(self, body):
        if body.get("off"):
            return await self.backend.controls.submit_named("lakeshore_off", [], value="off")
        target = body.get("temperature")
        if type(target) not in (int, float) or not -196 <= target <= 600:
            raise Refused("Enter a temperature from -196 to 600 °C")
        if body.get("queue"):
            return await self.report(self._queue([{"item_type": "plan", "name": "lakeshore_set", "args": [target]}],
                                                 f"Lakeshore to {target:g} °C added to the queue"))
        return await self.backend.controls.submit_named("lakeshore_set", [target], value=f"{target:g} °C")

    async def go(self, body):
        """Let the plan that waits for somebody go on."""
        return await self.report(self._simple("go_now", "Going on"))

    async def proposal(self, body):
        """The profile's proposal_swap: checks the present user's access, then new runs go there."""
        number = body.get("number")
        if not isinstance(number, str) or not number.strip().removeprefix("pass-").isdecimal():
            raise Refused("Enter a proposal number, such as 123456")
        number = number.strip().removeprefix("pass-")
        return await self.report(self._simple(
            "proposal_swap", f"New runs go to proposal pass-{number}", background=False, timeout=90, proposal_id=number))

    async def project(self, body):
        name = body.get("name")
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 100 or not name.isprintable():
            raise Refused("Enter a project name of up to 100 characters")
        name = name.strip()
        return await self.report(self._simple("project_set", f"New scans go to project {name}",
                                              background=False, project_name=name))
