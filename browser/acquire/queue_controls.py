"""Operator actions against an existing queue. Never retry a manager write."""

import asyncio
import time

from .commissioning import Refused, Rejected, idle_blocker
from .describe import describe


REQUESTS = {
    "start": ("queue/start", {}),
    "stop-after": ("queue/stop", {}),
    "cancel-stop": ("queue/stop/cancel", {}),
    "pause-deferred": ("re/pause", {"option": "deferred"}),
    "pause-immediate": ("re/pause", {"option": "immediate"}),
    "resume": ("re/resume", {}),
}


ENDINGS = {"stop-plan": "re/stop", "abort-plan": "re/abort"}
GOES = {"load_sample": 4, "align_sample": 6}  # plans that go to a sample, args[1]; and where its proposal is in their arguments
ANY = "any"  # whatever runs now: the scan often changes between reading the screen and pressing Stop


def available(status):
    if status.get("worker_environment_exists") is not True or (status.get("lock") or {}).get(
        "environment"
    ):
        return []
    if idle_blocker(status) is None:
        actions = ["start"] if status.get("items_in_queue", 0) > 0 else []
        if status.get("queue_autostart_enabled") is False:
            actions.append("reload")
        return actions
    if not status.get("running_item_uid"):
        return []
    if status.get("manager_state") == "paused" and status.get("re_state") == "paused":
        return ["resume", *ENDINGS]
    if status.get("manager_state") != "executing_queue":
        return []
    actions = ["cancel-stop" if status.get("queue_stop_pending") else "stop-after"]
    if status.get("re_state") == "running":
        actions.extend(["pause-immediate", *ENDINGS])
        if not status.get("pause_pending"):
            actions.append("pause-deferred")
    return actions


