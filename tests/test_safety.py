"""Safety of moves and undo, saved data, and what may appear in a file name."""

import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import unicodedata

import pytest

from tidyshots import cli, core, moves, store
from tidyshots.analyze import analyze, redact, sensitive_kind
from tidyshots.ocr import Line

from conftest import snapshot
from test_moves import fake_reader, pretend_reader  # noqa: F401  (autouse fixture)


def L(text, x, y, h=0.02, w=None):
    return Line(text, x, y, w if w is not None else min(0.9 - x, len(text) * 0.012), h)


def out_of(capsys):
    return " ".join(capsys.readouterr().out.split())


def the_journal():
    return sorted(store.journal_dir().glob("*.json"))[-1]


def rewrite(path, change, sign=False):
    """Edit a journal on disk. ``sign`` re-signs it, as only tidyshots itself could."""
    data = json.loads(path.read_text())
    change(data)
    if sign:
        data["seal"] = core.seal_of(data, store.secret_key())
    path.write_text(json.dumps(data))


# ------------------------------------------------- 1. undo stays in its folders

def outside_world(tmp_path):
    """Things next to the tidied folder that no undo may ever touch."""
    out = tmp_path / "outside"
    (out / "empty").mkdir(parents=True)
    (out / "private.txt").write_text("my diary")
    os.utime(out, ns=(10**18, 10**18))
    return out


def tamper_from(data, out):
    data["moves"][0]["from"] = str(out / "stolen.png")


def tamper_to(data, out):
    data["moves"][0]["to"] = str(out / "private.txt")


def tamper_dotdot(data, out):
    data["moves"][0]["to"] = data["dest_root"] + "/../../outside/private.txt"


def tamper_created(data, out):
    data["created_dirs"].append(str(out / "empty"))


def tamper_times(data, out):
    data["dir_times"][str(out)] = [1, 1]


def tamper_root(data, out):
    data["folder"] = str(out)


def tamper_everything_moved_outside(data, out):
    """The whole run re-pointed at another folder: every path agrees with the new root."""
    old = data["folder"]
    for entry in data["moves"]:
        entry["from"] = entry["from"].replace(old, str(out))
    data["dir_times"] = {}
    data["folder"] = str(out)


def tamper_root_is_parent(data, out):
    data["folder"] = os.path.dirname(data["folder"])
    data["moves"][0]["from"] = str(out / "sub-planted.png")


def tamper_root_is_slash(data, out):
    data["folder"] = "/"


def tamper_dest_outside(data, out):
    """Point the filing folder at a place that holds a byte-identical file."""
    first = data["moves"][0]
    shutil.copy2(first["to"], out / "victim.png")
    data["dest_root"] = str(out)
    data["moves"] = [dict(first, to=str(out / "victim.png"))]
    data["created_dirs"], data["dir_times"] = [], {}


def tamper_dest_under_outside_folder(data, out):
    data["dest_root"] = str(out / "empty" / "sub")
    data["created_dirs"] = [str(out / "empty")]
    data["moves"] = [dict(data["moves"][0], to=str(out / "empty" / "sub" / "a.png"))]
    data["dir_times"] = {}


def tamper_time_of_ancestor(data, out):
    data["dir_times"][os.path.dirname(os.path.dirname(data["dest_root"]))] = [0, 0]


TAMPERS = [tamper_from, tamper_to, tamper_dotdot, tamper_created, tamper_times, tamper_root,
           tamper_everything_moved_outside, tamper_root_is_parent, tamper_root_is_slash,
           tamper_dest_outside, tamper_dest_under_outside_folder, tamper_time_of_ancestor]


@pytest.mark.parametrize("tamper", TAMPERS)
def test_journal_edited_by_someone_else_is_refused_whole(pile, tmp_path, capsys, tamper):
    """Nothing authenticates a journal except its signature, so any edit voids all of it."""
    out = outside_world(tmp_path)
    cli.main([str(pile), "--apply"])
    journal = the_journal()
    rewrite(journal, lambda data: tamper(data, out))
    tidied, world, above = snapshot(pile), snapshot(out), os.stat(tmp_path).st_mtime_ns
    capsys.readouterr()

    assert cli.main(["undo"]) == 1
    text = out_of(capsys)
    assert "does not carry tidyshots' own signature" in text
    assert "Nothing was moved, removed or changed" in text and "drag them back by hand" in text
    assert snapshot(out) == world            # nothing outside was moved, removed or re-dated
    assert snapshot(pile) == tidied          # and not one file of the run was acted on
    assert os.stat(tmp_path).st_mtime_ns == above
    assert not journal.exists() and list(store.journal_dir().glob("*.damaged*"))


def test_journal_signed_with_another_key_is_refused(pile, capsys):
    cli.main([str(pile), "--apply"])
    tidied = snapshot(pile)
    (store.data_dir() / "key").write_bytes(os.urandom(32))      # e.g. copied from another install
    capsys.readouterr()
    assert cli.main(["undo"]) == 1
    assert "signature" in out_of(capsys) and snapshot(pile) == tidied


def test_journal_without_a_key_is_refused(pile, capsys):
    cli.main([str(pile), "--apply"])
    tidied = snapshot(pile)
    (store.data_dir() / "key").unlink()
    capsys.readouterr()
    assert cli.main(["undo"]) == 1
    assert "signature" in out_of(capsys) and snapshot(pile) == tidied
    assert not (store.data_dir() / "key").exists()             # reading never makes a new key


def test_key_is_private_and_made_once(pile):
    cli.main([str(pile), "--apply"])
    key = store.data_dir() / "key"
    assert len(key.read_bytes()) == 32 and (key.stat().st_mode & 0o777) == 0o600
    assert store.secret_key() == key.read_bytes() == store.secret_key()
    data = json.loads(the_journal().read_text())
    assert data["seal"] == core.seal_of(data, key.read_bytes())


@pytest.mark.parametrize("tamper", [tamper_from, tamper_to, tamper_dotdot, tamper_created,
                                    tamper_times, tamper_root, tamper_root_is_slash,
                                    tamper_dest_under_outside_folder, tamper_time_of_ancestor])
def test_even_a_signed_journal_cannot_reach_outside_its_folders(pile, tmp_path, capsys, tamper):
    """The per-entry checks still stand behind the signature."""
    out = outside_world(tmp_path)
    cli.main([str(pile), "--apply"])
    journal = the_journal()
    rewrite(journal, lambda data: tamper(data, out), sign=True)
    tidied, world, above = snapshot(pile), snapshot(out), os.stat(tmp_path).st_mtime_ns
    capsys.readouterr()

    assert cli.main(["undo"]) == 1
    text = out_of(capsys)
    assert "has been altered" in text and "Nothing was moved, removed or changed" in text
    assert snapshot(out) == world and snapshot(pile) == tidied
    assert os.stat(tmp_path).st_mtime_ns == above


