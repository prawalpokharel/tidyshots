"""Record docs/demo.gif.

Runs the real `tidyshots` command on the made-up screenshots inside a
throwaway home folder, then draws what the terminal showed as an animated GIF.
Nothing outside the temporary folder is read or changed.

    python docs/make_demo_gif.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

COLS, ROWS = 106, 27
FONT_SIZE = 16
PAD = 22
BG, FG = "#15171c", "#d7dae0"
PROMPT = "\x1b[92m❯\x1b[0m "
COLOURS = {
    30: "#5c6370", 31: "#e06c75", 32: "#98c379", 33: "#e5c07b", 34: "#61afef",
    35: "#c678dd", 36: "#56b6c2", 37: "#d7dae0", 90: "#7f848e", 91: "#ff7b86",
    92: "#a5e075", 93: "#f0d58a", 94: "#73b8f1", 95: "#d58fe6", 96: "#6fd0db", 97: "#ffffff",
}
MONO = ["/System/Library/Fonts/Menlo.ttc", "C:/Windows/Fonts/consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]


def _font(bold: bool = False):
    for path in MONO:
        if os.path.exists(path):
            return ImageFont.truetype(path, FONT_SIZE, index=1 if bold and path.endswith(".ttc") else 0)
    return ImageFont.load_default(FONT_SIZE)


REGULAR, BOLD = _font(), _font(True)
CW = REGULAR.getlength("M")
LH = int(FONT_SIZE * 1.42)
SIZE = (int(PAD * 2 + CW * COLS), PAD * 2 + LH * ROWS + 34)
_SGR = re.compile(r"\x1b\[([0-9;]*)m")
_CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-ln-z]")
# Heavy table borders are swapped for light ones, which every monospace font has.
_LIGHT_BOX = str.maketrans("┏┓┗┛┃━┳┻┣┫╋┡┩╇╈┢┪", "┌┐└┘│─┬┴├┤┼├┤┼┼├┤")


def draw_screen(lines: list, cursor: bool = False) -> Image.Image:
    im = Image.new("RGB", SIZE, BG)
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, SIZE[0], 34), fill="#23262d")
    for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        d.ellipse((16 + i * 22, 11, 28 + i * 22, 23), fill=c)
    d.text((SIZE[0] / 2, 17), "Terminal", font=REGULAR, fill="#8b9099", anchor="mm")
    shown = lines[-ROWS:]
    for row, line in enumerate(shown):
        x, y = PAD, 34 + PAD + row * LH
        colour, bold = FG, False
        pos = 0
        for m in list(_SGR.finditer(line)) + [None]:
            chunk = line[pos:m.start()] if m else line[pos:]
            for ch in chunk:
                d.text((x, y), ch, font=BOLD if bold else REGULAR, fill=colour)
                x += CW
            if m is None:
                break
            pos = m.end()
            for code in (int(c) for c in m.group(1).split(";") if c) if m.group(1) else (0,):
                if code == 0:
                    colour, bold = FG, False
                elif code == 1:
                    bold = True
                elif code == 22:
                    bold = False
                elif code == 39:
                    colour = FG
                elif code in COLOURS:
                    colour = COLOURS[code]
        if cursor and row == len(shown) - 1:
            d.rectangle((x, y + 1, x + CW - 1, y + LH - 4), fill="#d7dae0")
    return im


def run(cmd: list, env: dict, cwd: Path) -> list:
    out = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True).stdout
    lines = []
    for line in out.rstrip("\n").split("\n"):
        line = _CONTROL.sub("", line.split("\r")[-1])      # keep colours, drop cursor moves
        if "Reading screenshots" in line:                   # the live progress bar
            continue
        lines.append(line.translate(_LIGHT_BOX))
    while lines and not _SGR.sub("", lines[0]).strip():
        lines.pop(0)
    return lines


def main() -> None:
    target = Path(__file__).resolve().parent / "demo.gif"
    work = Path(tempfile.mkdtemp(prefix="tidyshots-gif-")).resolve()
    home = work / "home"
    desktop = home / "Desktop"
    try:
        from tidyshots.demo import make_demo

        make_demo(desktop)
        env = dict(os.environ, HOME=str(home), TIDYSHOTS_HOME=str(work / "data"),
                   COLUMNS=str(COLS), FORCE_COLOR="1", TERM="xterm-256color",
                   COLORTERM="", LC_ALL="en_US.UTF-8")
        env.pop("NO_COLOR", None)
        tidy = [sys.executable, "-m", "tidyshots"]

        frames, times = [], []

        def hold(lines, ms, cursor=False):
            frames.append(draw_screen(lines, cursor))
            times.append(ms)

        screen: list = []

        def type_command(text: str) -> None:
            screen.append(PROMPT)
            hold(screen, 300, cursor=True)
            for i in range(2, len(text) + 2, 2):
                screen[-1] = PROMPT + text[:i]
                hold(screen, 50, cursor=True)
            hold(screen, 250, cursor=True)

        # 1. the mess
        type_command("ls ~/Desktop")
        screen.extend(sorted(p.name for p in desktop.iterdir()))
        hold(screen, 1700)

        # 2. one command
        screen.append("")
        type_command("tidyshots ~/Desktop --apply")
        total = sum(1 for p in desktop.iterdir() if p.suffix.lower() in (".png", ".jpg")) - 1
        for done in (2, 5, total):
            bar = "━" * int(30 * done / total)
            rest = "━" * (30 - len(bar))
            hold(screen + [f"\x1b[1mReading screenshots\x1b[0m \x1b[95m{bar}\x1b[90m{rest}\x1b[0m "
                           f"\x1b[32m{done}/{total}\x1b[0m"], 260)
        output = run(tidy + [str(desktop), "--apply"], env, home)
        screen.clear()
        screen.append(PROMPT + "tidyshots ~/Desktop --apply")
        screen.extend(output)
        hold(screen, 3600)
        table_frame = len(frames) - 1

        # 3. the result
        screen.clear()
        type_command("ls ~/Desktop/Screenshots/*")
        for folder in sorted((desktop / "Screenshots").iterdir()):
            screen.append(f"\x1b[94m{folder.name}/\x1b[0m")
            screen.extend(f"  {p.name}" for p in sorted(folder.iterdir()))
        hold(screen, 2400)

        # 4. the safety net
        screen.append("")
        type_command("tidyshots undo")
        screen.extend(run(tidy + ["undo"], env, home))
        hold(screen, 1700)

        target.parent.mkdir(exist_ok=True)
        palette = frames[table_frame].quantize(colors=64, dither=Image.Dither.NONE)
        quantised = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
        quantised[0].save(target, save_all=True, append_images=quantised[1:], duration=times,
                          loop=0, optimize=True, disposal=1)
        print(f"{target}  {target.stat().st_size / 1e6:.2f} MB  "
              f"{sum(times) / 1000:.1f}s  {len(frames)} frames  {SIZE[0]}x{SIZE[1]}")
    finally:
        shutil.rmtree(work, ignore_errors=True)  # only the temporary folder made above


if __name__ == "__main__":
    main()
