"""The `tidyshots` command."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional

from rich.console import Console
from rich.progress import (BarColumn, MofNCompleteColumn, Progress, TextColumn,
                           TimeElapsedColumn, TimeRemainingColumn)
from rich.table import Table
from rich.text import Text

from . import __version__, core
from .analyze import CATEGORIES
from .ocr import OcrUnavailable, get_engine
from .store import (Index, IndexBusy, KeyDamaged, NotOurFolder, check_home, data_dir, home_exists,
                    index_path)

console = Console()
COMMANDS = {"undo", "status", "find", "dupes", "demo", "forget"}

FOLDER_COLOURS = {
    "Receipts": "green", "Chats": "cyan", "Code": "magenta", "Maps": "blue",
    "Memes": "yellow", "Documents": "white", "Tickets": "bright_red",
    "Errors": "red", "Settings": "bright_blue", "Other": "bright_black",
}

HELP = """\
tidyshots reads the text inside your screenshots, gives each one a real name
and files them into folders. Everything happens on this computer.

  tidyshots                    preview a plan for your Desktop (changes nothing)
  tidyshots ~/Pictures         preview a plan for another folder
  tidyshots ~/Desktop --apply  rename and file the screenshots
  tidyshots undo               put everything back exactly as it was
  tidyshots status             show what tidyshots has saved and what undo would do
  tidyshots find "wifi password"   search the text inside your screenshots
  tidyshots dupes ~/Desktop    list screenshots that look almost identical
  tidyshots demo               make a folder of fake screenshots to practise on
  tidyshots forget             erase the saved text index (add --all to erase the
                               undo history too, leaving nothing behind)

Option for undo:
  --skip-missing stop keeping track of files that are gone or were changed since

Options for the main command:
  --apply        actually move the files (without it you only get a preview)
  --into FOLDER  where the tidy folders go (default: "Screenshots" inside the folder)
  --recursive    also look inside sub-folders
  --all          treat every image as a screenshot, whatever its name or size
  --full         show every row of the plan, not just the first 40
  --no-index     do not save the text for `tidyshots find`
  --fast         read text several times faster, with a few more misread words (Mac)
  --descriptive-names
                 put text from the screen into file names: who a chat is with, the
                 total on a receipt, a route, a title. Without it a name says only
                 what kind of screen it is. Be careful: people's names, amounts and
                 other on-screen text then show in the file names, to anyone who
                 sees the folder and to anything that syncs or backs it up.
  --engine NAME  text reader to use: vision, tesseract or rapidocr