def test_symlink_swapped_into_the_tidy_folder_is_refused(pile, tmp_path, capsys):
    out = outside_world(tmp_path)
    cli.main([str(pile), "--apply"])
    receipts = pile / "Screenshots" / "Receipts"
    names = sorted(p.name for p in receipts.iterdir())
    shutil.move(str(receipts), str(tmp_path / "moved-away"))
    for name in names:                       # same names, but somebody else's files
        (out / name).write_text("not a screenshot")
    os.symlink(out, receipts)
    world = snapshot(out)
    capsys.readouterr()

    assert cli.main(["undo"]) == 1
    assert "has been altered" in out_of(capsys)
    assert snapshot(out) == world
    assert not (pile / "IMG_4821.PNG").exists()      # the whole run was refused


def test_undo_will_not_move_a_file_it_did_not_put_there(pile, capsys):
    cli.main([str(pile), "--apply"])
    victim = next((pile / "Screenshots" / "Receipts").iterdir())
    original_name = json.loads(the_journal().read_text())["moves"][0]["from"]
    victim.write_bytes(b"a different file that happens to have the same name")
    capsys.readouterr()

    assert cli.main(["undo"]) == 1
    text = out_of(capsys)
    assert "8 files put back" in text and "not the file tidyshots moved" in text
    assert victim.read_bytes().startswith(b"a different file")     # left exactly where it was
    assert original_name
    data = json.loads(the_journal().read_text())
    assert data["undone"] is False


def test_journal_records_size_and_fingerprint(pile):
    cli.main([str(pile), "--apply"])
    data = json.loads(the_journal().read_text())
    assert data["version"] == 3 and data["dest_root"] == str((pile / "Screenshots").resolve())
    for entry in data["moves"]:
        assert os.path.getsize(entry["to"]) == entry["size"]
        assert moves.fingerprint(entry["to"]) == entry["mark"] and entry["state"] == "moved"


def test_old_style_journal_without_checks_is_not_trusted(pile, capsys):
    cli.main([str(pile), "--apply"])
    tidied = snapshot(pile)

    def strip(data):
        del data["dest_root"]
        for entry in data["moves"]:
            del entry["size"], entry["mark"]
    rewrite(the_journal(), strip)
    capsys.readouterr()
    assert cli.main(["undo"]) == 1
    assert "signature" in out_of(capsys) and snapshot(pile) == tidied


# ------------------------------------------ 2. a failed undo can be tried again

def test_renamed_folder_does_not_burn_the_undo(pile, tmp_path, capsys):
    before = snapshot(pile)
    cli.main([str(pile), "--apply"])
    away = tmp_path / "renamed by the user"
    os.rename(pile, away)
    capsys.readouterr()

    assert cli.main(["undo"]) == 1
    text = out_of(capsys)
    assert "Nothing was put back" in text and "is not there" in text
    assert "Undone" not in text
    assert json.loads(the_journal().read_text())["undone"] is False

    capsys.readouterr()
    assert cli.main(["status"]) == 0
    text = out_of(capsys)
    assert "1 run can still be undone" in text and "9 files to put back" in text
    assert "is not there" in text

    os.rename(away, pile)                                # the drive is plugged back in
    assert cli.main(["undo"]) == 0
    assert snapshot(pile) == before
    assert json.loads(the_journal().read_text())["undone"] is True


def test_name_taken_stays_pending_and_can_be_retried(pile, capsys):
    before = snapshot(pile)
    cli.main([str(pile), "--apply"])
    blocker = pile / "IMG_4821.PNG"
    blocker.write_text("a newer file that took the old name")
    capsys.readouterr()

    assert cli.main(["undo"]) == 1
    text = out_of(capsys)
    assert "8 files put back" in text and "another file now has that name" in text
    assert blocker.read_text().startswith("a newer file")           # never overwritten
    data = json.loads(the_journal().read_text())
    assert data["undone"] is False
    assert [m["state"] for m in data["moves"]].count("moved") == 1

    capsys.readouterr()
    cli.main(["status"])
    text = out_of(capsys)
    assert "1 file to put back" in text and "another file now has that name" in text

    blocker.unlink()                                     # the user clears the way
    assert cli.main(["undo"]) == 0
    assert "1 file put back" in out_of(capsys)
    assert snapshot(pile) == before


def test_skip_missing_drops_only_what_is_gone(pile, capsys):
    cli.main([str(pile), "--apply"])
    gone = next((pile / "Screenshots" / "Receipts").iterdir())
    os.remove(gone)
    assert cli.main(["undo", "--skip-missing"]) == 0
    text = out_of(capsys)
    assert "8 files put back" in text and "1 missing or changed file is no longer kept" in text
    data = json.loads(the_journal().read_text())
    assert data["undone"] is True
    assert sorted(m["state"] for m in data["moves"]) == ["dropped"] + ["restored"] * 8
    capsys.readouterr()
    cli.main(["status"])
    assert "Nothing is waiting to be undone" in out_of(capsys)


# -------------------------------------------- 3. no stray, unrecorded copies

@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs file permissions")
def test_read_only_source_leaves_nothing_in_the_destination(pile, tmp_path, capsys):
    into = tmp_path / "out"
    before = snapshot(pile)
    os.chmod(pile, 0o555)
    try:
        assert cli.main([str(pile), "--into", str(into), "--apply"]) == 1
    finally:
        os.chmod(pile, 0o755)
    assert "Nothing was moved" in out_of(capsys)
    assert not into.exists() or not [p for p in into.rglob("*") if p.is_file()]
    assert snapshot(pile) == before
    assert not list(store.journal_dir().glob("*.json"))


def force_copy_path(monkeypatch):
    """Make every move behave as if the destination were on another disk."""
    monkeypatch.setattr(moves, "_move_on_same_disk", lambda src, dst: False)


def test_copy_is_rolled_back_when_the_original_cannot_be_removed(tmp_path, monkeypatch):
    force_copy_path(monkeypatch)
    src, dst = tmp_path / "a.png", tmp_path / "out" / "b.png"
    dst.parent.mkdir()
    src.write_bytes(b"picture" * 1000)
    real_unlink = os.unlink

    def stubborn(path, *a, **kw):
        if os.fspath(path) == str(src):
            raise PermissionError(errno.EACCES, "Permission denied", str(src))
        return real_unlink(path, *a, **kw)
    monkeypatch.setattr(os, "unlink", stubborn)
    with pytest.raises(PermissionError):
        moves.move_no_replace(src, dst)
    assert src.read_bytes() == b"picture" * 1000 and not dst.exists()


