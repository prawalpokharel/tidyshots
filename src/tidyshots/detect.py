"""Decide whether an image file is a screenshot, and when it was taken."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

# Filenames that screenshot tools produce. Matching is case-insensitive.
_NAME_PATTERNS = [
    r"^screen ?shot\b",                 # macOS, Windows, Android, GNOME, many others
    r"^screenshot[_\- ]",               # Screenshot_2026..., Screenshot-2026...
    r"^screen ?capture\b",
    r"^screen ?recording\b.*\.(png|jpe?g)$",
    r"^cleanshot\b",                    # CleanShot X
    r"^capture d.{1,3}cran\b",          # French macOS/Windows
    r"^bildschirmfoto\b",               # German macOS
    r"^captura de (pantalla|tela)\b",   # Spanish / Portuguese
    r"^schermafbeelding\b",             # Dutch
    r"^istantanea schermo\b|^screenshot_?\d",
    r"^snip(aste)?[_\- ]",              # Snipaste
    r"^snap\d|^snag-?\d",               # Snagit
    r"^\d{4}-\d{2}-\d{2} \d{2}_\d{2}_\d{2}-",   # Greenshot
    r"^scrnli_|^firefox_screenshot|^screencapture-",  # browser extensions
    r"^flameshot|^shutter_|^spectacle",
    r"^lightshot|^gyazo",
    r"^simulator screen ?shot\b",
]
_NAME_RE = re.compile("|".join(f"(?:{p})" for p in _NAME_PATTERNS), re.IGNORECASE)

# Pixel sizes of real screens (portrait for phones and tablets, landscape for
# computers). A PNG with exactly one of these sizes is almost always a
# screenshot even when the name gives nothing away, e.g. IMG_4821.PNG.
_PHONE_SIZES = {
    (640, 1136), (750, 1334), (828, 1792), (1080, 1920), (1242, 2208),
    (1125, 2436), (1242, 2688), (1080, 2340), (1170, 2532), (1284, 2778),
    (1179, 2556), (1290, 2796), (1206, 2622), (1320, 2868), (1260, 2736),
    (720, 1280), (720, 1520), (720, 1560), (720, 1600), (1080, 2160),
    (1080, 2220), (1080, 2244), (1080, 2280), (1080, 2310), (1080, 2316),
    (1080, 2376), (1080, 2388), (1080, 2400), (1080, 2408), (1080, 2412),
    (1080, 2424), (1080, 2460), (1008, 2244), (1344, 2992), (1280, 2856),
    (1440, 2560), (1440, 2880), (1440, 2960), (1440, 3040), (1440, 3088),
    (1440, 3120), (1440, 3200), (1440, 3216), (1220, 2712), (1264, 2780),
    (1536, 2048), (1620, 2160), (1640, 2360), (1668, 2224), (1668, 2388),
    (1488, 2266), (2048, 2732), (2064, 2752), (1600, 2560), (1200, 2000),
}
_DESKTOP_SIZES = {
    (1280, 720), (1280, 800), (1280, 1024), (1366, 768), (1440, 900),
    (1470, 956), (1512, 982), (1536, 864), (1600, 900), (1680, 1050),
    (1728, 1117), (1920, 1080), (1920, 1200), (2048, 1152), (2240, 1260),
    (2256, 1504), (2304, 1440), (2560, 1080), (2560, 1440), (2560, 1600),
    (2560, 1664), (2880, 1620), (2880, 1800), (2880, 1864), (2940, 1912),
    (3024, 1964), (3200, 1800), (3420, 2214), (3440, 1440), (3456, 2234),
    (3840, 1600), (3840, 2160), (4096, 2304), (4480, 2520), (5120, 1440),
    (5120, 2880), (6016, 3384),
}


def is_screen_size(width: int, height: int) -> bool:
    return (
        (width, height) in _PHONE_SIZES
        or (height, width) in _PHONE_SIZES
        or (width, height) in _DESKTOP_SIZES
        or (height, width) in _DESKTOP_SIZES
    )


def screenshot_reason(name: str, width: int, height: int) -> Optional[str]:
    """Return why this file looks like a screenshot, or None when it does not."""
    if _NAME_RE.search(name):
        return "name"
    if Path(name).suffix.lower() == ".png" and is_screen_size(width, height):
        return "size"
    return None


# Dates written into filenames. Each pattern captures year, month, day.
_DATE_RES = [
    re.compile(r"(?<!\d)(20\d{2})[-._](\d{2})[-._](\d{2})(?!\d)"),   # 2026-03-14
    re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)"),             # 20260314
]


_TIME_RE = re.compile(
    r"(?:\s*at\s*|[\s_T-]+)(\d{1,2})[.:h-]?(\d{2})(?:[.:-]?(\d{2}))?(?!\d{3,})(?:\s*([AaPp])[Mm])?")


def when_from_name(name: str) -> Optional[datetime]:
    """The date in a filename, with the time of day when one follows it."""
    for rx in _DATE_RES:
        for m in rx.finditer(name):
            try:
                day = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
            t = _TIME_RE.match(name, m.end())
            if t:
                hour, minute, second = int(t.group(1)), int(t.group(2)), int(t.group(3) or 0)
                if t.group(4) and hour <= 12:
                    hour = hour % 12 + (12 if t.group(4).lower() == "p" else 0)
                if hour < 24 and minute < 60 and second < 60:
                    return day.replace(hour=hour, minute=minute, second=second)
            return day
    return None


def date_from_name(name: str) -> Optional[datetime]:
    found = when_from_name(name)
    return found.replace(hour=0, minute=0, second=0) if found else None


def capture_date(path: Path, stat) -> Tuple[datetime, str]:
    """When the screenshot was taken, and whether that came from the name or the file."""
    named = when_from_name(path.name)
    if named:
        return named, "name"
    stamp = stat.st_mtime
    birth = getattr(stat, "st_birthtime", None)
    if birth and 0 < birth < stamp:
        stamp = birth
    return datetime.fromtimestamp(stamp), "file"