class QueueControls:
    def __init__(self, get, post, commissioning):
        self.get, self.post, self.commissioning = get, post, commissioning
        self.message = ""
        self.refresh = None  # async: steps as the samples are now; the worker refuses one that was edited since
        self.mend = None  # async: after an edit, the shutter steps that an exchange needs; returns what it added

    async def _wait(self, opened):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            s = await self.get("status")
            if s.get("manager_state") == "idle" and s.get("worker_environment_exists") is opened:
                if not opened or idle_blocker(s) is None:
                    return s
            if s.get("worker_environment_state") == "failed":
                raise Refused("Worker failed during reload; inspect the console")
            await asyncio.sleep(0.5)
        raise Refused("Timed out waiting for the worker; inspect status and console")

    async def _end(self, action, uid):
        """Pause if needed, then stop or abort the plan the operator was looking at."""
        deadline = time.monotonic() + 60
        status = await self.get("status")
        if status.get("re_state") != "paused":
            await self.post(*REQUESTS["pause-immediate"])
            self.message = "Waiting for the scan to pause"
        while True:
            status = await self.get("status")
            if uid != ANY and status.get("running_item_uid") != uid:
                raise Refused("The scan finished before it could be stopped")
            if status.get("manager_state") == "idle":
                raise Refused("Everything had finished before it could be stopped")
            if status.get("manager_state") == "paused" and status.get("re_state") == "paused":
                break
            if time.monotonic() > deadline:
                raise Refused("The scan did not pause within 60 s. Check the console or ask staff")
            await asyncio.sleep(0.5)
        # The queue server takes a stopped step as done. Without its move, change of energy or alignment the next scan would
        # measure at the wrong place under the right name, so only scans are stopped: anything else goes back to the front.
        try:
            cut = (await self.get("queue/get")).get("running_item") if action == "stop-plan" else None
        except Exception:
            cut = None  # stopping comes first; the next start looks again
        if cut and not describe(cut)["data"]:
            await self.post(ENDINGS["abort-plan"], {})
            self.message = f"Stopped during: {describe(cut)['what']}. This step is back at the front, so Start does it again before the scan"
            return
        await self.post(ENDINGS[action], {})
        self.message = (
            "Scan stopped. Data so far are kept and the queue is stopped"
            if action == "stop-plan"
            else "Scan aborted. It is back at the front of the queue, which is stopped"
        )

    async def edit(self, action, uids, expected, before=None, after=None):
        """Move or remove steps that wait. Nothing happens if the queue is no longer the one that was on the screen."""
        if action not in ("move", "remove") or not uids or len(set(uids)) != len(uids) or (action == "move") != bool(before or after) or (before and after):
            raise Refused("Unknown queue edit")
        lock = self.commissioning.lock
        if lock.locked():
            raise Refused("Another workstation operation is in progress")
        async with lock:
            status = await self.get("status")
            if not expected or expected != status.get("plan_queue_uid"):
                raise Refused("The queue changed. Look at it again")
            waiting = [i["item_uid"] for i in (await self.get("queue/get"))["items"]]
            if not set(uids) <= set(waiting) or (before or after) not in (*waiting, None) or (before or after) in uids:
                raise Refused("The queue changed. Look at it again")
            try:
                if action == "move":
                    await self.post("queue/item/move/batch", {"uids": uids, "reorder": True, **({"before_uid": before} if before else {"after_uid": after})})
                else:
                    await self.post("queue/item/remove/batch", {"uids": uids})
            except Rejected as exc:
                raise Refused(str(exc)) from exc
            done = "Moved." if action == "move" else "Removed."
        fixes = await self.mend() if self.mend else []
        return done + (f" Finch put back {len(fixes)} shutter {'step' if len(fixes) == 1 else 'steps'}: {', '.join(sorted({f['why'] for f in fixes}))}." if fixes else "")

    async def _go_first(self):
        """The steps to put in front so that the first scan is measured at its own sample: the stage may have been moved since."""
        waiting = (await self.get("queue/get")).get("items") or []
        first = next((i for i in waiting if i.get("name") in GOES or i.get("name") in ("align_samples", "exchange_holder") or describe(i)["data"]), None)
        steps = []
        if first is None or not describe(first)["data"]:
            return steps
        past = (await self.get("history/get")).get("items") or []
        last = past[-1] if past else {}
        if (last.get("result") or {}).get("exit_status") == "stopped" and last.get("name") not in GOES and not describe(last)["data"] \
                and not (last.get("meta") or {}).get("smi_acquire_command"):
            steps.append({k: last[k] for k in ("item_type", "name", "args", "kwargs") if k in last})  # stopped from elsewhere
        sample = describe(first)["sample_id"]
        went = next((i for i in reversed(past) if i.get("name") in GOES and len(i.get("args") or []) >= 4 and i["args"][1] == sample), None) if sample else None
        if went:
            proposal = went["args"][GOES[went["name"]]:][:1]
            steps.append(dict(item_type="plan", name="load_sample", args=[*went["args"][:4], *(p for p in proposal if p)]))
        return steps

    async def run(self, action, expected, shutter=None):
        """`shutter`, for a start: "open" opens the photon shutter before the queue, "both" also closes it after."""
        if shutter not in (None, "open", "both") or (shutter and action != "start"):
            raise Refused("Unknown shutter choice")
        lock = self.commissioning.lock
        if lock.locked():
            raise Refused("Another workstation operation is in progress")
        async with lock:
            status = await self.get("status")
            if action not in available(status):
                raise Refused("Manager state has changed or does not permit this action")
            if action in ("start", "reload") and self.commissioning.pending:
                raise Refused("Resolve the outstanding immediate command first")
            key = "plan_queue_uid" if action in ("start", "reload") else "running_item_uid"
            if not (expected == ANY and action not in ("start", "reload", "abort-plan")) and (not expected or expected != status.get(key)):
                raise Refused("The queue or running item changed; review it again")
            self.message = f"{action}: requested"
            try:
                if action == "reload":
                    active = self.commissioning.chamber_active
                    if active is not None and await active():
                        raise Refused("The chamber is pumping or venting. Reloading would end that sequence")
                    before = set((self.commissioning.caps or {}).get("plans", []))
                    await self.post("environment/close", {})
                    self.message = "Reload: waiting for worker to close"
                    closed = await self._wait(False)
                    if closed.get("queue_autostart_enabled") is not False or (
                        closed.get("lock") or {}
                    ).get("environment"):
                        raise Refused(
                            "Worker closed; autostart or lock changed. Review before opening."
                        )
                    # Read the permissions file while no worker is open; the new one starts with them.
                    problem = ""
                    try:
                        await self.post("permissions/reload", {})
                    except (Rejected, OSError, ValueError) as exc:
                        problem = f" Permissions were NOT reloaded ({exc}), so new plans may be missing."
                    await self.post("environment/open", {})
                    self.message = "Reload: waiting for worker startup"
                    await self._wait(True)
                    self.commissioning.caps = None
                    after = set((await self.commissioning.discover())["plans"])
                    new = ", ".join(sorted(after - before)) if before else ""
                    self.message = f"Profile reloaded: {len(after)} plans allowed." + (
                        f" New: {new}." if new else "") + problem
                elif action in ENDINGS:
                    await self._end(action, expected)
                else:
                    added = []
                    steps = [(dict(item_type="plan", name=name), pos) for name, pos in
                             (("shopen", "front"), ("shclose", "back"))[: {None: 0, "open": 1, "both": 2}[shutter]]]
                    if action == "start":
                        first = await self._go_first()
                        if first and self.refresh is not None:
                            first = await self.refresh(first)
                        steps = [(item, "front") for item in reversed(first)] + steps
                    try:
                        for item, pos in steps:
                            reply = await self.post("queue/item/add", {"item": item, "pos": pos})
                            added.append(((reply or {}).get("item") or {}).get("item_uid"))
                        await self.post(*REQUESTS[action])
                    except Rejected:
                        uids = [u for u in added if u]
                        if uids:  # it did not start, so the shutter steps must not stay for the next time
                            await self.post("queue/item/remove/batch", {"uids": uids, "ignore_missing": True})
                        raise
                    self.message = {"start": "Started", "resume": "Continues", "stop-after": "Stops after this scan", "cancel-stop": "Carries on",
                                    "pause-deferred": "Pauses after this image", "pause-immediate": "Pauses now"}.get(action, action)
            except (Refused, Rejected) as exc:
                self.message = f"{action}: {exc}"
                raise
            except Exception:
                self.message = f"{action}: outcome unknown; check status before another action"
                raise
            return self.message
