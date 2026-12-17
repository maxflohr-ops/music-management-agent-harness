"""@accounting: tag a text, an email or a call, and the accounting desk picks it up.

Write "@accounting" anywhere the harness already listens:

  - a text in an artist's florra chat (act.json sources.imessage.groups), from you or a listed member
  - a text to yourself, in your own text-yourself thread. Name the artist to file it under them
  - an email in Apple Mail on this Mac, sent or received: the tag in your own words or in the subject.
    A tag that only appears in quoted replies doesn't count, so a thread is never picked up twice
  - an .eml file in the drop folder, for mail that isn't in Apple Mail (Gmail: ⋮ → Download message)
  - a call transcript the harness imported (`mimh calls scan`). On the call, say "at accounting"
  - by hand, for a conversation with no transcript: mimh accounting add "Riverside owes ... @accounting"

Each tagged item becomes one line on the accounting desk: in or out, amount and currency, who, the
due date, and the words it came from. You get a text in your own thread with a code: "yes CODE" logs it
to the ledger, "no CODE" drops it. Nothing is logged without that yes.

The desk tracks money. It never pays, sends, invoices or moves anything, and never marks anything
paid: the words "paid" or "sent" make a line "sent". It's paid when a statement or receipt shows it.

Guards that are always on:
  - account, card, routing and IBAN numbers are cut before anything is stored or texted
  - a message that changes who gets paid, or where money goes, or gives bank details with a number, is held
    as PAYEE CHANGE. A text yes can't log it. Call the sender on a number you already have, then
    `accounting answer CODE yes --called`
  - the same message is never queued twice. A line that matches one already logged (counterparty, amount,
    currency and due date) says so, and only your yes logs it again
  - an amount written in a way that could be misread (1,50 · 1.500 · $5 million) is flagged, never guessed

Files, manager-only, next to the acts and never inside an act's work folder (agents never see them):

  acts/_accounting/config.json   settings from `mimh accounting setup`
  acts/_accounting/state.json    every tagged item and where it stands
  acts/_accounting/ledger.csv    logged items in the Money Radar columns, to import into Notion or a sheet

  mimh accounting setup --approve-from +15551234567 [--notify] [--mail] [--drop ~/Accounting]
  mimh accounting scan           one pass: texts, mail, the drop folder, call transcripts, your answers
  mimh accounting watch          a pass every 30 seconds until stopped (`imessage watch` runs it too)
  mimh accounting list           everything tagged and where it stands
  mimh accounting answer CODE yes|no [--called]
  mimh accounting add "words"    tag something by hand

It reads the Messages database and the Mail folder read-only, needs no model and installs no
background job. Reading them needs Full Disk Access for the app that runs mimh, as the florra chat does.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path

from . import imessage
from .act import Act, acts_dir

FOLDER = "_accounting"
DEFAULTS = {"tag": "accounting", "approve_from": [], "approve_chat": "", "notify": False, "mail": False,
            "mail_dir": "~/Library/Mail", "drop": "", "db": "", "house": "House", "mail_every": 300,
            "dollar": "USD"}
COLUMNS = ("Item", "Direction", "Counterparty", "Amount", "Currency", "Desk", "Due", "Status",
           "Last checked", "Source", "Notes")
ANSWER = re.compile(r"^\s*(yes|y|no|n)\s+(a[a-f0-9]{6,10})\s*[.!]?\s*$", re.I)
NOT_AN_ANSWER = re.compile(r"^\s*(\S{1,12})\s+(a[a-f0-9]{6,10})\s*[.!]?\s*$", re.I)
# The harness's own texts and cards (this desk's, the florra chat's and Florra's line's) are never read
# back as new items. Approved replies end with the chat's sign-off, "— Florra" unless it was changed.
_CODE = r"[ca][a-f0-9]{5,16}\b"
OWN_NOTES = re.compile(
    rf"^(accounting ·|accounting is on|[^\n]{{1,80}} · {_CODE}|[^\n]{{1,80}} · [^\n]{{1,80}} asked “|"
    rf"Couldn't do |Okay, dropped {_CODE}|Approved {_CODE}|Done: {_CODE}|[^\n]{{1,80}}: {_CODE}\. Run |"
    rf"florra chat is on|Florra here, on for|Florra(?:'s text)? line is on|Got it|Saved your new )", re.I)
SIGN = "— Florra"
PASSAGE = 500
MAX_MAIL = 5_000_000
SKIP_BOXES = re.compile(r"trash|junk|spam|deleted|bin\b|drafts", re.I)

# ---- reading the words ---------------------------------------------------------------

COMMON = ("USD", "CAD", "GBP", "EUR", "AUD", "NZD", "JPY", "MXN", "CHF", "SEK", "NOK", "DKK", "BRL", "INR")
SYMBOLS = {"us$": "USD", "ca$": "CAD", "c$": "CAD", "au$": "AUD", "a$": "AUD", "$": "USD", "£": "GBP",
           "€": "EUR", "¥": "JPY"}
# 1,234.56 · 1.234,56 and 1.500.000 (read both ways) · 1,50 and 1.500 (read, and flagged: they could be either)
NUM = (r"\d{1,3}(?:\.\d{3})+,\d{1,2}(?!\d)|\d{1,3}(?:\.\d{3}){2,}(?![\d,])|\d{1,3}(?:,\d{3})+(?:\.\d+)?"
       r"|\d+(?:[.,]\d+)?")
SCALE = r"thousand|million|billion|mil|mm|bn|k|m"
SCALES_BY = {"k": 1000, "thousand": 1000, "m": 1_000_000, "mil": 1_000_000, "mm": 1_000_000,
             "million": 1_000_000, "bn": 1_000_000_000, "billion": 1_000_000_000}
CODES = "|".join(COMMON)
MONEY = re.compile(
    rf"(?P<sym>US\$|CA\$|AU\$|C\$|A\$|\$|£|€|¥)\s?(?P<n1>{NUM})(?P<k1>\s?(?:{SCALE})\b)?"
    rf"|\b(?P<c1>{CODES})\s?(?P<n2>{NUM})(?P<k2>\s?(?:{SCALE})\b)?"
    rf"|\b(?P<n3>{NUM})(?P<k3>\s?(?:{SCALE}))?\s?(?P<c2>{CODES})\b"
    rf"|\b(?P<n4>{NUM})(?P<k4>\s?(?:{SCALE}))?\s?(?P<bucks>bucks|dollars)\b"
    rf"|\b(?P<n5>\d+(?:\.\d+)?)(?P<k5>[kK])\b(?!\s*(?:views|streams|plays|followers|subs|subscribers|likes|"
    rf"fans|people|tickets|units|copies|impressions|saves|shares|comments|posts|videos|clips))", re.I)

IN_WORDS = re.compile(
    r"\b(owes? (?:us|me)|owed to (?:us|me)|(?:they|he|she) owes?|invoice (?:them|him|her|to|for)|invoicing|"
    r"bill (?:them|him|her)|(?:we|i) invoiced|(?:we|i) billed|received|got paid|payout|pays? us|paying us|"
    r"paid (?:us|me)|deposit(?:ed)? from|collect|advance from|reimburse (?:me|us)|royalt(?:y|ies)|"
    r"commission (?:from|on|owed)|receivable)\b", re.I)
OUT_WORDS = re.compile(
    r"\b((?:we|i) owe|paid(?! (?:us|me)\b)|pay(?! (?:us|me)\b)|paying(?! (?:us|me)\b)|sent|spent|cost|costs|"
    r"bill from|invoice from|invoiced (?:us|me)|billed (?:us|me)|charged (?:us|me)|fronted|expense|"
    r"bought|purchased|zelle(?:d)?|venmo(?:ed)?|cash ?app(?:ed)?|wired|reimburse (?!me\b|us\b)\w+|payable)\b",
    re.I)
SENT_WORDS = re.compile(r"\b(paid|sent|zelle(?:d)?|venmo(?:ed)?|cash ?app(?:ed)?|wired|received|got paid|"
                        r"deposited)\b", re.I)
INVOICED = re.compile(r"\b(invoiced|invoice (?:them|him|her|to|for|sent)|billed|sent (?:the |an )?invoice)\b", re.I)

NAME = r"@?[A-Z][\w&.'’-]*(?:\s+(?:&\s+)?[A-Z][\w&.'’-]*){0,3}"
WHO_AFTER = re.compile(rf"\b(?i:to|from|paid|pay|paying|invoice|invoiced|bill|billed|reimburse|owe|with)\s+({NAME})")
WHO_BEFORE = re.compile(rf"({NAME})\s+(?:owes|invoiced (?:us|me)|billed (?:us|me)|paid (?:us|me)|sent (?:us|me))\b")
WHO_LOWER = re.compile(r"\b(?:to|from|paid|pay|invoice|bill|sent|zelle(?:'d|d)?|venmo(?:'d|ed)?|wired)\s+"
                       r"(@?[a-z][\w&.'’-]{1,30})\b", re.I)
STOP = set("""the a an our my we i us me them him her it this that these those for on by due today tomorrow
him back you your they their there here and or but if so then via with from to of in at as is was be been
accounting florra everyone everybody someone somebody yesterday tonight week month year usd cad gbp eur aud
monday tuesday wednesday thursday friday saturday sunday january february march april may june july
august september october november december jan feb mar apr jun jul aug sep sept oct nov dec cash zelle
venmo paypal wire check cheque invoice invoices bill bills half full rest all""".split())

MONTHS = {m: i for i, ms in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                         "nov", "dec"), 1) for m in (ms,)}
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DUE = re.compile(
    r"\b(?:due|by|before|until|no later than)\s+(?:on\s+)?(?:the\s+)?"
    r"(?P<d>(?P<iso>\d{4}-\d{2}-\d{2})"
    r"|(?P<m1>\d{1,2})/(?P<d1>\d{1,2})(?:/(?P<y1>\d{2,4}))?"
    r"|(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(?P<yr>\d{4}))?"
    r"|(?P<wd>mon|tue|wed|thu|fri|sat|sun)[a-z]*"
    r"|today|tomorrow|end of (?:the )?month)\b", re.I)
NET = re.compile(r"\bnet\s?(\d{1,3})\b", re.I)

# What gets cut before anything is stored or texted.
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b", re.I)
KEYED = re.compile(r"\b((?i:account|acct|routing|aba|card|swift|bic|sort code|iban))\b"
                   r"((?i:\s*(?:#|no\.?|number|num)))?\s*[:#-]?\s*"
                   r"([A-Z]{0,6}[ -]?\d[\d -]{2,32}\d|[A-Z]{6}[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b)")
# Six or more digits near a bank word, however they're spaced: "Account number is 12345678".
BANK = r"account|acct|a/c|routing|aba|sort ?code|iban|swift|bic|card"
RUN = (r"(?<![\w$£€¥.,])(?!\d{4}-\d{2}-\d{2}(?!\d))\d(?:[ .-]?\d){5,}"
       rf"(?![\w]|[.,]\d|\s?(?:{CODES}|bucks|dollars)\b)")       # an amount with its currency stays
NEAR_AFTER = re.compile(rf"\b(?P<kw>{BANK})s?\b(?P<gap>[^\n\d]{{0,30}}?)(?P<run>{RUN})", re.I)
NEAR_BEFORE = re.compile(rf"(?P<run>{RUN})(?P<gap>[^\n\d]{{0,20}}?)\b(?P<kw>{BANK})s?\b", re.I)
LONG_NUMBER = re.compile(r"(?<![\w.,])\d(?:[ .-]?\d){8,40}(?![\w,]|\.\d)")
PAYEE = re.compile(
    r"\b(?:new|updated|changed|different|corrected|revised|replacement)\s+(?:bank(?:ing)?|account|routing|wire|"
    r"ach|payment|remittance|payee|beneficiary|iban|swift|sort code)\b"
    r"|\b(?:bank(?:ing)?|account|payment|wire|remittance|beneficiary)\s+(?:details|info(?:rmation)?|instructions|"
    r"number)s?\s+(?:have\s+|has\s+)?(?:changed|been updated|been changed|updated|are changing|will change)"
    r"|\bsend (?:it|the (?:money|payment|funds)|payment|funds) to (?:this|my new|our new|a new|another|a different)\b"
    r"|\b(?:change|update|changing|updating)\s+(?:the\s+|my\s+|our\s+|your\s+)?(?:payee|bank details|bank account|"
    r"account details|banking details|payment details|wire instructions|payment instructions|remittance details|"
    r"beneficiary)\b"
    r"|\bremit\s+(?:[\w$£€.,]+\s+){0,4}?to\b|\bwire\s+(?:[\w$£€.,]+\s+){0,4}?to\b"
    r"|\b(?:account|details|instructions)\s+(?:below|above|attached|enclosed)\b"
    r"|\b(?:following|below|attached|enclosed)\s+(?:bank(?:ing)?\s+)?(?:account|details|instructions)\b"
    r"|\b(?:changed|switched|moved|changing|switching|moving)\s+(?:our\s+|my\s+|their\s+)?banks?\b", re.I)
# "Going forward" only counts in a sentence about paying; "instead" only in a payment instruction, and
# never "$300 instead of $250", which corrects an amount.
PAYEE_SOON = re.compile(r"\b(?:going forward|moving forward|from now on|effective immediately|effective (?:today|now)|"
                        r"with immediate effect|as of today|future payments)\b", re.I)
PAY_WORDS = re.compile(r"\b(?:pay|paid|paying|payments?|remit|wire|send|sent|deposit|transfer|account|bank|"
                       r"zelle|venmo|paypal|cash ?app)\b", re.I)
INSTEAD = re.compile(r"\b(?:pay|send|wire|remit|deposit|transfer)\b.*\binstead\b(?!\s+of\s+(?:[$£€¥]|\d))", re.I)


def _cut(text: str) -> tuple[str, bool]:
    """(the text with account, card, routing and IBAN numbers cut; whether bank details were among them)."""
    bank = False

    def keyed(m):
        nonlocal bank
        kw = m.group(1).lower()
        if kw != "card" and (sum(c.isdigit() for c in m.group(3)) >= 6 or kw in ("swift", "bic", "iban")):
            bank = True
        return m.group(1) + (m.group(2) or "") + " [removed]"

    def iban(m):
        nonlocal bank
        if sum(c.isdigit() for c in m.group(0)) < 10:      # "FY26 tour plan" is not an IBAN
            return m.group(0)
        bank = True
        return "[removed]"

    def near(m):
        nonlocal bank
        bank = bank or m.group("kw").lower() != "card"
        return m.group(0).replace(m.group("run"), "[removed]")

    def long(m):
        s = m.group(0)
        if "." in s and not (13 <= sum(c.isdigit() for c in s) <= 19 and re.fullmatch(r"\d{3,6}(?:\.\d{3,6})+", s)):
            return s                                        # dots: only a card number, never an amount
        return "[number removed]"

    text = KEYED.sub(keyed, text)
    text = IBAN.sub(iban, text)
    for _ in range(6):                                      # "account and routing: 1234567, 021000021"
        cut = NEAR_BEFORE.sub(near, NEAR_AFTER.sub(near, text))
        if cut == text:
            break
        text = cut
    return LONG_NUMBER.sub(long, text), bank


def scrub(text: str) -> str:
    """Cut account, card, routing and IBAN numbers. Amounts and dates stay."""
    return _cut(text)[0]


def payee_change(text: str) -> bool:
    """Words that change who gets paid or where money goes, or bank details next to a number."""
    if PAYEE.search(text) or _cut(text)[1]:
        return True
    return any((PAYEE_SOON.search(s) and PAY_WORDS.search(s)) or INSTEAD.search(s)
               for s in re.split(r"(?<=[.!?\n])\s+", text))


def tag_re(tag: str, *, spoken=False):
    """The tag on its own: never inside a link (tiktok.com/@accounting) or an address (billing@accounting.co)."""
    t = re.escape(tag)
    written = r"(?<![^\s(\[{\"'“‘«,;*])@" + t + r"\b(?![.@/]\w)"
    if not spoken:
        return re.compile(written, re.I)
    said = rf"(?:^|(?<=[.!?:,\]]\s)|(?<=[.!?:,\]]))\s*(?:at|hey|ok|okay)\s+{t}\b"
    return re.compile(rf"{written}|{said}", re.I | re.M)


def _number(num: str) -> tuple[Decimal, bool]:
    """(the value, whether it could be read another way). 1.234,56 and 1.500.000 are clear; 1,50 and 1.500
    are read as written and flagged."""
    if "," in num and "." in num:
        if num.rfind(",") > num.rfind("."):
            return Decimal(num.replace(".", "").replace(",", ".")), False
        return Decimal(num.replace(",", "")), False
    if num.count(".") > 1:
        return Decimal(num.replace(".", "")), False
    if "," in num:
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", num):
            return Decimal(num.replace(",", "")), False
        return Decimal(num.replace(",", ".")), True
    return Decimal(num), "." in num and len(num.split(".")[1]) == 3


def _amount(passage: str, dollar: str):
    """The first amount in the words: (amount, currency, how many amounts there were, a bare k,
    an amount that could be misread)."""
    from .records import SCALES
    found, bare, unclear = [], [], False
    for m in MONEY.finditer(passage):
        g = m.groupdict()
        num = g["n1"] or g["n2"] or g["n3"] or g["n4"] or g["n5"]
        k = (g["k1"] or g["k2"] or g["k3"] or g["k4"] or g["k5"] or "").strip().lower()
        # Next to digits it didn't take (1.234,56 cut short), or a scale word: say so, never guess.
        if (k or re.match(r"[.,]?\d|\s?(?:" + SCALE + r")\b", passage[m.end():], re.I)
                or re.search(r"\d[.,]?$", passage[:m.start()])):
            unclear = True
        if g["n5"]:
            cur = dollar
            bare.append(True)
        elif g["sym"]:
            cur = SYMBOLS[g["sym"].lower()]
            if cur == "USD" and g["sym"] == "$":
                cur = "CAD" if re.search(r"\b(CAD|canadian)\b", passage, re.I) else dollar
        elif g["bucks"]:
            cur = dollar
        else:
            cur = (g["c1"] or g["c2"]).upper()
        try:
            value, either_way = _number(num)
            value *= SCALES_BY.get(k, 1)
        except InvalidOperation:
            continue
        unclear = unclear or either_way
        if value <= 0 or cur not in SCALES:
            continue
        unit = Decimal(1).scaleb(-SCALES[cur])
        if value != value.quantize(unit):
            continue
        found.append((str(value.quantize(unit)), cur))
    if not found:
        return "", "", 0, False, unclear
    return found[0][0], found[0][1], len(set(found)), bool(bare), unclear


def _direction(passage: str) -> str:
    ins = len(IN_WORDS.findall(passage)) + len(re.findall(r"\b(?i:invoice|bill) (?=[A-Z])(?!From\b)", passage))
    rest = IN_WORDS.sub(" ", passage)       # "got paid" is in; its "paid" is not also out
    outs = len(OUT_WORDS.findall(rest))
    if re.search(r"\b(?:invoice|bill) from\b", passage, re.I):
        ins = max(0, ins - 1)
    if ins > outs:
        return "in"
    if outs > ins:
        return "out"
    return ""


def _status(passage: str, direction: str) -> str:
    if direction == "in" and INVOICED.search(passage):
        return "invoiced"
    if SENT_WORDS.search(passage):
        return "sent"
    return "expected"


def _clean_name(raw: str, acts) -> str:
    words = raw.replace("’", "'").split()
    while words and words[-1].casefold().strip(".,'") in STOP:
        words.pop()
    while words and words[0].casefold().strip("@.,'") in STOP:
        words.pop(0)
    name = " ".join(words).strip(" .,;:-'")
    name = re.sub(r"'s$", "", name)
    if not name or name.casefold() in STOP or re.fullmatch(r"[\d.,$£€]+", name):
        return ""
    if name.upper() in COMMON:
        return ""
    return name[:60]


def _counterparty(passage: str, acts) -> str:
    text = re.sub(r"\[[^\]]*removed\]", " ", passage)
    for rx in (WHO_BEFORE, WHO_AFTER):
        for m in rx.finditer(text):
            name = _clean_name(m.group(1), acts)
            if name:
                return name
    for m in WHO_LOWER.finditer(text):
        name = _clean_name(m.group(1), acts)
        if name:
            return name
    return ""


def _due(passage: str, base: date) -> str:
    m = NET.search(passage)
    if m:
        return (base + timedelta(days=int(m.group(1)))).isoformat()
    m = DUE.search(passage)
    if not m:
        return ""
    g = m.groupdict()
    word = m.group("d").lower()
    try:
        if g["iso"]:
            return date.fromisoformat(g["iso"]).isoformat()
        if g["m1"]:
            y = int(g["y1"]) if g["y1"] else base.year
            y = y + 2000 if y < 100 else y
            d = date(y, int(g["m1"]), int(g["d1"]))
            if not g["y1"] and d < base:
                d = date(y + 1, d.month, d.day)
            return d.isoformat()
        if g["mon"]:
            y = int(g["yr"]) if g["yr"] else base.year
            d = date(y, MONTHS[g["mon"].lower()[:3]], int(g["day"]))
            if not g["yr"] and d < base:
                d = date(y + 1, d.month, d.day)
            return d.isoformat()
        if g["wd"]:
            ahead = (WEEKDAYS.index(g["wd"].lower()[:3]) - base.weekday()) % 7
            return (base + timedelta(days=ahead)).isoformat()
    except ValueError:
        return ""
    if word == "today":
        return base.isoformat()
    if word == "tomorrow":
        return (base + timedelta(days=1)).isoformat()
    if word.startswith("end of"):
        nxt = date(base.year + (base.month == 12), base.month % 12 + 1, 1)
        return (nxt - timedelta(days=1)).isoformat()
    return ""


def understand(passage: str, *, base: date, acts=(), dollar="USD", extra="") -> dict:
    """In or out, amount, who, due and status, from the tagged words. `extra` (a forwarded email) only
    fills an amount or a name the tagged words didn't give."""
    amt, cur, n, bare, unclear = _amount(passage, dollar)
    if not amt and extra:
        amt, cur, n, bare, unclear = _amount(extra, dollar)
    who = _counterparty(passage, acts) or (_counterparty(extra, acts) if extra else "")
    direction = _direction(passage) or (_direction(extra) if extra else "")
    out = {"direction": direction, "amount": amt, "currency": cur, "counterparty": who,
           "due": _due(passage, base), "standing": _status(passage, direction), "check": []}
    for key, label in (("direction", "in or out"), ("amount", "amount"), ("counterparty", "who")):
        if not out[key]:
            out["check"].append(label)
    if n > 1:
        out["check"].append("more than one amount")
    if unclear:
        out["check"].append("amount format")
    if bare:
        out["check"].append(f"currency (read as {cur})")
    return out


