# tidyshots

**Thousands of screenshots called `Screenshot 2026-03-14 at 9.41.22 AM.png`? tidyshots reads the text inside each one, files it into a folder by what it shows and names it by kind, app and date. Nothing leaves your computer.**

```bash
pipx install git+https://github.com/prawalpokharel/tidyshots
```

```bash
tidyshots ~/Desktop --apply
```

![tidyshots renaming and filing a folder of screenshots, then undoing it](docs/demo.gif)

```
 Now                                       Folder     New name
 Screenshot_20260314-184502.png         →  Receipts   2026-03-14 18.45 Uber receipt.png
 IMG_4821.PNG                           →  Chats      2026-02-27 09.41 Chat.png
 Screenshot 2026-03-02 at 9.41.22 AM.png →  Errors     2026-03-02 09.41 Error.png
 Screen Shot 2025-11-02 at 14.03.10.png →  Code       2025-11-02 14.03 Code.png
 Screenshot_2026-02-10-08-15-33-412_c…  →  Maps       2026-02-10 08.15 Map.jpg
 Screenshot 2026-01-09 183045.png       →  Documents  2026-01-09 18.30 Doc Community Garden Meeting Notes.png
 Screenshot from 2026-04-01 07-12-55.png →  Tickets    2026-04-01 07.12 Ticket.png
```