"""


class Friendly(Exception):
    """A problem explained in plain English. Shown without a traceback."""


def _fail(message: str) -> int:
    console.print(f"[bold red]Hmm.[/] {message}")
    return 1


def _short(path: Path) -> str:
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _arg(path: Path) -> str:
    """A path written the way it can be pasted back into a command."""
    short = _short(path)
    if not any(ch in short for ch in " '\"()&;$`!*?[]{}<>|"):
        return short
    if short.startswith("~/"):
        return '~/"' + short[2:] + '"'   # the ~ must stay outside the quotes
    return f'"{short}"'


def _resolve_folder(arg: Optional[str]) -> Path:
    folder = Path(arg).expanduser() if arg else Path.home() / "Desktop"
    if not folder.exists():
        raise Friendly(
            f"There is no folder called [bold]{folder}[/]. Check the spelling, or drag the "
            "folder from Finder / Explorer into this window to paste its path."
        )
    if not folder.is_dir():
        raise Friendly(f"[bold]{folder}[/] is a file. Give tidyshots the folder it sits in.")
    return folder.resolve()


def _open_index(disabled: bool) -> Optional[Index]:
    return None if disabled else Index()


def _scan_and_read(folder: Path, args, index: Optional[Index]):
    dest_root = Path(args.into).expanduser().resolve() if args.into else folder / "Screenshots"
    try:
        result = core.scan(folder, recursive=args.recursive, all_images=args.all, skip=dest_root)
    except PermissionError:
        raise Friendly(
            f"This window is not allowed to look inside [bold]{_short(folder)}[/].\n"
            "On a Mac: System Settings → Privacy & Security → Files and Folders, switch on "
            "access for your terminal app, then try again."
        )
    if not result.shots:
        extra = ""
        if result.other_images:
            extra = (f" Other pictures here that do not look like screenshots: "
                     f"{result.other_images}. Add [bold]--all[/] to include them.")
        if result.unreadable:
            extra += (f" {result.unreadable} image file{'s' if result.unreadable != 1 else ''} "
                      "here could not be opened (damaged or not really a picture), so "
                      f"{'they were' if result.unreadable != 1 else 'it was'} left alone.")
        raise Friendly(f"No screenshots found in [bold]{_short(folder)}[/].{extra}")

    engine_name, engine = get_engine(args.engine, fast=args.fast)
    started = time.time()
    with Progress(
        TextColumn("[bold]Reading screenshots"), BarColumn(), MofNCompleteColumn(),
        TimeElapsedColumn(), TextColumn("· about"), TimeRemainingColumn(compact=True),
        TextColumn("left"), console=console, transient=True,
    ) as progress:
        task = progress.add_task("read", total=len(result.shots))
        core.read_all(result.shots, engine_name, engine, index,
                      tick=lambda: progress.advance(task),
                      descriptive=getattr(args, "descriptive_names", False))
    # A picture that only looked like a screenshot by its size, and has no text, stays put.
    blank = []
    if not args.all:
        result.shots, blank = core.drop_blank_guesses(result.shots)
    result.other_images += len(blank)
    if not result.shots:
        raise Friendly(f"No screenshots found in [bold]{_short(folder)}[/]. "
                       f"Other pictures here that do not look like screenshots: "
                       f"{result.other_images}. Add [bold]--all[/] to include them.")
    return result, dest_root, time.time() - started, engine_name


def _same_options(args) -> str:
    """The options of this run, so a suggested follow-up command does the same thing."""
    parts = []
    if args.into:
        parts.append(f"--into {_arg(Path(args.into).expanduser())}")
    for flag in ("recursive", "all", "fast", "no_index"):
        if getattr(args, flag, False):
            parts.append("--" + flag.replace("_", "-"))
    if args.engine:
        parts.append(f"--engine {args.engine}")
    return (" " + " ".join(parts)) if parts else ""


def _plan_table(moves: List[core.Move], dest_root: Path, limit: Optional[int]) -> Table:
    table = Table(show_lines=False, header_style="bold", expand=False)
    table.add_column("Now", style="bright_black", overflow="ellipsis", max_width=32, no_wrap=True)
    table.add_column("")
    table.add_column("Folder", no_wrap=True)
    table.add_column("New name", overflow="fold")
    shown = moves if limit is None else moves[:limit]
    for move in shown:
        folder = move.dest.parent.name
        colour = FOLDER_COLOURS.get(folder, "white")
        table.add_row(move.shot.path.name, "→", Text(folder, style=colour),
                      Text(move.dest.name, style="bold"))
    return table


def _summary(moves: List[core.Move]) -> str:
    counts = {}
    for move in moves:
        counts[move.dest.parent.name] = counts.get(move.dest.parent.name, 0) + 1
    parts = [f"[{FOLDER_COLOURS[c]}]{c}[/] {counts[c]}" for c in CATEGORIES if c in counts]
    return "  ".join(parts)


def _print_dupes(groups: List[List[core.Shot]], names: Optional[dict] = None) -> None:
    for i, group in enumerate(groups, 1):
        console.print(f"[bold]Look-alike group {i}[/]")
        for shot in group:
            label = shot.path.name
            if names and shot.path in names:
                label += f"  [bright_black]→ {names[shot.path].name}[/]"
            console.print(f"   {label}", highlight=False)


# ------------------------------------------------------------------- commands

def cmd_plan(args) -> int:
    folder = _resolve_folder(args.folder)
    index = _open_index(args.no_index)
    try:
        result, dest_root, seconds, engine_name = _scan_and_read(folder, args, index)
        moves = core.build_plan(result.shots, dest_root)
        groups = core.near_duplicates(result.shots)
        n = len(moves)
        limit = None if args.full or args.apply and n <= 40 else 40

        console.print(_plan_table(moves, dest_root, limit))
        if limit is not None and n > limit:
            console.print(f"[bright_black]… and {n - limit:,} more. Add --full to list them all.[/]")
        console.print(f"\n{n:,} screenshot{'s' if n != 1 else ''} read in {seconds:.1f}s "
                      f"on this computer ({engine_name}).  {_summary(moves)}")
        if result.other_images:
            console.print(f"[bright_black]{result.other_images} other picture"
                          f"{'s' if result.other_images != 1 else ''} left alone "
                          "(not screenshots).[/]")
        if result.unreadable:
            console.print(f"[bright_black]{result.unreadable} image file"
                          f"{'s' if result.unreadable != 1 else ''} could not be opened and "
                          "will be left alone.[/]")
        unread = [s for s in result.shots if s.error]
        if unread:
            console.print(f"[yellow]{len(unread)} could not be read and will go to Other.[/]")
        if groups:
            twins = sum(len(g) for g in groups)
            console.print(f"[yellow]{twins} screenshots look like copies of each other[/] "
                          f"({len(groups)} group{'s' if len(groups) != 1 else ''}). "
                          f"See them with: tidyshots dupes {_arg(folder)}"
                          + (" --recursive" if args.recursive else "")
                          + (" --all" if args.all else ""))

        if not args.apply:
            console.print(
                f"\n[bold]Nothing has been changed.[/] This is only a preview. To do it:\n"
                f"  [bold green]tidyshots {_arg(folder)}{_same_options(args)} --apply[/]"
            )
            return 0

        with core.run_lock(_say_waiting):
            core.settle_all()      # clear up after any earlier run that was killed
            journal, done, problems = core.apply_plan(moves, folder, index, dest_root)
        if done == 0:
            console.print("\n[bold red]Nothing was moved.[/] tidyshots could not move any of "
                          f"the {n:,} screenshot{'s' if n != 1 else ''}:")
            for line in problems[:10]:
                console.print(f"  {line}", highlight=False)
            console.print(f"Check that you are allowed to change [bold]{_short(folder)}[/] "
                          f"and [bold]{_short(dest_root)}[/], then try again.")
            return 1
        console.print(f"\n[bold green]Done.[/] {done:,} screenshot{'s' if done != 1 else ''} "
                      f"renamed and filed under [bold]{_short(dest_root)}[/].")
        if problems:
            console.print(f"[yellow]{len(problems)} could not be moved and "
                          f"{'were' if len(problems) != 1 else 'was'} left where "
                          f"{'they were' if len(problems) != 1 else 'it was'}:[/]")
            for line in problems[:10]:
                console.print(f"  {line}", highlight=False)
        console.print("Changed your mind? [bold]tidyshots undo[/] puts every file back.")
        return 1 if problems else 0
    finally:
        if index:
            index.close()


def _say_waiting() -> None:
    console.print("[bright_black]Another tidyshots is moving files. Waiting for it to finish…[/]")


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


_NOTHING_TO_UNDO = ("There is nothing to undo. tidyshots has not moved any files "
                    "(or they have all been put back already).")


def cmd_undo(args) -> int:
    if not home_exists():
        check_home()        # refuses a folder that is not ours, and makes nothing
        raise Friendly(_NOTHING_TO_UNDO)
    with core.run_lock(_say_waiting):
        return _undo(args)


def _undo(args) -> int:
    runs = core.waiting_runs()
    if not runs:
        raise Friendly(_NOTHING_TO_UNDO)
    stuck: List[tuple] = []      # runs where nothing could be put back this time
    dropped = 0
    index = Index()
    try:
        for journal_path, journal, note in runs:
            if journal is None:
                kept = core.set_aside(journal_path)
                if note == "altered":
                    console.print(
                        "[bold red]Hmm.[/] The record of a run does not carry tidyshots' own "
                        "signature: it was changed after tidyshots wrote it, or it was not "
                        "written by this copy of tidyshots. A record says which files to move "
                        "where, so tidyshots refused to act on any of it.", highlight=False)
                else:
                    console.print(
                        "[bold red]Hmm.[/] The record of a run is damaged, so tidyshots "
                        "cannot tell which files it moved in that run.", highlight=False)
                console.print(
                    "Nothing was moved, removed or changed. Those screenshots are still in the "
                    "tidy folders (look for a [bold]Screenshots[/] folder where you ran it); "
                    "you can drag them back by hand.\n"
                    f"The record was kept as [bold]{kept}[/]. It is a plain text file: each "
                    'entry gives the original place ("from") and the tidy place ("to") of one '
                    "file, if you want to check it yourself.\n"
                    "Run [bold]tidyshots undo[/] again to undo the run before it.",
                    highlight=False)
                return 1
            try:
                result = core.undo(journal_path, index, journal, skip_missing=args.skip_missing)
            except core.JournalRefused as exc:
                kept = core.set_aside(journal_path)
                console.print(
                    "[bold red]Hmm.[/] The record of a run has been altered: it points at "
                    "files or folders outside the ones that run worked in, so tidyshots "
                    "refused to act on any of it.", highlight=False)
                for reason in exc.reasons[:5]:
                    console.print(f"  {reason}", highlight=False)
                console.print(
                    "Nothing was moved, removed or changed. The record was kept as "
                    f"[bold]{kept}[/].\nRun [bold]tidyshots undo[/] again to undo the run "
                    "before it.", highlight=False)
                return 1
            dropped += len(result.dropped)
            if result.restored == 0:
                if result.problems:
                    stuck.append((journal, result))
                continue        # nothing to do here: try the run before it
            where = f" in [bold]{_short(Path(result.folder))}[/]" if result.folder else ""
            if note == "salvaged":
                console.print("[yellow]The record of that run was damaged.[/] tidyshots put "
                              "back every file it could still read from it. If any screenshots "
                              "from that run are still in the tidy folders, drag them back by "
                              "hand.")
            console.print(f"[bold green]Undone.[/] {result.restored:,} "
                          f"file{'s' if result.restored != 1 else ''} "
                          f"put back with their original names{where}.")
            if dropped:
                console.print(f"[bright_black]{dropped} missing or changed "
                              f"{_plural(dropped, 'file is', 'files are')} no longer kept "
                              "track of.[/]")
            if result.problems:
                _list_unrestored(result.problems, journal_path)
                console.print("Nothing was deleted or overwritten. Those files are still on "
                              "record: fix the cause and run [bold]tidyshots undo[/] again, or "
                              "see them any time with [bold]tidyshots status[/].")
                return 1
            if stuck:
                _mention_stuck(stuck)
            return 1 if note == "salvaged" else 0
    finally:
        index.close()
    if stuck:
        console.print("[bold red]Nothing was put back.[/] The files tidyshots moved cannot be "
                      "returned right now:")
        for journal, result in stuck:
            console.print(f"[bold]Run of {journal.get('created', '?')}[/] in "
                          f"{_short(Path(result.folder))}", highlight=False)
            if not os.path.isdir(result.folder):
                console.print(f"  The folder [bold]{result.folder}[/] is not there. If it was "
                              "renamed or is on a drive that is unplugged, put it back and run "
                              "[bold]tidyshots undo[/] again.", highlight=False)
            _list_unrestored(result.problems, None)
        console.print("Nothing was deleted or overwritten, and these files are still on record, "
                      "so [bold]tidyshots undo[/] will try again next time.\n"
                      "To stop keeping track of files that are gone or were changed: "
                      "[bold]tidyshots undo --skip-missing[/]")
        return 1
    if dropped:
        console.print(f"{dropped} missing or changed {_plural(dropped, 'file is', 'files are')} "
                      "no longer kept track of. There was nothing else to put back.")
        return 0
    console.print("Everything was already back in place. There is nothing left to undo.")
    return 0


def _list_unrestored(problems: List[dict], journal_path: Optional[Path]) -> None:
    console.print(f"[yellow]{len(problems)} could not be put back:[/]")
    for item in problems[:20]:
        console.print(f"  {item['text']}", highlight=False)
    if len(problems) > 20:
        more = f"  … and {len(problems) - 20} more"
        console.print(more + (f", listed in {journal_path}" if journal_path else
                              ". See them all with: tidyshots status"), highlight=False)


def _mention_stuck(stuck: List[tuple]) -> None:
    n = sum(len(result.problems) for _, result in stuck)
    console.print(f"[yellow]{n} {_plural(n, 'file', 'files')} from a more recent run still "
                  f"cannot be put back.[/] See {_plural(n, 'it', 'them')} with "
                  "[bold]tidyshots status[/].")


def cmd_status(args) -> int:
    if not home_exists():
        check_home()    # refuses a folder that is not ours; otherwise there is nothing yet
        console.print("tidyshots has not saved anything yet.")
        return 0
    home = data_dir()
    console.print(f"tidyshots keeps its own files in [bold]{home}[/]", highlight=False)
    if index_path().exists():
        index = Index()
        try:
            console.print(f"Saved text of {index.count():,} screenshots (for tidyshots find).")
        finally:
            index.close()
    else:
        console.print("No saved text index.")
    runs = core.waiting_runs()
    if not runs:
        console.print("Nothing is waiting to be undone.")
        return 0
    console.print(f"\n[bold]{len(runs)} {_plural(len(runs), 'run', 'runs')} can still be "
                  "undone[/] (newest first):")
    trouble = 0
    for journal_path, journal, note in runs:
        if journal is None:
            console.print(f"[red]A record that cannot be used ({note})[/]: {journal_path}",
                          highlight=False)
            trouble += 1
            continue
        waiting = core.pending(journal)
        console.print(f"[bold]{journal.get('created', '?')}[/]  {_short(Path(journal['folder']))}"
                      f"  {len(waiting):,} {_plural(len(waiting), 'file', 'files')} to put back",
                      highlight=False)
        reasons = core.check_journal(journal)
        if reasons:
            console.print("  [red]This record has been altered and will be refused:[/] "
                          + reasons[0], highlight=False)
            trouble += 1
            continue
        root_ok = os.path.isdir(journal["folder"])
        bad = [p for p in (core.entry_problem(e, root_ok) for e in waiting)
               if p and p["why"] != "back"]
        if not root_ok:
            console.print(f"  [yellow]The folder {journal['folder']} is not there "
                          "(renamed, moved or unplugged).[/]", highlight=False)
        for item in bad[:args.limit]:
            console.print(f"  [yellow]cannot be put back:[/] {item['text']}", highlight=False)
        if len(bad) > args.limit:
            console.print(f"  … and {len(bad) - args.limit} more. Use -n to see more.")
        trouble += len(bad)
    console.print("\n[bold]tidyshots undo[/] puts back the newest run it can."
                  + (" [bold]tidyshots undo --skip-missing[/] stops keeping track of files that "
                     "are gone or were changed." if trouble else ""))
    return 0


def _snippet(text: str, terms: List[str], width: int = 70) -> Text:
    flat = " ".join(text.split())
    low = flat.lower()
    phrase = " ".join(terms)
    pos = low.find(phrase)
    if pos < 0:
        pos = min((p for p in (low.find(t) for t in terms) if p >= 0), default=0)
    start = max(0, pos - width // 3)
    piece = flat[start:start + width]
    out = Text(("…" if start else "") + piece + ("…" if start + width < len(flat) else ""))
    out.highlight_words(terms, style="bold yellow", case_sensitive=False)
    return out


def cmd_find(args) -> int:
    terms = [t.lower() for t in " ".join(args.query).split()]
    if not terms:
        raise Friendly('Tell me what to look for, like: tidyshots find "wifi password"')
    if not index_path().exists():
        raise Friendly("There is nothing to search yet. Run [bold]tidyshots[/] on a folder "
                       "first so it can read your screenshots.")
    index = Index()
    try:
        total = index.count()
        hits = index.search(terms)
    finally:
        index.close()
    if not hits:
        console.print(f"No screenshot mentions [bold]{' '.join(args.query)}[/] "
                      f"(searched {total:,}).")
        return 1
    table = Table(header_style="bold")
    table.add_column("Date", no_wrap=True)
    table.add_column("Screenshot", overflow="fold")
    table.add_column("What it says")
    for hit in hits[:args.limit]:
        path = Path(hit["path"])
        name = Text(path.name, style="bold")
        name.append(f"\n{_short(path.parent)}", style="bright_black")
        if not path.exists():
            name.append("\n(moved or deleted since it was read)", style="yellow")
        table.add_row(hit["captured"] or "", name, _snippet(hit["text"], terms))
    console.print(table)
    if len(hits) > args.limit:
        console.print(f"[bright_black]{len(hits) - args.limit} more. Use -n to see more.[/]")
    if args.open:
        first = next((Path(h["path"]) for h in hits if Path(h["path"]).exists()), None)
        if first:
            _open_file(first)
    return 0


def _open_file(path: Path) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        elif sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except Exception:
        console.print(f"Could not open it automatically. It is at {path}")


def cmd_dupes(args) -> int:
    folder = _resolve_folder(args.folder)
    index = _open_index(args.no_index)
    try:
        result, _, _, _ = _scan_and_read(folder, args, index)
    finally:
        if index:
            index.close()
    groups = core.near_duplicates(result.shots)
    if not groups:
        console.print(f"No look-alikes among {len(result.shots):,} screenshots.")
        return 0
    _print_dupes(groups)
    console.print("\n[bold]This is only a report.[/] tidyshots never deletes anything. "
                  "Remove the ones you do not want yourself.")
    return 0


def cmd_demo(args) -> int:
    from .demo import make_demo

    target = Path(args.folder).expanduser() if args.folder else Path.cwd() / "tidyshots-demo"
    if target.exists() and any(target.iterdir()):
        raise Friendly(f"[bold]{target}[/] already has things in it. Pick an empty or new "
                       "folder, for example: tidyshots demo ~/tidyshots-practice")
    made = make_demo(target)
    console.print(f"Made {len(made)} practice files in [bold]{target}[/]. Now try:\n"
                  f"  [bold green]tidyshots {_arg(target)}[/]")
    return 0


def cmd_forget(args) -> int:
    if not home_exists():
        from .store import erase_everything
        erase_everything()      # refuses a folder that is not ours
        console.print("There was nothing to erase: tidyshots has not saved anything.")
        return 0
    if args.all:
        from .store import erase_everything

        pending = sum(1 for _, data, _ in core.waiting_runs() if data)
        removed = erase_everything()
        console.print(f"Erased everything tidyshots had saved ({len(removed)} items): the text "
                      "index and the undo history. Your screenshots were not touched.")
        if pending:
            console.print(f"[yellow]{pending} earlier run{'s' if pending != 1 else ''} can no "
                          "longer be undone with tidyshots undo.[/] The files stay where they are.")
        return 0
    path = index_path()
    if path.exists():
        for own in (path, *(path.with_name(path.name + tail) for tail in ("-wal", "-shm"))):
            if own.exists():
                own.unlink()  # tidyshots' own index file, never a screenshot
        console.print("The saved text index has been erased. Your screenshots were not touched.")
    else:
        console.print("There was no saved text index.")
    console.print("[bright_black]The undo history is kept so that undo still works. It holds "
                  "the old and new file names. To erase that too: tidyshots forget --all[/]")
    return 0


# ----------------------------------------------------------------------- main

def _parser(prog: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=prog, add_help=False)
    p.add_argument("-h", "--help", action="store_true")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-V", "--version"):
        console.print(f"tidyshots {__version__}")
        return 0
    if any(a in ("-h", "--help", "help") for a in argv[:1]) or "--help" in argv or "-h" in argv:
        console.print(HELP, highlight=False, markup=False)
        return 0

    command = argv[0] if argv and argv[0] in COMMANDS else "plan"
    rest = argv[1:] if command != "plan" else argv

    p = _parser("tidyshots")
    if command in ("plan", "dupes", "demo"):
        p.add_argument("folder", nargs="?")
    if command in ("plan", "dupes"):
        p.add_argument("--into")
        p.add_argument("--recursive", "-r", action="store_true")
        p.add_argument("--all", action="store_true")
        p.add_argument("--no-index", action="store_true")
        p.add_argument("--engine")
        p.add_argument("--fast", action="store_true")
        p.add_argument("--descriptive-names", action="store_true")
    if command == "plan":
        p.add_argument("--apply", action="store_true")
        p.add_argument("--full", action="store_true")
    if command == "forget":
        p.add_argument("--all", action="store_true")
    if command == "undo":
        p.add_argument("--skip-missing", action="store_true")
    if command == "status":
        p.add_argument("-n", "--limit", type=int, default=20)
    if command == "find":
        p.add_argument("query", nargs="*")
        p.add_argument("--open", action="store_true")
        p.add_argument("-n", "--limit", type=int, default=10)

    try:
        args = p.parse_args(rest)
    except SystemExit:
        console.print("\nThat command did not look right. Run [bold]tidyshots --help[/] "
                      "to see what you can type.")
        return 2

    handler = {"plan": cmd_plan, "undo": cmd_undo, "status": cmd_status, "find": cmd_find,
               "dupes": cmd_dupes, "demo": cmd_demo, "forget": cmd_forget}[command]
    try:
        return handler(args)
    except Friendly as exc:
        return _fail(str(exc))
    except OcrUnavailable as exc:
        return _fail(str(exc))
    except KeyDamaged as exc:
        return _fail(f"tidyshots' own signing key file is empty or damaged: [bold]{exc.path}[/]. "
                     "Without it tidyshots cannot write an undo record, so it stopped before "
                     "moving anything. Earlier runs cannot be checked for undo either. To start "
                     "afresh, run [bold]tidyshots forget --all[/] (this erases the saved text "
                     "and the undo history, not your screenshots), then run this again.")
    except IndexBusy:
        return _fail("Another tidyshots is using the saved text index and did not finish in "
                     "time. Wait for it to end, then run this again. Nothing was changed.")
    except NotOurFolder as exc:
        return _fail(
            f"tidyshots was told to keep its own files in [bold]{exc.folder}[/], but that "
            "folder already has other things in it, so tidyshots left it alone.\n"
            "Point TIDYSHOTS_HOME at an empty or new folder, or remove the setting to use "
            "the usual place.")
    except KeyboardInterrupt:
        console.print("\nStopped. What was read so far is saved, so the next run carries on from "
                      "here. Files already moved can be put back with [bold]tidyshots undo[/].")
        return 130
    except PermissionError as exc:
        return _fail(f"The computer would not let tidyshots touch [bold]{exc.filename}[/]. "
                     "Check that the file is not open in another app and that you own it.")


if __name__ == "__main__":
    raise SystemExit(main())
