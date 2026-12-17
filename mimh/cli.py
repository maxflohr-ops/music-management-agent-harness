"""mimh: the Music Management Agent Harness command line."""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from pathlib import Path

from . import exports, management, royalties, ticket_review, vault, workflows
from .act import ROLES, Act, acts_dir, new_act
from .dream import dream
from .log import EventLog, list_runs
from .loop import Agent
from .store import LocalStore, format_call


def _letter(ans: str, options: list) -> str:
    a = ans.strip()
    if not a:
        raise ValueError("an answer is required")
    if a[:1].lower() in "abcd" and (len(a) == 1 or not a[1].isalpha()):
        i = "abcd".index(a[0].lower())
        if i < len(options):
            return f"{a[0].lower()}) {options[i]}" + a[1:]
    return a


def main(argv=None) -> int:
    try:
        return _main(argv)
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        print(f"mimh · {exc}", file=sys.stderr)
        return 2


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mimh", description="Music Management Agent Harness: agents that prove their work.")
    ap.add_argument("-w", "--workspace", default=".", help="plain workspace for a run with no act")
    ap.add_argument("-a", "--act", help="the act (acts/<slug>): its rules, agents, data and records")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="start a task")
    r.add_argument("task")
    r.add_argument("--as", dest="persona", choices=list(ROLES), help="which agent: marketing, chief or royalty")
    r.add_argument("--verify", help="command that must exit 0 before done is accepted")
    r.add_argument("--setup", help="sandbox boot command, runs in parallel with the first model call")
    r.add_argument("--max-turns", type=int, default=60)
    r.add_argument("--model", default="claude-opus-5-5")
    r.add_argument("--network", action="store_true", help="allow network inside the sandbox")
    r.add_argument("--budget", type=float, default=5.0, help="stop the run once it has cost this many US dollars")
    web = r.add_mutually_exclusive_group()
    web.add_argument("--web", action="store_true", help="opt into web_search, web_fetch and public browsing for this run")
    web.add_argument("--no-web", dest="web", action="store_false", help="keep web tools off (default)")
    r.set_defaults(web=False)
    r.add_argument("--allow-repeat", action="store_true", help="run even if the same task is open, waiting or recent")
    rs = sub.add_parser("resume", help="pick a run back up from its log")
    rs.add_argument("run_id", nargs="?")
    sub.add_parser("waiting", help="everything waiting on the decider (the approvals batch, for an act)")
    dc = sub.add_parser("decide", help="answer a waiting run directly")
    dc.add_argument("run_id")
    dc.add_argument("answer")
    sub.add_parser("sync", help="resume runs whose decisions were recorded in the approvals queue")
    d = sub.add_parser("dream", help="turn recent logs into memory, skills and proposed gotchas")
    d.add_argument("--dry-run", action="store_true")
    sub.add_parser("runs", help="list runs and outcomes")
    rp = sub.add_parser("report", help="cost report")
    rp.add_argument("--days", type=int, default=7)
    p = sub.add_parser("promote", help="move a proposed skill live")
    p.add_argument("name")

    an = sub.add_parser("act", help="set up a new act")
    an.add_argument("action", choices=["new"])
    an.add_argument("slug")
    an.add_argument("--name", required=True, help="the artist, band or label name")
    an.add_argument("--decider", required=True, help="who says yes: usually the manager")
    an.add_argument("--email", default="")
    an.add_argument("--type", dest="talent", choices=["artist","creator","group"],default="artist")
    refresh = sub.add_parser("refresh", help="one roster pass over enabled artists, without models by default")
    refresh.add_argument("--youtube", action="store_true", help="only configured YouTube watches")
    refresh.add_argument("--with-agents", action="store_true", help="allow cloud model runs for fresh signals and, on daily passes, calls and resumes")
    sub.add_parser("acts", help="every act: spend against cap, waiting items")
    sub.add_parser("batch", help="the approvals batch for the decider (written as a draft, never sent)")
    aw = sub.add_parser("answer", help="record the decider's answer to one batch item")
    aw.add_argument("item")
    aw.add_argument("answer")
    aw.add_argument("--by", default="")
    aw.add_argument("--resume",action="store_true",help="resume an applicable paused cloud run now (may incur model charges)")

    pl = sub.add_parser("pull", help="pull the configured sources: Chartex, Soundcharts, Shopify, YouTube, and the "
                                     "Spotify for Artists, Apple Music for Artists and fan page CSVs")
    pl.add_argument("--only", nargs="+")
    pl.add_argument("--no-calls",action="store_true",help="skip meeting import for this pull")
    pl.add_argument("--react", action="store_true", help="on a new sound spike, start a marketing run to draft today's post")
    db = sub.add_parser("dashboard", help="write the private team dashboard (one act with -a, the roster without)")
    db.add_argument("--out")
    th = sub.add_parser("thread", help="turn a call transcript into an action thread")
    th.add_argument("transcript")
    th.add_argument("--budget", type=float, default=2.0)
    ac = sub.add_parser("actions", help="open actions from call threads; close one with --done <id> --evidence ...")
    mode = ac.add_mutually_exclusive_group()
    mode.add_argument("--done")
    mode.add_argument("--confirm", help="confirm the date or owner of an open action")
    ac.add_argument("--due", default="")
    ac.add_argument("--owner", default="")
    ac.add_argument("--evidence", default="")
    ck = sub.add_parser("checkin", help="the artist check-in text: questions, then --pick a,b,c,d")
    ck.add_argument("--pick")
    ck.add_argument("--add", default="", help="a line of your own")
    ck.add_argument("--sign", default="")
    rl = sub.add_parser("release", help="release war room: the board, or tick <title> <step> --evidence ...")
    rl.add_argument("action", nargs="?", choices=["board", "tick"], default="board")
    rl.add_argument("title", nargs="?")
    rl.add_argument("step", nargs="?")
    rl.add_argument("--evidence", default="")
    cl = sub.add_parser("calls", help="meeting transcripts: scan a folder into acts, list, or search")
    cl.add_argument("action", nargs="?", choices=["scan", "list", "search"], default="list")
    cl.add_argument("query", nargs="?", default="")
    cl.add_argument("--folder", help="a shared transcripts folder, split across acts by their calls.match words")
    cl.add_argument("--since", default="", help="only calls on or after YYYY-MM-DD")
    cl.add_argument("--thread", action="store_true", help="have the chief of staff thread each new call")
    mc = sub.add_parser("metacheck", help="check a catalog CSV before delivery (ISRC, ISWC, splits)")
    mc.add_argument("csv")
    sh = sub.add_parser("show", help="shows: list, add <city> <date>, count <id> <sold>, resolve <id> <sold> --date DAY --evidence ..., tick <id> <step> --evidence ...")
    sh.add_argument("action", nargs="?", choices=["list", "add", "count", "tick", "resolve"], default="list")
    sh.add_argument("args", nargs="*")
    sh.add_argument("--venue", default="")
    sh.add_argument("--cap", type=int)
    sh.add_argument("--tickets", default="", help="the public ticket link")
    sh.add_argument("--date", help="date of the count (default today)")
    sh.add_argument("--source", default="", help="where the count came from, e.g. 'promoter email 12/10'")
    sh.add_argument("--evidence", default="")
    sh.add_argument("--by", default="", help="manager confirming a disputed ticket count")
    tv = sub.add_parser("travel", help="travel legs: list, add <date> <leg> [--mode --detail], book <id> --evidence ...")
    tv.add_argument("action", nargs="?", choices=["list", "add", "book"], default="list")
    tv.add_argument("args", nargs="*")
    tv.add_argument("--mode", default="flight")
    tv.add_argument("--detail", default="")
    tv.add_argument("--evidence", default="")
    pp = sub.add_parser("people", help="key people: list, or touch <person> [--org --every N --note]")
    pp.add_argument("action", nargs="?", choices=["list", "touch"], default="list")
    pp.add_argument("person", nargs="?")
    pp.add_argument("--org", default="")
    pp.add_argument("--every", type=int, help="contact cadence in days")
    pp.add_argument("--note", default="")
    mo = sub.add_parser("money", help="money owed in: list, add <entry> <who> <amount> [--currency --stage], stage <id> <stage>")
    mo.add_argument("action", nargs="?", choices=["list", "add", "stage"], default="list")
    mo.add_argument("args", nargs="*")
    mo.add_argument("--currency", default="USD")
    mo.add_argument("--stage", default="invoiced")
    mo.add_argument("--evidence", default="")
    for field in ("due", "reference", "rate", "excluded", "deal"):
        mo.add_argument("--" + field, default="")
    fp = sub.add_parser("fanpages", help="fan page tracker: list, add <@handle> --platform P [--email E --source S], "
                                         "or under18 <@handle>")
    fp.add_argument("action", nargs="?", choices=["list", "add", "under18"], default="list")
    fp.add_argument("handle", nargs="?")
    fp.add_argument("--platform", default="", help="TikTok or Instagram")
    fp.add_argument("--email", default="")
    fp.add_argument("--source", default="", help="where you read the email, like a bio link")
    fp.add_argument("--country", default="")
    fp.add_argument("--followers", default="")
    fp.add_argument("--median-views", dest="median_views", default="")
    management.register(sub)
    for module in workflows.COMMANDS.values():
        module.register(sub)
    exports.register(sub)
    royalties.register(sub)
    vault.register(sub)
    ticket_review.register(sub)
    from . import imessage, accounting
    imessage.register(sub)
    from . import sendblue, android
    sendblue.register(sub)
    android.register(sub)
    accounting.register(sub)
    from . import desk
    desk.register(sub)
    from . import routing
    routing.register(sub)
    from . import bounty, outreach, send
    outreach.register(sub)
    bounty.register(sub)
    send.register(sub)
    sk = sub.add_parser("skills", help="the desks' playbooks: list [--as role] | show <name> [file] | check")
    sk.add_argument("action", nargs="?", choices=["list", "show", "check"], default="list")
    sk.add_argument("name", nargs="?")
    sk.add_argument("file", nargs="?")
    sk.add_argument("--as", dest="as_role", choices=list(ROLES))
    br = sub.add_parser("brief", help="rank open items for one artist or the whole roster")
    br.add_argument("--days", type=int, help="dated work within N days, plus all urgent items")
    br.add_argument("--owner", default="")
    br.add_argument("--area", default="")
    br.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)

    # ---- commands that need no act --------------------------------------------------
    if a.cmd == "act":
        x = new_act(a.slug, a.name, a.decider, a.email, talent=a.talent)
        print(f"act {x.slug} ready at {x.root}\nnext: answer {x.root / 'INTAKE.md'} in act.json, then `mimh -a {x.slug} pull`")
        return 0
    if a.cmd in {"vault","note"}:
        return vault.run(a)
    if a.cmd == "models":
        act_models = {}
        if a.act:
            x = Act.load(a.act)
            act_models = json.loads((x.root / "act.json").read_text()).get("models") or {}
        return routing.run(a, act_models)
    if a.cmd == "refresh":
        from .refresh import run as refresh_roster
        return refresh_roster(a,main)
    if a.cmd == "acts":
        from .report import month_spend
        rows = Act.all()
        if not rows:
            print("no acts yet: mimh act new <slug> --name ... --decider ..."); return 0
        for x in rows:
            spent = month_spend(x.home) if (x.home / "runs").exists() else 0.0
            waiting = len(LocalStore(x.home, x).approvals()) if x.home.exists() else 0
            print(f"{x.slug:<22} {x.act[:28]:<28} ${spent:>7.2f} of ${x.budget.get('per_month', 0):<7.2f} "
                  f"{waiting} waiting on {x.decider}")
        return 0
    if a.cmd == "metacheck":
        from .desks import metacheck
        res = metacheck(Path(a.csv).read_text(errors="replace"))
        for pr in res["problems"]:
            print(f"{pr['level']:<5} row {pr['row']:<3} {pr['title'][:40]:<40} {pr['issue']}")
        print(f"{res['songs']} songs: {res['verdict']} ({res['warns']} warnings)")
        return 0 if not res["blocks"] else 2
    if a.cmd == "calls" and (a.action == "scan"):
        from .calls import scan
        from .threads import THREAD_TASK, render
        acts = [Act.load(a.act)] if a.act else Act.all()
        res = scan(acts, Path(a.folder).expanduser() if a.folder else None, a.since)
        for x in acts:
            for name in res["imported"][x.slug]:
                print(f"{x.slug}: transcripts/{name}")
                if a.thread:
                    Agent(x.work, act=x, persona="chief", trigger="Transcript", web=False,
                          budget=min(2.0, float(x.budget.get("per_run", 2.0)))).run(
                        THREAD_TASK.format(name=name, stem=name[:-4], act=x.act))
                    print(f"  thread: {render(x, name)}")
        for f, slugs in res["ambiguous"]:
            print(f"ambiguous (held for private review, matches {', '.join(slugs)}): {f}")
        for f in res["unrouted"]:
            print(f"unrouted (no act's calls.match fits): {f}")
        for f, why in res["skipped"]:
            print(f"skipped {f}: {why}")
        print(f"{sum(len(v) for v in res['imported'].values())} new calls")
        return 0
    if a.cmd == "desk":
        return desk.run(a)
    if a.cmd == "accounting":
        return accounting.run(a)
    if a.cmd in ("ledger","calendar","artist-update"):
        return exports.run(a)
    if a.cmd == "brief":
        from .briefing import queue, describe
        if a.days is not None and a.days < 0:
            raise ValueError("--days cannot be negative")
        rows = queue([Act.load(a.act)] if a.act else Act.all(), days=a.days, area=a.area, owner=a.owner)
        print(management.render(rows) if a.json else ("\n\n".join(map(describe, rows)) or "No matching items."))
        return 0
    if a.cmd == "skills":
        return _skills(a, set(sub.choices), Act.load(a.act) if a.act else None)
    if a.cmd == "dashboard" and not a.act:
        from .dashboard import roster, write
        acts = Act.all()
        for x in acts:
            write(x)
        out = roster(acts, Path(a.out) if a.out else acts_dir() / "roster.html")
        print(f"roster: {out}  ({len(acts)} act dashboards refreshed)"); return 0

    act = Act.load(a.act) if a.act else None
    ws = act.work if act else Path(a.workspace).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    home = ws / ".mimh"

    def need_act(cmd: str) -> bool:
        if not act:
            print(f"{cmd} needs an act: mimh -a <slug> {cmd}")
        return act is None

    if a.cmd in workflows.COMMANDS:
        return 1 if need_act(a.cmd) else workflows.COMMANDS[a.cmd].run(act,a)
    if a.cmd == "royalties":
        return 1 if need_act(a.cmd) else royalties.run(act,a)
    if a.cmd in ("show-brief","handoff"):
        return 1 if need_act(a.cmd) else ticket_review.run(act,a)
    if a.cmd in ("imessage", "line"):
        return 1 if need_act(a.cmd) else imessage.run(act,a)
    if a.cmd == "sendblue":
        if a.action == "login":
            return sendblue.run(None, a)
        return 1 if need_act(a.cmd) else sendblue.run(act,a)
    if a.cmd == "android":
        if a.action == "login" or (a.action == "check" and not a.code):
            return android.run(act, a)   # the phone itself, not an act
        return 1 if need_act(a.cmd) else android.run(act,a)
    if a.cmd in management.COMMANDS:
        return 1 if need_act(a.cmd) else management.run(act, a)
    if a.cmd in ("ugc", "bounty", "send"):
        return 1 if need_act(a.cmd) else {"ugc": outreach, "bounty": bounty, "send": send}[a.cmd].run(act, a)
    if act and a.cmd in ("run", "thread"):
        from .report import month_spend
        cap = float(act.budget.get("per_month", 0) or 0)
        if cap and (home / "runs").exists() and month_spend(home) >= cap:
            print(f"{act.act} hit its ${cap:.2f} monthly cap. No new runs until the 1st, "
                  "or raise budget.per_month in act.json."); return 2
        a.budget = min(a.budget, float(act.budget.get("per_run", a.budget)))

    if a.cmd in ("waiting", "sync", "report", "runs", "run"):
        from .guard import sweep_waiting
        for rid in sweep_waiting(home):
            print(f"cleared stale waiting file for {rid} (answered or ended)", file=sys.stderr)

    if a.cmd == "run" and not a.allow_repeat:
        from .guard import find_repeat, fingerprint
        hit = find_repeat(home, fingerprint(a.task, a.persona, act.slug if act else None))
        if hit:
            msg = (f"duplicate: not started. The same task is run {hit['run']}, and {hit['why']}. "
                   "Answer or reopen that run, or pass --allow-repeat.")
            print(msg)
            LocalStore(home, act or Act.plain(ws)).log_run(
                run_id=f"dup-of-{hit['run']}", task=a.task, status="duplicate", summary=msg, evidence="",
                records=[], trigger="Manual", call=None, gotcha=False)
            return 3

    out = None
    if a.cmd == "run":
        agent = Agent(ws, verify_cmd=a.verify, setup_cmd=a.setup, max_turns=a.max_turns, act=act, model=a.model,
                      allow_network=a.network, persona=a.persona, web=a.web, budget=a.budget)
        print(f"run {agent.log.run_id}", file=sys.stderr)
        out = agent.run(a.task)
    elif a.cmd == "resume":
        rid = a.run_id
        if not rid:
            open_runs = [p.stem for p in list_runs(home / "runs") if not EventLog(p.parent, p.stem).replay().finished]
            if not open_runs:
                print("no unfinished runs"); return 0
            rid = open_runs[-1]
        out = Agent(ws, run_id=rid, act=act).resume()
    elif a.cmd in ("waiting", "batch") and act:
        import time as _t
        st = LocalStore(home, act)
        text = st.batch()
        print(text)
        if a.cmd == "batch":
            d = ws / "reports"
            d.mkdir(exist_ok=True)
            path = d / f"approvals-{_t.strftime('%Y-%m-%d')}.md"
            path.write_text(text)
            if st.approvals() and act.decider_email:
                st.outbox("email_draft", run_id="batch", persona="approvals", to=act.decider_email,
                          subject=f"{act.act}: {len(st.approvals())} waiting on you", body=text,
                          source="act.json decider_email", note="a person sends this; agents never send")
            print(f"batch: {path}", file=sys.stderr)
        return 0
    elif a.cmd == "batch":
        need_act("batch"); return 1
    elif a.cmd == "answer":
        if need_act("answer"):
            return 1
        st = LocalStore(home, act)
        hit = st.record_answer(a.item, a.answer, by=a.by or f"{act.decider}, at the command line")
        print(f"{a.item}: {hit['status']} ({hit['answer']})")
        if hit.get("workflow")==ticket_review.WORKFLOW:
            if hit.get("draft"):
                print(f"Separate draft · {hit['draft']}. Check its approval status before manual use.")
            print("Decision recorded locally. Nothing sent or scheduled.")
            return 0
        if hit["kind"] != "decision":
            if hit["status"] == "approved" and hit["kind"] in ("email_draft", "bounty"):
                print(f"approved. `mimh -a {act.slug} send {a.item}` sends it when that channel is on, or "
                      "writes it out for a person. No agent does.")
            elif hit["status"] == "approved":
                print("approved. A person posts or sends it now; no agent does.")
            return 0
        if not a.resume:
            print("Saved locally. Use sync to continue paused cloud runs when ready.")
            return 0
        res = Agent(ws, run_id=hit["run"], act=act, trigger="Chained").decide(
            hit["answer"], via=f"{act.name('approvals')} (item {a.item})", when=hit["decided_at"])
        st.mark_resumed(hit["run"])
        print(f"{hit['run']}: {res or 'paused again or unfinished, see runs'}")
        return 0
    elif a.cmd == "waiting":
        found = False
        for path in list_runs(home / "runs"):
            rp = EventLog(path.parent, path.stem).replay()
            if rp.waiting and not rp.finished:
                found = True
                print(format_call(rp.waiting, path.stem, "you") + "\n")
        if not found:
            print("Nothing is waiting on you.")
        return 0
    elif a.cmd == "decide":
        rp = EventLog(home / "runs", a.run_id).replay()
        ans = _letter(a.answer, (rp.waiting or {}).get("options", []))
        out = Agent(ws, run_id=a.run_id, trigger="Chained", act=act).decide(ans, via="the mimh command line")
    elif a.cmd == "sync":
        if need_act("sync"):
            return 1
        st = LocalStore(home, act)
        waiting = [p.stem for p in list_runs(home / "runs")
                   if (lambda rp: rp.waiting and not rp.finished)(EventLog(p.parent, p.stem).replay())]
        for rid, dd in st.decisions(waiting).items():
            res = Agent(ws, run_id=rid, act=act, trigger="Chained").decide(
                dd["answer"], via=f"{act.name('approvals')} (item {dd['record']})", when=dd["when"])
            st.mark_resumed(rid)
            print(f"{rid}: {res or 'paused or unfinished'}")
        return 0
    elif a.cmd == "dream":
        print(json.dumps(dream(home, dry_run=a.dry_run, store=LocalStore(home, act or Act.plain(ws)), act=act), indent=2))
        return 0
    elif a.cmd == "runs":
        from .brain import cost_of
        for path in list_runs(home / "runs"):
            log = EventLog(path.parent, path.stem)
            rp = log.replay()
            status = next((e.get("status") for e in reversed(log.events()) if e["kind"] == "run_end"),
                          "waiting" if rp.waiting else "open")
            print(f"{path.stem}  {status:<16} turns={rp.turns:<3} ${cost_of(rp.usage):<6.2f} {rp.task[:60]}")
        return 0
    elif a.cmd == "report":
        from .report import month_spend, write_report
        path, line = write_report(home, a.days, title=act.act if act else "Music Management Agent Harness")
        if act:
            line += f"; month to date ${month_spend(home):.2f} of ${float(act.budget.get('per_month', 0)):.2f} cap"
        print(line); print(f"report: {path}"); return 0
    elif a.cmd == "promote":
        from .context import builtin_names
        if a.name in builtin_names():
            print(f"{a.name} is a built-in skill's name. Rename the proposed skill first"); return 1
        src = home / "skills" / "_proposed" / a.name
        if not src.exists():
            print(f"no proposed skill {a.name}"); return 1
        shutil.move(str(src), str(home / "skills" / a.name)); print(f"promoted {a.name}"); return 0

    # ---- act desks -------------------------------------------------------------------
    elif a.cmd == "pull":
        if need_act("pull"):
            return 1
        import time
        from .sources import SOURCES, pull, signal_board
        from .records import local_day
        if a.only and set(a.only)-SOURCES.keys():
            raise ValueError("Choose --only from " + ", ".join(SOURCES))
        seen_p = act.home / "metrics" / "alerts_seen.json"
        seen = set(json.loads(seen_p.read_text())) if seen_p.exists() else set()
        snaps = pull(act, only=a.only)
        new = []
        for name, s in snaps.items():
            print(f"{s['label']:<26} {'ok' if s['ok'] else 'NOT READ: ' + str(s.get('error'))}"
                  + (f"  ({len(s['kpis'])} numbers, {len(s['tables'])} tables)" if s["ok"] else ""))
            for n in s.get("notes", []):
                print(f"  note: {n}")
            signals,_ = signal_board({name:s},local_day(act),time.time())
            for al in signals:
                key = f"{al.get('target_id', al['title'])}|{al['as_of']}"
                if key not in seen:
                    new.append(al)
                    seen.add(key)
        seen_p.parent.mkdir(parents=True, exist_ok=True)
        seen_p.write_text(json.dumps(sorted(seen)))
        st = LocalStore(act.home, act)
        for al in new:
            print(f"SPIKE: {al['title']}: {al['detail']}")
            st.outbox("notify", run_id="pull", persona=None, text=f"{act.act}: {al['title']}. {al['detail']}"[:190])
            if a.react and al.get("kind") in {"sound_spike","youtube_green","shazam_spike"}:
                task = (f"{al['title']} ({al['detail']}). Read read_metrics all, then queue ONE post for today that "
                        f"tests this observed signal, for {act.decider}'s approval. Do not infer its cause or predict virality.")
                Agent(act.work, act=act, persona="marketing", trigger="Spike", web=False,
                      budget=min(2.0, float(act.budget.get("per_run", 2.0)))).run(task)
        from .calls import scan
        from .threads import THREAD_TASK, render
        imported = [] if a.no_calls else scan([act])["imported"][act.slug]
        for name in imported:
            print(f"call: transcripts/{name}")
            if a.react:
                Agent(act.work, act=act, persona="chief", trigger="Transcript", web=False,
                      budget=min(2.0, float(act.budget.get("per_run", 2.0)))).run(
                    THREAD_TASK.format(name=name, stem=name[:-4], act=act.act))
                print(f"thread: {render(act, name)}")
        from .dashboard import write
        print(f"dashboard: {write(act)}")
        return 0
    elif a.cmd == "dashboard":
        from .dashboard import write
        print(f"dashboard: {write(act, Path(a.out) if a.out else None)}"); return 0
    elif a.cmd == "thread":
        if need_act("thread"):
            return 1
        from .threads import THREAD_TASK, ingest, render
        name = ingest(act, Path(a.transcript))
        agent = Agent(act.work, act=act, persona="chief", budget=a.budget, trigger="Transcript", web=False)
        print(f"transcript: transcripts/{name}\nrun {agent.log.run_id}", file=sys.stderr)
        out = agent.run(THREAD_TASK.format(name=name, stem=name[:-4], act=act.act))
        print(f"thread: {render(act, name)}")
    elif a.cmd == "actions":
        if need_act("actions"):
            return 1
        from .threads import close_item, confirm_item, items
        if a.confirm:
            hit = confirm_item(act,a.confirm,due=a.due,owner=a.owner,evidence=a.evidence)
            print(f"{hit['id']} confirmed · {hit['owner']} · {hit.get('due') or 'undated'}")
            return 0
        if a.done:
            hit = close_item(act, a.done, a.evidence)
            print(f"{hit['id']} done: {hit['what']}"); return 0
        rows = [r for r in items(act) if r["kind"] == "action" and r["status"] == "open"]
        for r in rows:
            print(f"{r['id']}  {r['owner'][:16]:<16} {r.get('due') or '':<10} {r['what'][:70]}  [{r['transcript']}]"+ (" (confirm date)" if r.get("due_basis")=="confirm" else ""))
        print(f"{len(rows)} open"); return 0
    elif a.cmd == "calls":
        if need_act("calls"):
            return 1
        from .calls import index, search_text
        if a.action == "search":
            print(search_text(act, a.query)); return 0
        for r in index(act):
            print(f"{r['date']}  {r['title'][:40]:<40} {r['gist'][:70]}")
        return 0
    elif a.cmd == "checkin":
        if need_act("checkin"):
            return 1
        from .checkin import ask_text, compose
        if not a.pick:
            print(ask_text(act)); return 0
        res = compose(act, a.pick, a.add, a.sign)
        print(res["text"])
        print(f"\n({res['chars']} characters; draft saved, never sent: {res['file']})", file=sys.stderr)
        return 0
    elif a.cmd == "release":
        if need_act("release"):
            return 1
        from .desks import release_board, release_tick
        if a.action == "tick":
            release_tick(act, a.title, a.step, a.evidence)
            print(f"{a.title}: {a.step} done")
        for rel in release_board(act):
            print(f"\n{rel['title']} · {rel.get('date')} · {rel.get('days_to_go')} days to go")
            for s in rel.get("steps", []):
                print(f"  {s['status']:<9} {s['due']}  {s['key']:<14} {s['label']}")
        return 0
    elif a.cmd == "show":
        if a.action != "list" and len(a.args) != 2:
            raise ValueError("Show needs city and date, ID and count, or ID and step. See show --help.")
        if need_act("show"):
            return 1
        from .desks import advance_board, show_add, show_board, show_count, show_tick, tour_board
        if a.action == "add":
            row = show_add(act, a.args[0], a.args[1], a.venue, a.cap, a.tickets)
            print(f"show {row['id']} added: {row['city']} {row['date']}")
        elif a.action == "count":
            show_count(act, a.args[0], int(a.args[1]), a.cap, a.date, a.source)
            print(f"{a.args[0]}: {a.args[1]} sold recorded")
        elif a.action == "resolve":
            from .count_review import confirm
            proof = confirm(act, a.args[0], a.date, a.args[1], a.evidence, by=a.by or act.decider)
            print(f"{proof['id']} · confirmed {proof['sold']} on {proof['date']}. Original reports kept.")
        elif a.action == "tick":
            show_tick(act, a.args[0], a.args[1], a.evidence)
            print(f"{a.args[0]}: {a.args[1]} done")
        for adv in advance_board(act):
            left = [x["key"] for x in adv["steps"] if x["status"] != "done"]
            print(f"{adv['id']}  advance  {adv['date']}  {adv['city'][:24]:<24} open: {', '.join(left) or '-'}")
        for s in show_board(act):
            print(f"{s['id']}  {s['flag']:<8} {s['date']}  {s['city'][:24]:<24} close-out open: {', '.join(s['open']) or '-'}")
        for t in tour_board(act):     # ticket sales last
            for day in t["disputes"]:
                values = sorted({c["sold"] for c in t["counts"] if c["date"] == day})
                print(f"{t['id']} · disputed report {day} · {values}. Check the source, then use show resolve.")
            if t["count_date"] in t["disputes"]:
                t.update(sold=None, pct=None)
            pct = f"{t['pct']:.0%}" if t["pct"] is not None else "-"
            print(f"{t['id']}  tickets  {t['date']}  {t['city'][:24]:<24} {t['sold'] if t['sold'] is not None else '-'}"
                  f"/{t['cap'] or '-'} ({pct}) as of {t['count_date'] or '-'}")
        return 0
    elif a.cmd == "travel":
        if a.action != "list" and len(a.args) != (2 if a.action == "add" else 1):
            raise ValueError("Travel needs date and leg or a leg ID. See travel --help.")
        if need_act("travel"):
            return 1
        from .desks import travel, travel_add, travel_book
        if a.action == "add":
            row = travel_add(act, a.args[0], a.args[1], a.mode, a.detail)
            print(f"leg {row['id']} added")
        elif a.action == "book":
            travel_book(act, a.args[0], a.evidence)
            print(f"{a.args[0]} booked")
        for t in travel(act):
            print(f"{t['id']}  {t['status']:<8} {t['date']}  {t['mode']:<7} {t['leg']}")
        return 0
    elif a.cmd == "people":
        if need_act("people"):
            return 1
        from .desks import people_board, people_touch
        if a.action == "touch":
            people_touch(act, a.person, a.org, a.every, note=a.note)
        for p_ in people_board(act):
            print(f"{p_['flag']:<8} {p_['person'][:24]:<24} {p_.get('org', '')[:20]:<20} "
                  f"{(str(p_['days_since']) + 'd ago') if p_['days_since'] is not None else 'never':<9} every {p_.get('cadence_days')}d")
        return 0
    elif a.cmd == "fanpages":
        if need_act("fanpages"):
            return 1
        from .sources import fan_pages
        if a.action != "list" and not a.handle:
            raise ValueError("Name the page, like @harborlights.daily")
        if a.action == "add":
            fan_pages.add_page(act, a.handle, a.platform, a.email, a.source, a.country, a.followers, a.median_views)
        elif a.action == "under18":
            left = fan_pages.flag_under18(act, a.handle)
            print(f"{fan_pages.handle_key(a.handle)} is out of every list and its contact details were deleted, "
                  f"in pages.json and the exports in {fan_pages.FOLDER}/. Outreach refuses the handle and its address. "
                  f"Rebuild older copies: mimh -a {act.slug} dashboard, then mimh desk.")
            for name in left:
                print(f"Couldn't read {fan_pages.FOLDER}/{name}, so any address in it is still there. Delete it by hand.")
        data = fan_pages.read(act)
        for p_ in data["pages"]:
            mv = f"{int(p_['median_views']):,}" if p_.get("median_views") is not None else "–"
            status = {True: "active", False: "inactive", None: "unknown"}[p_["active"]]
            print(f"{p_['handle'][:28]:<28} {(p_.get('platform') or '–')[:10]:<10} median {mv:>9}  {status:<8} "
                  f"last post {p_.get('last_post') or '–':<10}  {'email' if p_.get('email') else '–'}")
        if data["excluded"]:
            print(f"{data['excluded']} flagged under 18, left out")
        if not data["pages"]:
            print(f"No fan pages yet. Put Chartex's Fan Pages CSV in {fan_pages.folder(act)}")
        return 0
    elif a.cmd == "money":
        if need_act("money"):
            return 1
        from .desks import money, money_add, money_stage
        if a.action == "add":
            if len(a.args) != 3:
                raise ValueError("Use money add ENTRY COUNTERPARTY AMOUNT")
            row = money_add(act, a.args[0], a.args[1], a.args[2], a.currency, a.stage, due=a.due,
                            evidence=a.evidence, reference=a.reference, rate=a.rate, excluded=a.excluded, deal=a.deal)
            print(f"{row['id']} added")
        elif a.action == "stage":
            if len(a.args) != 2:
                raise ValueError("Use money stage ID STAGE")
            money_stage(act, a.args[0], a.args[1], a.evidence)
            print(f"{a.args[0]} now {a.args[1]}")
        from .records import cash
        for m in money(act):
            print(f"{m['id']}  {m['stage']:<9} {cash(m['remaining'],m['currency'])} outstanding"
                  f" of {cash(m['gross'],m['currency'])}  {m['counterparty'][:20]:<20} {m['entry']}"
                  + (f" due {m['due']}" if m["due"] else ""))
        return 0

    print(out if out else "[no verified result: check `mimh runs` and the log]")
    return 0 if out else 1