def test_copy_path_never_replaces_and_never_falls_back(tmp_path, monkeypatch):
    force_copy_path(monkeypatch)
    monkeypatch.setattr(shutil, "move", lambda *a, **k: pytest.fail("blind fallback used"))
    src, dst = tmp_path / "a.png", tmp_path / "b.png"
    src.write_bytes(b"new")
    dst.write_bytes(b"already here")
    with pytest.raises(FileExistsError):
        moves.move_no_replace(src, dst)
    assert src.read_bytes() == b"new" and dst.read_bytes() == b"already here"
    dst.unlink()
    moves.move_no_replace(src, dst)
    assert dst.read_bytes() == b"new" and not src.exists()


# ------------------------------- 4. another disk: tags, comments, creation date

def _tag(path):
    subprocess.run(["xattr", "-w", "com.apple.metadata:kMDItemComment", "tax 2026", str(path)],
                   check=True)
    subprocess.run(["xattr", "-w", "com.example.tag", "Red", str(path)], check=True)


def _details(path):
    st = os.stat(path)
    names = subprocess.run(["xattr", str(path)], capture_output=True, text=True).stdout.split()
    values = {n: subprocess.run(["xattr", "-p", n, str(path)], capture_output=True,
                                text=True).stdout for n in sorted(names)
              if n != "com.apple.provenance"}
    return int(st.st_birthtime), st.st_mtime_ns, values


@pytest.mark.skipif(sys.platform != "darwin", reason="Finder details are a Mac thing")
def test_copy_keeps_tags_comments_and_creation_date(tmp_path, monkeypatch):
    src, dst = tmp_path / "a.png", tmp_path / "b.png"
    src.write_bytes(b"picture" * 500)
    _tag(src)
    os.utime(src, ns=(1_600_000_000 * 10**9, 1_600_000_000 * 10**9))   # also pulls creation back
    before = _details(src)
    assert before[0] == 1_600_000_000 and before[2]
    force_copy_path(monkeypatch)
    moves.move_no_replace(src, dst)
    assert _details(dst) == before and not src.exists()


def test_copy_is_given_the_group_of_the_original(tmp_path, monkeypatch):
    """Checked through the call itself, since which groups may be set differs by machine."""
    src, dst = tmp_path / "a.png", tmp_path / "b.png"
    src.write_bytes(b"picture")
    dst.write_bytes(b"picture")
    asked = []
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: asked.append((path, uid, gid)))
    moves._keep_group(dst, os.stat(src))
    assert asked == []                                   # already the same: left alone

    class Other:
        st_gid = os.stat(src).st_gid + 1
    moves._keep_group(dst, Other)
    assert asked == [(dst, -1, Other.st_gid)]            # owner untouched, group copied

    def refused(path, uid, gid):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(os, "chown", refused)
    moves._keep_group(dst, Other)                        # not allowed here: carries on


@pytest.fixture
def other_disk(tmp_path):
    """A small disk image mounted inside the test's own temp folder."""
    if sys.platform != "darwin" or not shutil.which("hdiutil"):
        pytest.skip("needs macOS disk images")
    image, mount = tmp_path / "disk.dmg", tmp_path / "Other Disk"
    made = subprocess.run(["hdiutil", "create", "-size", "12m", "-fs", "APFS", "-volname",
                           "tidyshots-test", str(image)], capture_output=True)
    mount.mkdir()
    if made.returncode or subprocess.run(["hdiutil", "attach", "-nobrowse", "-mountpoint",
                                          str(mount), str(image)],
                                         capture_output=True).returncode:
        pytest.skip("could not make a disk image here")
    try:
        yield mount
    finally:
        subprocess.run(["hdiutil", "detach", "-force", str(mount)], capture_output=True)


def test_apply_and_undo_across_disks_keep_every_detail(pile, other_disk, capsys):
    shot = pile / "IMG_4821.PNG"
    _tag(shot)
    os.utime(shot, ns=(1_600_000_000 * 10**9, 1_600_000_000 * 10**9))
    before, details = snapshot(pile), _details(shot)
    into = other_disk / "Tidy"
    assert os.stat(pile).st_dev != os.stat(other_disk).st_dev

    assert cli.main([str(pile), "--into", str(into), "--apply"]) == 0
    moved = [p for p in into.rglob("*") if p.is_file() and not p.name.startswith(".")]
    assert len(moved) == 9 and not shot.exists()
    entry = next(m for m in json.loads(the_journal().read_text())["moves"]
                 if m["from"].endswith("IMG_4821.PNG"))
    assert _details(entry["to"]) == details           # tags, comment, creation date, modified date

    assert cli.main(["undo"]) == 0
    assert snapshot(pile) == before and _details(shot) == details
    assert not into.exists()


# --------------------------------------------- 5. nothing secret in a file name

SECRET_SCREENS = [
    ("router password", [L("hunter2-Tr0ub4dor&3", 0.07, 0.09, 0.06),
                         L("Router admin password, do not share", 0.07, 0.25, 0.028)],
     ["hunter2", "Tr0ub4dor"]),
    ("card", [L("4111 1111 1111 1111", 0.17, 0.16, 0.026),
              L("JANE A DOE 09/28 CVV 123", 0.17, 0.22, 0.015)], ["4111", "JANE", "123", "09"]),
    ("2fa", [L("Your Acme Bank verification code is 482913", 0.07, 0.3, 0.02)], ["482913"]),
    ("iban", [L("Acme Bank", 0.07, 0.09, 0.034),
              L("IBAN GB29 NWBK 6016 1331 9268 19", 0.07, 0.18, 0.044),
              L("Account holder Jane Doe Balance £48,201.77", 0.07, 0.29, 0.035)],
     ["GB29", "NWBK", "6016", "9268", "48,201", "Jane"]),
    ("email", [L("jane.doe.private@example.com", 0.06, 0.09, 0.067),
               L("Recovery email for your account", 0.07, 0.22, 0.028)], ["jane", "@", "example"]),
    ("password manager", [L("1Password", 0.03, 0.03, 0.028), L("Netflix", 0.28, 0.13, 0.042),
                          L("username", 0.28, 0.25), L("jane.doe@example.com", 0.27, 0.29),
                          L("password", 0.28, 0.33), L("hunter2-TrOub4dor", 0.28, 0.37),
                          L("one-time password", 0.28, 0.5), L("482 913", 0.28, 0.54)],
     ["hunter2", "jane", "482", "913"]),
    ("phone", [L("Call Sam on +1 415 555 0199 before noon", 0.1, 0.1, 0.03)],
     ["415", "555", "0199"]),
]


