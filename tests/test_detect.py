from datetime import datetime

import pytest

from tidyshots import detect


@pytest.mark.parametrize("name", [
    "Screenshot 2026-03-14 at 9.41.22 AM.png",          # macOS
    "Screen Shot 2020-05-01 at 10.00.00.png",                 # older macOS
    "Screenshot 2026-01-09 183045.png",                       # Windows Snipping Tool
    "Screenshot (14).png",                                    # Windows Win+PrtSc
    "Screenshot_20260314-184502.png",                         # Android
    "Screenshot_20260314_184502_Chrome.jpg",                  # Samsung
    "Screenshot_2026-02-10-08-15-33-412_com.miui.home.jpg",   # Xiaomi
    "Screenshot from 2026-04-01 07-12-55.png",                # GNOME
    "CleanShot 2026-03-14 at 09.41.22@2x.png",
    "Bildschirmfoto 2026-03-14 um 09.41.22.png",
    "Capture d’écran 2026-03-14 à 09.41.22.png",
    "Simulator Screenshot - iPhone 16 - 2026-03-14 at 09.41.22.png",
])
def test_screenshot_names_are_recognised(name):
    assert detect.screenshot_reason(name, 1234, 777) == "name"


def test_iphone_export_is_recognised_by_size():
    assert detect.screenshot_reason("IMG_4821.PNG", 1170, 2532) == "size"
    assert detect.screenshot_reason("IMG_4821.PNG", 2532, 1170) == "size"


@pytest.mark.parametrize("name,w,h", [
    ("holiday-photo.jpg", 4032, 3024),
    ("IMG_0001.JPG", 1920, 1080),      # a camera JPEG, even at a screen size
    ("logo.png", 512, 512),
    ("diagram.png", 1000, 700),
])
def test_ordinary_pictures_are_not_screenshots(name, w, h):
    assert detect.screenshot_reason(name, w, h) is None


@pytest.mark.parametrize("name,expected", [
    ("Screenshot 2026-03-14 at 9.41.22 AM.png", datetime(2026, 3, 14)),
    ("Screenshot_20260314-184502.png", datetime(2026, 3, 14)),
    ("Screenshot_2026-02-10-08-15-33-412_com.miui.home.jpg", datetime(2026, 2, 10)),
    ("Screenshot from 2026-04-01 07-12-55.png", datetime(2026, 4, 1)),
    ("Screenshot (14).png", None),
    ("IMG_4821.PNG", None),
    ("Screenshot_20269999-000000.png", None),   # not a real date
])
def test_date_from_name(name, expected):
    assert detect.date_from_name(name) == expected


def test_date_falls_back_to_the_file(tmp_path):
    import os

    f = tmp_path / "Screenshot (3).png"
    f.write_bytes(b"x")
    stamp = datetime(2024, 7, 4, 12, 0).timestamp()
    os.utime(f, (stamp, stamp))
    when, source = detect.capture_date(f, f.stat())
    assert source == "file"
    assert when.date() <= datetime(2024, 7, 4).date() or when.date() == datetime.now().date()
