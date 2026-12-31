#!/usr/bin/env python3
"""Take the pictures of the Help page on the practice beamline.

    FINCH_DIR=$PWD/.. bash /home/xf12id/agent/ui-deep-clean/practice/run.sh make-pictures.py [NAME ...] [--shots DIR]

From browser/help. It starts its own practice station (a simulated beamline, in a headless Firefox; nothing
leaves this computer), walks through the pages and writes small WebP pictures to pictures/. With names,
only those pictures are made. --shots DIR also keeps the whole screen of every picture, for choosing a new crop.
The one picture of Analysis shows only its search panel: this repository is public, so no picture of real data may be added.
No real name or proposal may be in a picture: the simulation uses an invented proposal, and a crop that
could show a user name, proposal or sample name does not belong here.
"""
import base64, json, os, re, socket, subprocess, sys, time
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
PRACTICE = Path(os.environ.get("FINCH_PRACTICE", "/home/xf12id/agent/ui-deep-clean/practice"))
NAME, SIZE = "help-pictures", (1400, 1500)
OUT = HERE / "pictures"
RED = (214, 64, 38)


def patched_station():
    """The practice station plus a command that tells where things are on the page, and an invented proposal."""
    text = (PRACTICE / "station.py").read_text().replace("321999", "900001").replace("HERE = Path(__file__).resolve().parent", f"HERE = Path({str(PRACTICE)!r})")
    find = r'''elif c == "rect":
            return json.dumps(self.js("""const q=arguments[0];let e;
if(q.startsWith('fieldset:')){const t=q.slice(9);e=[...document.querySelectorAll('fieldset')].find(f=>f.getClientRects().length&&f.querySelector('legend')?.textContent.trim().startsWith(t))}
else if(q.startsWith('text:')){const t=q.slice(5);e=[...document.querySelectorAll('button,label,summary,h2,h3,legend,p,span,strong,small,a,li,td,div')].filter(e=>e.getClientRects().length&&e.textContent.replace(/\\s+/g,' ').trim().startsWith(t)).sort((a,b)=>a.textContent.length-b.textContent.length||a.offsetWidth*a.offsetHeight-b.offsetWidth*b.offsetHeight)[0]}
        else if(q.startsWith('select:')){const t=q.slice(7);e=[...document.querySelectorAll('select')].find(s=>s.getClientRects().length&&[...s.options].some(o=>o.textContent.trim().startsWith(t)))}
        else e=[...document.querySelectorAll(q)].find(e=>e.getClientRects().length);
if(!e)return null;const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]""", " ".join(a)))
        elif c == "keep": return str(BASE / f"{self.shots:03}.png")
        '''
    marker = 'elif c == "audit":'
    assert marker in text, "station.py has changed: the rect command cannot be added"
    path = Path("/tmp/opencode/help-pictures-station.py")
    path.write_text(text.replace(marker, find + marker, 1))
    return path


