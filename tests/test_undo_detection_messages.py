"""The undo queue, what counts as a screenshot, messages, saved data and names."""

import json
import os
import stat
import sys

import pytest
from PIL import Image

from tidyshots import cli, core, store
from tidyshots.analyze import analyze, find_total, tidy_title
from tidyshots.ocr import Line

from functools import partial

from conftest import snapshot
from test_moves import fake_reader, pretend_reader  # noqa: F401  (autouse fixture)

describe = partial(analyze, descriptive=True)   # names that use on-screen text


def L(text, x, y, h=0.02, w=None):
    return Line(text, x, y, w if w is not None else min(0.9 - x, len(text) * 0.012), h)


def out_of(capsys):
    return " ".join(capsys.readouterr().out.split())


def two_piles(pile, tmp_path):
    import shutil

    other = tmp_path / "Second pile"
    shutil.copytree(pile, other, copy_function=shutil.copy2)
    return pile, other


# ------------------------------------------------------------- the undo queue

def test_a_missing_file_does_not_block_older_undos(pile, tmp_path, capsys):
    a, b = two_piles(pile, tmp_path)
    before_a = snapshot(a)
    cli.main([str(a), "--apply"])
    cli.main([str(b), "--apply"])
    gone = next((b / "Screenshots" / "Receipts").iterdir())
    os.remove(gone)                       # the user deleted one tidied file themselves
    capsys.readouterr()

    assert cli.main(["undo"]) == 1        # B: everything else restored, one exception listed
    out = out_of(capsys)
    assert "8 files put back" in out and "1 could not be put back" in out
    assert "no longer where tidyshots put it" in out
    assert (b / "IMG_4821.PNG").exists()

    assert cli.main(["undo"]) == 0        # A is reachable
    assert snapshot(a) == before_a
    assert "1 file from a more recent run still cannot be put back" in out_of(capsys)

    # The deleted file stays on record (it may only be on an unplugged drive) ...
    assert cli.main(["undo"]) == 1
    out = out_of(capsys)
    assert "Nothing was put back" in out and "undo --skip-missing" in out
    journals = sorted((store.journal_dir()).glob("*.json"))
    newest = json.loads(journals[-1].read_text())
    assert newest["undone"] is False
    assert [m["state"] for m in newest["moves"]].count("moved") == 1

    # ... until the user says to stop keeping track of it.
    assert cli.main(["undo", "--skip-missing"]) == 0
    assert "no longer kept track of" in out_of(capsys)
    newest = json.loads(journals[-1].read_text())
    assert newest["undone"] is True
    assert [m["state"] for m in newest["moves"]].count("dropped") == 1
    assert cli.main(["undo"]) == 1
    assert "nothing to undo" in out_of(capsys)


def test_truncated_journal_is_refused_whole(pile, capsys):
    """A record that was cut short cannot be checked, so none of it is acted on."""
    cli.main([str(pile), "--apply"])
    tidied = snapshot(pile)
    journal = next(store.journal_dir().glob("*.json"))
    text = journal.read_text()
    journal.write_text(text[: text.rindex('"from"') - 10])   # cut off mid-way through the list
    capsys.readouterr()
    assert cli.main(["undo"]) == 1
    out = out_of(capsys)
    assert "record of a run is damaged" in out and "Nothing was moved, removed or changed" in out
    assert "drag them back by hand" in out and '"from"' in out      # the manual way back
    assert snapshot(pile) == tidied
    assert len(list(store.journal_dir().glob("*.damaged*"))) == 1


@pytest.mark.parametrize("content", [
    "", "{", "not json at all", '{"moves": "oops", "undone": false}',
    '{"moves": [1, 2, {"from": 5}], "undone": false}', "[]",
])
def test_unreadable_journal_is_reported_and_set_aside(pile, tmp_path, capsys, content):
    a, b = two_piles(pile, tmp_path)
    before_a = snapshot(a)
    cli.main([str(a), "--apply"])
    cli.main([str(b), "--apply"])
    newest = sorted(store.journal_dir().glob("*.json"))[-1]
    newest.write_text(content)
    capsys.readouterr()

    assert cli.main(["undo"]) == 1                       # a clear message, no traceback
    out = out_of(capsys)
    assert "record of a run is damaged" in out and "Nothing was moved, removed" in out
    assert not newest.exists()
    assert len(list(store.journal_dir().glob("*.damaged*"))) == 1   # kept, not deleted
    assert (b / "Screenshots").is_dir()                  # B's files stay where they are

    assert cli.main(["undo"]) == 0                       # the run before is reachable
    assert snapshot(a) == before_a