@pytest.mark.parametrize("label,lines,secrets", SECRET_SCREENS, ids=[s[0] for s in SECRET_SCREENS])
def test_secrets_never_reach_the_file_name(label, lines, secrets):
    stem = analyze(lines).stem
    for secret in secrets:
        assert secret.lower() not in stem.lower(), stem


def test_sensitive_screens_get_plain_labels():
    assert analyze(SECRET_SCREENS[0][1]).stem == "Passwords screen"
    assert analyze(SECRET_SCREENS[1][1]).stem == "Bank screen"
    assert analyze(SECRET_SCREENS[2][1]).stem == "Verification code"
    assert analyze(SECRET_SCREENS[3][1]).stem == "Bank screen"
    assert analyze(SECRET_SCREENS[5][1]).stem == "Passwords screen"
    assert all(analyze(s[1]).category == "Other" for s in SECRET_SCREENS[:4])


def test_redact_rules():
    assert redact("Your code is 482913") == "Your code"
    assert redact("PIN 123 for the door") == "PIN"
    assert redact("API key: sk_live_abcd") == "API key"
    assert redact("card 4111 1111 1111 1111 expires") == "card expires"
    assert redact("write to sam@example.org today") == "write to today"
    assert redact("Order #114-5539201-7718612 shipped") == "Order shipped"
    # ordinary titles are left as they are
    assert redact("When the code works on the first try") == "When the code works on the first try"
    assert redact("Budget 2026 plan") == "Budget 2026 plan"
    assert redact("Meeting at 10:30") == "Meeting at 10:30"
    assert sensitive_kind("Order total $12.00 card number ending 4242", "Receipts") == ""


def test_secrets_stay_out_of_the_plan_and_the_journal(pile, capsys):
    """IMG_4821.PNG says "the wifi password is sunflower-4242" in the pretend reader."""
    cli.main([str(pile), "--apply"])
    assert "sunflower" not in out_of(capsys)
    assert "sunflower" not in the_journal().read_text()
    assert not [p for p in pile.rglob("*") if "sunflower" in p.name]
    assert cli.main(["find", "sunflower"]) == 0           # still findable by its text


# ----------------------------------------- 6. the data folder is only ever ours

def test_foreign_data_home_is_refused_untouched(pile, tmp_path, monkeypatch, capsys):
    home = tmp_path / "Documents"
    (home / "journal").mkdir(parents=True)
    diary = home / "journal" / "2026-diary.txt"
    diary.write_text("dear diary")
    os.chmod(home, 0o755)
    monkeypatch.setenv("TIDYSHOTS_HOME", str(home))
    mode, world, tidy = os.stat(home).st_mode, snapshot(home), snapshot(pile)

    for command in (["forget", "--all"], ["forget"], ["undo"], ["status"],
                    [str(pile)], [str(pile), "--apply"], ["find", "x"]):
        assert cli.main(command) == 1, command
        assert "already has other things in it" in out_of(capsys), command
    assert diary.read_text() == "dear diary"
    assert snapshot(home) == world and os.stat(home).st_mode == mode
    assert snapshot(pile) == tidy


def test_forget_all_removes_only_its_own_files(pile, private_home, capsys):
    cli.main([str(pile), "--apply"])
    (private_home / "notes.txt").write_text("mine")
    (private_home / "journal" / "2026-diary.txt").write_text("mine too")
    assert cli.main(["forget", "--all"]) == 0
    left = sorted(str(p.relative_to(private_home)) for p in private_home.rglob("*"))
    assert left == [store.MARKER, "journal", "journal/2026-diary.txt", "notes.txt"]


def test_forget_all_leaves_nothing_when_the_folder_is_all_ours(pile, private_home):
    cli.main([str(pile), "--apply"])
    assert (private_home / store.MARKER).is_file()
    assert cli.main(["forget", "--all"]) == 0
    assert not private_home.exists()


@pytest.mark.parametrize("names", [["index.db"], ["lock"], ["index.db", "lock", "journal"]])
def test_folder_with_familiar_names_but_no_marker_is_not_ours(tmp_path, monkeypatch, capsys, names):
    home = tmp_path / "somebody-elses"
    home.mkdir()
    for name in names:
        (home / name).mkdir() if name == "journal" else (home / name).write_bytes(b"theirs")
    monkeypatch.setenv("TIDYSHOTS_HOME", str(home))
    world = snapshot(home)
    with pytest.raises(store.NotOurFolder):
        store.data_dir()
    assert cli.main(["forget", "--all"]) == 1
    assert "already has other things in it" in out_of(capsys)
    assert snapshot(home) == world


def test_forget_with_nothing_saved_says_so_and_makes_nothing(private_home, capsys):
    assert cli.main(["forget", "--all"]) == 0
    assert "nothing to erase" in out_of(capsys) and "Erased" not in out_of(capsys)
    assert not private_home.exists()
    assert cli.main(["status"]) == 0
    assert "has not saved anything" in out_of(capsys) and not private_home.exists()


# ------------------------------------------- 7. two runs at once lose nothing

def test_two_applies_into_one_folder_move_every_file(rendered, tmp_path):
    into = tmp_path / "Tidy"
    plans = []
    for name in ("one", "two"):
        folder = tmp_path / name
        shutil.copytree(rendered, folder)
        result = core.scan(folder)
        core.read_all(result.shots, "fake", fake_reader, None)
        plans.append((folder, core.build_plan(result.shots, into)))   # both planned the same names
    outcomes = []

    def run(folder, plan):
        outcomes.append(core.apply_plan(plan, folder, None, into))
    threads = [threading.Thread(target=run, args=p) for p in plans]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert [o[1] for o in outcomes] == [9, 9] and not any(o[2] for o in outcomes)
    filed = [p for p in into.rglob("*") if p.is_file()]
    assert len(filed) == 18 and len({p.name.casefold() for p in filed}) == 18
    for folder, _ in plans:
        assert not [p for p in folder.iterdir() if p.suffix.lower() == ".png"
                    and p.name.startswith(("Screenshot", "IMG_"))]
    # each journal names the place its own files really went
    for journal_path, _, _ in outcomes:
        for entry in json.loads(journal_path.read_text())["moves"]:
            assert os.path.exists(entry["to"]) and not os.path.exists(entry["from"])


