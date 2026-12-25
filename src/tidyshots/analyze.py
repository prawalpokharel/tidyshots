"""Turn recognised text into a folder and a filename.

No language model is involved. Everything here is keyword and layout rules:
which words appear, how big the text is, and where on the screen it sits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median
from typing import Dict, List, Optional, Tuple

from .ocr import Line
from .words import is_common

CATEGORIES = [
    "Receipts", "Chats", "Code", "Maps", "Memes",
    "Documents", "Tickets", "Errors", "Settings", "Other",
]

MIN_SCORE = 2.5  # below this, a screenshot goes to "Other"
MARGIN = 0.5     # the best folder must beat the runner-up by this much


@dataclass
class Analysis:
    category: str
    stem: str                 # filename without date and extension
    title: str = ""
    source: str = ""
    amount: str = ""
    scores: Optional[Dict[str, float]] = None
    plain: bool = False       # a content-free name: the date gets the time added to it


# ------------------------------------------------------------------- cleaning

_STATUS_RE = re.compile(
    r"^(\d{1,2}[:.]\d{2}(\s?[ap]m)?|\d{1,3}\s?%|[45]g|lte|5ge|wi-?fi|carrier|no sim|"
    r"[•●.\s]+|\W+)$",
    re.IGNORECASE,
)
_CHROME_WORDS = {
    "back", "done", "cancel", "ok", "okay", "search", "edit", "close", "share", "menu",
    "next", "skip", "home", "more", "help", "file", "view", "window", "settings",
    "today", "yesterday", "delivered", "online", "send", "open", "save", "copy",
    "report", "retry", "ignore", "reopen", "dismiss", "continue", "yes", "no",
    "directions", "start", "call", "details", "messages", "type a message", "search here",
    "steps", "reload", "allow", "eject", "quit", "diagnose", "website", "go", "sign in",
    "log in", "imessage", "message", "on", "off",
}
_CHROME_SQUASHED = {w.replace(" ", "") for w in _CHROME_WORDS} | {"searchhere"}
_URL_RE = re.compile(
    r"(?<![@\w.])(?:https?://)?(?:www\.)?"
    r"((?:[a-z0-9-]+\.)+(?:com|org|net|io|dev|app|ai|edu|gov|tv|co\.uk|de|ca|fr|xyz))"
    r"(?=[/:?\s]|$)",
    re.IGNORECASE,
)


def _is_status(line: Line) -> bool:
    return line.y < 0.07 and bool(_STATUS_RE.match(line.text.strip()))


def _letters(text: str) -> int:
    return sum(ch.isalpha() for ch in text)


_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text))


def word_count(text: str) -> int:
    """Words in a line. Chinese, Japanese and Korean have no spaces, so two
    characters count as roughly one word."""
    cjk = len(_CJK_RE.findall(text))
    return len(_CJK_RE.sub(" ", text).split()) + (cjk + 1) // 2


def tidy_title(text: str) -> str:
    """Drop bullets, arrows and other glyphs that readers pick up around a title."""
    text = re.sub(r"^[^\w#$€£¥\"'“‘(\[]+", "", text.strip())
    return re.sub(r"[\s›>‹<•·|→]+$", "", text)


def _is_junk_title(text: str) -> bool:
    t = tidy_title(text)
    if _letters(t) < 3 and not (has_cjk(t) and _letters(t) >= 2):
        return True
    bare = t.lower().strip(" .:…<>‹›")
    if re.fullmatch(r"\d+(?:[.,:]\d+)? ?(?:min|mins|km|mi|hr|hrs|h|m|kcal|bpm|%)", bare):
        return True   # a bare measurement such as "24 min" says nothing on its own
    if bare in _CHROME_WORDS or bare in _CHROME_SQUASHED:  # some readers drop the spaces
        return True
    parts = [w.strip(".…") for w in bare.split()]
    if 1 < len(parts) <= 3 and all(w in _CHROME_WORDS for w in parts):
        return True   # a row of buttons read as one line, e.g. "Directions Save"
    if _URL_RE.fullmatch(t.replace(" ", "")) or t.lower().startswith(("http://", "https://")):
        return True
    return False


# -------------------------------------------------------------------- sources

# (name shown in filenames, pattern, categories it is allowed in or None for any)
_BRANDS: List[Tuple[str, str, Optional[set]]] = [
    ("Uber Eats", r"\bUber ?Eats\b", None),
    ("Uber", r"\bUber\b", None),
    ("Lyft", r"\bLyft\b", None),
    ("DoorDash", r"\bDoorDash\b", None),
    ("Grubhub", r"\bGrubhub\b", None),
    ("Instacart", r"\bInstacart\b", None),
    ("Deliveroo", r"\bDeliveroo\b", None),
    ("Amazon", r"\bAmazon\b|\bamazon\.", None),
    ("Starbucks", r"\bStarbucks\b", None),
    ("Walmart", r"\bWalmart\b", None),
    ("Costco", r"\bCostco\b", None),
    ("IKEA", r"\bIKEA\b", None),
    ("PayPal", r"\bPayPal\b", None),
    ("Venmo", r"\bVenmo\b", None),
    ("Cash App", r"\bCash App\b", None),
    ("Zelle", r"\bZelle\b", None),
    ("Apple Pay", r"\bApple Pay\b", None),
    ("Airbnb", r"\bAirbnb\b", None),
    ("Booking.com", r"\bBooking\.com\b", None),
    ("Expedia", r"\bExpedia\b", None),
    ("Netflix", r"\bNetflix\b", None),
    ("Spotify", r"\bSpotify\b", None),
    ("WhatsApp", r"\bWhatsApp\b", None),
    ("Telegram", r"\bTelegram\b", None),
    ("iMessage", r"\biMessage\b", None),
    ("Messenger", r"\bMessenger\b", {"Chats"}),
    ("Signal", r"\bSignal\b", {"Chats"}),
    ("Discord", r"\bDiscord\b", None),
    ("Slack", r"\bSlack\b", None),
    ("Microsoft Teams", r"\bMicrosoft Teams\b", None),
    ("Instagram", r"\bInstagram\b", None),
    ("TikTok", r"\bTikTok\b", None),
    ("Snapchat", r"\bSnapchat\b", None),
    ("Reddit", r"\bReddit\b|\br/\w+", None),
    ("YouTube", r"\bYouTube\b", None),
    ("LinkedIn", r"\bLinkedIn\b", None),
    ("Facebook", r"\bFacebook\b", None),
    ("Twitter", r"\bTwitter\b", None),
    ("GitHub", r"\bGitHub\b", None),
    ("GitLab", r"\bGitLab\b", None),
    ("Stack Overflow", r"\bStack ?Overflow\b", None),
    ("Google Maps", r"\bGoogle Maps\b", None),
    ("Waze", r"\bWaze\b", None),
    ("Gmail", r"\bGmail\b", None),
    ("Notion", r"\bNotion\b", None),
    ("Figma", r"\bFigma\b", None),
    ("Zoom", r"\bZoom\b", {"Chats", "Errors"}),
    ("Chrome", r"\bGoogle Chrome\b|\bChrome\b", {"Errors"}),
    ("Safari", r"\bSafari\b", {"Errors"}),
    ("VS Code", r"\bVisual Studio Code\b|\bVS ?Code\b", {"Errors"}),
    ("Xcode", r"\bXcode\b", {"Errors"}),
    ("Ticketmaster", r"\bTicketmaster\b", None),
    ("Eventbrite", r"\bEventbrite\b", None),
    ("Delta", r"\bDelta\b", {"Tickets"}),
    ("United", r"\bUnited\b", {"Tickets"}),
    ("Ryanair", r"\bRyanair\b", None),
    ("easyJet", r"\beasyJet\b", None),
    ("Lufthansa", r"\bLufthansa\b", None),
    ("Emirates", r"\bEmirates\b", {"Tickets"}),
    ("Amtrak", r"\bAmtrak\b", None),
    ("Steam", r"\bSteam\b", {"Receipts", "Errors"}),
]
_BRAND_RES = [(name, re.compile(rx), only) for name, rx, only in _BRANDS]

_DOMAIN_BRANDS = {
    "github.com": "GitHub", "gitlab.com": "GitLab", "stackoverflow.com": "Stack Overflow",
    "amazon.com": "Amazon", "youtube.com": "YouTube", "reddit.com": "Reddit",
    "twitter.com": "Twitter", "x.com": "X", "linkedin.com": "LinkedIn",
    "instagram.com": "Instagram", "facebook.com": "Facebook", "google.com": "Google",
    "mail.google.com": "Gmail", "maps.google.com": "Google Maps",
    "docs.google.com": "Google Docs", "wikipedia.org": "Wikipedia",
    "en.wikipedia.org": "Wikipedia", "notion.so": "Notion", "figma.com": "Figma",
    "uber.com": "Uber", "paypal.com": "PayPal", "airbnb.com": "Airbnb",
    "netflix.com": "Netflix", "ticketmaster.com": "Ticketmaster",
}


def find_domain(lines: List[Line]) -> str:
    """The first web address visible on screen, e.g. 'github.com'."""
    for line in lines:
        m = _URL_RE.search(line.text)
        if m:
            domain = m.group(1).lower()
            return domain[4:] if domain.startswith("www.") else domain
    return ""


def find_source(lines: List[Line], category: str) -> str:
    """Which app or site the screenshot came from, when the screen says so."""
    if category == "Code":
        return ""
    for line in lines:  # top of the screen first
        for name, rx, only in _BRAND_RES:
            if only and category not in only:
                continue
            if rx.search(line.text):
                return name
    domain = find_domain(lines)
    if domain:
        return _DOMAIN_BRANDS.get(domain, domain)
    return ""


# -------------------------------------------------------------------- amounts

_NUM = (r"(?:\d{1,3}(?:[.\s\u00a0]\d{3})+,\d{2}|\d+,\d{2}(?!\d)"       # 1.234,56  97,46
        r"|\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)")           # 1,234.56  23.40
_MONEY_RE = re.compile(
    r"(?<![-−\d.,])(?:(?P<sym>[$€£₹¥])\s?(?P<num>" + _NUM + r")"
    r"|(?P<num2>" + _NUM + r")\s?(?P<code>€|USD|EUR|GBP|CAD|AUD|INR|CHF|円|원))"
)
_TOTAL_RE = re.compile(
    r"(?<!sub)(?<!sub )(?<!zwischen)\b(grand total|total|amount paid|amount due|you paid|charged|"
    r"gesamt\w*|summe|totale|importe|te betalen)\b|合計|お支払|总计|合计|합계|총액",
    re.IGNORECASE)
_CODE_SYMBOL = {"USD": "$", "EUR": "€", "GBP": "£", "CAD": "$", "AUD": "$", "INR": "₹",
                "CHF": "CHF ", "€": "€", "円": "¥", "원": "₩"}


def _parse_number(num: str) -> float:
    if re.search(r",\d{2}$", num):                      # decimal comma
        return float(re.sub(r"[.\s\u00a0]", "", num).replace(",", "."))
    return float(num.replace(",", ""))


def _amounts(text: str) -> List[Tuple[str, float]]:
    found = []
    for m in _MONEY_RE.finditer(text):
        sym = m.group("sym") or _CODE_SYMBOL.get(m.group("code") or "", "$")
        try:
            value = _parse_number(m.group("num") or m.group("num2"))
        except ValueError:
            continue
        if sym in ("¥", "₩"):
            pretty = f"{sym}{value:,.0f}"
        else:
            pretty = f"{sym}{value:.2f}" if value < 1000 else f"{sym}{value:,.2f}"
        found.append((pretty, value))
    return found


def find_total(lines: List[Line]) -> str:
    """The total on a receipt: the amount beside the word "total", else the largest."""
    best: Optional[Tuple[str, float]] = None
    for line in lines:
        if not _TOTAL_RE.search(line.text):
            continue
        same = _amounts(line.text)
        if not same:  # the amount is usually a separate piece of text on the same row
            for other in lines:
                if other is line:
                    continue
                if abs(other.cy - line.cy) <= max(line.h, other.h) * 0.6:
                    same.extend(_amounts(other.text))
        for amt in same:
            if best is None or amt[1] >= best[1]:
                best = amt
    if best is None:
        every = [a for line in lines for a in _amounts(line.text)]
        if every:
            best = max(every, key=lambda a: a[1])
    return best[0] if best else ""


# ----------------------------------------------------------------- categories

def _kw(text: str, table: List[Tuple[str, float]], cap: int = 3) -> float:
    score = 0.0
    for pattern, weight in table:
        hits = len(re.findall(pattern, text, re.IGNORECASE))
        score += min(hits, cap) * weight if hits else 0.0
    return score


_RECEIPT_KW = [
    (r"\breceipt\b", 3), (r"\bsubtotal\b", 3), (r"\btotal\b", 2), (r"\b(sales )?tax\b", 1.5),
    (r"\border (#|no\.?|number|id)", 2), (r"\binvoice\b", 3), (r"\bpaid\b", 1.5),
    (r"\bpayment\b", 1.5), (r"\btip\b", 1), (r"\b(visa|mastercard|amex|debit|credit card)\b", 1.5),
    (r"thank(s| you) for (riding|your order|your purchase|shopping)", 2.5),
    (r"\b(trip )?fare\b", 1.5), (r"\bqty\b", 1.5), (r"\bdelivery fee\b", 1.5),
    (r"\bservice fee\b", 1.5), (r"\brefund(ed)?\b", 1.5), (r"\btransaction\b", 1.5),
    (r"\b(rechnung|quittung|kassenbon|facture|factura|recibo|ricevuta|kvitto)\b", 3),
    (r"\b(zwischensumme|gesamt\w*|summe|mwst|tva|iva|btw)\b", 2),
    (r"領収|合計|小計|お支払|税込|영수증|합계|결제", 2.5),
]
_CHAT_KW = [
    (r"\bimessage\b", 3), (r"\bdelivered\b", 2), (r"\bread \d", 1.5), (r"\btyping\b", 1.5),
    (r"\bonline\b", 1), (r"\blast seen\b", 2.5), (r"\b(whatsapp|telegram|messenger)\b", 1.5),
    (r"\btype a message\b|\bmessage\.\.\.|\btext message\b", 2), (r"\b(slack|discord)\b", 1.5),
    (r"\breplied\b|\breplies\b", 1), (r"\b(lol|omg|haha+|btw|brb|thx)\b", 1),
    (r"既読|メッセージを入力|메시지 보내기|메시지 입력|发送消息|輸入訊息", 2.5),
]
_MAP_KW = [
    (r"\bdirections\b", 2.5), (r"\bgoogle maps\b", 3), (r"\bmaps\b", 1), (r"\beta\b", 2),
    (r"\barriv(e|al)\b", 1),
    (r"\broute\b", 1.5), (r"\bfastest\b", 1), (r"\btraffic\b", 1.5),
    (r"\bsearch here\b", 2), (r"\byour location\b", 2), (r"\bnearby\b", 1),
    (r"\b(st|ave|blvd|rd|hwy|street|avenue|boulevard)\b\.?", 0.7),
    (r"\bopen (now|until)\b|\bcloses\b", 1),
]
_TICKET_KW = [
    (r"\bboarding pass\b", 4), (r"\bboarding\b", 1.5), (r"\bgate\b", 1.5), (r"\bseat\b", 1.5),
    (r"\bflight\b", 2), (r"\bdepart(ure|s)\b", 1.5), (r"\bterminal\b", 0.5),
    (r"\b(e-?)?ticket\b", 2.5), (r"\badmit one\b", 3), (r"\bconfirmation (code|number|#)", 2),
    (r"\bbooking (ref|reference|code)", 2.5), (r"\bpassenger\b", 2), (r"\bcheck-?in\b", 1.5),
    (r"\bplatform\b", 1), (r"\bgeneral admission\b", 3), (r"\bdoors open\b", 2),
    (r"\bsection\b.*\brow\b", 2), (r"\b(coach|carriage)\b", 1),
    (r"乗車券|新幹線|搭乗券|予約番号|座席|号車|チケット", 2.5),
    (r"\b(bordkarte|fahrkarte|billet|biglietto|boleto)\b", 3),
]
_ERROR_KW = [
    (r"\berror\b", 2.5), (r"\bfail(ed|ure)\b", 2), (r"\bexception\b", 2.5), (r"\btraceback\b", 3),
    (r"\b(cannot|can[’']?t|couldn[’']?t|unable to)\b", 1.5),
    (r"\b(crashed|quit unexpectedly)\b", 3.5), (r"\bnot responding\b", 3),
    (r"\bsomething went wrong\b", 3), (r"\btry again\b", 1.5), (r"\bwarning\b", 1.5),
    (r"\bfatal\b", 2), (r"\bdenied\b", 1.5), (r"\bnot found\b", 1.5),
    (r"\b0x[0-9a-f]{4,}\b", 2), (r"\binvalid\b", 1), (r"\bproblem\b", 1.5),
    (r"\boops\b", 2), (r"\btimed out\b", 2),
    (r"\bno internet\b|\boffline\b", 1.5),
    (r"\bnot \w+ properly\b", 3), (r"can[’']?t be reached", 3.5), (r"\bERR_[A-Z_]+", 3),
    (r"\bDNS_PROBE\w*", 3), (r"took too long to respond", 2.5), (r"\bpage not found\b", 2),
    (r"connection is not private", 3), (r"\bcan[’']?t (open|connect|find)", 2),
    (r"\b\w*(Error|Exception):", 2.5), (r"\bsegmentation fault\b|\bpanic:", 3),
    (r"\berror code\b", 1.5), (r"\bcould not\b|\bcannot access\b", 1.5),
    (r"エラー|失敗しました|できません", 2.5), (r"\b(fehler|erreur|errore)\b", 2.5),
    (r"\bimpossible d[e'’]", 2.5), (r"\bendommagé|\bintrouvable\b|\béchec\b|a échoué", 2),
    (r"\bno se (pudo|puede)\b|\bha fallado\b", 2.5),
    (r"\bkonnte nicht\b|\bfehlgeschlagen\b|\bnicht gefunden\b", 2.5),
]
_STATUS_CODE_RE = re.compile(r"\b(404|500|502|503)\b")
# Distances and durations appear on maps, and also on fitness, delivery and travel screens.
_MAP_UNITS = [(r"\b\d+ ?min\b", 1.5), (r"\b\d+(\.\d+)? ?(mi|km|miles)\b", 2)]
_GAME_RE = re.compile(r"\b(score|high score|level|game over|press start|lives|round \d|"
                      r"player [12]|paused|respawn|xp|hp)\b", re.IGNORECASE)
_BUTTON_WORDS = {
    "ok", "okay", "cancel", "close", "eject", "reopen", "ignore", "report", "report...",
    "report…", "retry", "try again", "allow", "don't allow", "don’t allow", "quit",
    "force quit", "diagnose", "reload", "details", "dismiss", "continue", "yes", "no",
    "later", "not now", "restart", "learn more", "delete", "open", "save", "don't save",
    "don’t save", "move to trash", "abort", "send report", "close program",
}
_SETTINGS_WORDS = [
    r"wi-?fi", r"bluetooth", r"airplane mode", r"cellular|mobile data", r"notifications",
    r"sounds? (& |and )?haptics|sound & vibration", r"focus", r"screen time", r"general",
    r"display( & brightness)?", r"wallpaper", r"privacy( & security)?", r"battery",
    r"storage", r"accessibility", r"software update", r"passwords?", r"control cent(er|re)",
    r"personal hotspot|hotspot", r"face id|touch id", r"apps", r"network & internet",
    r"connected devices", r"system", r"appearance", r"siri", r"keyboard", r"vpn",
    r"dark mode", r"do not disturb", r"location services?", r"language & region",
]
_SETTINGS_RE = [re.compile(rf"^(?:{p})$", re.IGNORECASE) for p in _SETTINGS_WORDS]
_SETTINGS_HEAD = re.compile(r"^(system )?(settings|preferences|einstellungen|ajustes|réglages)$|^設定$",
                            re.IGNORECASE)
_SQL_RE = re.compile(
    r"^\s*(\d+\s+)?(SELECT|FROM|WHERE|(LEFT |INNER )?JOIN|GROUP BY|ORDER BY|INSERT INTO|"
    r"UPDATE|CREATE TABLE|HAVING|LIMIT|VALUES)\b|^\s*(\d+\s+)?</?[a-z][\w-]*(\s[^>]*)?>|"
    r"<!DOCTYPE", )
_DOC_KW = [
    (r"\bpage \d+\b", 1.5), (r"\babstract\b", 1.5), (r"\bchapter\b", 1), (r"\bintroduction\b", 1),
    (r"\bdear\b", 1), (r"\b(sincerely|regards)\b", 1.5), (r"\.(pdf|docx?)\b", 1.5),
]
_CODE_LINE_RE = re.compile(
    r"^\s*(\d+\s+)?(def |class |import |from \w+ import|function |const |let |var |return\b|if \(|"
    r"for \(|while \(|public |private |#include|fn |func |package |using |elif |else:|try:|except )"
    r"|[{};]\s*$|=>|==|!=|\(\)|\);|</\w+>|\bself\.|\bconsole\.log\b|^\s*(//|#!|/\*)|\w+\(.*\):$|"
    r"\w+ = \w+[\(\[\.]",
)
_CODE_FILE_RE = re.compile(
    r"\b([\w-]+\.(?:py|js|ts|tsx|jsx|rs|go|java|cpp|rb|swift|kt|php|sh|css|html|json|ya?ml|sql|ipynb))\b"
)
_CODE_SYMBOL_RE = re.compile(r"\b(?:def|function|class|fn|func)\s+([A-Za-z_]\w+)")


def _is_button(line: Line) -> bool:
    return line.text.strip().lower().rstrip(".…") in _BUTTON_WORDS or \
        line.text.strip().lower() in _BUTTON_WORDS


_COMMANDS = {
    "git", "npm", "npx", "yarn", "pnpm", "pip", "pip3", "python", "python3", "node", "cargo",
    "go", "make", "docker", "kubectl", "brew", "apt", "ssh", "curl", "wget", "ls", "cd", "cat",
    "grep", "top", "htop", "pytest", "ruby", "java", "swift", "terraform", "gcc", "sudo",
}
_PROMPT_CMD_RE = re.compile(r"^\s*[$%❯➜]\s?([a-z][a-z0-9]{1,9})\b")


def _terminal_command(lines: List[Line]) -> str:
    """The program named after the first command prompt, if it is a well-known one.

    Returns "terminal" for a prompt followed by anything else, "" for no prompt.
    """
    found = ""
    for line in lines:
        m = _PROMPT_CMD_RE.match(line.text)
        if m:
            if m.group(1) in _COMMANDS:
                return m.group(1)
            found = "terminal"
    return found


def _score(lines: List[Line]) -> Dict[str, float]:
    text = "\n".join(l.text for l in lines)
    n = len(lines)
    words = [word_count(l.text) for l in lines]
    total_words = sum(words)
    scores = {c: 0.0 for c in CATEGORIES}
    if n == 0:
        return scores

    # Receipts: money words, and they only count when prices are present.
    money = sum(len(_amounts(l.text)) for l in lines)
    receipts = _kw(text, _RECEIPT_KW) + min(money, 4) * 0.75
    scores["Receipts"] = receipts if money else receipts * 0.3

    # Maps: a distance or a travel time only counts next to a real map word.
    maps = _kw(text, _MAP_KW)
    scores["Maps"] = maps + _kw(text, _MAP_UNITS) if maps else min(_kw(text, _MAP_UNITS), 2.0)
    scores["Tickets"] = _kw(text, _TICKET_KW)

    # Chats: chat words plus the bubble layout (short lines hugging both sides).
    body = [l for l in lines if 0.12 < l.cy < 0.9]
    # A bubble has its row to itself; two-column layouts (receipts, tickets) do not.
    alone = [
        l for l in body
        if not any(o is not l and abs(o.cy - l.cy) < max(o.h, l.h) * 0.7 for o in body)
    ]
    left = sum(1 for l in alone if l.x < 0.2 and l.right < 0.8)
    is_left = lambda l: l.x < 0.2 and l.right < 0.8                      # noqa: E731
    is_right = lambda l: l.x > 0.3 and (l.right > 0.82 or l.x > 0.45)    # noqa: E731
    right = sum(1 for l in alone if is_right(l) and not is_left(l))
    chats = _kw(text, _CHAT_KW)
    # In a conversation the two sides take turns down the screen. A page with a
    # side panel has all of one side first, then all of the other.
    sides = [("L" if is_left(l) else "R") for l in sorted(alone, key=lambda l: l.cy)
             if is_left(l) or is_right(l)]
    turns = sum(1 for a, b in zip(sides, sides[1:]) if a != b)
    bubbles = (left >= 2 and right >= 2 and turns >= 2 and median(words) <= 9
               and len(alone) >= 0.6 * len(body))
    if bubbles:
        chats += 3 + min(left, right) * 0.4
    # A message list: the same few names beside clock times, again and again.
    stamps = len(re.findall(r"\b\d{1,2}:\d{2} ?(?:AM|PM)\b", text))
    channel = re.search(r"^#\s?[\w-]+$|\bmessage #", text, re.I | re.M)
    if channel and stamps >= 2:
        chats += 3
    # A feed of public posts is not a conversation: handles, likes and reposts.
    feed = len(re.findall(r"(?<!\w)@\w{2,}", text)) + len(re.findall(
        r"\b(?:likes?|reposts?|retweets?|views|subscribers|followers|upvotes|points)\b", text, re.I))
    if feed >= 3:
        chats = 0.0
    scores["Chats"] = chats

    # Code: share of lines that look like programming syntax.
    # Line numbers in the margin are ignored.
    written = [l for l in lines if not l.text.strip().isdigit()]
    code_lines = sum(1 for l in written if _CODE_LINE_RE.search(l.text) or _SQL_RE.search(l.text))
    if code_lines >= 3:
        scores["Code"] = (code_lines / len(written)) * 10 + (1.5 if _CODE_FILE_RE.search(text) else 0)
    if _terminal_command(lines):
        scores["Code"] += 4.0   # a command prompt: a terminal window

    # Errors: error words, weighted up inside a small dialog box with buttons.
    buttons = sum(1 for l in lines if _is_button(l))
    is_dialog = buttons >= 1 and n <= 12
    errors = _kw(text, _ERROR_KW)
    signs = sum(1 for pattern, _ in _ERROR_KW if re.search(pattern, text, re.IGNORECASE))
    if signs == 1 and errors <= 2.5 and not is_dialog:
        errors = min(errors, 1.5)   # a page that mentions "error" or "problem" once in passing
    if errors and _STATUS_CODE_RE.search(text):
        errors += 1   # "404" beside an error word; on its own it is just a number
    if errors and n <= 10:
        errors *= 1.3  # a short dialog box, rather than a page that mentions an error
    if is_dialog and re.search(r"\b(not|no|never|cannot|can[’']?t|couldn[’']?t|unable|"
                               r"unexpectedly|problem|before|sure you want)\b", text, re.I):
        errors += 2.5  # a system alert: a warning sentence above OK / Cancel
    scores["Errors"] = errors

    # Settings: a list whose rows are the names of settings.
    names = sum(1 for l in lines if any(rx.match(tidy_title(l.text)) for rx in _SETTINGS_RE))
    heading = any(_SETTINGS_HEAD.match(tidy_title(l.text)) for l in lines)
    scores["Settings"] = names * 1.3 + (2.0 if heading else 0.0)

    # Memes: a caption or two set over a picture. The evidence is the layout:
    # very little text, all of it large and centred, either in capitals or
    # split between the top and the bottom edge. A heading with a few lines
    # under it at the left margin is an ordinary page, and so is one modest
    # centred sentence (a subtitle) or a score counter (a game).
    biggest = max(l.h for l in lines)
    alpha = [ch for ch in text if ch.isalpha()]
    upper = sum(ch.isupper() for ch in alpha) / len(alpha) if alpha else 0
    # Some readers split one caption into pieces, so measure each row as a whole.
    rows: List[List[Line]] = []
    for l in sorted(lines, key=lambda l: l.cy):
        if rows and abs(rows[-1][0].cy - l.cy) < max(rows[-1][0].h, l.h) * 0.7:
            rows[-1].append(l)
        else:
            rows.append([l])
    centred = all(
        abs((min(l.x for l in row) + max(l.right for l in row)) / 2 - 0.5) <= 0.1
        and min(l.x for l in row) > 0.03 for row in rows)
    top_and_bottom = n >= 2 and min(l.cy for l in lines) < 0.25 and max(l.cy for l in lines) > 0.7
    if (n <= 4 and total_words <= 24 and biggest >= 0.045 and centred
            and not is_dialog and errors < MIN_SCORE and not buttons
            and not _GAME_RE.search(text)
            and (upper >= 0.7 or top_and_bottom or biggest >= 0.07)):
        scores["Memes"] = 3.0 + (3.0 if upper >= 0.7 else 0.0)

    # Documents: many long lines of prose.
    long_lines = sum(1 for w in words if w >= 7)
    docs = _kw(text, _DOC_KW, cap=1)
    if n >= 8 and long_lines / n >= 0.45:
        docs += 3 + min(long_lines, 20) * 0.1
    scores["Documents"] = docs
    return scores


def classify(lines: List[Line]) -> Tuple[str, Dict[str, float]]:
    scores = _score(lines)
    ranked = sorted(CATEGORIES[:-1], key=lambda c: scores[c], reverse=True)
    best, second = ranked[0], ranked[1]
    if scores[best] < MIN_SCORE:
        return "Other", scores
    # Too close to call between two folders: a plain name in Other is better
    # than a confident wrong label.
    if scores[second] >= MIN_SCORE and scores[best] - scores[second] < MARGIN:
        return "Other", scores
    return best, scores


# --------------------------------------------------------------------- titles

def pick_title(lines: List[Line], prefer_top: float = 0.5) -> str:
    """The headline: the largest text, with a nudge towards the top of the screen."""
    candidates = [l for l in lines if not _is_junk_title(l.text) and not _is_button(l)
                  and not _unsafe_line(l.text) and safe_words(tidy_title(l.text))]
    if not candidates:
        return ""
    typical = median(l.h for l in candidates) or 0.01

    def weight(line: Line) -> float:
        size = line.h / typical
        length_penalty = 0.6 if word_count(line.text) > 10 else 1.0
        return (size + (1 - line.y) * prefer_top) * length_penalty

    return tidy_title(max(candidates, key=weight).text)


def _chat_title(lines: List[Line]) -> str:
    header = [
        l for l in lines
        if l.y < 0.16 and not _is_junk_title(l.text)
        and not re.search(r"last seen|online|typing|imessage|whatsapp|telegram", l.text, re.I)
    ]
    if not header:
        return ""
    channel = [l for l in header if re.match(r"^#\s?[\w-]+$", l.text.strip())]
    if channel:                       # a channel name, e.g. "# design-team"
        return "#" + channel[0].text.strip().lstrip("# ")
    title = tidy_title(max(header, key=lambda l: l.h).text)
    # A contact or group name is short. A sentence up there is a message, not a name.
    return title if word_count(title) <= 4 and not re.search(r"[.!?,]", title) else ""


_EXCEPTION_RE = re.compile(r"^\s*([A-Z]\w*(?:Error|Exception))\b:?\s*(.*)$")


def _error_title(lines: List[Line]) -> str:
    for line in reversed(lines):      # a traceback ends with the line that matters
        m = _EXCEPTION_RE.match(line.text)
        if m:
            return f"{m.group(1)} {m.group(2)}".strip()
    table = [p for p, _ in _ERROR_KW] + [r"\bnot\b"]
    hits = [
        l for l in lines
        if word_count(l.text) >= 2 and not _is_button(l)
        and any(re.search(p, l.text, re.I) for p in table)
    ]
    if hits:
        tallest = max(l.h for l in hits)
        headline = [l for l in hits if l.h >= tallest * 0.8]
        return tidy_title(min(headline, key=lambda l: l.y).text)   # the top-most big one
    return pick_title(lines)


def _code_title(lines: List[Line]) -> str:
    """A file name such as ``parse_config.py``, or the first function or class.

    These two are the only things taken from code lines, and the only names
    allowed to contain an underscore: a file name with a known extension and
    the identifier after ``def`` or ``class`` name the code, they are never a
    value. Anything that reads like a credential is still refused.
    """
    def fine(name: str) -> bool:
        return (len(name) <= 40 and sum(ch.isdigit() for ch in name) < 4
                and not name.lower().startswith(".env"))

    for line in lines:
        m = _CODE_FILE_RE.search(line.text)
        if m and fine(m.group(1)):
            return m.group(1)
    for line in lines:
        m = _CODE_SYMBOL_RE.search(line.text)
        if m and fine(m.group(1)):
            return m.group(1)
    return ""


_ROUTE_RE = re.compile(r"\b([A-Z]{3})\s*(?:→|->|–|—|-|>|to|✈)\s*([A-Z]{3})\b")


def _ticket_title(lines: List[Line]) -> str:
    for line in lines:
        m = _ROUTE_RE.search(line.text)
        if m:
            return f"{m.group(1)} to {m.group(2)}"
    for line in lines:                # "Paris Gare de Lyon → Lyon Part-Dieu"
        m = re.match(r"^\s*(\S[^→➜➔•·]{1,30}?)\s*(?:→|➜|➔|->| • | · )\s*(\S[^→➜➔•·]{1,30})$",
                     line.text)
        if m and not any(ch.isdigit() for ch in m.group(1) + m.group(2)):
            return f"{m.group(1).strip()} to {m.group(2).strip()}"
    # Two big place names side by side: "SFO   JFK", "Leeds   York", "東京   新大阪".
    typical = median(l.h for l in lines) or 0.01
    big = [l for l in lines if l.h >= typical * 1.5 and word_count(l.text) <= 3
           and not _is_junk_title(l.text)]
    pairs = [
        (a, b) for a in big for b in big
        if b.x > a.right and abs(a.cy - b.cy) < max(a.h, b.h) * 0.6
    ]
    if pairs:
        a, b = max(pairs, key=lambda p: p[0].h + p[1].h)
        return f"{tidy_title(a.text)} to {tidy_title(b.text)}"
    title = pick_title(lines)
    return re.sub(r"\b(boarding pass|mobile ticket|e-?ticket|ticket)\b", "", title, flags=re.I).strip()


def _settings_title(lines: List[Line]) -> str:
    top = [l for l in lines if l.y < 0.3 and _letters(tidy_title(l.text)) >= 2
           and not tidy_title(l.text).lower().startswith(("settings", "back"))
           or (l.y < 0.3 and _SETTINGS_HEAD.match(tidy_title(l.text)) and l.h > 0.025)]
    if not top:
        return ""
    tallest = max(l.h for l in top)   # heights are approximate, so take the first big line
    title = tidy_title(min((l for l in top if l.h >= tallest * 0.75), key=lambda l: l.y).text)
    return "" if _SETTINGS_HEAD.match(title) else title


# ---------------------------------------------------------------------- names

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MAX_STEM = 70


def clean_for_filename(text: str, limit: int = _MAX_STEM) -> str:
    text = _BAD_CHARS.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" .-_")
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" .-_,")
    return text


def _without(text: str, word: str) -> str:
    """Drop ``word`` from the start of ``text`` so names don't say it twice."""
    if word and text.lower().startswith(word.lower()):
        return text[len(word):].lstrip(" :-–—,")
    return text


