"""Scan a folder, plan new names, move files, and undo the move."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import unicodedata
from contextlib import contextmanager
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from datetime import time as dtime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import detect
from .analyze import Analysis, analyze
from .ocr import Engine, Line
from .moves import (Locked, fingerprint, is_locked, is_same_file, move_no_replace, part_name,
                    same_content)
from .store import Index, journal_dir, lock_path, secret_key


@dataclass
class Shot:
    path: Path
    size: int
    mtime_ns: int
    width: int
    height: int
    reason: str
    captured: datetime
    date_source: str
    lines: List[Line] = field(default_factory=list)
    dhash: str = ""
    analysis: Optional[Analysis] = None
    error: str = ""


@dataclass
class Move:
    shot: Shot
    dest: Path


@dataclass
class ScanResult:
    shots: List[Shot]
    other_images: int   # images that do not look like screenshots
    unreadable: int     # image files that could not be opened


# ----------------------------------------------------------------------- scan

def scan(folder: Path, recursive: bool = False, all_images: bool = False,
         skip: Optional[Path] = None) -> ScanResult:
    """Find the screenshots in ``folder``. Nothing is changed."""
    from PIL import Image

    folder = folder.resolve()
    skip = skip.resolve() if skip else None
    shots: List[Shot] = []
    other = unreadable = 0

    if recursive:
        def walk():
            for root, dirs, files in os.walk(folder):
                rootp = Path(root)
                dirs[:] = sorted(
                    d for d in dirs
                    if not d.startswith(".") and (skip is None or (rootp / d).resolve() != skip)
                )
                for name in sorted(files):
                    yield rootp / name
        entries = walk()
    else:
        entries = sorted(p for p in folder.iterdir())

    for path in entries:
        if path.name.startswith(".") or path.suffix.lower() not in detect.IMAGE_EXTENSIONS:
            continue
        if path.is_symlink() or not path.is_file():
            continue
        try:
            with Image.open(path) as im:
                width, height = im.size
            st = path.stat()
        except Exception:
            unreadable += 1
            continue
        reason = detect.screenshot_reason(path.name, width, height)
        if reason is None:
            if not all_images:
                other += 1
                continue
            reason = "all"
        captured, date_source = detect.capture_date(path, st)
        shots.append(Shot(path, st.st_size, st.st_mtime_ns, width, height,
                          reason, captured, date_source))
    return ScanResult(shots, other, unreadable)


# -------------------------------------------------------------------- reading

def dhash(path: Path) -> str:
    """A 64-bit fingerprint of how the picture looks, for spotting look-alikes."""
    from PIL import Image

    with Image.open(path) as im:
        small = im.convert("L").resize((9, 8), Image.LANCZOS)
    px = small.tobytes()
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


PROCESS_THRESHOLD = 24  # below this, starting extra processes costs more than it saves


def _read_with(engine: Engine, path: Path):
    """(lines, fingerprint, error) for one file. One bad image must not stop the run."""
    error = ""
    try:
        raw = [line.to_list() for line in engine(path)]
    except Exception as exc:
        raw, error = [], str(exc)
    try:
        mark = dhash(path)
    except Exception:
        mark = ""
    return raw, mark, error


def _read_one(engine_key: str, path: str):
    from . import ocr
    return _read_with(ocr._FUNCS[engine_key], Path(path))


def read_all(shots: List[Shot], engine_name: str, engine: Engine, index: Optional[Index],
             tick: Callable[[], None] = lambda: None, descriptive: bool = False) -> None:
    """Read the text in every screenshot (re-using saved results) and name it.

    Results are saved as they arrive, so a long first read that is interrupted
    picks up where it stopped the next time.
    """
    todo: List[Shot] = []
    for shot in shots:
        hit = index.cached(shot.path, shot.size, shot.mtime_ns, engine_name) if index else None
        if hit:
            shot.lines = [Line.from_list(item) for item in hit[0]]
            shot.dhash = hit[1] or ""
            shot.analysis = analyze(shot.lines, descriptive)
            if hit[2] != shot.analysis.stem:      # named under the other naming setting
                index.rename(shot.path, shot.analysis.category, shot.analysis.stem)
            tick()
        else:
            todo.append(shot)

    unsaved = 0

    def finish(shot: Shot, outcome) -> None:
        nonlocal unsaved
        raw, shot.dhash, shot.error = outcome
        shot.lines = [Line.from_list(item) for item in raw]
        shot.analysis = analyze(shot.lines, descriptive)
        if index and not shot.error:
            index.put(shot.path, shot.size, shot.mtime_ns, engine_name, raw, shot.dhash,
                      shot.analysis.category, shot.analysis.stem,
                      shot.captured.strftime("%Y-%m-%d"))
            unsaved += 1
            if unsaved >= 50:
                index.db.commit()
                unsaved = 0
        tick()

    builtin = getattr(engine, "__module__", "") == "tidyshots.ocr"
    workers = min(8, os.cpu_count() or 2)
    try:
        if todo and builtin and len(todo) >= PROCESS_THRESHOLD and workers > 1:
            # Many files: separate processes read several screenshots at once.
            with ProcessPoolExecutor(max_workers=workers) as pool:
                jobs = {pool.submit(_read_one, engine_name, str(s.path)): s for s in todo}
                try:
                    for job in as_completed(jobs):
                        finish(jobs[job], job.result())
                except BaseException:
                    for job in jobs:
                        job.cancel()
                    raise
        elif todo:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                jobs = {pool.submit(_read_with, engine, s.path): s for s in todo}
                try:
                    for job in as_completed(jobs):
                        finish(jobs[job], job.result())
                except BaseException:
                    for job in jobs:
                        job.cancel()
                    raise
    finally:
        if index:
            index.db.commit()


# ----------------------------------------------------------------------- plan

def build_plan(shots: List[Shot], dest_root: Path) -> List[Move]:
    """Work out where each screenshot would go. No two files get the same name."""
    def key(name: str) -> str:
        # "é" can be stored two ways; treat both spellings as the same name.
        return unicodedata.normalize("NFC", name).casefold()

    taken: Dict[Path, set] = {}
    moves: List[Move] = []
    for shot in sorted(shots, key=lambda s: (s.captured, s.path.name)):
        a = shot.analysis or Analysis("Other", "Screenshot")
        folder = dest_root / a.category
        if folder not in taken:
            try:
                taken[folder] = {key(p.name) for p in folder.iterdir()}
            except OSError:
                taken[folder] = set()
        # A plain name says little, so the time of day goes in to tell files apart.
        when = f"{shot.captured:%Y-%m-%d}"
        if a.plain and (shot.date_source != "name" or shot.captured.time() != dtime()):
            when = f"{shot.captured:%Y-%m-%d %H.%M}"     # no time when the name gave only a date
        base = f"{when} {a.stem}"
        ext = shot.path.suffix.lower()
        name, n = f"{base}{ext}", 1
        while key(name) in taken[folder]:
            n += 1
            name = f"{base} ({n}){ext}"
        taken[folder].add(key(name))
        moves.append(Move(shot, folder / name))
    return moves


# ---------------------------------------------------------------------- apply

def explain(exc: BaseException) -> str:
    """An operating-system error in plain words."""
    if isinstance(exc, Locked):
        return "it is locked (in Finder: Get Info, untick Locked), so it was left where it is"
    if isinstance(exc, PermissionError):
        return "the computer would not allow it (the folder is read-only or locked)"
    if isinstance(exc, FileExistsError):
        return "a file with that name is already there"
    if isinstance(exc, FileNotFoundError):
        return "the file or folder is no longer there"
    if isinstance(exc, OSError) and exc.errno == 28:
        return "the disk is full"
    if isinstance(exc, OSError) and exc.errno == 30:
        return "the disk is read-only"
    return getattr(exc, "strerror", None) or str(exc)


def _write_private(path: Path, text: str) -> None:
    """Write a whole file in one step, readable only by its owner."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        try:
            os.fsync(handle.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def seal_of(journal: dict, key: bytes) -> str:
    """The signature of a journal: every field, the two folders included."""
    body = {k: v for k, v in journal.items() if k != "seal"}
    text = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hmac.new(key, text.encode("utf-8"), hashlib.sha256).hexdigest()


def _save_journal(path: Path, journal: dict) -> None:
    journal["seal"] = seal_of(journal, secret_key())
    _write_private(path, json.dumps(journal, indent=1, ensure_ascii=False))


@contextmanager
def run_lock(on_wait: Callable[[], None] = lambda: None):
    """Only one tidyshots moves files at a time. Others wait their turn."""
    handle = os.fdopen(os.open(lock_path(), os.O_RDWR | os.O_CREAT, 0o600), "r+")
    try:
        try:
            import fcntl
        except ImportError:          # Windows
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                on_wait()
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                        break
                    except OSError:
                        continue
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            return
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            on_wait()
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    finally:
        handle.close()


def _numbered(dst: Path, n: int) -> Path:
    stem = re.sub(r" \(\d+\)$", "", dst.stem)
    return dst.with_name(f"{stem} ({n}){dst.suffix}")


def _clean(p: str) -> bool:
    return os.path.isabs(p) and os.path.normpath(p) == p and "\x00" not in p


def _within(path: str, root: str, strict: bool = False) -> bool:
    if path == root:
        return not strict
    return path.startswith(root.rstrip(os.sep) + os.sep)


def _really_within(path: str, root: str) -> bool:
    """Inside ``root`` once every shortcut (symlink) on the way is followed."""
    return _within(os.path.realpath(path), root)


def apply_plan(moves: List[Move], folder: Path, index: Optional[Index],
               dest_root: Optional[Path] = None) -> Tuple[Optional[Path], int, List[str]]:
    """Move the files and write a journal that ``undo`` can replay backwards.

    The whole plan is written to the journal before the first file moves, each
    entry marked "moving" and naming the temporary file an unfinished copy
    would have. An entry becomes "moved" once its file has arrived. A run that
    is killed half-way therefore leaves a journal from which ``settle`` can
    work out, file by file, what did and did not happen.

    Returns the journal (None when nothing was moved), how many files moved,
    and a plain-English line for each file that could not be moved.
    """
    secret_key()        # fails here, before anything is touched, if the key is damaged
    if dest_root is None and moves:
        dest_root = moves[0].dest.parent.parent
    folder = Path(os.path.realpath(folder))
    dest_root = Path(os.path.realpath(dest_root)) if dest_root else folder
    root_s, dest_s = str(folder), str(dest_root)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    journal_path = journal_dir() / f"{stamp}.json"
    while journal_path.exists():
        stamp += "x"
        journal_path = journal_dir() / f"{stamp}.json"
    journal = {
        "version": 3,
        "created": datetime.now().isoformat(timespec="seconds"),
        "folder": root_s,
        "dest_root": dest_s,
        "undone": False,
        "created_dirs": [],
        "dir_times": {},
        "moves": [],
    }

    # Remember each folder's own "date modified" so undo can restore that too.
    # Only folders of this run: the tidied folder, the filing folder, and inside them.
    def remember_time(d: Path) -> None:
        key = str(d)
        if key in journal["dir_times"] or not (_within(key, root_s) or _within(key, dest_s)):
            return
        try:
            st = d.stat()
            journal["dir_times"][key] = [st.st_atime_ns, st.st_mtime_ns]
        except OSError:
            pass

    problems: List[str] = []
    todo: List[Tuple[Move, dict]] = []
    for move in moves:
        src, dst = move.shot.path, move.dest
        try:
            if not os.path.lexists(src):
                raise FileNotFoundError(str(src))
            if is_locked(src):
                raise Locked(1, "locked", str(src))
            remember_time(src.parent)
            # Folders are only noted here. Each is made just before its first file
            # moves, so a run that moves nothing leaves no empty folders behind.
            missing = []
            parent = dst.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            remember_time(parent)   # the nearest folder that already exists
            for d in reversed(missing):
                if _within(str(d), dest_s) and str(d) not in journal["created_dirs"]:
                    journal["created_dirs"].append(str(d))
            entry = {"from": str(src), "to": str(dst), "size": os.path.getsize(src),
                     "mark": fingerprint(src), "part": part_name(), "state": "moving"}
        except Exception as exc:
            problems.append(f"{src.name}: {explain(exc)}")
            continue
        journal["moves"].append(entry)
        todo.append((move, entry))

    done = 0
    saved_at = 0.0
    if todo:
        _save_journal(journal_path, journal)     # the whole intent, before anything moves
        saved_at = time.monotonic()
    for move, entry in todo:
        src, dst = move.shot.path, move.dest
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            n = 1
            while True:
                try:
                    move_no_replace(src, dst, entry["part"])
                    break
                except FileExistsError:
                    # Something took that name a moment ago: use the next free one.
                    n += 1
                    if n > 200:
                        raise
                    dst = _numbered(move.dest, n)
                    entry["to"] = str(dst)
                    _save_journal(journal_path, journal)
        except Exception as exc:
            left = ""
            if os.path.lexists(src) and is_same_file(dst, entry["size"], entry["mark"]):
                left = f". A copy could not be cleared away and is at {dst}"
            else:                               # otherwise settle() gets another go later
                journal["moves"].remove(entry)
            problems.append(f"{src.name}: {explain(exc)}{left}")
            continue
        entry["state"] = "moved"
        move.dest = dst
        done += 1
        if index:
            index.moved(src, dst)
            if done % 50 == 0:
                index.db.commit()   # keep the search index in step if the run is cut short
        if time.monotonic() - saved_at > 1.0:
            _save_journal(journal_path, journal)
            saved_at = time.monotonic()
    if journal["moves"]:
        _save_journal(journal_path, journal)
    else:
        # Nothing moved: leave no journal and no empty folders behind.
        for d in sorted(journal["created_dirs"], key=len, reverse=True):
            try:
                os.rmdir(d)
            except OSError:
                pass
        for d, (atime_ns, mtime_ns) in journal["dir_times"].items():
            try:
                os.utime(d, ns=(atime_ns, mtime_ns))
            except OSError:
                pass
        try:
            journal_path.unlink()   # our own empty record
        except OSError:
            pass
    if index:
        index.db.commit()
    return (journal_path if journal["moves"] else None), done, problems


# ----------------------------------------------------------------------- undo

class JournalRefused(Exception):
    """A record of a run asks for something outside the folders of that run."""

    def __init__(self, reasons: List[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


_STATES = ("moving", "moved", "restored", "dropped")


def _good_entry(e) -> bool:
    return (isinstance(e, dict)
            and isinstance(e.get("from"), str) and bool(e["from"])
            and isinstance(e.get("to"), str) and bool(e["to"])
            and isinstance(e.get("size"), int) and not isinstance(e["size"], bool)
            and isinstance(e.get("mark"), str)
            and isinstance(e.get("part"), str)
            and re.fullmatch(r"\.tidyshots-[0-9a-f]{12}\.part", e["part"]) is not None
            and e.get("state") in _STATES)


def load_journal(path: Path) -> Tuple[Optional[dict], str]:
    """Read one record of a run, and check that tidyshots itself wrote it.

    Returns (record, note). The record is None when it must not be used: the
    note is then "damaged" for a file that cannot be read as a record, and
    "altered" for one whose signature does not match its contents. A record
    says which files to move where, so one that fails the check is never
    acted on, not even in part.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "damaged"
    if not isinstance(data, dict) or not isinstance(data.get("seal"), str):
        return None, "damaged"
    key = secret_key(create=False)
    if key is None or not hmac.compare_digest(data["seal"], seal_of(data, key)):
        return None, "altered"
    if not isinstance(data.get("folder"), str) or not isinstance(data.get("dest_root"), str) \
            or not isinstance(data.get("moves"), list) \
            or not isinstance(data.get("created_dirs"), list) \
            or not isinstance(data.get("dir_times"), dict) \
            or not all(_good_entry(e) for e in data["moves"]):
        return None, "damaged"
    return data, ""


def pending(journal: dict) -> List[dict]:
    """The files of a run that are (or may be) still where tidyshots put them."""
    return [e for e in journal["moves"] if e["state"] in ("moved", "moving")]


def waiting_runs() -> List[Tuple[Path, Optional[dict], str]]:
    """Every run that still has files to put back, newest first.

    A record that cannot be used is included with None in place of its data.
    """
    out = []
    for path in sorted(journal_dir().glob("*.json"), reverse=True):
        data, note = load_journal(path)
        if data is None or pending(data):
            out.append((path, data, note))
    return out


def next_journal() -> Optional[Tuple[Path, Optional[dict], str]]:
    """The most recent run that has not been fully undone."""
    runs = waiting_runs()
    return runs[0] if runs else None


def latest_journal() -> Optional[Path]:
    found = next_journal()
    return found[0] if found else None


def set_aside(path: Path) -> Path:
    """Rename a record that cannot be used so later undos can reach the runs before it."""
    target = path.with_name(path.name + ".damaged")
    n = 1
    while target.exists():
        n += 1
        target = path.with_name(f"{path.name}.damaged{n}")
    os.replace(path, target)
    return target


def check_journal(journal: dict) -> List[str]:
    """Reasons this record must not be acted on. Empty when it is safe.

    A second line of defence behind the signature. Every file has to be inside
    the two folders the run recorded: the folder that was tidied and the folder
    the screenshots were filed into. Folders may be removed only at or below
    the filing folder, and dates set only at or below one of the two.
    """
    root, dest = journal["folder"], journal["dest_root"]
    bad: List[str] = []
    for label, p in (("folder", root), ("filing folder", dest)):
        if not _clean(p) or p == os.sep:
            bad.append(f"the {label} it names is not a full, plain path: {p}")
    if bad:
        return bad
    if os.path.isdir(root) and os.path.realpath(root) != root:
        bad.append(f"{root} is now a shortcut to somewhere else")
    if os.path.isdir(dest) and os.path.realpath(dest) != dest:
        bad.append(f"{dest} is now a shortcut to somewhere else")
    for e in pending(journal):
        if not _clean(e["from"]) or not _within(e["from"], root, strict=True) \
                or not _really_within(os.path.dirname(e["from"]), root):
            bad.append(f"it wants to put a file at {e['from']}, outside {root}")
        if not _clean(e["to"]) or not _within(e["to"], dest, strict=True) \
                or not _really_within(os.path.dirname(e["to"]), dest):
            bad.append(f"it names a file at {e['to']}, outside {dest}")
        if e["size"] < 0:
            bad.append(f"it gives an impossible size for {e['to']}")
    for d in journal["created_dirs"]:
        ok = (isinstance(d, str) and _clean(d) and _within(d, dest)
              and _really_within(d, dest) and not os.path.islink(d))
        if not ok:
            bad.append(f"it wants to remove a folder outside {dest}: {d}")
    for d, times in journal["dir_times"].items():
        ok = isinstance(d, str) and _clean(d) and (
            _within(d, root) and _really_within(d, root)
            or _within(d, dest) and _really_within(d, dest))
        try:
            ok = ok and len(times) == 2 and all(
                isinstance(t, int) and not isinstance(t, bool) and 0 < t < 2 ** 62 for t in times)
        except TypeError:
            ok = False
        if not ok:
            bad.append(f"it wants to change the date of a folder it has no business with: {d}")
    return bad


def _clear_part(folder: str, entry: dict, inside: str) -> None:
    """Remove the unfinished copy an interrupted move left behind, if there is one."""
    part = os.path.join(folder, entry["part"])
    if _within(part, inside, strict=True) and os.path.isfile(part) and not os.path.islink(part):
        try:
            os.unlink(part)   # our own temporary file, named in the journal before it was made
        except OSError:
            pass


def settle(journal: dict) -> int:
    """Work out what became of each move that a killed run left half-done.

    For every entry still marked "moving": the unfinished temporary copy is
    removed; if the original is still in place, a complete second copy at the
    destination is removed once it is checked to be identical, and the entry
    is struck off; if only the destination copy exists, the move did finish
    and the entry becomes "moved". Returns how many entries were settled.
    Call only on a journal that has passed ``check_journal``.
    """
    dest = journal["dest_root"]
    settled = 0
    keep = []
    for entry in journal["moves"]:
        if entry["state"] != "moving":
            keep.append(entry)
            continue
        settled += 1
        src, dst = entry["from"], entry["to"]
        _clear_part(os.path.dirname(dst), entry, dest)
        if is_same_file(Path(src), entry["size"], entry["mark"]):
            # The original never left. A full copy beside it is the unfinished move.
            if is_same_file(Path(dst), entry["size"], entry["mark"]) and same_content(src, dst):
                try:
                    os.unlink(dst)
                except OSError:
                    pass
            continue                       # struck off: nothing to undo for this file
        entry["state"] = "moved"           # it arrived (or is gone: undo will say so)
        keep.append(entry)
    journal["moves"] = keep
    return settled


def settle_all() -> None:
    """Tidy up after any run that was killed before it finished. Changes nothing else."""
    for path in sorted(journal_dir().glob("*.json")):
        data, _ = load_journal(path)
        if data is None or not any(e["state"] == "moving" for e in data["moves"]):
            continue
        if check_journal(data):
            continue
        settle(data)
        if not pending(data):
            data["undone"] = True
            for d in sorted(data["created_dirs"], key=len, reverse=True):
                _remove_made_folder(d)      # only if empty: nothing was filed in it
        try:
            _save_journal(path, data)
        except OSError:
            pass


def entry_problem(entry: dict, root_ok: bool = True) -> Optional[dict]:
    """Why this file cannot be put back right now, or None when it can.

    Looks only. Returns the special reason "back" when the file is already in
    its original place, and "twin" when identical copies sit in both places
    (an undo onto another disk that was cut short).
    """
    src, dst = Path(entry["to"]), Path(entry["from"])

    def problem(why: str, text: str) -> dict:
        return {"from": entry["from"], "to": entry["to"], "why": why, "text": text}

    if not os.path.lexists(src):
        if is_same_file(dst, entry["size"], entry["mark"]):
            return problem("back", "")
        return problem("missing", f"{src.name}: no longer where tidyshots put it "
                                  f"(moved, renamed or deleted since). It was in {src.parent}")
    if not is_same_file(src, entry["size"], entry["mark"]):
        return problem("changed", f"{src.name}: this is not the file tidyshots moved (it was "
                                  f"edited or replaced since), so it was left at {src}")
    if not root_ok:
        return problem("no folder", f"{src.name}: its original folder is not there, so it "
                                    f"was left at {src}")
    if os.path.lexists(dst):
        if is_same_file(dst, entry["size"], entry["mark"]) and same_content(src, dst):
            return problem("twin", "")
        return problem("name taken", f"{dst.name}: another file now has that name, so the "
                                     f"screenshot was left at {src}")
    return None


@dataclass
class UndoResult:
    restored: int
    problems: List[dict]
    folder: str
    finished: bool = True          # nothing from this run is left waiting
    dropped: List[dict] = field(default_factory=list)

    def __iter__(self):
        return iter((self.restored, self.problems, self.folder))


def _remove_made_folder(d: str) -> None:
    """Remove a folder tidyshots made, if only Finder's own hidden file is left in it."""
    try:
        names = os.listdir(d)
    except OSError:
        return
    try:
        if names == [".DS_Store"]:
            os.unlink(os.path.join(d, ".DS_Store"))   # Finder's view settings for our own folder
        os.rmdir(d)   # only succeeds when the folder is empty
    except OSError:
        pass


def undo(journal_path: Path, index: Optional[Index], journal: Optional[dict] = None,
         skip_missing: bool = False) -> UndoResult:
    """Put every file back under its original name, in its original place.

    A file that cannot be put back right now stays on record, so a later
    ``undo`` tries it again. With ``skip_missing`` the files that are gone or
    have been changed are taken off the record instead.

    Raises JournalRefused, having changed nothing, if the record names any
    path outside the two folders of its own run.
    """
    if journal is None:
        journal, note = load_journal(journal_path)
        if journal is None:
            raise ValueError(f"{note} journal: {journal_path}")
    reasons = check_journal(journal)
    if reasons:
        raise JournalRefused(reasons)
    settle(journal)
    root = journal["folder"]
    root_ok = os.path.isdir(root)
    restored = 0
    problems: List[dict] = []
    dropped: List[dict] = []
    for entry in reversed(journal["moves"]):
        if entry["state"] != "moved":
            continue
        src, dst = Path(entry["to"]), Path(entry["from"])
        _clear_part(str(dst.parent), entry, root)     # from an undo that was cut short
        trouble = entry_problem(entry, root_ok)
        if trouble is not None and trouble["why"] == "twin":
            # An earlier undo copied the file back and was stopped before it
            # removed the tidy copy. The two are identical: finish the job.
            try:
                os.unlink(src)
                trouble = None
            except OSError as exc:
                trouble = {"from": entry["from"], "to": entry["to"], "why": "blocked",
                           "text": f"{src.name}: {explain(exc)}. It is still at {src}"}
        elif trouble is None:
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                move_no_replace(src, dst, entry["part"])
            except FileExistsError:
                trouble = {"from": entry["from"], "to": entry["to"], "why": "name taken",
                           "text": f"{dst.name}: another file now has that name, so the "
                                   f"screenshot was left at {src}"}
            except Exception as exc:
                trouble = {"from": entry["from"], "to": entry["to"], "why": "blocked",
                           "text": f"{src.name}: {explain(exc)}. It is still at {src}"}
        if trouble is None:
            entry["state"] = "restored"
            restored += 1
            if index:
                index.moved(src, dst)
        elif trouble["why"] == "back":
            entry["state"] = "restored"
        elif skip_missing and trouble["why"] in ("missing", "changed"):
            entry["state"] = "dropped"
            dropped.append(trouble)
        else:
            problems.append(trouble)
    finished = not pending(journal)
    # Remove the folders tidyshots made, but only if they are empty again.
    for d in sorted(journal["created_dirs"], key=len, reverse=True):
        _remove_made_folder(d)
    if finished:
        for d, times in journal["dir_times"].items():
            try:
                os.utime(d, ns=(times[0], times[1]))
            except OSError:
                pass
        journal["undone"] = True
        journal["undone_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        _save_journal(journal_path, journal)
    except OSError:
        pass
    if index:
        index.db.commit()
    return UndoResult(restored, problems, root, finished, dropped)


def drop_blank_guesses(shots: List[Shot]) -> Tuple[List[Shot], List[Shot]]:
    """Leave alone any picture that was only guessed to be a screenshot from its
    size and turned out to have no text in it: most likely a photo or wallpaper."""
    keep, dropped = [], []
    for shot in shots:
        (dropped if shot.reason == "size" and not shot.lines else keep).append(shot)
    return keep, dropped


# ----------------------------------------------------------------- duplicates

def _same_words(a: Shot, b: Shot) -> bool:
    """Mostly the same text. Stops two plain dark screens counting as twins."""
    wa = {w.lower() for l in a.lines for w in l.text.split()}
    wb = {w.lower() for l in b.lines for w in l.text.split()}
    if not wa and not wb:
        return True
    return len(wa & wb) / max(1, len(wa | wb)) >= 0.6


def near_duplicates(shots: List[Shot], max_distance: int = 4) -> List[List[Shot]]:
    """Groups of screenshots that look almost identical. A report, nothing more."""
    items = [(int(s.dhash, 16), s) for s in shots if s.dhash]
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(items)):
        hi, si = items[i]
        for j in range(i + 1, len(items)):
            hj, sj = items[j]
            if bin(hi ^ hj).count("1") <= max_distance:
                # Same look is not enough for two different sizes of screen.
                ri, rj = si.width / si.height, sj.width / sj.height
                if abs(ri - rj) < 0.02 and _same_words(si, sj):
                    parent[find(i)] = find(j)
    groups: Dict[int, List[Shot]] = {}
    for i, (_, shot) in enumerate(items):
        groups.setdefault(find(i), []).append(shot)
    return [sorted(g, key=lambda s: s.path.name) for g in groups.values() if len(g) > 1]
