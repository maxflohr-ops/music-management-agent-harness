"""One private, self-contained roster snapshot with an optional offline desktop editor."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import quote

from . import portal, royalties, vault
from .act import Act, acts_dir, local_profile
from .briefing import BUCKETS, snapshot
from .exports import check_export, write_private
from .forms import KINDS, SCHEMAS
from .management import render
from .records import IMMUTABLE, SCALES, change_file
from .sources.shopify import connect as shopify_connect, status as shopify_status

UI = Path(__file__).with_name("ui")


def _files(act, out):
    links = {}
    if out:
        for label, path in (("dashboard",act.work / "dashboard.html"), ("artist", act.root / "artist-update.html")):
            if path.is_file() and not path.is_symlink():
                links[label] = quote(os.path.relpath(path.resolve(), Path(out).parent.resolve()),safe="/-._")
    return links


def payload(acts, *, out=None, stamp=None, demo=False, library=None):
    stamp = time.time() if stamp is None else stamp
    data = []
    for act in acts:
        s = snapshot(act,stamp=stamp)
        s["links"] = _files(act,out)
        if s["records"]["bulletin"]:
            s["draft_preview"] = portal.preview_drafts(act,expected=s["revision"])
        s["royalties"] = royalties.recent(act)
        s["shopify"] = shopify_status(act, look=not demo)
        data.append(s)
    return {"version":1, "built":int(stamp), "demo":demo, "acts":data, "buckets":BUCKETS,"vault":library,
            "schemas":{k:{key:asdict(f) for key,f in fields.items()} for k,fields in SCHEMAS.items()},
            "scales":SCALES, "kinds":KINDS, "immutable":sorted(IMMUTABLE)}


def build(acts, *, out=None, stamp=None, demo=False, library=None):
    css = "\n".join((UI / name).read_text(encoding="utf-8") for name in ("desk.css","workflows.css"))
    js = (UI / "desk.js").read_text(encoding="utf-8")
    js = js.replace("  /* Workflow screens */", (UI / "workflows.js").read_text(encoding="utf-8"))
    data = render(payload(acts,out=out,stamp=stamp,demo=demo,library=library))
    data = data.replace("&",r"\u0026").replace("<",r"\u003c").replace(">",r"\u003e")
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    csp = (f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; "
           "frame-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; connect-src 'none'; object-src 'none'")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><meta name="robots" content="noindex,nofollow">
<title>Florra · Manager desk</title><style>{css}</style></head>
<body><a class="skip" href="#main">Skip to workspace</a><div id="shell"></div>
<dialog id="drawer" aria-labelledby="dialog-title"></dialog>
<div id="toast" role="status" aria-live="polite"></div>
<noscript>Open with JavaScript enabled to use the desk, or run python3 -m mimh brief.</noscript>
<script type="application/json" id="dataset">{data}</script><script>{js}</script></body></html>"""


def prepare(acts, demo, single):
    if not acts:
        return None
    try:
        report=vault.sync(acts,demo=demo,single=single)
        return vault.desk_data(report)
    except (ValueError, OSError) as err:
        return {"error":str(err),"entries":[]}


def write(acts, out, *, demo=False, single=False, library=None):
    # A roster snapshot can contain private terms for every client. Keep it outside
    # artist workspaces and never reuse an artist-update path.
    base=acts[0].root.parent if acts else acts_dir()
    check_export(out, base=base, act=acts[0] if single and len(acts)==1 else None)
    if acts and not demo:
        demo=vault.is_demo(acts[0].root.parent)
    if library is None:
        library=prepare(acts,demo,single)
    return write_private(out,build(acts,out=out,demo=demo,library=library),suffix=".html")


def register(sub):
    cmd = sub.add_parser("desk", help="build the roster desk or use --edit for local entry")
    cmd.add_argument("--edit",action="store_true",help="open an isolated offline Chromium window")
    cmd.add_argument("--out",type=Path,help="save a portable HTML snapshot here")
    cmd.add_argument("--by",default="local operator",help="who is making entries in edit mode")