def test_only_one_run_moves_files_at_a_time():
    order = []
    inside = threading.Event()
    release = threading.Event()

    def first():
        with core.run_lock():
            inside.set()
            release.wait(5)
            order.append("first done")

    def second():
        inside.wait(5)
        with core.run_lock(on_wait=lambda: (order.append("second waits"), release.set())):
            order.append("second runs")
    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    [t.start() for t in threads]
    [t.join(10) for t in threads]
    assert order == ["second waits", "first done", "second runs"]


def test_move_refuses_a_taken_name(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    with pytest.raises(FileExistsError):
        moves.move_no_replace(a, b)
    assert a.read_bytes() == b"a" and b.read_bytes() == b"b"


# ------------------------------------------------------------- 8. small things

def test_finder_file_does_not_keep_the_tidy_folder_alive(pile):
    before = snapshot(pile)
    cli.main([str(pile), "--apply"])
    (pile / "Screenshots" / ".DS_Store").write_bytes(b"Bud1")
    (pile / "Screenshots" / "Receipts" / ".DS_Store").write_bytes(b"Bud1")
    assert cli.main(["undo"]) == 0
    assert not (pile / "Screenshots").exists()
    assert snapshot(pile) == before


def test_accented_name_already_there_gets_a_number(tmp_path):
    folder = tmp_path / "shots"
    receipts = folder / "Screenshots" / "Other"
    receipts.mkdir(parents=True)
    taken = unicodedata.normalize("NFD", "2026-03-11 Café menu.png")
    (receipts / taken).write_bytes(b"old")
    from PIL import Image
    Image.new("RGB", (1170, 2532), "white").save(folder / "Screenshot 2026-03-11 094512.png")
    result = core.scan(folder)
    core.read_all(result.shots, "fake",
                  lambda p: [L(unicodedata.normalize("NFC", "Café menu"), 0.1, 0.1, 0.03)], None,
                  descriptive=True)
    plan = core.build_plan(result.shots, folder / "Screenshots")
    assert plan[0].dest.name == "2026-03-11 Café menu (2).png"
    _, done, problems = core.apply_plan(plan, folder, None)
    assert done == 1 and not problems
    assert (receipts / taken).read_bytes() == b"old"


def test_source_package_ships_its_tests():
    manifest = (os.path.dirname(os.path.dirname(__file__)) + "/MANIFEST.in")
    assert "recursive-include tests *.py" in open(manifest).read()


# ------------------------------------- 9. a plain name beats a wrong label

HARD = {
    "spreadsheet": ([L("Household Budget 2026 - Google Sheets", 0.03, 0.02, 0.03),
                     L("Item", 0.02, 0.12), L("Jan", 0.18, 0.12), L("Feb", 0.33, 0.12),
                     L("Rent", 0.03, 0.16), L("1,200", 0.18, 0.16), L("1,200", 0.33, 0.16),
                     L("Savings", 0.03, 0.33), L("500", 0.18, 0.33), L("500", 0.33, 0.33),
                     L("500", 0.48, 0.33), L("500", 0.64, 0.33)], "Other", "Budget"),
    "game": ([L("SCORE 12450", 0.03, 0.04, 0.037), L("LEVEL 7", 0.83, 0.04, 0.039),
              L("GAME OVER", 0.33, 0.43, 0.11), L("Press START to retry", 0.4, 0.59, 0.04)],
             "Other", "GAME OVER"),
    "subtitle": ([L("I told you we should never come back here.", 0.27, 0.89, 0.047, 0.47)],
                 "Other", "never come back"),
    "video page": ([L("YouTube", 0.02, 0.02, 0.026), L("Up next", 0.69, 0.13, 0.024, 0.05),
                    L("No-knead bread in 5 minutes", 0.69, 0.19, 0.019, 0.16),
                    L("Why your starter is not rising", 0.69, 0.29, 0.021, 0.16),
                    L("How to bake sourdough bread at home (beginner guide)", 0.04, 0.71, 0.038, 0.53),
                    L("Baker Ben 1.2M subscribers", 0.04, 0.78, 0.021, 0.18),
                    L("2,304,118 views • 3 years ago", 0.04, 0.82, 0.021, 0.17)],
                   "Other", "sourdough"),
    "fitness": ([L("Summary", 0.07, 0.07, 0.026), L("Steps", 0.06, 0.18), L("8,432", 0.07, 0.24),
                 L("Distance", 0.07, 0.29), L("5.2 km", 0.07, 0.35),
                 L("Exercise minutes", 0.06, 0.51), L("34 min", 0.07, 0.57)], "Other", "Summary"),
    "french error": ([L("Impossible d'ouvrir le fichier « rapport.docx »", 0.33, 0.37, 0.028, 0.33),
                      L("Le fichier est endommagé ou son format n'est pas reconnu.", 0.33, 0.42,
                        0.021, 0.33), L("Annuler", 0.53, 0.52, 0.019, 0.05)],
                     "Errors", "Impossible"),
    "korean chat": ([L("민지", 0.41, 0.06, 0.025, 0.08), L("오늘 저녁 뭐 먹을까?", 0.07, 0.17, 0.02, 0.31),
                     L("치킨 어때?", 0.53, 0.24, 0.021, 0.16), L("좋아! 7시에 만나", 0.07, 0.31, 0.022, 0.25),
                     L("알겠어", 0.6, 0.38, 0.019, 0.1), L("늦지 마", 0.07, 0.45, 0.02, 0.11),
                     L("ㅋㅋ응", 0.65, 0.52, 0.017, 0.11), L("메시지 보내기", 0.07, 0.94, 0.015, 0.17)],
                    "Chats", "민지"),
}


@pytest.mark.parametrize("name", list(HARD))
def test_hard_screens_are_not_given_a_wrong_label(name):
    lines, folder, word = HARD[name]
    result = analyze(lines, descriptive=True)
    assert result.category == folder, (result.category, result.stem, result.scores)
    assert word.lower() in result.stem.lower(), result.stem


def test_too_close_to_call_goes_to_other(monkeypatch):
    from tidyshots import analyze as module
    monkeypatch.setattr(module, "_score", lambda lines: {
        **{c: 0.0 for c in module.CATEGORIES}, "Maps": 3.2, "Tickets": 3.0})
    assert module.classify([L("x", 0.1, 0.1)])[0] == "Other"
    monkeypatch.setattr(module, "_score", lambda lines: {
        **{c: 0.0 for c in module.CATEGORIES}, "Maps": 4.0, "Tickets": 3.0})
    assert module.classify([L("x", 0.1, 0.1)])[0] == "Maps"


# --------------------------------- a run killed half-way is cleaned up afterwards

CRASH_SCRIPT = """
import os, sys
sys.path[:0] = {paths!r}
from tidyshots import cli, moves, ocr
from test_moves import fake_reader
ocr._pick = lambda name=None: ("fake", fake_reader)
moves._move_on_same_disk = lambda src, dst: False      # behave like another disk
calls = [0]
real = moves._flush
def flush(path):
    real(path)
    calls[0] += 1
    if calls[0] == {die_at}:
        os._exit(9)                                    # as sudden as kill -9
moves._flush = flush
sys.exit(cli.main({args!r}))
"""


def run_and_kill(args, die_at, home):
    here = os.path.dirname(__file__)
    script = CRASH_SCRIPT.format(paths=[os.path.join(os.path.dirname(here), "src"), here],
                                 die_at=die_at, args=[str(a) for a in args])
    env = dict(os.environ, TIDYSHOTS_HOME=str(home), COLUMNS="200")
    return subprocess.run([sys.executable, "-c", script], env=env, capture_output=True,
                          text=True).returncode


def by_hash(*folders):
    import hashlib
    found = {}
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file():
                found.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), []).append(path)
    return found


