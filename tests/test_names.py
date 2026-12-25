"""What a file name may say by default: the kind of screen, a known app, the date and time."""

import json
import os
import subprocess
import sys

import pytest

from tidyshots import cli, core, detect, store
from tidyshots.analyze import analyze, plain_heading
from tidyshots.ocr import Line
from tidyshots.words import is_common

from conftest import snapshot
from test_moves import fake_reader, pretend_reader  # noqa: F401  (autouse fixture)


def screen(*rows, big=0):
    """Lines down the left of a screen, top to bottom. ``big`` is the row drawn largest."""
    return [Line(text, 0.05, 0.05 + 0.07 * i, min(0.85, len(text) * 0.015),
                 0.05 if i == big else 0.025) for i, text in enumerate(rows)]


def chat(*rows):
    lines = [Line(rows[0], 0.34, 0.06, 0.34, 0.023)]
    for i, text in enumerate(rows[1:]):
        left = i % 2 == 0
        lines.append(Line(text, 0.07 if left else 0.5, 0.16 + 0.07 * i, 0.4, 0.02))
    return lines


def out_of(capsys):
    return " ".join(capsys.readouterr().out.split())


# Each: what is on the screen, the folder and name it gets, words that must not be in the name.
PRIVATE = [
    ("wifi key under a label",
     screen("Share network", "HomeNet", "Security key", "sunflowergarden", "Scan the QR code to join", big=3),
     "Other", "Wi-Fi settings", ["sunflower", "HomeNet"]),
    ("wifi card",
     screen("Guest Wi-Fi", "Network", "CafeLumen", "Key", "oatmilklatte", "Scan to join", big=4),
     "Other", "Wi-Fi settings", ["oatmilk", "Lumen"]),
    ("contact card",
     screen("Dana Kowalski", "mobile", "+1 (415) 555-0132", "home", "(510) 555-0198", "email",
            "dana.k@example.com"),
     "Other", "Contact", ["Dana", "Kowalski", "555"]),
    ("payslip",
     screen("Acme Corp", "Payslip - February 2026", "Employee: Dana Kowalski", "Gross pay $6,000.00",
            "Federal tax $1,102.14", "Net pay $4,212.33", "Total $4,212.33"),
     "Other", "Payslip", ["Acme", "6,000", "4,212", "Dana"]),
    ("bank balance",
     screen("Chase", "Total Checking (...4521)", "$3,204.11", "Available balance",
            "Mar 2 Zelle to Maya Chen -$500.00", "Mar 1 Payroll Acme Corp +$4,212.33", big=2),
     "Other", "Bank screen", ["Zelle", "4,212", "3,204", "Maya", "Chase"]),
    ("medicine reminder",
     screen("Reminders", "Take Lexapro 10mg", "Every day at 8:00", "Refill before Friday", big=1),
     "Other", "Health screen", ["Lexapro", "10mg", "Take"]),
    ("test result with no heading words",
     screen("Everlywell", "Herpes Simplex 2", "Reactive", "Talk to a doctor about next steps", big=2),
     "Other", "Health screen", ["Reactive", "Herpes", "Everlywell"]),
    ("card with only a name and a number",
     screen("Dana M Kowalski", "078-05-1120", "This number has been established for"),
     "Other", "Screenshot", ["Dana", "Kowalski", "078"]),
    ("letter",
     screen("Dear Ms Kowalski,", "Thank you for coming to the open day on 3 March, and for your",
            "kind words about the new building. We have passed them on to the",
            "whole team, who were very glad to hear them and send their thanks.",
            "The next open day is on 12 June and you would be most welcome.", big=9),
     None, None, ["Kowalski", "Dear"]),
    ("sign-in error that repeats the password",
     screen("Sign-in failed", "The password hunter2 is incorrect for user jsmith", "OK"),
     None, None, ["hunter2", "jsmith", "Sign-in"]),
    ("door code in a note",
     screen("Notes", "Garage door", "7741#", "don't forget again", big=1),
     "Other", "Notes", ["Garage", "7741"]),
    ("licence key",
     screen("Thanks for buying Sketchpad Pro", "Your licence", "KQWRT-MZPLX-BNVCD-HJGFS"),
     "Other", "Screenshot", ["Sketchpad", "KQWRT"]),
    ("security answers",
     screen("Security questions", "What was your first pet's name?", "Biscuit", "Rotterdam"),
     "Other", "Screenshot", ["Biscuit", "Rotterdam"]),
    ("username",
     screen("Your account", "Signed in as", "dkowalski1990", "Member since 2019"),
     "Other", "Screenshot", ["dkowalski", "1990"]),
]


