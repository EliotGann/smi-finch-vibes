"""Launch the native Finch workstation on loopback using its locked environment."""

import argparse
import json
import math
import os
import re
from pathlib import Path
import secrets
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent
NO_LIMIT_UM = 1e6  # the worker plan needs a number; this is beyond any piezo travel


def add_beamline_options(parser):
    panel = parser.add_argument_group('Acquire tab')
    panel.add_argument('--live-camera-config', help='Use this camera settings file instead of the shared settings in Redis')
    panel.add_argument('--exposure-device', help='Verified QueueServer setpoint for this camera')
    jogs = panel.add_mutually_exclusive_group()
    jogs.add_argument('--piezo-jogs', action='store_true', help='Enable the five named piezo jogs')
    panel.add_argument('--huber-jogs', action='store_true', help='Also enable the five Huber jog controls')
    jogs.add_argument('--jog-axis', help='Single commissioned worker motor')
    panel.add_argument('--jog-step', type=float, help='Positive fixed jog distance in motor units')
    panel.add_argument('--jog-units', help='Units for a single jog axis')
    panel.add_argument('--angular-step-deg', type=float, help='Piezo theta/chi jog step')
    panel.add_argument('--click-move-max-um', type=float, default=10000, help='Confirmed camera XY per-axis limit in µm (default 10000; 0 for preview only)')
    panel.add_argument('--queue-controls', action='store_true', help='Enable Acquire RunEngine actions')
    panel.add_argument('--bookmarks', action='store_true', help='Enable shared sample records in Acquire')
    panel.add_argument('--bookmark-goto-max-um', type=float, help='Largest piezo step to a bookmark (default: no limit beyond the motor limits)')


def workstation_key(folder, *, new=False):
    """The same key after a restart, so open windows keep working. Only this account can read it."""
    path = folder / "workstation-key"
    if not new:
        try:
            info = path.stat()
            key = path.read_text().strip()
            if info.st_uid == os.getuid() and not info.st_mode & 0o077 and re.fullmatch(r"[0-9a-f]{32}", key):
                return key
        except FileNotFoundError:
            pass
    path.unlink(missing_ok=True)
    key = secrets.token_hex(16)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(key)
    return key


def start_page(folder, name, port, password):
    """A private page that unlocks one window, so the key is on no command line."""
    page = folder / f"start-{name}.html"
    page.unlink(missing_ok=True)
    url = f"http://127.0.0.1:{port}/browser?window={name}#key={password}"
    with os.fdopen(os.open(page, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(f"<!doctype html><title>Starting SMI Finch</title><script>location.replace({json.dumps(url)})</script>")
    return page


def open_windows(folder, port, password):
    """Leave a child behind that opens Control and Analysis once the server answers."""
    pages = [start_page(folder, name, port, password) for name in ("control", "analysis")]
    if os.fork():
        return
    try:
        for _ in range(120):
            try:
                urlopen(f"http://127.0.0.1:{port}/browser", timeout=2).close()
                break
            except (URLError, OSError):
                time.sleep(0.5)
        else:
            os._exit(1)
        # If Firefox is not running yet, this process becomes the browser: never wait for it or
        # stop it, and keep it out of the terminal's Ctrl-C.
        command = ["firefox"]
        for page in pages:
            command += ["--new-window", page.as_uri()]
        subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(60)
        for page in pages:
            page.unlink(missing_ok=True)
    finally:
        os._exit(0)


def main(*, beamline=True):
    description = __doc__ if beamline else 'Launch the analysis-only Finch app on loopback.'
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--port', type=int, default=5017)
    parser.add_argument('--new-password', action='store_true', help='Replace the saved workstation password; open windows lock')
    if beamline:
        parser.add_argument('--open-windows', action='store_true', help='Open unlocked Control and Analysis windows in Firefox')
        add_beamline_options(parser)
    args = parser.parse_args()
    if beamline and args.bookmarks and args.bookmark_goto_max_um is None:
        args.bookmark_goto_max_um = NO_LIMIT_UM
    if beamline and args.bookmark_goto_max_um is not None and (not args.bookmarks or not math.isfinite(args.bookmark_goto_max_um) or args.bookmark_goto_max_um <= 0):
        parser.error('--bookmark-goto-max-um needs --bookmarks and a finite positive limit')
    if beamline and not 0 <= args.click_move_max_um <= 10000:
        parser.error('--click-move-max-um must be in [0, 10000]')
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    legacy = Path(
        os.environ.get("SMI_BROWSER_SOURCE", ROOT.parent.parent / "smi-browser")
    ).resolve()
    python = ROOT / ".pixi/envs/default/bin/python"
    if not python.is_file() or not (legacy / "tiled_browser.py").is_file():
        parser.error(
            "install the Finch Pixi environment and provide the smi-browser source checkout"
        )
    assets = ROOT / ('dist' if beamline else 'dist-analysis')
    if not all(
        (assets / f).is_file() for f in ("workspace.js", "plotly.min.js")
    ):
        parser.error("build the Finch frontend with bash build.sh first")
    cache_home = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    cache = cache_home / "smi-browser-finch"
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    password = workstation_key(cache, new=args.new_password)
    # Display the temporary local password only on the operator's terminal.
    try:
        with open("/dev/tty", "w") as tty:
            print(
                f"Open this link, already unlocked:\n"
                f"  http://127.0.0.1:{args.port}/browser#key={password}\n"
                f"Workstation password, if a window asks: {password}",
                file=tty,
            )
    except OSError:
        if not (beamline and args.open_windows):
            parser.error("start from a terminal, or use --open-windows")
    if beamline and args.open_windows:
        open_windows(cache, args.port, password)
    env = dict(
        os.environ,
        SMI_BROWSER_SOURCE=str(legacy),
        SMI_BROWSER_CACHE_DIR=str(cache / "scans"),
        SMI_LOCAL_PASSWORD=password,
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join(
            [str(ROOT), str(legacy), str(ROOT.parent.parent / "smi-tiled/src"),
             str(Path(os.environ.get('SMI_PROFILE_SOURCE', Path.home() / '.ipython/profile_collection')) / 'src')]
        ),
    )
    if beamline:
        env['FINCH_ACQUIRE_OPTIONS'] = json.dumps(vars(args))
    entry = 'beamline_server.py' if beamline else 'server.py'
    os.execve(python, [str(python), str(ROOT / entry), str(args.port)], env)


if __name__ == "__main__":
    main()
