"""Plan, apply, undo and find, using a pretend text reader so they run anywhere."""

import json
import os
import time

import pytest

from tidyshots import cli, core, ocr
from tidyshots.ocr import Line

from conftest import snapshot

SCRIPT = {
    "Screenshot_20260314-184502.png": [("Uber", 0.08, 0.1, 0.04), ("Total $23.40", 0.07, 0.5, 0.03),
                                       ("Subtotal $21.40", 0.07, 0.4, 0.02)],
    "Screenshot_20260314-184510.png": [("Uber", 0.08, 0.1, 0.04), ("Total $23.40", 0.07, 0.5, 0.03),
                                       ("Subtotal $21.40", 0.07, 0.4, 0.02)],
    "IMG_4821.PNG": [("the wifi password is sunflower-4242", 0.1, 0.4, 0.02)],
}


def fake_reader(path):
    rows = SCRIPT.get(path.name, [(f"Notes about {path.stem[:12]}", 0.1, 0.1, 0.03)])
    return [Line(t, x, y, 0.5, h) for t, x, y, h in rows]


@pytest.fixture(autouse=True)
def pretend_reader(monkeypatch):
    monkeypatch.setattr(ocr, "_pick", lambda name=None: ("fake", fake_reader))


def test_preview_changes_nothing(pile, capsys):
    before = snapshot(pile)
    assert cli.main([str(pile)]) == 0
    assert snapshot(pile) == before
    out = capsys.readouterr().out
    assert "Nothing has been changed" in out
    assert "2026-03-14 18.45 Uber receipt.png" in out


def test_apply_then_undo_restores_the_folder_exactly(pile, private_home):
    before = snapshot(pile)
    assert cli.main([str(pile), "--apply"]) == 0

    after = snapshot(pile)
    assert after != before
    assert "holiday-photo.jpg" in after and "notes.txt" in after       # left alone
    assert not (pile / "IMG_4821.PNG").exists()
    receipts = sorted(p.name for p in (pile / "Screenshots" / "Receipts").iterdir())
    assert receipts == ["2026-03-14 18.45 Uber receipt (2).png",
                        "2026-03-14 18.45 Uber receipt.png"]              # name collision
    # Nothing was lost or altered: same contents and same dates, new places.
    files = lambda snap: sorted(v[1:] for v in snap.values() if v[0] == "file")
    assert files(after) == files(before)

    journals = list((private_home / "journal").glob("*.json"))
    assert len(journals) == 1
    assert len(json.loads(journals[0].read_text())["moves"]) == 9

    assert cli.main(["undo"]) == 0
    assert snapshot(pile) == before          # names, places, contents, dates, folder dates
    assert cli.main(["undo"]) == 1           # nothing left to undo


def test_capture_date_is_kept_on_the_file(pile):
    original = (pile / "IMG_4821.PNG").stat().st_mtime_ns
    cli.main([str(pile), "--apply"])
    moved = list((pile / "Screenshots").rglob("2026-02-27*"))
    assert len(moved) == 1                   # date in the name came from the file's own date
    assert moved[0].stat().st_mtime_ns == original


def test_existing_files_are_never_overwritten(pile):
    target = pile / "Screenshots" / "Receipts"
    target.mkdir(parents=True)
    mine = target / "2026-03-14 18.45 Uber receipt.png"
    mine.write_text("my own file")
    before = snapshot(pile)
    cli.main([str(pile), "--apply"])
    assert mine.read_text() == "my own file"
    names = sorted(p.name for p in target.iterdir())
    assert names == ["2026-03-14 18.45 Uber receipt (2).png",
                     "2026-03-14 18.45 Uber receipt (3).png",
                     "2026-03-14 18.45 Uber receipt.png"]
    cli.main(["undo"])
    assert snapshot(pile) == before          # the folders that were already there stay


def test_running_twice_does_not_refile_tidied_screenshots(pile, capsys):
    cli.main([str(pile), "--apply"])
    first = snapshot(pile)
    assert cli.main([str(pile), "--apply"]) == 1     # nothing left to tidy
    assert snapshot(pile) == first
    assert "No screenshots found" in capsys.readouterr().out