def test_journals_are_written_in_one_step(pile):
    cli.main([str(pile), "--apply"])
    assert not list(store.journal_dir().glob("*.tmp"))
    cli.main(["undo"])
    assert not list(store.journal_dir().glob("*.tmp"))
    data = json.loads(next(store.journal_dir().glob("*.json")).read_text())
    assert data["undone"] is True
    assert {m["state"] for m in data["moves"]} == {"restored"}


def test_undo_after_a_killed_apply_keeps_the_search_index(pile, capsys):
    cli.main([str(pile)])                                # preview: text is saved
    index = store.Index()
    rows_before = index.count()
    result = core.scan(pile)
    core.read_all(result.shots, "fake", fake_reader, index)
    moves = core.build_plan(result.shots, pile / "Screenshots")
    core.apply_plan(moves, pile, index)
    index.db.rollback()
    # A killed run never saved its index updates: put the old paths back to mimic that.
    for move in moves:
        index.db.execute("UPDATE shots SET path=? WHERE path=?",
                         (str(move.shot.path), str(move.dest)))
    index.db.commit()
    index.close()

    assert cli.main(["undo"]) == 0
    index = store.Index()
    assert index.count() == rows_before == 9
    index.close()
    capsys.readouterr()
    assert cli.main(["find", "sunflower"]) == 0
    assert "IMG_4821.PNG" in out_of(capsys)


# --------------------------------------------------- what counts as a screenshot

def test_screen_sized_photo_without_text_is_left_alone(tmp_path, monkeypatch, capsys):
    from tidyshots import ocr

    folder = tmp_path / "pics"
    folder.mkdir()
    Image.new("RGB", (1920, 1080), "#4a6fa5").save(folder / "wallpaper.png")
    Image.new("RGB", (1170, 2532), "white").save(folder / "IMG_0007.PNG")
    Image.new("RGB", (1170, 2532), "white").save(folder / "Screenshot 2026-01-01 at 10.00.00.png")
    readers = {"IMG_0007.PNG": [Line("Boarding Pass", 0.1, 0.1, 0.5, 0.03)]}
    monkeypatch.setattr(ocr, "_pick", lambda name=None: ("fake", lambda p: readers.get(p.name, [])))
    before = snapshot(folder)

    assert cli.main([str(folder), "--apply"]) == 0
    out = out_of(capsys)
    assert (folder / "wallpaper.png").exists()           # no text, no screenshot name: untouched
    assert not (folder / "IMG_0007.PNG").exists()        # has text: a real screenshot
    assert not (folder / "Screenshot 2026-01-01 at 10.00.00.png").exists()  # named as one
    assert "1 other picture left alone" in out
    cli.main(["undo"])
    assert snapshot(folder) == before


def test_only_blank_guesses_means_no_screenshots(tmp_path, monkeypatch, capsys):
    from tidyshots import ocr

    folder = tmp_path / "pics"
    folder.mkdir()
    Image.new("RGB", (1920, 1080), "black").save(folder / "photo.png")
    monkeypatch.setattr(ocr, "_pick", lambda name=None: ("fake", lambda p: []))
    assert cli.main([str(folder), "--apply"]) == 1
    assert "No screenshots found" in out_of(capsys)
    assert (folder / "photo.png").exists()
    assert cli.main([str(folder), "--apply", "--all"]) == 0     # the user can still insist


def test_corrupt_image_is_mentioned(tmp_path, capsys):
    folder = tmp_path / "pics"
    folder.mkdir()
    (folder / "Screenshot 2026-01-01 at 10.00.00.png").write_bytes(b"this is not a picture")
    assert cli.main([str(folder)]) == 1
    out = out_of(capsys)
    assert "No screenshots found" in out and "1 image file here could not be opened" in out


# ----------------------------------------------------------------- messages

