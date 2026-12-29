"""Recognise a browser on this computer that runs as the same account as this server."""

import os
from pathlib import Path

LOOPBACK = "0100007F"
ESTABLISHED = "01"


def connection_owner(client_port, server_port, table=Path("/proc/net/tcp")):
    """The account that owns the browser's end of a loopback connection, or None."""
    wanted = f"{LOOPBACK}:{client_port:04X}", f"{LOOPBACK}:{server_port:04X}", ESTABLISHED
    try:
        for line in table.read_text().splitlines()[1:]:
            fields = line.split()
            if tuple(fields[1:4]) == wanted:
                return int(fields[7])
    except (OSError, ValueError, IndexError):
        pass
    return None


def same_account(request):
    """True only for this account's own page, not for another site open in the same browser.

    Another site can send requests here but cannot add the header without permission, which this
    server never gives, nor use this address as its Host.
    """
    client, server = request.client, request.scope.get("server")
    if client is None or client.host != "127.0.0.1" or not server:
        return False
    if request.headers.get("host") not in (f"127.0.0.1:{server[1]}", f"localhost:{server[1]}"):
        return False
    return request.headers.get("x-finch") == "open" and connection_owner(client.port, server[1]) == os.getuid()
