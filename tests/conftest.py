import hashlib
import os
from pathlib import Path

import pytest

from tidyshots import ocr
from tidyshots.demo import make_demo


@pytest.fixture(autouse=True)
def private_home(tmp_path, monkeypatch):
    """Keep the index and journals of every test inside its own temp folder."""
    home = tmp_path / "tidyshots-home"
    monkeypatch.setenv("TIDYSHOTS_HOME", str(home))
    monkeypatch.delenv("TIDYSHOTS_ENGINE", raising=False)
    monkeypatch.setenv("COLUMNS", "200")
    return home


@pytest.fixture(scope="session")
def rendered(tmp_path_factory):
    """The made-up screenshots, drawn once per test run."""
    folder = tmp_path_factory.mktemp("rendered")
    make_demo(folder)
    return folder


@pytest.fixture
def pile(rendered, tmp_path):
    """A fresh copy of the made-up screenshots that a test may move around."""
    import shutil

    folder = tmp_path / "Desktop copy"
    shutil.copytree(rendered, folder, copy_function=shutil.copy2)
    return folder


def snapshot(folder: Path) -> dict:
    """Every file and folder under ``folder`` with size, content hash and dates."""
    out = {".": ("dir", os.stat(folder).st_mtime_ns)}
    for path in sorted(folder.rglob("*")):
        rel = str(path.relative_to(folder))
        st = path.stat()
        if path.is_dir():
            out[rel] = ("dir", st.st_mtime_ns)
        else:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            out[rel] = ("file", st.st_size, st.st_mtime_ns, digest)
    return out


needs_ocr = pytest.mark.skipif(
    not ocr.available_engines(), reason="no text-recognition engine on this machine"
)