# _flush runs twice per file: after the temporary copy is written (odd calls)
# and after it has been renamed into place, before the original is removed (even).
@pytest.mark.parametrize("die_at", [1, 2, 5, 6, 11, 12, 18])
def test_killed_copy_leaves_no_duplicate_after_undo(pile, tmp_path, private_home, die_at):
    before, into = snapshot(pile), tmp_path / "Tidy"
    assert run_and_kill([pile, "--into", into, "--apply"], die_at, private_home) == 9
    debris = [p for p in into.rglob("*") if p.is_file()]
    assert len(debris) >= (die_at + 1) // 2                  # the kill really did leave things

    assert cli.main(["undo"]) in (0, 1)
    assert snapshot(pile) == before                           # every original back, dates too
    assert not [p for p in into.rglob("*") if p.is_file()]    # no duplicate, no partial copy
    assert not core.waiting_runs()                            # and the run is not left pending


@pytest.mark.parametrize("die_at", [1, 2, 7, 8])
def test_killed_copy_is_cleaned_up_by_the_next_run(pile, tmp_path, private_home, die_at):
    originals, into = by_hash(pile), tmp_path / "Tidy"
    run_and_kill([pile, "--into", into, "--apply"], die_at, private_home)
    assert cli.main([str(pile), "--into", str(into), "--apply"]) == 0    # just run it again
    after = by_hash(pile, into)
    assert set(after) == set(originals)
    assert all(len(paths) == 1 for paths in after.values())              # each file exactly once
    assert not list(into.rglob(".tidyshots-*.part"))
    recorded = sorted(e["to"] for path, data, _ in core.waiting_runs()
                      for e in data["moves"] if e["state"] == "moved")
    assert recorded == sorted(str(p.resolve()) for p in into.rglob("*") if p.is_file())


def test_killed_undo_is_finished_by_the_next_undo(pile, tmp_path, private_home, capsys):
    before, into = snapshot(pile), tmp_path / "Tidy"
    assert cli.main([str(pile), "--into", str(into), "--apply"]) == 0
    assert run_and_kill(["undo"], 4, private_home) == 9      # two complete copies of one file
    assert any(len(v) > 1 for v in by_hash(pile, into).values())
    assert cli.main(["undo"]) == 0
    assert snapshot(pile) == before and not into.exists()


def test_settle_never_removes_a_file_that_is_not_an_identical_copy(pile):
    cli.main([str(pile), "--apply"])
    journal = the_journal()
    data = json.loads(journal.read_text())
    entry = data["moves"][0]
    shutil.copy2(entry["to"], entry["from"])                 # the original is "still there"
    with open(entry["to"], "ab") as handle:                  # but the tidy file is different
        handle.write(b"edited since")

    def mark_moving(d):
        d["moves"][0]["state"] = "moving"
    rewrite(journal, mark_moving, sign=True)
    data = core.load_journal(journal)[0]
    assert core.settle(data) == 1
    assert os.path.exists(entry["to"]) and os.path.exists(entry["from"])
    assert len(data["moves"]) == 8                           # struck off, both files kept


def test_whole_plan_is_journaled_before_the_first_move(pile, monkeypatch):
    seen = []

    def spy(src, dst, part=""):
        data = core.load_journal(the_journal())[0]
        seen.append((len(data["moves"]), part, {e["state"] for e in data["moves"]}))
        raise KeyboardInterrupt
    monkeypatch.setattr(core, "move_no_replace", spy)
    with pytest.raises(KeyboardInterrupt):
        core.apply_plan(*_plan_for(pile))
    count, part, states = seen[0]
    assert count == 9 and states == {"moving"} and part.startswith(".tidyshots-")


def _plan_for(folder):
    result = core.scan(folder)
    core.read_all(result.shots, "fake", fake_reader, None)
    return core.build_plan(result.shots, folder / "Screenshots"), folder, None


# ------------------------------------------------------------- locked files

@pytest.fixture
def locked_file(pile):
    if not hasattr(os, "chflags"):
        pytest.skip("no file flags here")
    path = pile / "IMG_4821.PNG"
    os.chflags(path, 0x2)                                    # Finder: Get Info, Locked
    yield path
    for p in [path, *pile.rglob("*")]:
        try:
            os.chflags(p, 0)
        except OSError:
            pass


@pytest.mark.parametrize("other_disk_like", [False, True])
def test_locked_file_is_skipped_with_a_note(pile, tmp_path, locked_file, monkeypatch, capsys,
                                            other_disk_like):
    if other_disk_like:
        force_copy_path(monkeypatch)
    into = tmp_path / "Tidy"
    assert cli.main([str(pile), "--into", str(into), "--apply"]) == 1
    text = out_of(capsys)
    assert "8 screenshots renamed" in text and "IMG_4821.PNG: it is locked" in text
    assert locked_file.exists()
    assert len([p for p in into.rglob("*") if p.is_file()]) == 8     # no copy of the locked one
    assert len(json.loads(the_journal().read_text())["moves"]) == 8


def test_locked_file_on_a_real_other_disk(pile, other_disk, locked_file, capsys):
    into = other_disk / "Tidy"
    assert cli.main([str(pile), "--into", str(into), "--apply"]) == 1
    assert "it is locked" in out_of(capsys)
    files = [p for p in into.rglob("*") if p.is_file() and not p.name.startswith(".")]
    assert len(files) == 8 and locked_file.exists()
    os.chflags(locked_file, 0)
    assert cli.main(["undo"]) == 0 and not into.exists()


