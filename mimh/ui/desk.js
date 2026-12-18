/* Offline manager desk. The journal validates every edit. No network or localStorage. */
(() => {
  "use strict";
  const $ = (selector, root = document) => root.querySelector(selector);
  const data = JSON.parse($("#dataset").textContent);
  const editing = typeof window.saveManagementChange === "function";
  const canAdd = typeof window.createPrivateProfile === "function";
  const canShopify = typeof window.connectShopify === "function";
  const shell = $("#shell"), drawer = $("#drawer");
  const pages = {brief:"Daily brief", follow:"Follow-through", pipeline:"Opportunities", intelligence:"Intelligence",
    lab:"Campaign lab", portal:"Artist portal", deals:"Deals", money:"Money", tour:"Live shows", goals:"Campaigns",
    rights:"Rights", tasks:"Tasks", vault:"Vault", activity:"History"};
  const icons = {
    follow:"M3 6h12l-3-3m3 3-3 3M21 18H9l3 3m-3-3 3-3M3 6v8a4 4 0 0 0 3 4M21 18v-8a4 4 0 0 0-3-4",
    pipeline:"M4 19V5h16l-4 5 4 5H4", intelligence:"M9 4h6v5H9z M3 15h6v5H3z M15 15h6v5h-6z M12 9v3H6v3m6-3h6v3",
    lab:"M9 3h6 M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3 M8 14h8",
    portal:"M3 4h18v16H3z M3 9h18 M8 6.5h.1 M10 16l4-2-4-2z",
    vault:"M12 5C10 3.5 5 3 2 4v15c3-1 8-.5 10 1 2-1.5 7-2 10-1V4c-3-1-8-.5-10 1zm0 0v15",
    brief:"M3 4h18v16H3z M3 9h18 M10 9v11",
    deals:"M4 8h16v12H4z M9 8V4h6v4 M4 13h16 M10 13v2h4v-2",
    money:"M3 6h18v13H3z M3 10h18 M7 15h3",
    tour:"M4 4h16v16H4z M8 2v5 M16 2v5 M4 10h16 M8 14h3 M14 14h2",
    goals:"M3 20h18 M5 16v-5 M12 16V4 M19 16V8",
    rights:"M12 3L4 6v6q1 6 8 9 7-3 8-9V6z M8.5 11.5l2.5 2.5 5-5",
    tasks:"M3 6l2 2 4-4 M12 6h9 M3 13l2 2 4-4 M12 13h9 M12 19h9",
    activity:"M3 5v5h5 M3.5 10a9 9 0 1 1 .7 6 M12 7v5l3 2",
    all:"M4 4h6v6H4z M4 14h6v6H4z M14 4h6v6h-6z M14 14h6v6h-6z",
    arrow:"M5 12h14 M13 6l6 6-6 6", go:"M9 5l7 7-7 7", up:"M5 19L19 5 M6 5h13v13",
    menu:"M3 6h18 M3 12h18 M3 18h18", plus:"M5 12h14 M12 5v14", x:"M5 5l14 14 M19 5L5 19",
    lock:"M6 10h12v10H6z M8 10V7a4 4 0 1 1 8 0v3 M12 14v2",
    filter:"M3 7h5 M12 7h9 M3 17h11 M18 17h3 M8 5h4v4H8z M14 15h4v4h-4z",
    search:"M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
    help:"M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M9.5 9a2.5 2.5 0 1 1 3 2.5l-.5 2 M12 17h.01"
  };
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const icon = (name,size=20) => `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="${icons[name]}"/></svg>`;
  const logo = `<div class="word"><svg aria-hidden="true" viewBox="0 0 32 32"><path fill="currentColor" d="M1 9L7 6v20l-6 3zM9 5l6-3v28l-6 2zM17 5l6-3v17l-6 3zM25 4l6-3v10l-6 3z"/></svg>Florra</div>`;
  const human = text => String(text ?? "").replaceAll("_"," ").replaceAll("-"," ").replace(/^\w/,x=>x.toUpperCase());
  const fmt = (v,decimals=0) => v == null || v === "" ? "—" : Number(v).toLocaleString("en-US",{maximumFractionDigits:decimals});
  // The journal serializes exact decimal strings. Keep scenario math and roster sums
  // in integer minor units, including three-decimal currencies and negative net totals.
  const minor = (value,scale) => {
    if(typeof value==="bigint")return value;
    const [whole,fraction=""]=String(value).split(".");
    return BigInt(whole+fraction.padEnd(scale,"0").slice(0,scale));
  };
  const money = (n,c) => {
    if(n==null||n==="")return "—";
    const places=data.scales[c],v=minor(n,places);
    const unit=10n**BigInt(places),abs=v<0n?-v:v,rest=abs%unit;
    return (v<0n?"-":"")+(c==="USD"?"$":c+" ")+(abs/unit).toLocaleString("en-US")+
      (rest?"."+String(rest).padStart(places,"0"):"");
  };
  const day = (iso,options={month:"short",day:"numeric"}) => {
    if (!iso) return "Undated";
    const dt = new Date(iso.slice(0,10)+"T12:00:00Z");
    return isNaN(dt) ? "Check date" : dt.toLocaleDateString("en-US",{...options,timeZone:"UTC"});
  };
  const longDay = d=>day(d,{weekday:"long",month:"long",day:"numeric"});
  const display = r=>r.name || r.entry || r.reference || r.decision || r.date || r.id;
  const act = slug => data.acts.find(a=>a.slug===slug);
  const current = () => state.slug ? [act(state.slug)] : data.acts;
  const all = key=>current().flatMap(a=>a[key].map(x=>({...x,slug:a.slug,act:a.act})));
  const records = kind=>current().flatMap(a=>Object.values(a.records[kind]).map(x=>({...x,slug:a.slug,act:a.act})));
  const queue = () => all("queue").sort((a,b)=>a.priority-b.priority || a.rank-b.rank ||
      (a.days??1e7)-(b.days??1e7) || a.act.localeCompare(b.act) || a.title.localeCompare(b.title));
  const first = () => current()[0];
  const state = {page:"brief",slug:"",filter:"Focus",tools:false,owner:"",area:"",q:"",term:"",cat:"",limit:12};
  const handlers = new Map();
  let next = 1, toastId;
  const on = fn => {
    const id=String(next++);
    handlers.set(id,fn);
    return `data-handler="${id}"`;
  };
  const action = (label,fn,cls="btn",i="",after=false) =>
    `<button type="button" class="${cls}" ${on(fn)}>${i&&!after?icon(i,18):""}${esc(label)}${i&&after?icon(i,18):""}</button>`;
  const mini = (text,fn,i="arrow") => action(text,fn,"text-btn",i,true);
  const navLink = (url,title) => `<a href="${esc(url)}" class="link" target="_blank" rel="noopener noreferrer">${esc(title)} ${icon("up",16)}</a>`;
  const field = (name,label,control,hint="",full=false) => `<label class="field ${full?"full":""}" for="${name}">${esc(label)}${control}${hint?`<small>${esc(hint)}</small>`:""}</label>`;
  const options = (entries,value) => entries.map(([v,label])=>`<option value="${esc(v)}" ${v===value?"selected":""}>${esc(label)}</option>`).join("");
  const pairs = rows=>`<dl>${rows.filter(([,v])=>v!==""&&v!=null).map(([k,v])=>`<div class="row-dl"><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
  const stat = (label,v,sub="")=>`<div><span class="small">${esc(label)}</span><span class="figure">${esc(v)}</span>${sub?`<small>${esc(sub)}</small>`:""}</div>`;
  const summary = rows=>`<div class="statline">${rows.map(row=>stat(...row)).join("")}</div>`;
  const empty = (title,hint,kind)=>`<div class="empty"><h3>${esc(title)}</h3><p>${esc(hint)}</p>${kind?`<div class="actions">${newBtn(kind)}</div>`:""}</div>`;
  const note = (text,cls="note")=>`<div class="${cls}">${esc(text)}</div>`;
  const listSection = (title,body,extra="")=>`<section class="block"><div class="panel-title"><h2>${esc(title)}</h2>${extra}</div><div class="bordered">${body}</div></section>`;
  const cell=(v,sub="",cls="")=>`<span class="${cls}">${esc(v)}${sub?`<small>${esc(sub)}</small>`:""}</span>`;
  const row=(title,sub,other,fn)=>`<button type="button" class="list-btn" ${on(fn)}><span><strong>${esc(title)}</strong><small>${esc(sub)}</small></span>${other.map(r=>cell(...r)).join("")}${icon("go",17)}</button>`;
  const railHead=(title,extra="")=>`<div class="rail-title"><h2>${esc(title)}</h2>${extra}</div>`;
  const sum=(label,num,cls="")=>`<div class="sum ${cls}"><span>${esc(label)}</span><b>${esc(num)}</b></div>`;
  const progress=p=>`<progress aria-label="Progress to target" max="1" value="${Math.max(0,Math.min(1,p||0))}"></progress>`;
  const active = () => state.slug ? first().act : "All talent";
  const reset = ()=>Object.assign(state,{filter:"Focus",tools:false,owner:"",area:"",q:"",term:"",cat:"",limit:12});
  function notify(text){
    clearTimeout(toastId); $("#toast").textContent = text;
    toastId=setTimeout(()=>{$("#toast").textContent="";},4500);
  }
  document.addEventListener("click",e=>{
    const target = e.target.closest("button[data-handler]");
    if(target && !target.disabled) handlers.get(target.dataset.handler)?.(target);
    if(e.target===drawer && e.clientX<drawer.getBoundingClientRect().left) drawer.close();
  });
  function jump(page,slug=state.slug){
    if(drawer.open) drawer.close();
    if(!Object.hasOwn(pages,page)) page="brief";
    state.page=page; state.slug=act(slug)?slug:"";
    reset(); render();
    window.scrollTo(0,0);
    if(!editing){
      const hash = "#"+page+(state.slug?"/"+state.slug:"");
      if(location.hash!==hash) history.pushState(null,"",hash);
    }
  }
  function route(){
    if(location.hash==="#main")return;
    if(drawer.open)drawer.close();
    const [p,slug]=location.hash.slice(1).split("/");
    state.page=Object.hasOwn(pages,p)?p:"brief";
    state.slug=act(slug)?slug:"";reset();render();
  }
  window.addEventListener("popstate",route);
  function cleanHandlers(){
    const live = new Set(Array.from(document.querySelectorAll("[data-handler]"),x=>x.dataset.handler));
    for(const key of handlers.keys()) if(!live.has(key)) handlers.delete(key);
  }
  drawer.addEventListener("focusin",e=>{
    if(!e.target.matches("input,select,textarea"))return;
    const rect=e.target.getBoundingClientRect();
    const bottom=drawer.querySelector(".dialog-foot")?.getBoundingClientRect().top??innerHeight;
    if(rect.bottom>bottom-18||rect.top<drawer.querySelector(".dialog-head").getBoundingClientRect().bottom+10)
      e.target.scrollIntoView({block:"center"});
  });
  drawer.addEventListener("close",()=>{
    if(!drawer.open){drawer.replaceChildren();cleanHandlers()}
  });
  function dialog(title,body,footer="",submit=null){
    drawer.innerHTML=`<div class="dialog-head"><h2 id="dialog-title">${esc(title)}</h2>
      <button aria-label="Close" class="plain" ${on(()=>drawer.close())}>${icon("x")}</button></div>
      <form id="dialog-form" autocomplete="off"><div class="dialog-body">${body}
      <p class="error" role="alert" hidden></p></div>${footer?`<div class="dialog-foot">${footer}</div>`:""}</form>`;
    $("#dialog-form").onsubmit=e=>{e.preventDefault();if(submit)submit(e.currentTarget);};
    if(!drawer.open) drawer.showModal();
    drawer.scrollTop=0; cleanHandlers();
    $(".dialog-head button",drawer).focus({preventScroll:true});
  }
  function error(message){
    const el=$(".error",drawer);el.hidden=false;el.textContent=message;el.scrollIntoView({block:"nearest"});
  }
  function navigation(){
    const urgent=queue().filter(q=>q.priority===0).length;
    const people = data.acts.map((a,i)=>{
      const initials = a.act.trim().split(/\s+/).slice(0,2).map(w=>w[0]).join("").toUpperCase();
      return `<button class="person" aria-pressed="${state.slug===a.slug}" ${on(()=>jump(state.page,a.slug))}>
       <span aria-hidden="true" class="mono t${i%4}">${esc(initials)}</span><span>${esc(a.act)}</span></button>`;
    }).join("");
    return `<nav aria-label="Workspace">${Object.entries(pages).map(([id,label])=>`<button type="button" class="nav"
       aria-current="${state.page===id?"page":"false"}" ${on(()=>jump(id))}>${icon(id)}
       <span>${label}</span>${id==="brief"&&urgent?`<span class="count" aria-label="${urgent} urgent">${urgent}</span>`:""}</button>`).join("")}</nav>
       <section class="roster"><h2>Roster</h2><button class="person" aria-pressed="${!state.slug}" ${on(()=>jump(state.page,""))}>
       <span class="mono">${icon("all",17)}</span>All talent</button>${people}${canAdd&&data.acts.length?action("Add profile",()=>intake(),"person","plus"):""}</section>
       <div class="foot">${action("Using the desk",help,"link","help")}<br>${editing?"Local editor":data.demo?"Fictional demo":"Private snapshot"}<br>
       ${esc(new Date(data.built*1000).toLocaleString("en-US",{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}))}</div>`;
  }
  function render(){
    const screen = {brief:briefing,follow:()=>pipeline("commitment"),pipeline:()=>pipeline("opportunity"),intelligence:intelligenceView,lab:labView,portal:portalView,deals:deals,money:finance,tour:tour,goals:goals,rights:rights,tasks:tasks,vault:vaultView,activity:activity};
    const title = pages[state.page];
    document.title = title+" · "+active()+" · Florra";
    const today = first()?.today || new Date().toISOString().slice(0,10);
    shell.innerHTML=`<aside class="side">${logo}${navigation()}</aside>
     <div class="workspace"><header class="topline"><div class="desktop line"><span class="title">${esc(active())}</span>
     ${!state.slug?`<span class="small">/ &nbsp; ${data.acts.length} ${data.acts.length===1?"profile":"profiles"}</span>`:""}
     ${state.slug && first().links?.dashboard ? navLink(first().links.dashboard,"Artist file"):""}</div>
     <div class="mobilebar"><button class="plain" aria-label="Open navigation" ${on(()=>dialog("Workspace",navigation()))}>${icon("menu",24)}</button>${logo}</div>
     <div class="actions">${action(data.demo?"Demo data":editing?"Local editor":"Private snapshot",help,"tag plain","lock")}
      ${data.acts.length?action("Add record",choose,"btn","plus"):""}</div></header>
     <main id="main" tabindex="-1"><div class="heading"><h1>${title}</h1><p>${state.slug?esc(active())+" · ":""}${longDay(today)}</p></div>
     ${data.acts.length?screen[state.page]():welcome()}</main></div>`;
    cleanHandlers();
  }
  function intake(old={}){
    const zone=old.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone||"UTC";
    const content=`<p class="intro">This profile starts with a private workspace and linked notes. No external sources or automatic runs are enabled.</p>
    <div class="fields">
    ${field("new-name","Display name",`<input id="new-name" name="name" required maxlength="100" value="${esc(old.name)}" placeholder="Artist or project name">`,"",true)}
    ${field("new-type","Profile type",`<select id="new-type" name="talent">${options([["artist","Artist"],["creator","Creator"],["group","Group"]],old.talent||"artist")}</select>`)}
    ${field("new-slug","Profile ID",`<input id="new-slug" name="slug" required minlength="2" maxlength="41" value="${esc(old.slug)}" placeholder="artist-name">`,"Used for the local folder.")}
    ${field("new-owner","Who makes decisions?",`<input id="new-owner" name="decider" required maxlength="100" value="${esc(old.decider)}" placeholder="Manager or artist">`)}
    ${field("new-zone","Time zone",`<input id="new-zone" name="timezone" required maxlength="100" value="${esc(zone)}">`,"For deadlines and weekly reviews.")}
    ${field("new-focus","This quarter’s priority (optional)",`<input id="new-focus" name="focus" maxlength="240" value="${esc(old.focus)}" placeholder="One outcome to work toward">`,"",true)}
    </div>`;
    dialog("Add profile",content,submitButton("Review profile"),el=>{
      const d=Object.fromEntries(new FormData(el));
      if(!d.name.trim()||!d.decider.trim())return error("Add both the name and decision maker.");
      if(!/^[a-z0-9][a-z0-9-]{1,40}$/.test(d.slug)||["vault","workspace"].includes(d.slug))
        return error("Use a profile ID with 2 to 41 lowercase letters, numbers or dashes.");
      if(act(d.slug))return error("That profile ID is taken. Choose a different one.");
      dialog("Review profile",`<div class="title">${esc(d.name)}</div>
        ${pairs([["Profile type",human(d.talent)],["Profile ID",d.slug],["Decisions",d.decider],["Time zone",d.timezone],["Priority",d.focus]])}
        ${note("This creates files on this computer. You can connect services later in the artist settings.")}`,
        action("Back",()=>intake(d),"quiet-btn")+submitButton("Create profile"),async formEl=>{
          const submit=$('button[type="submit"]',formEl);submit.disabled=true;
          try{
            const res=await window.createPrivateProfile(d);
            if(res.error){
              if(!res.saved)submit.disabled=false;
              return error((res.saved?"Profile created. Reopen the desk. ":"")+res.error);
            }
            data.acts.push({...res.act,links:{}});data.vault=res.vault;data.built=Date.now()/1000;
            jump("brief",d.slug);notify("Profile created · "+res.act.act);
          }catch(e){error("Reopen the roster and check for the profile before retrying.")}
        });
    });
    let manual=!!old.slug;
    $("#new-slug").addEventListener("input",()=>{manual=true});
    $("#new-name").addEventListener("input",e=>{
      if(!manual)$("#new-slug").value=e.target.value.normalize("NFKD").replace(/[\u0300-\u036f]/g,"")
        .toLowerCase().replace(/[^a-z0-9]+/g,"-").slice(0,41).replace(/^-|-$/g,"");
    });
    $("#new-name").focus();
  }
  function welcome(){
    if(canAdd)return `<section class="callout"><div><div class="lead">Private roster</div>
       <h2>Who are you managing?</h2>
       <p>Start with a name, a decision maker and one goal. You can add an artist, a group or a creator.</p></div>
       ${action("Add profile",()=>intake(),"black-btn","plus")}</section>
       <section class="block"><div class="panel-title"><h2>Your first week</h2></div>
       <div class="doc"><ul><li><b>Open the Vault.</b> Start with your profile and weekly review.</li>
         <li><b>Give the next task an owner.</b> Add a deadline and the message or meeting it came from.</li>
         <li><b>Track the first agreement.</b> Record the deliverables, restrictions and payment dates.</li></ul></div></section>`;
    return `<div class="callout"><div><h2>Add your first artist</h2><p>Create a local artist file to start tracking deadlines, deals and receipts.</p></div></div>
    <pre>python3 -m mimh act new my-act --name "My Artist" --decider "Your Name"\npython3 -m mimh desk</pre>
    <p>Or run the fictional walkthrough with <b>python3 examples/demo.py</b>.</p>`;
  }
  function help(){
    dialog("Using the desk",`<div class="help"><h3>${data.demo?"This roster is fictional":"Keep this file private"}</h3>
    <p>${editing?"Review and confirm a change to save it to this computer.":"This file is a snapshot. Use Add record or Edit to download a proposed change. Preview it, then apply it to your local artist file."}</p>
    ${!editing?`<pre>python3 -m mimh -a ${esc(first()?.slug||"my-act")} apply change.json\npython3 -m mimh -a ${esc(first()?.slug||"my-act")} apply change.json --commit\npython3 -m mimh desk</pre>
    <p>For direct entry, install the optional browser tools and use the local editor.</p><pre>python3 -m mimh desk --edit</pre>`:""}
    <h3>Reading the brief</h3><p>Focus includes urgent items, today's deadlines and work due in the next seven days. A late deadline or high-risk exception moves to the front. Filters show the rest, including undated drafts and follow-ups.</p>
    <p>Potential overlaps compare matching categories, dates and territories. Have a person check the actual terms. A recorded reference is a pointer to evidence.</p>
    <h3>Sharing</h3><p>The desk and artist files contain private records. Use the separate artist update for review. Nothing here sends, posts, pays or signs.</p>
    <pre>python3 -m mimh -a ${esc(first()?.slug||"my-act")} artist-update</pre></div>`);
  }
  function due(r){
    return r.days==null?(r.priority===0?"Urgent":"Review"):r.days<0?`${-r.days}d late`: r.days===0?"Today":r.days===1?"Tomorrow":day(r.due);
  }
  function qRow(r){
    return `<button class="queue-row" ${on(()=>inspect(r))}><span><strong>${esc(r.title)}</strong>
      <span class="small"><span>${esc(r.act)}</span><span class="bullet">${esc(r.area)}</span><span class="bullet">${esc(r.owner)}</span></span></span>
      <span class="date ${r.priority===0?"late":""}">${esc(due(r))}</span>${icon("go",16)}</button>`;
  }
  function matches(r){
    return (!state.owner||state.owner===r.owner) && (!state.area||state.area===r.area) &&
        (!state.q||[r.title,r.detail,r.act,r.owner,r.area,r.reason].join(" ").toLowerCase().includes(state.q.toLowerCase()));
  }
  function workList(rows){
    const lead = rows.find(r=>r.priority<3);
    const items = rows.filter(matches);
    const filters = {"Focus":r=>r.priority<=2,"Urgent":r=>r.priority===0,"Today":r=>r.days===0,
                     "Review":r=>r.priority===3,"All":()=>true};
    const select=key=>items.filter(r=>filters[key](r) && (key!=="Focus" || state.tools || r!==lead));
    const ready = groupReviews(select(state.filter));
    const picks = Object.keys(filters).map(key=>`<button class="filter" aria-pressed="${key===state.filter}"
       ${on(()=>{state.filter=key;state.limit=12;updateList()})}>${key}<span>${groupReviews(select(key),key).length}</span></button>`).join("");
    return `<div class="filters" aria-label="Filter tasks">${picks}</div>
      <div aria-live="polite">${ready.slice(0,state.limit).map(qRow).join("") || empty(lead&&state.filter==="Focus"&&!state.tools?"The top item is the only one in focus":"Nothing in this view","Switch to All or change your filters to see more.")}</div>
      ${ready.length>state.limit?action("Show more ("+(ready.length-state.limit)+")",()=>{state.limit+=25;updateList()},"link","plus"):""}`;
  }
  function updateList(){
    $("#work-list").innerHTML=workList(queue());
    cleanHandlers();
  }
  function tools(rows){
    const select = (key,title)=>`<select aria-label="${title}" data-search="${key}">${options([["",title],...
      [...new Set(rows.map(r=>r[key]))].sort().map(o=>[o,o])],state[key])}</select>`;
    return `<div class="tools"><input type="search" aria-label="Search actions" data-search="q" placeholder="Search actions" value="${esc(state.q)}">
      ${select("owner","All owners")}${select("area","All work")}</div>`;
  }
  shell.addEventListener("input",e=>{
    const key=e.target.dataset.search;
    if(["q","owner","area"].includes(key)){state[key]=e.target.value;state.limit=12;updateList()}
  });
  function cashTotals(){
    const totals={};
    for(const a of current())for(const [c,amounts] of Object.entries(a.cash)){
      totals[c] ||= {};
      for(const [key,v] of Object.entries(amounts)){
        totals[c][key]=(totals[c][key]??0n)+minor(v,data.scales[c]);
      }
    }
    return Object.entries(totals).sort(([a],[b])=>a.localeCompare(b));
  }
  function rail(){
    const signals = all("signals"), sources=all("sources");
    const cash = cashTotals().map(([c,x])=>`<div class="totals">
      <p>Outstanding · ${esc(c)}</p><span class="figure">${money(x.open,c)}</span></div>
      ${sum("Past due",money(x.late,c),x.late?"high":"")}${sum("Due in 30 days",money(x.due_in,c))}
      ${sum("Committed out",money(x.due_out,c))}${sum("Net due",money(x.net_due,c),"rule")}`).join("");
    const calendars = all("schedule").filter(r=>["release","show"].includes(r.kind)&&r.date>=act(r.slug).today)
      .sort((a,b)=>a.date.localeCompare(b.date)).slice(0,4);
    return `<div class="rail"><section>${railHead("Cash outlook",mini("Money",()=>jump("money")))}
       ${cash||empty("No balances yet","Enter a receivable or expense to see cash due.")}</section>
       ${sources.length?`<section>${railHead("Signals",mini(signals.length?"All "+signals.length:"Data health",showSignals))}
       ${signals.slice(0,3).map(signalRow).join("")||`<p class="small">No current alerts across ${sources.length} source${sources.length===1?"":"s"}. Check refresh times before making decisions.</p>`}</section>`:""}
       ${calendars.length?`<section>${railHead("On the calendar")}${calendars.map(x=>`<div class="mini">
         <strong>${esc(x.title)}</strong><small>${esc(x.act)} · ${day(x.date)} · ${human(x.kind)}</small></div>`).join("")}</section>`:""}
       <section>${railHead("Artist files")}${current().map(a=>`<div class="mini"><strong>${esc(a.act)}</strong>
       <small>${esc(a.owner)} · ${esc(a.timezone)}</small>
       <div class="line">${a.links?.dashboard?navLink(a.links.dashboard,"Dashboard"):""}
       ${a.links?.artist?navLink(a.links.artist,"Artist update"):""}
       ${!a.links?.dashboard?mini("View artist",()=>artistInfo(a)):""}</div></div>`).join("")}</section></div>`;
  }
  function signalRow(x){
    return `<button class="mini" ${on(()=>dialog(x.source,`<p class="mute">${esc(x.act)} · ${esc(x.as_of)}</p>
       <h3>${esc(x.title)}</h3><p>${esc(x.detail)}</p>${note("Check the source and compare other platforms before changing a campaign.")}`,
       action("Plan a follow-up",()=>form("task",x.slug,"",{name:"Check "+x.title,evidence:x.source+" · "+x.as_of,owner:act(x.slug).owner}))))}>
       <strong>${esc(x.title)}</strong><small>${esc(x.act)} · ${esc(x.source)} · ${day(x.as_of)}</small></button>`;
  }
  function showSignals(){
    dialog("Signals",all("signals").map(signalRow).join("")+"<h3>Data health</h3>"+current().map(a=>
      pairs(a.sources.map(s=>[a.act+" · "+s.source,human(s.status)+" · "+new Date(s.pulled*1000).toLocaleString()+
            (s.error?"\n"+s.error:"")+(s.notes.length?"\n"+s.notes.join("\n"):"")]))).join(""));
  }
  function artistInfo(a){
    const shop=a.shopify||{};
    dialog(a.act,pairs([["Decider",a.owner],["Priorities",a.focus.join("\n")],["Time zone",a.timezone],
      ["Shopify",shop.connected?shop.shop+" · connected":shop.shop?shop.shop+" · needs its token":"Not connected"]])+
      (canShopify&&!shop.connected?action("Connect Shopify",()=>shopifyForm(a),"btn","arrow",true):"")+
      pairs(a.kpis.map(x=>[x.label,fmt(x.value)+" "+(x.unit||"")+" · "+x.source+" · "+x.as_of]))+
      "<h3>Calendar</h3>"+pairs(a.schedule.filter(x=>x.date>=a.today).slice(0,20).map(x=>[day(x.date),x.title])));
  }
  function briefing(){
    const rows = queue(), priority=rows.find(r=>r.priority<3);
    const top = priority?`<section class="callout"><div><div class="lead"><span class="hot">${esc(priority.reason)}</span>
        <span>${esc(priority.act)} · ${esc(due(priority))}</span></div><h2>${esc(priority.title)}</h2><p>${esc(priority.detail)}</p></div>
        ${action(priority.related?"Compare deals":"Review item",()=>inspect(priority),"black-btn","arrow",true)}</section>`:
        `<div class="callout"><div><h2>${rows.length?"No urgent deadlines":"Start with one commitment"}</h2>
         <p>${rows.length?"Check undated items or plan the next week.":"Record a deadline, assign an owner and add the source."}</p></div>
         ${action(rows.length?"Review all":"Add a task",()=>{if(rows.length){state.filter="All";render()}else form("task")},"black-btn","arrow",true)}</div>`;
    const filtering = state.tools || state.q || state.area || state.owner;
    return top+workflowStrip()+`<div class="split"><section>
      <div class="panel-title"><h2>Action list</h2>
        <button class="text-btn line" aria-expanded="${!!filtering}" ${on(()=>{
          if(filtering){state.tools=false;state.owner=state.area=state.q=""}else state.tools=true;
          render();if(state.tools)$("[data-search=q]").focus();
        })}>${icon("filter",18)} ${filtering?"Clear filters":"Filter"}</button></div>
       ${filtering?tools(rows):""}<div id="work-list">${workList(rows)}</div></section>${rail()}</div>`;
  }
  function inspect(r){
    if(r.group)return dialog(r.title,r.group.map(qRow).join(""));
    if(r.kind==="mute"){
      const c=r.card, section=(title, rows)=>rows.length?`<h3>${esc(title)}</h3><ul>${rows.map(f=>
        `<li>${esc(f.fact)}<small>${esc(f.ref)} · ${f.imported?"Imported "+esc(f.imported):esc(f.at.slice(0,10))}</small></li>`).join("")}</ul>`:"";
      return dialog(r.title,`<div class="ticket-detail break"><p class="mute">${esc(r.act)} · ${esc(r.owner)}</p>
        <div class="title">${esc(r.detail)}</div>${section("Playback evidence",c.facts)}
        ${section("Other records for "+r.act,c.context)}
        ${c.missing.length?"<h3>What’s missing</h3><ul>"+c.missing.map(x=>"<li>"+esc(x)+"</li>").join("")+"</ul>":""}</div>`);
    }
    if(r.kind==="rights"){
      const c=r.card, list=(title,rows)=>rows.length?`<h3>${esc(title)}</h3><ul>${rows.map(x=>"<li>"+esc(x)+"</li>").join("")}</ul>`:"";
      return dialog(r.title,`<div class="ticket-detail break"><p class="mute">${esc(r.act)} · ${esc(r.owner)}</p>
        <div class="title">${esc(r.detail)}</div>${list("Evidence",c.lines)}${list("What’s missing",c.missing)}</div>`);
    }
    const a=act(r.slug), item=r.kind?a.records[r.kind]?.[r.id]:null;
    if(r.kind==="deal")return dealInfo(r.slug,r.id,r);
    if(r.kind==="invoice")return invoiceInfo(r.slug,r.id);
    if(r.show)return tourInfo(r.slug,r.show);
    if(r.kind==="goal")return goalInfo(r.slug,r.id);
    if(item)return recordInfo(r.kind,r.slug,r.id);
    let more="",buttons="";
    if(r.approval){
      const x=r.approval;
      if(x.call?.card)return showCard(a,x.call.card,r);
      more=pairs([["Channel",x.channel],["To",x.to],["Draft",x.body],["Media",x.media_url],["Source",x.source],
        ["Checks",x.lint?.join("\n")],["Options",x.call?.options?.map((t,i)=>"abcd"[i]+") "+t).join("\n")],
        ["Unblocks",x.call?.unblocks],["Code",x.id]]);
      if(editing)buttons=action("Record answer",()=>operate(r,"answer"));
    }else if(editing && r.legacy){
      if(r.legacy.action==="call"&&r.legacy.assignable)buttons+=action("Set date or owner",()=>operate(r,"confirm"),"quiet-btn");
      const labels={touch:"Log contact",call:"Close item",show:"Confirm step",travel:"Confirm booking",release:"Confirm step"};
      buttons+=action(labels[r.legacy.action],()=>operate(r,r.legacy.action));
    }
    if(r.legacy?.action==="call"&&r.legacy.assignable)buttons+=action("Track commitment",()=>form("commitment",a.slug,"",{name:r.title,partner:r.owner,due:r.due,source:"call",thread:r.legacy.id,notes:"Meeting action "+r.legacy.id}),"quiet-btn");
    if(a.links?.dashboard && r.tab)buttons+=navLink(a.links.dashboard+"#"+r.tab,"Open dashboard");
    if(!editing && (r.legacy||r.approval))more+=note("Use the local editor to log confirmation or an answer. This file is a read-only snapshot of team actions.");
    dialog(r.area,`<p class="mute">${esc(r.act)} · ${esc(r.owner)}</p><div class="title">${esc(r.title)}</div>
       <p class="detail">${esc(r.detail)}</p>${pairs([["Due",r.due||r.reason],["Priority",r.bucket]])}${more}`,buttons);
  }
  function deals(){
    const rows=all("deals"),open=rows.filter(d=>["lead","offered","negotiating"].includes(d.stage));
    const signed=rows.filter(d=>d.stage==="contracted");
    const jobs=records("delivery").filter(d=>!["delivered","cancelled"].includes(d.stage)).sort((a,b)=>a.due.localeCompare(b.due));
    const list=items=>items.map(d=>row(d.name,d.act+" · "+d.partner,[
      [human(d.stage),d.conflicts.length?"Possible overlap":human(d.kind),d.conflicts.length?"high":""],
      [money(d.fee,d.currency),"Gross fee"],[d.next||d.usage||d.owner,d.due?day(d.due):d.owner]
    ],()=>dealInfo(d.slug,d.id))).join("");
    const closed=rows.filter(d=>!open.includes(d)&&!signed.includes(d));
    return summary([["Open opportunities",open.length],["Contracted",signed.length],
      ["Open deliverables",jobs.length],["Deals with overlaps",rows.filter(x=>x.conflicts.length).length]])+
      listSection("Opportunities",list(open)||empty("No open offers","Add a lead with an owner, next step and date."),newBtn("deal"))+
      listSection("Signed work",list(signed)||empty("No active contracts","Update the stage when you have a signed agreement."))+
      listSection("Deliverables",jobs.map(x=>row(x.name,x.act,[[act(x.slug).records.deal[x.deal].name],[human(x.stage),x.owner],
        [day(x.due),"Due",x.due<act(x.slug).today?"high":""]],()=>recordInfo("delivery",x.slug,x.id))).join("")||
          empty("No outstanding deliveries","Attach platform, deadline and proof to a deal."),newBtn("delivery"))+
      (closed.length?listSection("Closed deals",list(closed)):"");
  }
  function dealInfo(slug,id,r=null){
    const a=act(slug), d=a.deals.find(x=>x.id===id);
    const conflicts=d.conflicts.map(c=>{
      const other=a.records.deal[c.id];
      return `<div class="notice"><b>Possible overlap with ${esc(c.partner)}</b>${esc(c.name)} · ${esc(c.stage)}
        ${pairs([["Category",d.category],["Territory",c.territory||"Check scope"],...c.windows.map(w=>[w.restricted_by+" hold",dateRange(w.start,w.end)]),["This campaign",scope(d)],["Other campaign",scope(other)],["Other source",other.evidence]])}
        ${mini("Inspect other deal",()=>dealInfo(slug,c.id))}</div>`;
    }).join("");
    const scopeInfo = d.gaps.length?note(d.gaps.join(" · "),"notice"):"";
    const markers=d.reminders.map(m=>`<button class="clickable" ${on(()=>form("review",slug,"",{deal:id,milestone:m.key}))}>
      ${esc(data.schemas.deal[m.key].label)} · ${esc(m.due)} ${icon("go")}</button>`).join("");
    const jobs=d.deliveries.map(x=>`<button class="clickable" ${on(()=>recordInfo("delivery",slug,x.id))}>
      ${esc(x.name)} · ${esc(x.stage)} · ${day(x.due)} ${icon("go")}</button>`).join("");
    const payments=a.invoices.filter(x=>x.deal===id).map(x=>`<button class="clickable" ${on(()=>invoiceInfo(slug,x.id))}>
      ${esc(x.entry)} · ${money(x.remaining,x.currency)} open ${icon("go")}</button>`).join("");
    dialog(d.name,`<p class="mute">${esc(a.act)} · ${esc(d.owner)} · ${esc(human(d.stage))}</p>
      <div class="title">${esc(d.partner)}</div><p>${esc(d.next)}${d.due?" · "+day(d.due):""}</p>${conflicts}${scopeInfo}
      <h3>Fee and collections</h3>${pairs([["Gross fee",money(d.fee,d.currency)],["Billed",money(d.billed,d.currency)],
        ["Received",money(d.received,d.currency)],["Unbilled",money(d.unbilled,d.currency)]])}
      ${payments}${markers?"<h3>Log a deadline review</h3>"+markers:""}<h3>Deliverables</h3>
      ${jobs||"<p>No deliverables recorded.</p>"}<h3>Agreement record</h3>${details("deal",d)}`,
      action("Deliverable",()=>form("delivery",slug,"",{deal:id}),"quiet-btn","plus")+
      (["contracted","complete"].includes(d.stage)?action("Invoice",()=>form("invoice",slug,"",{deal:id,currency:d.currency,counterparty:d.partner,entry:d.name,owner:d.owner}),"quiet-btn","plus"):"")+
      action("Track commitment",()=>form("commitment",slug,"",{deal:id,name:d.next||d.name,partner:d.partner,due:d.due,owner:d.owner}),"quiet-btn")+
      editBtn("deal",slug,id));
  }
  function dateRange(from,until){
    const full=value=>day(value,{month:"short",day:"numeric",year:"numeric"});
    if(!from||!until)return "Check missing dates";
    if(from===until)return full(from);
    return (from.slice(0,4)===until.slice(0,4)?day(from):full(from))+" – "+full(until);
  }
  function scope(d){
    return (d.territory||"Territory unknown")+" · "+dateRange(d.start,d.end)+"\nExclusivity "+d.exclusive+
        (d.exclusive==="yes"?" · "+dateRange(d.exclusive_start||d.start,d.exclusive_end||d.end):"");
  }
  function shopifyCard(a){
    const s=a.shopify||{};
    if(s.connected)return `<section class="block"><div class="panel-title"><h2>Merch sales</h2>${canShopify?mini("Change store or token",()=>shopifyForm(a)):""}</div>
      ${note("Shopify · "+s.shop+" · connected. Merch sales arrive with each pull.")}</section>`;
    const how=canShopify?`<p>Enter your Shopify store and its Admin API access token to bring merch sales into the desk.</p>`:
      `<p>Enter your Shopify info to connect. On your computer, run this and it will ask for your store and token:</p>
       <pre>python3 -m mimh -a ${esc(a.slug)} shopify connect</pre><p>Or open the local editor and choose Connect Shopify.</p><pre>python3 -m mimh desk --edit</pre>`;
    return `<section class="callout"><div><div class="lead">Merch sales · ${esc(a.act)}</div>
      <h2>${s.shop?"Add the Shopify token":"Connect Shopify"}</h2>${how}</div>
      ${canShopify?action("Connect Shopify",()=>shopifyForm(a),"black-btn","arrow",true):""}</section>`;
  }
  function shopifyForm(a){
    const s=a.shopify||{};
    dialog("Connect Shopify",`<p class="intro">Bring ${esc(a.act)}'s merch sales into the desk. You need the store address and an Admin API access token from a Shopify app with read_orders and read_products only.</p>
      <div class="fields">
      ${field("shop-store","Store address",`<input id="shop-store" name="shop" required maxlength="200" value="${esc(s.shop||"")}" placeholder="yourstore.myshopify.com" spellcheck="false">`,"The bare name or the full myshopify.com address both work.",true)}
      ${field("shop-token","Admin API access token",`<input id="shop-token" name="token" type="password" required maxlength="200" spellcheck="false">`,"In Shopify: Settings → Apps → Develop apps → your app → API credentials.",true)}
      </div>${note("The token is checked with Shopify, then kept in this Mac's Keychain. It is never saved in a file, and the desk never shows it again.")}`,
      submitButton("Connect"),async el=>{
        const d=Object.fromEntries(new FormData(el));$("#shop-token").value="";
        if(!d.shop.trim()||!d.token.trim())return error("Enter the store address and the token.");
        const submit=$('button[type="submit"]',el);submit.disabled=true;
        try{
          const res=await window.connectShopify({act:a.slug,shop:d.shop,token:d.token});
          if(res.error){submit.disabled=false;return error(res.error)}
          a.shopify=res.shopify;drawer.close();render();notify(res.message);
        }catch(e){submit.disabled=false;error("Reopen the local editor and try again.")}
      });
    $(s.shop?"#shop-token":"#shop-store").focus();
  }
  function finance(){
    const invoices=all("invoices"), expenses=records("expense"), totals=cashTotals();
    const balances=totals.map(([c,s])=>`<section class="block">${summary([
      ["Outstanding · "+c,money(s.open,c)],["Past due",money(s.late,c)],["Due in 30 days",money(s.due_in,c)],
      ["Due out in 30 days",money(s.due_out,c)],["Net due",money(s.net_due,c)]])}
      <details><summary class="text-btn">See collections and commissions · ${esc(c)}</summary>
      ${pairs([["Received",money(s.received,c)],["Est. commission",money(s.commission,c)],
        ["After commission on rated entries",money(s.net_after_commission,c)],["Receipts without a rate",money(s.unrated,c)],
        ["Disputed",money(s.disputed,c)],["Undated open",money(s.undated,c)],["Paid expenses",money(s.spent,c)],
        ["Past due expenses",money(s.past_due_out,c)]])}</details></section>`).join("");
    const list=invoices.sort((a,b)=>(Number(b.remaining)>0)-(Number(a.remaining)>0)||(a.due||"9999").localeCompare(b.due||"9999")).map(x=>
      row(x.entry,x.act+" · "+x.counterparty,[[money(x.remaining,x.currency),"Open"],[money(x.paid,x.currency),"Received"],
        [human(x.stage),x.late?x.late+"d overdue":day(x.due),x.late?"high":""]],()=>invoiceInfo(x.slug,x.id))).join("");
    return (state.slug?shopifyCard(first()):"")+balances+`<p class="intro">The next 30 days include dated invoices and committed expenses. Past due, disputed and undated balances stay separate. Each currency stands alone.</p>`+
      listSection("Receivables",list||empty("No receivables","Record invoices, fronted costs or disputed amounts."),newBtn("invoice"))+
      listSection("Expenses",expenses.map(x=>row(x.name,x.act+" · "+x.partner,[[money(x.amount,x.currency)],[x.owner],[human(x.stage),day(x.paid||x.due)]],
           ()=>recordInfo("expense",x.slug,x.id))).join("")||empty("No expenses","Separate planned costs from committed and paid amounts."),newBtn("expense"))+
      receipts();
  }
  function receipts(){
    const rows=records("receipt").sort((a,b)=>b.date.localeCompare(a.date));
    return rows.length? listSection("Receipt history",rows.map(x=>{
      const a=act(x.slug),reversed=Object.values(a.records.reversal).some(v=>v.receipt===x.id);
      return row(x.reference,x.act+" · "+a.records.invoice[x.invoice].entry,[[money(x.amount,x.currency)],
        [day(x.date)],[reversed?"Reversed":"Recorded"]],()=>recordInfo("receipt",x.slug,x.id));
    }).join("")):"";
  }
  function invoiceInfo(slug,id){
    const a=act(slug), x=a.invoices.find(r=>r.id===id), c=x.currency;
    const buttons = x.stage!=="collected" ? editBtn("invoice",slug,id):"";
    dialog(x.entry,`<p class="mute">${esc(a.act)} · ${esc(x.counterparty)} · ${esc(x.stage)}</p>
      <div class="title">${money(x.remaining,c)} outstanding</div>
      ${pairs([["Gross",money(x.gross,c)],["Received",money(x.paid,c)],["Due",x.due||"Not set"],["Owner",x.owner],
        ["Days late",x.late],["Est. commission",money(x.commission,c)],["After commission",money(x.net,c)]])}
      ${x.rate?note("Estimate on cumulative receipts after excluded amounts. Confirm against the agreement."):note("No commission rate recorded.")}
      <h3>Active receipts</h3>${x.payments.map(p=>`<button class="clickable" ${on(()=>recordInfo("receipt",slug,p.id))}>
       ${esc(p.reference)} · ${day(p.date)} · ${money(p.amount,c)} ${icon("go")}</button>`).join("")||
       (x.legacy&&x.stage==="collected"?"Legacy payment":"No active receipts.")}
      <h3>Source record</h3>${details("invoice",x)}`,buttons+
      (Number(x.remaining)>0?action("Log receipt",()=>form("receipt",slug,"",{invoice:id,amount:x.remaining}),"quiet-btn","plus"):""));
  }
  function goals(){
    const list=all("goals");
    return listSection("Targets",list.length?`<div class="deck">${list.map(g=>`<article>
       <div class="between"><h2>${esc(g.name)}</h2><b class="${g.over||g.status==="behind"?"high":""}">${esc(human(g.status))}</b></div>
       <p class="mute">${esc(g.act)} · ${esc(g.owner)} · by ${day(g.due)}</p>
       ${summary([[g.metric,fmt(g.total),"Target "+fmt(g.target)],["Cost per gain",money(g.unit_cost,g.currency)]])}
       ${progress(g.progress)}${sum("Spend to date",money(g.spent,g.currency),g.over?"high":"")}
       ${sum("Budget left",money(g.budget_left,g.currency))}
       <p class="subnote">${esc(g.hypothesis)}</p>
       <div class="actions">${action("View results",()=>goalInfo(g.slug,g.id),"quiet-btn")}
       ${g.stage!=="closed"?action("Log result",()=>form("reading",g.slug,"",{goal:g.id}),"btn","plus"):""}</div></article>`).join("")}</div>`:
       empty("Set an outcome and a target","Use something measurable, such as opted-in fans or tickets sold."),newBtn("goal"));
  }
  function goalInfo(slug,id){
    const a=act(slug),g=a.goals.find(x=>x.id===id);
    const points=g.series.map(x=>Number(x.total));
    let graph="";
    if(points.length>1){
      const max=Math.max(...points,Number(g.target)),min=Math.min(...points,Number(g.baseline));
      const y=v=>100-94*(v-min)/(max-min);
      graph=`<svg class="graph" viewBox="0 0 450 110" role="img" aria-label="Observed counts by check-in">
        <path d="M2 ${y(Number(g.target))}H448" stroke="#888" stroke-dasharray="4 5" fill="none"/>
        <polyline fill="none" stroke="currentColor" stroke-width="3" points="${points.map((v,i)=>[i*442/(points.length-1)+4,y(v)].join(",")).join(" ")}"/></svg>
        <p class="small">Each check-in, oldest first · dashed target ${fmt(g.target)}</p>`;
    }
    dialog(g.name,`<p>${esc(g.act||a.act)} · ${esc(g.owner)} · ${esc(g.status)}</p>
       <div class="title">${fmt(g.total)} / ${fmt(g.target)} ${esc(g.metric)}</div>${graph}
       ${pairs([["Gained since start",fmt(g.gained)],["Spend per net gain",money(g.unit_cost,g.currency)],
                 ["Time elapsed",fmt(g.expected*100)+"%"],["Target progress",g.progress===null?"—":fmt(g.progress*100)+"%"]])}
       ${note("Progress compares net gains with the starting count. Cost per gain is descriptive. Other channels may contribute.")}
       <h3>Observations</h3>${g.series.map(x=>`<button class="clickable" ${on(()=>recordInfo("reading",slug,x.id))}>
       ${day(x.date)} · ${fmt(x.total)} · ${money(x.spent,g.currency)} spent ${icon("go")}</button>`).join("")||"No results yet."}
       <h3>Plan</h3>${details("goal",g)}`,editBtn("goal",slug,id)+action("Log result",()=>form("reading",slug,"",{goal:id}),"quiet-btn","plus"));
  }
  function ticketSummary(a){
    const c=a.ticket_review, decision=a.ticket_status;
    const answer=decision?.answer||c.recommendation;
    return `<section class="ticket-card"><div>
        <div class="lead">Chief of staff · ${esc(a.act)} · ${esc(day(c.date))}</div>
        <h2>${esc(c.city||"Show")} ticket pace</h2>
        <p>${esc(answer)}</p></div>
      ${action(decision?.draft?"See decision":decision?.status==="pending"?"Review decision":"Review pace",()=>showCard(a,c),"btn","arrow",true)}
      </section>`;
  }
  function showCard(a,c,request=null){
    const known=a.ticket_status, match=a.ticket_review.key===c.key;
    const pending=request||a.queue.find(r=>r.approval?.key===c.key);
    const copy=a.queue.find(r=>r.approval?.id && r.approval.id===known?.draft);
    const options=c.options.map((v,i)=>"ab"[i]+") "+v).join("\n");
    const points=c.facts.map(x=>`<li><strong>${esc(x.fact)}</strong><small>${esc(x.ref)}</small></li>`).join("");
    const issues=(heading,values)=>values.length?`<h3>${heading}</h3>${note(values.join(" "),"notice")}`:"";
    let controls="";
    if(editing&&pending)controls=action("Record answer",()=>operate(pending,"answer"));
    if(copy&&match)controls=action("Review draft",()=>inspect(copy));
    if(editing&&match&&!known&&!pending){
      const doc={format:"mimh-operation-1",action:"review-tickets",act:a.slug,revision:a.revision,fingerprint:c.key,fields:{}};
      controls=action("Queue decision",()=>review(a,doc,"Queue ticket decision",[
        ["Question",c.question],["Options",options],["Recommended",c.recommendation]],()=>showCard(a,c)));
    }
    const currentShow=match&&a.tour.find(t=>t.id===c.show);
    if(currentShow&&Object.keys(currentShow.disputes).length){
      controls=action("Compare reports",()=>tourInfo(a.slug,c.show),"quiet-btn")+controls;
    }
    const body=`<div class="ticket-detail"><p class="small">${esc(a.act)} · As of ${esc(c.as_of)}</p>
      ${!match?note("The evidence has changed. Hold this decision and review the current show brief.","notice"):""}
      <div class="title">${esc(c.question)}</div>
      <p class="suggestion">${esc(c.recommendation)}</p>
      <h3>Reported facts</h3>${points?`<ul>${points}</ul>`:"No dated evidence yet."}
      ${issues("Conflicts",c.conflicts)}${issues("Missing or stale",c.missing)}
      <h3>Estimate</h3><p>${esc(c.estimate||"Withheld pending evidence.")}</p>
      ${pairs([["Options",options],["Decision code",pending?.approval?.id||(match&&known?.id)||""],
        ["Answer",match?known?.answer:""],["Separate draft",match?known?.draft:""],["Draft status",match&&known?.draft_status?human(known.draft_status):""]])}
      ${note("Choosing an option records a decision. Any new copy needs its own approval. Nothing is sent or scheduled.")}
      ${!editing?`<small>Open the local editor to log an answer. To review from the command line, run this in your project.</small>
        <pre>${data.demo?"MIMH_ACTS=examples/demo-acts ":""}python3 -m mimh -a ${esc(a.slug)} show-brief</pre>`:""}</div>`;
    dialog("Ticket decision",body,controls);
  }
  function tour(){
    const reviews=current().filter(a=>a.ticket_review?.show);
    const shows=all("tour").sort((a,b)=>a.date.localeCompare(b.date));
    const upcoming=shows.filter(x=>!x.past), past=shows.filter(x=>x.past).reverse();
    const listing=rows=>rows.map(t=>{
      const risk=t.disputes[t.count_date]?"Reports disagree":t.unreachable?"Check costs":t.age===null?"Count needed":t.delta<0?"Count fell":t.age>7?"Stale count":
               t.count_issues?.length?"Check inputs":t.at_risk?"Below pace":t.projected!==null?"On pace":"Measuring";
      return row(t.city,t.act+" · "+day(t.date),[[fmt(t.sold)+" / "+fmt(t.cap),"Sold / cap"],
         [t.plan?fmt(t.break_even):"—",t.unreachable?"Unreachable":"Break-even",t.unreachable?"high":""],
         [t.past?(t.actual!=null?money(t.actual,t.plan.currency):"Review"):risk,t.past?"Net at settlement":t.pace==null?"No pace yet":fmt(t.pace,1)+" / day",
          !t.past&&(t.at_risk||t.unreachable)?"high":""]],()=>tourInfo(t.slug,t.id));
    }).join("");
    return summary([["Upcoming",upcoming.length],["Below sales pace",upcoming.filter(t=>t.at_risk).length],
      ["Missing budgets",upcoming.filter(t=>!t.plan).length],["Open close-outs",queue().filter(r=>r.legacy?.action==="show"&&r.show).length]])+
      reviews.map(a=>ticketSummary(a)).join("")+
      listSection("Show budgets",listing(upcoming)||empty("No upcoming shows","Add a show and a dated ticket count before planning the room."),
        editing?action("New show",()=>showDialog(),"quiet-btn","plus"):newBtn("plan"))+
      (past.length?listSection("Past dates",listing(past)):"")+
      listSection("Advances and close-out",queue().filter(r=>r.area==="Live"&&r.legacy).map(qRow).join("")||empty("Nothing pending","Confirmed advances and settlements leave this view."));
  }
  function tourInfo(slug,id){
    const a=act(slug), s=a.tour.find(t=>t.id===id), p=s.plan;
    const checks=a.queue.filter(r=>r.legacy?.show===id);
    const budget = p?`<h3>What if ticket sales change?</h3>
      <div class="between"><b id="sold-label"></b><strong id="result"></strong></div>
      <input type="range" class="range" id="scenario" aria-label="Scenario tickets sold" min="0"
      max="${s.cap||Math.max(s.target||0,s.sold||0,1000)}" value="${s.sold??s.target??0}">
      <p class="small" id="math"></p>
      ${pairs([["Break-even",s.break_even==null?"No break-even":fmt(s.break_even)+" tickets"+(s.unreachable?" · above capacity":"")],
        ["Net at current sales",money(s.margins.current,p.currency)],["Net at target",money(s.margins.target,p.currency)],
        ["Net at capacity",money(s.margins.capacity,p.currency)],["Net at settlement",money(s.actual,p.currency)]])}
      ${note((p.formula==="plus"?"Guarantee plus door share":"Higher of guarantee or door share")+
             ", less artist costs. This scenario does not change the stored count.")}`:
      note("Add a show budget to test break-even, guarantee and door share.");
    const touch = checks.map(r=>`<button class="clickable" ${on(()=>editing?operate(r,"show"):dialog("Show checklist",`<h3>${esc(r.title)}</h3>
       <p>${esc(r.detail)}</p>${note("Use the local editor to complete a step with proof.")}`))}>${esc(r.title)} ${icon("go")}</button>`).join("");
    const pts=s.counts.map((c,i)=>[c.date+" · #"+(i+1),fmt(c.sold)+" sold · "+(c.source||"Source not recorded")+
      (s.confirmed[c.date]?.sold===c.sold&&c.source?" · confirmed":"")]);
    const disputes=Object.keys(s.disputes).reverse();
    const reconcile=disputes.map(reportDay=>editing?
      action("Resolve "+day(reportDay)+" reports",()=>resolveCount(a,s,reportDay),"clickable","go",true):
      note("Use the local editor to confirm the "+day(reportDay)+" count after checking the original reports.")).join("");
    const confirmations=Object.entries(s.confirmed).map(([date,x])=>
      action(day(date)+" · "+fmt(x.sold)+" confirmed",()=>recordInfo("confirmation",a.slug,x.id),"clickable","go",true)).join("");
    const disputed=Boolean(s.disputes[s.count_date]);
    dialog(s.city+" · "+day(s.date),`<p>${esc(a.act)} · ${esc(s.venue)}</p>
      <div class="title">${disputed?"Reports disagree":fmt(s.sold)+" of "+fmt(s.cap)+" sold"}</div>${disputed?"":progress(s.pct)}
      ${pairs([["Sales target",fmt(s.target)],["Recent pace",s.pace==null?"—":fmt(s.pace,1)+" per day"],
        ["Needed",s.needed==null?"—":fmt(s.needed,1)+" per day"],["At current pace",fmt(s.projected)]])}
      <small>Estimate from the last two distinct count dates. Missing, conflicting or old data suspend the projection.</small>
      ${s.count_issues?.length?note(s.count_issues.join(" "),"notice"):""}
      ${reconcile}${budget}<h3>Ticket history</h3>${pts.length?pairs(pts):"No count yet."}${confirmations}
      ${touch?"<h3>Open steps</h3>"+touch:""}${p?"<h3>Budget inputs</h3>"+details("plan",p):""}`,
      (editing?action("Log count",()=>showDialog(s,slug),"quiet-btn","plus"):"")+
      (p?editBtn("plan",slug,p.id):action("Add budget",()=>form("plan",slug,"",{show:id}),"btn","plus")));
    if(!p)return;
    const slider=$("#scenario");
    slider.oninput=()=>{
      const sold=Number(slider.value),c=p.currency,scaled=x=>minor(x,data.scales[c]);
      const door=scaled(p.ticket)*BigInt(sold)-scaled(p.house);
      const share=door>0n?(door*minor(p.share,2)+5000n)/10000n:0n;
      const g=scaled(p.guarantee),gross=p.formula==="plus"?g+share:(g>share?g:share);
      const net=gross-scaled(p.costs);
      $("#sold-label").textContent=fmt(sold)+" tickets";
      $("#result").textContent=money(net,c)+" net";
      $("#result").className=net<0n?"high":"";
      $("#math").textContent=money(gross,c)+" payout − "+money(p.costs,c)+" costs";
    };
    slider.oninput();
  }
  function resolveCount(a,s,date,prior={}){
    const rows=s.counts.filter(r=>r.date===date);
    const amounts=[...new Set(rows.map(r=>r.sold))];
    const choices=amounts.map(n=>{
      const refs=rows.filter(r=>r.sold===n&&r.source?.trim()).map(r=>r.source);
      const eligible=refs.length&&(!s.cap||n<=s.cap);
      const description=(!refs.length?"Source missing":s.cap&&n>s.cap?"Above capacity":refs.join(" · "));
      return `<label class="choice"><input type="radio" name="sold" value="${esc(n)}" ${eligible?"":"disabled"}
        ${prior.sold===String(n)?"checked":""}><span><strong>${fmt(n)} sold</strong><br><small>${esc(description)}</small></span></label>`;
    }).join("");
    dialog("Resolve ticket count",`<p class="mute">${esc(a.act)} · ${esc(s.city)} · ${esc(date)}</p>
      <fieldset class="choices"><legend>Which count did you verify?</legend>${choices}</fieldset>
      ${field("count-proof","Confirmation reference",`<input name="evidence" id="count-proof" maxlength="320" value="${esc(prior.evidence)}">`,
        "Use a dated confirmation or document reference. Keep personal details out.",true)}
      ${note("Original reports stay in ticket history. A new report for this date will reopen the check. If neither figure is right, go back and log the correction first.")}`,
      action("Back",()=>tourInfo(a.slug,s.id),"quiet-btn")+submitButton("Review change"),el=>{
        const {sold,evidence}=Object.fromEntries(new FormData(el));
        if(!sold)return error("Choose a count you verified.");
        if(evidence.trim().length<8)return error("Add a specific confirmation reference of at least eight characters.");
        const doc={format:"mimh-operation-1",action:"confirm-count",act:a.slug,revision:a.revision,
          fingerprint:s.disputes[date],fields:{show:s.id,date,sold,evidence}};
        review(a,doc,"Confirm ticket count",[["Show",s.city+" · "+s.date],["Report date",date],
          ["Reports",amounts.map(n=>fmt(n)).join(" / ")],["Verified",fmt(Number(sold))+" sold"],
          ["Confirmation",evidence]],()=>resolveCount(a,s,date,{sold,evidence}));
      });
  }
  function vsControl(r){
    const gaps=Object.entries(r.currencies).filter(([,x])=>x.difference!=null&&x.difference!=="0");
    if(gaps.length)return gaps.map(([c,x])=>c+" "+x.difference).join(" · ");
    if(Object.values(r.currencies).some(x=>x.control==null))return "Control missing";
    return "Totals match";
  }
  function statementList(){
    const reports=all("royalties").sort((a,b)=>b.saved_at.localeCompare(a.saved_at));
    const rows=reports.map(r=>row(r.act,r.first_period+" – "+r.last_period,[
      [fmt(r.rows),"Rows"],[fmt(r.flagged),"To review",r.flagged?"high":""],
      [vsControl(r),"Difference",Object.values(r.currencies).some(x=>Number(x.difference))?"high":""]
    ],()=>statementInfo(act(r.slug),r))).join("");
    return listSection("Statements",rows||empty("Check your first statement",
      "Compare reported earnings with a catalog and the total on the distributor statement."),
      editing?action("Check file",statementForm,"quiet-btn","plus"):action("How to import",importHelp,"quiet-btn"));
  }
  function importHelp(){
    const slug=state.slug||first().slug;
    dialog("Import a statement",`<p>Open the local editor to choose a CSV or TSV file under Rights. The command line also supports preview, full exception export and a private saved summary.</p>
      <pre>python3 -m mimh -a ${esc(slug)} royalties statement.csv --catalog catalog.csv --control USD=244.21</pre>
      ${note("Use the control total on your own distributor statement. Add --save to keep the review, then rebuild the desk.")}
      <h3>Columns</h3><p>period, store, title, isrc, earnings, currency. Include artist, territory and quantity when available. Use one artist per file.</p>`);
  }
  function statementForm(slug=state.slug){
    if(typeof slug!=="string")slug=state.slug;
    if(!slug&&data.acts.length>1)return selectArtist(statementForm);
    const a=act(slug)||first();
    const input=(key,label,required,hint)=>field(key,label,`<input id="${key}" type="file" accept=".csv,.tsv,.txt" ${required?"required":""}>`,hint,true);
    dialog("Check statement",`<p class="mute">${esc(a.act)} · One artist per file</p>
      <div class="fields">${input("statement","Earnings export *",true,"CSV or TSV, up to 25 MB. Use period, store, title, isrc, currency and earnings.")}
      ${input("reference","Reference catalog",false,"Use title and isrc. Leave blank to compare with this artist’s rights checks.")}
      ${field("controls","Control totals",'<input id="controls" type="text" placeholder="USD=244.21 EUR=25">',"Optional. Enter the total credited on the statement for each currency, separated by spaces.",true)}</div>
      ${note("The preview stays in the local editor. Saving keeps a summary and up to 40 flagged lines. No income or payment is recorded.")}`,
      submitButton("Preview statement"),async el=>{
        const submit=$('button[type="submit"]',el);
        submit.disabled=true;
        const read=async id=>{
          const file=$("#"+id,el).files[0];
          if(!file)return null;
          if(file.size>25000000)throw new Error("Choose files up to 25 MB each.");
          return new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
        };
        try{
          const doc={act:a.slug,expected:$("#controls",el).value.split(/\s+/).filter(Boolean),
            text:await read("statement"),catalog:await read("reference")};
          const response=await window.reviewRoyaltyStatement(doc);
          if(!drawer.open||!el.isConnected)return;
          if(response.error)throw new Error(response.error);
          statementInfo(a,response.report,doc);
        }catch(e){
          if(drawer.open&&el.isConnected){error(e.message);submit.disabled=false}
        }
      });
  }
  function statementInfo(a,r,doc=null){
    const period=r.first_period===r.last_period?r.first_period:r.first_period+" – "+r.last_period;
    const moneyBlocks=Object.entries(r.currencies).map(([c,x])=>`<section class="royalty-panel">
      <p>Reported earnings · ${esc(c)}</p>
      <strong class="figure">${esc(x.earnings)}</strong>
      ${pairs([["Control",x.control??"Not supplied"],["Difference",x.difference??"—"],["Linked by ISRC",x.linked],
        ["Unmatched",x.unmatched],["Adjustments",x.adjustments],["Flagged rows, net",x.review]])}
      <details><summary>Stores, territories and sale months</summary>
      <h3>Top stores</h3>${pairs(x.stores)}<h3>Top territories</h3>${pairs(x.territories)}
      <h3>Latest sale months</h3>${pairs(x.periods)}</details></section>`).join("");
    const issues=r.issues.map(i=>`<div class="review-line">
      <strong>Line ${i.line} · ${esc(i.title||"Untitled")}</strong>
      <span>${esc(i.store)} · ${esc(i.territory)} · ${esc(i.period)} · ${esc(i.currency)} ${esc(i.earnings)}</span>
      <span class="small">${esc(i.isrc||"No ISRC")}${i.quantity?" · "+esc(i.quantity)+" units":""}</span>
      <p>${esc(i.reasons.join(" · "))}${i.same_as?" · matches line "+i.same_as:""}</p></div>`).join("");
    const message=`<p class="mute">${esc(a.act)} · ${esc(period)}${doc?" · Preview":""}</p>
      <div class="title">${fmt(r.flagged)} of ${fmt(r.rows)} rows to review</div>
      ${!r.artist_column?note("Artist column missing. Verify this statement belongs to "+a.act+" before saving.","notice"):""}
      ${note("Difference from control · "+vsControl(r),Object.values(r.currencies).some(x=>Number(x.difference))?"notice":"note")}
      <p>Reported earnings include every line. Possible repeats and adjustments still count. Verify these with the distributor.</p>
      ${pairs(Object.entries(r.reasons))}
      ${moneyBlocks}
      <h3>Catalog match</h3>${pairs([["Reference",r.reference],["Linked recordings",r.linked_recordings+" of "+r.reference_size],
        ["Absent from report",r.missing_recordings],["First absent IDs",r.absent_codes.join(", ")]])}
      ${note("A missing recording can reflect reporting lag or no activity. A matched ISRC does not verify ownership or payment.")}
      ${issues?"<h3>Flagged lines</h3>"+issues:""}
      ${r.flagged>r.issues.length?note("First 40 shown. Export all flagged lines with --exceptions from the CLI."):""}
      <details class="history"><summary>Source fingerprints</summary>${pairs([["Report",r.id],["Statement",r.source],["Catalog",r.catalog]])}</details>`;
    if(doc)return dialog("Review statement",message,action("Back",()=>statementForm(a.slug),"quiet-btn")+submitButton("Save summary"),async el=>{
      const submit=$('button[type="submit"]',el);
      submit.disabled=true;
      try{
        const result=await window.reviewRoyaltyStatement({...doc,save:r.id});
        if(result.error)throw new Error(result.error);
        a.royalties=result.recent;data.vault=result.vault;
        if(el.isConnected)drawer.close();
        render();notify("Saved review · "+a.act);
      }catch(e){if(el.isConnected){error(e.message);submit.disabled=false}}
    });
    const task=()=>form("task",a.slug,"",{owner:a.owner,name:"Review royalties · "+period,
      evidence:"Statement SHA-256 "+r.source,notes:fmt(r.flagged)+" rows flagged · "+vsControl(r)});
    dialog("Royalty review",message,action("Assign follow-up",task,"btn","plus"));
  }
  function rights(){
    const rs=records("right").sort((a,b)=>(a.due||"9999").localeCompare(b.due||"9999"));
    return summary([["Recordings",new Set(rs.map(r=>r.slug+"|"+r.isrc)).size],
      ["Needs review",rs.filter(x=>["requested","review"].includes(x.stage)).length],
      ["Issues",rs.filter(x=>x.stage==="issue").length],["Verified",rs.filter(x=>x.stage==="verified").length]])+
      `<p class="intro">Check the recording and the underlying work separately. A missing match is a lead to investigate. Only a person can verify the supporting record.</p>`+
      statementList()+listSection("Rights checks",rs.map(x=>row(x.name,x.act+" · "+x.isrc,
        [[human(x.check).replace(/^Mlc$/,"MLC").replace(/^Pro$/,"PRO"),x.scope],[human(x.stage),x.owner,x.stage==="issue"?"high":""],
        [day(x.due),"Follow-up"]],()=>recordInfo("right",x.slug,x.id))).join("")||
        empty("No checks yet","Add a check manually or import a catalog with the CLI."),newBtn("right"))+
      `<details class="history"><summary>Import a catalog for review</summary>
      <p>Start with a CSV containing title, isrc, writers, splits and an optional iswc. Preview before adding --commit.</p>
      <pre>python3 -m mimh -a ${esc(first().slug)} catalog catalog.csv --checks splits,master,publishing --owner Manager --due YYYY-MM-DD</pre></details>`;
  }
  function tasks(){
    const rs=records("task").sort((a,b)=>(a.due||"9999").localeCompare(b.due||"9999"));
    const areas=["Approvals","Calls","People","Releases","Data"];
    return listSection("Team tasks",rs.map(x=>row(x.name,x.act,[[x.owner, x.priority],[human(x.stage)],[day(x.due)]],
         ()=>recordInfo("task",x.slug,x.id))).join("")||empty("No manual tasks","Capture a follow-up, assign it and record its source."),newBtn("task"))+
      areas.map(area=>{
        const items=queue().filter(q=>q.area===area);
        return items.length?listSection(area,items.map(qRow).join("")):"";
      }).join("");
  }
  const vaultEntries = ()=>(data.vault?.entries||[]).filter(e=>!state.slug || e.slug===state.slug);
  const noteTitle = e=>e.categories[0]==="Roster"?e.name:
    e.slug&&e.name.startsWith(act(e.slug).act+" · ")?e.name.slice(act(e.slug).act.length+3):e.name;
  const vaultFind = name=>vaultEntries().find(v=>v.name===name);
  function vaultHelp(){
    dialog("Open in Obsidian",`<h3>Open the Vault folder</h3>
      <p>Choose Open folder as vault and select the Vault folder beside the roster file. Start with Readme and Manager review. On an artist file, follow the links to shows, terms or meetings.</p>
      ${note("Private manager workspace. Keep its linked files together and share only a separate, reviewed artist update.")}
      <h3>Write in your own notes</h3>
      <p>Create a new note with a template or type below My notes in a generated file. Changes there survive a refresh. Changes higher up are held for review. To change an amount, deadline or approval, use the desk.</p>
      <h3>Refresh locally</h3>
      <pre>${data.demo?"python3 examples/demo.py":"python3 -m mimh desk"}</pre>
      <p>Use the local editor for quick capture. The note body stays out of the HTML snapshot.</p>`);
  }
  function vaultView(){
    const lib=data.vault;
    if(!lib||lib.error)return note(lib?.error||"Rebuild the desk to load the vault.","notice");
    const source=vaultEntries();
    const target=vaultFind(state.slug?lib.artists[state.slug]:lib.cover);
    const lists=[...new Set(source.flatMap(x=>x.categories))].sort();
    const title=state.slug?first().act:"Manager review";
    const top=`<section class="callout"><div><div class="lead">Obsidian · ${fmt(source.length)} linked notes</div>
      <h2>${esc(title)}</h2><p>${state.slug?"Follow the artist’s links from release plans to decisions, terms and source notes.":"Open this week’s reviews and follow a decision back to the people and records behind it."}</p></div>
      ${target?action(state.slug?"Open profile":"Open review",()=>vaultOpen(target),"black-btn","arrow",true):""}</section>`;
    return top+(lib.conflicts?note(fmt(lib.conflicts)+" edited record(s) kept intact. Run the vault check before relying on older copies.","notice"):"")+
      `<section class="block"><div class="panel-title"><h2>Notes</h2><div class="actions">
      ${action("Vault guide",vaultHelp,"text-btn","help")}
      ${editing?action("New note",()=>newNote(),"quiet-btn","plus"):""}</div></div>
      <div class="tools vault-filters"><input id="vault-query" type="search" aria-label="Search vault" placeholder="Search notes and links" value="${esc(state.term)}">
       <select id="vault-category" aria-label="Category">${options([["","All categories"],...lists.map(v=>[v,v])],state.cat)}</select></div>
      <div id="vault-list">${vaultList()}</div></section>`;
  }
  function vaultList(){
    const q=(state.term||"").toLowerCase();
    const entries=vaultEntries().filter(e=>(!state.cat||e.categories.includes(state.cat))&&
       [e.name,e.path,e.body,e.date,...e.categories].join(" ").toLowerCase().includes(q));
    entries.sort((a,b)=>Number(!!b.captured)-Number(!!a.captured)||
       Number(b.categories.includes("Reviews"))-Number(a.categories.includes("Reviews"))||
       Number(b.categories.includes("Roster"))-Number(a.categories.includes("Roster"))||
       (b.date||"").localeCompare(a.date||"")||a.name.localeCompare(b.name));
    return `<p class="small tally" aria-live="polite">${fmt(entries.length)} ${entries.length===1?"note":"notes"}</p>`+
      (entries.slice(0,state.limit).map(e=>row(noteTitle(e),e.slug?act(e.slug).act:"All talent",[
        [e.categories[0]], [e.path.split("/")[0]], [e.conflict?"Review edit":e.captured?"Handwritten":e.date?day(e.date):"Linked note"]
      ],()=>vaultOpen(e))).join("")||empty("No matching notes","Try a broader search or another category."))+
      (entries.length>state.limit?action("Show more ("+fmt(entries.length-state.limit)+")",()=>{state.limit+=25;refreshVaultList()},"link","plus"):"");
  }
  function refreshVaultList(){
    $("#vault-list").innerHTML=vaultList();cleanHandlers();
  }
  shell.addEventListener("input",e=>{
    if(e.target.id!=="vault-query"&&e.target.id!=="vault-category")return;
    state.term=$("#vault-query").value;state.cat=$("#vault-category").value;
    state.limit=12;refreshVaultList();
  });
  function vaultOpen(entry,previous=[]){
    const notes=vaultEntries(), allNames=new Map(notes.map(x=>[x.name,x]));
    const open=e=>vaultOpen(e,[...previous,entry].slice(-20));
    const links=notes.filter(n=>n!==entry&&n.body.includes("[["+entry.name+"]]"));
    const unescape=s=>s.replace(/&#(91|93|96|42|95|92);/g,(_,n)=>String.fromCharCode(Number(n)))
      .replaceAll("&lt;","<").replaceAll("&gt;",">").replaceAll("&amp;","&");
    const inline=s=>s.split(/(\[\[[^\]]+?\]\])/).map(part=>{
      if(!part.startsWith("[["))return esc(unescape(part));
      const title=part.slice(2,-2),other=allNames.get(title);
      if(other)return action(title,()=>open(other),"wiki-link");
      const type=notes.some(x=>x.categories.includes(title));
      if(type||/^\d{4}-\d\d-\d\d$/.test(title))return action(type?title:day(title),()=>{
        drawer.close();state.cat=type?title:"";state.term=type?"":title;state.limit=12;render();$("#vault-query").focus();
      },"wiki-link");
      return esc(title);
    }).join("");
    const blocks=entry.body.split("\n\n");
    const body=blocks.map((block,i)=>{
      if(block.startsWith("![[")||block.startsWith("[Review the dated artist update]"))return "";
      if(block.startsWith("## "))return blocks[i+1]?.startsWith("![[")?"":"<h3>"+inline(block.slice(3))+"</h3>";
      if(block.startsWith("- "))return "<ul>"+block.split("\n").map(s=>"<li>"+inline(s.slice(2))+"</li>").join("")+"</ul>";
      return "<p>"+inline(block)+"</p>";
    }).join("");
    dialog(noteTitle(entry),`<div class="doc"><small>${esc(entry.path)}</small>${body}
      ${links.length?"<h3>Linked from</h3>"+links.map(e=>action(e.name,()=>open(e),"clickable","go",true)).join(""):""}</div>`,
      (previous.length?action("Back",()=>vaultOpen(previous[previous.length-1],previous.slice(0,-1)),"quiet-btn"):"")+
      action("Vault guide",vaultHelp,"quiet-btn","help"));
  }
  function newNote(slug=state.slug,previous={}){
    if(!slug&&data.acts.length>1)return selectArtist(s=>newNote(s));
    const a=act(slug)||first();
    const kinds=["journal","meeting","project","decision","review"];
    const body=`<p>${esc(a.act)} · Private vault note</p><div class="fields">
       ${field("note-title","Title",`<input name="title" id="note-title" required maxlength="120" value="${esc(previous.title)}">`,"",true)}
       ${field("note-kind","Template",`<select id="note-kind" name="kind">${options(kinds.map(k=>[k,human(k)]),previous.kind)}</select>`)}
       ${field("note-day","Date",`<input id="note-day" name="day" type="date" required value="${esc(previous.day||a.today)}">`)}
       ${field("note-body","Notes",`<textarea id="note-body" rows="8" required maxlength="30000" name="body">${esc(previous.body)}</textarea>`,"Use Markdown and [[links]]. Your writing stays out of the roster HTML and agent context.",true)}
       </div>`;
    dialog("New note",body,submitButton("Review note"),el=>{
      const doc={...Object.fromEntries(new FormData(el)),act:a.slug};
      dialog("Review note",`<p>${esc(a.act)} · ${esc(doc.day)}</p><div class="title">${esc(doc.title)}</div>
        <p class="detail">${esc(doc.body)}</p>${note("This creates a Markdown note. It cannot approve anything or change the business records.")}`,
        action("Back",()=>newNote(a.slug,doc),"quiet-btn")+submitButton("Save note"),async formEl=>{
          const submit=$('button[type="submit"]',formEl);submit.disabled=true;
          try{
            const result=await window.captureVaultNote(doc);
            if(result.error){
              if(!result.saved)submit.disabled=false;
              error((result.saved?"Note saved. Reopen the desk. ":"")+result.error);return;
            }
            data.vault=result.vault;drawer.close();state.term=state.cat="";render();
            notify("Saved to Notes · "+a.act);
          }catch(e){error("Check the vault before retrying.")}
        });
    });
  }
  function activity(){
    const entries=all("activity").sort((a,b)=>b.at.localeCompare(a.at)||b.seq-a.seq);
    return `<p class="intro">Latest 50 journal entries per artist. Each entry keeps the record as it was when saved. Open an entry to inspect the source.</p>`+
      (entries.map(x=>`<details class="history"><summary><strong>${esc(data.kinds[x.kind])} · ${esc(display(x.body))}</strong>
        <span class="small">${esc(x.act)} · ${esc(x.operator)} · ${esc(new Date(x.at).toLocaleString())} · v${x.seq}</span></summary>
        ${details(x.kind,x.body)}</details>`).join("")||empty("No recorded changes","Save a record to begin its history."));
  }
  function details(kind,x){
    return pairs([["ID",x.id],...Object.entries(data.schemas[kind]).filter(([,f])=>f.kind!=="digest").map(([key,f])=>[f.label,x[key]])]);
  }
  function recordInfo(kind,slug,id){
    const a=act(slug),x=a.records[kind][id];
    if(["commitment","opportunity","insight","experiment","bulletin"].includes(kind))return workflowInfo(kind,a,x);
    let buttons=data.immutable.includes(kind)?"":editBtn(kind,slug,id);
    if(kind==="receipt"&&!Object.values(a.records.reversal).some(r=>r.receipt===id)){
      buttons+=action("Reverse receipt",()=>form("reversal",slug,"",{receipt:id}),"quiet-btn");
    }
    dialog(data.kinds[kind],`<p class="mute">${esc(a.act)}</p><div class="title">${esc(display(x))}</div>${details(kind,x)}`,buttons);
  }
  function newBtn(kind){
    return action("Add "+data.kinds[kind].toLowerCase(),()=>form(kind),"quiet-btn","plus");
  }
  function editBtn(kind,slug,id){
    return action("Edit "+data.kinds[kind].toLowerCase(),()=>form(kind,slug,id));
  }
  function choose(){
    const types=Object.keys(data.kinds).filter(k=>k!=="confirmation");
    dialog("Add record",`<div class="picks">${types.map(k=>action(data.kinds[k],()=>form(k),"","go",true)).join("")}
      ${editing?action("New show",()=>showDialog(),"","go",true):""}</div>
      ${note(editing?"Changes stay on this computer.":"You can prepare a changes file here. Open the local editor for direct entry.")}`);
  }
  function selectArtist(fn){
    dialog("Choose artist",data.acts.map(a=>action(a.act,()=>fn(a.slug),"clickable","go",true)).join(""));
  }
  function formField(k,f,value,a){
    const id="f-"+k, common=`id="${id}" name="${k}" ${f.required?"required":""}`;
    let control="",hint=f.hint;
    if(f.kind.startsWith("ref:")||f.kind==="show"||f.kind==="choice"){
      let opts;
      if(f.kind==="choice")opts=f.options.map(v=>[v,human(v)]);
      else if(f.kind==="show")opts=a.tour.map(x=>[x.id,x.city+" · "+x.date+" · "+x.id]);
      else{
        const ref=f.kind.split(":")[1];
        opts=Object.values(a.records[ref]).map(x=>[x.id,display(x)+" · "+x.id]);
        if(!opts.length)hint="Add a "+data.kinds[ref].toLowerCase()+" first.";
      }
      if(!f.required||!f.default)opts.unshift(["",f.required?"Choose…":"None"]);
      control=`<select ${common}>${options(opts,value)}</select>`;
    }else if(f.kind==="textarea")control=`<textarea ${common} maxlength="2000">${esc(value)}</textarea>`;
    else {
      const type = f.kind==="date"?"date":"text";
      const extra = f.kind==="count"?'inputmode="numeric" pattern="[0-9]+"':
        ["money","percent"].includes(f.kind)?'inputmode="decimal" pattern="[0-9]+([.][0-9]+)?"':"";
      control=`<input type="${type}" ${common} ${extra} value="${esc(value)}" maxlength="320">`;
    }
    return field(id,f.label+(f.required?" *":""),control,hint,["name","evidence","usage","next","entry","disclosure","interest","consent","reference"].includes(k)||f.kind==="textarea");
  }
  const submitButton = title=>`<button type="submit" class="btn">${esc(title)} ${icon("arrow",17)}</button>`;
  function form(kind,slug=state.slug,id="",seed={}){
    if(!slug&&data.acts.length>1)return selectArtist(s=>form(kind,s,id,seed));
    const a=act(slug)||first(),old=id?a.records[kind][id]:{},schema=data.schemas[kind];
    const needs=Object.values(schema).find(f=>f.required&&f.kind.startsWith("ref:")&&!Object.keys(a.records[f.kind.slice(4)]).length);
    if(needs){
      const ref=needs.kind.slice(4);
      return dialog(data.kinds[kind],note(a.act+" needs a "+data.kinds[ref].toLowerCase()+" to link this entry to."),
            action("Add "+data.kinds[ref].toLowerCase(),()=>form(ref,a.slug)));
    }
    if(kind==="plan"&&!a.tour.length)return dialog("Show budget",note("Create a show before entering a budget."),
      editing?action("New show",()=>showDialog(null,a.slug)):"");
    const content = Object.entries(schema).map(([k,f])=>{
      const defaultValue=k==="date"&&kind!=="variant"?a.today:k==="owner"?a.owner:f.default;
      const val=seed[k]??(k==="evidence"?"":old[k]??defaultValue);
      if(kind==="insight" && id && ["area","name","detail","action","replaces"].includes(k)){
        return `<input type="hidden" name="${k}" value="${esc(val)}">`+(k==="name"||k==="detail"?`<p class="full">${esc(val)}</p>`:"");
      }
      return formField(k,f,val,a);
    }).join("");
    const subtitle=`<p class="intro">${esc(a.act)} · ${id?esc(id)+" · ":""}* Required${!editing?" · Prepare an offline change":""}</p>`;
    dialog((id?"Edit ":"Add ")+data.kinds[kind].toLowerCase(),subtitle+`<div class="fields">${content}</div>`,submitButton("Review change"),el=>{
      const values=Object.fromEntries(new FormData(el));
      for(const [k,f] of Object.entries(schema)){
        values[k]=values[k].trim();
        if(f.required&&!values[k])return error(f.label+" is required.");
      }
      if(values.evidence.length<5)return error("Add a specific source or proof reference.");
      if(values.currency&&!Object.hasOwn(data.scales,values.currency.toUpperCase()))return error("Unsupported currency code.");
      const patch=Object.fromEntries(Object.entries(values).filter(([k,v])=>!id||k==="evidence"||v!==old[k]));
      const change={kind,set:patch,edit:Boolean(id)};
      if(id)change.id=id;
      review(a,{format:"mimh-changes-1",act:a.slug,revision:a.revision,changes:[change]},
        data.kinds[kind]+(id?" · "+id:""),Object.entries(kind==="bulletin"?values:patch).map(([k,v])=>[schema[k].label,v||((id&&old[k])?"Clear field":"")]),
        ()=>form(kind,a.slug,id,values));
    });
  }
  function review(a,doc,label,fields,back){
    const explanation=editing?"Save this entry locally. No messages, payments or model runs will be triggered.":
      "This snapshot cannot write to the journal. Download the change, review it with the CLI, then commit it locally.";
    dialog("Review change",`<p class="mute">${esc(a.act)} · revision ${a.revision}</p><div class="title">${esc(label)}</div>
      ${pairs(fields)}${note(explanation)}`,action("Back",back,"quiet-btn")+submitButton(editing?"Save locally":"Download change"),async formEl=>{
      if(!editing){
        const filename=a.slug+".changes.json";
        const url=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
        const anchor=document.createElement("a");anchor.href=url;anchor.download=filename;
        document.body.append(anchor);anchor.click();anchor.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
        const root=data.demo?"MIMH_ACTS=examples/demo-acts ":"";
        const command=`${root}python3 -m mimh -a ${a.slug} apply ${filename}`;
        dialog("Apply the change",`<p>Move <b>${esc(filename)}</b> into the project folder. ${data.demo?"First create the fictional demo with <code>python3 examples/demo.py</code>. ":""}Run the preview, then confirm the result before committing.</p>
          <pre>${esc(command)}\n${esc(command)} --commit\n${data.demo?"python3 examples/demo.py":"python3 -m mimh desk"}</pre>
          ${note("This snapshot has not changed. Use a fresh snapshot after each commit.")}`,action("Close",()=>drawer.close()));
        return;
      }
      const submit=$('button[type="submit"]',formEl); submit.disabled=true;
      try{
        const res=await window.saveManagementChange(doc);
        if(res.error){
          if(res.saved){error("Saved, but unable to rebuild the snapshot. Reopen the desk. "+res.error);return;}
          submit.disabled=false; error(res.error);return;
        }
        const i=data.acts.findIndex(x=>x.slug===a.slug);
        data.vault=res.vault;data.acts[i]={...res.act,links:{}};data.built=Date.now()/1000;
        drawer.close();render();notify("Saved · "+a.act);
      }catch(e){error("Could not confirm the save. Reopen the desk and check History before retrying.")}
    });
  }
  function operation(a,title,actionName,fields,fingerprint,back,extra=""){
    const body = fields.map(([key,label,type,value="",hint=""])=>formField(key,{label,kind:type,required:!["owner","due","venue","cap"].includes(key),hint},value,a)).join("");
    const heading=`<p class="intro">${esc(a.act)} · ${esc(extra||"Local entry")}</p>`;
    dialog(title,heading+`<div class="fields">${body}</div>`,submitButton("Review change"),el=>{
      const values=Object.fromEntries(new FormData(el));
      const doc={format:"mimh-operation-1",action:actionName,act:a.slug,revision:a.revision,fingerprint,fields:values};
      const request=actionName==="answer"?a.queue.find(r=>r.fingerprint===fingerprint)?.approval:null;
      const checks=request?[["Recipient",request.to],["Source",request.source],["Channel",request.channel],["Exact draft",request.body],
           ["Media",request.media_url],["Checks",request.lint?.join("\n")],
           ["Options",request.call?.options?.map((v,i)=>"abcd"[i]+") "+v).join("\n")]]:[];
      review(a,doc,title,[[extra?"Item":"",""+extra],...checks,...fields.map(([k,label])=>[label,values[k]])],
          ()=>operation(a,title,actionName,fields.map(([k,l,t,_,h])=>[k,l,t,values[k],h]),fingerprint,back,extra));
    });
  }
  function ticketChoice(r,prior=""){
    const a=act(r.slug),x=r.approval,c=x.call.card;
    const options=c.options.map((v,i)=>`<label class="choice"><input type="radio" name="answer" value="${"ab"[i]}" required ${prior==="ab"[i]?"checked":""}><span>${esc(v)}</span></label>`).join("");
    dialog("Record answer",`<p class="small">${esc(a.act)} · ${esc(x.id)}</p><div class="title">${esc(c.question)}</div>
      <fieldset class="choices"><legend>Choose one option</legend>${options}</fieldset>
      ${note("Any draft will appear as a separate pending item. This choice cannot approve copy or send anything.")}`,
      submitButton("Review change"),el=>{
        const answer=new FormData(el).get("answer");
        if(!["a","b"].includes(answer))return;
        const doc={format:"mimh-operation-1",action:"answer",act:a.slug,revision:a.revision,
          fingerprint:r.fingerprint,fields:{answer}};
        review(a,doc,"Record answer",[["Question",c.question],["Decision",c.options["ab".indexOf(answer)]],
          ["Decision code",x.id]],()=>ticketChoice(r,answer));
      });
  }
  function operate(r,kind){
    if(kind==="answer"&&r.approval?.call?.card)return ticketChoice(r);
    const a=act(r.slug),proof=["evidence","Confirmation reference","text","","Enter at least eight characters."];
    const choices=r.approval?.call?.options?.map((v,i)=>"abcd"[i]+") "+v).join(" · ");
    let title="Confirm step",fields=[proof],extra=r.title;
    if(kind==="answer"){
      title="Record answer";
      fields=[["answer","Decision","textarea","",choices||"Yes or no, or describe the changes. No draft is sent."]];
      extra+=" · "+r.approval.id;
    }else if(kind==="confirm"){
      title="Confirm date or owner";fields=[["due","Confirmed due date","date"],["owner","Confirmed owner","text"],proof];
    }else if(kind==="show"||kind==="release")extra+=" · "+human(r.legacy.step);
    else if(kind==="call")title="Close item";
    else if(kind==="travel")title="Confirm booking";
    else if(kind==="touch")title="Log contact today";
    operation(a,title,kind,fields,r.fingerprint,null,extra);
  }
  function showDialog(show=null,slug=state.slug){
    if(!slug&&data.acts.length>1)return selectArtist(s=>showDialog(show,s));
    const a=act(slug)||first();
    if(show)operation(a,"Log count","count",[
      ["id","Show ID","text",show.id],["date","Count date","date",show.date<a.today?show.date:a.today],
      ["sold","Paid tickets","count"],["source","Count source","text"]],"",null,show.city+" · "+show.date);
    else operation(a,"New show","new-show",[["city","City","text"],["date","Show date","date"],
        ["venue","Venue","text"],["cap","Capacity","count"]],"",null);
  }
  /* Workflow screens */
  route();
})();
