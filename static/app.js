(function () {
"use strict";
const $ = id => document.getElementById(id), w = $("workspace");
const S = {view:"schedule",status:"pending",date:"",team:"",search:"",risk:false,reviewer:"",seq:0,history:{}};
const V = {schedule:"Schedule",review:"Review queue",imports:"Imports",p6:"P6 handoff",field:"Field controls",memory:"Execution history",audit:"Audit trail"};
const navToggle = $("workspace-nav-toggle");
const samples = {schedule:"baseline.csv",civil:"civil_daily.csv",mep:"mep_weekly.csv",diary:"supervisor_diary.txt",text:"daily_report.txt",scan:"scanned_diary.png"};
const P = {schedule:"Baseline",civil:"Civil daily",mep:"MEP weekly",diary:"Site diary",manual:"Quick field log",text:"Daily report prose",scan:"Scanned diary",time_agent:"Time agent",offline:"Device field log",correction:"Planner correction"};
const cls = {"Overdue":"danger","Behind plan":"warn","Not started":"neutral","On track":"","Complete":"","Strong suggestion":"","Exact WBS":"","Unmatched":"danger","WBS conflict":"warn","Unknown WBS":"warn","Needs review":"warn","Multiple activities":"warn","Rejected":"danger","Approved":"","Held":"warn","Open":"warn","Resolved":"","File read-back matched":"","Read-back differences":"danger","Awaiting read-back":"warn"};
const h = v => String(v ?? "").replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const badge = x => `<span class="flag ${cls[x]??"neutral"}">${h(x)}</span>`;
const key = x => `<span class="code">${h(x)}</span>`;
const pct = x => `${Number(x).toLocaleString("en-US",{maximumFractionDigits:2})}%`;
const option = (v,label,selected="")=>`<option value="${h(v)}"${v===selected?" selected":""}>${h(label)}</option>`;
const title = (name, description, actions = "") => `<header class="page-head"><div><h1 tabindex="-1">${h(name)}</h1><p class="muted">${h(description)}</p></div>${actions}</header>`;
const empty = (t,desc)=>`<div class="zero"><strong>${h(t)}</strong><p>${h(desc)}</p></div>`;
const local = x => x ? new Date(x).toLocaleString() : "—";
const siteTime = (day, time) => day ? `${h(day)}${time ? ` ${h(time.endsWith(":00") ? time.slice(0,5) : time)}` : ""}` : "—";
const decisionMode = x => ({automatic:"Automatic",correction:"Correction"}[x] || "Planner");
const eventName = x => ({start:"Start",progress:"Progress",finish:"Finish"}[x] || "Progress");
const formData = f => Object.fromEntries(new FormData(f));
const historyQuery = () => new URLSearchParams(S.history).toString();
const dayFormat = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const displayDay = day => dayFormat.format(new Date(day + "T00:00:00Z"));
const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
function localDay() {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth()+1).padStart(2,"0"), String(now.getDate()).padStart(2,"0")].join("-");
}
function notice(text="",error=false){$("notice").hidden=!text;$("notice").textContent=text;$("notice").classList.toggle("error",error);}
function lock(b,t){if(!b)return ()=>{};const old=b.textContent;b.textContent=t;b.disabled=true;return ()=>{b.textContent=old;b.disabled=false;};}
async function api(url,data){
  const response=await fetch(url,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-SiteSync":"1"},body:JSON.stringify(data)});
  let r;try{r=await response.json();}catch{throw Error(`Invalid server response (${response.status}).`);}
  if(!response.ok)throw Error(r.error||`Request failed (${response.status}).`);
  return r;
}
function fileContent(file){
  if(!file||file.size>2_000_000)throw Error("Choose a file no larger than 2 MB.");
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result).split(",",2)[1]);
    reader.onerror=()=>reject(Error("Could not read that file."));
    reader.readAsDataURL(file);
  });
}
function viewFromLocation() {
  const fragment = window.location.hash.slice(1);
  return fragment ? (Object.hasOwn(V, fragment) ? fragment : null) : "schedule";
}
function revealView(view) {
  const entered = w.dataset.view !== view;
  w.dataset.view = view;
  if (!entered || reducedMotion() || typeof w.animate !== "function") return;
  // Animate route entry only. Background refreshes keep the reading position still.
  const stagger = (selector, frames, duration, gap) => {
    [...w.querySelectorAll(selector)].slice(0, 8).forEach((item, index) => {
      item.animate(frames, {duration, delay: index * gap, easing: "cubic-bezier(.16,.78,.22,1)", fill: "backwards"});
    });
  };
  const rise = [{opacity: .4, transform: "translateY(12px)"}, {opacity: 1, transform: "none"}];
  if (view === "schedule") {
    stagger(".metric dd", rise, 380, 45);
    stagger(".discipline-bars", [{transform: "scaleX(.04)"}, {transform: "scaleX(1)"}], 540, 42);
    w.querySelector(".model-stage img")?.animate([
      {opacity: 0, transform: "perspective(800px) translateX(14px) rotateY(-8deg)"},
      {opacity: 1, transform: "none"},
    ], {duration: 560, easing: "cubic-bezier(.2,.72,.24,1)"});
    w.querySelector(".report-tape")?.animate([
      {transform: "scaleX(.02)"}, {transform: "scaleX(1)"},
    ], {duration: 420, easing: "ease-out"});
  }
  if (view === "p6") stagger(".p6-step", rise, 400, 60);
  if (view === "review" || view === "imports") stagger(".record-summary", rise, 320, 26);
  for (const [index, part] of [...w.children].slice(0, 4).entries()) {
    part.animate([
      {opacity: 0.45, transform: "translateY(9px)"},
      {opacity: 1, transform: "translateY(0)"},
    ], {duration: 290, delay: index * 25, easing: "cubic-bezier(.2,.72,.24,1)", fill: "backwards"});
  }
}
// Slide the lit surface beneath the label while the button itself stays still.
function moveDockLight(from, to) {
  if (!from || !to || reducedMotion()) return;
  const light = to.querySelector(".dock-light");
  if (!light?.animate) return;
  const start = from.getBoundingClientRect(), end = to.getBoundingClientRect();
  if (!start.width || !end.width || Math.abs(start.top - end.top) > 4) return;
  light.animate([
    {transform: `translateX(${start.left - end.left}px) scaleX(${start.width / end.width})`},
    {transform: "none"},
  ], {duration: 340, easing: "cubic-bezier(.2,.78,.25,1)"});
}
window.matchMedia?.("(prefers-reduced-motion: reduce)").addEventListener?.("change", event => {
  if (!event.matches) return;
  w.getAnimations?.({subtree: true}).forEach(animation => animation.cancel());
  $("workspace-nav").getAnimations?.({subtree: true}).forEach(animation => animation.cancel());
});
function jumpTo(id) {
  const target = $(id);
  if (!target) return;
  target.focus({preventScroll: true});
  target.scrollIntoView({behavior: reducedMotion() ? "auto" : "smooth", block: "start"});
}
function nav(v, clear = true, writeUrl = true) {
  const changed = S.view !== v;
  const menuWasOpen = navToggle.getAttribute("aria-expanded") === "true";
  if (writeUrl && v !== viewFromLocation()) window.history.pushState(null, "", "/workspace#" + v);
  S.view = v;
  if (clear) notice();
  const previous = changed && document.querySelector?.(".dock [aria-current]");
  for(const b of document.querySelectorAll("nav button")){if(b.dataset.view===v)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");}
  if (previous) moveDockLight(previous, document.querySelector(".dock [aria-current]"));
  $("path-title").textContent = V[v];
  document.title = "SiteSync · " + V[v];
  navToggle.setAttribute("aria-expanded", "false");
  if ((changed && (clear || writeUrl)) || menuWasOpen) {
    $("main").focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
  return refresh().then(() => {
    if (S.view !== v || document.activeElement !== $("main")) return;
    w.querySelector("h1")?.focus({preventScroll: true});
  });
}
navToggle.hidden = false;
navToggle.addEventListener("click", () => {
  navToggle.setAttribute("aria-expanded", String(navToggle.getAttribute("aria-expanded") !== "true"));
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && navToggle.getAttribute("aria-expanded") === "true") {
    navToggle.setAttribute("aria-expanded", "false");
    navToggle.focus();
  }
});
window.addEventListener("hashchange", () => {
  const view = viewFromLocation();
  if (view && view !== S.view) nav(view, true, false);
});
async function refresh(ifChanged=false){
  const n=++S.seq,v=S.view;
  if(!ifChanged)w.setAttribute("aria-busy","true");
  try{
    const params=[];
    if(S.date)params.push(`as_of=${encodeURIComponent(S.date)}`);
    if(ifChanged)params.push(`if_revision=${S.d.revision}`);
    const d=await api(`/api/dashboard?${params.join("&")}`);
    if(n!==S.seq||d.unchanged)return;
    S.d=d;$("nav-pending").hidden=!d.report_counts.pending;$("nav-pending").textContent=d.report_counts.pending;
    $("project-title").textContent=d.project.name;
    if(typeof localStorage!=="undefined")localStorage.setItem("sitesync-workspace",d.project.id);
    if(v==="schedule"){
      schedule(d);
    }else{
      const routes={review:`/api/reports?status=${S.status}`,imports:"/api/imports",audit:"/api/audit",field:"/api/field",
        p6:`/api/p6/preview?as_of=${encodeURIComponent(S.p6Cutoff||"")}`,memory:`/api/history?${historyQuery()}`};
      const r=await api(routes[v]);
      if(n!==S.seq)return;
      if(v==="review")review(r,d);
      if(v==="imports")imports(r.imports);
      if(v==="audit")audit(r.events);
      if(v==="memory")executionHistory(r,d);
      if(v==="p6")p6View(r);
      if(v==="field")fieldView(r);
    }
    revealView(v);
  }catch(error){
    if(n!==S.seq||ifChanged)return;
    notice(error.message,true);
    const description = navigator.onLine ? "Check that SiteSync is running and try again." : "If you opened this project before, use Log progress to save an observation on this device.";
    w.innerHTML=title("Could not load workspace",description,`<button type="button" class="button secondary" data-retry>Try again</button>`);
  }finally{
    if(n===S.seq)w.removeAttribute("aria-busy");
  }
}
function scheduleRows(tasks) {
  const terms = S.search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const list = tasks.filter(task => {
    const risk = task.state === "Overdue" || task.state === "Behind plan";
    const searchable = [task.wbs, task.task, task.team, task.zone, task.wbs_path].join(" ").toLowerCase();
    return (!S.team || S.team === task.team) && (!S.risk || risk) && terms.every(term => searchable.includes(term));
  });
  const count = `${list.length} of ${tasks.length} activities`;
  if (!list.length) {
    return {count, html: tasks.length
      ? empty("No activities match the filters", "Change the search, discipline or risk filter.")
      : empty("No baseline yet", "Import a schedule or load the sample project to start tracking activities.")};
  }
  const mobileLabel = name => `<span class="cell-label" aria-hidden="true">${name}</span>`;
  const bar = (name, value) => `<div class="bar"><span aria-hidden="true">${name}</span><progress class="${name.toLowerCase()}-progress" max="100" value="${h(value)}" aria-label="${name}: ${pct(value)}"></progress><b>${pct(value)}</b></div>`;
  const rows = list.map(task => `<tr role="row">
    <td role="cell" class="activity-cell">${key(task.wbs)}<strong>${h(task.task)}</strong>
      <span class="cell-secondary">${h(task.team)}${task.zone ? " · " + h(task.zone) : ""}${task.level ? " · L" + task.level : ""}</span>
      ${task.wbs_path ? `<span class="cell-secondary wbs-path">${h(task.wbs_path)}</span>` : ""}</td>
    <td role="cell">${mobileLabel("Baseline")}<span class="mono date-value">${h(task.planned_start)}</span><span class="cell-secondary mono date-value">to ${h(task.planned_finish)}</span></td>
    <td role="cell">${mobileLabel("Plan / actual")}${bar("Plan", task.plan_progress)}${bar("Actual", task.progress)}</td>
    <td role="cell">${mobileLabel("Actual dates")}
      ${task.actual_start ? `<span class="date-value"><b>Start</b> ${siteTime(task.actual_start, task.actual_start_time)}</span><span class="cell-secondary">${h(task.actual_start_basis)}</span>` : ""}
      ${task.actual_finish ? `<span class="date-value"><b>Finish</b> ${siteTime(task.actual_finish, task.actual_finish_time)}</span><span class="cell-secondary">${h(task.actual_finish_basis)}</span>` : ""}
      ${!task.actual_start && !task.actual_finish ? "—" : ""}</td>
    <td role="cell" class="activity-status">${mobileLabel("Status")}${badge(task.state)}${task.finish_slip_days > 0 ? `<span class="cell-secondary">Finished ${task.finish_slip_days}d late</span>` : ""}</td>
    <td role="cell" class="activity-history">${task.provenance.length ? `<button class="button secondary" type="button" data-history="${h(task.wbs)}">View (${task.provenance.length})</button>` : "—"}</td>
  </tr>`).join("");
  const html = `<div class="table-wrap" tabindex="0" role="region" aria-label="Scrollable schedule table">
    <table class="schedule-table activity-table" role="table" aria-label="Project schedule">
      <thead role="rowgroup"><tr role="row">${["Activity", "Baseline", "Plan / actual", "Actual dates", "Status", "History"].map(label => `<th scope="col" role="columnheader">${label}</th>`).join("")}</tr></thead>
      <tbody role="rowgroup">${rows}</tbody>
    </table>
  </div>`;
  return {count, html};
}

function disciplineProgress(tasks) {
  const byTeam = new Map();
  for (const task of tasks) {
    const total = byTeam.get(task.team) || {count:0, planned:0, actual:0};
    total.count++;
    total.planned += task.plan_progress;
    total.actual += task.progress;
    byTeam.set(task.team, total);
  }
  return [...byTeam].sort(([a], [b]) => a.localeCompare(b)).map(([team, total]) => {
    const planned = Math.round(total.planned / total.count * 10) / 10;
    const actual = Math.round(total.actual / total.count * 10) / 10;
    return `<li><button class="discipline-row" type="button" data-team-filter="${h(team)}" aria-pressed="${team === S.team}">
      <span class="discipline-name"><strong>${h(team)}</strong><small>${total.count} ${total.count === 1 ? "activity" : "activities"}</small></span>
      <span class="discipline-bars" aria-hidden="true"><progress class="plan-progress" max="100" value="${planned}"></progress><progress class="actual-progress" max="100" value="${actual}"></progress></span>
      <span class="discipline-values"><span><span class="sr-only">Planned </span>${pct(planned)}</span><b><span class="sr-only">Actual </span>${pct(actual)}</b></span>
    </button></li>`;
  }).join("");
}

function schedule(d) {
  const {pending, approved, rejected} = d.report_counts;
  const {tasks, at_risk, completed} = d.counts;
  const first = !tasks && !pending && !approved && !rejected;
  const teams = [...new Set(d.tasks.map(task => task.team))].sort();
  const table = scheduleRows(d.tasks);
  const snapshot = h(displayDay(d.as_of));
  const query = `?as_of=${encodeURIComponent(d.as_of)}`;
  const metrics = [
    {label:"Baseline activities", value:tasks, kind:"baseline"},
    {label:"Awaiting review", value:pending, kind:"review"},
    {label:"Activities at risk", value:at_risk, kind:"risk"},
    {label:"Complete at snapshot", value:completed, kind:"complete"},
  ];
  const summary = first
    ? `<section class="panel start-panel"><div><h2>Bring in a baseline schedule</h2>
         <p class="muted">Start with a Primavera XER, Microsoft Project XML, or baseline spreadsheet. The sample project includes reports you can review.</p></div>
         <div class="links"><button class="button secondary" type="button" data-demo>Load sample project</button><button class="button primary" type="button" data-open-import="schedule">Import a baseline</button></div>
       </section>`
    : `<div class="schedule-overview">
         <section class="panel progress-panel">
           <div class="section-row"><div><h2>Plan vs. actual</h2><p class="compact muted">Average activity progress by discipline</p></div>
             <div class="chart-key"><span>Plan</span><span>Actual</span></div>
           </div>
           ${tasks ? `<ul class="disciplines">${disciplineProgress(d.tasks)}</ul>`
             : empty("No plan to compare", "Import a baseline schedule to compare planned and actual progress.")}
         </section>
         <section class="panel evidence-panel">
           <div class="section-row"><h2>Report flow</h2><span class="evidence-count"><b>${pending + approved + rejected}</b> received</span></div>
           <svg class="report-tape" aria-hidden="true" viewBox="0 0 ${Math.max(1, pending + approved + rejected)} 1" preserveAspectRatio="none">
             <rect class="review" width="${pending}" height="1"/>
             <rect class="complete" x="${pending}" width="${approved}" height="1"/>
             <rect class="risk" x="${pending + approved}" width="${rejected}" height="1"/>
           </svg>
           <dl class="report-flow">
             <div><dt><i class="state-dot review"></i>Awaiting review</dt><dd>${pending}</dd></div>
             <div><dt><i class="state-dot complete"></i>Approved</dt><dd>${approved}</dd></div>
             <div><dt><i class="state-dot risk"></i>Rejected</dt><dd>${rejected}</dd></div>
           </dl>
           <button class="button secondary flow-button" type="button" data-view="review">Open review queue <span aria-hidden="true">↗</span></button>
         </section>
       </div>`;

  w.innerHTML = `<header class="schedule-head">
    <div class="schedule-copy"><div class="snapshot"><span>Schedule snapshot</span><time datetime="${h(d.as_of)}">${snapshot}</time></div>
      <h1 tabindex="-1">Project <em>schedule</em></h1><p class="muted">Compare baseline plans with approved field progress.</p></div>
    <div class="model-stage" aria-hidden="true"><img src="/pipe-rack.webp" width="960" height="509" alt="" fetchpriority="high"></div>
  </header>
  <dl class="metrics">${metrics.map(metric => `<div class="metric ${metric.kind}"><dt><i class="state-dot ${metric.kind}"></i>${metric.label}</dt><dd>${metric.value}</dd></div>`).join("")}</dl>
  ${summary}
  <section class="panel tracker-panel" aria-labelledby="activity-title">
    <div class="section-row"><div><h2 id="activity-title" tabindex="-1">Activity tracker</h2><p class="compact muted" id="schedule-count" aria-live="polite">${table.count}</p></div>
      <div class="links exports"><a class="button secondary" href="/export/schedule.csv${query}">Schedule CSV</a><a class="button secondary" href="/export/approved.csv${query}">Approved updates CSV</a><a class="button secondary" href="/export/actuals.csv${query}">PMIS actuals CSV</a></div>
    </div>
    <div class="filters schedule-filters">
      <label class="search-field">Search activities<input type="search" id="schedule-search" maxlength="120" value="${h(S.search)}" placeholder="Activity, ID or location"></label>
      <label>Discipline<select id="team-filter">${option("", "All disciplines", S.team)}${teams.map(team => option(team, team, S.team)).join("")}</select></label>
      <label>As-of date<input type="date" id="as-of" value="${h(d.as_of)}"></label>
      <div class="selectors"><button class="button secondary" type="button" data-latest>Latest date</button><button class="button secondary" type="button" id="risk-filter" data-risk aria-pressed="${S.risk}">Show at-risk only</button></div>
    </div>
    <p class="caption muted">Actual times use the site clock. The plan assumes an even rate of progress.</p>
    <div id="schedule-results">${table.html}</div>
  </section>`;
}

function updateScheduleFilters() {
  const table = scheduleRows(S.d.tasks);
  $("schedule-count").textContent = table.count;
  $("schedule-results").innerHTML = table.html;
  $("team-filter").value = S.team;
  const risk = $("risk-filter");
  risk.setAttribute("aria-pressed", String(S.risk));
  for (const button of w.querySelectorAll("[data-team-filter]")) {
    button.setAttribute("aria-pressed", String(button.dataset.teamFilter === S.team));
  }
}

function reviewEvidence(report) {
  const source = P[report.source] || report.source;
  const values = [
    ["Observed", siteTime(report.observed, report.observed_time)],
    ["Event", eventName(report.event)],
    ["Reported ID", report.wbs ? key(report.wbs) : "—"],
    ["Actual start", siteTime(report.started, report.started_time)],
    ["Actual finish", siteTime(report.finished, report.finished_time)],
    ["Completion", pct(report.progress)],
  ];
  return `<section class="review-evidence">
    <h3>Source evidence</h3>
    <p class="compact muted">${h(source)}${report.filename ? " · " + h(report.filename) : ""}${report.line ? " · line " + report.line : ""}</p>
    <dl class="summary-fields">${values.map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join("")}</dl>
    ${report.source_text ? `<blockquote class="note-block source-text">${h(report.source_text)}</blockquote>` : ""}
    ${report.notes ? `<p class="note-block">${h(report.notes)}</p>` : ""}
    ${report.delay_reason ? `<p class="compact"><b>Delay</b> ${h(report.delay_reason)}</p>` : ""}
    ${report.quantity != null ? `<p class="compact"><b>Cumulative quantity</b> ${h(report.quantity)} ${h(report.unit)}</p>` : ""}
    <p class="compact muted">Received ${h(local(report.created))}</p>
    ${report.has_photo ? `<a class="button secondary" href="/api/reports/${report.id}/photo">Download evidence photo</a>` : ""}
  </section>`;
}

function reviewDecision(report, tasks) {
  if (report.status !== "pending") {
    return `<section class="review-decision"><h3>Planner decision</h3>
      <p class="compact">${report.linked_wbs ? "Linked to " + key(report.linked_wbs) + " · " : ""}${decisionMode(report.decision_mode)} · <b>${h(report.reviewer)}</b></p>
      <p class="compact muted">${h(local(report.decided))}${report.confidence != null ? ` · ${report.confidence}/100 confidence` : ""}</p>
      ${report.decision_note ? `<p class="note-block">${h(report.decision_note)}</p>` : ""}
      ${report.status === "approved" && !report.superseded ? correctionForm(report, tasks) : ""}
    </section>`;
  }

  const candidates = report.candidates.map(candidate => `<label class="guess">
    <input name="suggestion" type="radio" value="${h(candidate.wbs)}" aria-label="Choose ${h(candidate.wbs)}">
    <span class="guess-name">${key(candidate.wbs)} <strong>${h(candidate.task)}</strong><span class="cell-secondary">${h(candidate.why.join(" · ") || "Weak candidate")}</span></span>
    <span class="confidence-score">${candidate.score}<small>/100</small></span>
  </label>`).join("");
  return `<section class="review-decision"><h3>Match decision</h3>
    ${report.review_reason ? `<p class="compact muted">${h(report.review_reason)}</p>` : ""}
    ${report.clarification ? `<p class="note-block">${h(report.clarification)}</p>` : ""}
    <form data-decision="${report.id}">
      ${candidates ? `<fieldset class="candidate-set"><legend>Candidate confidence scores</legend>${candidates}</fieldset>` : `<p class="compact muted">No candidate. Check the source before linking it manually.</p>`}
      <div class="forms-layout">
        <label class="span">Link to baseline activity<select name="wbs">${option("", "Select a WBS or pick a suggestion above")}${tasks.map(task => option(task.wbs, `${task.wbs} · ${task.task} (${task.zone})`)).join("")}</select></label>
        <label>Reviewer<input name="reviewer" value="${h(S.reviewer)}" placeholder="Your name" required maxlength="60"></label>
        <label>Decision note<input name="note" placeholder="Reason for the decision" maxlength="550"></label>
      </div>
      <label class="check"><input type="checkbox" name="allow_late"> Reconcile a late observation with the approved timeline</label>
      ${!report.wbs ? `<label class="check"><input type="checkbox" name="save_alias"> Remember this wording for this discipline and location</label>` : ""}
      <p class="inline-error" role="alert"></p>
      <div class="record-actions"><button class="button primary" type="submit" value="approve">Approve &amp; apply</button><button class="button danger" type="submit" value="reject">Reject report</button></div>
    </form>
  </section>`;
}

function review({reports, tasks}, dashboard) {
  const {pending, approved, rejected} = dashboard.report_counts;
  const tabs = [
    ["pending", "Pending", pending], ["approved", "Approved", approved],
    ["rejected", "Rejected", rejected], ["all", "All", pending + approved + rejected],
  ].map(([value, label, count]) => `<button class="button secondary" type="button" aria-pressed="${S.status === value}" data-status="${value}">${label} <span>${count}</span></button>`).join("");
  const cards = reports.map(report => {
    const label = {approved:"Approved", rejected:"Rejected"}[report.status] || report.tag;
    return `<details class="record review-card" data-record="${report.id}"><summary class="record-summary">
      <span class="summary-title"><span class="summary-meta">${key(report.reference)}<span>${h(report.team)} · ${h(report.zone)}</span></span>
        <strong>${h(report.activity)}</strong></span>
      <span class="summary-status">${badge(report.superseded ? "Superseded" : label)}<span class="mono">${pct(report.progress)}</span></span>
    </summary><div class="review-body detail-body">${reviewEvidence(report)}${reviewDecision(report, tasks)}</div></details>`;
  }).join("");
  const needsBaseline = tasks.length ? "" : `<div class="notice review-alert"><span>Import a baseline schedule before approving reports.</span><button class="button secondary" type="button" data-open-import="schedule">Import a baseline</button></div>`;
  w.innerHTML = title("Review queue", "Check source evidence and confirm the activity before approving an update.", `<button class="button secondary" type="button" data-open-import="text">Import a report</button>`) +
    `<div class="review-toolbar"><div class="tabs" role="group" aria-label="Review status">${tabs}</div><span class="muted compact">${reports.length} ${reports.length === 1 ? "report" : "reports"}</span></div>${needsBaseline}` +
    (cards || empty("Nothing to review here", S.status === "pending" ? "Import field data or log an observation." : "No reports have this status."));
}

function correctionForm(r,tasks){
  const dateField=(label,name)=>`<label>${label}<input name="${name}" type="date" value="${h(r[name])}"></label>`;
  const timeField=(label,name)=>`<label>${label}<input name="${name}" type="time" step="1" value="${h(r[name])}"></label>`;
  return `<details><summary>Correct approved observation</summary><form data-correct="${r.id}"><div class="fields">
    ${dateField("Observation date","observed")}${timeField("Observation time","observed_time")}
    ${dateField("Actual start","started")}${timeField("Actual start time","started_time")}
    ${dateField("Actual finish","finished")}${timeField("Actual finish time","finished_time")}
    <label>Event<select name="event">${["start","progress","finish"].map(x=>option(x,eventName(x),r.event)).join("")}</select></label>
    <label>Completion (%)<input name="progress" type="number" min="0" max="100" step=".01" value="${h(r.progress)}"></label>
    <label class="span">Corrected activity<select name="destination">${tasks.map(t=>option(t.wbs,`${t.wbs} · ${t.task}`,r.linked_wbs)).join("")}</select></label>
    <label>Reviewer<input name="reviewer" required maxlength="60" value="${h(S.reviewer)}"></label>
    <label>Correction reason<input name="note" required maxlength="550"></label></div>
    <p class="inline-error" role="alert"></p><button type="submit" class="button primary">Approve correction</button></form></details>`;
}
function imports(batches) {
  const examples = [
    ...Object.entries(samples).map(([profile, filename]) => [P[profile], filename]),
    ["MEP workbook", "mep_weekly.xlsx"],
    ["Primavera XER", "primavera_sample.xer"],
    ["Microsoft Project XML", "ms_project_sample.xml"],
  ];
  const sampleLinks = examples.map(([label, filename]) => `<a href="/samples/${filename}"><strong>${h(label)}</strong><span class="mono">${h(filename.split(".").pop().toUpperCase())} <span aria-hidden="true">↓</span></span></a>`).join("");
  const history = batches.map(batch => `<details class="record">
    <summary class="record-summary"><span class="summary-title"><strong>${h(batch.filename)}</strong><span class="compact muted">${h(P[batch.profile] || batch.profile)} · ${h(local(batch.created))}</span></span>
      <span class="summary-status"><span class="compact">${batch.accepted} imported</span>${batch.errors.length ? badge(`${batch.errors.length} issues`) : badge("Validated")}</span></summary>
    <div class="detail-body"><dl class="summary-fields import-facts">
      <div><dt>Batch</dt><dd>#${batch.id}</dd></div><div><dt>Auto-applied</dt><dd>${batch.auto_applied || 0}</dd></div><div><dt>Duplicates skipped</dt><dd>${batch.skipped}</dd></div>
    </dl><p class="compact muted">SHA-256 <span class="mono">${h(batch.digest)}</span></p>
    ${batch.errors.length ? `<ul class="import-errors">${batch.errors.map(error => `<li class="note-block"><b>Line ${error.line}</b> · ${h(error.reason)}${error.source_text ? `<span class="cell-secondary">${h(error.source_text)}</span>` : ""}</li>`).join("")}</ul>` : `<p class="compact muted">All rows passed validation.</p>`}
    </div></details>`).join("");
  w.innerHTML = title("Imports", "Inspect source files, validation issues and duplicate observations.", `<button type="button" class="button secondary" data-open-import="text">Import a report</button>`) +
    `<section class="panel example-panel">
      <div class="section-row"><div><h2>Sample files</h2><p class="compact muted">Download an input template or load the fictional project to try them together.</p></div><button class="button primary" type="button" data-demo>Load sample project</button></div>
      <div class="sample-files">${sampleLinks}</div>
    </section>
    <section class="panel"><div class="section-row"><h2>Import history</h2><span class="compact muted">${batches.length} ${batches.length === 1 ? "batch" : "batches"}</span></div>
      ${history || empty("No files imported", "Load the samples or add your own file.")}
    </section>`;
}

function audit(rows){
  const names={baseline_import:"Baseline imported",reports_import:"Reports imported",report_logged:"Field log added",approved:"Approved",rejected:"Rejected",
    p6_revision:"Working XER registered",p6_mapping:"P6 mapping confirmed",p6_batch:"P6 batch published",p6_readback:"P6 read-back checked",
    rules:"Completion rules set",claim:"Asset stage credited",blocker:"Blocker action saved"};
  w.innerHTML=title("Audit trail", "Trace the last 250 imports, decisions and schedule changes.")+(rows.length?`<div class="panel"><div class="table-wrap"><table aria-label="Audit events"><thead><tr><th>EVENT</th><th>ACTOR</th><th>WHEN (LOCAL)</th><th>DETAILS</th></tr></thead><tbody>${rows.map(r=>{
    const b=r.detail, who=b.filename?`${h(b.filename)} · ${b.imported} imported / ${b.duplicates} skipped / ${b.invalid} invalid`:
      b.result_revision?`Batch ${b.batch} · Revision ${b.source_revision} to ${b.result_revision}`:
      b.batch?`Batch ${b.batch} · ${b.differences?.length||0} differences`:
      b.revision?`Revision ${b.revision} · ${h(b.name||b.wbs||"")}`:
      `${key(b.reference||"")} ${b.wbs?"→ "+key(b.wbs):""} ${b.asset?`${h(b.asset)} · ${h(b.stage)}`:""} ${b.progress!==undefined?"· "+pct(b.progress):""} ${b.reason?h(b.reason):""}`;
    return `<tr><td>${badge(b.mode==="automatic"?"Auto-applied":names[r.action]||r.action)}</td><td>${h(r.actor)}</td><td>${h(local(r.created))}</td><td>${who}${b.confidence!=null?` · ${b.confidence}/100`:""}${b.note?`<span class="cell-secondary">${h(b.note)}</span>`:""}${b.match_reasons?.length?`<span class="cell-secondary">${h(b.match_reasons.join(" · "))}</span>`:""}</td></tr>`;
  }).join("")}</tbody></table></div></div>`:empty("No audit entries yet","Import a file to see its history."));
}
function history(code){
  const t=S.d.tasks.find(x=>x.wbs===code);if(!t)return;
  $("history-title").textContent=`${t.wbs} · ${t.task}`;
  $("history-content").innerHTML=`<p class="muted compact">Approved observations through ${h(S.d.as_of)}.</p><div class="table-wrap" tabindex="0"><table aria-label="Approved observations"><thead><tr><th>OBSERVED</th><th>EVIDENCE</th><th>EVENT</th><th>DECISION</th></tr></thead><tbody>${t.provenance.map(p=>`<tr><td>${siteTime(p.observed,p.observed_time)}</td><td>${key(p.reference)}<span class="cell-secondary">${h(p.filename||P[p.source]||p.source)}${p.line?` · line ${p.line}`:""}</span></td><td>${eventName(p.event)} · ${pct(p.progress)}</td><td>${decisionMode(p.decision_mode)}<span class="cell-secondary">${h(p.reviewer)}${p.confidence!=null?` · ${p.confidence}/100`:""}</span></td></tr>`).join("")}</tbody></table></div>`;
  $("history-dialog").showModal();
}
const p6Fields={status_code:"Activity status",act_start_date:"Actual start",act_end_date:"Actual finish",
  phys_complete_pct:"Physical completion (%)",remain_drtn_hr_cnt:"Remaining duration (hours)"};
const p6Status={TK_NotStart:"Not started",TK_Active:"In progress",TK_Complete:"Complete"};
function p6View(data) {
  S.proposal = data;
  const working = data.revision;
  const latest = data.batches[0];
  const emptyPreview = !working ? "Register a working XER to preview changes."
    : data.held.length ? "Resolve the held activities to make them eligible for publishing."
    : latest ? "The working file has no further approved changes through this cut-off."
    : "Approve field evidence to prepare an update for this reporting cut-off.";
  const steps = [
    {target:"working-file", name:"Working file", detail:working ? `Revision ${working.id} registered` : "Waiting for an XER", complete:!!working, symbol:"symbol-upload"},
    {target:"batch-preview", name:"Batch preview", detail:`${data.changes.length} ready · ${data.held.length} held`, complete:data.changes.length > 0, symbol:"symbol-list"},
    {target:"read-back", name:"Read-back", detail:!latest ? "No published batch" : latest.readback === "matched" ? `Batch ${latest.id} matched` : `Batch ${latest.id} · ${latest.readback === "differences" ? "differences found" : "verification pending"}`, complete:latest?.readback === "matched", symbol:"symbol-field"},
  ];
  const changes = data.changes.map(row => `<details class="record">
    <summary class="record-summary"><span class="summary-title">${key(row.activity)} <strong>${h(row.task)}</strong></span><span class="summary-status">${Object.keys(row.after).length} fields</span></summary>
    <div class="detail-body">
      <div class="table-wrap" tabindex="0" role="region" aria-label="Proposed changes by field"><table aria-label="Proposed activity values"><thead><tr><th>Field</th><th>Current XER</th><th>Proposed</th></tr></thead><tbody>
      ${Object.entries(row.after).map(([field, value]) => `<tr><td>${h(p6Fields[field] || field)}</td><td>${h(p6Status[row.before[field]] || row.before[field] || "—")}</td><td class="proposed-value">${h(p6Status[value] || value || "—")}</td></tr>`).join("")}
      </tbody></table></div>
      <h3>Approved evidence</h3><ul>${row.evidence.map(item => `<li>${key(item.reference)} ${siteTime(item.observed,item.observed_time)} · ${h(item.filename || P[item.source] || item.source)} · ${h(item.reviewer)}</li>`).join("")}</ul>
      ${row.credit_evidence.length ? `<h3>Credited assets</h3><ul>${row.credit_evidence.map(item => `<li>${key(item.asset)} ${h(item.stage)} · ${key(item.reference)}</li>`).join("")}</ul>` : ""}
    </div></details>`).join("");
  const held = data.held.map(row => `<details class="record"><summary class="record-summary"><span class="summary-title">${key(row.activity)} <strong>${h(row.task)}</strong></span><span class="summary-status">${badge("Held")}</span></summary>
    <div class="detail-body"><p>${h(row.reason)}</p>
    ${row.confirmable ? `<form data-p6-action="confirm-mapping"><input type="hidden" name="activity" value="${h(row.activity)}"><div class="fields"><label>Planner<input name="planner" required maxlength="60" value="${h(S.reviewer)}"></label><label>Mapping reason<input name="reason" required maxlength="550"></label></div><p class="inline-error" role="alert"></p><button type="submit" class="button primary">Confirm mapping</button></form>` : ""}</div></details>`).join("");
  const batches = data.batches.map(row => `<details class="record">
    <summary class="record-summary"><span class="summary-title"><strong>Batch ${row.id}</strong><span class="compact muted">Revision ${row.source} to ${row.result} · ${h(row.cutoff)}</span></span>
      <span class="summary-status">${badge(row.readback === "matched" ? "File read-back matched" : row.readback === "differences" ? "Read-back differences" : "Awaiting read-back")}</span></summary>
    <div class="detail-body"><p class="compact muted">${h(row.planner)} · ${h(local(row.created))}</p>
      <div class="links"><a class="button secondary" href="/export/p6/${row.id}.xer">Download batch XER</a><a class="button secondary" href="/export/p6/${row.id}.zip">Download evidence pack</a></div>
      <form data-p6-action="verify" data-batch="${row.id}" class="verify-form"><label>Read-back XER<input type="file" name="file" accept=".xer" required></label><p class="inline-error" role="alert"></p><button type="submit" class="button secondary">Verify read-back</button></form>
    </div></details>`).join("");
  const cutoff = `<form data-p6-action="cutoff" class="selectors p6-cutoff"><label>Reporting cut-off<input type="date" name="cutoff" value="${h(data.cutoff)}" required></label><button type="submit" class="button secondary">Preview</button></form>`;
  const publish = changes ? `<form data-p6-action="publish" class="publish-form"><label>Planner approving the batch<input name="planner" value="${h(S.reviewer)}" maxlength="60" required></label><p class="inline-error" role="alert"></p><button type="submit" class="button primary">Approve and publish XER</button></form>` : "";

  w.innerHTML = title("P6 handoff", "Publish approved actuals to a Primavera XER working copy and verify the returned file.") +
    `<div class="p6-steps" role="group" aria-label="P6 handoff stages">${steps.map(step => `<button type="button" class="p6-step${step.complete ? " step-ready" : ""}" data-jump="${step.target}">
      <span class="step-icon"><span class="nav-symbol ${step.symbol}" aria-hidden="true"></span></span>
      <span><strong>${step.name}</strong><small>${step.detail}</small></span><span class="step-arrow" aria-hidden="true">↘</span></button>`).join("")}</div>
    <div class="p6-layout">
      <section class="panel working-panel" id="working-file" aria-labelledby="working-title" tabindex="-1"><h2 id="working-title">Working schedule</h2>
        ${working ? `<div class="revision-ticket"><span class="mono">Revision ${working.id}</span><strong>${h(working.filename)}</strong><span class="compact muted">${h(working.project_key)}</span></div>
        <details class="record"><summary>Upload a newer working revision</summary><div class="detail-body"><form data-p6-action="source"><div class="fields">
          <label>Working XER<input type="file" name="file" accept=".xer" required></label><label>Planner<input name="planner" required maxlength="60" value="${h(S.reviewer)}"></label></div>
          <p class="inline-error" role="alert"></p><button type="submit" class="button secondary">Register revision</button></form></div></details>`
          : `<p class="compact muted">Import a baseline Primavera XER to register a working revision.</p><button class="button primary" type="button" data-open-import="schedule">Import a working XER</button>`}
        <a class="button secondary sample-xer" href="/samples/primavera_sample.xer">Sample XER</a>
      </section>
      <section class="panel" id="batch-preview" aria-labelledby="preview-title" tabindex="-1"><div class="section-row"><h2 id="preview-title">Batch preview</h2>${cutoff}</div>
        ${changes || empty("No changes ready", emptyPreview)}${held}${publish}
      </section>
    </div>
    <section class="panel" id="read-back" aria-labelledby="readback-title" tabindex="-1"><div class="section-row"><div><h2 id="readback-title">Published batches</h2><p class="compact muted">Download a working copy and compare it with the approved batch.</p></div></div>
      ${batches || empty("No published batches", "Publish an approved batch to download its XER and evidence pack.")}
    </section>`;
}

function fieldView(data){
  const projectTasks=data.tasks.map(t=>option(t.wbs,`${t.wbs} · ${t.task}`)).join("");
  const reviewer=()=>`<label>Planner<input name="reviewer" maxlength="60" value="${h(S.reviewer)}" required></label>`;
  const evidence=code=>data.evidence.filter(r=>r.linked_wbs===code).map(r=>option(String(r.id),`${r.reference} · ${r.observed}`)).join("");
  const controls=data.credits.map(row=>`<details class="record"><summary>${key(row.wbs)} ${h(row.task)} ${badge(`${pct(row.progress)} earned`)}</summary>
    <p class="compact muted">${row.units} planned assets · ${Object.entries(row.stages).map(([stage,weight])=>`${h(stage)} ${pct(weight)}`).join(" · ")}</p>
    ${row.claims.length?`<ul>${row.claims.map(claim=>`<li>${key(claim.asset)} ${h(claim.stage)} · ${key(claim.reference)}</li>`).join("")}</ul>`:""}
    <form data-field-action="claim"><input type="hidden" name="wbs" value="${h(row.wbs)}"><div class="fields">
    <label>Asset tag<input name="asset" maxlength="45" required placeholder="SPOOL-24A"></label>
    <label>Completion stage<select name="stage">${Object.keys(row.stages).map(stage=>option(stage,stage)).join("")}</select></label>
    <label>Approved evidence<select name="report" required>${option("","Choose a report")}${evidence(row.wbs)}</select></label>${reviewer()}</div>
    <p class="inline-error" role="alert"></p><button type="submit" class="button primary">Credit completion stage</button></form></details>`).join("");
  const blockers=data.blockers.map(row=>`<details class="record"><summary>${h(row.reason)} · ${h(row.area)} · ${badge(row.status==="resolved"?"Resolved":"Open")} · ${row.evidence.length} reports</summary>
    <ul>${row.evidence.map(r=>`<li>${key(r.reference)} ${h(r.observed)} · ${h(r.status)} ${r.linked_wbs?key(r.linked_wbs):""}</li>`).join("")}</ul>
    <form data-field-action="blocker"><input type="hidden" name="area" value="${h(row.area)}"><input type="hidden" name="reason" value="${h(row.reason)}">
    <div class="fields"><label>Owner<input name="owner" value="${h(row.owner)}" required maxlength="60"></label><label>Due date<input name="due" type="date" value="${h(row.due)}" required></label>
    <label>Status<select name="status">${option("open","Open",row.status)}${option("resolved","Resolved",row.status)}</select></label>${reviewer()}
    <label class="span">Resolution<input name="resolution" value="${h(row.resolution)}" maxlength="550"></label></div>
    <p class="inline-error" role="alert"></p><button type="submit" class="button primary">Save blocker action</button></form></details>`).join("");
  w.innerHTML=title("Field controls", "Track completion by asset and give reported blockers an owner.")+
    `<div class="field-grid"><section class="panel"><h2>Completion rules</h2><details class="record"><summary>Set weighted stages for an activity</summary>
    <form data-field-action="rules"><div class="fields"><label>Activity<select name="wbs" required>${option("","Choose an activity")}${projectTasks}</select></label>
    <label>Planned assets<input name="units" type="number" min="1" max="10000" required></label>
    <label class="span">Stages and weights, in order<textarea name="stages" rows="3" required placeholder="ERECT 60&#10;INSPECT 25&#10;TEST 15"></textarea></label>${reviewer()}</div>
    <p class="inline-error" role="alert"></p><button type="submit" class="button secondary">Save completion rules</button></form></details>${controls}</section>
    <section class="panel"><h2>Reported blockers</h2>${blockers||empty("No reported blockers","Enter a delay reason on a field observation to track it here.")}</section></div>`;
}
function executionHistory(data,d){
  const {rows,projects,disciplines,delays,summary}=data;
  const options=(list,selected)=>list.map(item=>option(item.id,item.name,selected)).join("");
  const timing=(row)=>`${row.observed_days==null?"—":`${row.observed_days}d`}${row.elapsed_hours==null?"":`<span class="cell-secondary">${row.elapsed_hours}h elapsed</span>`}`;
  const counts=summary.map(row=>`<tr><td>${h(row.team)}</td><td>${row.completed}</td><td>${row.duration_samples}</td><td>${row.median_planned_days??"—"}</td><td>${row.median_actual_days??"—"}</td><td>${row.finished_late}</td></tr>`).join("");
  w.innerHTML=title("Execution history", "Compare completed work, recorded durations and recurring delays across projects.")+
    `<section class="panel"><div class="section-row"><h2>Completed activities</h2><div class="links"><a class="button secondary" href="/export/history.csv?${h(historyQuery())}">History CSV</a><button type="button" class="button primary" data-archive>Archive this project’s completed activities</button></div></div>
    <form id="history-filter" class="filters"><div class="selectors">
      <label>Search history<input name="search" type="search" maxlength="120" value="${h(S.history.search||"")}" placeholder="Activity, location or delay"></label>
      <label>Project<select name="project">${option("","All projects",S.history.project)}${options(projects,S.history.project)}</select></label>
      <label>Discipline<select name="team">${option("","All disciplines",S.history.team)}${options(disciplines.map(name=>({id:name,name})),S.history.team)}</select></label>
    </div><button type="submit" class="button secondary">Search</button></form>
    ${rows.length?`<div class="table-wrap" tabindex="0"><table class="schedule-table" aria-label="Completed activities"><thead><tr><th>PROJECT / ACTIVITY</th><th>DISCIPLINE</th><th>PLAN</th><th>ACTUAL</th><th>FINISH</th><th>OUTPUT PER DAY</th><th>DELAY REASONS</th></tr></thead><tbody>
      ${rows.map(row=>`<tr><td><strong>${h(row.task)}</strong> ${key(row.wbs)}<span class="cell-secondary">${h(row.project)} · ${row.project_id===d.project.id?"Current project":"Archived"}</span></td>
        <td>${h(row.team)}<span class="cell-secondary">${h(row.zone)}</span></td><td>${row.planned_days}d</td><td>${timing(row)}</td><td>${siteTime(row.actual_finish,row.actual_finish_time)}${row.finish_slip_days>0?`<span class="cell-secondary">${row.finish_slip_days}d late</span>`:""}</td>
        <td>${row.quantity_per_day==null?"—":`${row.quantity_per_day} ${h(row.unit)}/day`}</td><td>${row.delay_reasons.length?h(row.delay_reasons.join(" · ")):"—"}</td></tr>`).join("")}</tbody></table></div>`:empty("No completed activities found","Apply a finish event or change the filters.")}</section>`+
    (rows.length?`<div class="insight-grid"><section class="panel"><h2>Durations by discipline</h2><p class="compact muted">Medians use activities with a recorded start and finish. Durations use calendar days.</p><div class="table-wrap" tabindex="0"><table aria-label="Durations by discipline"><thead><tr><th>DISCIPLINE</th><th>COMPLETED</th><th>TIMED IN DAYS</th><th>PLAN MEDIAN</th><th>ACTUAL MEDIAN</th><th>LATE</th></tr></thead><tbody>${counts}</tbody></table></div></section>
    <section class="panel"><h2>Reported delays</h2>${delays.length?`<ul class="delay-list">${delays.map(item=>`<li><span>${h(item.reason)}</span><b>${item.count} ${item.count===1?"activity":"activities"}</b></li>`).join("")}</ul>`:`<p class="compact muted">No delay reasons were recorded for these activities.</p>`}</section></div>`:"")+
    `<section class="panel"><h2>Comparable work</h2><form data-compare class="filters"><div class="selectors">
    <label>Quantity unit<input name="unit" maxlength="25" placeholder="m"></label><label>Work condition<input name="condition" maxlength="100" placeholder="Restricted access"></label></div>
    <button type="submit" class="button secondary">Compare matching activities</button></form><div id="comparison" aria-live="polite"></div></section>`;
}
function importOptions(){
  const p=$("import-profile").value;
  $("import-file").accept={schedule:".csv,.xlsx,.xer,.xml",text:".txt",diary:".txt",scan:".png,.jpg,.jpeg"}[p]||".csv,.xlsx";
  $("template-link").href="/samples/"+samples[p];
  $("import-defaults").hidden=!["schedule","text","scan"].includes(p);
  $("import-auto-label").hidden=["schedule","scan"].includes(p);
  $("import-format-help").textContent={
    schedule:"Max 2 MB. Load a schedule export. XER and XML can carry the activity hierarchy.",
    scan:"Max 2 MB. Enable the local OCR adapter in the README. Scanned events go to review.",
    text:"Max 2 MB. Use one observation per line with its discipline, location and report date.",
  }[p]||"Max 2 MB. Use YYYY-MM-DD for dates and site-local times. The README lists the optional Excel adapter.";
}
function showAgentTurn(who,message){
  $("agent-chat").insertAdjacentHTML("beforeend",`<div class="chat-turn ${who==="Supervisor"?"supervisor":""}"><strong>${h(who)}</strong><p>${h(message)}</p></div>`);
  $("agent-chat").scrollTop=$("agent-chat").scrollHeight;
}
function resetAgent(){
  S.agent={draft:{},field:"",turns:[],method:"rules",ready:false,busy:false};
  $("agent-chat").innerHTML="";
  $("agent-form").reset();$("agent-auto").checked=true;
  $("agent-error").textContent="";$("agent-preview").hidden=true;
  showAgentTurn("Time agent","Tell me what started, progressed, or finished. Include the discipline, location, and date if you know them.");
}
function showAgentPreview(result){
  const r=result.entry;
  const fields=[["Activity",h(r.activity)],["Discipline and location",`${h(r.team)} · ${h(r.zone)}`],
    ["Event",`${eventName(r.event)} · ${pct(r.progress)}`],["Observed",siteTime(r.observed,r.observed_time)],
    ["Actual start",siteTime(r.started,r.started_time)],["Actual finish",siteTime(r.finished,r.finished_time)]];
  if(r.wbs)fields.push(["Reported activity ID",key(r.wbs)]);
  if(r.delay_reason)fields.push(["Delay",h(r.delay_reason)]);
  if(r.quantity!=null)fields.push(["Cumulative quantity",`${h(r.quantity)} ${h(r.unit)}`]);
  if(r.notes)fields.push(["Notes",h(r.notes)]);
  $("agent-fields").innerHTML=fields.map(([label,value])=>`<div><dt>${label}</dt><dd>${value}</dd></div>`).join("");
  const top=result.candidates[0];
  $("agent-match").textContent=[top?`${result.tag} · ${top.wbs} ${top.task} · ${top.score}/100`:result.tag,result.clarification].filter(Boolean).join(" · ");
  $("agent-preview").hidden=false;
}
$("agent-button").addEventListener("click",()=>{
  if(!S.agent)resetAgent();
  $("agent-dialog").showModal();
});
$("agent-reset").addEventListener("click",()=>{if(!S.agent.busy){resetAgent();$("agent-message").focus();}});
const SpeechInput=globalThis.SpeechRecognition||globalThis.webkitSpeechRecognition;
if(SpeechInput){
  $("agent-voice").hidden=false;
  $("agent-voice").addEventListener("click",()=>{
    const speech=new SpeechInput();
    speech.lang={en:"en-IN",hi:"hi-IN",as:"as-IN"}[$("agent-language").value];
    speech.onresult=event=>{$("agent-message").value=event.results[0][0].transcript;};
    speech.onerror=()=>{$("agent-error").textContent="Dictation is unavailable. You can type the update.";};
    try{speech.start();}catch(error){$("agent-error").textContent=error.message;}
  });
}
$("agent-form").addEventListener("submit",async e=>{
  e.preventDefault();
  const chat=S.agent;
  if(chat.busy)return;
  const message=$("agent-message").value.trim();
  if(!message)return;
  const transcript=[...chat.turns,message].join("\n");
  if(transcript.length>4000){$("agent-error").textContent="This conversation is full. Start a new one to continue.";return;}
  chat.busy=true;chat.ready=false;
  $("agent-error").textContent="";$("agent-preview").hidden=true;
  const unlock=lock(e.submitter,"Reading update…");
  try {
    const r=await api("/api/agent/preview",{message,draft:chat.draft,field:chat.field,today:localDay(),language:$("agent-language").value});
    chat.turns.push(message);chat.draft=r.draft;chat.field=r.field;chat.ready=!!r.entry;
    if(r.method==="ollama")chat.method="ollama";
    $("agent-message").value="";
    showAgentTurn("Supervisor",message);
    showAgentTurn("Time agent",[r.hint,r.question||"Review the extracted details and confirm to save."].filter(Boolean).join(" "));
    if(r.entry)showAgentPreview(r);
    else $("agent-message").focus();
  } catch(error) { $("agent-error").textContent=error.message; }
  finally { chat.busy=false;unlock(); }
});
$("agent-save").addEventListener("click",async e=>{
  const chat=S.agent;
  if(chat.busy||!chat.ready)return;
  chat.busy=true;$("agent-error").textContent="";
  const unlock=lock(e.currentTarget,"Saving…");
  try {
    const payload={draft:chat.draft,transcript:chat.turns.join("\n"),method:chat.method,auto_apply:$("agent-auto").checked,project:workspaceId()};
    const r=await sendOrQueue("/api/agent/log",payload);
    $("agent-dialog").close();S.agent=null;S.date="";
    S.status=r.status==="approved"?"approved":"pending";
    notice(r.offline?"Saved on this device. It will sync when SiteSync is reachable.":r.wbs?`Actuals applied to ${r.wbs}.`:`Observation saved and waiting for review.`);
    if(!r.offline)await nav(r.wbs?"schedule":"review",false);
  } catch(error) { $("agent-error").textContent=error.message; }
  finally { chat.busy=false;unlock(); }
});
function openImport(profile = "schedule") {
  $("import-form").reset();
  $("import-profile").value = profile;
  $("import-error").textContent = "";
  importOptions();
  $("import-dialog").showModal();
}
$("import-profile").addEventListener("change",importOptions);
$("import-button").addEventListener("click",()=>openImport());
$("quick-button").addEventListener("click",()=>{$("quick-form").reset();$("quick-error").textContent="";$("quick-form").elements.observed.value=localDay();$("quick-dialog").showModal();});
document.addEventListener("click",async e=>{
  if(navToggle.getAttribute("aria-expanded")==="true" && !e.target.closest(".dock"))
    navToggle.setAttribute("aria-expanded","false");
  const b=e.target.closest("button");if(!b)return;
  if(b.dataset.close)return $(b.dataset.close).close();
  if(b.dataset.view)return nav(b.dataset.view);
  if(b.dataset.openImport)return openImport(b.dataset.openImport);
  if(b.dataset.jump)return jumpTo(b.dataset.jump);
  if(b.dataset.status){
    S.status=b.dataset.status;
    await refresh();
    if(S.view==="review" && document.activeElement===document.body)
      w.querySelector(".tabs [aria-pressed='true']")?.focus({preventScroll:true});
    return;
  }
  if(b.hasAttribute("data-retry")){notice();return refresh();}
  if(b.dataset.history)return history(b.dataset.history);
  if(b.dataset.teamFilter){
    S.team=S.team===b.dataset.teamFilter?"":b.dataset.teamFilter;
    updateScheduleFilters();
    return jumpTo("activity-title");
  }
  if(b.hasAttribute("data-risk")){S.risk=!S.risk;return updateScheduleFilters();}
  if(b.hasAttribute("data-latest")){S.date="";return refresh();}
  if(b.hasAttribute("data-archive")){
    const unlock=lock(b,"Archiving…");
    try{
      const r=await api("/api/history/archive",{});
      notice(r.archived?`Archived ${r.archived} completed ${r.archived===1?"activity":"activities"}.`:r.completed?"These activities are already archived.":"Complete an activity to archive it.");
      await refresh();
    }catch(error){notice(error.message,true);}finally{unlock();}
    return;
  }
  if(b.hasAttribute("data-demo")){
    const unlock=lock(b,"Loading sample…");
    try{
      const r=await api("/api/demo",{}),n=r.batches.filter(x=>!x.repeated).reduce((a,b)=>a+b.accepted,0);
      S.date="";notice(n?`Sample project loaded: ${n} records. The deliberately invalid Civil row is listed in Imports.`:"The sample project is already loaded.");await refresh();
    }catch(error){notice(error.message,true);}finally{unlock();}
  }
});
w.addEventListener("change",e=>{
  if(e.target.id==="as-of"){S.date=e.target.value;refresh();}
  if(e.target.id==="team-filter"){S.team=e.target.value;updateScheduleFilters();}
  if(e.target.name==="suggestion"){
    const card=e.target.closest("details");
    for(const c of card.querySelectorAll('input[name="suggestion"]'))if(c!==e.target)c.checked=false;
    card.querySelector("select").value=e.target.value;
  }
});
w.addEventListener("input",event=>{
  if(event.target.id!=="schedule-search")return;
  S.search=event.target.value;
  updateScheduleFilters();
});
$("import-form").addEventListener("submit",async e=>{
  e.preventDefault();$("import-error").textContent="";const unlock=lock(e.submitter,"Importing…");
  try{
    const f=$("import-file").files[0], content=await fileContent(f);
    const fields=formData(e.target);
    const r=await api("/api/import",{profile:fields.profile,filename:f.name,content,team:fields.team,zone:fields.zone,auto_apply:!!fields.auto_apply});
    $("import-dialog").close();S.date="";notice(r.repeated?`${r.filename} was already imported.`:`${r.filename} · ${r.accepted} imported · ${r.auto_applied} auto-applied · ${r.skipped} duplicates · ${r.errors.length} issues`);
    await nav("imports",false);
  }catch(err){$("import-error").textContent=err.message;}finally{unlock();}
});
function workspaceId(){
  return S.d?.project.id||(typeof localStorage!=="undefined"?localStorage.getItem("sitesync-workspace"):null);
}
function savedReports(){
  if(typeof localStorage==="undefined")return [];
  return JSON.parse(localStorage.getItem("sitesync-saved-reports")||"[]");
}
function saveQueue(items){
  localStorage.setItem("sitesync-saved-reports",JSON.stringify(items));
  showSavedReports();
}
function showSavedReports(){
  const queue=savedReports();
  $("offline-button").hidden=queue.length===0;
  $("offline-button").textContent=`Saved on device (${queue.length})`;
  $("offline-items").innerHTML=queue.length?`<ul>${queue.map(item=>`<li>${key(item.reference)} ${h(item.payload.activity||item.payload.draft?.activity)}${item.error?`<span class="cell-secondary">${h(item.error)}</span>`:""}</li>`).join("")}</ul>`:
    `<p>All device reports are synchronized.</p>`;
}
async function sendOrQueue(path,payload){
  try{return await api(path,payload);}
  catch(error){
    if(!(error instanceof TypeError)||!payload.project||typeof localStorage==="undefined")throw error;
    const items=savedReports(), reference=payload.reference||payload.draft.reference;
    const previous=items.find(item=>item.path===path&&item.payload.project===payload.project&&item.reference===reference);
    if(previous&&JSON.stringify(previous.payload)!==JSON.stringify(payload))throw Error("This reference already has a different saved report on this device.");
    if(!previous){
      items.push({path,payload,reference});
      saveQueue(items);
    }
    return {offline:true};
  }
}
async function syncSavedReports(){
  if(S.syncing||!savedReports().length)return;
  S.syncing=true;
  let count=0;
  try{
    for(const item of savedReports()){
      if(item.payload.project!==workspaceId())continue;
      try{
        const payload=item.path==="/api/agent/log"?{...item.payload,auto_apply:false}:item.payload;
        await api(item.path,payload);
        saveQueue(savedReports().filter(r=>r.path!==item.path||r.reference!==item.reference||r.payload.project!==item.payload.project));
        count++;
      }catch(error){
        if(error instanceof TypeError)break;
        saveQueue(savedReports().map(r=>r.path===item.path&&r.reference===item.reference&&r.payload.project===item.payload.project?{...r,error:error.message}:r));
      }
    }
    $("offline-status").textContent=count?`Synced ${count} reports to review.`:"Pending reports require a connection to their workspace.";
    if(count)await refresh();
  }finally{S.syncing=false;}
}
$("offline-button").addEventListener("click",()=>{showSavedReports();$("offline-dialog").showModal();});
$("offline-sync").addEventListener("click",syncSavedReports);
if(typeof window!=="undefined"){
  const connection = () => {
    $("connection-label").textContent = navigator.onLine ? "Local workspace" : "Offline";
    $("connection-label").classList.toggle("is-offline", !navigator.onLine);
  };
  connection();
  window.addEventListener("offline",connection);
  window.addEventListener("online",()=>{
    connection();
    syncSavedReports();
  });
  navigator.serviceWorker?.register("/offline.js").catch(()=>{});
  showSavedReports();
}
$("quick-form").addEventListener("submit",async e=>{
  e.preventDefault();$("quick-error").textContent="";const unlock=lock(e.submitter,"Saving…");
  try{
    const payload={...formData(e.target),project:workspaceId()};
    if(payload.photo?.size){
      if(payload.photo.size>1_000_000)throw Error("Choose a photo no larger than 1 MB.");
      payload.photo=await fileContent(payload.photo);
    }else delete payload.photo;
    const r=await sendOrQueue("/api/field-sync",payload);
    $("quick-dialog").close();S.date="";S.status="pending";
    notice(r.offline?"Saved on this device. It will sync when SiteSync is reachable.":"Observation saved and waiting for review.");
    if(!r.offline)await nav("review",false);
  }
  catch(err){$("quick-error").textContent=err.message;}finally{unlock();}
});
w.addEventListener("submit",async e=>{
  const f=e.target;
  if(e.target.id==="history-filter"){
    e.preventDefault();S.history=formData(e.target);return refresh();
  }
  if(f.dataset.p6Action||f.dataset.fieldAction||f.dataset.correct||f.hasAttribute?.("data-compare")){
    e.preventDefault();
    const fields=formData(f), err=f.querySelector(".inline-error");
    if(err)err.textContent="";
    const unlock=lock(e.submitter,"Working…");
    try{
      if(f.hasAttribute("data-compare")){
        const query=new URLSearchParams({...S.history,...fields});
        const comparison=await api(`/api/history/compare?${query}`);
        const metric=(label,item)=>`<tr><td>${label}</td><td>${item.count}</td><td>${item.median??"—"}</td><td>${item.count?`${item.low} to ${item.high}`:"—"}</td></tr>`;
        $("comparison").innerHTML=`<p>${comparison.rows.length} matching activities</p><div class="table-wrap"><table aria-label="Comparable work"><thead><tr><th>MEASURE</th><th>SAMPLES</th><th>MEDIAN</th><th>RANGE</th></tr></thead><tbody>${metric("Calendar days",comparison.days)}${metric("Elapsed hours",comparison.elapsed)}${metric("Crew-hours",comparison.crew_hours)}</tbody></table></div>
          ${comparison.rows.length?`<details><summary>Show matching activities</summary><ul>${comparison.rows.map(row=>`<li>${key(row.wbs)} ${h(row.task)} · ${h(row.project)}${row.work_condition?` · ${h(row.work_condition)}`:""}</li>`).join("")}</ul></details>`:""}`;
        return;
      }
      if(f.dataset.correct){
        const {reviewer,note,destination,...corrected}=fields;
        await api(`/api/reports/${f.dataset.correct}/correct`,{reviewer,note,destination,fields:corrected});
        S.reviewer=reviewer;
        await refresh();notice("Correction approved. The original report is in the audit history.");
        return;
      }
      const action=f.dataset.p6Action;
      if(action==="cutoff"){S.p6Cutoff=fields.cutoff;await refresh();return;}
      if(action){
        const {planner,file}=fields;
        if(action==="verify"){
          const r=await api(`/api/p6/batches/${f.dataset.batch}/verify`,{filename:file.name,content:await fileContent(file)});
          if(!r.verified){
            err.textContent=r.differences.map(x=>`${x.activity} ${p6Fields[x.field]||x.field}: expected ${x.expected||"empty"}, found ${x.actual||"empty"}`).join(" · ");
            return;
          }
          await refresh();notice(`Read-back matched all ${r.activities} activities.`);return;
        }
        if(action==="source")await api("/api/p6/source",{planner,filename:file.name,content:await fileContent(file)});
        if(action==="confirm-mapping")await api("/api/p6/confirm-mapping",{...fields,revision:S.proposal.revision.id});
        if(action==="publish")await api("/api/p6/publish",{planner,cutoff:S.proposal.cutoff,token:S.proposal.token});
        S.reviewer=planner;
        await refresh();
        notice({source:"Working revision registered.","confirm-mapping":"Mapping confirmed for this revision.",publish:"Batch published. Download its XER or verify a returned file below."}[action]);
        return;
      }
      if(f.dataset.fieldAction==="rules"){
        fields.stages=fields.stages.trim().split(/\n/).map(line=>{
          const [stage,weight,extra]=line.trim().split(/\s+/);
          if(!stage||!weight||extra)throw Error("Enter one stage code and weight per line.");
          return {stage,weight};
        });
      }
      await api(`/api/field/${f.dataset.fieldAction}`,fields);
      S.reviewer=fields.reviewer;
      await refresh();notice({rules:"Completion rules saved.",claim:"Asset stage recorded.",blocker:"Blocker action saved."}[f.dataset.fieldAction]);
    }catch(error){if(err)err.textContent=error.message;else notice(error.message,true);}
    finally{unlock();}
    return;
  }
  if(!f.dataset.decision)return;
  e.preventDefault();const err=f.querySelector(".inline-error");err.textContent="";
  notice();
  const action=e.submitter?.value||"approve", values=formData(f),
    payload={...values,action,allow_late:!!values.allow_late,save_alias:!!values.save_alias};
  const unlock=lock(e.submitter,"Saving…");
  try{
    const r=await api(`/api/reports/${f.dataset.decision}/decision`,payload);
    S.reviewer=payload.reviewer;
    await refresh();
    if(S.view==="review" && document.activeElement===document.body)
      (w.querySelector(".review-card > summary") || w.querySelector("h1"))?.focus({preventScroll:true});
    notice(r.wbs?`Report approved and applied to ${r.wbs}.`:"Report rejected. Schedule unchanged.");
  }
  catch(x){err.textContent=x.message;}finally{unlock();}
});
api("/api/config").then(config=>{
  const choices=config.disciplines.map(team=>option(team,team)).join("");
  $("quick-team").innerHTML=choices;
  $("import-team").innerHTML=option("","Unspecified")+choices;
  $("agent-mode").textContent=config.time_agent==="ollama"?"Local language model":"Built-in text parser";
}).catch(()=>{});
setInterval(()=>{
  if(S.view==="schedule" && S.d && $("as-of") && w.getAttribute("aria-busy")!=="true" && !document.hidden && !document.querySelector("dialog[open]") &&
     !document.activeElement?.matches("input,select,textarea"))refresh(true);
},5000);
nav(viewFromLocation() || "schedule", false, false);
})();