def run(args):
    from .dashboard import write as dashboard
    acts = [Act.load(args.act)] if args.act else Act.all()
    dest = args.out or (acts[0].root / "desk.html" if args.act else acts_dir() / "roster.html")
    for act in acts:
        dashboard(act)
    if args.edit:
        return edit(acts,dest,by=args.by,single=bool(args.act),demo=vault.is_demo(acts_dir()))
    print(write(acts,dest,single=bool(args.act)))
    return 0


def _trusted_source(source, page):
    return source["page"] == page and source["frame"] == page.main_frame and page.url == "about:blank"


def open_editor(page, acts, out, *, by="local operator", demo=False, single=False):
    """No HTTP server. Only this blank main frame can submit a validated, act-scoped change."""
    from .dashboard import write as dashboard
    chosen = {a.slug:a for a in acts}
    def refresh():
        library=prepare(acts,demo,single)
        if out:
            write(acts,out,demo=demo,single=single,library=library)
        return library

    def add_profile(source,doc):
        if not _trusted_source(source,page) or single or demo:
            return {"error":"Open the private roster editor for intake"}
        saved=False
        try:
            base=acts[0].root.parent if acts else acts_dir()
            if {a.slug for a in Act.all(base)}!=set(chosen):
                raise ValueError("The roster changed. Reopen it before adding another profile.")
            a=local_profile(base,doc)
            saved=True
            acts.append(a)
            chosen[a.slug]=a
            dashboard(a)
            library=refresh()
            result=json.loads(render(snapshot(a)))
            result["royalties"]=[]
            return {"ok":True,"act":result,"vault":library}
        except (ValueError,TypeError,OSError,KeyError,sqlite3.Error) as exc:
            return {"error":str(exc),"saved":saved}

    def capture_note(source, doc):
        if not _trusted_source(source,page) or not isinstance(doc,dict):
            return {"error":"Reopen the local editor."}
        slug=doc.get("act")
        if not isinstance(slug,str) or slug not in chosen:
            return {"error":"Choose an artist open in this window"}
        saved=False
        try:
            if doc.get("kind") not in vault.NOTE_TYPES or not isinstance(doc.get("kind"),str):
                raise ValueError("Choose a note type")
            report=vault.sync(acts,demo=demo,single=single)
            target=vault.capture(chosen[slug],doc["title"],doc["body"],kind=doc["kind"],
                                 day=doc["day"],prepared=report,demo=demo)
            saved=True
            return {"ok":True,"name":target.stem,"vault":refresh()}
        except (KeyError,ValueError,TypeError,OSError,sqlite3.Error) as err:
            return {"error":str(err),"saved":saved}

    def inspect_statement(source, doc):
        if not _trusted_source(source,page) or not isinstance(doc,dict):
            return {"error":"Reopen the local editor"}
        slug = doc.get("act")
        if not isinstance(slug,str) or slug not in chosen:
            return {"error":"Select one open artist"}
        try:
            act = chosen[slug]
            report = royalties.reconcile(act,doc["text"],catalog=doc.get("catalog"),
                                         expected=doc.get("expected") or [])
            if doc.get("save"):
                if report["id"] != doc["save"]:
                    raise ValueError("The catalog or statement changed. Recheck the preview.")
                royalties.save(act,report)
                return {"ok":True,"recent":royalties.recent(act),"vault":refresh()}
            return {"ok":True,"report":report}
        except (KeyError,ValueError,TypeError,AttributeError,OSError,sqlite3.Error) as exc:
            return {"error":str(exc)}

    def workflow_action(source, doc):
        from . import intake, portal
        if not _trusted_source(source,page) or not isinstance(doc,dict):
            return {"error":"Reopen the offline editor."}
        slug = doc.get("act")
        if not isinstance(slug,str) or slug not in chosen:
            return {"error":"Choose one open artist."}
        act = chosen[slug]
        saved = False
        try:
            if doc.get("mode") == "portal":
                if type(doc.get("revision")) is not int or doc.get("day") != snapshot(act,journal=False)["today"]:
                    raise ValueError("Refresh and check the portal again before exporting.")
                path = portal.write(act,expected=doc["revision"])
                return {"path":str(path)}
            report = intake.import_data(act,doc,by)
            if not report.get("saved"):
                return {"preview":report}
            saved = True
            dashboard(act)
            library=refresh()
            result=json.loads(render(snapshot(act)))
            result["royalties"]=royalties.recent(act)
            if result["records"]["bulletin"]:
                result["draft_preview"]=portal.preview_drafts(act,expected=result["revision"])
            return {"ok":True,"act":result,"vault":library}
        except (ValueError,TypeError,KeyError,OSError,sqlite3.Error,RecursionError,OverflowError) as exc:
            return {"error":str(exc),"saved":saved}

    def commit(source, doc):
        if not _trusted_source(source,page) or not isinstance(doc,dict):
            return {"error":"Reload the local editor."}
        slug = doc.get("act")
        if not isinstance(slug,str) or slug not in chosen:
            return {"error":"This artist is not open in the editor."}
        act = chosen[slug]
        saved = False
        try:
            if doc.get("format") == "mimh-operation-1":
                from .operations import complete
                complete(act,doc,by=by)
            else:
                change_file(act,doc,by=by,commit=True)
            saved = True
            dashboard(act)
            library=refresh()
            result=json.loads(render(snapshot(act)))
            result["royalties"]=royalties.recent(act)
            if result["records"]["bulletin"]:
                result["draft_preview"]=portal.preview_drafts(act,expected=result["revision"])
            return {"ok":True,"act":result,"vault":library}
        except (ValueError,TypeError,KeyError,OSError,sqlite3.Error) as exc:
            return {"error":str(exc),"saved":saved}
    def connect_shopify(source, doc):
        """The person's own store and token, typed into the editor. The token goes to the Keychain only:
        it is never written to a file, logged or sent back to the page."""
        if not _trusted_source(source,page) or demo or not isinstance(doc,dict):
            return {"error":"Open the private local editor to connect Shopify."}
        slug=doc.get("act")
        if not isinstance(slug,str) or slug not in chosen:
            return {"error":"Choose an artist open in this window."}
        shop,token=doc.get("shop"),doc.get("token")
        if not isinstance(shop,str) or not isinstance(token,str):
            return {"error":"Enter the store address and the token."}
        act=chosen[slug]
        try:
            res=shopify_connect(act,shop,token)
        except (ValueError,OSError) as exc:
            return {"error":str(exc)}
        finally:
            token=doc["token"]=""
        dashboard(act)
        refresh()
        who=f" ({res['name']})" if res["name"] else ""
        if res["stored"]:
            message=f"Shopify connected · {res['shop']}{who}. The token is in this Mac's Keychain."
        else:
            message=(f"Store saved · {res['shop']}. This computer has no Keychain, so set {res['env']} "
                     "in your environment to finish.")
        return {"ok":True,"shopify":shopify_status(act),"message":message}
    if not demo:
        page.expose_binding("connectShopify",connect_shopify)
    if not single and not demo:
        page.expose_binding("createPrivateProfile",add_profile)
    page.expose_binding("captureVaultNote",capture_note)
    page.expose_binding("reviewRoyaltyStatement",inspect_statement)
    page.expose_binding("saveManagementChange",commit)
    page.expose_binding("reviewWorkflow",workflow_action)
    page.set_content(build(acts,demo=demo,library=prepare(acts,demo,single)),wait_until="domcontentloaded")


def edit(acts, out, *, by="local operator", demo=False, single=False):
    try:
        from playwright.sync_api import sync_playwright, Error
    except ImportError:
        raise ValueError('Install the optional editor with pip install -e ".[browser]" and python -m playwright install chromium') from None
    write(acts,out,demo=demo,single=single)
    print(f"Opening local editor. Close its window to exit. Snapshot · {out}",flush=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(offline=True,accept_downloads=False,no_viewport=True,service_workers="block")
            context.route("**/*",lambda route:route.abort())
            page = context.new_page()
            open_editor(page,acts,out,by=by,demo=demo,single=single)
            page.wait_for_event("close",timeout=0)
            browser.close()
    except Error as exc:
        if "Target page, context or browser has been closed" not in str(exc):
            raise ValueError(f"Could not open Chromium. Run python -m playwright install chromium. {exc}") from exc
    return 0