def route(acts, text: str) -> str:
    """The one act the words name (its name, slug or sources.accounting.match words). Otherwise house."""
    hits = []
    for a in acts:
        words = [a.act, a.slug.replace("-", " ")]
        extra = ((a.sources or {}).get("accounting") or {}).get("match") or []
        words += [w for w in extra if isinstance(w, str) and w.strip()]
        if any(re.search(r"(?<!\w)" + re.escape(w.strip()) + r"(?!\w)", text, re.I) for w in words if w.strip()):
            hits.append(a.slug)
    return hits[0] if len(hits) == 1 else ""


# ---- settings and state ----------------------------------------------------------------

def folder(base: Path | None = None) -> Path:
    f = (base or acts_dir()) / FOLDER
    if f.is_symlink() or (base or acts_dir()).is_symlink():
        raise ValueError("A linked accounting folder is not allowed")
    return f


def config(base: Path | None = None, *, require=True) -> dict:
    path = folder(base) / "config.json"
    raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    cfg = {**DEFAULTS, **{k: v for k, v in raw.items() if k in DEFAULTS}}
    cfg["approvers"] = {imessage.norm_handle(x) for x in cfg["approve_from"] or [] if imessage.norm_handle(x)}
    cfg["notify"] = cfg["notify"] is True
    cfg["mail"] = cfg["mail"] is True
    if not re.fullmatch(r"[A-Za-z][\w-]{1,30}", str(cfg["tag"] or "")):
        raise ValueError("Choose a one-word tag, like accounting")
    if require and not path.is_file():
        raise ValueError("Set up the accounting desk first: mimh accounting setup --approve-from <your number>")
    cfg["base"] = base
    return cfg


