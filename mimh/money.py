"""The money desk: invoice drafts, the getback float with cost splits, and the year-end 1099 list.

  mimh money issuer KEY --name "Harbor Management LLC" --prefix HBM [--address ... --email ...]
  mimh -a SLUG money profile --commission 15 --issuer KEY [--artist-issuer KEY] [--getback-issuer KEY]
  mimh -a SLUG money cap PAYER AMOUNT|all --currency USD --evidence "..."
  mimh money split VENDOR AMOUNT --currency USD --share a=50 --share b=50 --payer a=LABEL --payer b=LABEL --evidence ...
  mimh [-a SLUG] money float
  mimh -a SLUG money invoice commission | getback PAYER | tour FILE.csv | lines --line "what=amount"
  mimh money queue NUMBER --email ADDRESS --source "where you read it"
  mimh money show NUMBER · invoices · paid NUMBER --reference R --date D --evidence E · void NUMBER --reason R
  mimh money payee NAME --w9 yes|no|unknown [--method zelle]
  mimh money 1099 YEAR [--threshold 600]

The older commands stay: money list, money add ENTRY WHO AMOUNT [--stage fronted], money stage ID STAGE.

Files, manager-only, next to the acts and outside every act's work folder (agents never see them):
  acts/_money/state.json            issuers, profiles, caps, payees and every invoice. No bank details
  acts/_money/remittance/KEY.txt    your payment details for one issuer. Read when an invoice is printed
                                    or sent. Never copied into the journal, a log, a queue or an agent view
  acts/_money/invoices/NUMBER.*     the printable invoice (.html) and its plain-text twin (.txt)
  acts/_money/1099-YEAR.csv / .txt  the year-end list for your CPA

It never pays, never moves money and never marks an invoice paid without a payment reference.
An invoice goes out only through approvals and `send` after your yes. Otherwise a person sends it.
"""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import sqlite3
import time
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from .act import AI_ON_INVOICE, AI_WORDING, Act, acts_dir
from .records import SCALES, amount as parse_amount, cash, clean, rounded

FOLDER = "_money"
REMIT = "[remittance from your file]"
ZERO = Decimal(0)
KEY_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,30}")
PREFIX_RE = re.compile(r"[A-Z]{2,6}")
EMAIL_RE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[a-z]{2,}", re.I)
SUFFIXES = "BCDEFGHJKLMNPQRSTUVWXYZ"          # a second invoice the same day: PREFIX-YYYY-MMDD-B
KINDS = ("commission", "getback", "tour", "lines")
# A tax ID: 123-45-6789 (SSN/ITIN), 12-3456789 (EIN), nine digits in a row, or a number after "EIN" or "SSN".
TIN = re.compile(r"(?<![\w-])(?:\d{3}-\d{2}-\d{4}|\d{2}-\d{7}|\d{9})(?![\w-])"
                 r"|\b(?:ssn|itin|ein|tin|tax ?id|taxpayer id(?:entification)?(?: number)?)\b\s*(?:#|no\.?|number)?"
                 r"\s*[:#-]?\s*\d[\d -]{6,12}\d", re.I)
CARD = re.compile(r"(?<![\w.,])\d(?:[ -]?\d){12,18}(?![\w,]|\.\d)")
# How a payment went. A bank payment is the payer's to report; a card or payment app is reported by that company.
BANK_WAYS = re.compile(r"\bzelle(?:'?d)?\b|\bach\b|\bwire[sd]?\b|\bbank transfer\b|\bdirect deposit\b|\be-?transfer\b"
                       r"|\binterac\b|\bcheque\b|\b(?:by|via|with|paper|mailed (?:a|the))\s+check\b"
                       r"|\bcheck\s?(?:#|no\.?\s?)\s?\d|\bcash\b(?!\s?app|\s?flow)", re.I)
APP_WAYS = re.compile(r"\b(?:credit |debit )?card\b|\bvisa\b|\bmastercard\b|\bamex\b|\bpaypal\b|\bvenmo(?:'?d|ed)?\b"
                      r"|\bcash\s?app(?:'?d|ed)?\b|\bstripe\b|\bapple pay\b", re.I)
METHODS = {"zelle": "bank", "ach": "bank", "wire": "bank", "check": "bank", "cash": "bank",
           "card": "app", "paypal": "app", "venmo": "app", "cashapp": "app"}
TOUR_HEADERS = {
    "date": "date", "show date": "date", "show": "show", "venue": "show", "city": "show", "event": "show",
    "fee": "fee", "guarantee": "fee", "gross": "fee", "deposit": "deposit", "deposit received": "deposit",
    "received": "deposit", "withholding": "withholding", "withheld": "withholding", "promoter withholding": "withholding",
    "commission": "commission", "agency commission": "commission", "tax": "tax", "commission tax": "tax",
    "tax on commission": "tax", "hst": "tax", "gst": "tax", "vat": "tax", "deducted": "deducted",
    "commission deducted": "deducted", "already deducted": "deducted", "currency": "currency", "notes": "notes"}
NOT_ADVICE = "A list for your CPA, not tax advice."


# ---------------- guards ----------------

def _guard(text, label, limit=300) -> str:
    """Words that go on an invoice or into the desk. Tax IDs and bank or card numbers never do."""
    from .accounting import _cut
    s = clean(text, label, limit)
    if TIN.search(s):
        raise ValueError(f"{label}: that looks like a tax ID. Tax IDs are never stored here. Keep the W-9 with "
                         "your own records")
    cut, bank = _cut(s)
    if bank or "[removed]" in cut or CARD.search(s):
        raise ValueError(f"{label}: account, card and routing numbers go only in your remittance file")
    if _ai(s):
        raise ValueError(f"{label}: an invoice goes out in your name. Take out the AI wording")
    return s


def _ai(text) -> bool:
    """AI wording, an AI vendor or model, or any mention of AI: never on what a client reads."""
    return bool(AI_WORDING.search(text) or AI_ON_INVOICE.search(text))


def _cut_out(text) -> str:
    """Text read from the ledger or a journal, for an output file: tax IDs and account numbers cut."""
    from .accounting import scrub
    return scrub(TIN.sub("[tax ID removed]", str(text or "")))


def _sha(data) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else str(data).encode("utf-8")).hexdigest()


def _fmt(n, cur) -> str:
    return f"{Decimal(n):,.{SCALES.get(cur, 2)}f}"


def _key(name: str) -> str:
    return " ".join(str(name).split()).casefold()


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _currency(cur: str) -> str:
    c = (cur or "").strip().upper()
    if c not in SCALES:
        raise ValueError("Use a three-letter currency code like USD")
    return c


def _day(text, label="Date") -> date:
    try:
        d = date.fromisoformat(str(text).strip())
    except ValueError:
        raise ValueError(f"{label}: use YYYY-MM-DD") from None
    return d


# ---------------- files ----------------

def folder(base: Path | None = None) -> Path:
    root = base or acts_dir()
    f = root / FOLDER
    if f.is_symlink() or root.is_symlink():
        raise ValueError("A linked money folder is not allowed")
    return f


def _blank() -> dict:
    return {"issuers": {}, "acts": {}, "payees": {}, "invoices": {}}


def _read(base: Path | None = None) -> dict:
    """Writes replace the file whole, so a read needs no lock."""
    p = folder(base) / "state.json"
    if p.is_symlink():
        raise ValueError("A linked money state file is not allowed")
    st = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    for k, v in _blank().items():
        st.setdefault(k, v)
    return st


