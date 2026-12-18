"""The private management dashboard: one self-contained HTML page per act, plus a roster page.

Tabs, the way a manager works a week: Overview, Schedule, Tour, Music, Fans & merch,
Outreach, Money & people, Packet. Everything comes from files the harness already keeps
(metrics snapshots, the approvals queue, call threads, releases, shows, travel, people,
money, the run ledger and spend), and every number says where it came from and when.
No server or remote scripts. Use artist-update for a separate, limited review copy.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import time
from datetime import date
from pathlib import Path

from .briefing import snapshot
from .exports import check_export, write_private
from .records import cash
from .desks import advance_board, people_board, release_board, show_board, travel
from .report import month_spend
from .sources import load, merch_by_city
from .store import LocalStore
from .threads import items as thread_items

E = html.escape
FONT = "'Helvetica Neue', Helvetica, Arial, sans-serif"

CSS = """
.viz-root{color-scheme:light;--bg:#ffffff;--fg:#000000;--mut:#5c5c5c;--line:#000000;--soft:#e6e6e6;
--series-1:#000000;--deemph:#9a9a9a;--good:#007a14;--warn:#9a5b00;--crit:#c42b2c;
font:15px/1.45 FONT;background:var(--bg);color:var(--fg);margin:0;-webkit-font-smoothing:antialiased}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--bg:#000000;
--fg:#ffffff;--mut:#a8a8a8;--line:#ffffff;--soft:#2a2a2a;--series-1:#ffffff;--deemph:#666666;--good:#3fbf55;--warn:#e0a020;--crit:#ff6b6b}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--bg:#000000;--fg:#ffffff;--mut:#a8a8a8;--line:#ffffff;
--soft:#2a2a2a;--series-1:#ffffff;--deemph:#666666;--good:#3fbf55;--warn:#e0a020;--crit:#ff6b6b}
.wrap{max-width:1280px;margin:0 auto;padding:0 32px 64px}
header.top{display:flex;justify-content:space-between;align-items:baseline;gap:16px;flex-wrap:wrap;padding:22px 0;border-bottom:1px solid var(--line)}
.brand{font-weight:700;font-size:14px}.sub{color:var(--mut);font-size:13px}
h1{font-size:72px;line-height:.95;letter-spacing:-.05em;margin:36px 0 18px;font-weight:700}
h2{font-size:15px;margin:0 0 12px;font-weight:700}
h3.sec{font-size:32px;letter-spacing:-.035em;line-height:1;margin:40px 0 16px;font-weight:700}
.links{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 18px}
.links a{border:1px solid var(--line);padding:7px 12px;text-decoration:none;color:var(--fg);font-size:13px;font-weight:600}
.links a:hover{background:var(--fg);color:var(--bg)}
.tabs{display:flex;flex-wrap:wrap;border-top:2px solid var(--line);border-bottom:1px solid var(--line);margin-bottom:28px;background:var(--bg)}
.tabs button{appearance:none;background:none;border:0;border-right:1px solid var(--soft);color:var(--fg);font:inherit;font-weight:600;font-size:14px;padding:13px 18px;cursor:pointer;min-height:44px}
.tabs button[aria-selected=true]{background:var(--fg);color:var(--bg)}
.tabs button:focus-visible{outline:2px solid var(--fg);outline-offset:-4px}
.grid{display:grid;gap:24px}.g4{grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}
.g2{grid-template-columns:repeat(auto-fill,minmax(420px,1fr))}
.card{border-top:2px solid var(--line);padding:14px 0 0;min-width:0;overflow-x:auto}
.tile .label{color:var(--mut);font-size:13px}.tile .value{font-size:40px;font-weight:700;letter-spacing:-.04em;line-height:1.05;margin:4px 0}
.tile .src{color:var(--mut);font-size:12px}
.hero .value{font-size:64px}
section.tab{display:none}section.tab.on{display:block}
section.tab > * + *{margin-top:28px}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;color:var(--mut);font-weight:600;font-size:12px;border-bottom:1px solid var(--line);padding:6px 8px 6px 0}
td{padding:8px 8px 8px 0;border-bottom:1px solid var(--soft);vertical-align:top}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.badge{display:inline-flex;align-items:center;gap:4px;font-size:12px;font-weight:700;padding:1px 7px;border:1px solid currentColor;white-space:nowrap}
.b-good{color:var(--good)}.b-warn{color:var(--warn)}.b-crit{color:var(--crit)}.b-mute{color:var(--mut)}
.alert{border-top:4px solid var(--fg)}
blockquote{margin:4px 0 0;padding-left:10px;border-left:2px solid var(--deemph);color:var(--mut);font-size:13px}
.chart{position:relative}.chart svg{display:block;width:100%;height:auto;overflow:visible}
.tip{position:absolute;pointer-events:none;background:var(--bg);border:1px solid var(--line);padding:4px 8px;font-size:12px;white-space:nowrap;display:none}
details summary{cursor:pointer;color:var(--mut);font-size:12px;margin-top:6px}
.empty{color:var(--mut);font-size:14px;padding:6px 0}
.bar{position:relative;height:8px;background:var(--soft);min-width:80px}.bar > i{position:absolute;inset:0 auto 0 0;background:var(--fg)}
.pct{display:flex;gap:8px;align-items:center}.pct span{font-variant-numeric:tabular-nums;font-size:12px;min-width:3em;text-align:right}
.cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));border-left:1px solid var(--soft);border-top:1px solid var(--soft)}
.cal .dow{font-size:12px;color:var(--mut);padding:6px;border-right:1px solid var(--soft);border-bottom:1px solid var(--line)}
.cal .day{min-height:92px;padding:6px;border-right:1px solid var(--soft);border-bottom:1px solid var(--soft);font-size:12px;min-width:0}
.cal .day.out{color:var(--deemph)}.cal .day.today{outline:2px solid var(--fg);outline-offset:-2px}
.cal .chip{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:3px;padding:1px 4px;border:1px solid var(--soft)}
.cal .chip.show,.cal .chip.release{background:var(--fg);color:var(--bg);border-color:var(--fg)}
.calbar{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:10px;flex-wrap:wrap}
.calbar button{appearance:none;background:none;border:1px solid var(--line);color:var(--fg);font:inherit;font-size:13px;font-weight:600;padding:8px 12px;cursor:pointer;min-height:36px}
.calbar strong{font-size:22px;letter-spacing:-.02em}
footer{margin-top:48px;padding-top:14px;border-top:1px solid var(--line);color:var(--mut);font-size:12px}
.wrap{overflow-wrap:anywhere}.headline{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}.quick{position:relative;z-index:1}.quick summary{font-size:15px;min-height:44px;line-height:44px;color:var(--fg);margin:0;font-weight:600}.quick .links{background:var(--bg);border:1px solid var(--line);padding:12px;position:absolute;right:0;flex-wrap:wrap;width:min(280px,75vw);top:100%}.quick .links a{flex-grow:1;font-size:15px;display:flex;align-items:center;min-height:32px;border:0;border-bottom:1px solid var(--soft)}.short{display:none}
header.top{border-color:var(--soft);padding:18px 0}
header.top .brand{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:17px;letter-spacing:-.03em}
header.top .private{font-size:14px;font-weight:500;align-self:center;color:var(--mut);letter-spacing:0}
h1{font-size:clamp(44px,6.8vw,72px);margin:30px 0 20px}
h2{font-size:18px;letter-spacing:-.025em}.tabs{border-color:var(--soft);border-width:1px;gap:2px;padding:8px 0}
.tabs button{border:0;border-radius:24px;min-height:46px;padding:11px 17px}
.tabs button:hover:not([aria-selected=true]){background:var(--soft)}
.tabs button:focus-visible,.cal button:focus-visible{outline:2px solid var(--warn);outline-offset:0}
.today-list{border-top:2px solid var(--fg);padding-top:14px}.today-list h2{font-size:23px;margin-bottom:4px}
.priority{display:grid;grid-template-columns:minmax(0,2fr) minmax(128px,1fr) auto;gap:16px;padding:13px 0;border-bottom:1px solid var(--soft);font-size:16px}
.priority strong{letter-spacing:-.024em}.priority span{font-size:14px;color:var(--mut)}.priority time{font-weight:600;font-size:14px}
.priority time.late{color:var(--crit)}
.alert{border-top:1px solid var(--line)}.alert .sub{font-size:14px}
.alert h2{font-size:16px}.alert h2 .badge{margin:0 4px 4px 0}
.card{overscroll-behavior-x:contain}td{min-width:4.8em;overflow-wrap:normal}a{color:inherit}
.cal button.day{font-family:inherit;background:transparent;text-align:left;color:inherit;cursor:pointer;appearance:none;border:0;border-right:1px solid var(--soft);border-bottom:1px solid var(--soft)}
.cal button.day:hover,.cal button.day[aria-pressed=true]{background:var(--soft)}
.calbar button{min-height:44px}.cal .chip{pointer-events:none}
#day-detail{padding:15px 0;line-height:1.55}#day-detail p{margin:3px 0}
@media (max-width:760px){
.wrap{padding:0 16px 48px}.g2{grid-template-columns:minmax(0,1fr)}
header.top{gap:4px;padding:14px 0}h1{margin:22px 0 16px}
.tabs{margin-bottom:22px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:0}.tabs button{font-size:clamp(13px,3.5vw,15px);min-height:48px;padding:9px 1px}.short{display:inline}.long{display:none}.headline h1{font-size:clamp(34px,10.7vw,52px)}
.priority{grid-template-columns:1fr auto;gap:2px 10px}.priority time{grid-column:2;grid-row:1}.priority span{grid-column:1/-1}
.cal .day{min-height:54px;box-sizing:border-box}.cal .chip{font-size:0;height:4px;padding:0;border:0;background:var(--mut);margin-top:2px}
.calbar span{display:flex;gap:3px}.calbar button{font-size:14px;padding-inline:10px}.calbar strong{font-size:19px;order:-1;width:100%}
.grid{gap:18px}.g4{grid-template-columns:repeat(2,minmax(0,1fr))}.tile .value,.hero .value{font-size:32px}
.tile .src{font-size:13px}.links a{min-height:30px;display:flex;align-items:center}
}
@media(max-width:640px){
.stack,.stack tbody,.stack tr{display:block}.stack thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
.stack tr{padding:10px 0;border-bottom:1px solid var(--soft)}
.stack tr:first-child{border-top:1px solid var(--soft)}
.stack td,.stack td.n{display:grid;grid-template-columns:minmax(78px,32%) minmax(0,1fr);gap:10px;align-items:baseline;border:0;padding:4px 0;font-size:15px;text-align:left;white-space:normal;overflow-wrap:anywhere}
.stack td:before{content:attr(data-column);color:var(--mut);font-size:14px}
.stack td:first-child>div{font-weight:600}.stack td:has(.badge){align-items:center}
}
@media print{.tabs,.links,.calbar button{display:none}.card,.priority{break-inside:avoid}.card{overflow:visible}}
""".replace("FONT", FONT)

JS = r"""
(function(){
var tabs=Array.from(document.querySelectorAll('.tabs button')),secs=Array.from(document.querySelectorAll('section.tab'));
function show(id){
 if(!tabs.some(t=>t.dataset.tab===id))id='overview';
 secs.forEach(s=>s.classList.toggle('on',s.id==='panel-'+id));
 tabs.forEach(t=>{t.setAttribute('aria-selected',String(t.dataset.tab===id));t.tabIndex=t.dataset.tab===id?0:-1;});
 if(history.replaceState && location.hash!=='#'+id)history.replaceState(null,'','#'+id);
}
tabs.forEach((t,i)=>{
 t.addEventListener('click',()=>show(t.dataset.tab));
 t.addEventListener('keydown',e=>{
  let to={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:tabs.length-1}[e.key];
  if(to===undefined)return;
  e.preventDefault();const active=tabs[(tabs.length+to)%tabs.length];
  show(active.dataset.tab);active.focus();
 });
});
show(location.hash.slice(1));
document.addEventListener('click',e=>{const links=document.querySelector('.quick');if(links&&!links.contains(e.target))links.open=false;});
document.addEventListener('keydown',e=>{const links=document.querySelector('.quick');if(e.key==='Escape'&&links?.open){links.open=false;links.querySelector('summary').focus();}});
window.addEventListener('hashchange',()=>show(location.hash.slice(1)));
document.querySelectorAll('.chart').forEach(function(c){
 var pts=JSON.parse(c.dataset.pts),svg=c.querySelector('svg'),tip=c.querySelector('.tip'),
     cross=svg.querySelector('.cross'),dot=svg.querySelector('.dot'),W=600;
 function mv(e){var r=svg.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*W,
   i=Math.round((x-pts.x0)/pts.dx);i=Math.max(0,Math.min(pts.p.length-1,i));var p=pts.p[i];if(!p)return;
   cross.setAttribute('x1',p[2]);cross.setAttribute('x2',p[2]);cross.style.display='';
   dot.setAttribute('cx',p[2]);dot.setAttribute('cy',p[3]);dot.style.display='';
   tip.textContent=p[0]+' · '+p[1];tip.style.display='block';
   var left=p[2]/W*r.width;tip.style.left=Math.max(0,Math.min(left+8,r.width-tip.offsetWidth))+'px';tip.style.top='0px';}
 svg.addEventListener('pointermove',mv);
 svg.addEventListener('pointerleave',function(){tip.style.display='none';cross.style.display='none';dot.style.display='none'});
});
var calEl=document.getElementById('cal');
if(calEl){var ev=JSON.parse(calEl.dataset.events),today=calEl.dataset.today,cur=today.slice(0,7);
 function pad(n){return(n<10?'0':'')+n}
 function inspect(key,button){
  calEl.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
  const panel=document.getElementById('day-detail');
  panel.textContent='';
  const heading=document.createElement('strong');heading.textContent=key;panel.appendChild(heading);
  ev.filter(e=>e.date===key).forEach(e=>{
   const line=document.createElement('p');
   line.textContent=e.title+' · '+e.kind+(e.note?' · '+e.note:'');
   panel.appendChild(line);
  });
 }
 function draw(){document.getElementById('day-detail').textContent='Choose a marked date for its full agenda.';var y=+cur.slice(0,4),m=+cur.slice(5,7)-1,first=new Date(Date.UTC(y,m,1)),start=new Date(first);
  start.setUTCDate(1-first.getUTCDay());
  document.getElementById('cal-title').textContent=first.toLocaleDateString('en-US',{month:'long',year:'numeric',timeZone:'UTC'});
  calEl.textContent='';['Sun','Mon','Tue','Wed','Thu','Fri','Sat'].forEach(function(d){var e=document.createElement('div');e.className='dow';e.textContent=d;calEl.appendChild(e)});
  for(var i=0;i<42;i++){var d=new Date(start);d.setUTCDate(start.getUTCDate()+i);
   var key=d.getUTCFullYear()+'-'+pad(d.getUTCMonth()+1)+'-'+pad(d.getUTCDate());
   if(i>=35&&d.getUTCMonth()!==m)break;
   const entries=ev.filter(e=>e.date===key),c=document.createElement(entries.length?'button':'div');
   if(entries.length){
    c.type='button';
    c.setAttribute('aria-pressed','false');
    c.setAttribute('aria-label',key+' · '+entries.length+' scheduled');
    c.addEventListener('click',function(){inspect(this.dataset.key,this)});c.dataset.key=key;
   }
   c.className='day'+(d.getUTCMonth()!==m?' out':'')+(key===today?' today':'');
   var n=document.createElement('div');n.textContent=d.getUTCDate();c.appendChild(n);
   entries.slice(0,4).forEach(function(e){var s=document.createElement('span');
    s.className='chip '+e.kind.split(' ')[0];s.textContent=e.title;s.title=e.kind+': '+e.title+(e.note?' · '+e.note:'');c.appendChild(s)});
   calEl.appendChild(c);}}
 function step(k){var y=+cur.slice(0,4),m=+cur.slice(5,7)-1+k;y+=Math.floor(m/12);m=((m%12)+12)%12;cur=y+'-'+pad(m+1);draw()}
 document.getElementById('cal-prev').onclick=function(){step(-1)};
 document.getElementById('cal-next').onclick=function(){step(1)};
 document.getElementById('cal-today').onclick=function(){cur=today.slice(0,7);draw()};
 draw();}
})();
"""


def compact(v, unit: str = "") -> str:
    if v is None:
        return "–"
    if not isinstance(v, (int, float)):
        return E(str(v))
    a = abs(v)
    s = (f"{v / 1e6:.1f}M" if a >= 1e6 else f"{v / 1e3:.1f}K" if a >= 1e4 else
         f"{v:,.0f}" if a >= 100 or float(v).is_integer() else f"{v:,.2f}")
    if unit in ("USD", "CAD", "AUD"):
        return "$" + s
    return f"{s} {E(unit)}".strip() if unit else s


def line_chart(label: str, points: list, unit: str = "") -> str:
    pts = [(d, v) for d, v in points if v is not None][-90:]
    if len(pts) < 2:
        return ""
    W, H, L, R, T, B = 600, 170, 52, 10, 10, 26
    vals = [v for _, v in pts]
    lo, hi = min(0, min(vals)), max(vals) or 1
    dx = (W - L - R) / (len(pts) - 1)
    xy = [(L + i * dx, T + (H - T - B) * (1 - (v - lo) / (hi - lo or 1))) for i, (_, v) in enumerate(pts)]
    path = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    grid = "".join(f'<line x1="{L}" x2="{W - R}" y1="{T + (H - T - B) * f:.1f}" y2="{T + (H - T - B) * f:.1f}" '
                   f'stroke="var(--soft)" stroke-width="1"/><text x="{L - 6}" y="{T + (H - T - B) * f + 4:.1f}" '
                   f'text-anchor="end" font-size="13" fill="var(--mut)">{compact(hi - (hi - lo) * f)}</text>'
                   for f in (0, .5, 1))
    xl = (f'<text x="{L}" y="{H - 4}" font-size="13" fill="var(--mut)">{E(pts[0][0])}</text>'
          f'<text x="{W - R}" y="{H - 4}" font-size="13" text-anchor="end" fill="var(--mut)">{E(pts[-1][0])}</text>')
    data = {"x0": L, "dx": dx, "p": [[d, compact(v, unit), round(x, 1), round(y, 1)] for (d, v), (x, y) in zip(pts, xy)]}
    rows = "".join(f"<tr><td>{E(str(d))}</td><td class=n>{compact(v, unit)}</td></tr>" for d, v in pts[-30:])
    return (f'<div class="card"><h2>{E(label)}</h2><div class="chart" data-pts=\'{E(json.dumps(data))}\'>'
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(label)}">{grid}{xl}'
            f'<path d="{path}" fill="none" stroke="var(--series-1)" stroke-width="2" stroke-linejoin="round" '
            f'vector-effect="non-scaling-stroke"/><line class="cross" y1="{T}" y2="{H - B}" stroke="var(--deemph)" '
            f'stroke-width="1" style="display:none" vector-effect="non-scaling-stroke"/>'
            f'<circle class="dot" r="4" fill="var(--series-1)" stroke="var(--bg)" stroke-width="2" style="display:none"/>'
            f'</svg><div class="tip"></div></div><details><summary>Table view</summary><table>'
            f'<tr><th>Date</th><th class=n>Value</th></tr>{rows}</table></details></div>')


def table(t: dict, limit: int = 12) -> str:
    if not t or not t.get("rows"):
        return ""
    num = [any(isinstance(r[i], (int, float)) for r in t["rows"]) for i in range(len(t["columns"]))]
    body = [[compact(v) if isinstance(v,(float,int)) else E(str(v if v is not None else "–"))
             for v in r] for r in t["rows"][:limit]]
    return rows_table(t["label"],[str(c) for c in t["columns"]],body,"", {i for i,x in enumerate(num) if x})


def rows_table(title: str, cols: list, rows: list, empty: str, num=frozenset()) -> str:
    """A card with a table of already-escaped HTML cells."""
    if not rows:
        return f'<div class="card"><h2>{E(title)}</h2><div class="empty">{empty}</div></div>'
    head = "".join(f'<th scope="col" class="{"n" if i in num else ""}">{E(c)}</th>' for i, c in enumerate(cols))
    body = "".join("<tr>" + "".join(
        f'<td data-column="{E(cols[i])}" class="{"n" if i in num else ""}"><div>{c}</div></td>'
        for i,c in enumerate(r[:len(cols)])) + "</tr>" for r in rows)
    cls = "stack" if len(cols) > 2 else ""
    return f'<div class="card"><h2>{E(title)}</h2><table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


BADGES = {"done": ("b-good", "✓ done"), "closed": ("b-good", "✓ closed"), "overdue": ("b-crit", "! overdue"),
          "due soon": ("b-warn", "◷ due soon"), "open": ("b-mute", "○ open"), "stale": ("b-warn", "◷ stale"),
          "error": ("b-crit", "! not read"), "fresh": ("b-good", "✓ fresh"), "booked": ("b-good", "✓ booked"),
          "to book": ("b-warn", "◷ to book"), "sound_spike": ("b-warn", "↑ TikTok spike"),
          "shazam_spike": ("b-warn", "↑ Shazam spike"), "preorder_target": ("b-good", "✓ pressing minimum"), "youtube_green": ("b-good", "● YouTube green"), "fanpage_rising": ("b-warn", "↑ fan page growing"), "approved": ("b-good", "✓ approved"),
          "pending": ("b-warn", "◷ waiting on you"), "rejected": ("b-mute", "✕ no"), "changes": ("b-warn", "✎ changes"),
          "collected": ("b-good", "✓ collected"), "invoiced": ("b-warn", "◷ invoiced"), "fronted": ("b-warn", "◷ fronted"),
          "disputed": ("b-crit", "! disputed"), "Success": ("b-good", "✓ success"), "Blocked": ("b-warn", "◷ waiting"),
          "Failed": ("b-crit", "! failed"), "Partial": ("b-warn", "◐ partial"), "No-op": ("b-mute", "○ no-op")}


def badge(status: str) -> str:
    cls, text = BADGES.get(status, ("b-mute", status))
    return f'<span class="badge {cls}">{E(text)}</span>'


def tile(label: str, value, unit: str = "", src: str = "", hero: bool = False) -> str:
    return (f'<div class="card tile{" hero" if hero else ""}"><div class="label">{E(label)}</div>'
            f'<div class="value">{compact(value, unit)}</div><div class="src">{E(src)}</div></div>')


def pct_bar(p) -> str:
    if p is None:
        return "–"
    return f'<div class="pct"><div class="bar"><i style="width:{min(100, max(2, p * 100)):.0f}%"></i></div><span>{p:.0%}</span></div>'


def spark(counts: list) -> str:
    vals = [c["sold"] for c in counts]
    if len(vals) < 2:
        return ""
    hi = max(vals) or 1
    pts = " ".join(f"{i * 80 / (len(vals) - 1):.1f},{18 - 16 * v / hi:.1f}" for i, v in enumerate(vals))
    return (f'<svg viewBox="0 0 80 20" width="80" height="20" role="img" aria-label="ticket counts {vals[0]} to {vals[-1]}">'
            f'<polyline points="{pts}" fill="none" stroke="var(--series-1)" stroke-width="1.5"/></svg>')


def grid(cards: list, cls: str = "g2") -> str:
    cards = [c for c in cards if c]
    return f'<div class="grid {cls}">{"".join(cards)}</div>' if cards else ""


def build(act, now: float | None = None) -> str:
    now = now or time.time()
    view = snapshot(act,stamp=now,journal=False)
    today = date.fromisoformat(view["today"])
    snaps = load(act.home)
    store = LocalStore(act.home, act)
    when = time.strftime("%b %d, %Y %H:%M", time.localtime(now))
    sched = list(view["schedule"])
    for r in view["queue"]:
        if r["due"] and r["area"] not in {"Calls", "Releases"} and (r["kind"] or r.get("legacy",{}).get("action")=="show"):
            sched.append({"date":r["due"],"title":r["title"],"kind":r["area"].lower(),"note":r["owner"]})
    sched.sort(key=lambda r: r["date"])
    upcoming = [r for r in sched if r["date"] >= today.isoformat()]

    # ---------------- header
    links = "".join(f'<a href="{E(l.get("url", "#"))}" target="_blank" rel="noopener noreferrer">{E(l.get("label", "link"))} ↗</a>'
                    for l in (act.links or []) if str(l.get("url", "")).startswith(("https://", "mailto:")))
    head = (f'<header class="top"><div class="brand">{E(act.team or "Music Industry Management Harness")}<span class="private">Private · Manager and team</span></div>'
            f'<div class="sub">{E(act.decider)} · built {E(when)}</div></header>'
            f'<div class="headline"><h1>{E(act.act)}</h1>'
            + (f'<details class="quick"><summary>Links</summary><nav class="links" aria-label="Quick links">{links}</nav></details>' if links else "")
            + '</div>')
    tabs_list = [("overview", "Overview"), ("schedule", "Schedule"), ("tour", "Tour"), ("music", "Music"),
                 ("fans", "Fans & merch"), ("outreach", "Outreach"), ("money", "Money & people"), ("packet", "Packet")]
    def tab_label(v):
        return E(v) if " & " not in v else f'<span class="long">{E(v)}</span><span class="short">{E(v.split(" & ")[0])}</span>'
    tabs = '<div class="tabs" role="tablist" aria-label="Artist file">' + "".join(
        f'<button type="button" id="tab-{k}" aria-controls="panel-{k}" role="tab" aria-label="{E(v)}" data-tab="{k}" aria-selected="false">{tab_label(v)}</button>' for k, v in tabs_list) + "</div>"

    # ---------------- overview
    fr = []
    for s in view["sources"]:
        st = "fresh" if s["status"] == "current" else s["status"]
        fr.append(f"{badge(st)} {E(s['source'])} · pulled {time.strftime('%b %d %H:%M', time.localtime(s['pulled']))}"
                  + (f" · {E(s['error'])}" if s["error"] else ""))
    fresh = (f'<div class="card"><h2>Data</h2><div class="sub" style="line-height:2">{"<br>".join(fr)}</div></div>' if fr else
             f'<div class="card"><h2>Data</h2><div class="empty">No pulls yet. Run <code>mimh -a {E(act.slug)} pull</code>.</div></div>')
    current = [(a["source"],a["title"],a.get("as_of")) for a in view["signals"]]
    alert_cards, archived = [], []
    for src in snaps.values():
        for a in src.get("alerts", []):
            key = src["label"],a["title"],a.get("as_of")
            card = (f'<div class="card alert"><h2>{badge(a.get("kind", "sound_spike"))} {E(a["title"])}</h2>'
                    f'<div class="sub">{E(a["detail"])}</div><small>{E(src["label"])} · {E(str(a.get("as_of") or "Date unavailable"))}</small></div>')
            (alert_cards if key in current else archived).append(card)
    if archived:
        fresh += f'<details><summary>Older signals · refresh before acting ({len(archived)})</summary>{grid(archived)}</details>'
    focus = [r for r in view["queue"] if r["priority"] <= 2][:4]
    priorities = ""
    if focus:
        priorities = '<div class="today-list"><h2>First up</h2>'
        for r in focus:
            late = ' class="late"' if r["days"] is not None and r["days"]<0 else ""
            due = "Today" if r["days"] == 0 else r["due"] or r["bucket"]
            priorities += (f'<div class="priority"><strong>{E(r["title"])}</strong>'
                           f'<span>{E(r["area"])} · {E(r["owner"])}</span><time{late}>{E(due)}</time></div>')
        priorities += '</div>'
    tiles = [(s["label"], k, v) for s in snaps.values() for k, v in (s.get("kpis") or {}).items()]
    order = ["spotify-monthly-listeners", "revenue", "yt_per_hour", "sound_creates_7d", "shazams_7d", "spotify-followers", "orders"]
    tiles.sort(key=lambda t: order.index(t[1]) if t[1] in order else 99)
    tile_cards = [tile(v["label"], v["value"], v.get("unit", ""), f"{lab} · {v.get('as_of', '')}", hero=(i == 0))
                  for i, (lab, k, v) in enumerate(tiles[:8])]
    q = store.approvals("pending")
    waiting = rows_table(f"Waiting on {act.decider} ({len(q)})", ["Code", "Kind", "What"],
                         [[f"<code>{E(r['id'])}</code>", E(r['kind'].replace('_', ' ')),
                           E((r.get('call') or {}).get('question') or r.get('title') or r.get('subject') or '')] for r in q[:10]],
                         "Nothing is waiting.")
    acts_open = [r for r in thread_items(act) if r["kind"] == "action" and r["status"] == "open"]
    actions = rows_table(f"Open actions from calls ({len(acts_open)})", ["Who", "What, and what was said", "Due"],
                         [[E(r["owner"]), f"{E(r['what'])}<blockquote>{E(r['quote'])}</blockquote>", E(("Confirm · " if r.get("due_basis") == "confirm" else "") + (r.get("due") or "–"))]
                          for r in acts_open[:10]], "No open actions. Drop a transcript in with <code>mimh thread</code>.", {2})
    week = [r for r in upcoming if (date.fromisoformat(r["date"]) - today).days <= 7]
    next7 = rows_table("Next 7 days", ["Date", "Type", "What"],
                       [[E(r["date"]), E(r["kind"]), E(r["title"])] for r in week[:12]], "Nothing dated this week.")
    overview = (f'<section class="tab" id="overview">{priorities}{grid(alert_cards)}{grid(tile_cards, "g4")}'
                f'{grid([waiting, next7])}{grid([actions, fresh])}</section>')

    # ---------------- schedule
    sched_html = (f'<section class="tab" id="schedule"><div class="card"><div class="calbar">'
                  f'<button type="button" id="cal-prev" aria-label="Previous month">‹ prev</button><strong id="cal-title">–</strong>'
                  f'<span><button type="button" id="cal-today">today</button> <button type="button" id="cal-next" aria-label="Next month">next ›</button></span></div>'
                  f'<div class="cal" id="cal" data-today="{today.isoformat()}" data-events=\'{E(json.dumps(sched))}\'></div><div id="day-detail" aria-live="polite"></div></div>'
                  + rows_table("Agenda: everything ahead", ["Date", "Type", "What", "Detail"],
                               [[E(r["date"]), E(r["kind"]), E(r["title"]), E(r.get("note", ""))] for r in upcoming[:40]],
                               "Nothing dated yet: releases, shows, travel and call actions land here.")
                  + "</section>")

    # ---------------- tour (ticket sales go last)
    tb = view["tour"]
    trv = travel(act)
    nxt = next((s for s in tb if not s["past"]), None)
    tour_tiles = []
    if tb:
        tour_tiles = [tile("Next show", nxt["city"] if nxt else "none booked", "",
                           f"{nxt['date']} · {(date.fromisoformat(nxt['date']) - today).days} days" if nxt else "", hero=True),
                      tile("Shows on the books", len([s for s in tb if not s["past"]]), "", "upcoming"),
                      tile("Travel booked", f"{sum(t['status'] == 'booked' for t in trv)} of {len(trv)}", "", "legs")]
    travel_card = rows_table("Travel: booked vs to book", ["Date", "Mode", "Leg", "Detail", "Status"],
                             [[E(t["date"]), E(t["mode"]), E(t["leg"]), E(t.get("detail", "")), badge(t["status"])] for t in trv],
                             "No travel yet: <code>mimh travel add</code>.")
    close_card = rows_table("Tour close-out", ["Status", "Show", "Still open"],
                            [[badge(s["flag"]), f"{E(s['city'])} · {E(s['date'])}",
                              E(", ".join(x.split(' ')[0].lower() for x in s["open"]) or "–")] for s in show_board(act, today)[:12]],
                            "No shows to close out yet.")
    sales_rows = [[E(s["date"]), E(s["city"]), E(s["venue"]), compact(s["cap"]), compact(s["sold"]), pct_bar(s["pct"]),
                   (badge("Check reports") if s["count_date"] in s["disputes"] else
                    spark([r for r in s["daily_counts"] if r["date"] not in s["disputes"]])), (f'<a href="{E(s["tickets"])}" target="_blank" rel="noopener noreferrer">tickets ↗</a>'
                                        if str(s.get("tickets") or "").startswith("https://") else "–"),
                   E(s["count_date"] or "–")] for s in tb]
    sales_card = rows_table("Ticket sales", ["Date", "City", "Venue", "Cap", "Sold", "Sell-through", "Trend", "Link",
                                             "Count as of"],
                            sales_rows, "No shows yet: <code>mimh show add</code>, then <code>show count</code>.", {3, 4})
    adv_cards = [rows_table(f"Advance · {a['city']} · {a['date']}", ["Status", "Step", "Due"],
                            [[badge(x["status"]), E(x["label"]) + (f"<blockquote>{E(x['evidence'])}</blockquote>"
                                                                   if x["evidence"] else ""), E(x["due"])]
                             for x in a["steps"]], "", {2}) for a in advance_board(act, today)[:4]]
    td = view.get("tour_desk") or {"map": {"shows": [], "routes": []}, "check": {"shows": [], "loose": []}}

    def fig(v, src, day):
        return E(f"{v:,.0f} · {src} · {day}")

    demand_rows = [[E(x["date"]), E(x["city"]), compact(x["cap"]),
                    fig(x["rsvps"]["value"], "Bandsintown", x["rsvps"]["as_of"]) if x["rsvps"] else "unknown",
                    "<br>".join(fig(u["value"], u["source"], u["as_of"]) for u in x["signups"]) or "unknown",
                    (fig(x["listeners"]["value"], f"#{x['listeners']['rank']}", x["listeners"]["as_of"])
                     if x["listeners"] and x["listeners"]["value"] is not None else "unknown"),
                    "<br>".join(E(sig["text"]) for sig in x["signals"]) or "–"] for x in td["map"]["shows"]]
    demand_card = rows_table("Demand by show · signals to check, not predictions",
                             ["Date", "City", "Cap", "RSVPs", "Sign-ups", "Listeners", "Signal"], demand_rows,
                             "No upcoming shows. Fan sign-ups go in <code>tour/signups/</code>.", {2})
    fix_rows = [[f"{E(sh['city'])} · {E(sh['date'])}", E(i["where"]), E(i["text"])]
                for sh in td["check"]["shows"] for i in sh["items"] if i["level"] == "fix"]
    fix_rows += [["–", E(i["where"]), E(i["text"])] for i in td["check"]["loose"]]
    fix_card = rows_table("Bandsintown fixes · apply by hand", ["Show", "Where", "Fix"], fix_rows,
                          f"Nothing to fix. Run <code>mimh -a {E(act.slug)} tour check</code> after a new export.")
    route_card = rows_table("Demand with no show", ["City", "Why"],
                            [[E(r["city"]), E(r["text"])] for r in td["map"]["routes"]], "No such cities yet.")
    tour = (f'<section class="tab" id="tour">{grid(tour_tiles, "g4")}'
            + (f'<h3 class="sec">Advance</h3>{grid(adv_cards)}' if adv_cards else "")
            + f'{grid([travel_card, close_card])}{demand_card}{grid([fix_card, route_card])}{sales_card}</section>')

    # ---------------- music: sounds, Shazam watcher, songs, release war room
    cx = snaps.get("chartex") or {}
    charts = []
    for key in ("spotify-monthly-listeners", "tiktok-creates", "shazam-counts"):
        ser = cx.get("series", {}).get(key)
        if ser:
            charts.append(line_chart(f"{ser['label']} · Chartex", ser["points"]))
    for k, ser in cx.get("series", {}).items():
        if k.startswith("sound:") and len(charts) < 6:
            charts.append(line_chart(ser["label"] + " · Chartex", ser["points"]))
    yt = snaps.get("youtube") or {}
    for k, ser in list(yt.get("series", {}).items())[:2]:
        charts.append(line_chart(ser["label"], ser["points"]))
    cx_tables = [table(t) for t in yt.get("tables", {}).values()] + [table(t) for t in cx.get("tables", {}).values()]
    rel_cards = []
    for r in release_board(act, today):
        if not r.get("steps"):
            continue
        dt = r["days_to_go"]
        rel_cards.append(rows_table(
            f"{r['title']} · {r['date']} ({abs(dt)} days {'to go' if dt >= 0 else 'since release'})", ["Status", "Step", "Due"],
            [[badge(s["status"]), E(s["label"]) + (f"<blockquote>{E(s['evidence'])}</blockquote>" if s["evidence"] else ""),
              E(s["due"])] for s in r["steps"]], "", {2}))
    music = (f'<section class="tab" id="music">{grid(charts)}'
             + (grid(cx_tables) or '<div class="empty">No Chartex data yet: set sources.chartex in act.json, then pull.</div>')
             + (f'<h3 class="sec">Release war room</h3>{grid(rel_cards)}' if rel_cards else "")
             + "</section>")

    # ---------------- fans & merch
    fans_charts = []
    sh = (snaps.get("shopify") or {}).get("series", {}).get("revenue")
    if sh:
        fans_charts.append(line_chart(f"{sh['label']} · Shopify", sh["points"],
                                      (snaps["shopify"]["kpis"].get("revenue") or {}).get("unit", "")))
    for src in ("spotify_for_artists", "apple_music_for_artists"):
        s = snaps.get(src) or {}
        k = next((k for k in s.get("series", {}) if "stream" in k), None) or next(iter(s.get("series", {})), None)
        if k:
            fans_charts.append(line_chart(f"{s['series'][k]['label']} · {s['label']}", s["series"][k]["points"]))
    scl = (snaps.get("soundcharts") or {}).get("series", {}).get("spotify_listeners")
    if scl:
        fans_charts.append(line_chart(f"{scl['label']} · Soundcharts", scl["points"]))
    fp = snaps.get("fan_pages") or {}
    fp_tiles = [tile(k["label"], k["value"], "", f"Fan pages · {k.get('as_of', '')}") for k in fp.get("kpis", {}).values()]
    fpv = fp.get("series", {}).get("fanpage_videos")
    if fpv:
        fans_charts.insert(0, line_chart(f"{fpv['label']} · Chartex fan pages", fpv["points"]))
    ftabs = [table(merch_by_city(snaps) or {})]
    for name in ("soundcharts", "shopify", "spotify_for_artists", "apple_music_for_artists"):
        ftabs += [table(t) for t in (snaps.get(name) or {}).get("tables", {}).values()]
    fans = (f'<section class="tab" id="fans">{grid(fp_tiles, "g4")}{grid(fans_charts)}'
            + table((fp.get("tables") or {}).get("pages") or {}, 25)
            + (grid(ftabs) or '<div class="empty">No Shopify, Soundcharts, Spotify for Artists or Apple Music for Artists data yet.</div>')
            + ("" if (snaps.get("shopify") or {}).get("ok") else
               '<div class="empty">Shopify isn\'t connected. To bring in merch sales, enter your store and its token: '
               f'<code>python3 -m mimh -a {E(act.slug)} shopify connect</code>, or Connect Shopify in the local editor.</div>')
            + "</section>")

    # ---------------- outreach: what the agents drafted, and what came of it
    allq = store.approvals(None)
    drafts = [r for r in allq if r["kind"] == "email_draft"][-25:][::-1]
    posts = [r for r in allq if r["kind"] == "content"][-25:][::-1]
    od = rows_table(f"Outreach drafts ({len(drafts)})", ["Status", "To", "Subject", "From", "Address found at"],
                    [[badge(r["status"]), E(r["to"]), E(r["subject"]), E(r.get("agent") or "–"), E(r.get("source", ""))]
                     for r in drafts], "No outreach drafted yet.")
    op = rows_table(f"Posts and ads ({len(posts)})", ["Status", "Channel", "Title", "From"],
                    [[badge(r["status"]), E(r["channel"]), E(r["title"]), E(r.get("agent") or "–")] for r in posts],
                    "Nothing queued yet.")
    bounties = [r for r in allq if r["kind"] == "bounty"][-25:][::-1]
    ob = rows_table(f"Bounty listings ({len(bounties)})", ["Status", "Song", "Terms"],
                    [[badge(r["status"]), E(r.get("song", "")), E(r.get("terms", ""))] for r in bounties],
                    "No bounty listings drafted yet.")
    outreach = f'<section class="tab" id="outreach">{grid([od, op, ob])}</section>'

    # ---------------- money & people
    mrows = view["invoices"]
    owed = {}
    for m in mrows:
        if m["remaining"]:
            owed[m["currency"]] = owed.get(m["currency"], 0) + m["remaining"]
    cap = float((act.budget or {}).get("per_month", 0) or 0)
    spent = month_spend(act.home) if (act.home / "runs").exists() else 0.0
    mtiles = [tile(f"Open balance · {cur}", cash(amt,cur).split(" ")[1], "", "Receivables") for cur, amt in sorted(owed.items())]
    mtiles.append(tile("AI spend this month", spent, "USD", f"cap ${cap:,.0f}"))
    money_card = rows_table("Money owed in", ["Stage", "Entry", "Who", "Balance", "Due"],
                            [[badge(m["stage"]), E(m["entry"]), E(m["counterparty"]), cash(m["remaining"], m["currency"]),
                              E(m.get("due") or "—")] for m in sorted(mrows, key=lambda m: m["stage"] == "collected")],
                            "Nothing logged: <code>mimh money add</code>.", {3})
    people_card = rows_table("Key people: last touch vs cadence", ["Status", "Person", "Org", "Last touch", "Every"],
                             [[badge(p["flag"]), E(p["person"]), E(p.get("org", "")),
                               E(f"{p['days_since']} days ago" if p["days_since"] is not None else "never"),
                               E(f"{p.get('cadence_days', 30)} days")] for p in people_board(act, today)],
                             "No one yet: <code>mimh people touch</code>.")
    ledger = store._read("ledger.jsonl")[-10:][::-1]
    runs_card = rows_table("Agent runs", ["When", "Outcome", "Task"],
                           [[E(r["when"]), badge(r["outcome"]), E(r["task"][:90])] for r in ledger], "No runs yet.")
    money_html = (f'<section class="tab" id="money">{grid(mtiles, "g4")}{grid([money_card, people_card])}'
                  f'{grid([runs_card])}</section>')

    # ---------------- packet
    pk, sec = [], None
    for r in act.packet or []:
        if r.get("section") != sec:
            sec = r.get("section")
            pk.append([f"<strong>{E(sec or '')}</strong>", ""])
        val = E(str(r.get("value", "")))
        if str(r.get("url", "")).startswith("https://"):
            val = f'<a href="{E(r["url"])}" target="_blank" rel="noopener noreferrer">{val} ↗</a>'
        pk.append([E(r.get("label", "")), val])
    packet = (f'<section class="tab" id="packet">'
              + rows_table(f"{act.act}: the whole file", ["Item", "Detail"], pk,
                           "Add a packet in act.json: [{section, label, value, url}].")
              + "</section>")

    sections = overview + sched_html + tour + music + fans + outreach + money_html + packet
    for key, _ in tabs_list:
        sections = sections.replace(f'<section class="tab" id="{key}">',
            f'<section class="tab" id="panel-{key}" aria-labelledby="tab-{key}" role="tabpanel" tabindex="0">')
    script_hash = base64.b64encode(hashlib.sha256(JS.encode()).digest()).decode()
    policy = (f"default-src 'none'; script-src 'sha256-{script_hash}'; style-src 'unsafe-inline'; "
              "base-uri 'none'; form-action 'none'; connect-src 'none'")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}"><meta name="referrer" content="no-referrer">'
            f'<meta name="robots" content="noindex,nofollow"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{E(act.act)} · Private dashboard</title><style>{CSS}</style>'
            f'</head><body class="viz-root"><main class="wrap">{head}{tabs}{sections}'
            f'<footer>Private working copy for {E(act.decider)} and team. Generate a separate artist update before sharing.'
            f'</footer></main><script>{JS}</script></body></html>')


def write(act, out: Path | None = None) -> Path:
    path = Path(out) if out else act.work / "dashboard.html"
    check_export(path, base=act.root.parent, act=act, purpose="dashboard")
    return write_private(path,build(act),suffix=".html")


def roster(acts: list, out: Path) -> Path:
    """A manager-only snapshot outside agent workspaces."""
    from .desk import write as write_desk
    return write_desk(acts,out)
