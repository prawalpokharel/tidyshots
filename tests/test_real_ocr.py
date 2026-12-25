"""The whole thing with a real text reader on the drawn screenshots."""

import pytest

from tidyshots import cli, core, ocr

from conftest import needs_ocr, snapshot

EXPECTED = {
    "Screenshot_20260314-184502.png": ("Receipts", "2026-03-14 Uber receipt $23.40.png"),
    "Screenshot_20260314-184510.png": ("Receipts", "2026-03-14 Uber receipt $23.40 (2).png"),
    "IMG_4821.PNG": ("Chats", "2026-02-27 Chat with Maya Chen.png"),
    "Screenshot 2026-03-02 at 9.41.22 AM.png":
        ("Errors", "2026-03-02 Error Photo Booth quit unexpectedly.png"),
    "Screen Shot 2025-11-02 at 14.03.10.png": ("Code", "2025-11-02 Code parse_config.py.png"),
    "Screenshot_2026-02-10-08-15-33-412_com.google.android.apps.maps.jpg":
        ("Maps", "2026-02-10 Map Blue Bottle Coffee.jpg"),
    "Screenshot (14).png": ("Memes", "2026-01-20 Meme I'll organize my desktop tomorrow.png"),
    "Screenshot from 2026-04-01 07-12-55.png": ("Tickets", "2026-04-01 Ticket SFO to JFK.png"),
    "Screenshot 2026-01-09 183045.png":
        ("Documents", "2026-01-09 Doc Community Garden Meeting Notes.png"),
}


def _plan(folder, engine_name=None, descriptive=True):
    key, engine = ocr.get_engine(engine_name)
    result = core.scan(folder)
    core.read_all(result.shots, key, engine, None, descriptive=descriptive)
    return result, core.build_plan(result.shots, folder / "Screenshots")


@needs_ocr
def test_every_kind_lands_in_the_right_folder(rendered):
    result, moves = _plan(rendered)
    assert result.other_images == 1          # the holiday photo
    got = {m.shot.path.name: m.dest.parent.name for m in moves}
    assert got == {name: folder for name, (folder, _) in EXPECTED.items()}


@pytest.mark.skipif("vision" not in ocr.available_engines(), reason="needs Apple Vision")
def test_exact_names_with_apple_vision(rendered):
    _, moves = _plan(rendered, "vision")

    def loosely(name):       # a reader may or may not see the apostrophe in "I'll"
        return name.replace("'", "").replace("\u2019", "").lower()
    got = {m.shot.path.name: (m.dest.parent.name, loosely(m.dest.name)) for m in moves}
    assert got == {k: (folder, loosely(name)) for k, (folder, name) in EXPECTED.items()}


PLAIN = {
    "Screenshot_20260314-184502.png": "2026-03-14 18.45 Uber receipt.png",
    "Screenshot_20260314-184510.png": "2026-03-14 18.45 Uber receipt (2).png",
    "Screenshot 2026-03-02 at 9.41.22\u202fAM.png": "2026-03-02 09.41 Error.png",
    "Screen Shot 2025-11-02 at 14.03.10.png": "2025-11-02 14.03 Code.png",
    "Screenshot_2026-02-10-08-15-33-412_com.google.android.apps.maps.jpg": "2026-02-10 08.15 Map.jpg",
    "Screenshot from 2026-04-01 07-12-55.png": "2026-04-01 07.12 Ticket.png",
    "Screenshot 2026-01-09 183045.png":
        "2026-01-09 18.30 Doc Community Garden Meeting Notes.png",   # everyday words only
}


@pytest.mark.skipif("vision" not in ocr.available_engines(), reason="needs Apple Vision")
def test_default_names_say_only_what_kind_of_screen_it_is(rendered):
    _, moves = _plan(rendered, "vision", descriptive=False)
    got = {m.shot.path.name: m.dest.name for m in moves}
    chat, meme = got.pop("IMG_4821.PNG"), got.pop("Screenshot (14).png")
    assert got == PLAIN
    assert chat.endswith(" Chat.png") and meme.endswith(" Meme.png")
    for name in [chat, meme, *got.values()]:
        for word in ("Maya", "Chen", "23.40", "$", "parse_config", "Blue Bottle", "SFO", "organize"):
            assert word not in name


@pytest.mark.skipif("tesseract" not in ocr.available_engines(), reason="needs tesseract")
def test_tesseract_gives_the_same_folders(rendered):
    _, moves = _plan(rendered, "tesseract")
    got = {m.shot.path.name: m.dest.parent.name for m in moves}
    want = {name: folder for name, (folder, _) in EXPECTED.items()}
    # Tesseract garbles the caption drawn over a picture; without a readable,
    # centred caption the screenshot is filed under Other, not called a meme.
    meme = "Screenshot (14).png"
    assert got.pop(meme) in ("Memes", "Other") and want.pop(meme) == "Memes"
    assert got == want


@pytest.mark.skipif("rapidocr" not in ocr.available_engines(), reason="needs rapidocr")
def test_rapidocr_gives_the_same_folders(rendered):
    _, moves = _plan(rendered, "rapidocr")
    got = {m.shot.path.name: m.dest.parent.name for m in moves}
    assert got == {name: folder for name, (folder, _) in EXPECTED.items()}


@needs_ocr
def test_real_apply_find_undo_round_trip(pile, capsys):
    before = snapshot(pile)
    assert cli.main([str(pile), "--apply"]) == 0
    assert (pile / "Screenshots" / "Receipts").is_dir()
    capsys.readouterr()
    assert cli.main(["find", "wifi password"]) == 0
    assert "Chats" in capsys.readouterr().out
    assert cli.main(["undo"]) == 0
    assert snapshot(pile) == before


@needs_ocr
def test_near_duplicates_found_by_look(rendered):
    result, _ = _plan(rendered)
    groups = core.near_duplicates(result.shots)
    assert [[s.path.name for s in g] for g in groups] == [
        ["Screenshot_20260314-184502.png", "Screenshot_20260314-184510.png"]
    ]


def test_many_files_use_worker_processes(rendered, tmp_path, monkeypatch):
    """The multi-process path gives the same answers as the simple one."""
    if not ocr.available_engines():
        pytest.skip("no text-recognition engine on this machine")
    import shutil

    folder = tmp_path / "many"
    folder.mkdir()
    for i in range(3):
        shutil.copy2(rendered / "Screenshot 2026-01-09 183045.png",
                     folder / f"Screenshot 2026-01-0{i + 1} 183045.png")
    monkeypatch.setattr(core, "PROCESS_THRESHOLD", 2)
    _, moves = _plan(folder)
    assert [m.dest.name for m in moves] == [
        f"2026-01-0{i + 1} Doc Community Garden Meeting Notes.png" for i in range(3)
    ]
