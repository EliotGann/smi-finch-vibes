"""The beamline's Redis. The host name is public; only accounts that can read the secret get in."""

from pathlib import Path


def redis_client(db):
    from redis import Redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    return Redis(
        host="xf12id2-smi-redis1.nsls2.bnl.gov",
        port=6380,
        db=db,
        ssl=True,
        password=Path("/etc/bluesky/redis.secret").read_text().strip(),
        socket_timeout=2,
        socket_connect_timeout=2,
        max_connections=3,
        retry=Retry(NoBackoff(), 0),
    )
