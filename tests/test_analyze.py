"""Naming rules, tested on hand-written text so no text reader is needed."""

from functools import partial

from tidyshots.analyze import analyze, clean_for_filename, find_total
from tidyshots.ocr import Line

describe = partial(analyze, descriptive=True)   # names that use on-screen text


def L(text, x, y, h=0.02, w=None):
    return Line(text, x, y, w if w is not None else min(0.9 - x, len(text) * 0.012), h)


def test_receipt_uses_brand_and_total_not_subtotal():
    lines = [
        L("9:41", 0.05, 0.02), L("Uber", 0.08, 0.10, 0.04),
        L("Thanks for riding, Sam", 0.07, 0.16),
        L("Subtotal", 0.07, 0.40), L("$21.40", 0.79, 0.40),
        L("Tip", 0.07, 0.44), L("$2.00", 0.81, 0.44),
        L("Total", 0.07, 0.51), L("$23.40", 0.74, 0.51),
        L("Visa ending in 4242", 0.07, 0.62),
    ]
    a = describe(lines)
    assert a.category == "Receipts"
    assert a.stem == "Uber receipt $23.40"


def test_receipt_without_known_brand_uses_the_headline():
    lines = [
        L("Corner Bakery", 0.3, 0.08, 0.05),
        L("2 x Croissant", 0.1, 0.3), L("€7.00", 0.8, 0.3),
        L("Sales tax", 0.1, 0.35), L("€0.56", 0.8, 0.35),
        L("Total €7.56", 0.1, 0.42),
        L("Paid by card. Thank you for your purchase", 0.1, 0.6),
    ]
    a = describe(lines)
    assert (a.category, a.stem) == ("Receipts", "Corner Bakery receipt €7.56")


def test_total_prefers_the_total_row_over_bigger_numbers():
    lines = [L("Balance $900.00", 0.1, 0.1), L("Total", 0.1, 0.5), L("$12.00", 0.8, 0.5)]
    assert find_total(lines) == "$12.00"


def test_chat_layout_and_contact_name():
    lines = [
        L("9:41", 0.05, 0.02), L("Maya Chen", 0.13, 0.07, 0.03),
        L("last seen today at 9:12 AM", 0.12, 0.10, 0.017),
        L("are you there yet?", 0.08, 0.20, w=0.4),
        L("just got here!", 0.60, 0.27, w=0.33),
        L("what's the wifi password?", 0.08, 0.34, w=0.5),
        L("it's sunflower-4242", 0.55, 0.41, w=0.38),
        L("thanks!!", 0.08, 0.48, w=0.2),
        L("Type a message", 0.08, 0.93),
    ]
    a = describe(lines)
    assert (a.category, a.stem) == ("Chats", "Chat with Maya Chen")


def test_code_is_named_after_the_file():
    lines = [
        L("parse_config.py", 0.06, 0.01),
        L("import json", 0.06, 0.10), L("def parse_config(path):", 0.06, 0.14),
        L("    data = json.loads(open(path).read())", 0.08, 0.18),
        L("    return data", 0.08, 0.22), L("print(parse_config('a.json'))", 0.06, 0.30),
    ]
    a = describe(lines)
    assert (a.category, a.stem) == ("Code", "Code parse_config.py")


def test_error_dialog():
    lines = [
        L("Photo Booth quit unexpectedly.", 0.32, 0.38, 0.033),
        L("Click Reopen to open the application again.", 0.32, 0.44),
        L("Ignore", 0.41, 0.58), L("Report...", 0.51, 0.58), L("Reopen", 0.62, 0.58),
    ]
    a = describe(lines)
    assert (a.category, a.stem) == ("Errors", "Error Photo Booth quit unexpectedly")


def test_map():
    lines = [
        L("Search here", 0.09, 0.08), L("Valencia St", 0.11, 0.22, 0.015),
        L("Blue Bottle Coffee", 0.06, 0.79, 0.03),
        L("12 min (3.4 mi) · Fastest route", 0.05, 0.86), L("Directions", 0.11, 0.92),
    ]
    a = describe(lines)
    assert (a.category, a.stem) == ("Maps", "Map Blue Bottle Coffee")


def test_meme_is_big_capital_letters():
    lines = [L("ONE DOES NOT SIMPLY", 0.1, 0.05, 0.08, w=0.8),
             L("NAME A SCREENSHOT", 0.15, 0.85, 0.08, w=0.7)]
    a = describe(lines)
    assert (a.category, a.stem) == ("Memes", "Meme One does not simply name a screenshot")


def test_ticket_route_from_two_airport_codes():
    lines = [
        L("Boarding Pass", 0.1, 0.15), L("SFO", 0.10, 0.23, 0.05, w=0.2),
        L("JFK", 0.65, 0.23, 0.05, w=0.2), L("Gate", 0.1, 0.44), L("Seat", 0.54, 0.44),
        L("Flight", 0.54, 0.35), L("Passenger", 0.1, 0.35),
    ]
    a = describe(lines)
    assert (a.category, a.stem) == ("Tickets", "Ticket SFO to JFK")


def test_document_is_long_prose():
    para = "The committee met on Thursday evening to review the plans for the spring season"
    lines = [L("Meeting Notes", 0.24, 0.1, 0.05)]
    lines += [L(para, 0.24, 0.2 + i * 0.05, 0.025, w=0.6) for i in range(10)]
    a = describe(lines)
    assert (a.category, a.stem) == ("Documents", "Doc Meeting Notes")


def test_website_address_becomes_the_source():
    lines = [L("github.com/someone/project", 0.2, 0.03), L("Pull requests", 0.1, 0.2, 0.04)]
    a = describe(lines)
    assert a.category == "Other"
    assert a.stem == "GitHub Pull requests"


def test_nothing_readable_goes_to_other():
    a = describe([])
    assert (a.category, a.stem) == ("Other", "Screenshot")


def test_filenames_are_safe_on_every_system():
    assert clean_for_filename('a/b\\c:d*e?"f<g>h|i') == "a b c d e f g h i"
    assert len(clean_for_filename("word " * 100)) <= 70
    assert clean_for_filename("  ..trailing dots..  ") == "trailing dots"
