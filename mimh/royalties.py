"""Review distribution statements against one artist's catalog.

Input rows are reported earnings. No estimates from play counts, no ownership
inference, no changes to the payment journal. Keep fractions until the last sum.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

from .desks import ISRC_RE
from .records import SCALES, clean, read

MAX_BYTES = 25_000_000
MAX_ROWS = 150_000
SAMPLE = 40
FORMAT = "mimh-royalties-1"
ALIASES = {
    "title": ("title", "song title", "track title"),
    "artist": ("artist", "artist name"),
    "isrc": ("isrc", "isrc code"),
    "store": ("store", "service", "dsp", "platform"),
    "period": ("period", "sale month", "sales month", "usage month"),
    "territory": ("territory", "country of sale", "country"),
    "currency": ("currency", "currency code"),
    "earnings": ("earnings", "amount", "net earnings", "earnings (usd)"),
    "quantity": ("quantity", "units"),
}


def _norm(v):
    return " ".join(unicodedata.normalize("NFKC", v).casefold().split())


def _code(v):
    return re.sub(r"[\s-]", "", v.upper())


def _rows(text, catalog=False):
    if not isinstance(text, str) or not text or len(text.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Provide a non-empty UTF-8 CSV or TSV of at most 25 MB")
    text = text.removeprefix("\ufeff")
    delimiter = "\t" if "\t" in text.split("\n",1)[0] else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        headers = [_norm(h) for h in next(reader, [])]
        if not headers or "" in headers or len(set(headers)) != len(headers):
            raise ValueError("Use distinct, non-empty column headings")
        fields = {}
        for key, aliases in ALIASES.items():
            found = [i for i,h in enumerate(headers) if h in aliases]
            if len(found) > 1:
                raise ValueError(f"Choose a single column for {key}")
            if found:
                fields[key] = found[0]
        required = {"isrc","title"} if catalog else {"isrc","title","store","period","earnings"}
        missing = sorted(required - fields.keys())
        if missing:
            raise ValueError("Missing column(s) · " + ", ".join(missing))
        usd = not catalog and headers[fields["earnings"]] == "earnings (usd)"
        if not (catalog or usd or "currency" in fields):
            raise ValueError("Supply a currency column or an explicit Earnings (USD) heading")
        n = 0
        for raw in reader:
            if not any(x.strip() for x in raw):
                continue
            n += 1
            if n > MAX_ROWS:
                raise ValueError("Split reports over 150,000 rows by period or store")
            line = reader.line_num
            if len(raw) != len(headers):
                raise ValueError(f"Line {line} has {len(raw)} cells for {len(headers)} headings")
            r = {k:clean(raw[i], f"Line {line} {k}") for k,i in fields.items()}
            if usd:
                if r.get("currency") and r["currency"].upper() != "USD":
                    raise ValueError(f"Line {line} conflicts with the USD heading")
                r["currency"] = "USD"
            yield line, r, raw
        if not n:
            raise ValueError("No statement or catalog rows found")
    except csv.Error as exc:
        raise ValueError(f"Check quoting and field sizes at line {reader.line_num}") from exc


def _artist(act, row, line):
    artist = row.get("artist")
    if artist is not None and _norm(artist) not in {_norm(act.act),_norm(act.slug)}:
        raise ValueError(f"Line {line} does not match {act.act}. Filter the export to this artist first.")


def catalog_rows(act,text):
    """Use the same attribution rules for royalty review and creating rights checks."""
    for line,row,_ in _rows(text,catalog=True):
        _artist(act,row,line)
        yield line,row


def _reference(act, catalog):
    ref = defaultdict(set)
    if catalog is not None:
        for line,r in catalog_rows(act,catalog):
            code = _code(r["isrc"])
            if not ISRC_RE.fullmatch(code) or not r["title"]:
                raise ValueError(f"Catalog line {line} needs a valid ISRC and title")
            if code in ref:
                raise ValueError(f"Duplicate catalog ISRC on line {line}")
            ref[code].add(_norm(r["title"]))
    else:
        for r in read(act).all("right"):
            ref[r["isrc"]].add(_norm(r["name"]))
    return ref


def _amount(value):
    if not isinstance(value,str) or not re.fullmatch(r"[+-]?[0-9]{1,17}(\.[0-9]{1,18})?", value.strip()):
        raise ValueError("Use a signed decimal number with no separators or symbol, up to 18 decimal places")
    return Decimal(value.strip())


def controls(values):
    out = {}
    for value in values:
        currency, _, total = value.partition("=")
        c = currency.strip().upper()
        if c not in SCALES or c in out:
            raise ValueError("Use one control total per currency, e.g. USD=427.19")
        out[c] = _amount(total)
    return out


def _num(value):
    if value == 0:
        return "0"
    s = format(value,"f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def _month(raw):
    m = re.fullmatch(r"([0-9]{4})[-/](0?[1-9]|1[0-2])",raw)
    if m:
        return f"{m[1]}-{int(m[2]):02d}"
    m = re.fullmatch(r"(0?[1-9]|1[0-2])/([0-9]{4})",raw)
    return f"{m[2]}-{int(m[1]):02d}" if m else ""


def reconcile(act, text, *, catalog=None, expected=(), exceptions=None):
    """Build a bounded summary. A caller may stream every exception to a separate CSV."""
    with localcontext() as ctx:
        ctx.prec = 48  # 17 whole digits + 18 fractional + 6 for aggregation
        return _calculate(act,text,catalog,controls(expected),exceptions)


def _calculate(act, text, catalog, totals, exceptions):
    ref = _reference(act,catalog)
    digest = hashlib.sha256(text.removeprefix("\ufeff").encode("utf-8")).hexdigest() if isinstance(text,str) else ""
    catalog_id = _fingerprint({k:sorted(v) for k,v in ref.items()})
    observed, seen, samples, reasons = set(), {}, [], Counter()
    groups = defaultdict(lambda:defaultdict(Decimal))
    markets = defaultdict(lambda:defaultdict(Decimal))
    stores = defaultdict(lambda:defaultdict(Decimal))
    periods = defaultdict(lambda:defaultdict(Decimal))
    rows = flagged = 0
    for line,r,original in _rows(text):
        _artist(act,r,line)
        month = _month(r["period"])
        c = r["currency"].upper()
        if not month or not r["store"] or c not in SCALES:
            raise ValueError(f"Line {line} needs sale month YYYY-MM, store and a supported currency code")
        try:
            amount = _amount(r["earnings"])
        except ValueError as err:
            raise ValueError(f"Line {line} · {err}") from err
        rows += 1
        code, title, qty = _code(r["isrc"]), r["title"], r.get("quantity","")
        territory = r.get("territory") or "Unspecified"
        bucket = groups[c]
        bucket["earnings"] += amount
        notes = []
        if not code:
            notes.append("Missing ISRC")
        elif not ISRC_RE.fullmatch(code):
            notes.append("Invalid ISRC")
        elif code not in ref:
            notes.append("Unknown ISRC" if ref else "No reference catalog")
        else:
            observed.add(code)
            if len(ref[code]) > 1:
                notes.append("Multiple catalog titles")
            if title and _norm(title) not in ref[code]:
                notes.append("Title differs")
        bucket["linked" if code in ref else "unmatched"] += amount
        if not title:
            notes.append("Missing title")
        if qty and not re.fullmatch(r"[+-]?[0-9]{1,17}",qty):
            raise ValueError(f"Line {line} needs an integer quantity or an empty cell")
        if amount < 0 or (qty and int(qty)<0):
            notes.append("Negative adjustment")
            bucket["adjustments"] += amount
        # Match all original columns. Keep both entries in the reported total.
        row_key = _fingerprint(original)
        duplicate_of = seen.get(row_key)
        if duplicate_of:
            notes.append("Possible repeat")
        else:
            seen[row_key] = line
        stores[c][r["store"]] += amount
        markets[c][territory] += amount
        periods[c][month] += amount
        if notes:
            flagged += 1
            bucket["review"] += amount
            reasons.update(notes)
            issue = {"line":line,"title":title,"isrc":code,"period":month,"store":r["store"],
                     "territory":territory,"quantity":qty,"currency":c,"earnings":_num(amount),
                     "reasons":notes,"same_as":duplicate_of}
            if len(samples)<SAMPLE:
                samples.append(issue)
            if exceptions:
                exceptions(issue)
    if set(totals)-set(groups):
        raise ValueError("A control currency is missing from the report")
    def top(group):
        pairs = sorted(group.items(),key=lambda x:(-x[1],x[0]))
        return [[k, _num(v)] for k,v in pairs[:10]]
    result = {}
    for c,b in sorted(groups.items()):
        difference = b["earnings"]-totals[c] if c in totals else None
        result[c] = {key:_num(b[key]) for key in ("earnings","linked","unmatched","adjustments","review")}
        result[c].update(control=_num(totals[c]) if c in totals else None,
                         difference=_num(difference) if difference is not None else None,
                         stores=top(stores[c]),territories=top(markets[c]),
                         periods=[[k,_num(v)] for k,v in sorted(periods[c].items())[-12:]])
    report = {"format":FORMAT,"act":act.slug,"source":digest,"catalog":catalog_id,
              "reference":"Catalog file" if catalog is not None else "Rights checks",
              "reference_size":len(ref),"linked_recordings":len(observed),
              "missing_recordings":len(set(ref)-observed),
              "absent_codes":sorted(set(ref)-observed)[:SAMPLE],
              "rows":rows,"flagged":flagged,"reasons":dict(sorted(reasons.items())),
              "currencies":result,"issues":samples,"artist_column":"artist" in r,
              "first_period":min(min(d) for d in periods.values()),"last_period":max(max(d) for d in periods.values())}
    report["id"] = _fingerprint(report)
    return report


def _directory(act):
    p = act.root / "royalty-reviews"
    if p.is_symlink():
        raise ValueError("Choose a local royalty review folder")
    return p


def save(act, report):
    """Store a private review, never the raw statement. Repeated identical reviews are idempotent."""
    from .exports import write_private
    key = report.get("id")
    if report.get("act") != act.slug or report.get("format") != FORMAT or key != _fingerprint(
            {k:v for k,v in report.items() if k!="id"}):
        raise ValueError("Wrong artist or modified royalty review")
    path = _directory(act) / f"{key}.json"
    if path.is_symlink():
        raise ValueError("Choose a local report file")
    if path.exists():
        return path
    payload = {**report, "saved_at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return write_private(path,json.dumps(payload,ensure_ascii=False,indent=2),suffix=".json")


def recent(act, limit=6):
    folder = _directory(act)
    if not folder.is_dir():
        return []
    files = sorted((f for f in folder.glob("*.json") if not f.is_symlink() and f.is_file()),
                   key=lambda p:p.stat().st_mtime_ns,reverse=True)
    data=[]
    for p in files[:limit]:
        obj=json.loads(p.read_text(encoding="utf-8"))
        if (obj.get("format") != FORMAT or obj.get("act") != act.slug or p.stem != obj.get("id")
                or p.stem != _fingerprint({k:v for k,v in obj.items() if k not in {"id","saved_at"}})):
            raise ValueError(f"Check saved royalty review {p.name}")
        data.append(obj)
    return data


def read_text(p):
    path=Path(p).expanduser()
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Choose a statement or catalog file up to 25 MB")
    return path.read_bytes().decode("utf-8-sig")


def register(sub):
    p = sub.add_parser("royalties", help="compare distribution earnings with one catalog and optional control totals")
    p.add_argument("statement", type=Path)
    p.add_argument("--catalog",type=Path,help="CSV or TSV with ISRC and title. Defaults to this artist's rights checks")
    p.add_argument("--control",action="append",default=[],help="optional statement total, e.g. USD=110.22. Repeat per currency")
    p.add_argument("--exceptions",type=Path,help="write every flagged row to a private CSV")
    p.add_argument("--save",action="store_true",help="save a private summary to the artist desk")
    p.add_argument("--json",action="store_true")


def run(act,a):
    from .exports import _cell, check_export, write_private
    if a.exceptions:
        check_export(a.exceptions, base=act.root.parent, act=act)
    out = io.StringIO(newline="")
    wr = csv.writer(out,quoting=csv.QUOTE_ALL)
    wr.writerow(["line","period","store","territory","title","isrc","quantity","currency","earnings","notes","same_as_line"])
    def emit(r):
        wr.writerow([r["line"], *(_cell(r[k]) for k in ("period","store","territory","title","isrc")),
                     r["quantity"],r["currency"],r["earnings"]," | ".join(r["reasons"]),r["same_as"]])
    report = reconcile(act,read_text(a.statement),catalog=read_text(a.catalog) if a.catalog else None,
                       expected=a.control,exceptions=emit if a.exceptions else None)
    if a.exceptions:
        if a.exceptions.exists() or a.exceptions.is_symlink():
            raise ValueError("Choose a new exceptions filename. Existing files are preserved.")
        write_private(a.exceptions,out.getvalue(),suffix=".csv")
    if a.save:
        save(act,report)
    if a.json:
        print(json.dumps(report,ensure_ascii=False,indent=2))
    else:
        print(f"{act.act} · {report['rows']:,} rows · {report['flagged']:,} to review")
        if not report["artist_column"]:
            print("Artist column absent. Confirm this export belongs to this artist.")
        for c,r in report["currencies"].items():
            gap = f" · difference {r['difference']}" if r["control"] is not None else " · no control total"
            print(f"{c} {r['earnings']} reported · {r['unmatched']} unmatched{gap}")
        for reason,n in report["reasons"].items():
            print(f"  {reason} · {n:,}")
        print("Private summary saved. Refresh the desk." if a.save else "Preview only. Use --save to keep the summary.")
    return 0
