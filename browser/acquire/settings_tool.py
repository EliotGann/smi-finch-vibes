"""Put beamline addresses in Redis, or back up everything Finch keeps there.

    pixi run settings import FILE    # FILE: {"addresses": {...}}, kept outside the repository
    pixi run settings export FILE    # addresses, camera settings and calibrations
"""

import argparse
import json
import os
from pathlib import Path

from . import addresses, settings
from .shared_redis import redis_client


def put(client, key, text):
    old = client.get(key)
    if old is not None:
        client.set(key + ".previous", old)
    client.set(key, text)


def load(client, path):
    document = json.loads(path.read_text())
    if "addresses" not in document and "cameras" not in document:
        raise ValueError("The file has neither addresses nor cameras")
    done = []
    if "addresses" in document:
        put(client, addresses.KEY, json.dumps(addresses.check(document["addresses"]), sort_keys=True))
        done.append("addresses")
    if document.get("cameras"):
        settings.Settings._parse(json.dumps(document["cameras"]))
        put(client, settings.KEY, json.dumps(document["cameras"], sort_keys=True))
        done.append("camera settings")
    return done


def save(client, path):
    found = {name: json.loads(raw) for name, key in (("addresses", addresses.KEY), ("cameras", settings.KEY))
             if (raw := client.get(key)) is not None}
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump(found, file, indent=2)
    return list(found)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["import", "export"])
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    client = redis_client(addresses.DB)
    try:
        done = (load if args.action == "import" else save)(client, args.file)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    finally:
        client.close()
    print(f"{args.action.capitalize()}ed: {', '.join(done) or 'nothing found'}. Restart Finch to use changed addresses.")


if __name__ == "__main__":
    main()
