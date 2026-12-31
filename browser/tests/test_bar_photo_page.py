"""Samples from a photo in a real Firefox: a phone photo (turned by its EXIF, too large) is shrunk and kept, the marks are clicked, and two clicks on the camera fill in the places."""

import secrets
import socket
import threading
import time

from PIL import Image, ImageDraw
import uvicorn

from acquire.bar_photo import Photos
from acquire.tests.memory_redis import MemoryRedis
from beamline_server import application
from examples import fixture_app
from test_browser import firefox, until  # noqa: F401 - pytest fixture
from test_windows import Beamline

W, H = 3200, 1600  # the upright photo: 26 px for each millimetre along the 100 mm bar, from x 300 to 2900, its top edge at y 700
FILMS = {"Film A": 15, "Film B": 45, "Film C": 75}


def phone_photo(path):
    image = Image.new("RGB", (W, H), "#8a8f70")
    draw = ImageDraw.Draw(image)
    draw.rectangle((300, 700, 2900, 1012), fill="#c9ccd1", outline="#555")
    for mm in FILMS.values():
        draw.rectangle((300 + 26 * (mm - 3), 740, 300 + 26 * (mm + 3), 960), fill="#b9824f")
    exif = Image.Exif()
    exif[0x0112] = 6  # to be shown a quarter turn clockwise
    image.rotate(90, expand=True).save(path, quality=90, exif=exif)