@pytest.mark.parametrize("label,lines,folder,name,never", PRIVATE, ids=[p[0] for p in PRIVATE])
def test_default_name_has_nothing_private_in_it(label, lines, folder, name, never):
    result = analyze(lines)
    if folder:
        assert (result.category, result.stem) == (folder, name)
    assert result.category != "Receipts"                 # a payslip or balance is not a receipt
    for word in never:
        assert word.lower() not in result.stem.lower()
    assert "$" not in result.stem and not any(ch.isdigit() for ch in result.stem)


def test_chat_is_named_chat_whoever_it_is_with():
    lines = chat("Maya Chen", "are we still on for friday?", "yes! 7pm at the usual place",
                 "the wifi password is sunflower-4242", "thanks", "see you then")
    assert (analyze(lines).category, analyze(lines).stem) == ("Chats", "Chat")
    with_app = [Line("iMessage", 0.4, 0.02, 0.2, 0.012)] + lines
    assert analyze(with_app).stem == "iMessage chat"
    assert analyze(with_app, descriptive=True).stem == "iMessage chat with Maya Chen"


def test_receipt_default_name_has_the_shop_from_the_list_and_no_amount():
    rows = ["Uber", "Thanks for riding, Dana", "Trip fare $18.20", "Tip $3.00", "Total $23.40",
            "Visa ending 4521"]
    lines = [Line(t, 0.08, 0.05 + 0.08 * i, 0.5, 0.03) for i, t in enumerate(rows)]
    assert (analyze(lines).category, analyze(lines).stem) == ("Receipts", "Uber receipt")
    unknown = [Line("Tartine Bakery", 0.08, 0.05, 0.5, 0.03)] + lines[2:]
    assert analyze(unknown).stem == "Receipt"            # a shop not on the list is not named
    assert analyze(lines, descriptive=True).stem == "Uber receipt $23.40"


@pytest.mark.parametrize("rows,name", [
    (["Release notes", "Faster startup", "Fixed a crash when exporting"], "Release notes"),
    (["Banana Bread", "3 ripe bananas", "2 cups flour"], "Banana Bread"),
    (["March 2026", "Mon Tue Wed Thu Fri", "Team lunch"], "March 2026"),
    (["Python 3.12 release highlights", "Better error messages"], "Python 3.12 release highlights"),
    (["Julia Evans", "@b0rk", "some thoughts on debugging"], "Screenshot"),
    (["Q3 Roadmap", "Launch the new editor"], "Screenshot"),
    (["Room 2104 booking confirmed", "Harbor View Hotel"], "Screenshot"),
    (["Weekly planner", "Password: hunter2"], "Passwords screen"),
])
def test_heading_is_used_only_when_every_word_is_an_everyday_word(rows, name):
    result = analyze(screen(*rows))
    assert (result.category, result.stem) == ("Other", name)


def test_heading_is_the_top_line_never_a_value_further_down():
    lines = screen("Everlywell", "Not detected", "Thank you", big=1)
    assert plain_heading(lines) == ""                    # "Everlywell" is not an everyday word
    assert plain_heading(screen("Weekly summary", "Dana Kowalski", big=1)) == "Weekly summary"


@pytest.mark.parametrize("label", ["Key", "Password", "Passphrase", "Code", "PIN", "Secret", "Token",
                                   "Balance", "Salary", "Result", "Diagnosis", "Dose"])
def test_a_screen_with_a_private_label_gets_no_heading(label):
    assert plain_heading(screen("Weekly summary", f"{label}", "something")) == ""


def test_everyday_word_list():
    for word in ["release", "Notes", "MEETING", "running", "cities", "don't", "stopped"]:
        assert is_common(word)
    for word in ["Kowalski", "Maya", "Lexapro", "sunflowergarden", "hunter2", "password", "token",
                 "balance", "salary", "result", "diagnosis", "reactive", "positive", "pregnant"]:
        assert not is_common(word)