def _sentence(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        return text.capitalize()
    return text


def _capitalise(stem: str) -> str:
    """Capital first letter, except for names like iMessage or example.org."""
    first = stem.split(" ", 1)[0]
    if not stem or "." in first or any(c.isupper() for c in first[1:]):
        return stem
    return stem[0].upper() + stem[1:]


# -------------------------------------------------------------------- privacy
# A file name is seen by anyone who glances at the folder, by backups and by
# anything the folder is synced to. So a name is built only from words that
# pass an allow test (``safe_words``); it is not the screen text with known
# secrets taken out. Screens of a sensitive kind get a fixed label and
# nothing from the screen at all (``sensitive_kind``).

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SECRET_WORD_RE = re.compile(
    r"\b(passw\w*|passcode|passphrase|pin|cvv|cvc|otp|secret|"
    r"kennwort|passwort|contraseña|mot de passe)\b(?=\W*\S)", re.IGNORECASE)
# "code", "key" and "token" are everyday words; what follows is only treated
# as a secret when it is introduced like a value or has a digit in it.
_SECRET_VALUE_RE = re.compile(
    r"\b(code|key|token|código|clave|schlüssel)\b(?=\s*(?:[:=]|is\b|est\b|es\b|ist\b)"
    r"|\s+\S*\d)", re.IGNORECASE)
_YEAR_RE = re.compile(r"^(19|20)\d\d$")
_CLOCK_RE = re.compile(r"^\d{1,2}[:.h/]\d{2}$")
_VERSION_RE = re.compile(r"^v?\d{1,3}(?:\.\d{1,3}){1,2}$")
_CARD_RE = re.compile(r"(?<![\d-])(?:\d{4}[ -]\d{4}[ -]\d{4}[ -]\d{1,7}|\d{4}[ -]\d{6}[ -]\d{5}|"
                      r"\d{15,16})(?![\d-])")
# One capital in front, or a product-style name such as iPhone, MacBook, YouTube.
_NAME_SHAPE_RE = re.compile(r"^[a-z]?(?:[A-Z][a-z]{2,}){1,3}$")
_EDGE_PUNCT = "\"'“”‘’«»()[]{}<>,.;:!?…·•"


def _luhn(number: str) -> bool:
    """The checksum every payment card number passes."""
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _has_card_number(text: str) -> bool:
    for m in _CARD_RE.finditer(text):
        number = re.sub(r"\D", "", m.group())
        if 13 <= len(number) <= 19 and _luhn(number):
            return True
    return False


def _plain_word(core: str) -> bool:
    """An ordinary word: letters only, in an ordinary shape."""
    if not core.isalpha():
        return False
    if len(core) >= 12 and re.fullmatch(r"[0-9a-fA-F]+", core):
        return False                    # a run of hexadecimal that happens to be all letters
    if has_cjk(core):
        return len(core) <= 30
    if len(core) > 20:
        return False
    if core.islower() or core.istitle():
        return True
    if core.isupper():
        return len(core) <= 12          # a long run of capitals is more likely a key
    return bool(_NAME_SHAPE_RE.match(core))


def _allowed(token: str) -> bool:
    """May this one word of a title be copied into a file name?"""
    core = token.strip(_EDGE_PUNCT)
    if not core:
        return len(token) <= 2          # a lone dash, bullet or arrow between words
    if any(ch in core for ch in "=_@\\|~^`$€£¥₹#*<>{}[]"):
        return False
    if core.endswith(("'s", "’s")):
        core = core[:-2]
    if _plain_word(core):
        return True
    # two plain words joined by one hyphen or apostrophe: check-in, don't, l'heure
    parts = re.split(r"[-'’]", core)
    if len(parts) == 2 and all(p and _plain_word(p) for p in parts):
        return True
    if core in ("&", "+", "-", "–", "—", "→", "/", "x", "×"):
        return True
    digits = sum(ch.isdigit() for ch in core)
    if digits and core.isdigit():
        return digits <= 3 or bool(_YEAR_RE.match(core))
    if _CLOCK_RE.match(core) or _VERSION_RE.match(core):
        return True
    if re.match(r"^\d{1,3}(?:%|st|nd|rd|th|[a-z]{1,3}|-[a-z]{2,10})$", core):   # 50%, 3rd, 5km, 15-inch
        return True
    # a short mix of letters and digits such as 5G, E4, MP3, A1c
    if core.isalnum() and core.isascii() and len(core) < 8 and digits < 4 and len(core) <= 5:
        return True
    return False


def safe_words(text: str) -> str:
    """The words of a title that may go into a file name.

    A word is kept only if it is an ordinary word, a small number, a year, a
    clock time or a version number. Everything else is left out: e-mail
    addresses, anything with ``=``, ``_`` or other symbols in it, long mixes of
    letters and digits, long runs of capitals, numbers of four or more digits
    however they are split up, and whatever follows a word such as
    "password", "PIN" or "code".
    """
    text = _EMAIL_RE.sub(" ", text)
    cuts = [m.end() for m in (_SECRET_WORD_RE.search(text), _SECRET_VALUE_RE.search(text)) if m]
    if cuts:
        text = text[:min(cuts)]
    words = text.split()
    keep = [_allowed(w) for w in words]
    # Digit groups that add up to four or more digits are one long number.
    digits = [0 if _CLOCK_RE.match(w.strip(_EDGE_PUNCT)) or _VERSION_RE.match(w.strip(_EDGE_PUNCT))
              else sum(ch.isdigit() for ch in w) for w in words]
    i = 0
    while i < len(words):
        if digits[i]:
            j = i
            while j < len(words) and digits[j]:
                j += 1
            lone_year = j - i == 1 and _YEAR_RE.match(words[i].strip(_EDGE_PUNCT))
            if sum(digits[i:j]) >= 4 and not lone_year:
                for k in range(i, j):
                    keep[k] = False
            i = j
        else:
            i += 1
    kept = [w for w, ok in zip(words, keep) if ok]
    # Separators left dangling by a dropped word.
    while kept and not any(ch.isalnum() for ch in kept[-1]):
        kept.pop()
    while kept and not any(ch.isalnum() for ch in kept[0]):
        kept.pop(0)
    out = " ".join(kept).strip(" ,;:-–—+#")
    return out if any(ch.isalpha() for ch in out) else ""


redact = safe_words   # the earlier name


# Lines that are never used as a title: code, terminal lines and "key: value" rows.
_PROMPT_RE = re.compile(r"^\s*(?:[$%>❯➜]|PS |C:\\|\w+@[\w.-]+[:\s])")
_KEY_VALUE_RE = re.compile(r"^\s*[\w.()/-]+\s*[:=]\s*\S")


def _unsafe_line(text: str) -> bool:
    if "=" in text or "://" in text or "_" in text:
        return True
    if _PROMPT_RE.match(text) or _KEY_VALUE_RE.match(text):
        return True
    return bool(_CODE_LINE_RE.search(text))


_KEYS_RE = re.compile(
    r"\bsk-[A-Za-z0-9_-]{8,}|\b[rs]k_(?:live|test)_|\bgh[pousr]_[A-Za-z0-9]{8,}|\bgithub_pat_|"
    r"\bAKIA[0-9A-Z]{8,}|\bxox[abpr]-|-----BEGIN|\beyJ[A-Za-z0-9_-]{12,}|"
    r"\b\w*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIALS?)\w*\s*[=:]\s*\S|"
    r"(?i:\bapi[ -]?keys?\b|\baccess tokens?\b|\bsecret (?:access )?key\b|\bclient secret\b|"
    r"\bprivate key\b|\bbearer [A-Za-z0-9._-]{12,}|\bcredentials\b|\b\.env\b|\bssh-(?:rsa|ed25519)\b)")
_WALLET_RE = re.compile(
    r"\b(?:seed|recovery|secret recovery|backup|mnemonic) phrase\b|\bmnemonic\b|"
    r"\bback ?up your wallet\b|\bwallet (?:address|backup|recovery)\b|"
    r"\b(?:never|do ?n[o']t|don’t) share (?:these words|this phrase|your (?:seed|recovery))|"
    r"\bwrite (?:these|them|down these)\b.{0,20}\bwords\b|\b(?:12|24|twelve) words\b",
    re.IGNORECASE)
_SEED_WORD_RE = re.compile(r"^(?:\d{1,2}[.)]\s*)?[a-z]{3,8}$")
_HEALTH_RE = re.compile(
    r"\bpatients?\b|\bMRN\b|\bmedical (?:record|history|report)|\bdiagnos[ie]s\b|\bprescriptions?\b|"
    r"\bpregnan\w+|\bhCG\b|\bHIV\b|\blab (?:report|results?)\b|\btest results?\b|\bmychart\b|"
    r"\bbiopsy\b|\bantibody\b|\bhemoglobin\b|\bblood (?:test|pressure|sugar)\b|\bdosage\b|"
    r"\bsymptoms?\b|\btherap(?:y|ist)\b|\bpsychiatr\w+|\bclinic\b|\bhospital\b|"
    r"\bdoctor\b|\bpharmacy\b|\bRx\b|\brefills?\b|\b\d+ ?(?:mg|mcg|ml)\b|\btablets?\b|"
    r"\bnot detected\b|\b(?:non-?)?reactive\b|\bcollected\b.{0,30}\bordered by\b|\bscan\b.{0,40}\bmass\b|"
    r"\bbefund\b|\bdiagnóstico\b|\bordonnance\b|\brésultats? d['e ]", re.IGNORECASE)
_HEALTH_ALWAYS_RE = re.compile(
    r"\bpatient\b|\bMRN\b|\bdiagnos[ie]s\b|\bprescription\b|\bpregnan\w+|\bhCG\b|\bHIV\b|"
    r"\blab (?:report|results?)\b|\btest results?\b|\bmychart\b|\bbiopsy\b", re.IGNORECASE)
_ID_RE = re.compile(
    r"\bpassport\b|\bdriv(?:er|ing)'?s? licen[cs]e\b|\bsocial security\b|\bSSN\b|\bdate of birth\b|"
    r"\bDOB\b|\bgiven names?\b|\bsurname\b|\bnational id\b|\bidentity card\b|\bresidence permit\b|"
    r"\bpersonalausweis\b|\bcarte d'identité\b|[A-Z0-9<]{10,}<<", re.IGNORECASE)
_CODE_SCREEN_RE = re.compile(
    r"verification code|security code|authentication code|login code|\bauthenticator\b|"
    r"log-?in code|sign-?in code|one[- ]time (?:pass)?(?:code|word)|\botp\b|\b2fa\b|"
    r"two[- ](?:factor|step)|(?:pass)?code is\b|code:\s*\d|"
    r"code de (?:vérification|sécurité)|código de (?:verificación|seguridad)|"
    r"bestätigungscode|sicherheitscode|認証コード|验证码|인증번호", re.IGNORECASE)
_PASSWORD_SCREEN_RE = re.compile(
    r"\bpassw\w*|\bpasscode|\bpassphrase|\b1password\b|\bbitwarden\b|\blastpass\b|\bkeepass\w*|"
    r"\bkeychain\b|\bvault\b|\blogins?\b|\bsign[- ]in\b|\busername\b|\bSSID\b|\bWPA\d?\b|"
    r"\bwi-?fi key\b|\brouter admin\b|recovery (?:key|code)|\btap to (?:copy|reveal)\b|"
    r"\bkennwort|\bpasswort|contraseña|mot de passe|パスワード|密码|비밀번호", re.IGNORECASE)
_BANK_SCREEN_RE = re.compile(
    r"\biban\b|\bcvv\b|\bcvc\b|\bswift\b|\bbic\b|account number|routing number|sort code|"
    r"card number|available (?:balance|credit)|account holder|\bbeneficiary\b|"
    r"transfer details|bank details|virtual card|freeze card|name on card|"
    r"kontonummer|numéro de compte", re.IGNORECASE)
_BANK_ALWAYS_RE = re.compile(
    r"\biban\b|\bcvv\b|\bcvc\b|routing number|sort code|\b(?:available|current|portfolio|"
    r"statement|account|closing) balance\b|\baccount ending\b|\b(?:checking|savings) "
    r"(?:account|\()|\(\.{2,3}\d{4}\)|\bkontostand\b", re.IGNORECASE)
_PAYSLIP_RE = re.compile(
    r"\bpay ?slips?\b|\bpay ?stubs?\b|\bgross pay\b|\bnet pay\b|\bpay period\b|\bpayroll\b|"
    r"\bearnings statement\b|\bsalary\b|\bwages?\b|\bgehaltsabrechnung\b|\bbulletin de paie\b",
    re.IGNORECASE)
_PAYSLIP_STRONG_RE = re.compile(
    r"\bpay ?slips?\b|\bpay ?stubs?\b|\bgross pay\b|\bnet pay\b|\bpay period\b|"
    r"\bearnings statement\b", re.IGNORECASE)
_WIFI_RE = re.compile(
    r"\b(?:security|network|wi-?fi|wpa\d?|wireless) (?:key|password|passphrase)\b|\bWPA\d?\b|"
    r"\bSSID\b|\bshare network\b|\bnetwork security\b|\bscan (?:the qr code )?to join\b|"
    r"\bwireless network properties\b|\bnetwork name\b|\bwlan-schlüssel\b", re.IGNORECASE)
_CONTACT_FIELD_RE = re.compile(
    r"^\s*(?:mobile|home|work|phone|iphone|main|email|e-mail|fax|address|birthday)\s*$",
    re.IGNORECASE | re.MULTILINE)
_CONTACT_RE = re.compile(r"\badd to contacts\b|\bshare contact\b|\bcontact info\b|"
                         r"\bnew contact\b|\bedit contact\b", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?<!\d)\+?\d?[ (.-]{0,2}\d{3}[) .-]{1,2}\d{3}[ .-]\d{4}(?!\d)")
_MAIL_RE = re.compile(r"\binbox\b|^\s*(?:from|to|subject|cc|bcc)\s*:", re.IGNORECASE | re.MULTILINE)


def _looks_like_seed_words(lines: List[Line]) -> bool:
    """Three or more rows of short lower-case words, twelve or more in all."""
    numbered = sum(1 for l in lines
                   if re.fullmatch(r"\d{1,2}[.)]\s*[A-Za-z]{3,8}", l.text.strip()))
    if numbered >= 8:
        return True                       # one numbered word to a line
    rows = total = 0
    for line in lines:
        words = re.split(r"\s{1,}", re.sub(r"\d{1,2}[.)]\s*", "", line.text.strip()))
        if 2 <= len(words) <= 6 and all(re.match(r"^[a-z]{3,8}$", w) for w in words):
            rows += 1
            total += len(words)
    return rows >= 3 and total >= 12


def sensitive_kind(text: str, category: str = "Other", lines: Optional[List[Line]] = None) -> str:
    """A fixed label for a screen that must not be named after its own text.

    Returns "" for an ordinary screen. Keys and tokens, wallet recovery words,
    health records, identity documents, bank balances, payslips, network keys
    and contact cards are labelled whatever folder the screen would have gone to. Password, sign-in code, bank and mail screens
    are labelled when the name would otherwise be free text from the screen;
    a chat, receipt, ticket or error keeps its folder, because its name is
    built from a contact, a shop, a route or a short title of allowed words.
    """
    if _KEYS_RE.search(text):
        return "Keys and tokens"
    if _WALLET_RE.search(text) or (lines and _looks_like_seed_words(lines)):
        return "Wallet recovery words"
    if _HEALTH_ALWAYS_RE.search(text):
        return "Health screen"
    if _ID_RE.search(text):
        return "ID document"
    if _PAYSLIP_STRONG_RE.search(text):
        return "Payslip"
    if _has_card_number(text) or _BANK_ALWAYS_RE.search(text):
        return "Bank screen"
    if category == "Chats":
        return ""                         # a chat stays a chat; its default name says no more
    if _PAYSLIP_RE.search(text):
        return "Payslip"
    if _WIFI_RE.search(text):
        return "Wi-Fi settings"
    if _CONTACT_RE.search(text) or (
            len(_CONTACT_FIELD_RE.findall(text)) >= 2
            and (_PHONE_RE.search(text) or _EMAIL_RE.search(text))):
        return "Contact"
    if category not in ("Other", "Memes", "Settings", "Documents"):
        return ""
    if _PASSWORD_SCREEN_RE.search(text):
        return "Passwords screen"
    if _CODE_SCREEN_RE.search(text):
        return "Verification code"
    if _BANK_SCREEN_RE.search(text):
        return "Bank screen"
    if _HEALTH_RE.search(text):
        return "Health screen"
    if _MAIL_RE.search(text) and _EMAIL_RE.search(text):
        return "Mail screen"
    return ""


# Words that label something private. A screen showing any of them gets no heading.
_LABEL_RE = re.compile(
    r"\b(?:keys?|passwords?|passcodes?|passphrases?|codes?|pins?|secrets?|tokens?|balances?|"
    r"salar(?:y|ies)|results?|diagnos[ie]s|doses?|dosage|licen[cs]e|answers?|username|"
    r"signed in as|account (?:number|id))\b", re.IGNORECASE)

# What each folder's files are called when nothing else may be said.
_KIND = {"Receipts": "receipt", "Chats": "chat", "Code": "Code", "Maps": "map", "Memes": "Meme",
         "Tickets": "ticket", "Errors": "error", "Settings": "Settings", "Documents": "Doc",
         "Other": ""}
# Folders whose heading may be used. Never chats, receipts, tickets, maps or settings.
_HEADING_FOLDERS = ("Documents", "Errors", "Other")


def find_app(lines: List[Line], category: str) -> str:
    """An app, shop or site from the fixed list. Never a name taken from the screen."""
    if category == "Code":
        return ""
    for line in lines:
        for name, rx, only in _BRAND_RES:
            if (not only or category in only) and rx.search(line.text):
                return name
    return _DOMAIN_BRANDS.get(find_domain(lines), "")


def plain_heading(lines: List[Line]) -> str:
    """The line at the top of the screen, if every word in it is an everyday word.

    Returns "" otherwise, and for any screen that shows a label such as
    "password", "key", "code", "balance" or "result" anywhere on it. Names of
    people and products are not everyday words, so they never pass.
    """
    if not lines or _LABEL_RE.search("\n".join(l.text for l in lines)):
        return ""
    top = min(lines, key=lambda l: (l.y, l.x))
    words = [w.strip(_EDGE_PUNCT) for w in tidy_title(top.text).split()]
    words = [w for w in words if w]
    if not 1 <= len(words) <= 6 or _unsafe_line(top.text):
        return ""
    real = 0
    for word in words:
        if is_common(word):
            real += len(word) >= 3
        elif not (re.fullmatch(r"\d{1,2}", word) or _YEAR_RE.match(word)
                  or _VERSION_RE.match(word)):
            return ""
    return " ".join(words) if real else ""


def plain_name(lines: List[Line], category: str) -> str:
    """The default name: the app if it is a known one, what kind of screen, and no more."""
    app = find_app(lines, category)
    kind = _KIND[category]
    if category == "Code" and _terminal_command(lines):
        command = _terminal_command(lines)                 # from a fixed list of programs
        kind = "Code Terminal" if command == "terminal" else f"Code Terminal {command}"
    heading = plain_heading(lines) if category in _HEADING_FOLDERS else ""
    for said in (app, kind):
        heading = _without(heading, said) if said else heading
    parts = [app, kind, heading]
    return _capitalise(clean_for_filename(" ".join(p for p in parts if p)))


def analyze(lines: List[Line], descriptive: bool = False) -> Analysis:
    """Choose the folder and the name.

    By default the name says only what kind of screen it is: the folder, an
    app from a fixed list, and a heading made of everyday words. With
    ``descriptive`` it also uses text from the screen: the contact in a chat,
    the total on a receipt, a route, a file name.
    """
    lines = [l for l in lines if l.text.strip() and not _is_status(l)]
    if not lines:
        return Analysis("Other", "Screenshot", scores={}, plain=not descriptive)

    category, scores = classify(lines)
    kind = sensitive_kind("\n".join(l.text for l in lines), category, lines)
    if kind:
        # Passwords, sign-in codes and bank details: a plain label, nothing from the screen.
        return Analysis("Other", kind, title=kind, scores=scores, plain=not descriptive)
    if not descriptive:
        stem = plain_name(lines, category)
        return Analysis(category, stem or "Screenshot", source=find_app(lines, category),
                        scores=scores, plain=True)
    source = find_source(lines, category)
    title = ""
    amount = ""

    if category == "Receipts":
        amount = find_total(lines)
        head = [l for l in lines if l.y < 0.12 and not _is_junk_title(l.text)
                and not _amounts(l.text) and safe_words(tidy_title(l.text))]
        shop = tidy_title(min(head, key=lambda l: l.y).text) if head else pick_title(lines)
        who = source or _without(shop, "receipt")
        parts = [who, "receipt", amount]
    elif category == "Chats":
        title = _chat_title(lines)
        parts = [source, "chat",
                 title.lstrip("# ") if title.startswith("#") else f"with {title}" if title else ""]
    elif category == "Code":
        title = _code_title(lines)
        command = _terminal_command(lines)
        if command and not title:
            title = "Terminal" if command == "terminal" else f"Terminal {command}"
        parts = ["Code", title]
    elif category == "Maps":
        title = pick_title(lines)
        parts = ["Map", _without(title, "map")]
    elif category == "Memes":
        title = _sentence(" ".join(l.text.strip() for l in lines[:2]))
        parts = ["Meme", title]
    elif category == "Tickets":
        title = _ticket_title(lines)
        parts = [source, "ticket", _without(title, source)]
    elif category == "Errors":
        title = _error_title(lines)
        parts = [source, "error", _without(_without(title, source), "error")]
    elif category == "Settings":
        title = _settings_title(lines)
        parts = ["Settings", title]
    elif category == "Documents":
        title = pick_title(lines, prefer_top=1.5)
        parts = ["Doc", title]
    else:
        title = pick_title(lines)
        parts = [source, _without(title, source)]

    exempt = {amount, title} if category == "Code" else {amount}   # see _code_title
    parts = [p if p in exempt else safe_words(p) for p in parts if p]
    stem = _capitalise(clean_for_filename(" ".join(p for p in parts if p)))
    return Analysis(category, stem or "Screenshot", title=title, source=source,
                    amount=amount, scores=scores)