@contextmanager
def _locked(base: Path | None = None):
    from .exports import write_private
    f = folder(base)
    f.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(f / ".lock.sqlite3", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        st = _read(base)
        before = json.dumps(st, sort_keys=True)
        yield st
        if json.dumps(st, sort_keys=True) != before:
            write_private(f / "state.json", json.dumps(st, indent=2, ensure_ascii=False) + "\n")


def remittance_path(issuer: str, base: Path | None = None) -> Path:
    return folder(base) / "remittance" / f"{issuer}.txt"


def _remittance(issuer: str, base: Path | None = None):
    """(the payment details, their fingerprint), or (None, None) when the file isn't there."""
    p = remittance_path(issuer, base)
    if p.is_symlink() or p.parent.is_symlink():
        raise ValueError("A linked remittance file is not allowed")
    if not p.is_file():
        return None, None
    raw = p.read_bytes()
    if len(raw) > 4000:
        raise ValueError(f"Keep {p.name} under 4,000 characters: who the account belongs to and how to pay it")
    return raw.decode("utf-8").strip(), _sha(raw)


HOLDER = re.compile(r"^\s*(?:account holder|account name|name on (?:the )?account|beneficiary(?: name)?|payee)\s*:\s*(.+?)\s*$",
                    re.I | re.M)


def _norm(name: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", name).casefold().split())


def holder_check(issuer: dict, key: str, base: Path | None = None) -> list[str]:
    """The payee on the invoice has to be the name on the bank account, or the payment can bounce or stall."""
    text, _ = _remittance(key, base)
    if text is None:
        return [f"no payment details yet: put them in {remittance_path(key, base)}"]
    m = HOLDER.search(text)
    if not m:
        return [f"remittance/{key}.txt names no account holder. Add a line like 'Account holder: {issuer['name']}'"]
    if _norm(m.group(1)) != _norm(issuer["name"]):
        return [f"the invoice payee, {issuer['name']}, isn't the account holder named in remittance/{key}.txt. "
                "Match them before this goes out"]
    return []


# ---------------- setup: issuers, profiles, caps, payees ----------------

def set_issuer(key, *, name, prefix, address="", email="", base: Path | None = None) -> dict:
    key = str(key or "").strip().lower()
    if not KEY_RE.fullmatch(key):
        raise ValueError("Name the issuer with a short key like florra or harbor-co")
    prefix = str(prefix or "").strip().upper()
    if not PREFIX_RE.fullmatch(prefix):
        raise ValueError("--prefix: two to six capital letters, like HBM")
    name = _guard(name, "Name", 120)
    if not name:
        raise ValueError("--name: the issuer's legal name, as it is on its bank account")
    email = str(email or "").strip()
    if email and not EMAIL_RE.fullmatch(email):
        raise ValueError("--email: one billing address")
    with _locked(base) as st:
        if any(k != key and v["prefix"] == prefix for k, v in st["issuers"].items()):
            raise ValueError(f"Another issuer already uses {prefix}. One number sequence per issuer")
        st["issuers"][key] = {"name": name, "prefix": prefix, "address": _guard(address, "Address", 200),
                              "email": email, "updated": _now()}
        return dict(st["issuers"][key])


def _issuer(st, key) -> dict:
    if key not in st["issuers"]:
        raise ValueError(f"No issuer {key!r}. Add it: mimh money issuer {key or 'KEY'} --name ... --prefix ...")
    return st["issuers"][key]


def set_profile(act, *, commission="", issuer="", artist_issuer="", getback_issuer="") -> dict:
    base = act.root.parent
    with _locked(base) as st:
        p = st["acts"].setdefault(act.slug, {})
        if commission != "":
            rate = parse_amount(commission)
            if rate > 100:
                raise ValueError("--commission is a percentage between 0 and 100")
            p["commission"] = str(rate)
        for field, key in (("issuer", issuer), ("artist_issuer", artist_issuer), ("getback_issuer", getback_issuer)):
            if key:
                _issuer(st, key)
                p[field] = key
        return dict(p)


def set_cap(act, payer, cap, currency, evidence) -> dict:
    """What a payer authorized you to bill them for fronted spend. `all` means everything fronted."""
    payer = _guard(payer, "Payer", 120)
    cur = _currency(currency or "USD")
    evidence = _guard(evidence, "Evidence")
    if len(evidence) < 5:
        raise ValueError("--evidence: where the payer said yes, like 'Label email 11/02'")
    value = "all" if str(cap).strip().lower() == "all" else str(parse_amount(cap, cur))
    with _locked(act.root.parent) as st:
        payers = st["acts"].setdefault(act.slug, {}).setdefault("payers", {})
        payers[f"{_key(payer)}|{cur}"] = {"payer": payer, "cap": value, "currency": cur, "evidence": evidence,
                                          "set": _now()}
        return dict(payers[f"{_key(payer)}|{cur}"])


def set_payee(name, *, w9=None, method="", evidence="", base: Path | None = None) -> dict:
    """W-9 on file or not, and how you usually pay them. Never a tax ID."""
    name = _guard(name, "Payee", 120)
    if not name:
        raise ValueError("Name the payee")
    method = str(method or "").strip().lower().replace(" ", "")
    if method and method not in METHODS:
        raise ValueError(f"--method: one of {', '.join(METHODS)}")
    with _locked(base) as st:
        p = st["payees"].setdefault(_key(name), {"name": name, "w9": "unknown", "method": ""})
        if w9:
            if w9 not in ("yes", "no", "unknown"):
                raise ValueError("--w9: yes, no or unknown")
            p["w9"] = w9
        if method:
            p["method"] = method
        if evidence:
            p["evidence"] = _guard(evidence, "Evidence")
        p.update(name=name, updated=_now())
        return dict(p)


# ---------------- the getback float ----------------

def _billed(st, slug, field):
    out = defaultdict(lambda: ZERO)
    for inv in st["invoices"].values():
        if inv["act"] == slug and inv["status"] != "void":
            for ln in inv["lines"]:
                if ln.get(field):
                    out[ln[field]] += Decimal(ln["amount"])
    return out


def float_rows(act, st=None) -> list[dict]:
    """Per payer and currency: what you fronted, what's billed or paid, what they authorized, what to bill now
    and what stays in the float. Only the journal's fronted entries count."""
    from .records import read
    st = st or _read(act.root.parent)
    book = read(act)
    billed = _billed(st, act.slug, "fronted")
    caps = st["acts"].get(act.slug, {}).get("payers", {})
    groups = {}
    entries = sorted((e for e in book.all("invoice") if e["stage"] == "fronted"),
                     key=lambda e: e.get("since") or "")                  # oldest first; same day, journal order
    for e in entries:
        cur, amt = e["currency"], Decimal(e["amount"])
        paid = sum((Decimal(r["amount"]) for r in book.receipts(e["id"])), ZERO)
        covered = max(paid, billed[e["id"]])
        g = groups.setdefault((_key(e["counterparty"]), cur), {
            "act": act.slug, "artist": act.act, "payer": e["counterparty"], "currency": cur, "fronted": ZERO,
            "billed": ZERO, "paid": ZERO, "covered": ZERO, "open": ZERO, "entries": []})
        g["fronted"] += amt
        g["billed"] += billed[e["id"]]
        g["paid"] += paid
        g["covered"] += min(covered, amt)
        g["open"] += max(ZERO, amt - covered)
        g["entries"].append({"id": e["id"], "entry": e["entry"], "since": e.get("since", ""), "amount": amt,
                             "billed": billed[e["id"]], "paid": paid, "open": max(ZERO, amt - covered)})
    out = []
    for (key, cur), g in sorted(groups.items()):
        cap = caps.get(f"{key}|{cur}")
        g["cap"] = cap["cap"] if cap else None
        g["evidence"] = cap["evidence"] if cap else ""
        if cap is None:
            room = ZERO
        elif cap["cap"] == "all":
            room = g["open"]
        else:
            room = max(ZERO, Decimal(cap["cap"]) - g["covered"])
        g["bill_now"] = min(g["open"], room)
        g["hold"] = g["open"] - g["bill_now"]
        left = g["bill_now"]
        for e in g["entries"]:
            e["bill_now"] = min(e["open"], left)
            left -= e["bill_now"]
        out.append(g)
    return out


def split_cost(vendor, total, currency, shares: dict, payers: dict, evidence, *, entry="",
               base: Path | None = None) -> list[dict]:
    """One vendor bill split by a stated rule into fronted lines in each act's journal. Shares round down
    and any odd cent goes to the first act listed."""
    from .records import record
    base = base or acts_dir()
    vendor = _guard(vendor, "Vendor", 120)
    cur = _currency(currency or "USD")
    whole = parse_amount(total, cur, positive=True)
    evidence = _guard(evidence, "Evidence")
    if len(evidence) < 5:
        raise ValueError("--evidence: the vendor's bill, like 'Sam invoice 14'")
    if len(shares) < 2:
        raise ValueError("A split needs two or more acts: --share slug=50 --share other=50")
    pct = {slug: parse_amount(v) for slug, v in shares.items()}
    if any(p <= 0 for p in pct.values()) or sum(pct.values()) != 100:
        raise ValueError("The shares must be above zero and add up to 100")
    acts = {slug: Act.load(slug, base) for slug in shares}
    missing = [s for s in shares if not payers.get(s)]
    if missing:
        raise ValueError(f"Say who pays each share back: --payer {missing[0]}=NAME")
    unit = Decimal(1).scaleb(-SCALES[cur])
    parts = {slug: (whole * p / 100).quantize(unit, rounding=ROUND_DOWN) for slug, p in pct.items()}
    parts[next(iter(parts))] += whole - sum(parts.values())                 # the odd cent goes to the first act
    rule = ", ".join(f"{acts[s].act} {pct[s].normalize():f}%" for s in shares)
    what = _guard(entry, "Entry", 120) or f"{vendor} (shared)"
    changes = {}
    for slug, act in acts.items():
        payer = _guard(payers[slug], "Payer", 120)
        rid = "fs-" + _sha(f"{vendor}|{whole}|{cur}|{evidence}|{slug}")[:12]
        changes[slug] = [{"kind": "invoice", "id": rid, "set": {
            "entry": f"{what} · {pct[slug].normalize():f}% of {cash(whole, cur)}", "counterparty": payer,
            "amount": str(parts[slug]), "currency": cur, "owner": act.decider, "stage": "fronted",
            "notes": f"Shared cost from {vendor}: {cash(whole, cur)} split {rule}.", "evidence": evidence}}]
    for slug, act in acts.items():                                 # every act checks out before any is written
        record(act, changes[slug], by="money desk split", preview=True)
    out = []
    for slug, act in acts.items():
        res = record(act, changes[slug], by="money desk split")
        out.append({"act": slug, **res["results"][0]["record"]})
    return out


# ---------------- invoice lines ----------------

def commission_lines(act, st, through: date, currency="") -> tuple[list[dict], list[str]]:
    """Commission on what came in through a day, less excluded amounts first, the way the journal's own
    estimate works. A line already billed is never billed twice; a reversed receipt comes back as a credit."""
    from .records import read
    book = read(act)
    default = st["acts"].get(act.slug, {}).get("commission", "")
    billed = _billed(st, act.slug, "entry")
    lines, checks = [], []
    for e in sorted(book.all("invoice"), key=lambda e: e.get("since") or ""):
        if e["stage"] in ("fronted", "collected") or e.get("legacy"):
            continue                                               # reimbursements are never commissionable
        cur = e["currency"]
        if currency and cur != currency:
            continue
        got = [r for r in book.receipts(e["id"]) if r["date"] <= through.isoformat()]
        paid = sum((Decimal(r["amount"]) for r in got), ZERO)
        rate = e["rate"] or default
        if not rate:
            if paid:
                checks.append(f"no agreed rate for {e['entry']}: set one on the entry or --commission in money profile")
            continue
        excluded = Decimal(e["excluded"] or "0")
        to_date = rounded(max(ZERO, paid - excluded) * Decimal(rate) / 100, cur)
        line = to_date - billed[e["id"]]
        if not line:
            continue
        text = f"{e['entry']} · {e['counterparty']}" + (f" · {e['reference']}" if e["reference"] else "")
        text += f" · received {_fmt(paid, cur)} through {through.isoformat()}"
        if excluded:
            text += f", less {_fmt(excluded, cur)} excluded"
        text += f" · {Decimal(rate).normalize():f}%"
        if billed[e["id"]]:
            text += f" · billed before {_fmt(billed[e['id']], cur)}"
        if line < 0:
            text += " · credit: a receipt was reversed"
        lines.append({"text": _cut_out(text), "amount": str(line), "entry": e["id"], "currency": cur})
    return lines, checks


def _money(cell, cur, label):
    raw = str(cell or "").strip().replace("$", "").replace("£", "").replace("€", "")
    if raw.upper().endswith(cur):
        raw = raw[:-3].strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", raw):
        raise ValueError(f"{label}: write amounts like 1234.56 or 1,234.56")
    return parse_amount(raw.replace(",", ""), cur)


def tour_lines(path, currency, *, agency_rate="", tax_rate="") -> tuple[list[dict], list[str], int]:
    """Show by show from a tour statement: deposits the agency received, what promoters withheld, the
    agency's commission and the tax on it. A deposit already net of commission is never cut twice."""
    p = Path(path).expanduser()
    if not p.is_file() or p.is_symlink() or p.stat().st_size > 1_000_000:
        raise ValueError("Give the tour statement as a CSV file under 1 MB")
    rows = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
    if len(rows) < 2:
        raise ValueError("The statement needs a header row and at least one show")
    heads = [TOUR_HEADERS.get(" ".join(re.sub(r"[^a-z0-9]+", " ", h.lower()).split()), "") for h in rows[0]]
    for need in ("date", "show", "deposit"):
        if need not in heads:
            raise ValueError(f"The statement needs a {need} column")
    rate = parse_amount(agency_rate) if agency_rate else None
    tax = parse_amount(tax_rate) if tax_rate else None
    lines, checks, deducted_n = [], [], 0
    for n, raw in enumerate(rows[1:201], 2):
        if not any(c.strip() for c in raw):
            continue
        r = {h: (raw[i] if i < len(raw) else "") for i, h in enumerate(heads) if h}
        label = f"Row {n}"
        if r.get("currency", "").strip() and r["currency"].strip().upper() != currency:
            raise ValueError(f"{label}: {r['currency'].strip()} on a {currency} invoice. One currency per invoice")
        day = _day(r["date"], f"{label} date").isoformat()
        show = _guard(r["show"], f"{label} show", 120)
        fee = _money(r.get("fee"), currency, label)
        deposit = _money(r.get("deposit"), currency, label)
        if deposit is None:
            raise ValueError(f"{label}: no deposit received. Put 0 if the agency holds nothing for this show")
        held = _money(r.get("withholding"), currency, label) or ZERO
        comm = _money(r.get("commission"), currency, label)
        done = str(r.get("deducted", "")).strip().lower() in ("yes", "y", "true", "1", "x")
        if comm is None and rate is not None and fee is not None:
            comm = rounded(fee * rate / 100, currency)
        ctax = _money(r.get("tax"), currency, label)
        if ctax is None and tax is not None and comm is not None:
            ctax = rounded(comm * tax / 100, currency)
        if comm is None and not done:
            checks.append(f"{show}: no commission on the statement. Add it or --agency-rate")
        comm, ctax = comm or ZERO, ctax or ZERO
        due = deposit if done else deposit - comm - ctax
        deducted_n += done
        if due < 0:
            checks.append(f"{show}: commission and tax are more than the deposit")
        note = _guard(r.get("notes", ""), f"{label} notes", 200)
        lines.append({"text": f"{day} · {show}", "amount": str(due), "currency": currency, "show": {
            "date": day, "show": show, "fee": "" if fee is None else str(fee), "withheld": str(held),
            "deposit": str(deposit), "commission": str(comm), "tax": str(ctax), "deducted": done, "note": note}})
    if not lines:
        raise ValueError("No shows on the statement")
    return lines, checks, deducted_n


def free_lines(specs, currency) -> list[dict]:
    out = []
    for spec in specs:
        what, sep, amt = str(spec).rpartition("=")
        if not sep or not what.strip():
            raise ValueError('Write each line as --line "what=amount", like --line "Fan pages, November=1200"')
        out.append({"text": _guard(what, "Line", 200), "amount": str(parse_amount(amt.strip(), currency, positive=True)),
                    "currency": currency})
    if not out:
        raise ValueError('Add at least one --line "what=amount"')
    return out


# ---------------- drafting an invoice ----------------

def _number(st, prefix, day: date) -> str:
    """PREFIX-YYYY-MMDD, then -B, -C for more on the same day. Void numbers are never reused."""
    first = f"{prefix}-{day:%Y}-{day:%m%d}"
    for n in [first] + [f"{first}-{s}" for s in SUFFIXES]:
        if n not in st["invoices"]:
            return n
    raise ValueError(f"Too many {prefix} invoices dated {day}")


HEADINGS = {"commission": "Management commission", "getback": "Reimbursement of costs fronted",
            "tour": "Tour deposits held, show by show", "lines": "Services and costs"}


def render_text(inv) -> str:
    """The plain-text invoice. Payment details stay a marker until it's printed or sent."""
    cur, iss = inv["currency"], inv["issuer"]
    credit = inv.get("credit")
    out = [f"{'CREDIT NOTE' if credit else 'INVOICE'} {inv['number']}", "", f"From: {iss['name']}"]
    out += [f"      {x}" for x in (iss.get("address"), iss.get("email")) if x]
    if credit:
        out += [f"Credit to: {inv['bill_to']}", f"Date: {inv['date']}", f"Currency: {cur}", "",
                "Nothing to pay. This credit comes off what you owe us next.", "", HEADINGS[inv["kind"]]]
    else:
        out += [f"Bill to: {inv['bill_to']}", f"Invoice date: {inv['date']}", f"Due: {inv['due']}",
                f"Currency: {cur}", "", HEADINGS[inv["kind"]]]
    for i, ln in enumerate(inv["lines"], 1):
        out.append(f"{i}. {ln['text']}")
        s = ln.get("show")
        if s:
            out.append("   " + " · ".join(x for x in (
                f"fee {_fmt(s['fee'], cur)}" if s["fee"] else "", f"withheld {_fmt(s['withheld'], cur)}",
                f"deposit received {_fmt(s['deposit'], cur)}",
                "commission already deducted" if s["deducted"] else
                f"commission {_fmt(s['commission'], cur)} · tax on commission {_fmt(s['tax'], cur)}") if x))
            if s.get("note"):
                out.append(f"   {s['note']}")
        out.append(f"   {cur} {_fmt(ln['amount'], cur)}")
    if credit:
        out += ["", f"Total credit: {cur} {_fmt(-Decimal(inv['total']), cur)}"]
    else:
        out += ["", f"Total due: {cur} {_fmt(inv['total'], cur)}"]
    if inv["notes"]:
        out += ["", "Notes"] + [f"- {x}" for x in inv["notes"]]
    if not credit:                          # a credit note asks for no payment, so it carries no bank details
        out += ["", "Payment details", REMIT]
    return "\n".join(out) + "\n"


def create(act, kind, *, lines, bill_to, currency, issuer="", notes=(), day=None, due="", checks=()) -> dict:
    from .records import local_day
    base = act.root.parent
    if kind not in KINDS:
        raise ValueError(f"Invoice kinds: {', '.join(KINDS)}")
    cur = _currency(currency)
    if any(ln["currency"] != cur for ln in lines):
        raise ValueError("One currency per invoice")
    total = sum((Decimal(ln["amount"]) for ln in lines), ZERO)
    if not lines:
        raise ValueError("Nothing new to bill" + "".join(f"\ncheck: {x}" for x in checks))
    if total == 0:
        raise ValueError(f"Nothing to bill: the lines come to {cash(total, cur)}")
    bill_to = _guard(bill_to, "Bill to", 120)
    if not bill_to:
        raise ValueError("--to: who the invoice is to")
    day = day or local_day(act)
    due_day = _day(due, "--due") if due else day + timedelta(days=30)
    if due_day < day:
        raise ValueError("--due is before the invoice date")
    notes = [_guard(x, "Note", 200) for x in notes if str(x).strip()]
    with _locked(base) as st:
        prof = st["acts"].get(act.slug, {})
        key = issuer or prof.get({"tour": "artist_issuer", "getback": "getback_issuer"}.get(kind, "issuer")) \
            or prof.get("issuer", "")
        if not key:
            raise ValueError("Who issues it? --issuer KEY, or set it once: mimh -a "
                             f"{act.slug} money profile --issuer KEY")
        iss = _issuer(st, key)
        number = _number(st, iss["prefix"], day)
        inv = {"number": number, "act": act.slug, "artist": act.act, "kind": kind, "issuer_key": key,
               "issuer": {k: iss[k] for k in ("name", "address", "email")}, "bill_to": bill_to,
               "date": day.isoformat(), "due": due_day.isoformat(), "currency": cur, "lines": lines,
               "total": str(total), "notes": notes, "checks": list(checks), "status": "draft", "created": _now()}
        if total < 0:                       # a reversal brought the net below zero: a credit note, not a bill
            inv["credit"] = True
        inv["text"] = render_text(inv)
        if _ai(inv["text"]):
            raise ValueError("An invoice goes out in your name. Take out the AI wording")
        inv["text_sha"] = _sha(inv["text"])
        st["invoices"][number] = inv
    render_files(number, base)
    return dict(inv)


def _invoice(st, number) -> dict:
    inv = st["invoices"].get(str(number or "").strip().upper())
    if not inv:
        raise KeyError(f"No invoice {number!r} on the money desk")
    return inv


# ---------------- printing ----------------

CSS = """body{font:15px/1.45 Georgia,'Times New Roman',serif;color:#1d1d1b;margin:0;background:#fff}
main{max-width:760px;margin:40px auto;padding:0 28px}h1{font-size:30px;margin:0;letter-spacing:.04em}
.num{font:600 15px/1.4 ui-monospace,Menlo,monospace;margin:4px 0 24px}h2{font-size:12px;text-transform:uppercase;
letter-spacing:.12em;color:#6a6a66;margin:0 0 4px}.parties{display:flex;gap:28px;flex-wrap:wrap;margin-bottom:22px}
.parties div{flex:1 1 180px}table{width:100%;border-collapse:collapse;margin:8px 0 14px}th,td{text-align:left;
padding:7px 6px;border-bottom:1px solid #d9d7d0;vertical-align:top}th{font-size:12px;color:#6a6a66}
td.n,th.n{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}.total{font-size:18px;text-align:right}
pre{font:14px/1.5 ui-monospace,Menlo,monospace;white-space:pre-wrap;background:#f6f5f1;padding:12px;margin:0}
@media print{main{margin:0 auto}}"""


def render_html(inv, remittance: str | None) -> str:
    E = html.escape
    cur, iss = inv["currency"], inv["issuer"]
    show = inv["kind"] == "tour"
    if show:
        head = ("<tr><th>Date</th><th>Show</th><th class=n>Fee</th><th class=n>Withheld</th>"
                "<th class=n>Deposit received</th><th class=n>Commission</th><th class=n>Tax on commission</th>"
                "<th class=n>Due</th></tr>")
        body = "".join(
            f"<tr><td>{E(s['date'])}</td><td>{E(s['show'])}{'<br><small>' + E(s['note']) + '</small>' if s['note'] else ''}"
            f"</td><td class=n>{E(_fmt(s['fee'], cur)) if s['fee'] else '–'}</td><td class=n>{E(_fmt(s['withheld'], cur))}</td>"
            f"<td class=n>{E(_fmt(s['deposit'], cur))}</td>"
            + ("<td class=n colspan=2>already deducted</td>" if s["deducted"] else
               f"<td class=n>{E(_fmt(s['commission'], cur))}</td><td class=n>{E(_fmt(s['tax'], cur))}</td>")
            + f"<td class=n>{E(_fmt(ln['amount'], cur))}</td></tr>"
            for ln in inv["lines"] for s in (ln["show"],))
    else:
        head = f"<tr><th>#</th><th>{E(HEADINGS[inv['kind']])}</th><th class=n>{E(cur)}</th></tr>"
        body = "".join(f"<tr><td>{i}</td><td>{E(ln['text'])}</td><td class=n>{E(_fmt(ln['amount'], cur))}</td></tr>"
                       for i, ln in enumerate(inv["lines"], 1))
    frm = "<br>".join(E(x) for x in (iss["name"], iss.get("address"), iss.get("email")) if x)
    credit = inv.get("credit")
    notes = ("<section><h2>Notes</h2><ul>" + "".join(f"<li>{E(x)}</li>" for x in inv["notes"]) + "</ul></section>"
             if inv["notes"] else "")
    pay = (f"<pre>{E(remittance)}</pre>" if remittance else
           f"<p>Add your payment details to remittance/{E(inv['issuer_key'])}.txt before this goes out.</p>")
    title, who, when = ("Credit note", "Credit to", f"Date {E(inv['date'])}") if credit else (
        "Invoice", "Bill to", f"Invoice date {E(inv['date'])}<br>Due {E(inv['due'])}")
    total = (f"Total credit <strong>{E(cur)} {E(_fmt(-Decimal(inv['total']), cur))}</strong>" if credit else
             f"Total due <strong>{E(cur)} {E(_fmt(inv['total'], cur))}</strong>")
    pay = ("<section><p>Nothing to pay. This credit comes off what you owe us next.</p></section>" if credit else
           f"<section><h2>Payment details</h2>{pay}</section>")
    void = "<p><strong>VOID</strong></p>" if inv["status"] == "void" else ""
    return (f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8><meta name=viewport "
            f"content='width=device-width,initial-scale=1'><title>{title} {E(inv['number'])}</title><style>{CSS}</style>"
            f"</head><body><main><h1>{title}</h1><p class=num>{E(inv['number'])}</p>{void}<section class=parties>"
            f"<div><h2>From</h2><p>{frm}</p></div><div><h2>{who}</h2><p>{E(inv['bill_to'])}</p></div>"
            f"<div><h2>Details</h2><p>{when}<br>Currency {E(cur)}</p></div>"
            f"</section><table><thead>{head}</thead><tbody>{body}</tbody></table>"
            f"<p class=total>{total}</p>{notes}{pay}</main></body></html>\n")


def render_files(number, base: Path | None = None) -> dict:
    """Print the invoice with your payment details, read from your file now. Both files stay in _money."""
    from .exports import write_private
    inv = _invoice(_read(base), number)
    remit, _ = _remittance(inv["issuer_key"], base)
    out = folder(base) / "invoices"
    if out.is_symlink():
        raise ValueError("A linked invoices folder is not allowed")
    text = inv["text"].replace(REMIT, remit or f"(add your payment details to remittance/{inv['issuer_key']}.txt)")
    if inv["status"] == "void":
        text = "VOID\n\n" + text
    return {"html": write_private(out / f"{inv['number']}.html", render_html(inv, remit)),
            "txt": write_private(out / f"{inv['number']}.txt", text)}


# ---------------- approvals and send ----------------

def check_invoice_draft(act, row) -> list[str]:
    """The approvals queue asks this when an invoice is queued, approved and handed off."""
    base = act.root.parent
    inv = _read(base)["invoices"].get(row.get("number") or "")
    if not inv or inv["act"] != act.slug:
        raise ValueError("No such invoice for this act on the money desk")
    if inv["status"] in ("void", "paid"):
        raise ValueError(f"Invoice {inv['number']} is {inv['status']}")
    if row.get("body") != inv["text"] or _sha(row.get("body", "")) != inv["text_sha"]:
        raise ValueError("The invoice changed after it was queued. Queue it again")
    if row["body"].count(REMIT) != (0 if inv.get("credit") else 1):
        raise ValueError("Payment details belong in your remittance file, never in the invoice text")
    if not EMAIL_RE.fullmatch(row.get("to", "")):
        raise ValueError("Use one address from a verified page or thread")
    if not str(row.get("source", "")).strip():
        raise ValueError("Give the source of the address")
    if act.no_contact(row["to"]):
        raise ValueError("Address on the do-not-contact list")
    if re.search(r"[\r\n\x00]", row.get("subject", "")) or not row.get("subject", "").strip():
        raise ValueError("Provide a single-line subject")
    if _ai(row["subject"] + "\n" + row["body"]):
        raise ValueError("Blocked by the house rules (AI wording). Review the proposed text.")
    if (row.get("id") and inv.get("approval") == row["id"] and not inv.get("credit")
            and _remittance(inv["issuer_key"], base)[1] != inv.get("remit_sha")):
        raise ValueError(f"The payment details for {inv['issuer']['name']} changed after {inv['number']} was queued. "
                         f"Queue it again for a fresh yes: mimh money queue {inv['number']} --email ... --source ...")
    return []


def _send_status(act, code):
    from . import send
    return (send.state(act).get(code) or {}).get("status")


def queue(number, *, to, source, base: Path | None = None) -> dict:
    """Put one invoice in the act's approvals queue. Only your yes there, then `send`, lets it go out."""
    from .store import LocalStore
    base = base or acts_dir()
    inv = _invoice(_read(base), number)
    act = Act.load(inv["act"], base)
    if inv["status"] in ("void", "paid"):
        raise ValueError(f"Invoice {inv['number']} is {inv['status']}")
    _, sha = (None, "") if inv.get("credit") else _remittance(inv["issuer_key"], base)
    if sha is None:
        raise ValueError(f"Add your payment details first: {remittance_path(inv['issuer_key'], base)}")
    to, source = str(to or "").strip(), _guard(source, "Source", 200)
    if inv.get("approval") and _send_status(act, inv["approval"]) in ("sent", "sending"):
        raise ValueError(f"{inv['number']} already went out (or may have). Check `mimh -a {act.slug} send status`")
    store = LocalStore(act.home, act)
    payload = dict(to=to, subject=f"{'Credit note' if inv.get('credit') else 'Invoice'} {inv['number']} from "
                                  f"{inv['issuer']['name']}", body=inv["text"],
                   number=inv["number"], source=source)
    with store._review_lock() as rows:
        for r in rows:
            if (r["kind"] == "invoice" and r.get("number") == inv["number"] and r["status"] in ("pending", "approved")
                    and (r.get("to") != to or inv.get("remit_sha") != sha)):
                r.update(status="superseded", superseded_at=_now())     # new address or payment details: a new yes
        row, added = store._draft(rows, "invoice", f"money-{inv['number']}", None, payload)
    if row["status"] in ("rejected", "changes"):
        raise ValueError(f"You answered {row['status']} on {row['id']}. Void {inv['number']} and draft a new one")
    with _locked(base) as st:
        st["invoices"][inv["number"]].update(approval=row["id"], remit_sha=sha, email=to, queued=_now())
    return {"code": row["id"], "added": added, "status": row["status"], "act": act.slug,
            "checks": [] if inv.get("credit") else holder_check(inv["issuer"], inv["issuer_key"], base)}


def remit_body(act, payload) -> str:
    """At send time: the approved copy, with the payment details from your file put in where the marker is.
    Refused if the invoice or the payment details changed after it was queued for your yes."""
    base = act.root.parent
    inv = _read(base)["invoices"].get(payload.get("number") or "")
    if not inv or inv["act"] != act.slug or inv["status"] in ("void", "paid"):
        raise ValueError("That invoice is no longer open on the money desk")
    if payload.get("body") != inv["text"]:
        raise ValueError("The invoice changed after your yes. Queue it again")
    if inv.get("credit"):
        render_files(inv["number"], base)
        return payload["body"]
    text, sha = _remittance(inv["issuer_key"], base)
    if sha is None or sha != inv.get("remit_sha"):
        raise ValueError(f"The payment details for {inv['issuer']['name']} changed after {inv['number']} was queued. "
                         f"Check remittance/{inv['issuer_key']}.txt, then `mimh money queue {inv['number']} --email ... "
                         "--source ...` for a fresh yes")
    render_files(inv["number"], base)
    return payload["body"].replace(REMIT, text)


def status(inv, base: Path | None = None) -> str:
    """draft, waiting on you, approved, handed off, sent, paid or void."""
    if inv["status"] in ("void", "paid"):
        return inv["status"]
    code = inv.get("approval")
    if not code:
        return "draft"
    try:
        from .store import LocalStore
        act = Act.load(inv["act"], base)
        row = next((r for r in LocalStore(act.home, act).approvals(None) if r["id"] == code), None)
        sent = _send_status(act, code)
    except (OSError, ValueError, KeyError):
        return "queued"
    if sent in ("sent", "handoff", "sending"):
        return {"handoff": "handed off", "sending": "unclear: check"}.get(sent, sent)
    if not row:
        return "queued"
    return {"pending": "waiting on you", "approved": "approved"}.get(row["status"], row["status"])


# ---------------- paid and void ----------------

def mark_paid(number, *, reference, day, evidence, by="local operator", base: Path | None = None) -> dict:
    """Only with proof: a payment reference and the day it arrived. A reimbursement also closes the fronted
    entries in the act's journal, with receipts."""
    from .records import local_day, record
    base = base or acts_dir()
    inv = _invoice(_read(base), number)
    act = Act.load(inv["act"], base)
    reference = _guard(reference, "--reference", 120)
    evidence = _guard(evidence, "--evidence")
    if len(reference) < 4 or len(evidence) < 5:
        raise ValueError("Paid needs proof: --reference from the statement or receipt and --evidence")
    when = _day(day, "--date")
    if when > local_day(act):
        raise ValueError("--date can't be in the future")
    if inv["status"] in ("void", "paid"):
        raise ValueError(f"{inv['number']} is already {inv['status']}")
    receipts = [{"kind": "receipt", "set": {"invoice": ln["fronted"], "amount": ln["amount"], "date": when.isoformat(),
                                            "reference": f"{reference} · {inv['number']}", "evidence": evidence}}
                for ln in inv["lines"] if ln.get("fronted")]
    if receipts:
        record(act, receipts, by=by)
    with _locked(base) as st:
        st["invoices"][inv["number"]].update(status="paid", paid={"date": when.isoformat(), "reference": reference,
                                                                  "evidence": evidence, "by": by, "at": _now()})
        return dict(st["invoices"][inv["number"]])


def void(number, *, reason, base: Path | None = None) -> dict:
    base = base or acts_dir()
    reason = _guard(reason, "--reason", 200)
    if len(reason) < 5:
        raise ValueError("--reason: why it's void")
    with _locked(base) as st:
        inv = _invoice(st, number)
        if inv["status"] == "paid":
            raise ValueError("A paid invoice stays paid. Issue a credit by hand")
        inv.update(status="void", void={"reason": reason, "at": _now()})
    render_files(inv["number"], base)
    return dict(inv)


# ---------------- the year-end 1099 list ----------------

def _method(text) -> str:
    bank, app = BANK_WAYS.search(text or ""), APP_WAYS.search(text or "")
    return "both" if bank and app else "bank" if bank else "app" if app else ""


def default_threshold(year: int) -> Decimal:
    """USD 600 for payments through 2025 and USD 2,000 for 2026, after the 2025 federal tax law. It is indexed for
    inflation after 2026, and this desk doesn't know those figures: later years use USD 2,000 and the summary says
    to check the year's indexed threshold."""
    return Decimal(600) if year <= 2025 else Decimal(2000)


def _threshold(value) -> Decimal:
    raw = str(value).strip().replace(",", "").removeprefix("$").removeprefix("USD").strip()
    try:
        return parse_amount(raw, "USD", positive=True)
    except ValueError:
        raise ValueError(f"--threshold: a positive amount in USD, like 600 or 2000, not {str(value)[:20]!r}") from None


def _checkout() -> Path | None:
    """The harness's own source folder, when it runs from one. Nothing private is written inside it."""
    root = Path(__file__).resolve().parents[1]
    return root if (root / "pyproject.toml").is_file() and (root / "mimh").is_dir() else None


def year_end(year: int, *, threshold=None, base: Path | None = None) -> dict:
    """Every payee you paid in a year, from the @accounting ledger and every act's paid expenses."""
    from .accounting import _cell, _uncell, ledger
    from .records import read
    base = base or acts_dir()
    y = str(int(year))
    limit = _threshold(threshold) if threshold not in (None, "") else default_threshold(int(year))
    st = _read(base)
    pays, unread = [], 0
    for r in ledger(base):
        if r.get("Direction") != "out" or r.get("Status", "").strip().lower() not in ("sent", "paid"):
            continue
        if not r.get("Last checked", "").startswith(y):
            continue
        if r.get("Currency", "") not in SCALES or not r.get("Amount"):
            unread += 1                                                     # "amount?" lines: listed, never guessed
            continue
        pays.append({"payee": _cut_out(_uncell(r.get("Counterparty", ""))).strip(), "amount": Decimal(r["Amount"] or 0),
                     "currency": r["Currency"], "day": r["Last checked"], "method": _method(_uncell(r.get("Item", ""))),
                     "desk": _uncell(r.get("Desk", "")), "source": "ledger"})
    for act in Act.all(base):
        for x in read(act).all("expense"):
            if x["stage"] != "paid" or not x["paid"].startswith(y):
                continue
            pays.append({"payee": _cut_out(x["partner"]).strip(), "amount": Decimal(x["amount"]), "currency": x["currency"],
                         "day": x["paid"], "method": _method(" ".join((x["name"], x["reference"], x.get("notes", "")))),
                         "desk": act.act, "source": "journal"})
    groups = {}
    for p in pays:
        name = p["payee"] or "(no payee named)"
        known = st["payees"].get(_key(name), {})
        way = p["method"] or METHODS.get(known.get("method", ""), "")
        g = groups.setdefault((_key(name), p["currency"]), {
            "payee": known.get("name") or name, "currency": p["currency"], "payments": 0, "total": ZERO,
            "bank": ZERO, "app": ZERO, "unknown": ZERO, "w9": known.get("w9", "unknown"), "first": p["day"],
            "last": p["day"], "desks": set(), "sources": set(), "checks": [], "seen": defaultdict(set)})
        g["payments"] += 1
        g["total"] += p["amount"]
        g["bank" if way == "bank" else "app" if way == "app" else "unknown"] += p["amount"]
        if way == "both":
            g["checks"].append(f"{p['day']}: words name a bank payment and a card or app")
        g["first"], g["last"] = min(g["first"], p["day"]), max(g["last"], p["day"])
        g["desks"].add(p["desk"])
        g["sources"].add(p["source"])
        g["seen"][str(p["amount"])].add(p["source"])
        if not p["payee"]:
            g["checks"].append("no payee named on the line")
    rows = []
    for g in sorted(groups.values(), key=lambda g: (-g["total"], g["payee"].casefold())):
        cur = g["currency"]
        for amt, srcs in g["seen"].items():
            if len(srcs) > 1:
                g["checks"].append(f"possible repeat: {cash(amt, cur)} is in the ledger and a journal")
        over = {}
        for lim in sorted({Decimal(600), limit}):
            if cur != "USD":
                over[lim] = "check: not USD"
            elif g["bank"] >= lim:
                over[lim] = "yes"
            elif g["bank"] + g["unknown"] >= lim:
                over[lim] = "check: method unknown"
            else:
                over[lim] = "no"
        if g["w9"] != "yes" and "yes" in over.values():
            g["checks"].append("get a W-9 before filing")
        rows.append({"Payee": g["payee"], "Currency": cur, "Payments": g["payments"], "Total": _fmt(g["total"], cur),
                     "Zelle/ACH/wire/check/cash": _fmt(g["bank"], cur), "Card/PayPal/Venmo/Cash App": _fmt(g["app"], cur),
                     "Method unknown": _fmt(g["unknown"], cur),
                     **{f"Over USD {_fmt(lim, 'USD').split('.')[0]}": v for lim, v in over.items()},
                     "W-9 on file": g["w9"], "First paid": g["first"], "Last paid": g["last"],
                     "Desks": ", ".join(sorted(d for d in g["desks"] if d)), "Sources": ", ".join(sorted(g["sources"])),
                     "Check": "; ".join(dict.fromkeys(g["checks"]))})
    cols = ["Payee", "Currency", "Payments", "Total", "Zelle/ACH/wire/check/cash", "Card/PayPal/Venmo/Cash App",
            "Method unknown"] + [f"Over USD {_fmt(lim, 'USD').split('.')[0]}" for lim in sorted({Decimal(600), limit})] \
        + ["W-9 on file", "First paid", "Last paid", "Desks", "Sources", "Check"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n")
    w.writeheader()
    w.writerows({k: _cell(_cut_out(r.get(k, "")) if isinstance(r.get(k), str) else r.get(k, "")) for k in cols}
                for r in rows)
    flag = f"Over USD {_fmt(limit, 'USD').split('.')[0]}"
    over_rows = [r for r in rows if r[flag] == "yes"]
    unsure = [r for r in rows if r[flag].startswith("check")]
    no_w9 = [r["Payee"] for r in over_rows if r["W-9 on file"] != "yes"]
    summary = "\n".join([
        f"1099 list for {y} · {NOT_ADVICE}",
        f"{len(rows)} payee(s) paid in {y}, from the @accounting ledger and each act's paid expenses.",
        f"Threshold: USD {_fmt(limit, 'USD')} paid by Zelle, ACH, wire, check or cash"
        + (" (USD 600 through 2025, USD 2,000 for 2026, indexed for inflation after). Your CPA confirms it."
           if threshold in (None, "") else "."),
        *([f"Check {y}'s indexed threshold. This list uses USD 2,000, the 2026 figure. Set the right one with "
           "--threshold."] if threshold in (None, "") and int(y) > 2026 else []),
        f"Over it: {len(over_rows)}" + (f" ({', '.join(r['Payee'] for r in over_rows)})" if over_rows else "") + ".",
        f"Check by hand: {len(unsure)}" + (f" ({', '.join(r['Payee'] for r in unsure)})" if unsure else "") + ".",
        "No W-9 on file: " + (", ".join(no_w9) if no_w9 else "none of those over it") + ".",
        *([f"{unread} ledger line(s) paid out in {y} have no amount or currency. Check them in the ledger."]
          if unread else []),
        "Card, PayPal, Venmo and Cash App payments are usually reported by the payment company. "
        "A ledger line's date is the day it was logged.",
        "Tax IDs are never kept here. Keep the W-9s with your own records."]) + "\n"
    return {"rows": rows, "csv": buf.getvalue(), "summary": summary, "threshold": limit}


def write_year_end(year, *, threshold=None, out="", base: Path | None = None) -> dict:
    from .exports import write_private
    res = year_end(year, threshold=threshold, base=base)
    target = Path(out).expanduser() if out else folder(base) / f"1099-{int(year)}.csv"
    if target.suffix.lower() != ".csv":
        raise ValueError("--out: a .csv file")
    if any(a.work.resolve() in target.resolve().parents for a in Act.all(base or acts_dir())):
        raise ValueError("--out: keep the list out of an act's work folder, where agents read")
    src = _checkout()
    if (out and src and src in target.resolve().parents
            and folder(base or acts_dir()).resolve() not in target.resolve().parents):
        raise ValueError("--out: keep the list out of the harness's source folder, where it could be committed "
                         "or packaged. Leave out --out to write it in acts/_money/")
    res["path"] = write_private(target, res["csv"])
    res["text"] = write_private(target.with_suffix(".txt"), res["summary"])
    return res


# ---------------- command line ----------------

ACTIONS = ("list", "add", "stage", "float", "cap", "split", "profile", "issuer", "invoice", "queue", "show",
           "invoices", "paid", "void", "payee", "1099")


def register(sub):
    mo = sub.add_parser("money", help="the money desk: owed in (list, add, stage), the getback float, invoices "
                                      "and the year-end 1099 list. Never pays or moves money")
    mo.add_argument("action", nargs="?", choices=ACTIONS, default="list")
    mo.add_argument("args", nargs="*")
    mo.add_argument("--currency", default="")
    mo.add_argument("--stage", default="invoiced")
    mo.add_argument("--evidence", default="")
    for field in ("due", "reference", "rate", "excluded", "deal"):
        mo.add_argument("--" + field, default="")
    mo.add_argument("--to", default="", help="who an invoice is to")
    mo.add_argument("--issuer", default="", help="which issuer's name and number sequence")
    mo.add_argument("--date", default="", help="invoice date, or the day a payment arrived (YYYY-MM-DD)")
    mo.add_argument("--through", default="", help="commission: receipts through this day (default today)")
    mo.add_argument("--line", action="append", default=[], help='"what=amount"')
    mo.add_argument("--note", action="append", default=[], help="a note printed on the invoice")
    mo.add_argument("--no-convert", action="store_true", help='adds "Pay in CUR. Do not convert."')
    mo.add_argument("--agency-rate", default="", help="tour: agency commission %% where the statement has none")
    mo.add_argument("--tax-rate", default="", help="tour: tax %% on the commission where the statement has none")
    mo.add_argument("--email", default="", help="queue: the address the invoice goes to")
    mo.add_argument("--source", default="", help="queue: where you read that address")
    mo.add_argument("--reason", default="")
    mo.add_argument("--name", default="")
    mo.add_argument("--prefix", default="")
    mo.add_argument("--address", default="")
    mo.add_argument("--commission", default="", help="profile: your commission %%")
    mo.add_argument("--artist-issuer", default="", help="profile: the artist's company, for tour invoices")
    mo.add_argument("--getback-issuer", default="", help="profile: who bills fronted costs back")
    mo.add_argument("--share", action="append", default=[], help="split: slug=percent")
    mo.add_argument("--payer", action="append", default=[], help="split: slug=who pays that share back")
    mo.add_argument("--entry", default="", help="split: what the cost was for")
    mo.add_argument("--w9", choices=("yes", "no", "unknown"), default=None)
    mo.add_argument("--method", default="", help="payee: zelle, ach, wire, check, cash, card, paypal, venmo, cashapp")
    mo.add_argument("--threshold", default="", help="1099: the amount to flag (default by year)")
    mo.add_argument("--out", default="")


def _pairs(items, label) -> dict:
    out = {}
    for x in items:
        k, sep, v = str(x).partition("=")
        if not sep or not k.strip():
            raise ValueError(f"Use {label} slug=value")
        out[k.strip()] = v.strip()
    return out


def _print_invoice(inv, base, paths=None):
    cur = inv["currency"]
    if inv.get("credit"):
        print(f"{inv['number']} · CREDIT NOTE · {inv['kind']} · {inv['issuer']['name']} → {inv['bill_to']} · "
              f"credit {cur} {_fmt(-Decimal(inv['total']), cur)} · {status(inv, base)}")
    else:
        print(f"{inv['number']} · {inv['kind']} · {inv['issuer']['name']} → {inv['bill_to']} · {cur} "
              f"{_fmt(inv['total'], cur)} · due {inv['due']} · {status(inv, base)}")
    for x in inv.get("checks", []) + ([] if inv.get("credit") else
                                      holder_check(inv["issuer"], inv["issuer_key"], base)):
        print(f"  check: {x}")
    if paths:
        print(f"  print: {paths['html']}\n  text:  {paths['txt']}")


def _legacy(act, a) -> int:
    from .desks import money, money_add, money_stage
    if a.action == "add":
        if len(a.args) != 3:
            raise ValueError("Use money add ENTRY COUNTERPARTY AMOUNT")
        row = money_add(act, a.args[0], a.args[1], a.args[2], a.currency or "USD", a.stage, due=a.due,
                        evidence=a.evidence, reference=a.reference, rate=a.rate, excluded=a.excluded, deal=a.deal)
        print(f"{row['id']} added")
    elif a.action == "stage":
        if len(a.args) != 2:
            raise ValueError("Use money stage ID STAGE")
        money_stage(act, a.args[0], a.args[1], a.evidence)
        print(f"{a.args[0]} now {a.args[1]}")
    for m in money(act):
        print(f"{m['id']}  {m['stage']:<9} {cash(m['remaining'], m['currency'])} outstanding"
              f" of {cash(m['gross'], m['currency'])}  {m['counterparty'][:20]:<20} {m['entry']}"
              + (f" due {m['due']}" if m["due"] else ""))
    return 0


def _print_float(rows):
    for g in rows:
        cur = g["currency"]
        cap = "nothing recorded" if g["cap"] is None else "all of it" if g["cap"] == "all" else cash(g["cap"], cur)
        print(f"{g['artist']} · {g['payer']} · {cur}")
        print(f"  fronted {_fmt(g['fronted'], cur)} · billed {_fmt(g['billed'], cur)} · paid {_fmt(g['paid'], cur)}"
              f" · authorized {cap}")
        print(f"  bill now {_fmt(g['bill_now'], cur)} · hold in the float {_fmt(g['hold'], cur)}")
        if g["cap"] is None and g["open"]:
            print(f"  check: record what {g['payer']} authorized: money cap \"{g['payer']}\" AMOUNT --evidence ...")
        for e in g["entries"]:
            print(f"    {e['id']:<16} {e['since'] or '-':<10} {_fmt(e['amount'], cur):>12} open {_fmt(e['open'], cur):>10}"
                  f"  {e['entry'][:50]}")


def run(a) -> int:
    from .records import local_day
    act = Act.load(a.act) if a.act else None
    base = act.root.parent if act else acts_dir()

    def need_act() -> bool:
        if not act:
            print(f"money {a.action} needs an act: mimh -a <slug> money {a.action}")
        return act is None

    if a.action in ("list", "add", "stage"):
        return 1 if need_act() else _legacy(act, a)
    if a.action == "issuer":
        if len(a.args) != 1:
            raise ValueError('Use money issuer KEY --name "Legal name" --prefix ABC')
        i = set_issuer(a.args[0], name=a.name, prefix=a.prefix, address=a.address, email=a.email, base=base)
        print(f"{a.args[0].lower()}: {i['name']} · numbers {i['prefix']}-YYYY-MMDD")
        for x in holder_check(i, a.args[0].lower(), base):
            print(f"check: {x}")
        return 0
    if a.action == "profile":
        if need_act():
            return 1
        p = set_profile(act, commission=a.commission, issuer=a.issuer, artist_issuer=a.artist_issuer,
                        getback_issuer=a.getback_issuer)
        said = ", ".join(f"{k} {v}" for k, v in p.items() if k != "payers")
        print(f"{act.act}: {said or 'nothing set'}")
        return 0
    if a.action == "cap":
        if need_act():
            return 1
        if len(a.args) != 2:
            raise ValueError('Use money cap "PAYER" AMOUNT|all --currency USD --evidence ...')
        c = set_cap(act, a.args[0], a.args[1], a.currency, a.evidence)
        said = "all of it" if c["cap"] == "all" else cash(c["cap"], c["currency"])
        print(f"{act.act} · {c['payer']} authorized {said} ({c['evidence']})")
        return 0
    if a.action == "split":
        if len(a.args) != 2:
            raise ValueError('Use money split VENDOR AMOUNT --share slug=50 --share other=50 --payer slug="Label" ...')
        for r in split_cost(a.args[0], a.args[1], a.currency, _pairs(a.share, "--share"), _pairs(a.payer, "--payer"),
                            a.evidence, entry=a.entry, base=base):
            print(f"{r['act']}: {r['id']} fronted {cash(r['amount'], r['currency'])} · {r['counterparty']}")
        print(f"This records what each payer owes you back. Your payment to {a.args[0]} goes on the 1099 list only "
              "once you log it as paid: a paid expense in the journal or an @accounting line.")
        return 0
    if a.action == "float":
        rows = [g for x in ([act] if act else Act.all(base)) for g in float_rows(x)]
        _print_float(rows)
        if not rows:
            print("Nothing fronted. Add spend with money add ENTRY PAYER AMOUNT --stage fronted, or money split.")
        return 0
    if a.action == "invoice":
        if need_act():
            return 1
        if not a.args or a.args[0] not in KINDS:
            raise ValueError("Use money invoice commission | getback PAYER | tour FILE.csv | lines --line ...")
        kind, st = a.args[0], _read(base)
        day = _day(a.date) if a.date else local_day(act)
        notes, checks = list(a.note), []
        if kind == "commission":
            lines, checks = commission_lines(act, st, _day(a.through, "--through") if a.through else day,
                                             _currency(a.currency) if a.currency else "")
            curs = sorted({ln["currency"] for ln in lines})
            if len(curs) > 1:
                raise ValueError(f"Lines in {', '.join(curs)}. Bill each with --currency")
            cur, to = (curs or [a.currency or "USD"])[0], a.to or act.act
        elif kind == "getback":
            if len(a.args) != 2:
                raise ValueError('Use money invoice getback "PAYER"')
            hits = [g for g in float_rows(act, st) if _key(g["payer"]) == _key(a.args[1])
                    and (not a.currency or g["currency"] == _currency(a.currency))]
            if len(hits) != 1:
                raise ValueError("No fronted spend for that payer" if not hits else "More than one currency: --currency")
            g, cur, to = hits[0], hits[0]["currency"], a.to or hits[0]["payer"]
            lines = [{"text": f"{e['entry']} · {e['since']}" + (
                f" · part: {_fmt(e['bill_now'], cur)} of {_fmt(e['open'], cur)} open" if e["bill_now"] < e["open"] else ""),
                "amount": str(e["bill_now"]), "fronted": e["id"], "currency": cur} for e in g["entries"] if e["bill_now"]]
            lines = [dict(ln, text=_cut_out(ln["text"])) for ln in lines]
            if g["hold"]:
                checks.append(f"{cash(g['hold'], cur)} stays in the float until {g['payer']} authorizes more")
        elif kind == "tour":
            if len(a.args) != 2:
                raise ValueError("Use money invoice tour STATEMENT.csv --to AGENCY --currency USD")
            cur = _currency(a.currency or "USD")
            lines, checks, n = tour_lines(a.args[1], cur, agency_rate=a.agency_rate, tax_rate=a.tax_rate)
            to = a.to
            if n:
                notes.append(f"Commission already deducted on {n} show{'s' if n > 1 else ''}.")
        else:
            cur, to = _currency(a.currency or "USD"), a.to
            lines = free_lines(a.line, cur)
        if a.no_convert:
            notes.append(f"Pay in {cur}. Do not convert.")
        inv = create(act, kind, lines=lines, bill_to=to, currency=cur, issuer=a.issuer, notes=notes, day=day,
                     due=a.due, checks=checks)
        _print_invoice(inv, base, render_files(inv["number"], base))
        if a.email:
            q = queue(inv["number"], to=a.email, source=a.source, base=base)
            print(f"  queued for your yes as {q['code']}: mimh -a {act.slug} answer {q['code']} yes, then send {q['code']}")
        else:
            print(f"  not queued. To email it after your yes: mimh money queue {inv['number']} --email ADDRESS --source ...")
        return 0
    if a.action in ("queue", "show", "paid", "void"):
        if len(a.args) != 1:
            raise ValueError(f"Use money {a.action} NUMBER")
        number = a.args[0]
        if a.action == "queue":
            q = queue(number, to=a.email, source=a.source, base=base)
            print(f"{number.upper()}: {'queued' if q['added'] else 'already queued'} as {q['code']} ({q['status']}). "
                  f"Read it, then mimh -a {q['act']} answer {q['code']} yes, then send {q['code']}.")
            for x in q["checks"]:
                print(f"check: {x}")
            return 0
        if a.action == "paid":
            inv = mark_paid(number, reference=a.reference, day=a.date, evidence=a.evidence, base=base)
        elif a.action == "void":
            inv = void(number, reason=a.reason, base=base)
        else:
            inv = _invoice(_read(base), number)
        _print_invoice(inv, base, render_files(inv["number"], base))
        return 0
    if a.action == "invoices":
        rows = sorted(_read(base)["invoices"].values(), key=lambda i: i["created"], reverse=True)
        for inv in rows:
            if not act or inv["act"] == act.slug:
                cur = inv["currency"]
                print(f"{inv['number']:<18} {inv['artist'][:16]:<16} {inv['kind']:<10} {cur} {_fmt(inv['total'], cur):>12}"
                      f"  {inv['bill_to'][:24]:<24} {status(inv, base)}")
        if not rows:
            print("No invoices yet.")
        return 0
    if a.action == "payee":
        if len(a.args) != 1:
            raise ValueError('Use money payee "NAME" --w9 yes|no|unknown [--method zelle]')
        p = set_payee(a.args[0], w9=a.w9, method=a.method, evidence=a.evidence, base=base)
        print(f"{p['name']}: W-9 on file {p['w9']}" + (f", paid by {p['method']}" if p["method"] else ""))
        return 0
    if a.action == "1099":
        if len(a.args) != 1 or not re.fullmatch(r"20\d\d", a.args[0]):
            raise ValueError("Use money 1099 YEAR, like money 1099 2026")
        res = write_year_end(int(a.args[0]), threshold=a.threshold or None, out=a.out, base=base)
        print(res["summary"] + f"csv: {res['path']}\ntext: {res['text']}")
        return 0
    return 2