def test_folders_never_named_from_their_text():
    settings = [Line("Settings", 0.05, 0.05, 0.3, 0.04)] + [
        Line(t, 0.05, 0.15 + 0.06 * i, 0.3, 0.02)
        for i, t in enumerate(["Wi-Fi", "Bluetooth", "Notifications", "General", "Display"])]
    result = analyze(settings)
    assert result.category == "Settings" and result.stem == "Settings"


# ------------------------------------------------- the same name everywhere

def test_plan_file_journal_and_index_all_hold_the_default_name(pile, capsys):
    """The pretend reader shows a wifi password in IMG_4821.PNG and a $23.40 receipt."""
    assert cli.main([str(pile), "--full"]) == 0
    plan = out_of(capsys)
    assert cli.main([str(pile), "--apply"]) == 0
    files = " ".join(p.name for p in (pile / "Screenshots").rglob("*"))
    journal = next(store.journal_dir().glob("*.json")).read_text()
    index = store.Index()
    names = " ".join(row[0] for row in index.db.execute("SELECT name FROM shots"))
    index.close()
    new_names = " ".join(os.path.basename(e["to"]) for e in json.loads(journal)["moves"])
    for where in (plan.split("Nothing has been changed")[0].replace("IMG_4821", ""), files,
                  new_names, names):
        for private in ("23.40", "$", "sunflower", "4242", "password"):
            assert private not in where
    assert "18.45 Uber receipt.png" in files and "Wi-Fi settings.png" in files


def test_descriptive_names_are_opt_in_and_warned_about(pile, capsys):
    assert cli.main(["--help"]) == 0
    text = out_of(capsys)
    assert "--descriptive-names" in text and "people's names, amounts" in text
    assert cli.main([str(pile), "--descriptive-names", "--apply"]) == 0
    files = " ".join(p.name for p in (pile / "Screenshots").rglob("*"))
    assert "Uber receipt $23.40.png" in files and "18.45" not in files


def test_index_name_follows_the_naming_setting(pile):
    cli.main([str(pile), "--descriptive-names"])
    cli.main([str(pile)])                                # the default again: cached text, new names
    index = store.Index()
    names = [row[0] for row in index.db.execute("SELECT name FROM shots")]
    index.close()
    assert "Uber receipt" in names and not [n for n in names if "$" in n]


# ------------------------------------------------------------- date and time

@pytest.mark.parametrize("name,expected", [
    ("Screenshot 2026-03-14 at 9.41.22 AM.png", (9, 41)),
    ("Screenshot 2026-03-14 at 9.41.22 PM.png", (21, 41)),
    ("Screenshot 2026-03-14 at 12.05.00 AM.png", (0, 5)),
    ("Screen Shot 2025-11-02 at 14.03.10.png", (14, 3)),
    ("Screenshot_20260314-184502.png", (18, 45)),
    ("Screenshot_2026-02-10-08-15-33-412_com.miui.home.jpg", (8, 15)),
    ("Screenshot from 2026-04-01 07-12-55.png", (7, 12)),
    ("Screenshot 2026-01-09 183045.png", (18, 30)),
    ("Screenshot 2026-01-09.png", (0, 0)),
    ("Screenshot 2026-01-09 (2).png", (0, 0)),
])
def test_time_of_day_is_read_from_the_filename(name, expected):
    when = detect.when_from_name(name)
    assert (when.hour, when.minute) == expected


def test_name_with_a_date_and_no_time_gets_no_made_up_time(tmp_path):
    from PIL import Image
    folder = tmp_path / "shots"
    folder.mkdir()
    Image.new("RGB", (1170, 2532), "white").save(folder / "Screenshot 2026-03-11.png")
    result = core.scan(folder)
    core.read_all(result.shots, "fake", lambda p: screen("Release notes", "Faster startup"), None)
    assert core.build_plan(result.shots, folder / "S")[0].dest.name == "2026-03-11 Release notes.png"


# ----------------------------------------------------------- the signing key

