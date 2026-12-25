"""Text recognition behind one interface.

Every engine returns a list of :class:`Line` with positions as fractions of
the image (0..1, measured from the top-left corner), so the rest of the tool
never needs to know which engine produced them.

Engines:
    vision     Apple's Vision framework (macOS, nothing to download)
    tesseract  the `tesseract` program, if it is installed
    rapidocr   the optional `rapidocr-onnxruntime` package
"""

from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional


class OcrUnavailable(Exception):
    """No text-recognition engine can be used on this machine."""


@dataclass
class Line:
    text: str
    x: float  # left edge, 0..1
    y: float  # top edge, 0..1
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def right(self) -> float:
        return self.x + self.w

    def to_list(self) -> list:
        return [self.text, round(self.x, 4), round(self.y, 4), round(self.w, 4), round(self.h, 4)]

    @classmethod
    def from_list(cls, item: list) -> "Line":
        return cls(item[0], float(item[1]), float(item[2]), float(item[3]), float(item[4]))


Engine = Callable[[Path], List[Line]]


def _sorted(lines: List[Line]) -> List[Line]:
    return sorted((l for l in lines if l.text.strip()), key=lambda l: (round(l.y, 2), l.x))


# --------------------------------------------------------------- Apple Vision

def _vision_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import Vision  # noqa: F401
    except Exception:
        return False
    return True


def vision_ocr(path: Path, fast: bool = False) -> List[Line]:
    import objc
    import Vision
    from Foundation import NSURL

    out: List[Line] = []
    with objc.autorelease_pool():
        url = NSURL.fileURLWithPath_(str(path))
        handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(
            Vision.VNRequestTextRecognitionLevelFast if fast
            else Vision.VNRequestTextRecognitionLevelAccurate
        )
        # Spell-correction is off: it is slower and it "fixes" code, names and prices.
        request.setUsesLanguageCorrection_(False)
        if os.environ.get("TIDYSHOTS_AUTOLANG") != "0" and request.respondsToSelector_(
                "setAutomaticallyDetectsLanguage:"):
            request.setAutomaticallyDetectsLanguage_(True)   # Japanese, Chinese, German, ...
        ok, error = handler.performRequests_error_([request], None)
        if not ok:
            raise RuntimeError(str(error) if error else "Vision could not read the image")
        for obs in request.results() or []:
            candidates = obs.topCandidates_(1)
            if not candidates:
                continue
            box = obs.boundingBox()  # fractions, origin at the bottom-left
            x, y = box.origin.x, box.origin.y
            w, h = box.size.width, box.size.height
            out.append(Line(str(candidates[0].string()), x, 1.0 - y - h, w, h))
    return _sorted(out)


# ------------------------------------------------------------------ Tesseract