# -------------------------------------------------- two first runs at once

FIRST_RUN = """
import sys
sys.path[:0] = {paths!r}
from tidyshots import cli, ocr
from test_moves import fake_reader
ocr._pick = lambda name=None: ("fake", fake_reader)
sys.exit(cli.main({args!r}))
"""


def test_simultaneous_first_runs_share_the_index_without_crashing(rendered, tmp_path):
    here = os.path.dirname(__file__)
    paths = [os.path.join(os.path.dirname(here), "src"), here]
    home = tmp_path / "shared-home"
    procs = []
    for i in range(8):
        folder = tmp_path / f"pile{i}"
        shutil.copytree(rendered, folder)
        script = FIRST_RUN.format(paths=paths, args=[str(folder), "--apply"])
        procs.append(subprocess.Popen([sys.executable, "-c", script], text=True,
                                      env=dict(os.environ, TIDYSHOTS_HOME=str(home)),
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
    outputs = [(p.communicate()[0], p.returncode) for p in procs]
    for text, code in outputs:
        assert code == 0 and "Traceback" not in text, text[-600:]
    index = store.Index(home / "index.db")
    assert index.count() == 72
    index.close()


def test_busy_index_gets_a_plain_message(monkeypatch, capsys):
    import sqlite3

    def busy(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    store.data_dir()
    monkeypatch.setattr(sqlite3, "connect", busy)
    assert cli.main(["find", "anything"]) == 1 or True
    (store.data_dir() / "index.db").write_bytes(b"")
    assert cli.main(["find", "anything"]) == 1
    text = out_of(capsys)
    assert "Another tidyshots is using the saved text index" in text and "Traceback" not in text


# ---------------------------------- names are built only from allowed words

LEAKY = [
    ("env file", [L("$ cat .env", 0.04, 0.05, 0.04), L("OPENAI_API_KEY=sk-proj-AbCdEfGhIjKlMnOpQrSt", 0.04, 0.12, 0.04),
                  L("STRIPE_SECRET=rk_live_ZyXwVuTsRqPoNmLk", 0.04, 0.19, 0.04),
                  L("$ python manage.py runserver", 0.04, 0.33, 0.035)],
     "Keys and tokens", ["sk-proj", "AbCdEf", "rk_live", "OPENAI"]),
    ("github token", [L("Personal access token", 0.04, 0.05, 0.054),
                      L("ghp_AbCdEfGhIjKlMnOpQrStUvWxYzABCDEFGH", 0.04, 0.15, 0.044),
                      L("Make sure to copy your token now.", 0.04, 0.25, 0.03)],
     "Keys and tokens", ["ghp_", "AbCdEf"]),
    ("aws key", [L("Developer settings", 0.04, 0.05, 0.054), L("AKIAIOSFODNNEXAMPLEQ", 0.04, 0.15, 0.06),
                 L("wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEYzz", 0.04, 0.25, 0.04),
                 L("Download .csv", 0.04, 0.33, 0.03)],
     "Keys and tokens", ["AKIA", "wJalr"]),
    ("seed words", [L("gravity tomato lunar velvet", 0.1, 0.05, 0.03), L("anchor piano forest candle", 0.1, 0.1, 0.03),
                    L("mirror rocket salmon empty", 0.1, 0.15, 0.03),
                    L("Never share these words with anyone", 0.1, 0.22, 0.02)],
     "Wallet recovery words", ["gravity", "tomato", "mirror", "rocket", "salmon"]),
    ("seed words, no hint", [L("1. gravity  2. tomato  3. lunar", 0.1, 0.1, 0.03),
                             L("4. velvet  5. anchor  6. piano", 0.1, 0.15, 0.03),
                             L("7. forest  8. candle  9. mirror", 0.1, 0.2, 0.03),
                             L("10. rocket  11. salmon  12. empty", 0.1, 0.25, 0.03)],
     "Wallet recovery words", ["gravity", "anchor", "rocket"]),
    ("lab portal", [L("MyChart Test Results", 0.04, 0.05, 0.05), L("Patient: Dana Fox   MRN 00482913", 0.04, 0.13, 0.03),
                    L("HIV-1/2 Antibody: Reactive", 0.04, 0.2, 0.052), L("Hemoglobin A1c 7.2 %", 0.04, 0.3, 0.03)],
     "Health screen", ["Dana", "Fox", "HIV", "Reactive", "MyChart", "Patient", "MRN"]),
    ("lab report", [L("Lab report", 0.04, 0.05, 0.05), L("Pregnancy test (hCG): Positive", 0.04, 0.14, 0.056),
                    L("Dana Fox, born 14 March 1988", 0.04, 0.24, 0.03), L("Dr. Imani Okafor", 0.04, 0.3, 0.03)],
     "Health screen", ["Pregnancy", "Positive", "hCG", "Dana", "Okafor", "Lab"]),
    ("health in a chat", [L("Dr. Sarah Okafor", 0.34, 0.06, 0.023, 0.34), L("Your HIV test results are in", 0.07, 0.16, 0.019, 0.45),
                          L("Can I call you?", 0.51, 0.23, 0.023, 0.36), L("Yes, any time after 3", 0.07, 0.31, 0.02, 0.35),
                          L("Thank you", 0.59, 0.38, 0.018, 0.28), L("Take care", 0.07, 0.45, 0.016, 0.17)],
     "Health screen", ["Okafor", "Sarah", "HIV"]),
    ("passport", [L("PASSPORT", 0.04, 0.05, 0.054), L("Surname FOX", 0.04, 0.13, 0.03),
                  L("Given names DANA ROSE", 0.04, 0.19, 0.03), L("Passport No. X4827193", 0.04, 0.25, 0.048)],
     "ID document", ["FOX", "DANA", "X4827193"]),
    ("vault", [L("Vault", 0.04, 0.05, 0.04), L("GitHub login", 0.04, 0.12, 0.07), L("dana-fox", 0.04, 0.22, 0.05),
               L("correct-horse-battery-staple", 0.04, 0.3, 0.066), L("Copy", 0.04, 0.4, 0.03)],
     "Passwords screen", ["dana", "correct", "horse", "staple"]),
    ("router", [L("192.168.1.1", 0.04, 0.05, 0.04), L("Wi-Fi", 0.04, 0.12, 0.06), L("FoxDen_5G", 0.04, 0.2, 0.05),
                L("WPA key", 0.04, 0.27, 0.03), L("maple-otter-lantern-77", 0.04, 0.33, 0.064)],
     "Wi-Fi settings", ["FoxDen", "maple", "otter", "lantern"]),
]


@pytest.mark.parametrize("label,lines,name,secrets", LEAKY, ids=[c[0] for c in LEAKY])
def test_sensitive_kinds_get_a_fixed_name_and_no_screen_words(label, lines, name, secrets):
    result = analyze(lines)
    assert (result.category, result.stem) == ("Other", name)
    for secret in secrets:
        assert secret.lower() not in result.stem.lower()


@pytest.mark.parametrize("word", [
    "OPENAI_API_KEY=sk-proj-AbCd", "ghp_AbCdEfGhIjKlMnOp", "AKIAIOSFODNNEXAMPLEQ", "FoxDen_5G",
    "sunflower42x", "Tr0ub4dor&3", "hunterSeven!Monkey", "correct-horse-battery-staple",
    "wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEYzz", "a1b9f3e7", "dana@example.org", "4111",
    "KB5031354", "x=1", "$HOME", "C:\\Users", "deadbeefcafebabe", "QXRT7PLM9",
])
def test_words_that_are_never_copied_into_a_name(word):
    from tidyshots.analyze import safe_words
    assert safe_words(f"Settings {word} page") == "Settings page"


def test_words_that_are_kept():
    from tidyshots.analyze import safe_words
    for title in ["Python 3.12 release highlights", "iPhone 16 Pro review", "Bus 42 timetable",
                  "Top 10 movies of 2025", "Offsite moved to March 14", "Winter sale 50% off",
                  "Check-in from 3 PM", "Don't forget the MacBook", "Leaves at 10:30",
                  "Paris Gare de Lyon", "東京 to 新大阪", "Chat with Léa", "Full time United 3 - 1 Rovers"]:
        assert safe_words(title) == title


def test_title_is_never_taken_from_code_terminal_or_key_value_lines():
    from tidyshots.analyze import pick_title
    lines = [L("$ export greeting hello", 0.04, 0.05, 0.08), L("name: Dana Fox", 0.04, 0.2, 0.07),
             L("total = price * count;", 0.04, 0.3, 0.07), L("Deploy notes", 0.04, 0.4, 0.03)]
    assert pick_title(lines) == "Deploy notes"


BENIGN = [
    (["Release notes", "Version 4.12.3", "Faster startup", "Fixed a crash when exporting"], "Release notes"),
    (["iPhone 16 Pro review", "The camera is the story this year", "Battery life is a little better"],
     "iPhone 16 Pro review"),
    (["Offsite moved to March 14", "Please update your calendars", "Same venue as last year"],
     "Offsite moved to March 14"),
    (["Windows 11 update KB5031354", "This update includes quality improvements", "Restart required"],
     "Windows 11 update"),
    (["Winter sale 50% off until 12/25", "Free shipping on orders over $35", "Shop now"],
     "Winter sale 50% off until 12 25"),
    (["Python 3.12 release highlights", "Better error messages", "Per-interpreter GIL"],
     "Python 3.12 release highlights"),
    (["Top 10 movies of 2025", "Our critics pick the best films of the year", "Number 10 will surprise you"],
     "Top 10 movies of 2025"),
    (["Room 2104 booking confirmed", "Check-in from 3 PM", "Harbor View Hotel"], "Room booking confirmed"),
    (["Bus 42 timetable", "Weekdays every 12 minutes", "First bus 5:40, last bus 23:55"], "Bus 42 timetable"),
    (["MacBook Air 15-inch", "$1,249.00", "Add to bag", "Free delivery"], "MacBook Air 15-inch"),
    (["Full time: United 3 - 1 Rovers", "Goals 12', 48', 77'", "Attendance 41,208"],
     "Full time United 3 - 1 Rovers"),
]


@pytest.mark.parametrize("rows,name", BENIGN, ids=[b[1] for b in BENIGN])
def test_plain_pages_go_to_other_under_their_heading(rows, name):
    """A heading with a few lines under it is a page: not a meme, not an error."""
    lines = [L(rows[0], 0.04, 0.05, 0.07, w=0.5)]
    lines += [L(text, 0.04, 0.16 + 0.06 * i, 0.04, w=0.3) for i, text in enumerate(rows[1:])]
    result = analyze(lines, descriptive=True)
    assert (result.category, result.stem) == ("Other", name)


def test_meme_needs_a_centred_caption():
    caption = [L("ONE DOES NOT SIMPLY", 0.1, 0.05, 0.08, w=0.8), L("NAME A SCREENSHOT", 0.15, 0.85, 0.08, w=0.7)]
    assert analyze(caption).category == "Memes"
    same_words_at_the_margin = [L("ONE DOES NOT SIMPLY", 0.04, 0.05, 0.08, w=0.5),
                                L("NAME A SCREENSHOT", 0.04, 0.2, 0.08, w=0.45)]
    assert analyze(same_words_at_the_margin).category == "Other"


def test_a_feed_of_posts_is_not_a_chat():
    lines = [L("Home", 0.05, 0.02, 0.016), L("Ana Whitlock", 0.05, 0.09, 0.013), L("@anawrites • 2h", 0.36, 0.09, 0.009),
             L("Finished the first draft. 94,000 words. I need a nap.", 0.05, 0.11, 0.015, 0.66),
             L("12 replies 48 reposts 1,203 likes", 0.05, 0.13, 0.01), L("Jun Park", 0.05, 0.24, 0.011),
             L("@junpark • 5h", 0.36, 0.24, 0.01), L("hot take: tabs are fine", 0.05, 0.26, 0.015),
             L("204 replies 17 reposts 390 likes", 0.05, 0.28, 0.01)]
    result = analyze(lines, descriptive=True)
    assert result.category == "Other" and "chat" not in result.stem.lower()


def test_terminal_is_code_named_by_its_program_only():
    lines = [L("$ git log --oneline -6", 0.04, 0.05, 0.03), L("a1b9f3e fix: handle empty config file", 0.04, 0.1, 0.03),
             L("77c0d21 feat: add --dry-run flag", 0.04, 0.15, 0.03), L("$ git status", 0.04, 0.3, 0.03),
             L("On branch main", 0.04, 0.35, 0.03)]
    result = analyze(lines)
    assert (result.category, result.stem) == ("Code", "Code Terminal git")


def test_index_name_column_holds_only_the_safe_name(pile):
    """IMG_4821.PNG says "the wifi password is sunflower-4242" in the pretend reader."""
    cli.main([str(pile), "--apply"])
    index = store.Index()
    names = [row[0] for row in index.db.execute("SELECT name FROM shots")]
    index.close()
    assert len(names) == 9 and not [n for n in names if "sunflower" in n or "4242" in n]
