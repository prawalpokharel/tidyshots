"""Draw a folder of made-up screenshots to try tidyshots on safely.

Every picture is drawn from scratch with invented content, and the files get
the kind of names real phones and computers produce. The same set is used by
the test suite.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageDraw, ImageFont

_SANS = [
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
]
_BOLD = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
]
_MONO = [
    "/System/Library/Fonts/Menlo.ttc",
    "C:/Windows/Fonts/consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
]


def _font(candidates: List[str], size: int):
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def sans(size): return _font(_SANS, size)
def bold(size): return _font(_BOLD + _SANS, size)
def mono(size): return _font(_MONO, size)


def _status_bar(d: ImageDraw.ImageDraw, w: int, colour, clock="9:41") -> None:
    d.text((70, 48), clock, font=bold(44), fill=colour)
    d.text((w - 230, 48), "5G  87%", font=bold(40), fill=colour)


# ------------------------------------------------------------------- pictures

def receipt(clock="6:45") -> Image.Image:
    w, h = 1170, 2532
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    _status_bar(d, w, "black", clock)
    d.text((80, 220), "Uber", font=bold(120), fill="black")
    d.text((80, 400), "Thanks for riding, Sam", font=sans(64), fill="black")
    d.text((80, 500), "March 14, 2026   6:45 PM", font=sans(44), fill="#666666")
    d.line((80, 620, w - 80, 620), fill="#dddddd", width=3)
    rows = [("Trip fare", "$17.82"), ("Booking fee", "$2.75"), ("Sales tax", "$0.83"),
            ("Subtotal", "$21.40"), ("Tip", "$2.00")]
    y = 680
    for label, value in rows:
        d.text((80, y), label, font=sans(52), fill="#222222")
        d.text((w - 80, y), value, font=sans(52), fill="#222222", anchor="ra")
        y += 110
    d.line((80, y + 10, w - 80, y + 10), fill="#dddddd", width=3)
    d.text((80, y + 60), "Total", font=bold(72), fill="black")
    d.text((w - 80, y + 60), "$23.40", font=bold(72), fill="black", anchor="ra")
    d.text((80, y + 240), "Payment", font=bold(52), fill="black")
    d.text((80, y + 330), "Visa ending in 4242", font=sans(48), fill="#444444")
    d.text((80, y + 480), "Pickup: 1 Market St", font=sans(44), fill="#666666")
    d.text((80, y + 560), "Dropoff: 500 Castro St", font=sans(44), fill="#666666")
    return im


def chat() -> Image.Image:
    w, h = 1170, 2532
    im = Image.new("RGB", (w, h), "#ece5dd")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 330), fill="#075e54")
    _status_bar(d, w, "white")
    d.text((150, 170), "Maya Chen", font=bold(64), fill="white")
    d.text((150, 255), "last seen today at 9:12 AM", font=sans(38), fill="#d0e6e2")
    msgs = [
        (0, "hey are you at the cabin yet?"),
        (1, "just got here! it is so quiet"),
        (0, "nice. what's the wifi password?"),
        (1, "it's sunflower-4242"),
        (1, "router is behind the tv"),
        (0, "got it, thanks!!"),
        (1, "bring snacks when you come"),
    ]
    y = 420
    f = sans(50)
    for mine, text in msgs:
        tw = d.textlength(text, font=f)
        bw = tw + 80
        x0 = w - 60 - bw if mine else 60
        d.rounded_rectangle((x0, y, x0 + bw, y + 130), radius=36,
                            fill="#dcf8c6" if mine else "white")
        d.text((x0 + 40, y + 34), text, font=f, fill="black")
        y += 190
    d.rounded_rectangle((40, h - 220, w - 220, h - 100), radius=60, fill="white")
    d.text((90, h - 190), "Type a message", font=sans(46), fill="#999999")
    return im


def error_dialog() -> Image.Image:
    w, h = 1440, 900
    im = Image.new("RGB", (w, h), "#2b5876")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 28), fill="#e9e9e9")
    d.text((60, 5), "Finder   File   Edit   View   Go   Window   Help", font=sans(16), fill="black")
    d.rounded_rectangle((420, 300, 1020, 590), radius=18, fill="#f2f2f2")
    d.text((470, 340), "Photo Booth quit unexpectedly.", font=bold(28), fill="black")
    d.text((470, 400), "Click Reopen to open the application again. Click", font=sans(18), fill="#333333")
    d.text((470, 428), "Report to see more details and send a report.", font=sans(18), fill="#333333")
    for i, label in enumerate(["Ignore", "Report...", "Reopen"]):
        x = 560 + i * 150
        d.rounded_rectangle((x, 510, x + 130, 550), radius=8,
                            fill="#0a84ff" if label == "Reopen" else "white", outline="#bbbbbb")
        d.text((x + 65, 530), label, font=sans(18),
               fill="white" if label == "Reopen" else "black", anchor="mm")
    return im


def code() -> Image.Image:
    w, h = 1440, 900
    im = Image.new("RGB", (w, h), "#1e1e1e")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w, 44), fill="#2d2d2d")
    d.text((90, 10), "parse_config.py", font=sans(20), fill="#dddddd")
    src = [
        "import json",
        "from pathlib import Path",
        "",
        "def parse_config(path):",
        "    data = json.loads(Path(path).read_text())",
        "    if data.get('debug') == True:",
        "        print('debug mode on')",
        "    return data",
        "",
        "class Settings:",
        "    def __init__(self, path):",
        "        self.values = parse_config(path)",
        "",
        "    def get(self, key, default=None):",
        "        return self.values.get(key, default)",
        "",
        "settings = Settings('config.json')",
        "print(settings.get('theme'))",
    ]
    f = mono(24)
    for i, line in enumerate(src):
        y = 80 + i * 40
        d.text((30, y), f"{i + 1:>2}", font=f, fill="#6e7681")
        d.text((90, y), line, font=f, fill="#d4d4d4")
    return im


def map_() -> Image.Image:
    w, h = 1080, 2400
    im = Image.new("RGB", (w, h), "#e8eaed")
    d = ImageDraw.Draw(im)
    d.polygon([(0, 900), (400, 700), (520, 1300), (0, 1500)], fill="#c8e6c9")
    d.polygon([(700, 300), (w, 250), (w, 900), (760, 820)], fill="#aadaff")
    for a, b in [((0, 600), (w, 1000)), ((300, 0), (500, 1900)), ((0, 1400), (w, 1250)),
                 ((800, 0), (650, 1900))]:
        d.line((a, b), fill="white", width=34)
    d.line(((320, 250), (420, 1120), (880, 1280)), fill="#1a73e8", width=20)
    _status_bar(d, w, "black", "8:15")
    d.rounded_rectangle((40, 150, w - 40, 270), radius=60, fill="white")
    d.text((100, 180), "Search here", font=sans(48), fill="#777777")
    for (x, y), label in [((120, 520), "Valencia St"), ((560, 760), "Mission St"),
                          ((80, 1180), "Dolores Park"), ((780, 480), "Folsom Ave")]:
        d.text((x, y), label, font=sans(36), fill="#555555")
    d.rounded_rectangle((0, 1820, w, h), radius=50, fill="white")
    d.text((60, 1880), "Blue Bottle Coffee", font=bold(76), fill="black")
    d.text((60, 1990), "4.6 stars · Coffee shop · Open until 6 PM", font=sans(40), fill="#555555")
    d.text((60, 2070), "12 min (3.4 mi) · Fastest route, light traffic", font=sans(40), fill="#188038")
    d.rounded_rectangle((60, 2180, 420, 2290), radius=55, fill="#1a73e8")
    d.text((240, 2235), "Directions", font=bold(46), fill="white", anchor="mm")
    d.rounded_rectangle((460, 2180, 720, 2290), radius=55, outline="#1a73e8", width=4)
    d.text((590, 2235), "Start", font=bold(46), fill="#1a73e8", anchor="mm")
    return im


def meme() -> Image.Image:
    w = h = 1080
    im = Image.new("RGB", (w, h), "#f6c453")
    d = ImageDraw.Draw(im)
    d.ellipse((290, 330, 790, 830), fill="#ffe08a", outline="#3b2f1e", width=12)
    d.ellipse((420, 480, 480, 560), fill="#3b2f1e")
    d.ellipse((600, 480, 660, 560), fill="#3b2f1e")
    d.arc((420, 560, 660, 740), 20, 160, fill="#3b2f1e", width=12)
    f = bold(88)
    for y, text in [(90, "I'LL ORGANIZE MY"), (200, "DESKTOP TOMORROW"), (900, "NARRATOR: THEY DID NOT")]:
        size = 88 if len(text) < 18 else 72
        f = bold(size)
        d.text((w / 2, y), text, font=f, fill="white", anchor="mm",
               stroke_width=6, stroke_fill="black")
    return im


def ticket() -> Image.Image:
    w, h = 1170, 2532
    im = Image.new("RGB", (w, h), "#0b2545")
    d = ImageDraw.Draw(im)
    _status_bar(d, w, "white", "7:12")
    d.rounded_rectangle((60, 220, w - 60, 2000), radius=50, fill="white")
    d.text((120, 290), "Skylark Air", font=bold(64), fill="#0b2545")
    d.text((120, 390), "Boarding Pass", font=sans(52), fill="#555555")
    d.text((120, 560), "SFO", font=bold(150), fill="black")
    d.text((w - 120, 560), "JFK", font=bold(150), fill="black", anchor="ra")
    d.line((440, 640, 730, 640), fill="#999999", width=6)
    d.text((120, 740), "San Francisco", font=sans(40), fill="#666666")
    d.text((w - 120, 740), "New York", font=sans(40), fill="#666666", anchor="ra")
    cells = [("Passenger", "Sam Rivera"), ("Flight", "SK 208"), ("Gate", "B12"),
             ("Seat", "14C"), ("Boarding", "7:55 AM"), ("Departure", "8:30 AM")]
    for i, (label, value) in enumerate(cells):
        x = 120 + (i % 2) * 520
        y = 900 + (i // 2) * 220
        d.text((x, y), label, font=sans(38), fill="#777777")
        d.text((x, y + 55), value, font=bold(60), fill="black")
    d.text((120, 1600), "Confirmation code  QX7RTL", font=sans(44), fill="#333333")
    x = 120
    for i in range(60):  # barcode
        bw = 6 + (i * 7) % 14
        d.rectangle((x, 1720, x + bw, 1900), fill="black")
        x += bw + 8
        if x > w - 140:
            break
    return im


def document() -> Image.Image:
    w, h = 1920, 1080
    im = Image.new("RGB", (w, h), "#f0f0f0")
    d = ImageDraw.Draw(im)
    d.rectangle((360, 40, 1560, h), fill="white")
    d.text((460, 120), "Community Garden Meeting Notes", font=bold(48), fill="black")
    body = [
        "The committee met on Thursday evening to review the plans for the spring season and",
        "to agree on how the shared plots will be divided among the new members this year.",
        "Everyone agreed that the tool shed needs a new lock and that the old hose should be",
        "replaced before the first planting weekend, which is planned for the start of April.",
        "",
        "Volunteers are needed to help build four raised beds near the south fence, and a sign",
        "up sheet will be posted by the gate so that people can choose the day that suits them.",
        "The treasurer reported that the seed order arrived early and came in under the budget",
        "that was set in the autumn, leaving a small amount for compost and for new gloves.",
        "",
        "The next meeting will be held in the library on the first Thursday of next month, and",
        "anyone who wants to add a topic should write to the secretary before the end of the week.",
        "Page 1 of 3",
    ]
    f = sans(26)
    for i, line in enumerate(body):
        d.text((460, 240 + i * 52), line, font=f, fill="#222222")
    return im


def photo() -> Image.Image:
    """Not a screenshot: tidyshots should leave this one alone."""
    w, h = 1600, 1200
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / h
        d.line((0, y, w, y), fill=(int(255 - 120 * t), int(170 - 60 * t), int(110 + 90 * t)))
    d.ellipse((1100, 250, 1360, 510), fill="#fff3c4")
    d.polygon([(0, h), (500, 620), (900, h)], fill="#33415c")
    d.polygon([(600, h), (1150, 700), (w, h)], fill="#1f2a44")
    return im


# (filename, painter, date the file should claim to be from)
FIXTURES: List[Tuple[str, object, datetime]] = [
    ("Screenshot_20260314-184502.png", lambda: receipt("6:45"), datetime(2026, 3, 14, 18, 45, 2)),
    ("Screenshot_20260314-184510.png", lambda: receipt("6:46"), datetime(2026, 3, 14, 18, 45, 10)),
    ("IMG_4821.PNG", chat, datetime(2026, 2, 27, 9, 41, 0)),
    ("Screenshot 2026-03-02 at 9.41.22\u202fAM.png", error_dialog, datetime(2026, 3, 2, 9, 41, 22)),
    ("Screen Shot 2025-11-02 at 14.03.10.png", code, datetime(2025, 11, 2, 14, 3, 10)),
    ("Screenshot_2026-02-10-08-15-33-412_com.google.android.apps.maps.jpg", map_,
     datetime(2026, 2, 10, 8, 15, 33)),
    ("Screenshot (14).png", meme, datetime(2026, 1, 20, 22, 5, 0)),
    ("Screenshot from 2026-04-01 07-12-55.png", ticket, datetime(2026, 4, 1, 7, 12, 55)),
    ("Screenshot 2026-01-09 183045.png", document, datetime(2026, 1, 9, 18, 30, 45)),
    ("holiday-photo.jpg", photo, datetime(2025, 8, 3, 16, 20, 0)),
]


def make_demo(folder: Path) -> List[Path]:
    """Write the made-up screenshots into ``folder`` and return their paths."""
    folder.mkdir(parents=True, exist_ok=True)
    made = []
    for name, painter, when in FIXTURES:
        path = folder / name
        image = painter()
        if path.suffix.lower() in (".jpg", ".jpeg"):
            image.save(path, quality=88)
        else:
            image.save(path, optimize=False, compress_level=3)
        stamp = when.timestamp()
        os.utime(path, (stamp, stamp))
        made.append(path)
    notes = folder / "notes.txt"
    notes.write_text("Not an image. tidyshots ignores files like this one.\n", encoding="utf-8")
    made.append(notes)
    return made


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tidyshots-demo")
    for p in make_demo(target):
        print(p)
