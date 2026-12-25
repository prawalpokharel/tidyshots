"""Moving one file safely.

Two promises are kept here:

* a move never replaces a file that is already at the destination, even when
  two programs are moving files into the same folder at the same moment;
* a move either completes or leaves the original exactly where it was. There
  is never a stray copy left behind.
"""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import sys
from pathlib import Path

_EDGE = 64 * 1024
_NO_HARD_LINKS = {errno.EXDEV, errno.EPERM, errno.ENOTSUP, errno.ENOSYS, errno.EMLINK,
                  getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)}


def fingerprint(path: Path) -> str:
    """A quick identity check for a file: its size plus its first and last 64 KB."""
    size = os.path.getsize(path)
    h = hashlib.sha256(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(_EDGE))
        if size > _EDGE * 2:
            f.seek(size - _EDGE)
            h.update(f.read(_EDGE))
        elif size > _EDGE:
            h.update(f.read())
    return h.hexdigest()[:32]


def _full_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def is_same_file(path: Path, size: int, mark: str) -> bool:
    """True when ``path`` is a regular file with the recorded size and fingerprint."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        return os.path.getsize(path) == size and fingerprint(path) == mark
    except OSError:
        return False


class Locked(PermissionError):
    """The file is marked as locked (Finder: Get Info, Locked), so it cannot be moved."""


def is_locked(path: Path) -> bool:
    flags = getattr(os.lstat(path), "st_flags", 0)
    return bool(flags & 0x00020002)          # user or system "immutable"


def same_content(a: Path, b: Path) -> bool:
    """True when two regular files hold exactly the same bytes."""
    try:
        if os.path.islink(a) or os.path.islink(b):
            return False
        if os.path.samefile(a, b):
            return True
        return os.path.getsize(a) == os.path.getsize(b) and _full_hash(a) == _full_hash(b)
    except OSError:
        return False


def part_name() -> str:
    """A name for an unfinished copy. It is written into the journal beforehand."""
    return f".tidyshots-{os.urandom(6).hex()}.part"


def move_no_replace(src: Path, dst: Path, part: str = "") -> None:
    """Move ``src`` to ``dst``. Raises FileExistsError if ``dst`` exists.

    On the same disk this links the file under its new name (which the system
    refuses if the name is taken) and then removes the old name, so the file
    itself, with its dates, tags and comments, is never copied. Across disks it
    makes a verified copy that keeps those details and only then removes the
    original. If the original cannot be removed, the new name or copy is taken
    away again and the error is raised.

    ``part`` is the name the unfinished copy has while it is being written, in
    the destination folder. The caller records it first, so that a copy cut
    short by a crash or a power cut can be found and cleared away later.
    """
    src, dst = Path(src), Path(dst)
    if is_locked(src):
        raise Locked(errno.EPERM, "the file is locked", str(src))
    if not _move_on_same_disk(src, dst):
        _copy_then_remove(src, dst, part)


def _move_on_same_disk(src: Path, dst: Path) -> bool:
    """Rename without copying. False when the two places are on different disks."""
    if sys.platform == "darwin" and _mac_rename_excl(src, dst):
        return True
    try:
        os.link(src, dst)
    except FileExistsError:
        raise
    except OSError as exc:
        if exc.errno not in _NO_HARD_LINKS:
            raise
        return False
    try:
        os.unlink(src)   # the same file is safely at dst under its new name
    except OSError:
        try:
            if os.path.samefile(src, dst):
                os.unlink(dst)   # take back the second name; the original never moved
        except OSError:
            pass
        raise
    return True


_libc = None


def _mac_libc():
    global _libc
    if _libc is None:
        import ctypes
        import ctypes.util

        _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    return _libc


def _mac_rename_excl(src: Path, dst: Path) -> bool:
    """Rename in one step that fails if the new name is taken (same disk only).

    True when the file was renamed. False when this disk cannot do it, so the
    caller should use another way. Any real refusal is raised.
    """
    import ctypes

    try:
        fn = _mac_libc().renamex_np
    except AttributeError:
        return False
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(os.fsencode(src), os.fsencode(dst), 0x4) == 0:      # RENAME_EXCL
        return True
    err = ctypes.get_errno()
    if err == errno.EEXIST:
        raise FileExistsError(err, os.strerror(err), str(dst))
    if err in (errno.EXDEV, errno.ENOTSUP, errno.EINVAL, errno.ENOSYS):
        return False
    raise OSError(err, os.strerror(err), str(dst))


def _rename_no_replace(src: Path, dst: Path) -> None:
    """Same-folder rename that fails if ``dst`` exists."""
    if sys.platform == "darwin" and _mac_rename_excl(src, dst):
        return
    os.link(src, dst)        # raises FileExistsError if the name is taken
    os.unlink(src)


def _copy_then_remove(src: Path, dst: Path, part: str = "") -> None:
    """Move to another disk: copy under a temporary name, check it, then swap.

    The finished name only ever appears with the complete, verified contents,
    and the original is removed last.
    """
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "File exists", str(dst))
    if not os.access(src.parent, os.W_OK):
        # The original could not be removed afterwards, so do not start a copy.
        raise PermissionError(errno.EACCES, "Permission denied", str(src))
    tmp = dst.with_name(part or part_name())
    placed = False
    try:
        try:
            _copy_exclusive(src, tmp)
        except FileExistsError as exc:    # the temporary name, not the real one
            raise OSError(errno.EBUSY, "a leftover unfinished copy is in the way", str(tmp)) from exc
        _flush(tmp)
        if os.path.getsize(src) != os.path.getsize(tmp) or _full_hash(src) != _full_hash(tmp):
            raise OSError(errno.EIO, "the copy did not match the original", str(dst))
        _rename_no_replace(tmp, dst)
        placed = True
        _flush(dst.parent)
        os.unlink(src)
    except BaseException:
        for leftover in ([dst] if placed else []) + [tmp]:
            try:
                if os.path.lexists(leftover):
                    os.unlink(leftover)   # our own copy, made a moment ago
            except OSError:
                pass
        raise


def _flush(path: Path) -> None:
    """Ask the system to put a file (or a folder's list of names) on the disk now."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _copy_exclusive(src: Path, dst: Path) -> bool:
    """Copy data and details to a name that must not exist yet. True once created."""
    st = os.stat(src)
    if sys.platform == "darwin":
        _mac_copyfile(src, dst)          # data, dates, permissions, tags, comments
        _keep_group(dst, st)
        _mac_keep_creation_date(dst, st)
        return True
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out, open(src, "rb") as inp:
        shutil.copyfileobj(inp, out, 1024 * 1024)
        out.flush()
        os.fsync(out.fileno())
    _keep_group(dst, st)
    shutil.copystat(src, dst)            # dates, permissions and extended attributes
    return True


def _keep_group(dst: Path, st: os.stat_result) -> None:
    """A new file takes its folder's group. Give the copy the original's when allowed."""
    try:
        if os.stat(dst).st_gid != st.st_gid:
            os.chown(dst, -1, st.st_gid)
    except (OSError, AttributeError):
        pass


def _mac_copyfile(src: Path, dst: Path) -> None:
    import ctypes

    libc = _mac_libc()
    copyfile_all = 0x1 | 0x2 | 0x4 | 0x8      # ACL | STAT | XATTR | DATA
    copyfile_excl = 1 << 17                   # fail if the destination exists
    libc.copyfile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
    libc.copyfile.restype = ctypes.c_int
    if libc.copyfile(os.fsencode(src), os.fsencode(dst), None, copyfile_all | copyfile_excl) != 0:
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            raise FileExistsError(err, os.strerror(err), str(dst))
        if os.path.lexists(dst):
            try:
                os.unlink(dst)
            except OSError:
                pass
        raise OSError(err, os.strerror(err), str(dst))


def _mac_keep_creation_date(dst: Path, st: os.stat_result) -> None:
    """Give the copy the original's creation date as well as its modified date.

    macOS moves a file's creation date back whenever the modified date is set
    to something earlier, so set the creation date first and the real modified
    date second.
    """
    born = getattr(st, "st_birthtime", None)
    try:
        if born and born <= st.st_mtime:
            born_ns = int(born * 1_000_000_000)
            os.utime(dst, ns=(st.st_atime_ns, born_ns))
        os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    except OSError:
        pass