def _tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def tesseract_ocr(path: Path) -> List[Line]:
    from PIL import Image, ImageOps, ImageStat

    with Image.open(path) as im:
        width, height = im.size
        grey = im.convert("L")
    # Tesseract reads dark-on-light far better, so flip dark-mode screenshots.
    if ImageStat.Stat(grey).mean[0] < 110:
        grey = ImageOps.invert(grey)
    fd, tmp = tempfile.mkstemp(suffix=".png", prefix="tidyshots-")
    os.close(fd)
    try:
        grey.save(tmp)
        proc = subprocess.run(
            ["tesseract", tmp, "stdout", "--psm", "11", "tsv"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    finally:
        try:
            os.unlink(tmp)  # our own temporary copy, never the user's file
        except OSError:
            pass
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "tesseract failed")

    groups: dict = {}
    reader = csv.DictReader(io.StringIO(proc.stdout), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        word = (row.get("text") or "").strip()
        try:
            conf = float(row.get("conf") or -1)
        except ValueError:
            conf = -1
        if not word or conf < 30:
            continue
        key = (row["block_num"], row["par_num"], row["line_num"])
        left, top = int(row["left"]), int(row["top"])
        w, h = int(row["width"]), int(row["height"])
        g = groups.setdefault(key, {"words": [], "l": left, "t": top, "r": left + w, "b": top + h})
        g["words"].append(word)
        g["l"], g["t"] = min(g["l"], left), min(g["t"], top)
        g["r"], g["b"] = max(g["r"], left + w), max(g["b"], top + h)

    out = [
        Line(" ".join(g["words"]), g["l"] / width, g["t"] / height,
             (g["r"] - g["l"]) / width, (g["b"] - g["t"]) / height)
        for g in groups.values()
    ]
    return _sorted(out)


# ------------------------------------------------------------------- RapidOCR

_rapid = None


def _rapidocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except Exception:
        return False
    return True


def rapidocr_ocr(path: Path) -> List[Line]:
    global _rapid
    from PIL import Image

    if _rapid is None:
        from rapidocr_onnxruntime import RapidOCR
        _rapid = RapidOCR()
    with Image.open(path) as im:
        width, height = im.size
    result, _ = _rapid(str(path))
    out: List[Line] = []
    for box, text, _score in result or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        out.append(Line(str(text), min(xs) / width, min(ys) / height,
                        (max(xs) - min(xs)) / width, (max(ys) - min(ys)) / height))
    return _sorted(out)


# ------------------------------------------------------------------ selection

_ENGINES = {
    "vision": (_vision_available, vision_ocr),
    "tesseract": (_tesseract_available, tesseract_ocr),
    "rapidocr": (_rapidocr_available, rapidocr_ocr),
}

_INSTALL_HELP = {
    "darwin": "Reinstall tidyshots (pipx reinstall tidyshots) so the Apple Vision bridge is included.",
    "win32": 'Install one: "winget install UB-Mannheim.TesseractOCR", '
             'or "pipx inject tidyshots rapidocr-onnxruntime".',
    "linux": 'Install one: "sudo apt install tesseract-ocr" (or your distro\'s package), '
             'or "pipx inject tidyshots rapidocr-onnxruntime".',
}


def available_engines() -> List[str]:
    return [name for name, (check, _) in _ENGINES.items() if check()]


def vision_fast_ocr(path: Path) -> List[Line]:
    return vision_ocr(path, fast=True)


# Looked up by key so worker processes can find the function by name.
_FUNCS = {
    "vision": vision_ocr,
    "vision-fast": vision_fast_ocr,
    "tesseract": tesseract_ocr,
    "rapidocr": rapidocr_ocr,
}


def read_file(key: str, path: str) -> list:
    """Read one image with the engine called ``key``. Runs inside worker processes."""
    return [line.to_list() for line in _FUNCS[key](Path(path))]


def get_engine(name: Optional[str] = None, fast: bool = False) -> "tuple[str, Engine]":
    """Pick a text-recognition engine. ``name`` or TIDYSHOTS_ENGINE forces one.

    Returns the engine's key and its function. ``fast`` trades some accuracy
    for speed where the engine offers that choice (Apple Vision).
    """
    key, fn = _pick(name)
    if fast and key == "vision":
        return "vision-fast", vision_fast_ocr
    return key, fn


def _pick(name: Optional[str]) -> "tuple[str, Engine]":
    name = (name or os.environ.get("TIDYSHOTS_ENGINE") or "auto").lower()
    if name != "auto":
        if name not in _ENGINES:
            raise OcrUnavailable(
                f'"{name}" is not a text reader tidyshots knows. Choose one of: '
                + ", ".join(_ENGINES) + "."
            )
        check, fn = _ENGINES[name]
        if not check():
            raise OcrUnavailable(f'The "{name}" text reader is not installed on this computer.')
        return name, fn
    for candidate, (check, fn) in _ENGINES.items():
        if check():
            return candidate, fn
    platform = "linux" if sys.platform.startswith("linux") else sys.platform
    raise OcrUnavailable(
        "tidyshots needs a text reader to read your screenshots, and none was found.\n"
        + _INSTALL_HELP.get(platform, _INSTALL_HELP["linux"])
    )