def _skills(a, commands, act) -> int:
    """List, show or check the skills. Learned skills come from the act's (or the workspace's) .mimh folder."""
    from .context import Context, check
    from .loop import role_tool_names
    ws = act.work if act else Path(a.workspace).resolve()
    ctx = Context(ws, ws / ".mimh", role=a.as_role)
    if a.action == "check":
        tools = role_tool_names()
        every = set().union(*tools.values())
        problems = [p for s_ in ctx.all_skills().values() for p in check(s_, tools, every, commands)]
        for pr in problems:
            print(pr)
        for r in ROLES:
            idx = Context(ws, ws / ".mimh", role=r).index()
            print(f"{r}: {len(idx.splitlines())} skills in the index, {len(idx):,} characters per call")
        print("all skills pass" if not problems else f"{len(problems)} problem(s)")
        return 0 if not problems else 2
    if a.action == "show":
        if not a.name:
            print("show needs a skill name: mimh skills show <name> [file]"); return 1
        s_ = ctx.all_skills().get(a.name)
        if not s_:
            print(f"no skill {a.name!r}"); return 1
        ctx.role = (s_["roles"] or (None,))[0]
        print(ctx.load_skill(a.name, a.file)); return 0
    shown = ctx.skills() if a.as_role else ctx.all_skills()
    for n, s_ in shown.items():
        print(f"{n:<24} {s_['source']:<9} {', '.join(s_['roles']) or 'everyone':<20} {s_['description']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