def test_undo_never_overwrites_a_newer_file(pile, capsys):
    cli.main([str(pile), "--apply"])
    (pile / "IMG_4821.PNG").write_text("someone made a new file with the old name")
    assert cli.main(["undo"]) == 1
    assert (pile / "IMG_4821.PNG").read_text().startswith("someone")
    kept = list((pile / "Screenshots" / "Other").glob("2026-02-27*"))
    assert len(kept) == 1 and kept[0].stat().st_size > 1000      # the screenshot is safe
    out = " ".join(capsys.readouterr().out.split())
    assert "could not be put back" in out and "another file now has that name" in out
    assert (pile / "Screenshot (14).png").exists()                # the others went back


def test_find_follows_files_through_apply_and_undo(pile, capsys):
    cli.main([str(pile)])
    capsys.readouterr()
    assert cli.main(["find", "wifi password"]) == 0
    assert "IMG_4821.PNG" in capsys.readouterr().out

    cli.main([str(pile), "--apply"])
    capsys.readouterr()
    assert cli.main(["find", "wifi", "password"]) == 0
    out = capsys.readouterr().out
    assert "2026-02-27" in out and "sunflower-4242" in out and "IMG_4821.PNG" not in out

    cli.main(["undo"])
    capsys.readouterr()
    cli.main(["find", "sunflower"])
    assert "IMG_4821.PNG" in capsys.readouterr().out
    assert cli.main(["find", "zebra crossing"]) == 1


def test_no_index_flag_and_forget(pile, private_home):
    cli.main([str(pile), "--no-index"])
    assert not (private_home / "index.db").exists()
    cli.main([str(pile)])
    assert (private_home / "index.db").exists()
    assert cli.main(["forget"]) == 0
    assert not (private_home / "index.db").exists()
    assert (pile / "IMG_4821.PNG").exists()


def test_duplicates_are_reported_not_touched(pile, capsys):
    before = snapshot(pile)
    assert cli.main(["dupes", str(pile)]) == 0
    out = capsys.readouterr().out
    assert "Screenshot_20260314-184502.png" in out and "Screenshot_20260314-184510.png" in out
    assert "never deletes" in out
    assert snapshot(pile) == before


def test_friendly_errors(tmp_path, capsys):
    assert cli.main([str(tmp_path / "missing")]) == 1
    assert "There is no folder" in capsys.readouterr().out
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cli.main([str(empty)]) == 1
    assert "No screenshots found" in capsys.readouterr().out
    assert cli.main(["undo"]) == 1
    assert "nothing to undo" in capsys.readouterr().out
    assert cli.main(["find", "anything"]) == 1
    assert cli.main(["--no-such-option"]) == 2


def test_into_puts_the_tidy_folders_elsewhere(pile, tmp_path):
    out = tmp_path / "Sorted"
    before = snapshot(pile)
    cli.main([str(pile), "--apply", "--into", str(out)])
    assert (out / "Receipts").is_dir() and not (pile / "Screenshots").exists()
    cli.main(["undo"])
    assert snapshot(pile) == before and not out.exists()


def test_plan_names_are_unique(pile):
    result = core.scan(pile)
    core.read_all(result.shots, "fake", fake_reader, None)
    moves = core.build_plan(result.shots, pile / "Screenshots")
    assert len({str(m.dest).casefold() for m in moves}) == len(moves) == 9


def test_second_run_reuses_saved_text(pile):
    from tidyshots.store import Index

    index = Index()
    first = core.scan(pile)
    core.read_all(first.shots, "fake", fake_reader, index)

    def must_not_read(path):
        raise AssertionError(f"read {path.name} again")

    again = core.scan(pile)
    core.read_all(again.shots, "fake", must_not_read, index)
    index.close()
    assert [s.analysis.stem for s in again.shots] == [s.analysis.stem for s in first.shots]
    assert not any(s.error for s in again.shots)


def test_interrupted_read_keeps_what_was_done(pile):
    from tidyshots.store import Index

    seen = []

    def stops_halfway(path):
        if len(seen) >= 4:
            time.sleep(0.5)          # let the finished ones be saved first
            raise KeyboardInterrupt
        seen.append(path.name)
        return fake_reader(path)

    index = Index()
    with pytest.raises(KeyboardInterrupt):
        core.read_all(core.scan(pile).shots, "fake", stops_halfway, index)
    assert index.count() >= 1            # finished screenshots were saved
    index.close()
