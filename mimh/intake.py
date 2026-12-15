"""Local adapters for selected mail exports and opportunity lists. No network access."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from email import policy
from email.parser import BytesHeaderParser
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import followup


def _key(value):
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def _envelope(act, source, events):
    return {"format":"mimh-inbox-1","artist":act.slug,"source":source,"availability":"current",
            "checked_at":max(events,key=lambda x:followup._at(x["at"]))["at"],"events":events}


def email_event(act, raw, opportunity=False):
    """Match one unambiguous artist using only the subject. Discard bodies and addresses."""
    from .act import Act
    if not raw or len(raw)>5_000_000:
        raise ValueError("Select one email export up to 5 MB")
    try:
        msg = BytesHeaderParser(policy=policy.default).parsebytes(raw)
        for k in ("Message-ID","From","Subject","Date"):
            if len(msg.get_all(k,[])) != 1:
                raise ValueError("Incomplete headers")
        subject = " ".join(str(msg["Subject"]).split())
        sender, = msg["From"].addresses
        partner = sender.display_name.strip() or sender.domain or "Check sender"
        instant = parsedate_to_datetime(str(msg["Date"]))
        message = str(msg["Message-ID"]).strip()
        if not instant.tzinfo or not re.fullmatch(r"<[^<>\s]+>",message):
            raise ValueError("Invalid headers")
        when = instant.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, AttributeError, IndexError, OverflowError, UnicodeError):
        raise ValueError("Check the email’s subject, sender, date, time zone and Message-ID") from None
    matched = [a.slug for a in Act.all(act.root.parent)
               if re.search(r"(?<!\w)"+re.escape(a.act)+r"(?!\w)",subject,re.I)]
    if matched != [act.slug]:
        raise ValueError("The subject must identify exactly this artist. Use manual entry for ambiguous mail.")
    prior = re.findall(r"<[^<>\s]+>", str(msg.get("References") or msg.get("In-Reply-To") or ""))
    root = _key(prior[0] if prior else message)
    event = {"artist":act.slug,"at":when,"thread":root,"ref":_key(message),
             "kind":"reply" if prior else "opportunity" if opportunity else "email"}
    if not prior:
        event.update(name=subject,partner=partner)
    return _envelope(act,"mail",[event])


def radar(act, text):
    """One dated lead per row. A later availability warning targets the same prospect ID."""
    required = {"artist","ref","thread","at","name","partner","channel"}
    optional = {"fit","contact","deadline","due","notes","signal","show_date","rating","market"}
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"),newline=""),strict=True)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)) or not required <= set(headers) <= required | optional:
            raise ValueError("Required CSV columns are "+", ".join(sorted(required)))
        events = []
        for row in reader:
            if None in row or None in row.values() or len(events) >= 1000:
                raise ValueError("Check the column count. Import up to 1,000 leads at a time.")
            item = {k:v.strip() for k,v in row.items() if v.strip()}
            signal = item.pop("signal","opportunity")
            if signal not in ("opportunity","conflict","reply"):
                raise ValueError("Signal must be opportunity, conflict or reply")
            if signal != "opportunity":
                item = {k:v for k,v in item.items() if k in ("artist","ref","thread","at","notes")}
            if not item.get("at"):
                raise ValueError("Include an observation time for every row")
            events.append(dict(item,kind=signal))
    except csv.Error:
        raise ValueError("Check CSV formatting") from None
    if not events:
        raise ValueError("No opportunities to review")
    return _envelope(act,"radar",events)


def register(sub):
    cmd = sub.add_parser("scout",help="preview a selected email or CSV prospect list without connecting an inbox")
    cmd.add_argument("file",type=Path)
    cmd.add_argument("--opportunity",action="store_true",help="classify a new email thread as a lead")
    cmd.add_argument("--commit",metavar="DIGEST")
    cmd.add_argument("--by",default="local operator")


def run(act,args):
    from .management import load_file,render
    path = args.file.expanduser()
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 5_000_000:
        raise ValueError("Select an unlinked .eml or .csv file up to 5 MB")
    if path.suffix.lower() == ".eml":
        doc = email_event(act,path.read_bytes(),args.opportunity)
    elif path.suffix.lower() == ".csv" and not args.opportunity:
        doc = radar(act,load_file(path))
    else:
        raise ValueError("Use .eml or a prospect .csv. Only email accepts --opportunity.")
    print(render(followup.ingest(act,doc,commit=args.commit,by=args.by,partial=True)))
    return 0


def import_data(act, request, by):
    """Browser intake accepts data, never a filesystem path. Recompute and bind the preview."""
    from . import laboratory, management
    from .records import read, record
    import tempfile
    text, mode = request.get("text"), request.get("mode")
    if not isinstance(text,str) or not 0 < len(text.encode()) <= 5_000_000:
        raise ValueError("Select one local file up to 5 MB")
    book = read(act)
    expected = request.get("revision")
    if type(expected) is not int or expected != book.revision:
        raise ValueError("The journal has changed. Refresh before importing.")
    commit = request.get("commit")
    if commit is not None and (not isinstance(commit,str) or not commit):
        raise ValueError("Review the import first")
    if mode == "listings":
        from .discovery import suggest, _digest
        changes = suggest(book,text)
        fingerprint = _digest([act.slug,book.revision,text,changes])
        if commit is not None and commit != fingerprint:
            raise ValueError("Listings changed. Review again.")
        result = record(act,changes,by=by,expected=expected,preview=commit is None) if changes else {"results":[]}
        return {**result,"digest":fingerprint}
    if mode in ("queue","results"):
        exp = book.get("experiment",request.get("experiment",""))
        # Both desk and CLI use the same bounded parsers. The temp file is private and short lived.
        with tempfile.TemporaryDirectory(dir=act.root) as directory:
            src = Path(directory)/"source"
            src.write_text(text,encoding="utf-8")
            changes,total = (laboratory._queue(book, exp, src, None) if mode=="queue" else
                             laboratory._results(book, exp, src))
        fingerprint = hashlib.sha256(json.dumps([act.slug,mode,expected,changes],sort_keys=True).encode()).hexdigest()
        if commit is not None and commit != fingerprint:
            raise ValueError("Import changed. Review again.")
        result = record(act,changes,by=by,expected=expected,preview=commit is None) if changes else {"results":[]}
        return {**result,"digest":fingerprint,"skipped":total-len(changes)}
    if mode == "inbox":
        doc = json.loads(text.lstrip("\ufeff"),object_pairs_hook=management._unique)
    elif mode in ("mail","pitch"):
        doc = email_event(act,text.encode("utf-8"),mode=="pitch")
    elif mode == "radar":
        doc = radar(act,text)
    else:
        raise ValueError("Choose the import type")
    return followup.ingest(act,doc,commit=commit,by=by,partial=mode!="inbox")
