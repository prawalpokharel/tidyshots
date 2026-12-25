"""Where tidyshots keeps its own files: the text index and the undo journals.

Everything lives in one folder on this computer and is never uploaded.
Set TIDYSHOTS_HOME to move it somewhere else.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Iterable, List, Optional

from .analyze import has_cjk


MARKER = ".tidyshots-home"
_OWN_FILES = {"index.db", "index.db-journal", "index.db-wal", "index.db-shm", "lock", "key",
              MARKER}
_JOURNAL_FILE = re.compile(r"^\d{8}-\d{6}-\d+x*\.json(\.tmp|\.damaged\d*)?$")


class NotOurFolder(Exception):
    """The folder chosen for tidyshots' own files already holds something else."""

    def __init__(self, folder: Path):
        super().__init__(str(folder))
        self.folder = folder


def _base() -> Path:
    override = os.environ.get("TIDYSHOTS_HOME")
    if override:
        return Path(override).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "tidyshots"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "tidyshots"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "tidyshots"


def home_exists() -> bool:
    """True when tidyshots has a data folder already. Never creates one."""
    return (_base() / MARKER).is_file()


def check_home() -> Path:
    """Refuse a folder that is not ours. Looks only: nothing is made or changed."""
    base = _base()
    if base.is_symlink() or (base.exists() and not base.is_dir()):
        raise NotOurFolder(base)
    if base.exists() and not (base / MARKER).is_file() and any(base.iterdir()):
        raise NotOurFolder(base)
    return base


def data_dir() -> Path:
    """The folder for tidyshots' own files, made on first use.

    A small marker file shows the folder is ours. Only a new or empty folder
    is ever taken over. One that has anything in it and no marker is refused
    untouched, whatever the files in it are called, so tidyshots can never
    lock or clear out a folder it did not make.
    """
    base = check_home()
    if not (base / MARKER).is_file():
        base.mkdir(parents=True, exist_ok=True)
        os.close(os.open(base / MARKER, os.O_WRONLY | os.O_CREAT, 0o600))
    _owner_only(base, 0o700)
    return base


class KeyDamaged(Exception):
    """The signing key file is empty or cut short."""

    def __init__(self, path: Path):
        super().__init__(str(path))
        self.path = path


