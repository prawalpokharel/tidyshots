"""A labelled set of made-up screenshots for measuring naming accuracy.

Each case is drawn from scratch and comes with the folder it belongs in and
the words a useful filename must contain. Run this file to print a report:

    python tests/evalset.py            # uses the best text reader available
    python tests/evalset.py tesseract
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

from tidyshots.demo import bold, mono, sans

_CJK = ["/Library/Fonts/Arial Unicode.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "C:/Windows/Fonts/msgothic.ttc"]
_IMPACT = ["/System/Library/Fonts/Supplemental/Impact.ttf", "C:/Windows/Fonts/impact.ttf"]

PHONE = (1170, 2532)
ANDROID = (1080, 2400)
DESK = (1440, 900)


def _first(paths, size, fallback):
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return fallback(size)


def cjk(size): return _first(_CJK, size, sans)
def impact(size): return _first(_IMPACT, size, bold)


def has_cjk_font() -> bool:
    return any(os.path.exists(p) for p in _CJK)


def canvas(size, bg="white"):
    im = Image.new("RGB", size, bg)
    return im, ImageDraw.Draw(im)


def status(d, w, colour="black", clock="9:41"):
    d.text((70, 48), clock, font=bold(44), fill=colour)
    d.text((w - 230, 48), "5G  87%", font=bold(40), fill=colour)


# ------------------------------------------------------------------ templates

def receipt(merchant, rows, total_label, total, notes=(), size=PHONE, font=sans, big=bold):
    im, d = canvas(size)
    w = size[0]
    status(d, w)
    d.text((80, 220), merchant, font=big(100), fill="black")
    y = 420
    for note in notes[:1]:
        d.text((80, y), note, font=font(50), fill="#555555")
        y += 110
    d.line((80, y, w - 80, y), fill="#dddddd", width=3)
    y += 50
    for label, value in rows:
        d.text((80, y), label, font=font(50), fill="#222222")
        d.text((w - 80, y), value, font=font(50), fill="#222222", anchor="ra")
        y += 105
    d.line((80, y, w - 80, y), fill="#dddddd", width=3)
    d.text((80, y + 50), total_label, font=big(68), fill="black")
    d.text((w - 80, y + 50), total, font=big(68), fill="black", anchor="ra")
    y += 240
    for note in notes[1:]:
        d.text((80, y), note, font=font(46), fill="#555555")
        y += 90
    return im


def chat(name, sub, msgs, header="#075e54", mine="#dcf8c6", theirs="white", bg="#ece5dd",
         header_text="white", font=sans, big=bold, box="Type a message"):
    im, d = canvas(PHONE, bg)
    w, h = PHONE
    d.rectangle((0, 0, w, 330), fill=header)
    status(d, w, header_text)
    d.text((150, 170), name, font=big(64), fill=header_text)
    if sub:
        d.text((150, 255), sub, font=font(38), fill=header_text)
    y = 420
    f = font(50)
    for is_mine, text in msgs:
        bw = d.textlength(text, font=f) + 80
        x0 = w - 60 - bw if is_mine else 60
        d.rounded_rectangle((x0, y, x0 + bw, y + 130), radius=36, fill=mine if is_mine else theirs)
        d.text((x0 + 40, y + 34), text, font=f,
               fill="white" if is_mine and mine in ("#0b84ff", "#34c759") else "black")
        y += 190
    d.rounded_rectangle((40, h - 220, w - 220, h - 100), radius=60, fill="white", outline="#cccccc")
    d.text((90, h - 190), box, font=font(46), fill="#999999")
    return im


def dialog(title, body, buttons, menu="Finder   File   Edit   View   Go   Window   Help",
           bg="#2b5876", crop=False):
    if crop:  # just the alert window, the way Cmd-Shift-4 + Space captures it
        im, d = canvas((640, 360), "#ececec")
        ox, oy = -400, -270
    else:
        im, d = canvas(DESK, bg)
        ox = oy = 0
        if menu:
            d.rectangle((0, 0, DESK[0], 28), fill="#e9e9e9")
            d.text((60, 5), menu, font=sans(16), fill="black")
        d.rounded_rectangle((420, 290, 1020, 600), radius=18, fill="#f2f2f2")
    d.text((470 + ox, 330 + oy), title, font=bold(26), fill="black")
    for i, line in enumerate(body):
        d.text((470 + ox, 390 + oy + i * 30), line, font=sans(18), fill="#333333")
    for i, label in enumerate(buttons):
        x = 980 + ox - (len(buttons) - i) * 150
        last = i == len(buttons) - 1
        d.rounded_rectangle((x, 520 + oy, x + 130, 560 + oy), radius=8,
                            fill="#0a84ff" if last else "white", outline="#bbbbbb")
        d.text((x + 65, 540 + oy), label, font=sans(18), fill="white" if last else "black",
               anchor="mm")
    return im


def browser(url, heading, body, heading_size=40, extra=(), tab="New Tab"):
    im, d = canvas(DESK, "white")
    d.rectangle((0, 0, DESK[0], 84), fill="#dee1e6")
    d.rounded_rectangle((20, 8, 260, 40), radius=8, fill="white")
    d.text((36, 14), tab, font=sans(15), fill="#333333")
    d.rounded_rectangle((120, 46, 1320, 78), radius=16, fill="white")
    d.text((140, 52), url, font=sans(17), fill="#333333")
    d.text((300, 250), heading, font=sans(heading_size), fill="#202124")
    for i, line in enumerate(body):
        d.text((300, 330 + i * 34), line, font=sans(19), fill="#5f6368")
    y = 340 + len(body) * 34
    for label in extra:
        d.rounded_rectangle((300, y, 300 + 40 + len(label) * 11, y + 44), radius=6, fill="#1a73e8")
        d.text((320, y + 11), label, font=sans(18), fill="white")
        y += 70
    return im


def editor(filename, src, dark=True, numbers=True, title_bar=True):
    bg, fg = ("#1e1e1e", "#d4d4d4") if dark else ("white", "#24292e")
    im, d = canvas(DESK, bg)
    if title_bar:
        d.rectangle((0, 0, DESK[0], 44), fill="#2d2d2d" if dark else "#f3f3f3")
        d.text((90, 10), filename, font=sans(20), fill="#dddddd" if dark else "#333333")
    f = mono(24)
    for i, line in enumerate(src):
        y = 80 + i * 40
        if numbers:
            d.text((30, y), f"{i + 1:>2}", font=f, fill="#6e7681")
        d.text((90, y), line, font=f, fill=fg)
    return im


def map_screen(place, info, streets, search="Search here", buttons=("Directions", "Start")):
    w, h = ANDROID
    im, d = canvas(ANDROID, "#e8eaed")
    d.polygon([(0, 900), (400, 700), (520, 1300), (0, 1500)], fill="#c8e6c9")
    for a, b in [((0, 600), (w, 1000)), ((300, 0), (500, 1900)), ((0, 1400), (w, 1250))]:
        d.line((a, b), fill="white", width=34)
    d.line(((320, 250), (420, 1120), (880, 1280)), fill="#1a73e8", width=20)
    status(d, w, "black", "8:15")
    d.rounded_rectangle((40, 150, w - 40, 270), radius=60, fill="white")
    d.text((100, 180), search, font=sans(48), fill="#777777")
    spots = [(120, 520), (560, 760), (80, 1180), (760, 480)]
    for (x, y), label in zip(spots, streets):
        d.text((x, y), label, font=sans(36), fill="#555555")
    d.rounded_rectangle((0, 1820, w, h), radius=50, fill="white")
    d.text((60, 1880), place, font=bold(72), fill="black")
    for i, line in enumerate(info):
        d.text((60, 1990 + i * 80), line, font=sans(40), fill="#555555")
    x = 60
    for label in buttons:
        d.rounded_rectangle((x, 2200, x + 330, 2300), radius=50, fill="#1a73e8")
        d.text((x + 165, 2250), label, font=bold(44), fill="white", anchor="mm")
        x += 370
    return im


def meme(top, bottom, bg="#f6c453", upper=True, font=impact, size=(1080, 1080)):
    im, d = canvas(size, bg)
    w, h = size
    d.ellipse((w * .27, h * .3, w * .73, h * .76), fill="#ffe08a", outline="#3b2f1e", width=12)
    d.ellipse((w * .39, h * .44, w * .44, h * .52), fill="#3b2f1e")
    d.ellipse((w * .56, h * .44, w * .61, h * .52), fill="#3b2f1e")
    for y, text in ((h * .1, top), (h * .9, bottom)):
        if not text:
            continue
        text = text.upper() if upper else text
        d.text((w / 2, y), text, font=font(84 if len(text) < 20 else 64), fill="white",
               anchor="mm", stroke_width=6, stroke_fill="black")
    return im


def ticket(brand, kind, big_left, big_right, small_left, small_right, cells, code,
           bg="#0b2545", font=sans, big=bold):
    w, h = PHONE
    im, d = canvas(PHONE, bg)
    status(d, w, "white", "7:12")
    d.rounded_rectangle((60, 220, w - 60, 2000), radius=50, fill="white")
    d.text((120, 290), brand, font=big(64), fill=bg)
    d.text((120, 390), kind, font=font(52), fill="#555555")
    d.text((120, 560), big_left, font=big(130), fill="black")
    if big_right:
        d.text((w - 120, 560), big_right, font=big(130), fill="black", anchor="ra")
        d.line((470, 640, 700, 640), fill="#999999", width=6)
    d.text((120, 740), small_left, font=font(40), fill="#666666")
    d.text((w - 120, 740), small_right, font=font(40), fill="#666666", anchor="ra")
    for i, (label, value) in enumerate(cells):
        x = 120 + (i % 2) * 520
        y = 900 + (i // 2) * 220
        d.text((x, y), label, font=font(38), fill="#777777")
        d.text((x, y + 55), value, font=big(60), fill="black")
    d.text((120, 1600), code, font=font(44), fill="#333333")
    x = 120
    for i in range(60):
        bw = 6 + (i * 7) % 14
        d.rectangle((x, 1720, x + bw, 1900), fill="black")
        x += bw + 8
        if x > w - 140:
            break
    return im


def document(title, paragraphs, footer="", size=(1920, 1080), url=""):
    im, d = canvas(size, "#f0f0f0")
    d.rectangle((360, 40, 1560, size[1]), fill="white")
    if url:
        d.rectangle((0, 0, size[0], 40), fill="#dee1e6")
        d.text((380, 9), url, font=sans(18), fill="#333333")
    d.text((460, 120), title, font=bold(46), fill="black")
    y = 240
    for para in paragraphs:
        for line in para:
            d.text((460, y), line, font=sans(26), fill="#222222")
            y += 52
        y += 40
    if footer:
        d.text((460, y), footer, font=sans(22), fill="#777777")
    return im


def settings(title, rows, dark=False, back="", font=sans, big=bold):
    bg, card, fg = ("black", "#1c1c1e", "white") if dark else ("#f2f2f7", "white", "black")
    w, h = PHONE
    im, d = canvas(PHONE, bg)
    status(d, w, fg)
    if back:
        d.text((60, 170), "‹ " + back, font=font(50), fill="#0a84ff")
    d.text((70, 260), title, font=big(96), fill=fg)
    y = 440
    d.rounded_rectangle((40, y - 20, w - 40, y + len(rows) * 140), radius=30, fill=card)
    for label, value in rows:
        d.ellipse((80, y + 22, 150, y + 92), fill="#0a84ff")
        d.text((190, y + 28), label, font=font(52), fill=fg)
        if value:
            d.text((w - 130, y + 30), value, font=font(48), fill="#8e8e93", anchor="ra")
        d.text((w - 90, y + 26), "›", font=font(56), fill="#8e8e93")
        y += 140
    return im


def home_screen(apps):
    w, h = PHONE
    im, d = canvas(PHONE, "#3a6ea5")
    status(d, w, "white")
    for i, name in enumerate(apps):
        x = 90 + (i % 4) * 265
        y = 260 + (i // 4) * 330
        d.rounded_rectangle((x, y, x + 190, y + 190), radius=44,
                            fill=("#ff9f0a", "#34c759", "#0a84ff", "#ff375f")[i % 4])
        d.text((x + 95, y + 235), name, font=sans(36), fill="white", anchor="mm")
    return im


def terminal(lines, title="zsh"):
    im, d = canvas(DESK, "#101010")
    d.rectangle((0, 0, DESK[0], 34), fill="#2a2a2a")
    d.text((DESK[0] / 2, 17), title, font=sans(16), fill="#bbbbbb", anchor="mm")
    for i, line in enumerate(lines):
        d.text((24, 60 + i * 34), line, font=mono(22), fill="#e6e6e6")
    return im


def card_page(heading, lines, bg="white", fg="black", size=PHONE, heading_size=84):
    w, h = size
    im, d = canvas(size, bg)
    status(d, w, fg)
    d.text((80, 240), heading, font=bold(heading_size), fill=fg)
    for i, (text, big_) in enumerate(lines):
        d.text((80, 440 + i * 150), text, font=(bold if big_ else sans)(64 if big_ else 48), fill=fg)
    return im


PROSE = [
    ["The committee met on Thursday evening to review the plans for the spring season and",
     "to agree on how the shared plots will be divided among the new members this year.",
     "Everyone agreed that the tool shed needs a new lock and that the old hose should be",
     "replaced before the first planting weekend, which is planned for the start of April."],
    ["Volunteers are needed to help build four raised beds near the south fence, and a sign",
     "up sheet will be posted by the gate so that people can choose the day that suits them.",
     "The treasurer reported that the seed order arrived early and came in under the budget",
     "that was set in the autumn, leaving a small amount for compost and for new gloves."],
]
PROSE2 = [
    ["Sourdough needs only flour, water and salt, but it rewards patience more than any",
     "other bread that a home baker is likely to try in an ordinary kitchen oven at home.",
     "A starter that is fed every day for a week will be lively enough to raise a loaf, and",
     "it keeps for years if it is looked after and refreshed before each new baking day."],
    ["Mix the dough in the evening and leave it somewhere cool so that it rises slowly",
     "overnight, then shape it gently in the morning and let it rest again before baking.",
     "A heavy pot with a lid traps the steam and gives the crust its deep colour and crackle,",
     "and the loaf should cool for at least an hour before anyone is allowed to slice it."],
]


@dataclass
class Case:
    name: str                    # filename, in the style of a real device
    paint: Callable[[], Image.Image]
    folder: str                  # where it belongs
    words: Sequence[str]         # every one must be in a useful new name
    needs_cjk: bool = False


def cases() -> List[Case]:
    C = Case
    out = [
        # ---------------------------------------------------------- receipts
        C("Screenshot_20260314-184502.png", lambda: receipt(
            "Uber", [("Trip fare", "$17.82"), ("Booking fee", "$2.75"), ("Sales tax", "$0.83"),
                     ("Subtotal", "$21.40"), ("Tip", "$2.00")], "Total", "$23.40",
            ["Thanks for riding, Sam", "Payment", "Visa ending in 4242"]),
          "Receipts", ["Uber", "23.40"]),
        C("IMG_3001.PNG", lambda: receipt(
            "Bäckerei Hoffmann", [("2 x Brezel", "3,20 €"), ("1 x Roggenbrot", "4,90 €"),
                                  ("Zwischensumme", "8,10 €"), ("MwSt. 7%", "0,57 €")],
            "Gesamt", "8,67 €", ["Rechnung Nr. 2291", "Vielen Dank für Ihren Einkauf"]),
          "Receipts", ["Hoffmann", "8.67"]),
        C("Screenshot 2026-05-02 at 11.20.05.png", lambda: receipt(
            "Hotel Lindenhof", [("2 nights", "180,00 €"), ("City tax", "6,00 €"),
                                ("Breakfast", "24,00 €"), ("Subtotal", "210,00 €"),
                                ("Discount", "-112,54 €")], "Total", "97,46 €",
            ["Invoice 2026-0412", "Paid by Mastercard"], size=(1440, 2560)),
          "Receipts", ["Lindenhof", "97.46"]),
        C("Screenshot_20260211-091500.png", lambda: receipt(
            "Amazon", [("Order # 114-2231", ""), ("USB-C cable (2 pack)", "$12.99"),
                       ("Shipping", "$0.00"), ("Estimated tax", "$1.07")],
            "Order total", "$14.06", ["Order placed February 11, 2026", "Payment method",
                                      "Visa ending in 4242"]),
          "Receipts", ["Amazon", "14.06"]),
        C("IMG_3002.PNG", lambda: receipt(
            "The Corner Bistro", [("Margherita pizza", "£11.50"), ("Side salad", "£4.25"),
                                  ("Sparkling water", "£2.75"), ("Service 12.5%", "£2.31")],
            "Total", "£20.81", ["Table 7 · 2 guests", "Paid · Contactless"]),
          "Receipts", ["Corner Bistro", "20.81"]),
        C("Screenshot_2026-04-18-13-02-11.png", lambda: receipt(
            "Starbucks", [("Caffè Latte Grande", "$5.45"), ("Blueberry Muffin", "$3.25"),
                          ("Tax", "$0.74")], "Total", "$9.44",
            ["Receipt", "Paid with Starbucks Card"], size=ANDROID),
          "Receipts", ["Starbucks", "9.44"]),

        # ------------------------------------------------------------- chats
        C("IMG_4821.PNG", lambda: chat(
            "Maya Chen", "last seen today at 9:12 AM",
            [(0, "hey are you at the cabin yet?"), (1, "just got here! it is so quiet"),
             (0, "nice. what's the wifi password?"), (1, "it's sunflower-4242"),
             (1, "router is behind the tv"), (0, "got it, thanks!!")]),
          "Chats", ["Maya Chen"]),
        C("IMG_4822.PNG", lambda: chat(
            "Dad", "", [(1, "landed, at baggage claim"), (0, "great, I'm in the cell lot"),
                        (0, "grey car, near door 4"), (1, "ok 5 min"), (0, "no rush"),
                        (1, "found my bag!")],
            header="#f6f6f6", header_text="black", mine="#0b84ff", theirs="#e9e9eb",
            bg="white", box="iMessage"),
          "Chats", ["Dad"]),
        C("Screenshot_20260301-221045.png", lambda: chat(
            "Book Club", "Priya, Tom, Lena, You",
            [(0, "Priya: did everyone finish chapter 9?"), (1, "almost, two pages left"),
             (0, "Tom: no spoilers please"), (0, "Lena: Thursday at mine?"),
             (1, "works for me"), (0, "Priya: I'll bring cake")],
            header="#128c7e"),
          "Chats", ["Book Club"]),
        C("IMG_4823.PNG", lambda: chat(
            "Jonas Weber", "online",
            [(0, "kannst du mir das Protokoll schicken?"), (1, "klar, einen Moment"),
             (1, "ist in deinem Postfach"), (0, "super, danke dir!"),
             (1, "gerne"), (0, "bis morgen")],
            header="#2aabee", mine="#effdde", bg="#c6d8e4", box="Message"),
          "Chats", ["Jonas Weber"]),
        C("Screenshot 2026-03-20 at 15.12.44.png", lambda: _slack(),
          "Chats", ["design-team"]),

        # -------------------------------------------------------------- code
        C("Screen Shot 2025-11-02 at 14.03.10.png", lambda: editor("parse_config.py", [
            "import json", "from pathlib import Path", "",
            "def parse_config(path):", "    data = json.loads(Path(path).read_text())",
            "    if data.get('debug') == True:", "        print('debug mode on')",
            "    return data", "", "class Settings:", "    def __init__(self, path):",
            "        self.values = parse_config(path)", "",
            "settings = Settings('config.json')", "print(settings.get('theme'))"]),
          "Code", ["parse_config.py"]),
        C("Screenshot 2026-02-03 at 10.15.00.png", lambda: editor("cart.js", [
            "const TAX_RATE = 0.08;", "", "function cartTotal(items) {",
            "  let sum = 0;", "  for (const item of items) {",
            "    sum += item.price * item.qty;", "  }",
            "  return sum * (1 + TAX_RATE);", "}", "",
            "export default cartTotal;", "console.log(cartTotal([]));"], dark=False),
          "Code", ["cart.js"]),
        C("Screenshot 2026-02-04 at 16.40.31.png", lambda: editor("", [
            "fn largest(values: &[i32]) -> i32 {", "    let mut best = values[0];",
            "    for &v in values {", "        if v > best {", "            best = v;",
            "        }", "    }", "    best", "}", "",
            "fn main() {", "    println!(\"{}\", largest(&[3, 9, 4]));", "}"],
            numbers=False, title_bar=False),
          "Code", ["largest"]),
        C("Screenshot 2026-02-06 181210.png", lambda: editor("index.html", [
            "<!DOCTYPE html>", "<html lang=\"en\">", "<head>",
            "  <title>Garden Club</title>", "  <link rel=\"stylesheet\" href=\"style.css\">",
            "</head>", "<body>", "  <h1>Welcome</h1>",
            "  <p class=\"intro\">Meetings are on Thursdays.</p>",
            "  <script src=\"app.js\"></script>", "</body>", "</html>"], dark=False),
          "Code", ["index.html"]),
        C("Screenshot 2026-02-08 at 09.05.12.png", lambda: editor("queries.sql", [
            "SELECT customers.name, COUNT(orders.id) AS total_orders",
            "FROM customers", "JOIN orders ON orders.customer_id = customers.id",
            "WHERE orders.created_at >= '2026-01-01'",
            "GROUP BY customers.name", "HAVING COUNT(orders.id) > 3",
            "ORDER BY total_orders DESC", "LIMIT 20;"]),
          "Code", ["queries.sql"]),

        # -------------------------------------------------------------- maps
        C("Screenshot_2026-02-10-08-15-33-412_com.google.android.apps.maps.jpg",
          lambda: map_screen("Blue Bottle Coffee",
                             ["4.6 stars · Coffee shop · Open until 6 PM",
                              "12 min (3.4 mi) · Fastest route, light traffic"],
                             ["Valencia St", "Mission St", "Dolores Park", "Folsom Ave"]),
          "Maps", ["Blue Bottle Coffee"]),
        C("Screenshot_20260412-170233.png",
          lambda: map_screen("Riverside Farmers Market",
                             ["Open Saturdays · 0.8 km away", "9 min walk · Mostly flat"],
                             ["Canal Rd", "Mill Lane", "Station Rd", "High Street"],
                             buttons=("Directions", "Save")),
          "Maps", ["Riverside Farmers Market"]),
        C("Screenshot_20260413-081950.png",
          lambda: map_screen("Central Station",
                             ["Arrive 8:42 AM · 23 min · 2 transfers",
                              "Bus 14 then Tram 3 · Leaves in 4 min"],
                             ["Harbour St", "King St", "Museum Ave", "Park Rd"],
                             search="Your location", buttons=("Start", "Steps")),
          "Maps", ["Central Station"]),

        # ------------------------------------------------------------- memes
        C("Screenshot (14).png", lambda: meme("I'll organize my", "desktop tomorrow"),
          "Memes", ["organize", "desktop"]),
        C("IMG_5001.JPG.png", lambda: meme("One does not simply", "close 47 browser tabs",
                                           bg="#7aa7d9"),
          "Memes", ["does not simply"]),
        C("Screenshot_20260120-230111.png",
          lambda: meme("Me: I'll sleep early", "Also me at 3 am", bg="#9bd18b", font=bold),
          "Memes", ["sleep early"]),
        C("Screenshot 2026-01-22 at 20.14.09.png",
          lambda: meme("", "when the code works on the first try", upper=False, bg="#e8a0bf",
                       font=bold, size=(1200, 900)),
          "Memes", ["code works"]),

        # --------------------------------------------------------- documents
        C("Screenshot 2026-01-09 183045.png",
          lambda: document("Community Garden Meeting Notes", PROSE, "Page 1 of 3"),
          "Documents", ["Community Garden Meeting Notes"]),
        C("Screenshot 2026-01-12 at 08.31.17.png",
          lambda: document("How to Bake Sourdough at Home", PROSE2,
                           url="kitchen-notes.org/bread/sourdough"),
          "Documents", ["Sourdough"]),
        C("Screenshot 2026-01-15 101502.png",
          lambda: document("Rental Agreement Summary", [PROSE[1], PROSE2[0]], "Page 2 of 6"),
          "Documents", ["Rental Agreement"]),

        # ----------------------------------------------------------- tickets
        C("Screenshot from 2026-04-01 07-12-55.png", lambda: ticket(
            "Skylark Air", "Boarding Pass", "SFO", "JFK", "San Francisco", "New York",
            [("Passenger", "Sam Rivera"), ("Flight", "SK 208"), ("Gate", "B12"),
             ("Seat", "14C"), ("Boarding", "7:55 AM"), ("Departure", "8:30 AM")],
            "Confirmation code  QX7RTL"),
          "Tickets", ["SFO", "JFK"]),
        C("IMG_6001.PNG", lambda: ticket(
            "Ticketmaster", "Mobile Ticket", "The Lanterns", "", "Riverside Arena",
            "Sat 21 Jun",
            [("Section", "112"), ("Row", "F"), ("Seat", "9"), ("Doors open", "7:00 PM"),
             ("Entry", "Gate C"), ("Type", "General Admission")],
            "Order 44-10293 · Admit one", bg="#026cdf"),
          "Tickets", ["Lanterns"]),
        C("Screenshot_20260505-064410.png", lambda: ticket(
            "NorthRail", "E-Ticket", "Leeds", "York", "Departs 07:15", "Arrives 07:41",
            [("Passenger", "A. Okafor"), ("Coach", "C"), ("Seat", "23A"),
             ("Platform", "8"), ("Class", "Standard"), ("Date", "5 May 2026")],
            "Booking reference  K4T9PL", bg="#1d3557"),
          "Tickets", ["Leeds", "York"]),
        C("IMG_6002.PNG", lambda: ticket(
            "えきねっと", "新幹線 予約内容", "東京", "新大阪", "06:00 発", "08:22 着",
            [("列車", "のぞみ 1号"), ("号車", "7号車"), ("座席", "12番 A席"),
             ("乗車日", "2026年4月3日"), ("料金", "14,720円"), ("乗客", "大人 1名")],
            "予約番号  E7741", bg="#0a7d3c", font=cjk, big=cjk),
          "Tickets", ["東京"], needs_cjk=True),

        # ------------------------------------------------------------ errors
        C("Screenshot 2026-03-02 at 9.41.22\u202fAM.png", lambda: dialog(
            "Photo Booth quit unexpectedly.",
            ["Click Reopen to open the application again. Click",
             "Report to see more details and send a report."], ["Ignore", "Report...", "Reopen"]),
          "Errors", ["Photo Booth", "quit unexpectedly"]),
        C("Screenshot 2026-03-05 at 18.02.47.png", lambda: dialog(
            "Disk Not Ejected Properly",
            ["Eject \"BACKUP\" before disconnecting or turning it off."], ["OK"], crop=True),
          "Errors", ["Not Ejected Properly"]),
        C("Screenshot 2026-03-06 at 07.55.03.png", lambda: dialog(
            "The disk was not ejected properly.",
            ["If possible, always eject a disk before unplugging it", "or turning it off."],
            ["Close"]),
          "Errors", ["disk was not ejected"]),
        C("Screenshot 2026-03-07 110233.png", lambda: browser(
            "intranet.example.test/reports", "This site can’t be reached",
            ["intranet.example.test took too long to respond.", "Try:",
             "Checking the connection", "Checking the proxy and the firewall",
             "ERR_CONNECTION_TIMED_OUT"], extra=["Reload"]),
          "Errors", ["site can", "be reached"]),
        C("Screenshot 2026-03-08 at 13.44.19.png", lambda: browser(
            "gardenclub.example.org/minutes/2019", "404",
            ["Page not found", "The page you are looking for may have been moved or removed."],
            heading_size=120, extra=["Go to homepage"], tab="Page not found"),
          "Errors", ["not found"]),
        C("Screenshot 2026-03-09 at 21.10.56.png", lambda: terminal([
            "$ python report.py", "Traceback (most recent call last):",
            "  File \"report.py\", line 42, in <module>", "    main()",
            "  File \"report.py\", line 31, in main",
            "    total = sum(row['amount'] for row in rows)",
            "KeyError: 'amount'", "$ "]),
          "Errors", ["KeyError"]),
        C("Screenshot_20260310-120501.png", lambda: card_page(
            "Something went wrong", [("We couldn't load your feed.", False),
                                     ("Check your connection and try again.", False),
                                     ("Try Again", True)]),
          "Errors", ["Something went wrong"]),
        C("Screenshot 2026-03-11 094512.png", lambda: dialog(
            "Windows cannot access \\\\OFFICE-NAS\\shared",
            ["Check the spelling of the name. Otherwise, there might be",
             "a problem with your network.", "Error code: 0x80070035"],
            ["Diagnose", "Cancel"], menu="", bg="#0078d4"),
          "Errors", ["cannot access"]),

        # ---------------------------------------------------------- settings
        C("IMG_7001.PNG", lambda: settings("Settings", [
            ("Airplane Mode", ""), ("Wi-Fi", "HomeNet"), ("Bluetooth", "On"),
            ("Cellular", ""), ("Notifications", ""), ("Sounds & Haptics", ""),
            ("Focus", ""), ("Screen Time", ""), ("General", "")]),
          "Settings", ["Settings"]),
        C("IMG_7002.PNG", lambda: settings("Wi-Fi", [
            ("Wi-Fi", "On"), ("HomeNet", "Connected"), ("CoffeeShop Guest", ""),
            ("Library-Public", ""), ("Other...", ""), ("Ask to Join Networks", "Notify")],
            back="Settings"),
          "Settings", ["Wi-Fi"]),
        C("Screenshot_20260402-101233.png", lambda: settings("Battery", [
            ("Battery percentage", "On"), ("Battery Saver", "Off"),
            ("Adaptive Battery", "On"), ("Battery usage", ""), ("Charging optimization", "")],
            dark=True, back="Settings"),
          "Settings", ["Battery"]),
        C("IMG_7003.PNG", lambda: settings("Notifications", [
            ("Scheduled Summary", "Off"), ("Show Previews", "Always"),
            ("Screen Sharing", "Notifications Off"), ("Siri Suggestions", ""),
            ("Calendar", "Banners, Sounds"), ("Mail", "Off")], back="Settings"),
          "Settings", ["Notifications"]),

        # ------------------------------------------------------------- other
        C("IMG_8001.PNG", lambda: home_screen([
            "Calendar", "Photos", "Camera", "Clock", "Weather", "Notes", "Reminders",
            "Music", "Podcasts", "Books", "Health", "Wallet"]),
          "Other", []),
        C("IMG_8002.PNG", lambda: card_page(
            "Lisbon", [("18°", True), ("Partly cloudy", False), ("H: 21°  L: 13°", False),
                       ("Wind 12 km/h", False), ("Sunset 20:14", False)],
            bg="#4a90d9", fg="white", heading_size=110),
          "Other", ["Lisbon"]),
        C("Screenshot_20260420-073000.png", lambda: card_page(
            "Now Playing", [("Morning Light", True), ("The Paper Kites", False),
                            ("1:12                       3:45", False),
                            ("Up next: Slow Rivers", False)],
            bg="#1b1b1f", fg="white", size=ANDROID),
          "Other", ["Now Playing"]),
        C("Screenshot 2026-04-22 at 12.00.41.png", lambda: browser(
            "github.com/gardenclub/seed-tracker/pulls", "Pull requests",
            ["3 Open   12 Closed", "Add spring planting calendar  #41",
             "Fix typo in the watering schedule  #40", "Update the list of seed suppliers  #38"],
            tab="Pull requests"),
          "Other", ["GitHub", "Pull requests"]),
    ]
    return out


def _slack() -> Image.Image:
    im, d = canvas(DESK, "white")
    d.rectangle((0, 0, 260, DESK[1]), fill="#3f0e40")
    d.text((24, 20), "Garden Club", font=bold(22), fill="white")
    for i, ch in enumerate(["# general", "# design-team", "# random", "# seed-orders"]):
        d.text((24, 90 + i * 36), ch, font=sans(18), fill="#cfc3cf")
    d.text((290, 18), "# design-team", font=bold(24), fill="black")
    rows = [("Priya Nair", "10:02 AM", "posted the new poster draft in the thread"),
            ("Tom Becker", "10:05 AM", "looks great, can we make the date bigger?"),
            ("Lena Ortiz", "10:09 AM", "replied in thread: agreed, and add the address"),
            ("Priya Nair", "10:15 AM", "done, v2 is uploaded"),
            ("Tom Becker", "10:16 AM", "lol that was fast, thx")]
    for i, (who, when, text) in enumerate(rows):
        y = 100 + i * 96
        d.rounded_rectangle((290, y, 334, y + 44), radius=8, fill="#e8a33d")
        d.text((350, y - 2), who, font=bold(19), fill="black")
        d.text((350 + d.textlength(who, font=bold(19)) + 12, y + 1), when, font=sans(15),
               fill="#777777")
        d.text((350, y + 26), text, font=sans(19), fill="#1d1c1d")
    d.rounded_rectangle((290, 800, 1410, 860), radius=10, outline="#bbbbbb")
    d.text((310, 818), "Message #design-team", font=sans(18), fill="#888888")
    return im


def render(folder: Path) -> List[Tuple[Case, Path]]:
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for case in cases():
        if case.needs_cjk and not has_cjk_font():
            continue
        path = folder / case.name
        image = case.paint()
        if path.suffix.lower() in (".jpg", ".jpeg"):
            image.save(path, quality=88)
        else:
            image.save(path, compress_level=3)
        out.append((case, path))
    return out


def evaluate(folder: Path, engine_name=None):
    """Returns rows of (case, folder given, name given, folder ok, name ok)."""
    from tidyshots import core, ocr

    rendered = render(folder)
    key, engine = ocr.get_engine(engine_name)
    result = core.scan(folder, all_images=True)
    core.read_all(result.shots, key, engine, None, descriptive=True)
    moves = {m.shot.path.name: m for m in core.build_plan(result.shots, folder / "Screenshots")}
    rows = []
    for case, path in rendered:
        move = moves[path.name]
        got_folder, got_name = move.dest.parent.name, move.dest.stem[11:]
        flat = got_name.lower().replace("’", "'")
        folder_ok = got_folder == case.folder
        name_ok = folder_ok and all(w.lower().replace("’", "'") in flat for w in case.words)
        rows.append((case, got_folder, got_name, folder_ok, name_ok))
    return key, rows


def main() -> None:
    engine = sys.argv[1] if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory(prefix="tidyshots-eval-") as tmp:
        key, rows = evaluate(Path(tmp), engine)
    for case, got_folder, got_name, folder_ok, name_ok in rows:
        mark = "ok  " if name_ok else ("NAME" if folder_ok else "FOLD")
        print(f"{mark} {case.folder:9s} -> {got_folder:9s} | {got_name}")
    n = len(rows)
    print(f"\n{key}: right folder {sum(r[3] for r in rows)}/{n}, "
          f"useful name {sum(r[4] for r in rows)}/{n}")


if __name__ == "__main__":
    main()