def configured(base: Path | None = None) -> bool:
    try:
        return (folder(base) / "config.json").is_file()
    except ValueError:
        return False


@contextmanager
def _locked(base: Path | None = None):
    """One writer at a time, like the florra chat."""
    from .exports import write_private
    f = folder(base)
    f.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = f / "state.json"
    with closing(sqlite3.connect(f / ".lock.sqlite3", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if path.is_symlink():
            raise ValueError("A linked accounting state file is not allowed")
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for k, v in (("messages", None), ("mail_since", None), ("mail_scanned", 0), ("calls_since", None),
                     ("items", {}), ("keys", {})):
            state.setdefault(k, v)
        before = json.dumps(state, sort_keys=True)
        yield state
        if json.dumps(state, sort_keys=True) != before:
            write_private(path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")


def setup(*, approve_from=(), notify=False, mail=False, mail_dir="", drop="", db="", house="", tag="",
          dollar="", base: Path | None = None) -> dict:
    """Save the desk's settings and start listening from now. Earlier texts, mail and calls are left alone."""
    from .exports import write_private
    old = config(base, require=False)
    approvers = sorted({imessage.norm_handle(x) for x in approve_from if imessage.norm_handle(x)}
                       or old["approvers"])
    if notify and not approvers:
        raise ValueError("Texting you needs your number or Apple ID email: --approve-from")
    cfg = {k: old[k] for k in DEFAULTS}
    cfg.update(approve_from=approvers, notify=bool(notify), mail=bool(mail))
    for key, value in (("mail_dir", mail_dir), ("drop", drop), ("db", db), ("house", house), ("tag", tag),
                       ("dollar", dollar)):
        if value:
            cfg[key] = value
    if cfg["dollar"] not in COMMON:
        raise ValueError("--dollar must be a currency code like USD or CAD")
    start_messages, own = None, ""
    if approvers or _artist_chats(Act.all(base)):
        try:
            with closing(imessage._connect({"db": cfg["db"]})) as con:
                own = imessage._own_thread(con, set(approvers)) if approvers else ""
                start_messages = imessage._latest(con)
        except (OSError, PermissionError):
            if notify:
                raise
    if approvers and start_messages is not None and not own:
        raise ValueError("Text yourself once from your phone (any message), then run setup again")
    cfg["approve_chat"] = own
    if cfg["drop"]:
        d = Path(cfg["drop"]).expanduser()
        if not d.is_dir() or d.is_symlink():
            raise ValueError(f"No drop folder at {d}. Make the folder first")
    f = folder(base)
    f.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_private(f / "config.json", json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
    now = time.time()
    with _locked(base) as st:
        if start_messages is not None:
            st["messages"] = start_messages
        st["mail_since"] = st["mail_since"] or now
        st["calls_since"] = st["calls_since"] or now
    return config(base)


# ---- items -------------------------------------------------------------------------------

def _code(items: dict) -> str:
    """A random code, so no sender can work out theirs from the message. Unique in this desk."""
    for _ in range(50):
        c = "a" + secrets.token_hex(3)
        if c not in items:
            return c
    raise ValueError("Code collision. Try again")


def _clip(text, n=240):
    t = " ".join(str(text).split())
    return t if len(t) <= n else t[:n - 1] + "…"


def _untag(tag, text) -> str:
    return " ".join(tag.sub(" ", scrub(str(text))).split()).replace("“ ", "“").replace(" ”", "”")


def _add(st, cfg, acts, *, key, source, where, who, passage, when: date, slug=None, extra="", route_text=""):
    """One tagged passage becomes one waiting item. The same source is never queued twice."""
    if key in st["keys"]:
        return None
    tag = tag_re(cfg["tag"], spoken=source == "call")
    clean = scrub(passage)[:PASSAGE]
    words = _clip(tag.sub(" ", clean).strip(" ,:;-—·"), PASSAGE)
    payee = any(payee_change(t) for t in (passage, extra[:20000], route_text) if t)
    extra = scrub(extra)[:4000]
    fields = understand(words, base=when, acts=acts, dollar=cfg["dollar"], extra=extra)
    if slug is None:
        slug = route(acts, f"{route_text} {words}")
    same = _same_line(fields, ledger(cfg.get("base")))
    if same:
        fields["check"].append(_repeat(same))
    code = _code(st["items"])
    names = {a.slug: a.act for a in acts}
    written = tag_re(cfg["tag"])
    item = {"code": code, "key": key, "source": source, "words": words,
            "where": _untag(written, where), "who": _untag(written, who),      # a subject can carry numbers too
            "act": slug or "", "desk": names.get(slug, "") or cfg["house"], **fields,
            "status": "held" if payee else "waiting", "payee_change": payee,
            "created": time.strftime("%Y-%m-%d %H:%M"), "day": when.isoformat()}
    if same:
        item["repeat_of"] = same.get("Last checked") or "an earlier day"
    st["items"][code] = item
    st["keys"][key] = code
    _notify(cfg, notice(item))
    return item


def notice(item) -> str:
    """The text you get. It never contains the tag, so it can't be read back as a new item."""
    if item["payee_change"]:
        return (f"accounting · {item['code']} · HOLD · {item['desk']}\n"
                f"PAYEE CHANGE in {item['where']}: “{_clip(item['words'], 160)}”\n"
                "Call the sender on a number you already have before anything moves. A text yes can't log this one.")
    money = " · ".join(x for x in (
        item["direction"] or "in or out?",
        f"{item['amount']} {item['currency']}" if item["amount"] else "amount?",
        item["counterparty"] or "who?",
        f"due {item['due']}" if item["due"] else "", item["standing"]) if x)
    lines = [f"accounting · {item['code']} · {item['desk']}", money,
             f"{item['where']}: “{_clip(item['words'], 200)}”"]
    if item["check"]:
        lines.append("check: " + ", ".join(item["check"]))
    lines.append(f"yes {item['code']} logs it · no {item['code']} drops it")
    return "\n".join(lines)


def _notify(cfg, text):
    if not (cfg["notify"] and cfg["approve_chat"]):
        return
    try:
        imessage.SENDER(cfg["approve_chat"], text)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"mimh accounting · could not text you: {exc}", file=sys.stderr)


# ---- the ledger ----------------------------------------------------------------------------

def ledger_path(base: Path | None = None) -> Path:
    return folder(base) / "ledger.csv"


def ledger(base: Path | None = None) -> list[dict]:
    p = ledger_path(base)
    if not p.is_file():
        return []
    return list(csv.DictReader(io.StringIO(p.read_text(encoding="utf-8"), newline="")))


FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _cell(value) -> str:
    """A spreadsheet never runs a cell as a formula: a leading = + - @ (or tab, return) gets a '."""
    v = "" if value is None else str(value)
    return "'" + v if v.startswith(FORMULA) else v


def _uncell(value: str) -> str:
    return value[1:] if value.startswith("'") and value[1:].startswith(FORMULA) else value


def _same_line(item, rows):
    """The latest ledger line with the same counterparty, amount, currency and due date."""
    if not (item["counterparty"] and item["amount"]):
        return None
    for r in reversed(rows):
        if (_uncell(r.get("Counterparty", "")).casefold() == item["counterparty"].casefold()
                and r.get("Amount") == item["amount"] and r.get("Currency") == item["currency"]
                and r.get("Due", "") == item["due"]):
            return r
    return None


def _repeat(row) -> str:
    return f"same as the line logged on {row.get('Last checked') or 'an earlier day'}: yes logs it again"


def _log(item, *, by, called, base):
    from .exports import write_private
    rows = ledger(base)
    today = date.today().isoformat()
    notes = [f"added by accounting desk {today} — confirm"]
    checks = [c for c in item["check"] if not c.startswith("same as the line")]
    if checks:
        notes.append("check: " + ", ".join(checks))
    if item.get("repeat_of"):
        notes.append(f"logged again after a yes: same as the line logged on {item['repeat_of']}")
    if called and item["payee_change"]:
        notes.append(f"payee change confirmed by phone by {by} {today}")
    if item["standing"] == "sent":
        notes.append("paid only when a statement or receipt shows it")
    rows.append({"Item": scrub(_clip(item["words"], 90)), "Direction": item["direction"],
                 "Counterparty": scrub(item["counterparty"]), "Amount": item["amount"], "Currency": item["currency"],
                 "Desk": item["desk"], "Due": item["due"], "Status": item["standing"], "Last checked": today,
                 "Source": scrub(item["where"]), "Notes": "; ".join(notes)})
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows({k: _cell(r.get(k, "")) for k in COLUMNS} for r in rows)
    write_private(ledger_path(base), out.getvalue())
    return "logged"


def _answer(st, cfg, code, verdict, *, by, via, called=False, base=None):
    code = code.strip().lower()
    item = st["items"].get(code)
    if not item:
        raise KeyError(f"No accounting item {code}")
    v = verdict.strip().lower()
    if v not in ("yes", "y", "no", "n"):
        raise ValueError(f"Answer yes {code} or no {code}. Nothing changed")
    if item["status"] not in ("waiting", "held"):
        return item
    if v in ("no", "n"):
        item.update(status="dropped", answered=time.strftime("%Y-%m-%d %H:%M"), via=via)
        _notify(cfg, f"accounting · {code} dropped. Nothing logged.")
        return item
    if item["status"] == "held" and not called:
        _notify(cfg, f"accounting · {code} is held: payee change. Call the sender on a number you already have, "
                     f"then at the Mac: mimh accounting answer {code} yes --called")
        raise ValueError("Held: payee change. Confirm by phone, then answer with --called at the Mac")
    if not item.get("repeat_of"):
        same = _same_line(item, ledger(base))
        if same:            # logged since this was queued: your yes was given without seeing that
            item["repeat_of"] = same.get("Last checked") or "an earlier day"
            item["check"] = list(item["check"]) + [_repeat(same)]
            _notify(cfg, f"accounting · {code} is the same as the line logged on {item['repeat_of']}. "
                         f"yes {code} logs it again · no {code} drops it")
            return item
    result = _log(item, by=by, called=called, base=base)
    item.update(status=result, answered=time.strftime("%Y-%m-%d %H:%M"), via=via)
    _notify(cfg, f"accounting · {code} logged to the ledger.")
    return item


def answer(code, verdict, *, called=False, by="local operator", base: Path | None = None) -> dict:
    cfg = config(base)
    with _locked(base) as st:
        return _answer(st, cfg, code, verdict, by=by, via="mac", called=called, base=base)


def add(words: str, *, who="you", act_slug="", base: Path | None = None) -> dict | None:
    """Tag something by hand: a conversation with no transcript."""
    cfg = config(base)
    acts = Act.all(base)
    if not tag_re(cfg["tag"]).search(words):
        words = f"@{cfg['tag']} {words}"
    if act_slug and act_slug not in {a.slug for a in acts}:
        raise ValueError(f"No act {act_slug}")
    key = "note:" + hashlib.sha256(f"{time.time()}:{words}".encode()).hexdigest()[:16]
    with _locked(base) as st:
        return _add(st, cfg, acts, key=key, source="note", where=f"note from {who}, {time.strftime('%b %d %H:%M')}",
                    who=who, passage=words, when=date.today(), slug=act_slug or None)


def items(base: Path | None = None) -> list[dict]:
    with _locked(base) as st:
        return sorted(st["items"].values(), key=lambda r: r["created"], reverse=True)


# ---- texts ---------------------------------------------------------------------------------

def _artist_chats(acts) -> dict:
    out = {}
    for a in acts:
        try:
            c = imessage.config(a, require=False)
        except ValueError:
            continue
        for g in c["groups"]:
            if imessage.GROUP_ID.fullmatch(g):
                out[g] = (a, c["members"])
    return out


def _signs(acts) -> set:
    """The sign-offs the harness puts on approved replies: "— Florra", or each chat's own."""
    out = {SIGN}
    for a in acts:
        for mode in ("imessage", "line"):
            try:
                out.add(str(imessage.config(a, require=False, mode=mode).get("sign") or "").strip())
            except (ValueError, KeyError):
                continue
    return out - {""}


def _harness_note(text: str, signs) -> bool:
    """One of the harness's own notes, cards or approved replies, never a new item."""
    t = text.strip()
    return bool(OWN_NOTES.match(t)) or any(t.endswith(s) for s in signs)


def _texts(st, cfg, acts, out, base):
    chats = _artist_chats(acts)
    guids = list(chats) + ([cfg["approve_chat"]] if cfg["approve_chat"] else [])
    if not guids:
        return
    with closing(imessage._connect({"db": cfg["db"]})) as con:
        if st["messages"] is None:
            st["messages"] = imessage._latest(con)
            return
        marks = ",".join("?" * len(guids))
        rows = con.execute(f"""
            SELECT m.ROWID AS rowid, m.text, m.attributedBody, m.is_from_me, m.date AS date, h.id AS handle,
                   c.guid AS chat
            FROM message m
            JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
            JOIN chat c ON c.ROWID = cmj.chat_id
            LEFT JOIN handle h ON h.ROWID = m.handle_id
            WHERE m.ROWID > ? AND c.guid IN ({marks})
            ORDER BY m.ROWID""", [int(st["messages"]), *guids]).fetchall()
    tag = tag_re(cfg["tag"])
    signs = _signs(acts)
    for r in rows:
        st["messages"] = max(int(st["messages"]), int(r["rowid"]))
        text = (r["text"] or imessage.attributed_text(r["attributedBody"]) or "").strip()
        if not text:
            continue
        when_s = imessage._apple_time(r["date"])
        when = date.fromisoformat(when_s[:10]) if when_s else date.today()
        stamp = datetime.strptime(when_s, "%Y-%m-%d %H:%M").strftime("%b %d %H:%M") if when_s else ""
        who = imessage.norm_handle(r["handle"])
        if r["chat"] == cfg["approve_chat"]:
            if r["is_from_me"] or who not in cfg["approvers"]:
                continue
            a = ANSWER.match(text) or NOT_AN_ANSWER.match(text)
            if a:
                code = a.group(2).lower()
                if code in st["items"]:
                    try:
                        out["answers"].append(_answer(st, cfg, code, a.group(1), by="text", via="text", base=base))
                    except (ValueError, KeyError, OSError) as exc:
                        out["problems"].append(f"{code}: {exc}")
                        if not ANSWER.match(text):
                            _notify(cfg, f"accounting · {code}: {exc}.")
                continue
            if _harness_note(text, signs) or not tag.search(text):
                continue
            item = _add(st, cfg, acts, key=f"text:{r['chat']}:{r['rowid']}", source="text",
                        where=f"your text, {stamp}", who="you", passage=text, when=when)
        elif r["chat"] in chats:
            a, members = chats[r["chat"]]
            if r["is_from_me"]:
                if _harness_note(text, signs):
                    continue
                name = a.decider
            elif who in members:
                name = members.get(who) or a.act
            else:
                continue
            if not tag.search(text):
                continue
            item = _add(st, cfg, acts, key=f"text:{r['chat']}:{r['rowid']}", source="text",
                        where=f"text from {name}, {stamp}", who=name, passage=text, when=when, slug=a.slug)
        else:
            continue
        if item:
            out["items"].append(item)


# ---- mail ----------------------------------------------------------------------------------

QUOTE_START = re.compile(
    r"^(?:-{2,}\s*Forwarded message\s*-{2,}|Begin forwarded message:|-{2,}\s*Original Message\s*-{2,}|"
    r"On [^\n]{0,200}(?:\n[^\n]{0,200})?wrote:\s*$|From:\s.+\n(?:Sent|Date):\s)", re.M | re.I)


def _body(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError):
        payload = part.get_payload(decode=True) or b""
        text = payload.decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", text)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return text.replace("\r", "")


def own_words(body: str) -> tuple[str, str]:
    """(what the writer wrote, what they forwarded or quoted). Quoted lines never carry a tag."""
    m = QUOTE_START.search(body)
    own, rest = (body[:m.start()], body[m.start():]) if m else (body, "")
    own = "\n".join(line for line in own.split("\n") if not line.lstrip().startswith(">"))
    return own.strip(), rest


def mail_item(st, cfg, acts, raw: bytes, *, where_from="Mail"):
    if not raw or len(raw) > MAX_MAIL:
        return None
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        subject = " ".join(str(msg.get("Subject", "")).split())
        name, addr = (getaddresses([str(msg.get("From", ""))]) or [("", "")])[0]
        mid = str(msg.get("Message-ID", "")).strip() or "sha:" + hashlib.sha256(raw).hexdigest()[:24]
        refs = re.findall(r"<[^<>\s]+>", str(msg.get("References") or msg.get("In-Reply-To") or ""))
        try:
            when = parsedate_to_datetime(str(msg.get("Date"))).astimezone().date()
        except (TypeError, ValueError, IndexError, OverflowError):
            when = date.today()
        body = _body(msg)
    except (ValueError, TypeError, LookupError, AttributeError, UnicodeError):
        return None
    tag = tag_re(cfg["tag"])
    own, rest = own_words(body)
    sender = (name or addr or "someone").strip()
    where = f"email “{_clip(subject, 60)}” from {sender}, {when.strftime('%b %d')}"
    if tag.search(own):
        hit = tag.search(own)
        para_start = own.rfind("\n\n", 0, hit.start()) + 1
        para_end = own.find("\n\n", hit.end())
        passage = own[para_start:para_end if para_end > 0 else None].strip()
        if len(tag.sub("", passage).strip(" ,:;-—\n")) < 6:      # the tag on its own line: take what's next
            passage = own[para_start:para_start + PASSAGE]
        key = "mail:" + mid
    elif tag.search(subject):
        passage = subject + "\n" + own[:PASSAGE]
        key = "mail-thread:" + (refs[0] if refs else mid)       # one item per tagged thread, not per reply
    else:
        return None
    return _add(st, cfg, acts, key=key, source="email", where=where, who=sender, passage=passage, when=when,
                extra=rest, route_text=subject)


def _emlx(path: Path) -> bytes:
    data = path.read_bytes()
    first, _, after = data.partition(b"\n")
    try:
        n = int(first.strip())
    except ValueError:
        return data
    return after[:n]


def _mail(st, cfg, acts, out, *, force=False):
    now = time.time()
    if cfg["drop"]:
        d = Path(cfg["drop"]).expanduser()
        if d.is_dir() and not d.is_symlink():
            for p in sorted(d.iterdir()):
                if p.suffix.lower() in (".eml", ".emlx") and p.is_file() and not p.is_symlink():
                    if p.stat().st_size > MAX_MAIL:
                        continue
                    raw = _emlx(p) if p.suffix.lower() == ".emlx" else p.read_bytes()
                    item = mail_item(st, cfg, acts, raw)
                    if item:
                        out["items"].append(item)
    if not cfg["mail"]:
        return
    if not force and now - float(st["mail_scanned"] or 0) < int(cfg["mail_every"]):
        return
    since = float(st["mail_since"] or now) - 120     # a small overlap; keys stop repeats
    root = Path(cfg["mail_dir"]).expanduser()
    if not root.is_dir():
        out["problems"].append(f"No Mail folder at {root}. Is Apple Mail set up on this Mac?")
        return
    try:
        found = []
        for top, dirs, files in os.walk(root):
            dirs[:] = sorted(x for x in dirs if not SKIP_BOXES.search(x) and not x.startswith("."))
            for fname in files:
                if not fname.endswith(".emlx") or fname.endswith(".partial.emlx"):
                    continue
                p = Path(top) / fname
                try:
                    s = p.stat()
                except OSError:
                    continue
                if s.st_mtime < since or s.st_size > MAX_MAIL:
                    continue
                stem = fname.split(".", 1)[0]
                found.append((s.st_mtime, int(stem) if stem.isdigit() else 0, str(p), p))
        # Oldest first, whatever order the disk lists them in, so a thread's first message is the
        # one that opens its item. Mail numbers its files in arrival order, which breaks mtime ties.
        for _m, _n, _s, p in sorted(found, key=lambda t: t[:3]):
            item = mail_item(st, cfg, acts, _emlx(p))
            if item:
                out["items"].append(item)
    except PermissionError as exc:
        raise PermissionError("Can't read Mail. Give the app that runs mimh Full Disk Access "
                              "(System Settings → Privacy & Security → Full Disk Access)") from exc
    st["mail_since"] = now
    st["mail_scanned"] = now


# ---- calls ---------------------------------------------------------------------------------

def _calls(st, cfg, acts, out):
    since = float(st["calls_since"] or 0)
    said = tag_re(cfg["tag"], spoken=True)
    for a in acts:
        d = a.work / "transcripts"
        if not d.is_dir() or d.is_symlink():
            continue
        for p in sorted(d.glob("*.txt")):
            try:
                if p.is_symlink() or p.stat().st_mtime < since or p.stat().st_size > MAX_MAIL:
                    continue
                lines = p.read_text(encoding="utf-8", errors="replace").split("\n")
            except OSError:
                continue
            m_day = re.match(r"(\d{4}-\d{2}-\d{2})", p.name)
            when = date.fromisoformat(m_day.group(1)) if m_day else date.today()
            title = re.sub(r"^\d{4}-\d{2}-\d{2}-?", "", p.stem).replace("-", " ") or p.stem
            for i, line in enumerate(lines):
                hit = said.search(line)
                if not hit:
                    continue
                passage = line[hit.start():]
                if len(said.sub("", passage).strip(" ,:;.-")) < 12 and i + 1 < len(lines):
                    passage += " " + re.sub(r"^\[[^\]]*\]\s*", "", lines[i + 1])
                speaker = re.match(r"^(?:\[[^\]]*\]\s*)?([^:\[\]]{1,40}):", line)
                who = speaker.group(1).strip() if speaker else "the call"
                item = _add(st, cfg, acts, key=f"call:{a.slug}:{p.name}:{i + 1}", source="call",
                            where=f"call “{_clip(title, 50)}” line {i + 1}", who=who, passage=passage,
                            when=when, slug=a.slug)
                if item:
                    out["items"].append(item)


# ---- one pass ------------------------------------------------------------------------------

def scan(base: Path | None = None, *, force_mail=False) -> dict:
    """One pass, oldest first: tagged texts and your answers, mail, the drop folder, call transcripts."""
    cfg = config(base)
    acts = Act.all(base)
    out = {"items": [], "answers": [], "problems": []}
    with _locked(base) as st:
        for step in (lambda: _texts(st, cfg, acts, out, base), lambda: _mail(st, cfg, acts, out, force=force_mail),
                     lambda: _calls(st, cfg, acts, out)):
            try:
                step()
            except (OSError, PermissionError, sqlite3.Error) as exc:
                out["problems"].append(str(exc))
    return out


# ---- command line --------------------------------------------------------------------------

def register(sub):
    p = sub.add_parser("accounting", help="@accounting: tag a text, email or call and the accounting desk logs it after your yes")
    p.add_argument("action", choices=["setup", "scan", "watch", "list", "answer", "add", "ledger"])
    p.add_argument("words", nargs="*", help="answer: CODE yes|no · add: the words to log")
    p.add_argument("--approve-from", action="append", default=[], help="your own number or Apple ID email")
    p.add_argument("--notify", action="store_true", help="text each item to your own thread, and take yes/no there")
    p.add_argument("--mail", action="store_true", help="also read Apple Mail on this Mac for the tag")
    p.add_argument("--mail-dir", default="", help="a different Mail folder (testing)")
    p.add_argument("--drop", default="", help="a folder you drop .eml files into")
    p.add_argument("--house", default="", help="the desk name for items that name no act, like Florra")
    p.add_argument("--dollar", default="", help="what a bare $ means: USD (default) or CAD")
    p.add_argument("--tag", default="", help="the word after @ (default accounting)")
    p.add_argument("--db", default="", help="a different Messages database (testing)")
    p.add_argument("--called", action="store_true", help="you confirmed a payee change by phone")
    p.add_argument("--every", type=int, default=30, help="seconds between passes for watch")


def print_pass(res):
    for i in res["items"]:
        money = f"{i['amount']} {i['currency']}" if i["amount"] else "amount?"
        print(f"{i['code']:<9} {i['status']:<8} {i['desk'][:16]:<16} {i['direction'] or '?':<3} {money:<14} "
              f"{(i['counterparty'] or 'who?')[:18]:<18} {i['where']}")
    for a in res["answers"]:
        print(f"{a['code']:<9} {a['status']}")
    for p in res["problems"]:
        print(f"problem: {p}")


def run(args) -> int:
    if args.action == "setup":
        if args.notify:
            imessage.PING()
        c = setup(approve_from=args.approve_from, notify=args.notify, mail=args.mail, mail_dir=args.mail_dir,
                  drop=args.drop, db=args.db, house=args.house, tag=args.tag, dollar=args.dollar)
        reads = ["texts in each act's florra chat"] + (["your own text thread"] if c["approve_chat"] else []) + \
                (["Apple Mail"] if c["mail"] else []) + ([f"the drop folder {c['drop']}"] if c["drop"] else []) + \
                ["imported call transcripts"]
        print(f"@{c['tag']} is on. Reading: {', '.join(reads)}. From now on, never history. "
              + ("Each item texts you for a yes." if c["notify"] else "Answer with `mimh accounting answer CODE yes`."))
        _notify(c, f"accounting is on. Tag a text, email or call with the word accounting after an at sign. "
                   "Each one comes here with a code. Reply yes or no with the code.")
        return 0
    if args.action == "scan":
        print_pass(scan(force_mail=True))
        return 0
    if args.action == "watch":
        every = max(5, args.every)
        print(f"Watching for @{config()['tag']} every {every}s. Ctrl-C stops.")
        try:
            while True:
                try:
                    print_pass(scan())
                except (sqlite3.OperationalError, OSError) as exc:
                    print(f"problem: {exc}", file=sys.stderr)
                time.sleep(every)
        except KeyboardInterrupt:
            return 0
    if args.action == "list":
        rows = items()
        if not rows:
            print("Nothing tagged yet.")
        for i in rows:
            money = f"{i['amount']} {i['currency']}" if i["amount"] else "amount?"
            print(f"{i['code']:<9} {i['status']:<9} {i['created']}  {i['desk'][:14]:<14} {i['direction'] or '?':<3} "
                  f"{money:<14} {(i['counterparty'] or 'who?')[:18]:<18} {_clip(i['words'], 60)}")
        return 0
    if args.action == "answer":
        if len(args.words) != 2:
            raise ValueError("Use: accounting answer CODE yes|no")
        r = answer(args.words[0], args.words[1], called=args.called)
        print(f"{r['code']}: {r['status']}" + (f" · same as the line logged on {r.get('repeat_of')}. Answer yes "
                                               "again to log it again" if r["status"] in ("waiting", "held") else ""))
        return 0
    if args.action == "add":
        if not args.words:
            raise ValueError('Use: accounting add "Riverside owes us $500 for the Leeds show"')
        r = add(" ".join(args.words), act_slug=getattr(args, "act", "") or "")
        if r:
            print(notice(r))
        return 0
    if args.action == "ledger":
        print(ledger_path())
        for r in ledger():
            print(f"{r['Status']:<9} {r['Direction']:<3} {r['Amount']:>12} {r['Currency']:<4} "
                  f"{r['Counterparty'][:20]:<20} {r['Desk'][:14]:<14} {r['Due'] or '-':<10} {r['Item']}")
        return 0
    return 2