def start():
    log = Path(f"/tmp/opencode/station-{NAME}.log")
    subprocess.run([sys.executable, str(PRACTICE / "act.py"), NAME, "quit"], capture_output=True)
    time.sleep(1)
    env = dict(os.environ, FINCH_DIR=os.environ.get("FINCH_DIR", str(HERE.parent)))
    subprocess.Popen(["bash", str(PRACTICE / "run.sh"), str(patched_station()), NAME, *map(str, SIZE)], env=env,
                     stdout=log.open("w"), stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(90):
        if log.exists() and "ready" in log.read_text():
            return
        time.sleep(1)
    sys.exit(log.read_text()[-600:])


def act(*words):
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(120)
    sock.connect(f"/tmp/opencode/stations/{NAME}/sock")
    sock.sendall(json.dumps([str(round(w) if isinstance(w, float) else w) for w in words]).encode() + b"\n")
    out = b""
    for chunk in iter(lambda: sock.recv(65536), b""):
        out += chunk
    return out.decode()


def screen():
    reply = act("look")
    found = re.search(r"Screen: (\S+)", reply)
    if not found:
        raise RuntimeError(reply)
    return Path(found[1])


def where(what):
    box = json.loads(act("rect", what))
    if not box:
        raise LookupError(f"nothing on the page matches {what}")
    return box


def press(text, missing_ok=False):
    if "No such button" in act("press", text) and not missing_ok:
        raise LookupError(f"no button {text}")


def union(boxes):
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return [x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0]


class Maker:
    def __init__(self, only, shots):
        self.only, self.shots, self.made, self.failed, self.group = only, shots, [], [], ""

    def wanted(self, name):
        return not self.only or self.group in self.only or any(name.startswith(o) for o in self.only)

    def take(self, name, anchors, pad=10, marks=(), hide=(), widest=820, quality=82):
        """Crop the screen around the anchors (names of things on the page, or boxes) and mark some of them."""
        if not self.wanted(name):
            return
        boxes = [a if isinstance(a, list) else where(a) for a in anchors]
        path = screen()
        if self.shots:
            self.shots.mkdir(exist_ok=True)
            (self.shots / f"{name}-screen.png").write_bytes(path.read_bytes())
        image = Image.open(path).convert("RGB")
        for spot in hide:
            hx, hy, hw, hh = spot if isinstance(spot, list) else where(spot)
            ImageDraw.Draw(image).rectangle((hx - 2, hy - 2, hx + hw + 2, hy + hh + 2), fill=image.getpixel((max(0, round(hx) - 6), round(hy + hh / 2))))
        x, y, w, h = union(boxes)
        crop = image.crop((max(0, x - pad), max(0, y - pad), min(image.width, x + w + pad), min(image.height, y + h + pad)))
        draw = ImageDraw.Draw(crop)
        for mark in marks:
            try:
                mx, my, mw, mh = mark if isinstance(mark, list) else where(mark)
            except LookupError:
                continue
            draw.rounded_rectangle((mx - max(0, x - pad) - 4, my - max(0, y - pad) - 4, mx - max(0, x - pad) + mw + 4, my - max(0, y - pad) + mh + 4), 6, outline=RED, width=3)
        if crop.width > widest:
            crop = crop.resize((widest, round(crop.height * widest / crop.width)), Image.LANCZOS)
        OUT.mkdir(exist_ok=True)
        crop.save(OUT / f"{name}.webp", quality=quality, method=6)
        self.made.append(name)

    def run(self, name, steps, prefixes):
        """One group of pictures; a failure leaves the earlier pictures of the group as they were."""
        if self.only and not any(o == name or o.startswith(prefixes) for o in self.only):
            return
        self.group = name
        try:
            steps(self)
        except Exception as exc:
            self.failed.append(f"{name}: {type(exc).__name__}: {exc}")


def choose(option):
    """Pick an option of the drop-down that offers it, whichever drop-down that is."""
    x, y, w, h = where(f"select:{option}")
    act("choose", x + w / 2, y + h / 2, option)


STATE = {"samples": False}
FILMS = Path("/tmp/opencode/films.csv")


def control_with_samples():
    """Control with six placed samples on a simulated bar; the same Finch window is kept between groups."""
    act("open", "control")
    act("wait", 2)
    if not STATE["samples"]:
        act("bar", 6, 6)
        STATE["samples"] = True
        act("reload")
        act("wait", 3)


def place(m):
    act("open", "control")
    act("wait", 3)
    press("Camera", missing_ok=True)
    act("wait", 2)
    press("Add or place samples")
    title = where("text:Cameras and sample position")
    m.take("place-1-add", [[title[0], title[1], 640, 240]], pad=14, marks=["text:Add or place samples"])
    x, y, w, h = where("img")
    act("click", x + 0.81 * w, y + 0.49 * h)
    act("wait", 1)
    act("type", "Fe-01")
    for _ in range(3):
        act("key", "Tab")
    act("type", "Metal bar")
    m.take("place-2-form", [".add-sample", [x + 0.55 * w, y + 0.3 * h, 0.4 * w, 0.3 * h]], pad=6, widest=700)
    press("Cancel")
    act("bar", 6, 2)
    STATE["samples"] = True
    act("reload")
    act("wait", 3)
    press("Add or place samples")
    act("wait", 2)
    m.take("place-3-saved", [[x + 0.3 * w, y + 0.2 * h, 0.7 * w, 0.5 * h]], pad=0, widest=700)
    press("All 4 by spacing")
    act("wait", 2)
    m.take("place-5-all", ["text:Click", ".fill-plan"], pad=8, marks=["text:All 4 by spacing"], widest=760)
    press("Place 4 samples")
    act("wait", 2)
    press("Show sample list")
    act("wait", 1)
    m.take("place-6-confirm", ["#bookmark-panel"], pad=4, marks=["text:Confirm all"], widest=520)
    press("Shift the whole bar")
    act("wait", 1)
    m.take("shift-1-bar", [".bar-tools"], pad=6, widest=760)
    press("Cancel")
    press("Hide sample list", missing_ok=True)
    act("wait", 1)
    press("Go through")
    act("wait", 3)
    m.take("check-1-beam", [".check-positions"], pad=6, marks=["text:Yes, go to the next"], widest=900)
    press("Yes to all the rest")
    act("accept")
    act("wait", 2)
    press("Samples")
    act("wait", 2)
    FILMS.write_text("name,x,y,z,exposure,offset x,phi,thickness\nFilm A,-1500,250,5000,2,0,0,40\nFilm B,-4000,370,5000,2,0,10,40\nFilm C,-6500,190,5000,5,0,20,80\n")
    press("Import a spreadsheet")
    act("upload", FILMS)
    act("wait", 3)
    press("Yes to all")
    act("wait", 3)
    m.take("import-1-columns", [".import-samples"], pad=6, widest=860)
    press("Close")


def measure(m):
    control_with_samples()
    press("Experiment")
    act("wait", 2)
    press("Choose all", missing_ok=True)
    act("wait", 1)
    m.take("measure-1-status", [".control-top"], pad=0, widest=1000)
    m.take("measure-2-samples", ["fieldset:Samples", "fieldset:Measurement"], pad=8, marks=["text:Choose all"])
    press("Check the plan")
    act("wait", 1)
    m.take("measure-3-plan", [".measure-plan"], pad=8, marks=["text:Add these"], widest=760)
    press("Add these")
    act("wait", 1)
    press("Start")
    act("accept")
    act("wait", 3)
    m.take("measure-4-running", [".control-top"], pad=0, widest=1000)
    m.take("stop-1-bar", [".control-top"], pad=0, widest=1000, marks=["text:Stop after this", "text:Stop now"])
    for _ in range(40):
        if json.loads(act("rect", "text:Nothing is running")):
            break
        act("wait", 5)
    press("Queue")
    act("wait", 3)
    frame = where("iframe")
    m.take("handover-1-queue", [[frame[0] + 245, frame[1] + 40, frame[2] - 255, 470]], pad=0, widest=880)


def energy(m):
    control_with_samples()
    press("Experiment")
    act("wait", 2)
    choose("Energy scan")
    act("wait", 1)
    m.take("energy-1-edge", ["text:Edge", "text:Add a region"], pad=10, marks=["text:Edge"])
    m.take("energy-2-options", ["text:Move all of them", "text:Repeat each scan backwards"], pad=10)


def heat(m):
    control_with_samples()
    press("Experiment")
    act("wait", 2)
    choose("Images at several temp")
    act("wait", 1)
    press("New spots, never")
    act("wait", 1)
    m.take("heat-1-temperatures", ["text:Temperatures (°C)", "text:All samples are measured at one temperature", "text:within"], pad=10, marks=["text:Once it is there"], widest=700)
    press("New spots, never")
    press("Environment")
    act("wait", 2)
    m.take("heat-2-heater", ["text:Heating stage", "text:Sets the target"], pad=10, marks=["text:Set now", "text:Turn off"], widest=760)
    m.take("heat-3-vent", ["text:Sample chamber", "text:Pump now"], pad=10, marks=["text:Vent now"], widest=520)


def grazing(m):
    control_with_samples()
    press("Experiment")
    act("wait", 2)
    choose("Thin films")
    act("wait", 1)
    m.take("grazing-1-films", ["text:Incidence angle (films", "text:How to align"], pad=10, marks=["text:Align the surface"], widest=640)


def rotation(m):
    control_with_samples()
    press("Experiment")
    act("wait", 2)
    choose("Rotation series")
    act("wait", 1)
    m.take("rotation-1-series", ["text:Rotation of the sample", "text:These are the angles"], pad=10, widest=640)


def follow(m):
    control_with_samples()
    press("Experiment")
    act("wait", 2)
    choose("Images again and again")
    act("wait", 1)
    press("Pictures, background")
    act("wait", 1)
    act("fill", "Condition", "-0.5 V")
    act("wait", 1)
    m.take("follow-1-time", ["text:Time (the same image", "text:About", "text:Add to every name"], pad=10, marks=["text:Condition"], widest=700)
    act("fill", "Condition", "")


def align(m):
    act("open", "control")
    act("wait", 2)
    press("Alignment")
    act("wait", 2)
    m.take("align-1-scan", ["text:Scan one motor", "text:Scan now"], pad=10, marks=["text:Scan now"], widest=620)
    press("Scan now")
    act("wait", 8)
    m.take("align-2-result", [".peak-view"], pad=6, marks=["text:Edge"], widest=840)


def direct(m):
    control_with_samples()
    press("Staff tools")
    act("accept")
    act("wait", 1)
    act("directbeam", "on")
    act("wait", 4)
    m.take("direct-1-banner", [".direct-beam"], pad=4, widest=1000)
    act("directbeam", "off")
    press("Hide staff tools", missing_ok=True)


def nobeam(m):
    control_with_samples()
    act("beamdump")
    act("wait", 4)
    press("Experiment")
    act("wait", 2)
    choose("One image")
    press("Choose all", missing_ok=True)
    press("Check the plan")
    act("wait", 1)
    press("Add these")
    act("wait", 1)
    act("press", "Start")
    act("accept")
    act("wait", 4)
    m.take("nobeam-1-status", [".status-bar"], pad=0, widest=1000, marks=["text:No beam"])
    m.take("nobeam-2-queue", [".queue-bar"], pad=0, widest=1000)


def analysis(m):
    act("size", 1400, 1900)
    act("open", "analysis")
    act("wait", 4)
    press("Explore")
    act("wait", 2)
    m.take("results-1-scans", [".page-rail", "fieldset"], pad=8)
    # No picture of real data: this repository is public.


GROUPS = [("align", align, ("align",)), ("place", place, ("place", "shift", "check", "import")), ("measure", measure, ("measure", "stop", "handover")),
          ("energy", energy, ("energy",)), ("grazing", grazing, ("grazing",)), ("heat", heat, ("heat",)), ("rotation", rotation, ("rotation",)),
          ("follow", follow, ("follow",)), ("direct", direct, ("direct",)),
          ("nobeam", nobeam, ("nobeam",)), ("results", analysis, ("results",))]


if __name__ == "__main__":
    args = sys.argv[1:]
    shots = Path(args.pop(args.index("--shots") + 1)) if "--shots" in args else None
    if shots:
        args.remove("--shots")
    start()
    maker = Maker(args, shots)
    try:
        for name, steps, prefixes in GROUPS:
            maker.run(name, steps, prefixes)
    finally:
        act("quit")
    print("made:", " ".join(maker.made) or "nothing")
    if maker.failed:
        sys.exit("failed:\n  " + "\n  ".join(maker.failed))