def test_photo_marks_and_two_clicks_on_the_camera(monkeypatch, tmp_path, firefox):  # noqa: F811
    monkeypatch.setenv("SMI_BROWSER_CACHE_DIR", str(tmp_path / "data"))
    app, _ = fixture_app(monkeypatch, secrets.token_hex(16), application)
    beamline = Beamline(monkeypatch)
    beamline.service.photo_book = photos = Photos(MemoryRedis())
    book = beamline.service.bookmarks
    app.state.acquisition = beamline.service
    jpeg, heic = tmp_path / "phone.jpg", tmp_path / "phone.heic"
    phone_photo(jpeg)
    heic.write_bytes(b"\x00\x00\x00\x18ftypheic" + bytes(500))

    def js(code, *args):
        return firefox("ExecuteScript", dict(script=code, args=args, newSandbox=True, sandbox="default"))["value"]

    def press(text):
        find = "const b=[...document.querySelectorAll('button')].find(b => !b.disabled && b.offsetParent && b.textContent.trim().startsWith(arguments[0]));"
        until(lambda: js(find + "return !!b", text))
        js(find + "setTimeout(() => b.click())", text)

    def shows(text):
        return js("return document.body.innerText.includes(arguments[0])", text)

    def upload(path):
        element = firefox("FindElement", {"using": "css selector", "value": "input[type=file]"})["value"]
        firefox("ElementSendKeys", {"id": list(element.values())[0], "text": str(path)})

    def mouse(x, y, to=None):
        moves = [{"type": "pointerMove", "origin": "viewport", "x": round(x), "y": round(y)}, {"type": "pointerDown", "button": 0}]
        if to:
            moves.append({"type": "pointerMove", "origin": "viewport", "x": round(to[0]), "y": round(to[1]), "duration": 200})
        firefox("PerformActions", {"actions": [{"type": "pointer", "id": "mouse", "parameters": {"pointerType": "mouse"}, "actions": [*moves, {"type": "pointerUp", "button": 0}]}]})

    def on_screen(x, y):
        return js("const s=document.querySelector('.photo-view svg'), m=s.getScreenCTM(); return [m.a*arguments[0]+m.e, m.d*arguments[1]+m.f]", x, y)

    def zoom_to(x, y, times=7):
        js("""const X=arguments[0], Y=arguments[1], s=document.querySelector('.photo-view svg');
            for (let i=0;i<arguments[2];i++) s.parentNode.dispatchEvent(new WheelEvent('wheel',{clientX:X,clientY:Y,deltaY:-100,bubbles:true,cancelable:true})); return 1""", *on_screen(x, y), times)
        time.sleep(0.5)  # the view follows after the next render

    def fill(label, value):
        js("""const n=document.querySelector(`[aria-label="${arguments[0]}"]`); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(n,arguments[1]);
            n.dispatchEvent(new Event('input',{bubbles:true}))""", label, value)

    def radio(group, n):
        js("document.querySelectorAll(`[aria-label=\"${arguments[0]}\"] input`)[arguments[1]].click()", group, n)

    def camera_click():
        mouse(*js("const r=document.querySelector('.microscope .camera').getBoundingClientRect(); return [r.left+r.width/2, r.top+r.height*400/720]"))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        home = f"http://127.0.0.1:{sock.getsockname()[1]}/browser"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        until(lambda: server.started)
        firefox("SetWindowRect", dict(width=1440, height=900))
        firefox("Navigate", {"url": f"{home}?window=control"})
        press("Samples")
        press("Samples from a photo")

        upload(heic)
        until(lambda: shows("HEIC photo"))
        assert not photos.info("h")["has"]
        upload(jpeg)
        until(lambda: photos.info("h")["has"])
        meta = photos.info("h")["meta"]
        assert meta["size"] == [2500, 1250] and meta["bytes"] < 3_000_000  # turned upright by its EXIF, and shrunk
        until(lambda: shows("2500×1250"))

        fill("Length of the bar (mm)", "100")
        fill("Kind of bar", "Test bar")
        radio("Which edge the corners are on", 0)
        radio("Which end is outboard", 0)
        k = 2500 / W
        for x, y in ((300, 700), (2900, 700)):
            press("Whole photo")
            zoom_to(x * k, y * k)
            mouse(*on_screen(x * k, y * k))
        press("The bar")
        press("Samples")
        for n, (name, mm) in enumerate(FILMS.items()):
            if n:
                fill("Name of the next sample", name)
            if n == 1:  # dragged from edge to edge: the middle and the width
                mouse(*on_screen((300 + 26 * (mm - 3)) * k, 850 * k), to=on_screen((300 + 26 * (mm + 3)) * k, 850 * k))
            else:
                mouse(*on_screen((300 + 26 * mm) * k, 850 * k))
        until(lambda: js("return document.querySelectorAll('.photo-table tbody tr').length") == 3)
        rows = js("return [...document.querySelectorAll('.photo-table tbody tr')].map(r => [r.querySelector('input').value, ...[...r.querySelectorAll('td')].slice(1, 4).map(t => t.textContent)])")
        assert [r[0] for r in rows] == list(FILMS)
        assert all(abs(float(r[1]) - FILMS[r[0]]) < 0.6 and abs(float(r[2]) + 6.1) < 0.6 for r in rows), rows  # mm from corner A; 6 below the top edge
        assert abs(float(rows[1][3]) - 6) < 0.3  # the width of the dragged one
        until(lambda: photos.info("h")["marks"] and len(photos.info("h")["marks"]["samples"]) == 3)
        assert photos.info("h")["marks"]["edge"] == "top" and photos.kinds()[0]["name"] == "Test bar"

        # At the camera: a click at corner A here, the stage goes the long way, a click at corner B.
        press("Camera")
        press("Find this bar on the camera")
        until(lambda: shows("Click corner A"))
        camera_click()
        until(lambda: shows("Now click corner B"))
        beamline.pose.update(piezo_x=beamline.pose["piezo_x"] + 400.0, stage_x=beamline.pose["stage_x"] - 100.4)  # 100.0 mm along X in all
        camera_click()
        until(lambda: shows("between the corners"))
        text = js("return document.querySelector('.find-agree').innerText")
        assert "100 mm in the photo" in text and "tilted by" in text
        assert shows("1 confirmed position stays")  # Film A was confirmed before and is not replaced without asking
        press("Fill in the 2 places")
        until(lambda: shows("places filled in, to be confirmed"))
        found = {s["name"]: s for s in book.catalogue["samples"]}
        assert found["Film A"]["nominal"]["piezo_x"] == 1150 and not found["Film A"]["md"].get("to_confirm")
        assert found["Film B"]["md"]["to_confirm"] and found["Film C"]["md"]["to_confirm"] and found["Film B"]["holder_id"] == "h"
        xs = [found[n]["nominal"]["piezo_x"] + 1000 * found[n]["nominal"]["stage_x"] for n in ("Film B", "Film C")]
        assert abs((xs[0] - xs[1]) - 30000) < 300  # 30 mm apart along the bar
        assert photos.info("h")["found"]["a"]["piezo_x"]
