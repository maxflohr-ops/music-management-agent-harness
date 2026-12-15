
  function workflowStrip(){
    const checks=all("commitments").filter(x=>x.review_on), leads=all("opportunities").filter(x=>x.review_on);
    const labs=all("experiments").filter(x=>x.stage!=="closed");
    if(!checks.length&&!leads.length&&!labs.length)return "";
    return `<div class="workflow-strip">${[
      ["follow","Follow-through",checks.length],["pipeline","Open opportunities",leads.length],
      ["lab","Open experiments",labs.length],["portal","Portal drafts",records("bulletin").filter(x=>x.stage==="draft").length]
    ].map(([target,label,total])=>`<button ${on(()=>jump(target))}>${icon(target)}<span>${esc(label)}</span><b>${total}</b></button>`).join("")}</div>`;
  }
  function pickArtist(fn){
    if(current().length===1)return fn(first());
    selectArtist(slug=>fn(act(slug)));
  }
  function importButton(mode){
    return action(mode==="listings"?"Find matches":"Import file",()=>pickArtist(a=>importForm(a,mode)),"quiet-btn","up");
  }
  function importForm(a,mode,exp=""){
    const formats={
      mail:["Email · follow-up",".eml","Select an exported email with this artist in the subject. Only headers inform the proposal. Import the original before a reply."],
      pitch:["Email · opportunity",".eml","Start a new lead from this artist’s email subject or match a reply to the existing thread."],
      radar:["Prospects · CSV",".csv","Use artist, ref, thread, at, name, partner and channel. A later reply or conflict needs the same thread and a new ref."],
      listings:["Discover from shows · CSV",".csv","Match show tags to current artist references. Include profile, headliner, venue, market, show_date, support, tags and evidence."],
      inbox:["Source events · JSON",".json","Use a single-artist mimh-inbox-1 export. This updates availability across that source, including records with no new events."],
      queue:["Phone Lab queue · JSON",".json","Select a labelled export. Only names, opening hooks and fingerprints enter review. No upload, scheduling or posting."],
      results:["Measured results · CSV",".csv","Use artist, experiment, variant, channel, start, date, views, the primary metric and evidence. Leave unmeasured results out."]
    };
    const choices=exp?["queue","results"]:["mail","pitch","inbox","radar","listings"];
    const heading=exp?a.act+" · "+a.records.experiment[exp].name:a.act;
    const label=formats[mode];
    if(!editing)return dialog("Import locally",`<h3>${esc(heading)}</h3>${note("Open Manager.command to preview and save imports. Files stay on your computer.")}<h3>${esc(label[0])}</h3><p>${esc(label[2])}</p>`);
    dialog("Import locally",`<p class="intro">${esc(heading)}</p><div class="fields">${field("source-mode","Source format",`<select id="source-mode">${options(choices.map(k=>[k,formats[k][0]]),mode)}</select>`,label[2],true)}
      ${field("source-file","Local export",`<input required id="source-file" type="file" accept="${label[1]}">`,"Up to 5 MB. Confirm the artist and source before saving.",true)}</div>`,submitButton("Preview import"),async el=>{
        const file=$("#source-file",el).files[0]; if(!file||file.size>5000000)return error("Choose one file up to 5 MB.");
        try{
          const text=await file.text(),req={act:a.slug,revision:a.revision,experiment:exp,mode,text};
          const res=await window.reviewWorkflow(req);
          if(!drawer.open||!el.isConnected)return;
          if(res.error)return error(res.error);
          const p=res.preview, entries=p.results;
          const body=`<div class="title">${esc(a.act)}</div><p>${entries.length} ${entries.length===1?"change":"changes"} · ${p.skipped||0} skipped</p>`+
            (p.warnings||[]).map(w=>note(w,"notice")).join("")+
            entries.map(x=>`<details class="history"><summary>${esc(data.kinds[x.kind])} · ${esc(display(x.record))}</summary>${details(x.kind,x.record)}</details>`).join("")+
            note("Review each change and the source. This saves only to the selected profile.");
          dialog("Review import",body,action("Back",()=>importForm(a,mode,exp),"quiet-btn")+
            (entries.length?submitButton("Save import"):""),async el2=>{
              const button=$('button[type="submit"]',el2);button.disabled=true;
              try{
                const result=await window.reviewWorkflow({...req,commit:p.digest});
                if(result.error)return error((result.saved?"Saved. Reopen the desk. ":"")+result.error);
                if(!result.ok)return error("Reopen the desk to review the latest journal.");
                data.vault=result.vault;data.acts[data.acts.indexOf(a)]={...result.act,links:{}};data.built=Date.now()/1000;
                drawer.close();render();notify("Imported · "+a.act);
              }catch(e){error("Check History before retrying the import.")}
            });
        }catch(e){error("Could not read the export. Check its format and try again.")}
      });
    $("#source-mode").onchange=e=>importForm(a,e.target.value,exp);
  }
  function pipeline(kind){
    const leads=kind==="opportunity";
    const items=all(leads?"opportunities":"commitments");
    const activeRows=items.filter(x=>x.review_on);
    const alerts=activeRows.filter(x=>x.urgent);
    const filters=leads?{
      Open:x=>x.review_on, Check:x=>x.urgent, "Needs contact":x=>x.review_on&&!x.contact,
      Pitched:x=>["contacted","replied"].includes(x.stage), Closed:x=>!x.review_on
    }:{
      Open:x=>x.review_on, "My move":x=>x.stage==="open"||x.stage==="replied",
      Waiting:x=>x.stage==="waiting", Closed:x=>!x.review_on
    };
    const selected=Object.hasOwn(filters,state.cat)?state.cat:"Open";
    const toolbar=Object.entries(filters).map(([label,fn])=>`<button class="filter" aria-pressed="${label===selected}" ${on(()=>{state.cat=label;render()})}>${esc(label)} <span>${items.filter(fn).length}</span></button>`).join("");
    const q=items.filter(filters[selected]).sort((a,b)=>Number(b.urgent)-Number(a.urgent) ||
      a.review_on.localeCompare(b.review_on) || (a.show_date||"").localeCompare(b.show_date||"") || a.name.localeCompare(b.name));
    const counters=leads?[["In play",activeRows.length],["Needs review",alerts.length],["Won",items.filter(x=>x.stage==="won").length]]:
      [["Open commitments",activeRows.length],["Waiting on others",activeRows.filter(x=>x.stage==="waiting").length],["Verified",items.filter(x=>x.stage==="verified").length]];
    const cases=leads?"":all("cases").map(c=>`<button class="wf-case" ${on(()=>dialog(c.name,
        `<p class="intro">${esc(c.act)} · ${c.open} of ${c.total} open</p>`+c.ids.map(id=>{
            const item=act(c.slug).commitments.find(r=>r.id===id);
            return action(item.name+" · "+human(item.stage),()=>recordInfo("commitment",c.slug,id),"clickable","go",true);
        }).join("")))}>
        <span><small>${esc(c.act)} · Case</small><strong>${esc(c.name)}</strong></span>
        <span>${c.open} of ${c.total} open ${icon("go",16)}</span></button>`).join("");
    return `<div class="between wf-tools"><div class="actions">${newBtn(kind)}${importButton(leads?"radar":"mail")}${leads?importButton("listings"):""}</div>
        <input aria-label="Search ${leads?"opportunities":"commitments"}" type="search" id="wf-search" placeholder="${leads?"Partner, city or artist":"Person or commitment"}"></div>`+
      summary(counters)+cases+`<div class="filters">${toolbar}</div><div class="wf-list">`+q.map(x=>{
        const lookup=[x.name,x.act,x.partner,x.owner,x.market,x.case_name,x.channel,x.rating,x.status,x.stage,x.show_date,x.notes,x.fit].join(" ").toLowerCase();
        return `<button class="wf-row" data-match="${esc(lookup)}" ${on(()=>recordInfo(kind,x.slug,x.id))}>
        <span><strong>${esc(x.name)}</strong><small>${esc([x.act,x.partner,leads?human(x.channel):x.case_name].filter(Boolean).join(" · "))}</small></span>
        <span>${esc(leads?human(x.stage):x.owner)}<small>${esc(leads?(x.show_date?day(x.show_date)+" · ":"")+human(x.rating||""):"Owner")}</small></span>
        <span class="${x.urgent?"high":""}">${esc(human(x.status))}<small>${esc(x.review_on?"Review "+day(x.review_on):"Closed")}</small></span>${icon("go",16)}</button>`;
      }).join("")+`<div class="empty" id="wf-none" ${q.length?"hidden":""}><h3>No matching records</h3><p>${leads?"Import a prospect list or check show listings against the artist’s current direction.":"Track a commitment from an email, deal or meeting. Set a date to check back."}</p></div></div>`;
  }
  document.addEventListener("input",e=>{
    if(e.target.id!=="wf-search")return;
    const q=e.target.value.trim().toLowerCase();
    let count=0;
    for(const row of document.querySelectorAll("[data-match]")){
      row.hidden=!row.dataset.match.includes(q);
      if(!row.hidden)count++;
    }
    $("#wf-none").hidden=!!count;
  });

  function workflowInfo(kind,a,x){
    let extra="",foot="",main="";
    const id=x.id, slug=a.slug;
    if(["commitment","opportunity"].includes(kind)){
      const isLead=kind==="opportunity";
      const r=(isLead?a.opportunities:a.commitments).find(t=>t.id===id);
      main=note(r.recommendation||r.outcome||r.proof||"Closed",r.urgent?"notice":"note")+
        pairs([["Status",human(r.status)],["Source",human(r.source_status)],["Review",r.review_on]]);
      if(r.disputed==="yes"&&r.notes)main+=`<p class="detail">${esc(r.notes)}</p>`;
      if(r.opportunity)extra+=mini("See opportunity",()=>recordInfo("opportunity",slug,r.opportunity));
      if(r.deal)extra+=mini("See linked deal",()=>dealInfo(slug,r.deal));
      if(isLead){
        const linked=a.commitments.filter(y=>y.opportunity===id);
        if(linked.length)extra+="<h3>Follow-through</h3>"+linked.map(y=>action(y.name,()=>recordInfo("commitment",slug,y.id),"clickable","go",true)).join("");
        const refs=a.intelligence.related[id]||[];
        if(refs.length)extra+="<h3>Artist context</h3>"+refs.map(ref=>action(a.records.insight[ref].name,()=>recordInfo("insight",slug,ref),"clickable","go",true)).join("");
        if(!r.review_on)extra+=mini("Keep a lesson",()=>form("insight",slug,"",{name:r.partner,area:"relationship",detail:r.outcome,evidence:r.evidence}));
        if(r.review_on)foot+=action("Track follow-up",()=>form("commitment",slug,"",{name:r.name,partner:r.partner,due:r.review_on,deal:r.deal,opportunity:id}),"quiet-btn");
      }
    }else if(kind==="experiment"){
      const exp=a.experiments.find(v=>v.id===id);
      main=note(exp.recommendation);
      extra=`<h3>Creative variations</h3>`+cutRows(a,exp);
      if(x.stage!=="closed")foot+=action("Import cuts or results",()=>importForm(a,"queue",id),"quiet-btn")+action("Add variant",()=>form("variant",slug,"",{experiment:id}),"quiet-btn");
      else foot+=action("Keep a lesson",()=>form("insight",slug,"",{name:x.name,area:"campaign",detail:x.learning,evidence:x.evidence}),"quiet-btn");
    }else if(kind==="insight"){
      const info=a.intelligence.insights.find(r=>r.id===id);
      main=note(info.recommendation,info.status==="Conflict"?"notice":"note");
      if(!["Archived","Superseded"].includes(info.status))
        foot+=action("New direction",()=>form("insight",slug,"",{area:x.area,name:x.name,replaces:id,stage:"confirmed"}),"quiet-btn");
      if(x.replaces)extra+=mini("Previous account",()=>recordInfo("insight",slug,x.replaces));
    }else if(kind==="bulletin"){
      main=note("Only visible, unexpired items enter the next export. Review the exact words and dates before clearing them.");
      if(x.stage==="draft"&&x.expires)foot+=action("Review for portal",()=>form("bulletin",slug,id,{stage:"visible"}),"quiet-btn");
    }
    dialog(data.kinds[kind],`<p class="mute">${esc(a.act)}</p><div class="title">${esc(x.name)}</div>`+main+extra+details(kind,x),
        foot+editBtn(kind,slug,id));
  }


  function intelligenceView(){
    return `<div class="between wf-tools"><p>Check the sources behind creative direction, relationships and goals.</p>${newBtn("insight")}</div>`+
      current().map(a=>{
        const v=a.intelligence;
        const gaps=["audience","creative","career"].filter(k=>!v.insights.some(x=>x.area===k&&x.status==="Confirmed")&&!(k==="audience"&&v.audience));
        const lines=v.insights.map(r=>`<button class="memory" ${on(()=>recordInfo("insight",a.slug,r.id))}>
          <small>${esc(human(r.area))} · ${day(r.date)} · <span class="${["Conflict","Recheck"].includes(r.status)?"high":""}">${esc(r.status)}</span></small>
          <strong>${esc(r.name)}</strong><p>${esc(r.detail)}</p>
          <small>${esc(r.evidence)}</small></button>`).join("");
        const partners=v.relationships.map(r=>action(`${r.partner} · ${r.total} tracked · ${r.won} won`,()=>dialog(r.partner,
          r.records.map(id=>action(a.records.opportunity[id].name,()=>recordInfo("opportunity",a.slug,id),"clickable","go",true)).join("")),"clickable","go",true)).join("");
        return `<section class="block intelligence"><div class="panel-title"><h2>${esc(a.act)}</h2>${mini("Artist file",()=>artistInfo(a))}</div>
          <div class="wf-priority">${esc(v.focus.join(" · ")||"No priority on file")}</div>
          ${v.audience||v.genre?pairs([["Audience",v.audience],["Genre",v.genre]]):""}
          ${lines?`<div class="memory-grid">${lines}</div>`:""}
          ${gaps.length?`<div class="actions">${gaps.map(k=>mini("Add "+k+" context",()=>form("insight",a.slug,"",{area:k}),"plus")).join("")}</div>`:""}
          ${v.lessons.length?`<h3>Lessons from closed work</h3>`+v.lessons.map(x=>`<button class="mini" ${on(()=>recordInfo(x.kind,a.slug,x.id))}><strong>${esc(x.name)} · ${esc(human(x.stage))}</strong>${esc(x.lesson)}<small>${esc(x.evidence)}</small></button>`).join(""):""}
          ${v.decisions.length?`<h3>From meetings</h3>${pairs(v.decisions.map(x=>[x.evidence,x.name]))}`:""}
          ${partners?`<details class="history"><summary>Relationships · ${v.relationships.length}</summary>${partners}</details>`:""}
          </section>`;
      }).join("");
  }
  function cutRows(a,exp){
    const max=Math.max(...exp.variants.map(c=>c.rate??0),1);
    return exp.variants.map(c=>`<button class="cut" ${on(()=>recordInfo("variant",a.slug,c.id))}>
      <span><strong>${esc(c.name)}</strong><small>${esc(c.channel||"No channel")}</small></span>
      <span>${esc(c.hook||"No hook recorded")}${c.rate!=null?`<progress aria-label="Rate relative to highest observed" value="${c.rate}" max="${max}"></progress>`:""}</span>
      <span>${c.rate===null?"—":fmt(c.rate,2)}<small>${esc(human(c.status))}</small></span>${icon("go",16)}</button>`).join("")||empty("No cuts yet","Add a variant or import a labelled queue.");
  }
  function labView(){
    const labs=all("experiments");
    return `<div class="between wf-tools"><p>Compare the same outcome per 1,000 views across creative variations.</p>${newBtn("experiment")}</div>`+
      (labs.map(x=>{
        const a=act(x.slug);
        return `<article class="block wf-lab"><div class="panel-title"><div><small>${esc(x.act)} · ${esc(human(x.stage))} · Review ${day(x.due)}</small><h2>${esc(x.name)}</h2></div>
          ${mini("Review test",()=>workflowInfo("experiment",a,x))}</div><p>${esc(x.hypothesis)}</p>
          <div class="wf-priority"><b>${esc(human(x.status))}</b> · ${esc(x.recommendation)}</div>
          <div class="between"><strong>${esc(human(x.metric))} / 1,000 views</strong><small>Minimum ${fmt(x.minimum)} views per cut</small></div>
          ${cutRows(a,x)}
          ${x.stage!=="closed"?`<div class="actions">${action("Add variant",()=>form("variant",x.slug,"",{experiment:x.id}),"quiet-btn","plus")}
          ${action("Import cuts or results",()=>importForm(a,"queue",x.id),"quiet-btn","up")}</div>`:note(x.learning)}</article>`;
      }).join("")||empty("Start a creative test","Set a hypothesis and a primary outcome, then add cuts by hand or import a Phone Lab review queue."));
  }
  function portalView(){
    return `<p class="intro">Prepare a separate file for each artist. Save an item as a draft, then review the exact text and dates before making it visible.</p>`+
      current().map(a=>{
        const entries=Object.values(a.records.bulletin);
        return `<article class="block portal-review"><div class="panel-title"><h2>${esc(a.act)}</h2>${mini("Review export",()=>reviewPortal(a))}</div>
          <p class="wf-priority">${a.portal.length} visible now · ${entries.filter(x=>x.stage==="draft").length} drafts</p>
          ${entries.map(x=>`<button class="queue-row" ${on(()=>recordInfo("bulletin",a.slug,x.id))}><span><strong>${esc(x.name)}</strong>
          <small>${esc(human(x.section))} · ${esc(x.expires?"Expires "+day(x.expires):"No expiry")}</small></span>
          <span class="date">${esc(x.stage!=="visible"?"Draft":a.portal.some(r=>["name","message","section","due"].every(k=>x[k]===r[k]))?"Visible":"Excluded")}</span>${icon("go",16)}</button>`).join("")}
          <div class="actions">${a.draft_preview?action("See draft layout",()=>{
          dialog(a.act+" · Draft layout",'<iframe title="Private draft layout" class="draft-layout" sandbox=""></iframe>');
          $(".draft-layout",drawer).srcdoc=a.draft_preview;
        },"btn","portal"):""}${action("Add portal item",()=>form("bulletin",a.slug),"quiet-btn","plus")}</div></article>`;
      }).join("");
  }
  function reviewPortal(a){
    const content=a.portal.map(x=>`<div class="review-line"><small>${esc(human(x.section))}${x.due?" · "+longDay(x.due):""}</small><h3>${esc(x.name)}</h3>
      <p class="detail">${esc(x.message)}</p></div>`).join("");
    dialog("Review export",`<div class="title">${esc(a.act)}</div><p class="intro">Only the following items will appear in this artist’s dated file.</p>`+
      (content||note("No items are cleared. Exporting now produces an empty edition."))+
      note("Rebuild after edits or expiry. Existing copies stay unchanged. Nothing is delivered.")+
      (editing?"":`<pre>python3 -m mimh -a ${esc(a.slug)} portal</pre>`),
      editing?submitButton("Save artist file"):"",async el=>{
        const btn=$('button[type="submit"]',el);btn.disabled=true;
        try{
          const res=await window.reviewWorkflow({mode:"portal",act:a.slug,day:a.today,revision:a.revision});
          if(res.error)return error(res.error);
          dialog("Artist file saved",`<h3>${esc(a.act)}</h3><pre>${esc(res.path)}</pre>`+note("Check this file locally before sharing. Keep the manager desk private."));
        }catch(e){error("Could not verify the export. Check the artist folder.")}
      });
  }

  function groupReviews(rows,tab=state.filter){
    if(state.tools||tab==="All")return rows;
    const key=x=>JSON.stringify([x.slug,x.owner,x.due,x.reason]);
    const groups=new Map();
    for(const x of rows){
      if(x.kind!=="opportunity"||x.priority===0)continue;
      if(!groups.has(key(x)))groups.set(key(x),[]);
      groups.get(key(x)).push(x);
    }
    return rows.flatMap(x=>{
      const group=groups.get(key(x));
      if(x.kind!=="opportunity"||!group||group.length<3)return [x];
      return group[0]===x?[{...x,title:human(x.reason)+" · "+group.length+" opportunities",group}]:[];
    });
  }