def secret_key(create: bool = True) -> Optional[bytes]:
    """A random secret made once per install, used to sign the undo journals.

    A journal says which files to move where, so undo acts only on journals
    that carry a signature made with this key. The key is written to a
    temporary file and then given its real name in one step, so no reader ever
    sees it half-written. Returns None when there is no usable key and
    ``create`` is off. Raises KeyDamaged when the file is there but too short
    and a key is needed.
    """
    path = data_dir() / "key"
    give_up = time.monotonic() + 1.0
    while True:
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            data = None
        if data is not None:
            if len(data) >= 32:
                return data
            if time.monotonic() < give_up:
                time.sleep(0.02)          # perhaps still being written by an older version
                continue
            if create:
                raise KeyDamaged(path)
            return None                   # nothing signed with it can be checked
        if not create:
            return None
        tmp = path.with_name(f"key.{os.getpid()}.{os.urandom(4).hex()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(os.urandom(32))
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.link(tmp, path)        # appears complete, and only if no key exists yet
            except FileExistsError:
                pass                      # another run made one this instant: read theirs
        finally:
            os.unlink(tmp)                # our own temporary file


def lock_path() -> Path:
    return data_dir() / "lock"


def _owner_only(path: Path, mode: int) -> None:
    """Screenshot text is private: keep other accounts on this computer out."""
    try:
        if (path.stat().st_mode & 0o777) != mode:
            os.chmod(path, mode)
    except OSError:
        pass


def journal_dir() -> Path:
    d = data_dir() / "journal"
    d.mkdir(parents=True, exist_ok=True)
    _owner_only(d, 0o700)
    return d


def index_path() -> Path:
    return data_dir() / "index.db"


class Index:
    """A small SQLite file holding the text read from each screenshot."""

    def __init__(self, path: Optional[Path] = None):
        self.path = path or index_path()
        if not self.path.exists():
            os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600))
        _owner_only(self.path, 0o600)
        # Two runs may share this file: wait for the other one, never crash on it.
        try:
            self.db = sqlite3.connect(str(self.path), timeout=60)
            self.db.execute("PRAGMA busy_timeout = 60000")
            try:
                self.db.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError:
                pass                      # another run is switching it right now
            self._make_table()
        except sqlite3.OperationalError as exc:
            raise IndexBusy(str(exc)) from exc

    def _make_table(self) -> None:
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS shots (
                   path TEXT PRIMARY KEY,
                   size INTEGER, mtime_ns INTEGER,
                   engine TEXT, lines TEXT, text TEXT, dhash TEXT,
                   category TEXT, name TEXT, captured TEXT
               )"""
        )
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    def cached(self, path: Path, size: int, mtime_ns: int, engine: str):
        row = self.db.execute(
            "SELECT lines, dhash, name FROM shots "
            "WHERE path=? AND size=? AND mtime_ns=? AND engine=?",
            (str(path), size, mtime_ns, engine),
        ).fetchone()
        if not row:
            return None
        return json.loads(row[0]), row[1], row[2]

    def rename(self, path: Path, category: str, name: str) -> None:
        self.db.execute("UPDATE shots SET category=?, name=? WHERE path=?",
                        (category, name, str(path)))

    def put(self, path: Path, size: int, mtime_ns: int, engine: str, lines: list,
            dhash: str, category: str, name: str, captured: str) -> None:
        text = "\n".join(item[0] for item in lines)
        self.db.execute(
            "INSERT OR REPLACE INTO shots VALUES (?,?,?,?,?,?,?,?,?,?)",
            (str(path), size, mtime_ns, engine, json.dumps(lines, ensure_ascii=False),
             text, dhash, category, name, captured),
        )

    def moved(self, old: Path, new: Path) -> None:
        has_old = self.db.execute("SELECT 1 FROM shots WHERE path=?", (str(old),)).fetchone()
        if not has_old:
            return   # the entry already has the right path (or was never saved)
        self.db.execute("DELETE FROM shots WHERE path=?", (str(new),))
        self.db.execute("UPDATE shots SET path=? WHERE path=?", (str(new), str(old)))

    def search(self, terms: Iterable[str]) -> List[dict]:
        terms = [t.lower() for t in terms if t.strip()]
        rows = self.db.execute("SELECT path, text, category, captured FROM shots").fetchall()
        phrase = " ".join(terms)
        results = []
        for path, text, category, captured in rows:
            hay = (text + "\n" + Path(path).name).lower()
            flat = " ".join(hay.split())
            squashed = flat.replace(" ", "")   # Chinese and Japanese are written without spaces
            if not all(t in flat or (has_cjk(t) and t in squashed) for t in terms):
                continue
            score = sum(flat.count(t) for t in terms) + (10 if phrase in flat else 0)
            results.append({"path": path, "text": text, "category": category,
                            "captured": captured, "score": score})
        results.sort(key=lambda r: (-r["score"], r["captured"] or ""), reverse=False)
        return results

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM shots").fetchone()[0]


class IndexBusy(Exception):
    """Another tidyshots has the text index open and did not let go in time."""


def erase_everything() -> List[str]:
    """Remove the text index, the undo journals and the folder that holds them.

    Only files tidyshots wrote itself are removed, each recognised by its exact
    name. Anything else in the folder is left alone. Returns what was removed.
    """
    check_home()
    if not home_exists():
        return []
    base = data_dir()
    removed = []
    journal = base / "journal"
    ours = [base / name for name in sorted(_OWN_FILES - {MARKER})]
    ours += sorted(p for p in base.iterdir() if re.fullmatch(r"key\.\d+\.[0-9a-f]{8}\.tmp", p.name))
    if journal.is_dir() and not journal.is_symlink():
        ours += [p for p in sorted(journal.iterdir()) if _JOURNAL_FILE.match(p.name)]
    for path in ours:
        if path.is_file() and not path.is_symlink():
            path.unlink()
            removed.append(str(path))
    try:
        journal.rmdir()   # only when nothing else is in it
        removed.append(str(journal))
    except OSError:
        pass
    try:
        if sorted(p.name for p in base.iterdir()) == [MARKER]:
            (base / MARKER).unlink()
            base.rmdir()
            removed.append(str(base))
    except OSError:
        pass
    return removed