@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs file permissions")
def test_read_only_folder_fails_clearly(pile, capsys):
    before = snapshot(pile)
    os.chmod(pile, 0o555)
    try:
        code = cli.main([str(pile), "--apply"])
        out = out_of(capsys)
    finally:
        os.chmod(pile, 0o755)
    assert code == 1
    assert "Nothing was moved" in out and "would not allow it" in out
    assert "Errno" not in out and "Done." not in out and "tidyshots undo" not in out
    assert not list(store.journal_dir().glob("*.json"))          # nothing to undo
    after = snapshot(pile)
    after["."] = before["."]
    assert after == before


def test_preview_suggests_the_same_options(tmp_path, pile, capsys):
    sub = pile / "older"
    sub.mkdir()
    (pile / "IMG_4821.PNG").rename(sub / "IMG_4821.PNG")
    out_dir = tmp_path / "Sorted"
    cli.main([str(pile), "--recursive", "--all", "--into", str(out_dir)])
    out = out_of(capsys)
    assert "--recursive" in out.split("To do it:")[1]
    tail = out.split("To do it:")[1]
    assert "--all" in tail and "--into" in tail and tail.rstrip().endswith("--apply")


def test_paths_in_suggestions_can_be_pasted(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert cli._arg(tmp_path / "Desktop") == "~/Desktop"
    assert cli._arg(tmp_path / "My Pictures") == '~/"My Pictures"'


# ------------------------------------------------------------------- privacy

@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_saved_data_is_owner_only(pile, private_home):
    cli.main([str(pile), "--apply"])
    mode = lambda p: stat.S_IMODE(p.stat().st_mode)
    assert mode(private_home) == 0o700
    assert mode(private_home / "journal") == 0o700
    assert mode(private_home / "index.db") == 0o600
    assert all(mode(p) == 0o600 for p in (private_home / "journal").iterdir())


def test_forget_all_leaves_nothing_behind(pile, private_home, capsys):
    cli.main([str(pile), "--apply"])
    tidy = snapshot(pile)
    capsys.readouterr()
    assert cli.main(["forget"]) == 0
    assert "undo history is kept" in out_of(capsys)
    assert list((private_home / "journal").glob("*.json"))
    assert cli.main(["forget", "--all"]) == 0
    out = out_of(capsys)
    assert not private_home.exists()
    assert "can no longer be undone" in out
    assert snapshot(pile) == tidy                       # screenshots untouched


# ------------------------------------------------------------------ accuracy

def test_macos_alert_is_an_error_not_a_meme():
    lines = [L("The disk was not ejected properly.", 0.2, 0.2, 0.09),
             L("Eject “Backup SSD” before disconnecting it.", 0.2, 0.45, 0.05),
             L("OK", 0.8, 0.8, 0.05)]
    a = describe(lines)
    assert (a.category, a.stem) == ("Errors", "Error The disk was not ejected properly")


def test_browser_error_page():
    lines = [L("intranet.example.test/reports", 0.1, 0.06, 0.02),
             L("This site can’t be reached", 0.2, 0.28, 0.045),
             L("intranet.example.test took too long to respond.", 0.2, 0.37),
             L("ERR_CONNECTION_TIMED_OUT", 0.2, 0.5), L("Reload", 0.2, 0.6)]
    a = describe(lines)
    assert a.category == "Errors" and "This site can’t be reached" in a.stem


def test_traceback_is_named_after_the_exception():
    lines = [L("Traceback (most recent call last):", 0.02, 0.1),
             L('File "report.py", line 42, in <module>', 0.03, 0.14),
             L("KeyError: 'amount'", 0.02, 0.3)]
    assert describe(lines).stem == "Error KeyError 'amount'"


@pytest.mark.parametrize("row,expected", [
    ("97,46 €", "€97.46"), ("1.234,56 €", "€1,234.56"), ("€ 12,50", "€12.50"),
    ("EUR 8,67", ""), ("8,67 EUR", "€8.67"), ("$1,234.50", "$1,234.50"),
    ("14,720円", "¥14,720"), ("£20.81", "£20.81"), ("23.40 USD", "$23.40"),
])
def test_amount_formats(row, expected):
    assert find_total([L("Total", 0.1, 0.5), L(row, 0.7, 0.5)]) == expected


def test_discounts_are_not_mistaken_for_the_total():
    lines = [L("Discount", 0.1, 0.4), L("-112,54 €", 0.7, 0.4),
             L("Gesamt", 0.1, 0.5), L("97,46 €", 0.7, 0.5)]
    assert find_total(lines) == "€97.46"


def test_german_receipt():
    lines = [L("Bäckerei Hoffmann", 0.07, 0.09, 0.04), L("Rechnung Nr. 2291", 0.07, 0.17),
             L("Zwischensumme", 0.07, 0.4), L("8,10 €", 0.8, 0.4),
             L("MwSt. 7%", 0.07, 0.44), L("0,57 €", 0.8, 0.44),
             L("Gesamt", 0.07, 0.5, 0.03), L("8,67 €", 0.78, 0.5, 0.03)]
    a = describe(lines)
    assert (a.category, a.stem) == ("Receipts", "Bäckerei Hoffmann receipt €8.67")


def test_settings_screens():
    main = [L("Settings", 0.06, 0.1, 0.035), L("• Airplane Mode", 0.07, 0.18, 0.03),
            L("• Wi-Fi", 0.07, 0.24, 0.03), L("• Bluetooth", 0.07, 0.3, 0.03),
            L("• Notifications", 0.07, 0.36, 0.03)]
    assert (describe(main).category, describe(main).stem) == ("Settings", "Settings")
    wifi = [L("‹ Settings", 0.05, 0.07, 0.022), L("Wi-Fi", 0.06, 0.11, 0.031),
            L("• Wi-Fi", 0.07, 0.18, 0.029), L("• HomeNet", 0.07, 0.24, 0.032),
            L("• CoffeeShop Guest", 0.07, 0.29, 0.029)]
    assert (describe(wifi).category, describe(wifi).stem) == ("Settings", "Settings Wi-Fi")


def test_bullets_and_glyphs_are_stripped_from_titles():
    assert tidy_title("• Wi-Fi") == "Wi-Fi"
    assert tidy_title("‹ Back to results ›") == "Back to results"
    assert tidy_title("# design-team") == "# design-team"
    lines = [L("• Weekly planner", 0.1, 0.1, 0.035)] + [
        L(f"row number {i}", 0.1, 0.3 + i * 0.05) for i in range(6)]
    assert describe(lines).stem == "Weekly planner"


def test_japanese_booking_is_a_ticket_and_can_be_searched(tmp_path):
    lines = [L("えきねっと", 0.1, 0.12, 0.026), L("新幹線 予約内容", 0.1, 0.15, 0.02),
             L("東京", 0.10, 0.23, 0.05, w=0.2), L("新大阪", 0.65, 0.23, 0.05, w=0.25),
             L("列車", 0.1, 0.35), L("号車", 0.54, 0.35), L("座席", 0.1, 0.44),
             L("料金", 0.54, 0.44), L("14,720円", 0.54, 0.47), L("予約番号 E7741", 0.1, 0.63)]
    a = describe(lines)
    assert (a.category, a.stem) == ("Tickets", "Ticket 東京 to 新大阪")

    index = store.Index(tmp_path / "i.db")
    index.put(tmp_path / "a.png", 1, 1, "fake", [l.to_list() for l in lines], "", a.category,
              a.stem, "2026-03-12")
    index.put(tmp_path / "b.png", 1, 1, "fake", [["のぞみ 新 幹 線", 0, 0, 0, 0]], "", "Other", "x", "")
    assert [r["path"] for r in index.search(["新幹線"])] == [str(tmp_path / "a.png"),
                                                           str(tmp_path / "b.png")]
    assert len(index.search(["予約番号"])) == 1 and not index.search(["飛行機"])
    index.close()


def test_names_keep_brand_capitals():
    lines = [L("Dad", 0.13, 0.07, 0.03), L("on my way", 0.08, 0.2, w=0.3),
             L("ok!", 0.75, 0.27, w=0.15), L("see you soon", 0.08, 0.34, w=0.3),
             L("yep", 0.75, 0.41, w=0.15), L("iMessage", 0.08, 0.93)]
    assert describe(lines).stem == "iMessage chat with Dad"
