"""Human-entered management records. One private, transactional journal per act.

The journal appends complete versions of a single record, never mutates earlier entries.
Validated JSON is also the transport for offline review files. No model is called here.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .forms import KINDS, SCHEMAS

IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
IMMUTABLE = {"receipt", "reversal", "review", "confirmation"}
# Project support is explicit. Refuse unknown units rather than round the wrong currency.
SCALES = {
    **dict.fromkeys("USD EUR GBP CHF AUD CAD NZD SGD HKD MXN BRL INR CNY ZAR SEK DKK NOK PLN CZK HUF "
                    "ILS THB MYR PHP TWD IDR AED SAR QAR TRY PEN COP ARS NGN KES EGP RON UAH".split(), 2),
    **dict.fromkeys("JPY KRW VND CLP XAF XOF XPF RWF UGX PYG ISK".split(), 0),
    **dict.fromkeys("BHD JOD KWD OMR TND".split(), 3),
}


def local_day(act, stamp=None):
    try:
        tz = ZoneInfo(act.timezone)
    except ZoneInfoNotFoundError as err:
        raise ValueError(f"Check timezone in {act.slug}/act.json") from err
    return datetime.now(tz).date() if stamp is None else datetime.fromtimestamp(stamp, tz).date()


def clean(value, label: str, limit: int = 320) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError(f"{label} must be text or an integer. Quote decimal numbers in JSON.")
    s = str(value).strip()
    if len(s) > limit or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", s):
        raise ValueError(f"{label} contains control characters or exceeds {limit} characters")
    return s


def amount(value, currency="USD", *, positive=False) -> Decimal:
    if currency not in SCALES:
        raise ValueError(f"Unsupported currency {currency!r}. See the list in mimh/records.py.")
    raw = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,13}(\.[0-9]{1,12})?", raw):
        raise ValueError("Use an unsigned amount with no symbol or separators")
    result = Decimal(raw)
    unit = Decimal(1).scaleb(-SCALES[currency])
    if result != result.quantize(unit):
        raise ValueError(f"{currency} supports up to {SCALES[currency]} decimal places")
    if positive and result <= 0:
        raise ValueError("Amount must be positive")
    return result.quantize(unit)


def rounded(n, cur):
    return Decimal(n).quantize(Decimal(1).scaleb(-SCALES[cur]), rounding=ROUND_HALF_UP)


def cash(n, cur):
    return f"{cur} {Decimal(str(n)):,.{SCALES.get(cur, 2)}f}"


def _database(act):
    p = act.root / "manager.sqlite3"
    if p.is_symlink():
        raise ValueError("Linked journal is not allowed")
    return p


@dataclass
class Book:
    act: object
    revision: int = 0
    data: dict = field(default_factory=lambda: {k: {} for k in KINDS})

    def all(self, kind):
        return list(self.data[kind].values())

    def get(self, kind, rid):
        if rid not in self.data[kind]:
            raise ValueError(f"No {KINDS[kind].lower()} with ID {rid!r} in this act")
        return self.data[kind][rid]

    def receipts(self, invoice):
        reversed_ids = {r["receipt"] for r in self.all("reversal")}
        return [r for r in self.all("receipt") if r["invoice"] == invoice and r["id"] not in reversed_ids]


def _load(act, conn=None):
    b = Book(act)
    # A 0.1 entry is visible immediately. An edited version in the journal takes precedence.
    original = act.home / "money.json"
    if original.exists():
        for r in json.loads(original.read_text(), parse_float=Decimal):
            if r["id"] in b.data["invoice"]:
                raise ValueError("Duplicate legacy money ID. Review work/.mimh/money.json")
            data = {k: "" for k in SCHEMAS["invoice"]}
            data.update(r, owner=act.decider, legacy=True,
                        amount=str(amount(r["amount"], r["currency"], positive=True)))
            b.data["invoice"][r["id"]] = data
    if conn is not None:
        for n, slug, kind, rid, body in conn.execute(
                "SELECT seq,act,kind,rid,body FROM journal WHERE seq IN "
                "(SELECT MAX(seq) FROM journal GROUP BY kind,rid) ORDER BY seq"):
            if slug != act.slug:
                raise ValueError("Journal belongs to another act")
            b.revision = n
            b.data[kind][rid] = json.loads(body)
    return b


def read(act):
    p = _database(act)
    if not p.exists():
        return _load(act)
    with closing(sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return _load(act, conn)


def history(act, rid=None, limit=50):
    p = _database(act)
    if not p.exists():
        return []
    with closing(sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM journal WHERE (? IS NULL OR rid=?) ORDER BY seq DESC LIMIT ?",
                            (rid, rid, max(1, min(limit, 10000))))
        out = []
        for r in rows:
            if r["act"] != act.slug:
                raise ValueError("Journal belongs to another act")
            out.append({**dict(r), "body": json.loads(r["body"])})
        return out


@contextmanager
def _writer(act):
    p = _database(act)
    if not p.exists():
        p.touch(mode=0o600)
    with closing(sqlite3.connect(p, timeout=10)) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS journal(
            seq INTEGER PRIMARY KEY, act TEXT NOT NULL, at TEXT NOT NULL,
            operator TEXT NOT NULL, kind TEXT NOT NULL, rid TEXT NOT NULL, body TEXT NOT NULL
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS by_record ON journal(kind, rid, seq)")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn


def _field(b, t, key, f, currency, text):
    """Canonical strings avoid binary floating point in saved records and form round trips."""
    from .desks import ISRC_RE, iswc_ok, shows
    text = clean(text, f.label, 2000 if f.kind == "textarea" else 320)
    if not text:
        if f.required:
            raise ValueError(f"{f.label} is required")
        return ""
    if f.kind == "date":
        if date.fromisoformat(text).isoformat() != text:
            raise ValueError("Use YYYY-MM-DD")
    elif f.kind == "count":
        if not re.fullmatch(r"[0-9]{1,13}", text):
            raise ValueError("Use a non-negative whole number")
        text = str(int(text))
    elif f.kind == "percent":
        v = amount(text)
        if v > 100:
            raise ValueError("Percentage must be between 0 and 100")
        text = str(v)
    elif f.kind == "money":
        text = str(amount(text, currency, positive=key == "amount"))
    elif f.kind == "currency":
        text = text.upper()
        if text not in SCALES:
            raise ValueError("Unsupported currency code. See mimh/records.py.")
    elif f.kind == "choice" and text not in f.options:
        raise ValueError(f"{f.label} must be one of {', '.join(f.options)}")
    elif f.kind == "markets":
        codes = sorted({c.upper().strip() for c in text.split(",")})
        if "WORLD" in codes and len(codes) > 1 or any(not re.fullmatch(r"[A-Z]{2}|WORLD", c) for c in codes):
            raise ValueError("Use WORLD or comma-separated two-letter codes")
        text = ",".join(codes)
    elif f.kind.startswith("ref:"):
        b.get(f.kind.split(":")[1], text)
    elif f.kind == "isrc":
        text = re.sub(r"[\s-]", "", text.upper())
        if not ISRC_RE.fullmatch(text):
            raise ValueError("Use a recording code like USRC12600001")
    elif f.kind == "iswc":
        text = re.sub(r"[\s.\-]", "", text.upper())
        if not iswc_ok(text):
            raise ValueError("Check the work code and its check digit")
    elif f.kind == "show":
        if not any(s["id"] == text for s in shows(b.act)):
            raise ValueError("Add this show to the act before creating a budget")
    return text


def _money_rules(b, t, r, old, today):
    if t == "invoice":
        r.setdefault("since", old.get("since") or today)
        financial_fields = ("currency", "amount", "counterparty", "deal", "rate", "excluded")
        if old.get("stage") == "collected":
            raise ValueError("Legacy collected entries are read-only")
        if old and b.receipts(r["id"]) and (r["stage"] == "void" or any(old[k] != r[k] for k in financial_fields)):
            raise ValueError("Reverse active receipts before changing the financial basis")
        if r["excluded"] and Decimal(r["excluded"]) > Decimal(r["amount"]):
            raise ValueError("Excluded amount exceeds invoice")
        if r["reference"] and any(x["id"] != r["id"] and x["stage"] != "void" and
                                   x["reference"].casefold() == r["reference"].casefold() and
                                   x["counterparty"].casefold() == r["counterparty"].casefold()
                                   for x in b.all("invoice")):
            raise ValueError("Duplicate invoice number for that counterparty")
    if t in ("invoice", "expense") and r["deal"]:
        deal = b.get("deal", r["deal"])
        if r["currency"] != deal["currency"]:
            raise ValueError("Use the linked deal's currency")
        if t == "invoice" and r["stage"] != "void" and deal["stage"] not in ("contracted", "complete"):
            raise ValueError("Link receivables only to a contracted or completed deal")
    if t == "expense":
        if r["stage"] == "paid":
            if not r["paid"] or not r["reference"] or r["paid"] > today:
                raise ValueError("Paid expenses need a payment reference and a date through today")
        elif r["paid"] or r["reference"]:
            raise ValueError("Only paid expenses can carry a payment date and reference")
    if t == "receipt":
        inv = b.get("invoice", r["invoice"])
        if inv["stage"] in ("void", "collected"):
            raise ValueError("Receivable is closed")
        if any(x["invoice"] == r["invoice"] and x["reference"].casefold() == r["reference"].casefold()
               for x in b.all("receipt")):
            raise ValueError("Payment reference already recorded on this invoice")
        paid = sum(Decimal(x["amount"]) for x in b.receipts(r["invoice"]))
        if paid + Decimal(r["amount"]) > Decimal(inv["amount"]):
            raise ValueError("Receipt would exceed the outstanding balance")
        r["currency"] = inv["currency"]
    if t == "reversal":
        if any(x["receipt"] == r["receipt"] for x in b.all("reversal")):
            raise ValueError("Receipt has already been reversed")
        if r["date"] < b.get("receipt", r["receipt"])["date"]:
            raise ValueError("Reversal must be dated on or after the receipt")


def _rules(b, t, r, old, today, *, patch=None):
    from .workflows import validate as workflow_rules
    from .desks import shows
    if len(r["evidence"]) < 5 or r["evidence"].casefold() in {"unknown", "pending", "later"}:
        raise ValueError("Add a specific source or proof reference (at least five characters)")
    if r.get("date", "") > today:
        raise ValueError("Actual events cannot be dated in the future")
    for start, end in (("start", "end"), ("start", "due") if t == "goal" else ("", ""),
                       ("exclusive_start", "exclusive_end")):
        if r.get(start) and r.get(end) and r[start] > r[end]:
            raise ValueError(f"{end} is before {start}")
    workflow_rules(b,t,r,old,today,patch)
    if t == "deal":
        if r["stage"] in ("lead", "offered", "negotiating") and not (r["next"] and r["due"]):
            raise ValueError("Open offers need a next step and a decision date")
        if r["exclusive"] == "yes":
            lower, upper = r["exclusive_start"] or r["start"], r["exclusive_end"] or r["end"]
            if lower and upper and lower > upper:
                raise ValueError("Check the exclusivity dates")
        if r["ai"] == "consent-recorded" and len(r["consent"]) < 5:
            raise ValueError("Add a specific consent reference. A deal alone does not establish consent.")
        linked = [x for k in ("invoice", "expense") for x in b.all(k) if x["deal"] == r["id"] and x["stage"] != "void"]
        if any(x["currency"] != r["currency"] for x in linked):
            raise ValueError("Currency cannot change while financial entries are linked")
        if r["stage"] == "complete" and any(d["deal"] == r["id"] and d["stage"] not in ("delivered", "cancelled")
                                           for d in b.all("delivery")):
            raise ValueError("Resolve outstanding deliverables before completing the deal")
        if old.get("stage") in ("contracted", "complete", "cancelled") and r["stage"] in ("lead", "offered", "negotiating", "passed"):
            raise ValueError("Use cancelled to record the end of a signed agreement")
    if t == "delivery":
        deal = b.get("deal", r["deal"])
        if deal["stage"] in ("passed", "cancelled", "complete") and r["stage"] != "cancelled":
            raise ValueError("Reopen the deal before adding deliverables")
        if r["stage"] in ("approved", "delivered"):
            if deal["stage"] != "contracted":
                raise ValueError("Record the contract before approval or delivery")
            if r["sponsored"] == "unknown" or (r["sponsored"] == "yes" and len(r["disclosure"]) < 5):
                raise ValueError("Review sponsorship and document the disclosure for sponsored work")
    if t in ("invoice", "receipt", "reversal", "expense"):
        _money_rules(b, t, r, old, today)
    if t == "plan":
        show = next(s for s in shows(b.act) if s["id"] == r["show"])
        if any(p["show"] == r["show"] and p["id"] != r["id"] for p in b.all(t)):
            raise ValueError("A plan already exists for this show. Update it instead.")
        if r["target"] and (not int(r["target"]) or (show.get("cap") and int(r["target"]) > show["cap"])):
            raise ValueError("Sales target must be positive and within capacity")
        if r["settled"] and show["date"] > today:
            raise ValueError("A future show cannot have an actual settlement")
    if t == "goal":
        if int(r["target"]) <= int(r["baseline"]):
            raise ValueError("Target count must exceed starting count")
        if r["stage"] == "closed" and not r["learning"]:
            raise ValueError("Record the lesson before closing this campaign")
        if any(x["goal"] == r["id"] for x in b.all("reading")) and any(
                old[k] != r[k] for k in ("currency", "start", "metric", "baseline")):
            raise ValueError("Start a new campaign to change the basis of existing results")
    if t == "reading":
        goal = b.get("goal", r["goal"])
        if r["date"] < goal["start"]:
            raise ValueError("Observation predates the campaign")
        if any(x["goal"] == r["goal"] and x["date"] == r["date"] and x["id"] != r["id"] for x in b.all(t)):
            raise ValueError("Update the existing observation for this date")
        r["currency"] = goal["currency"]
    if t == "confirmation":
        from .count_review import validate
        show = next((s for s in shows(b.act) if s["id"] == r["show"]), None)
        if show is None:
            raise ValueError("The show has changed. Refresh before confirming.")
        validate(b, r, show)
    if t == "review":
        d = b.get("deal", r["deal"])
        key = r["milestone"]
        due = d[key] or (d["end"] if key == "exclusive_end" and d["exclusive"] == "yes" else "")
        if not due:
            raise ValueError("No deadline recorded for this milestone")
        r["deadline"] = due
        if any(x["deal"] == r["deal"] and x["milestone"] == key and x["deadline"] == due for x in b.all(t)):
            raise ValueError("Deadline was already reviewed")


def _change(book: Book, change: dict, today: date):
    if not isinstance(change, dict) or set(change) - {"kind", "id", "edit", "set"}:
        raise ValueError("Use kind, id, edit and set for each change")
    t = change.get("kind")
    if not isinstance(t, str) or t not in SCHEMAS:
        raise ValueError("Unknown record kind")
    rid = change.get("id", t[:2] + "-" + uuid.uuid4().hex[:12])
    if not isinstance(rid, str) or not IDENTIFIER.fullmatch(rid):
        raise ValueError("Use lowercase IDs of 1–64 letters, numbers, hyphens or underscores")
    edit = change.get("edit", False)
    if not isinstance(edit, bool):
        raise ValueError("edit must be true or false")
    if edit and t in IMMUTABLE:
        raise ValueError("This event is immutable. For an incorrect receipt record a reversal.")
    old = book.get(t, rid) if edit else {}
    if not edit and rid in book.data[t]:
        raise ValueError(f"{rid} already exists. Specify an update explicitly.")
    patch = change.get("set")
    if not isinstance(patch, dict) or set(patch) - SCHEMAS[t].keys():
        raise ValueError(f"Check fields for {t}")
    if not patch.get("evidence"):
        raise ValueError("Every change requires its own evidence")
    raw = {k: patch.get(k, old.get(k, f.default)) for k, f in SCHEMAS[t].items()}
    cur = clean(raw.get("currency", "USD"), "Currency").upper()
    if t in ("receipt", "reading"):
        key = "invoice" if t == "receipt" else "goal"
        cur = book.get(key, clean(raw[key], key))["currency"]
    row = {"id": rid}
    for key, f in SCHEMAS[t].items():
        try:
            row[key] = _field(book, t, key, f, cur, raw[key])
        except ValueError as err:
            raise ValueError(f"{f.label} · {err}") from err
    _rules(book, t, row, old, today.isoformat(), patch=patch)
    book.data[t][rid] = row
    return t, row


def record(act, changes, *, by="local operator", expected=None, preview=False, today=None):
    """Validate the entire batch against one revision. An error rolls everything back."""
    if not isinstance(changes, list) or not 1 <= len(changes) <= 2000:
        raise ValueError("Supply a list with 1–2000 changes")
    by = clean(by, "Operator", 100)
    if not by:
        raise ValueError("Operator required")
    today = today or local_day(act)
    if expected is not None and (type(expected) is not int or expected < 0):
        raise ValueError("Invalid revision")
    from contextlib import nullcontext
    with nullcontext(None) if preview else _writer(act) as conn:
        b = read(act) if preview else _load(act, conn)
        if expected is not None and expected != b.revision:
            raise ValueError("The journal has changed. Refresh the desk and review your changes again.")
        result = []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for i, change in enumerate(changes, 1):
            try:
                t, row = _change(b, change, today)
            except ValueError as exc:
                raise ValueError(f"Change {i} · {exc}") from exc
            if conn is not None:
                conn.execute("INSERT INTO journal(act,at,operator,kind,rid,body) VALUES(?,?,?,?,?,?)",
                             (act.slug, now, by, t, row["id"], json.dumps(row, ensure_ascii=False)))
            result.append({"kind": t, "record": row})
        return {"act": act.slug, "base": b.revision, "saved": not preview,
                "revision": b.revision + (0 if preview else len(result)), "results": result}


def change_file(act, data, *, by="local operator", commit=False):
    if not isinstance(data, dict) or set(data) != {"format", "act", "revision", "changes"}:
        raise ValueError("Expected a MIMH changes document")
    if data["format"] != "mimh-changes-1" or data["act"] != act.slug or type(data["revision"]) is not int:
        raise ValueError("Wrong act, revision or change format")
    if isinstance(data["changes"], list) and any(
            isinstance(x, dict) and x.get("kind") == "confirmation" for x in data["changes"]):
        raise ValueError("Resolve disputed ticket counts in Live shows or with show resolve")
    return record(act, data["changes"], by=by, expected=data["revision"], preview=not commit)
