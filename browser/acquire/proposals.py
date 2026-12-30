"""Whether a proposal could be made active: the same questions the profile's proposal_swap asks.

The public facility API answers them without a login. Nothing here switches anything.
"""

import asyncio
import re
import time

import httpx

API = "https://api.nsls2.bnl.gov/v1/"
BEAMLINE = "SMI"
KEEP = 300  # seconds


class ProposalAccess:
    def __init__(self, login, transport=None):
        self.login = login  # returns the username that new runs carry, and the proposals named at login
        self.transport = transport
        self.found = {}

    async def fetch(self, client, path):
        """The answer, or None for a proposal that does not exist. The API fails now and then, so ask again."""
        for left in (2, 1, 0):
            try:
                reply = await client.get(path)
                if reply.status_code == 404:
                    return None
                return reply.raise_for_status().json()
            except (httpx.HTTPError, ValueError):
                if not left:
                    raise
                await asyncio.sleep(0.5)

    async def check(self, sessions, fresh=False):
        """For each data session such as pass-123456: ok, and otherwise the reason in words.

        ``exists`` is False only when the API says so; it is None when nobody could be asked.
        """
        user, named = await asyncio.to_thread(self.login)
        who = user, tuple(named) if named is not None else None
        now, wanted = time.monotonic(), dict.fromkeys(sessions)
        self.found = {k: v for k, v in self.found.items() if now - v[0] < KEEP}
        missing = [s for s in wanted if fresh or (who, s) not in self.found]
        if missing:
            try:
                async with httpx.AsyncClient(base_url=API, timeout=8, transport=self.transport) as client:
                    slots = asyncio.Semaphore(5)

                    async def one(session):
                        async with slots:
                            return await self.fetch(client, "proposal/" + session.removeprefix("pass-"))

                    access, cycle, special, *records = await asyncio.gather(
                        self.fetch(client, f"data-session/{user}") if re.fullmatch(r"[\w.-]{1,64}", user or "") else self.nobody(),
                        self.fetch(client, "facility/nsls2/cycles/current"),
                        self.fetch(client, f"proposals/commissioning?beamline={BEAMLINE.lower()}"),
                        *map(one, missing))
                for session, record in zip(missing, records):
                    self.found[who, session] = (now, judge(
                        session, record and record["proposal"], user, named, access, cycle["cycle"], special["commissioning_proposals"]))
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                answer = dict(ok=False, exists=None, title="", reason="could not be checked, because the facility API did not answer")
                return {s: self.found[who, s][1] if s not in missing else answer for s in wanted}
        return {s: self.found[who, s][1] for s in wanted}

    async def nobody(self):
        return None


def judge(session, record, user, named, access, cycle, special):
    number = session.removeprefix("pass-")
    if not record or "error_message" in record:
        return dict(ok=False, exists=False, title="", reason="does not exist")
    reason, elsewhere = "", True  # elsewhere: no login could use it here now
    if BEAMLINE not in (record.get("instruments") or []):
        reason = f"is not for {BEAMLINE}, but for {', '.join(record.get('instruments') or []) or 'no beamline'}"
    elif number not in special and cycle not in (record.get("cycles") or []):
        reason = f"is not valid in the present cycle, {cycle}"
    else:
        elsewhere = False
    if reason:
        pass
    elif not user:
        reason = "cannot be used, because nobody is logged in at the beamline"
    elif access is None or not (
            "nsls2" in access["facility_all_access"] or BEAMLINE.lower() in access["beamline_all_access"]
            or session in access["data_sessions"]):
        reason = f"is not open to the present login, {user}"
    elif named is not None and session not in named:  # nslsii 0.14 and later
        reason = "is open to this login but was not named in it. Log in again with every proposal you need"
        if number in special:
            reason = "is a commissioning proposal, which needs a login of its own"
    return dict(ok=not reason, exists=True, title=record.get("title") or "", reason=reason, elsewhere=elsewhere)