@pytest.mark.parametrize("content", [b"", b"short"])
def test_empty_or_short_key_stops_apply_cleanly(pile, capsys, content):
    store.data_dir()
    (store.data_dir() / "key").write_bytes(content)
    before = snapshot(pile)
    assert cli.main([str(pile), "--apply"]) == 1
    text = out_of(capsys)
    assert "signing key file is empty or damaged" in text and "Traceback" not in text
    assert "forget --all" in text
    assert snapshot(pile) == before                      # no file moved, no folder made
    assert not list(store.journal_dir().glob("*.json"))


def test_key_appears_whole_or_not_at_all(private_home, monkeypatch):
    seen = []
    real_link = os.link

    def link(src, dst, **kw):
        seen.append((os.path.getsize(src), os.path.exists(dst)))
        return real_link(src, dst, **kw)
    monkeypatch.setattr(os, "link", link)
    key = store.secret_key()
    assert seen == [(32, False)]                         # written in full before it had its name
    assert sorted(p.name for p in private_home.iterdir() if p.name.startswith("key")) == ["key"]
    assert store.secret_key() == key


KEY_RACE = """
import sys
sys.path.insert(0, {src!r})
from tidyshots import store
sys.stdout.write(store.secret_key().hex())
"""


def test_many_first_runs_agree_on_one_key(tmp_path):
    src = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src")
    for attempt in range(3):
        home = tmp_path / f"home{attempt}"
        env = dict(os.environ, TIDYSHOTS_HOME=str(home))
        procs = [subprocess.Popen([sys.executable, "-c", KEY_RACE.format(src=src)], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for _ in range(12)]
        results = [p.communicate() for p in procs]
        assert all(err == "" for _, err in results), results
        assert len({out for out, _ in results}) == 1 and len(results[0][0]) == 64


def test_reader_waits_for_a_key_that_is_still_being_written(private_home):
    import threading
    store.data_dir()
    path = private_home / "key"
    path.write_bytes(b"")                                # as an older version left it mid-write
    threading.Timer(0.2, lambda: path.write_bytes(b"k" * 32)).start()
    assert store.secret_key() == b"k" * 32


# ------------------------------------------------------------ empty folders

def test_no_folder_is_made_when_nothing_can_be_moved(pile, monkeypatch, capsys):
    def refuse(src, dst, part=""):
        raise PermissionError(13, "Permission denied", str(src))
    monkeypatch.setattr(core, "move_no_replace", refuse)
    before = snapshot(pile)
    assert cli.main([str(pile), "--apply"]) == 1
    assert snapshot(pile) == before and not (pile / "Screenshots").exists()


def test_folders_are_journaled_before_they_are_made(pile, monkeypatch):
    seen = []

    def spy(src, dst, part=""):
        data = core.load_journal(next(store.journal_dir().glob("*.json")))[0]
        made = [d for d in data["created_dirs"] if os.path.isdir(d)]
        seen.append((len(data["created_dirs"]), len(made)))
        raise KeyboardInterrupt
    monkeypatch.setattr(core, "move_no_replace", spy)
    result = core.scan(pile)
    core.read_all(result.shots, "fake", fake_reader, None)
    with pytest.raises(KeyboardInterrupt):
        core.apply_plan(core.build_plan(result.shots, pile / "Screenshots"), pile, None)
    planned, made = seen[0]
    assert planned > made == 2                           # only the first file's two folders exist


@pytest.mark.parametrize("then", ["undo", "apply"])
def test_killed_before_the_first_move_leaves_no_empty_folders(pile, monkeypatch, then):
    before = snapshot(pile)

    def killed(src, dst, part=""):
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(core, "move_no_replace", killed)
        result = core.scan(pile)
        core.read_all(result.shots, "fake", fake_reader, None)
        with pytest.raises(KeyboardInterrupt):
            core.apply_plan(core.build_plan(result.shots, pile / "Screenshots"), pile, None)
    assert (pile / "Screenshots").is_dir()               # the first file's folder was made
    if then == "undo":
        assert cli.main(["undo"]) == 0
        assert snapshot(pile) == before
    else:
        with core.run_lock():
            core.settle_all()
        assert not (pile / "Screenshots").exists()
        assert not core.waiting_runs()


def test_undo_with_nothing_saved_makes_no_data_folder(private_home, capsys):
    assert cli.main(["undo"]) == 1
    assert "nothing to undo" in out_of(capsys) and not private_home.exists()