The names are plain on purpose: a file name is seen by anyone who sees the folder, so by default it says what kind of screen it is and nothing about what was on it. `tidyshots find "blue bottle"` still searches every word. If you would rather have `Uber receipt $23.40` and `Chat with Maya Chen`, add `--descriptive-names` (see [What goes into a file name](#what-goes-into-a-file-name)).

## The commands

| Type this | What happens |
| --- | --- |
| `tidyshots` | Shows a plan for your Desktop. **Changes nothing.** |
| `tidyshots ~/Desktop --apply` | Renames the screenshots and files them under `Desktop/Screenshots/` |
| `tidyshots undo` | Puts every file back under its original name, in its original place |
| `tidyshots find "wifi password"` | Searches the text inside your screenshots |
| `tidyshots status` | Shows what tidyshots has saved and which runs can still be undone |

Want to try it without touching your own files?

```bash
tidyshots demo
```

That makes a `tidyshots-demo` folder of made-up screenshots to practise on.

## Never used a terminal?

On a Mac, four steps:

1. Open the **Terminal** app (press Cmd-Space, type `Terminal`, press Return). You type or paste a line, then press Return to run it.
2. Install [Homebrew](https://brew.sh) if you do not have it, then pipx, which installs command-line tools:
   ```bash
   brew install pipx && pipx ensurepath
   ```
3. Close the Terminal window, open a new one, and paste the `pipx install` line from the top of this page.
4. Type `tidyshots` and press Return. It shows what it *would* do to your Desktop and changes nothing. If you like the plan, run `tidyshots ~/Desktop --apply`. If you change your mind afterwards, `tidyshots undo`.

The first time, macOS may ask whether Terminal can access your Desktop folder. Say yes, or tidyshots cannot see the screenshots.

## It is safe

- **Preview first.** Without `--apply`, tidyshots only shows you the plan.
- **Undo is recorded before anything moves.** Every move is written to a journal first, with the size and a fingerprint of the file. `tidyshots undo` restores each name, location and date. Run it again to undo the run before that.
- **A failed undo is never thrown away.** If a file cannot be put back right now (the folder was renamed, the drive is unplugged, another file took the old name), it stays on record and the next `tidyshots undo` tries again. `tidyshots status` lists what is waiting and why. Files you deleted or edited yourself are left alone, and `tidyshots undo --skip-missing` stops keeping track of them.
- **Undo only touches its own files.** It works strictly inside the folder that was tidied and the folder the screenshots were filed into, and it moves a file back only if it is the same file tidyshots moved. It removes only folders it made inside the filing folder.
- **The undo record is signed.** Each record is signed with a random key that tidyshots makes on first use and keeps beside the records. This catches damage and partial edits; it is not a defence against another program running as you. Before an undo does anything it checks the signature, and a record that was edited, cut short or written elsewhere is refused whole. See "If an undo record is refused" below.
- **Nothing is ever deleted or overwritten.** If a name is taken, the new file gets ` (2)` on the end, even when two runs file into the same folder at the same moment. A move either completes or leaves the original where it was, with no stray copy.
- **Other disks are fine, even if the run is killed.** The whole plan is written to the record before the first file moves. Filing onto another drive copies each file under a temporary name with its dates, Finder tags, comments and group, checks the copy against the original, renames it into place, and only then removes the original. If the computer loses power half-way, the next run or `tidyshots undo` clears away any unfinished or doubled copy, after checking it is identical to the original.
- **Locked files are skipped.** A file locked in Finder (Get Info, Locked) is left where it is, with a note.
- **Only screenshots are touched.** Photos, documents and everything else stay where they are. A picture with no screenshot-style name and no text in it is left alone even when it happens to be the size of a screen.
- **Look-alikes are only reported.** `tidyshots dupes ~/Desktop` lists screenshots that look almost identical. What to do with them is up to you.

### If an undo record is refused

`tidyshots undo` says so, changes nothing, and renames the record to end in `.damaged` so that earlier runs can still be undone. Your screenshots are still in the tidy folders. The record is a plain text file in the `journal` folder listed below: each entry has the original place (`"from"`) and the tidy place (`"to"`) of one file, so you can drag the files back by hand.

The signing key sits beside the records, in the same folder. So the signature catches accidental damage, a half-written record and a partial edit. It is not a defence against another program running as you: such a program can read the key and sign whatever it writes.

## It is private

Text is read on your own machine: Apple's built-in Vision framework on a Mac (no model to download), and Tesseract or RapidOCR on Windows and Linux. There is no account, no API key, no telemetry and no network request of any kind.

tidyshots keeps two things in one folder on your computer, and nowhere else:

- **The text index** (`index.db`): the text read from each screenshot, so that `find` works and a second run is instant. **It contains the text of your screenshots**, which can include passwords, addresses and messages. It is an ordinary, unencrypted file.
- **The undo history** (`journal/`): for each run, the old and new name of every file moved. The new names are made from the screenshot text.

Both are ordinary files, so they are included in Time Machine and any other backup of your home folder, like the screenshots themselves.

### What goes into a file name

A file name is visible to anyone who sees the folder, and to whatever the folder is synced or backed up to. So by default a name is made of these parts and no others:

1. **The date and time** the screenshot was taken, from its original filename or the file's own date.
2. **An app, shop or site**, only if it is one of about 80 well-known names built into tidyshots (Uber, WhatsApp, GitHub and so on). A shop or site that is not on that list is not named.
3. **The kind of screen**: `receipt`, `chat`, `Code`, `map`, `Meme`, `ticket`, `error`, `Settings`, `Doc`.
4. **A heading**, only for documents, error screens and screens in `Other`, only if it is the line at the very top of the screen, and only if every word in it is on a list of about 1,400 everyday English words that ships with tidyshots (short numbers, years and version numbers are allowed too). One word that is not on the list, such as a person's name or a product name, and the whole heading is left out. A screen that shows a label such as "password", "key", "code", "PIN", "token", "balance", "salary", "result", "diagnosis" or "dose" anywhere gets no heading at all.
5. **A counter**, ` (2)`, when two files would otherwise get the same name.

So people's names, money amounts, message text, addresses and anything typed into a field never reach a file name, because the name is not built from them. Chats, receipts, tickets, maps and settings screens are never named after their text.

Some screens get one fixed name and go to `Other`: `Keys and tokens`, `Wallet recovery words`, `Health screen`, `ID document`, `Bank screen`, `Payslip`, `Wi-Fi settings`, `Contact`, `Passwords screen`, `Verification code` and `Mail screen`. A payslip or a bank balance is not filed as a receipt.

The preview, the file on disk, the undo record and the index's name column all hold this same name. The full text is kept in the index so `tidyshots find` can search it, on your computer only.

One thing to know: an everyday-word heading can still be something you would rather keep to yourself, such as `Resignation letter`. The preview shows every name before anything moves.

#### `--descriptive-names`

Add `--descriptive-names` to get fuller names: who a chat is with, the total on a receipt, the route on a ticket, a file name in an editor, the place on a map, a page title.

```
 2026-03-14 Uber receipt $23.40.png
 2026-02-27 Chat with Maya Chen.png
 2026-04-01 Ticket SFO to JFK.png
```

**With this option, text from the screen goes into file names. That includes people's names and money amounts.** The fixed names above still apply to the screens tidyshots recognises as sensitive, and symbols, long numbers and code-like words are still left out, but these are rules that look for known patterns and they miss things. Use it for a folder only you see, and read the preview first.

| System | Where |
| --- | --- |
| macOS | `~/Library/Application Support/tidyshots/` |
| Windows | `%LOCALAPPDATA%\tidyshots\` |
| Linux | `~/.local/share/tidyshots/` |

The folder and its files are readable only by your own user account. Set the `TIDYSHOTS_HOME` environment variable to keep them somewhere else: it must be a new or empty folder. tidyshots marks its folder with a small file and refuses to use one that has anything in it without that mark, whatever the files are called. `forget --all` removes only the files tidyshots wrote, by name.

| To | Run |
| --- | --- |
| Not save screenshot text at all | add `--no-index` (then `find` has nothing to search) |
| Erase the text index, keep undo working | `tidyshots forget` |
| Erase everything tidyshots saved | `tidyshots forget --all` (earlier runs can then no longer be undone) |
| Uninstall completely | `tidyshots forget --all`, then `pipx uninstall tidyshots` |

`pipx uninstall` on its own removes the program but leaves that folder behind, so run `forget --all` first.

## How it names things (no language model)

1. **Is it a screenshot?** By filename (macOS, Windows, Android, Samsung, Xiaomi, GNOME, CleanShot and others), or by being a PNG with the exact pixel size of a phone, tablet or computer screen, which catches iPhone exports called `IMG_4821.PNG`.
2. **Which folder?** Keyword and layout rules. Prices beside the word "total" make a receipt. Short lines hugging the left and right edges make a chat. Lines full of brackets and `def` make code. A meme needs positive signs: a few large words, centred, with nothing else on the screen. When two folders score nearly the same, or nothing scores well, the screenshot goes to `Other` with a plain title: a plain name is better than a confident wrong label. A warning sentence above an OK button, or a browser's "can't be reached" page, is an error. Folders: Receipts, Chats, Code, Maps, Memes, Documents, Tickets, Errors, Settings, Other.
3. **What name?** The date and time it was taken, a well-known app or shop if one is named on screen, and the kind of screen. With `--descriptive-names`, also the most prominent text: the largest line near the top, the total on a receipt, the contact in a chat, the file name in an editor, the route on a boarding pass.

The date and time come from the original filename when it has them, otherwise from the file. The file's own dates are left untouched by the move.

Rules are simple, so some names will be plain. That is the trade for speed, privacy and never needing a multi-gigabyte download.

### How accurate is it?

Measured on a labelled set of 46 made-up screenshots that ships with the tests (`python tests/evalset.py`), read with Apple Vision. "Useful name" is judged on the fuller `--descriptive-names` names, since the default names are plain by design:

| | Right folder | Useful name |
| --- | --- | --- |
| Version 0.1.0 | 36 of 46 | 30 of 46 |
| Now | 46 of 46 | 46 of 46 |

The rules were tuned on that set, so expect lower numbers on your own screenshots. Other made-up sets, drawn separately, give a fairer picture of the folders:

- **16 everyday screenshots**, not used for tuning: one text-free photo was correctly left alone, 14 of the other 15 went to a sensible folder, and the last had no text in it, so it went to `Other` as plain `Screenshot`.
- **40 mixed screenshots**: 34 went to the right folder the first time, with 2 confident wrong labels and most sparse pages called a meme. After the rules were corrected with those in view, all 40 go to the right folder and none has a confident wrong label. That second figure is therefore not an independent measurement.
- **30 deliberately hard ones** (spreadsheet, game, video with subtitles, video site, fitness summary, French error box, Korean chat, dark-mode apps): the first time, 23 went to the right folder and 5 got a confidently wrong label, such as a spreadsheet called an error. The rules were then corrected with those failures in view, and all 30 now go to an acceptable folder. Again, not an independent measurement.

With Tesseract in place of Apple Vision the 46-screenshot figures are 42 and 41. Tesseract garbles captions drawn over pictures, so memes mostly go to `Other`.

Prices are understood as `$23.40`, `97,46 €`, `1.234,56 €`, `£20.81` and `14,720円`. On a Mac the reader detects the language by itself, so Japanese, Chinese, Korean and European-language screenshots are read and can be searched; the folder rules know English best, with some German, French, Spanish and Japanese keywords.

## How fast is it?

Reading text is the slow part, and it happens once per screenshot. Measured on an Apple M2 laptop with generated screenshots:

| | Speed | 3,000 screenshots |
| --- | --- | --- |
| First read (default, most accurate) | 6 to 14 a second | 4 to 8 minutes |
| First read with `--fast` | 17 to 29 a second | 2 to 3 minutes |
| Any later run on the same files | 200 or more a second on an idle machine | about 15 seconds, longer when the computer is busy |

The spread is real: an Apple M2 MacBook Air read 204 screenshots in 15.0 seconds (13.6 a second) when it was doing little else, and 306 in 30 to 51 seconds (6 to 10 a second) while it was busy with other work.

So the first read of a few thousand screenshots takes minutes, and only later runs take seconds: preview once, and `--apply` afterwards is quick. A progress bar shows how long is left, and if you stop a long read halfway the next run carries on from where it stopped.

`--fast` misreads more words, mostly in code and stylised text. Several screenshots are read at once on separate processor cores. Shrinking the images first was tried and did not help: Apple's reader spends its time per line of text, and small text starts to be misread.

## How this differs

| Tool | How it names files | Where your images go |
| --- | --- | --- |
| [peeksy](https://github.com/anubhavitis/peeksy), [image-renamer](https://github.com/dsully/image-renamer), [screenshot-organizer](https://github.com/flavioespinoza/screenshot-organizer), [mac-batch-screenshot-renamer-ai](https://pypi.org/project/mac-batch-screenshot-renamer-ai) | OpenAI vision model | Uploaded to a cloud API. Needs an API key and costs money per image. |
| [ai-renamer](https://github.com/ozgrozer/ai-renamer), [rename-screenshot](https://github.com/cdaein/rename-screenshot), [image-namer](https://pypi.org/project/image-namer/), [tagme](https://github.com/floomhq/tagme) | Local vision model through Ollama or LM Studio (some also offer a cloud option) | Stay local, but you install a model server and download a model of several gigabytes first. |
| [gyotaku](https://github.com/xevrion/gyotaku), [shotext](https://github.com/cladam/shotext) | They don't rename. They index screenshot text for search. | Stay local. |
| **tidyshots** | Text recognition plus plain rules | Stay local. Nothing to download on a Mac, no key, no model. |

What tidyshots adds on top: a preview by default, a journal-backed `undo` that restores the folder exactly, sorting into folders, and search in the same tool. Descriptions above are from each project's own README or listing in December 2026.

## Options

```
tidyshots [FOLDER] [--apply]
  --into FOLDER  where the tidy folders go (default: "Screenshots" inside the folder)
  --recursive    also look inside sub-folders
  --all          treat every image as a screenshot, whatever its name or size
  --full         show every row of the plan, not just the first 40
  --fast         read text faster, with a few more misread words (Mac)
  --no-index     do not save the text for `tidyshots find`
  --descriptive-names
                 put text from the screen into file names (people's names and
                 amounts included); without it a name says only the kind of screen
  --engine NAME  text reader to use: vision, tesseract or rapidocr

tidyshots find WORDS [--open] [-n 10]
tidyshots dupes [FOLDER]
tidyshots undo [--skip-missing]
tidyshots status | demo [FOLDER] | forget [--all]
```

### Windows and Linux

Install a text reader once, either [Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) (`winget install UB-Mannheim.TesseractOCR`, `sudo apt install tesseract-ocr`) or RapidOCR (`pipx inject tidyshots rapidocr-onnxruntime`). Apple Vision reads screenshots noticeably better than Tesseract, so names are best on a Mac.

## Development

```bash
git clone https://github.com/prawalpokharel/tidyshots && cd tidyshots
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

`python docs/make_demo_gif.py` re-records the demo GIF from a real run on made-up screenshots in a throwaway folder.

The tests draw their own screenshots, work on copies in a temp folder, and check that apply followed by undo leaves the folder byte-for-byte and date-for-date identical. `python tests/evalset.py` prints the accuracy report for the 46 labelled screenshots.

## Licence

MIT
