"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let token = localStorage.getItem("jp_token"), tab = "dashboard", me = null;

async function api(path, opts = {}) {
  const r = await fetch("/api" + path, {
    method: opts.method || "GET",
    headers: {"Content-Type": "application/json", ...(token ? {Authorization: "Bearer " + token} : {})},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (r.status === 401 && token) { signOut(); throw new Error("Session expired - please sign in again."); }
  const ct = r.headers.get("content-type") || "";
  const data = r.status === 204 ? null : ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(typeof data === "object" && data?.detail ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join("; ") : data.detail) : "Request failed");
  return data;
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("show"), Math.max(3200, msg.length * 60)); }
const act = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };
function signOut() { localStorage.removeItem("jp_token"); token = null; boot(); }

// Pipeline status -> semantic status token (see style.css): applied | interview | offer | action | rejected
const PILL = {
  applied: ["submitted", "approved", "queued", "running", "draft", "pending"],
  interview: ["interview"],
  offer: ["offer", "completed", "done"],
  action: ["needs_info", "awaiting_approval", "needs_verification", "needs_manual", "paused"],
  rejected: ["failed", "rejected", "cancelled", "withdrawn"],
};
const pill = s => {
  const k = Object.keys(PILL).find(k => PILL[k].includes(s)) || "";
  return `<span class="pill ${k}">${esc(s.replace(/_/g, " "))}</span>`;
};
const trustBadge = t => !t || t.level === "high" ? "" :
  `<span class="pill ${t.level === "low" ? "rejected" : "action"}" title="${esc(t.advice)}">⚠ trust ${t.score}</span>`;
const scoreCls = s => s >= 75 ? "hi" : s < 50 ? "lo" : "";

// ---------------------------------------------------------------- auth
function authView() {
  $("#nav").hidden = $("#who").hidden = true;
  $("#view").innerHTML = `<div class="card auth"><h2>Welcome to JobPilotAI</h2>
    <p class="mute">Your AI job-search agent. It prepares everything - you approve every application.</p>
    <label>Email</label><input id="em" type="email" autocomplete="username">
    <label>Password (8+ characters)</label><input id="pw" type="password" autocomplete="current-password">
    <div class="row" style="margin-top:14px"><button id="login">Sign in</button><button class="sec" id="reg">Create account</button></div></div>`;
  const go = path => act(async () => {
    const r = await api(path, {method: "POST", body: {email: $("#em").value, password: $("#pw").value}});
    token = r.token; localStorage.setItem("jp_token", token); boot();
  });
  $("#login").onclick = go("/auth/login"); $("#reg").onclick = go("/auth/register");
}

// ---------------------------------------------------------------- dashboard
async function dashboard() {
  const [a, notes, runs] = await Promise.all([api("/analytics"), api("/notifications"), api("/workflows")]);
  const c = a.confirmed, u = me.usage;
  const stat = (n, l) => `<div class="card stat"><b>${n ?? "–"}</b><span>${l}</span></div>`;
  $("#view").innerHTML = `
  <div class="grid">${stat(c.jobs_discovered, "jobs discovered")}${stat(c.applications_prepared, "applications prepared")}${stat(c.applications_submitted, "submitted (confirmed)")}
    ${stat(c.response_rate_pct == null ? null : c.response_rate_pct + "%", "response rate")}${stat(c.interview_rate_pct == null ? null : c.interview_rate_pct + "%", "interview rate")}</div>
  <div class="card"><h2>Run the agent</h2>
    <p class="mute">Searches, scores and prepares applications for your review. It never submits anything by itself.</p>
    <div class="row"><input class="grow" id="wq" placeholder="Job title or skill, e.g. data engineer"><input id="wmin" type="number" value="60" style="width:90px" title="Minimum match score">
    <button id="wgo">Run pipeline</button></div>
    ${runs.slice(0, 3).map(r => `<div class="row mute" style="margin-top:8px">Run #${r.id} ${pill(r.status)}<span class="steps">${r.steps.map(s => `${pill(s.status)} ${esc(s.name.replace(/_/g, " "))}`).join(" → ")}</span><span>${esc(r.state.summary || r.error || "")}</span>
      ${["failed", "cancelled"].includes(r.status) ? `<button class="link" data-resume="${r.id}">resume</button>` : ""}${r.status === "running" ? `<button class="link" data-stop="${r.id}">stop</button>` : ""}</div>`).join("")}</div>
  <div class="grid"><div class="card"><h2>Notifications</h2>${[...notes.due_followups, ...notes.items].slice(0, 8).map(n => `<div>• ${esc(n.message)}</div>`).join("") || '<span class="mute">Nothing yet.</span>'}</div>
  <div class="card"><h2>Learn this next <span class="mute">(what-if)</span></h2><div id="impact" class="mute">Calculating…</div></div>
  <div class="card"><h2>Plan & usage</h2><div style="text-transform:capitalize">${esc(u.plan)} plan</div><div class="mute">${u.used.applications_prepared}/${u.limits.applications_prepared} applications · ${u.used.llm_calls}/${u.limits.llm_calls} AI calls this month</div>
    <div class="mute" style="margin-top:6px">${esc(a.estimates.basis.replace(/^ESTIMATE:/, "Estimate:"))}</div></div></div>`;
  api("/insights/skill-impact").then(r => {
    $("#impact").innerHTML = r.skills.slice(0, 4).map(x => `<div style="margin-bottom:8px"><b style="color:var(--text)">${esc(x.skill)}</b> <span class="tag ok">+${x.avg_gain} avg</span>
      <div class="mute">Raises ${x.jobs_improved} of your ${r.jobs_considered} jobs${x.jobs_becoming_strong_matches ? `, ${x.jobs_becoming_strong_matches} would become strong matches` : ""}.</div></div>`).join("")
      + (r.skills.length ? '<div class="mute">Simulated from your real job list. The agent never adds a skill you haven\'t earned.</div>' : "") || "Search for jobs to see which skill would help most.";
  }).catch(() => { $("#impact").textContent = "Create a profile and search for jobs to see this."; });
  dashboardExtras().catch(e => toast(e.message));
  $("#wgo").onclick = act(async () => { await api("/workflows", {method: "POST", body: {query: $("#wq").value, min_score: +$("#wmin").value}}); toast("Pipeline started"); setTimeout(render, 1500); });
  document.querySelectorAll("[data-resume]").forEach(b => b.onclick = act(async () => { await api(`/workflows/${b.dataset.resume}/resume`, {method: "POST"}); setTimeout(render, 1200); }));
  document.querySelectorAll("[data-stop]").forEach(b => b.onclick = act(async () => { await api(`/workflows/${b.dataset.stop}/cancel`, {method: "POST"}); render(); }));
}

// ---------------------------------------------------------------- profile
const lines = v => (v || []).join("\n"), split = s => s.split("\n").map(x => x.trim()).filter(Boolean);
async function profile() {
  const p = (await api("/profile")) || {};
  const f = (id, l, v = "", t = "input") => `<div><label>${l}</label>${t === "textarea" ? `<textarea id="${id}">${esc(v)}</textarea>` : `<input id="${id}" value="${esc(v)}">`}</div>`;
  $("#view").innerHTML = `
  <div class="card"><h2>Import from resume</h2><p class="mute">Paste your resume text. You'll review the parsed draft before anything is saved.</p>
    <textarea id="rtext" placeholder="Paste resume text…" style="min-height:120px"></textarea>
    <div class="row" style="margin-top:8px"><button class="sec" id="parse">Parse resume</button><button class="sec" id="liparse">Convert LinkedIn text</button><input type="file" id="rfile" accept=".pdf,.docx,.txt,.md" class="grow"></div><div id="warn" class="warn"></div></div>
  <div class="card"><h2>Candidate profile</h2>
    <div class="grid">${f("full_name", "Full name", p.full_name)}${f("email", "Email", p.email)}${f("phone", "Phone", p.phone)}${f("headline", "Headline", p.headline)}</div>
    ${f("skills", "Skills (comma separated)", (p.skills || []).join(", "))}
    ${f("target_titles", "Target job titles (one per line)", lines(p.target_titles), "textarea")}
    <div class="grid">${f("locations", "Preferred locations (comma separated)", (p.locations || []).join(", "))}
      <div><label>Work preference</label><select id="remote_preference">${["any", "remote", "hybrid", "onsite"].map(o => `<option ${p.remote_preference === o ? "selected" : ""}>${o}</option>`).join("")}</select></div>
      ${f("salary_min", "Minimum salary", p.salary_min ?? "")}${f("work_authorization", "Work authorization (your words)", p.work_authorization)}
      <div><label>Requires visa sponsorship?</label><select id="requires_sponsorship"><option value="">(not answered)</option><option value="false" ${p.requires_sponsorship === false ? "selected" : ""}>No</option><option value="true" ${p.requires_sponsorship === true ? "selected" : ""}>Yes</option></select></div>
      ${f("availability", "Availability / notice period", (p.answers || {}).availability)}
      ${f("linkedin", "LinkedIn URL (used on employer forms)", (p.answers || {}).linkedin)}${f("website", "Website / portfolio / GitHub", (p.answers || {}).website)}${f("city", "City (used on employer forms)", (p.answers || {}).city)}</div>
    <label>Experience (JSON: title, company, start, end, bullets[])</label><textarea id="experience" style="min-height:200px;font-family:monospace">${esc(JSON.stringify(p.experience || [], null, 2))}</textarea>
    ${f("education", "Education (one per line)", lines(p.education), "textarea")}${f("certifications", "Certifications (one per line)", lines(p.certifications), "textarea")}
    <p class="mute">Only facts you enter here can appear in resumes, letters or answers.</p>
    <div class="row"><button id="save">Save profile</button><button class="sec" id="base">Build base resume</button><button class="bad" id="del">Delete my account & data</button></div></div>
  <div class="card" id="auto"><h2>Employer-site automation</h2><div class="mute">Loading…</div></div>`;
  api("/connectors").then(c => {
    const modeHelp = {off: "never touch this site", assist: "fill the form, YOU review and click Submit (recommended)", auto: "agent clicks Submit and only counts it if the site confirms"};
    $("#auto").innerHTML = `<h2>Employer-site automation</h2>
      ${c.browser_available ? "" : `<div class="warn">Browser automation isn't installed on this server, so every application uses the manual hand-off. Install: <code>${esc(c.install_hint)}</code></div>`}
      <p class="mute">Used only after you approve an application. The agent never ticks consent boxes, never answers demographic questions, never bypasses a CAPTCHA, and never submits with required answers missing.</p>
      ${c.sites.map(x => `<div class="row" style="margin:6px 0"><b style="min-width:100px">${esc(x.label)}</b><select data-site="${esc(x.id)}" style="width:auto">${["off", "assist", "auto"].map(m => `<option value="${m}" ${x.mode === m ? "selected" : ""} ${m === "auto" && !c.browser_available ? "disabled" : ""}>${m}</option>`).join("")}</select><span class="mute">${esc(modeHelp[x.mode])}</span></div>`).join("")}
      <label class="row" style="margin-top:8px"><input type="checkbox" id="ack" style="width:auto"> I have read each site's terms of use and accept responsibility for using auto mode (required for auto)</label>
      <div class="row" style="margin-top:8px"><button id="saveauto">Save automation settings</button></div>`;
    $("#saveauto").onclick = act(async () => {
      const modes = {}; document.querySelectorAll("[data-site]").forEach(s => modes[s.dataset.site] = s.value);
      await api("/settings/automation", {method: "PUT", body: {modes, acknowledge_terms: $("#ack").checked}}); toast("Automation settings saved");
    });
  }).catch(() => { $("#auto").innerHTML = '<h2>Employer-site automation</h2><div class="mute">Sign in to manage this.</div>'; });
  const fill = d => {
    const set = (id, v) => { if (v !== undefined && v !== null && $("#" + id)) $("#" + id).value = v; };
    ["full_name", "email", "phone", "headline"].forEach(k => set(k, d[k]));
    set("skills", (d.skills || []).join(", ")); set("experience", JSON.stringify(d.experience || [], null, 2));
    set("education", lines(d.education)); set("certifications", lines(d.certifications));
    $("#warn").innerHTML = (d.warnings || []).map(w => "⚠ " + esc(w)).join("<br>");
    toast("Draft loaded - review, then Save");
  };
  $("#parse").onclick = act(async () => fill(await api("/profile/parse-resume", {method: "POST", body: {text: $("#rtext").value}})));
  $("#liparse").onclick = act(async () => fill(await api("/linkedin/to-profile", {method: "POST", body: {text: $("#rtext").value}})));
  $("#rfile").onchange = act(async e => {
    const body = new FormData(); body.append("file", e.target.files[0]);
    const r = await fetch("/api/profile/parse-resume-file", {method: "POST", headers: {Authorization: "Bearer " + token}, body});
    const data = await r.json(); if (!r.ok) throw new Error(data.detail || "Could not import that file");
    fill(data);
  });
  $("#save").onclick = act(async () => {
    const v = id => $("#" + id).value;
    let experience; try { experience = JSON.parse(v("experience") || "[]"); } catch { throw new Error("Experience must be valid JSON"); }
    await api("/profile", {method: "PUT", body: {
      full_name: v("full_name"), email: v("email"), phone: v("phone"), headline: v("headline"),
      skills: v("skills").split(",").map(s => s.trim()).filter(Boolean), target_titles: split(v("target_titles")),
      locations: v("locations").split(",").map(s => s.trim()).filter(Boolean), remote_preference: v("remote_preference"),
      salary_min: v("salary_min") ? +v("salary_min") : null, work_authorization: v("work_authorization"),
      requires_sponsorship: v("requires_sponsorship") === "" ? null : v("requires_sponsorship") === "true",
      answers: {...(p.answers || {}), availability: v("availability"), linkedin: v("linkedin"), website: v("website"), city: v("city")}, experience, education: split(v("education")), certifications: split(v("certifications"))}});
    toast("Profile saved");
  });
  $("#base").onclick = act(async () => { const r = await api("/resumes/base", {method: "POST"}); showResume(r); });
  $("#del").onclick = act(async () => { if (confirm("Permanently delete your account and all data?")) { await api("/account", {method: "DELETE"}); signOut(); } });
}
function showResume(r) {
  const rep = r.report || {};
  const d = document.createElement("div"); d.className = "card"; d.innerHTML = `<h2>${esc(r.label)} ${r.approved ? pill("approved") : ""}</h2>
    ${rep.keyword_coverage != null ? `<div>Keyword coverage: <b>${rep.keyword_coverage}%</b> ${(rep.missing_keywords || []).map(k => `<span class="tag miss">${esc(k)}</span>`).join("")}</div><div class="mute">${esc(rep.note || "")}</div>` : ""}
    ${[...(rep.ats || []), ...(rep.issues || [])].map(i => `<div class="warn">⚠ ${esc(i)}</div>`).join("")}<pre>${esc(r.text)}</pre>
    <div class="row"><button id="rap">Approve this resume</button><a href="#" id="rdl">Open printable version</a></div>`;
  $("#view").prepend(d); d.scrollIntoView();
  $("#rap", d).onclick = act(async () => { await api(`/resumes/${r.id}/approve`, {method: "POST"}); toast("Resume approved"); });
  $("#rdl", d).onclick = act(async e => { e.preventDefault(); const h = await api(`/resumes/${r.id}/export?format=html`); const w = window.open(); w.document.write(h); w.document.close(); });
}

// ---------------------------------------------------------------- jobs
let jobsCache = [];
async function jobs() {
  jobsCache = await api("/jobs");
  $("#view").innerHTML = `
  <div class="card"><h2>Find jobs</h2><div class="row"><input class="grow" id="q" placeholder="Title, skill or company"><input id="loc" placeholder="Location" style="width:160px">
    <label class="row" style="margin:0"><input type="checkbox" id="rem" style="width:auto">Remote only</label><button id="go">Search</button><button class="sec" id="imp">Paste a job…</button><button class="sec" id="svs">Save search</button></div>
    <div class="row filterbar"><span class="mute">Filter saved jobs:</span>
      <select id="fmode"><option value="">Any work mode</option><option>remote</option><option>hybrid</option><option>onsite</option></select>
      <select id="fscore"><option value="0">Any match</option><option value="50">50+</option><option value="70">70+</option><option value="85">85+</option></select>
      <input id="fsal" type="number" min="0" step="5000" placeholder="Min salary" style="width:130px"><input id="fskill" placeholder="Skill" style="width:120px">
      <select id="fage"><option value="0">Any date</option><option value="7">Past week</option><option value="30">Past month</option></select>
      <select id="fsort"><option value="score">Best match</option><option value="salary">Highest pay</option><option value="newest">Newest</option></select></div>
    <div id="sres" class="mute"></div><div id="saved" style="margin-top:8px"></div></div><div id="jlist"></div>`;
  const savedList = async () => {
    const ss = await api("/searches");
    $("#saved").innerHTML = ss.length ? `<div class="mute">Saved searches (<button class="link" id="runall">run all</button>):</div>` + ss.map(x => `<div class="row"><span class="tag">${esc(x.name)}</span><span class="mute">${esc(x.query)}${x.last_run ? ` · last run found ${x.last_new} new` : ""}</span><button class="link" data-srun="${x.id}">run</button><button class="link" data-sdel="${x.id}">delete</button></div>`).join("") : "";
  };
  savedList();
  $("#saved").onclick = act(async e => {
    if (e.target.id === "runall") { const r = await api("/searches/run-all", {method: "POST"}); toast(`${r.results.reduce((n, x) => n + x.new, 0)} new jobs across ${r.results.length} searches`); }
    else if (e.target.dataset.srun) { const r = await api(`/searches/${e.target.dataset.srun}/run`, {method: "POST"}); toast(`${r.new} new jobs`); }
    else if (e.target.dataset.sdel) await api(`/searches/${e.target.dataset.sdel}`, {method: "DELETE"});
    else return;
    jobsCache = await api("/jobs"); list(); savedList();
  });
  $("#svs").onclick = act(async () => {
    const q = $("#q").value.trim(); if (!q) throw new Error("Type a search first");
    await api("/searches", {method: "POST", body: {name: q, query: q, location: $("#loc").value, remote: $("#rem").checked ? true : null}}); toast("Search saved"); savedList();
  });
  const list = () => $("#jlist").innerHTML = jobsCache.map(j => `<div class="card job"><div class="score ${scoreCls(j.score)}">${j.score == null ? "–" : Math.round(j.score)}</div>
    <div class="meta"><h3>${esc(j.title)}</h3><div class="mute">${esc([j.company, j.location, j.work_mode !== "unknown" ? j.work_mode : "", j.salary_min ? `$${j.salary_min / 1000}k–${j.salary_max / 1000}k` : "", "via " + [j.source, ...j.seen_in].join(", ")].filter(Boolean).join(" · "))}</div>
    <div>${trustBadge(j.trust)}${j.required_skills.map(s => `<span class="tag">${esc(s)}</span>`).join("")}</div></div>
    <div class="row"><button class="sec" data-open="${j.id}">Details</button><button data-prep="${j.id}">Prepare application</button></div></div>`).join("") || '<div class="card mute">No jobs yet. Run a search.</div>';
  list();
  const filtered = () => "/jobs?" + new URLSearchParams({work_mode: $("#fmode").value, min_score: $("#fscore").value, salary_min: $("#fsal").value || 0, skill: $("#fskill").value, posted_within_days: $("#fage").value, sort: $("#fsort").value});
  document.querySelectorAll(".filterbar select, .filterbar input").forEach(el => el.onchange = act(async () => { jobsCache = await api(filtered()); list(); }));
  $("#jlist").onclick = act(async e => {
    const open = e.target.dataset.open, prep = e.target.dataset.prep;
    if (open) return jobDetail(+open);
    if (prep) { const a = await api(`/jobs/${prep}/prepare`, {method: "POST"}); toast("Prepared - review it under Applications"); setTab("applications"); }
  });
  $("#go").onclick = act(async () => {
    const r = await api("/jobs/search", {method: "POST", body: {query: $("#q").value, location: $("#loc").value, remote: $("#rem").checked ? true : null}});
    $("#sres").textContent = `${r.new.length} new, ${r.duplicates_skipped} duplicates skipped` + (r.source_errors.length ? ` · source errors: ${r.source_errors.join("; ")}` : "");
    jobsCache = await api("/jobs"); list();
  });
  $("#imp").onclick = act(async () => {
    const title = prompt("Job title"); if (!title) return; const company = prompt("Company"); const description = prompt("Paste the job description");
    if (!company || !description) return; await api("/jobs/import", {method: "POST", body: {title, company, description}}); jobs();
  });
}
async function jobDetail(id) {
  const j = await api(`/jobs/${id}`), m = j.match;
  const box = document.createElement("div"); box.className = "card";
  box.innerHTML = `<h2>${esc(j.title)} - ${esc(j.company)}</h2>${m ? `<p>${esc(m.explanation)}</p>
    <div>${m.matched_required.map(s => `<span class="tag ok">✓ ${esc(s)}</span>`).join("")}${m.missing_required.map(s => `<span class="tag miss">✗ ${esc(s)}</span>`).join("")}</div>
    ${m.flags.map(f => `<div class="warn">⚠ ${esc(f)}</div>`).join("")}
    <div class="mute">Breakdown: ${Object.entries(m.breakdown).map(([k, v]) => `${k} ${v == null ? "n/a" : Math.round(v * 100) + "%"}`).join(" · ")}</div>` : '<p class="mute">Create a profile to see your match.</p>'}
    ${j.trust.signals.length ? `<div class="ai-note" style="margin-top:8px"><b>Job trust ${j.trust.score}/100 (${esc(j.trust.level)})</b> - ${esc(j.trust.advice)}${j.trust.signals.map(x => `<div>• ${esc(x.text)}</div>`).join("")}</div>` : `<div class="mute" style="margin-top:6px">✓ Job trust ${j.trust.score}/100 - no red flags detected</div>`}
    <div id="proof"></div>
    <details><summary>Job description</summary><pre>${esc(j.description)}</pre></details>
    <div class="row" style="margin-top:10px"><button class="sec" id="rs">Tailor resume</button><button class="sec" id="iv">Interview prep</button><button class="sec" id="bm">${j.bookmarked ? "Unbookmark" : "Bookmark"}</button></div><div id="extra"></div>`;
  $("#view").prepend(box); box.scrollIntoView();
  api(`/jobs/${id}/evidence`).then(ev => {
    const icon = {proven: "✅", listed_only: "⚠️", missing: "❌"}, label = {proven: "Proven", listed_only: "Listed only", missing: "Missing - don't claim"};
    $("#proof", box).innerHTML = `<h3>Proof map</h3><div class="mute">${esc(ev.summary)}</div>` + ev.rows.map(r => `<div style="margin:4px 0"><span class="pill ${r.status === "proven" ? "offer" : r.status === "missing" ? "rejected" : "action"}">${icon[r.status]} ${label[r.status]}</span> <b>${esc(r.skill)}</b>${r.required ? "" : ' <span class="mute">(preferred)</span>'}${r.years ? ` <span class="mute">~${r.years}y</span>` : ""}
      ${r.evidence.map(e => `<div class="mute" style="margin-left:18px">↳ ${esc(e.role)}${e.company ? " @ " + esc(e.company) : ""}: ${esc(e.bullet)}</div>`).join("")}</div>`).join("")
      + (ev.weak.length ? `<div class="warn">Be ready to back up: ${ev.weak.map(esc).join(", ")} (on your skills list but not shown in any role).</div>` : "");
  }).catch(() => {});
  $("#rs", box).onclick = act(async () => showResume(await api(`/jobs/${id}/resume`, {method: "POST"})));
  $("#bm", box).onclick = act(async () => { await api(`/jobs/${id}/bookmark`, {method: "POST"}); toast("Updated"); });
  $("#iv", box).onclick = act(async () => {
    const p = await api(`/jobs/${id}/interview-prep`, {method: "POST"});
    $("#extra", box).innerHTML = Object.entries(p.questions).map(([c, qs]) => `<h3>${esc(c)}</h3>${qs.map(q => `<details><summary>${esc(q)}</summary><textarea data-ans placeholder="Type your answer… (be truthful - the coach flags skills you don't have)"></textarea><div class="row" style="margin-top:6px"><button class="sec" data-grade="${esc(q)}">Get feedback</button></div><div data-fb></div></details>`).join("")}`).join("")
      + `<h3>From your resume</h3>${p.resume_based_questions.map(q => `<div>• ${esc(q)}</div>`).join("")}<h3>Study plan</h3>${p.study_plan.map(s => `<div>Day ${s.day}: <b>${esc(s.focus)}</b> - ${esc(s.task)}</div>`).join("")}
      <h3>STAR method</h3>${Object.entries(p.star_template).map(([k, v]) => `<div><b>${k}</b>: ${esc(v)}</div>`).join("")}<p class="mute">${esc(p.company_research)}</p>`;
    $("#extra", box).onclick = act(async e => {
      const q = e.target.dataset.grade; if (!q) return;
      const d = e.target.closest("details"), fb = await api(`/jobs/${id}/interview-feedback`, {method: "POST", body: {question: q, answer: d.querySelector("[data-ans]").value}});
      d.querySelector("[data-fb]").innerHTML = `<div class="ai-note" style="margin-top:8px"><b>${fb.score}/100 · ${esc(fb.verdict)}</b> <span class="mute">(${fb.words} words)</span>
        ${fb.strengths.map(x => `<div>✓ ${esc(x)}</div>`).join("")}${fb.improvements.map(x => `<div class="warn">→ ${esc(x)}</div>`).join("")}${fb.warnings.map(x => `<div class="err">⚠ ${esc(x)}</div>`).join("")}</div>`;
    });
  });
}

// ---------------------------------------------------------------- applications
async function applications() {
  const apps = await api("/applications");
  $("#view").innerHTML = `<div class="row" style="margin-bottom:12px"><h2 style="margin:0" class="grow">Applications</h2><a href="#" id="csv">Export CSV</a></div>` +
    (apps.map(a => `<div class="card" id="app${a.id}"><div class="row"><h3 class="grow">${esc(a.job.title)} · ${esc(a.job.company)}</h3>${pill(a.status)}</div>
      ${a.missing_info.length ? `<div class="warn">The agent needs your input - it won't guess these:</div>${a.missing_info.map(m => `<label>${esc(m.question)} <span class="mute">(${esc(m.reason)})</span></label><input data-miss="${esc(m.key)}">`).join("")}<div class="row" style="margin-top:8px"><button data-save="${a.id}">Save answers</button></div>` : ""}
      <details><summary>Cover letter & answers</summary><label>Cover letter</label><textarea data-cl="${a.id}" style="min-height:180px">${esc(a.cover_letter)}</textarea><button class="sec" data-sacl="${a.id}">Save letter</button>
        ${Object.values(a.answers).map(x => `<div style="margin-top:8px"><b>${esc(x.question)}</b> ${x.needs_review ? '<span class="tag miss">review</span>' : ""}<span class="tag">${esc(x.source)}</span><div>${esc(x.answer)}</div></div>`).join("")}</details>
      <details><summary>Timeline</summary><ul class="timeline">${a.timeline.map(t => { const more = [t.via && "via " + t.via, t.mode && "mode " + t.mode, t.reference && "ref: " + t.reference, t.reason, t.error, t.message].filter(Boolean).join(" · "); return `<li>${esc(t.at)} - <b>${esc(t.event.replace(/_/g, " "))}</b>${more ? ` <span class="mute">${esc(more)}</span>` : ""}</li>`; }).join("")}</ul></details>
      <div class="row" style="margin-top:10px">
        ${a.status === "awaiting_approval" ? `<button data-approve="${a.id}">Approve</button>` : ""}
        ${["approved", "failed"].includes(a.status) ? `<button data-submit="${a.id}">Submit</button>` : ""}
        ${a.status === "needs_verification" ? `<button class="sec" data-verify="${a.id}">Verify in browser</button>` : ""}${["needs_verification", "needs_manual", "approved"].includes(a.status) ? `<button class="sec" data-confirm="${a.id}">I submitted it</button>` : ""}
        ${["submitted", "interview", "offer", "rejected", "withdrawn"].includes(a.status) ? `<span class="mute">Mark as:</span>` + ["interview", "offer", "rejected", "withdrawn"].map(s => `<button class="sec" data-status="${a.id}:${s}">${s[0].toUpperCase() + s.slice(1)}</button>`).join("") : ""}
        ${!["submitted", "interview", "offer", "rejected", "withdrawn", "cancelled"].includes(a.status) ? `<button class="bad" data-cancel="${a.id}">Cancel</button>` : ""}
        ${["submitted", "interview", "offer"].includes(a.status) ? `<button class="sec" data-draft="${a.id}:follow_up">Draft follow-up</button>` : ""}${["interview", "offer"].includes(a.status) ? `<button class="sec" data-draft="${a.id}:thank_you">Draft thank-you</button>` : ""}${!["cancelled", "rejected", "withdrawn"].includes(a.status) ? `<button class="sec" data-draft="${a.id}:outreach">Draft recruiter note</button>` : ""}
        ${a.job.url ? `<a href="${esc(a.job.url)}" target="_blank" rel="noopener noreferrer">Job posting ↗</a>` : ""}</div>
      <div class="row" style="margin-top:8px"><input class="grow" data-notes="${a.id}" placeholder="Notes" value="${esc(a.notes)}"><input type="date" data-fu="${a.id}" value="${esc(a.follow_up_date)}"><button class="sec" data-sn="${a.id}">Save</button></div></div>`).join("") || '<div class="card mute">No applications yet. Prepare one from the Jobs tab.</div>');
  $("#csv").onclick = act(async e => { e.preventDefault(); const t = await api("/applications/export"); const w = window.open(); w.document.write("<pre>" + esc(t) + "</pre>"); });
  $("#view").onclick = act(async e => {
    const d = e.target.dataset, post = (p, b) => api(p, {method: "POST", body: b});
    if (d.draft) {
      const [id, kind] = d.draft.split(":"), r = await post(`/applications/${id}/draft`, {kind});
      const host = $(`#app${id}`); host.querySelector(".draft")?.remove();
      host.insertAdjacentHTML("beforeend", `<div class="draft ai-note" style="margin-top:10px"><b>${esc(kind.replace("_", " "))} draft</b> <span class="mute">${r.ai_generated ? "AI-written, truth-checked" : "template, truth-checked"} · ${esc(r.note)}</span><textarea style="min-height:140px;margin-top:6px">${esc(r.text)}</textarea></div>`);
      return;
    }
    if (d.approve) await post(`/applications/${d.approve}/approve`);
    else if (d.submit) { const r = await post(`/applications/${d.submit}/submit`); const last = r.timeline.at(-1) || {}; toast(r.status === "submitted" ? "Submitted ✔ (site confirmed)" : r.status === "needs_verification" ? (last.message || "Finish on the employer site, then verify") : r.status === "needs_manual" ? ("Your turn: " + (last.reason || "manual step needed")) : r.status === "failed" ? ("Failed: " + (last.error || "")) : r.status.replace(/_/g, " ")); }
    else if (d.verify) { const r = await post(`/applications/${d.verify}/verify`); toast(r.status === "submitted" ? "Confirmed ✔ - the site showed its confirmation" : (r.timeline.at(-1)?.message || "Not confirmed yet")); }
    else if (d.confirm) { const ref = prompt("Paste the confirmation number/email text (optional)") ?? null; if (ref === null) return; await post(`/applications/${d.confirm}/confirm`, {reference: ref}); }
    else if (d.cancel) await post(`/applications/${d.cancel}/cancel`);
    else if (d.status) { const [id, s] = d.status.split(":"); await api(`/applications/${id}/status`, {method: "PUT", body: {status: s}}); }
    else if (d.save) { const answers = {}; document.querySelectorAll(`#app${d.save} [data-miss]`).forEach(i => i.value && (answers[i.dataset.miss] = i.value)); await api(`/applications/${d.save}/answers`, {method: "PUT", body: {answers}}); }
    else if (d.sacl) await api(`/applications/${d.sacl}/cover-letter`, {method: "PUT", body: {text: $(`[data-cl="${d.sacl}"]`).value}});
    else if (d.sn) await api(`/applications/${d.sn}/notes`, {method: "PATCH", body: {notes: $(`[data-notes="${d.sn}"]`).value, follow_up_date: $(`[data-fu="${d.sn}"]`).value}});
    else return;
    applications();
  });
}

// ---------------------------------------------------------------- activity
// action -> [label, icon, status-token class]
const ACTIONS = {
  registered: ["Account created", "👤", "applied"], profile_updated: ["Profile updated", "📝", "applied"],
  workflow_created: ["Pipeline started", "🚀", "applied"], jobs_discovered: ["Jobs discovered", "🔎", "applied"],
  job_scored: ["Jobs scored", "🎯", "applied"], resume_tailored: ["Resume tailored", "📄", "interview"],
  resume_approved: ["Resume approved", "✔", "offer"], application_prepared: ["Application prepared", "📦", "applied"],
  application_approved: ["Application approved", "✔", "offer"], answers_provided: ["Answers provided", "💬", "applied"],
  submission_attempted: ["Submission attempted", "📨", "action"], submission_verified: ["Submission verified", "✔", "offer"],
  submission_failed: ["Submission failed", "⚠", "rejected"], user_confirmed_submission: ["You confirmed you submitted", "✔", "offer"],
  status_updated: ["Status updated", "🔄", "interview"], automation_settings_changed: ["Automation settings changed", "⚙", "action"],
  interview_prep_generated: ["Interview prep generated", "🎤", "interview"], mock_interview_answer_graded: ["Mock answer graded", "🎓", "interview"],
  draft_generated: ["Message drafted", "✉", "interview"], llm_failed: ["AI call failed (fallback used)", "⚠", "rejected"],
  llm_output_rejected: ["AI output blocked by truth guard", "🛡", "action"],
};
const actionInfo = a => ACTIONS[a] || [String(a).replace(/_/g, " ").replace(/^./, c => c.toUpperCase()), "•", ""];
const actorLabel = a => a === "user" ? "You" : a === "system" ? "System" : "Agent: " + String(a).replace(/^agent:/, "").replace(/_/g, " ");
function fmtVal(v) {
  if (v == null || v === "") return "";
  if (Array.isArray(v)) return v.length ? v.map(fmtVal).join(", ") : "";
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${k.replace(/_/g, " ")}: ${fmtVal(x)}`).join("; ");
  return String(v);
}
function detailChips(d) {
  if (!d || typeof d !== "object") return d ? `<span class="tag">${esc(fmtVal(d))}</span>` : "";
  return Object.entries(d).map(([k, v]) => [k, fmtVal(v)]).filter(([, v]) => v !== "")
    .map(([k, v]) => `<span class="tag" title="${esc(k)}"><span class="k">${esc(k.replace(/_/g, " "))}</span> ${esc(v.length > 80 ? v.slice(0, 80) + "…" : v)}</span>`).join("");
}
let actFilter = "all";
async function activity() {
  const rows = await api("/audit?limit=200");
  const FILTERS = {all: "All", me: "You", agents: "Agents", apps: "Applications"};
  const keep = r => actFilter === "all" || (actFilter === "me" && r.actor === "user") ||
    (actFilter === "agents" && r.actor.startsWith("agent")) || (actFilter === "apps" && /application|submission|status|answers/.test(r.action));
  const shown = rows.filter(keep);
  const days = {};
  shown.forEach(r => { const d = new Date(r.at); (days[d.toLocaleDateString(undefined, {weekday: "long", month: "long", day: "numeric", year: "numeric"})] ||= []).push([r, d]); });
  $("#view").innerHTML = `<div class="card"><div class="row" style="justify-content:space-between"><div><h2>Activity log</h2>
    <p class="mute">Every consequential action by you or an agent - nothing happens silently.</p></div>
    <div class="filters">${Object.entries(FILTERS).map(([k, l]) => `<button class="chipbtn${k === actFilter ? " on" : ""}" data-f="${k}">${l}</button>`).join("")}</div></div>
    ${shown.length ? Object.entries(days).map(([day, items]) => `<h3 class="daylabel">${esc(day)}</h3><ul class="feed">${items.map(([r, d]) => {
      const [label, icon, cls] = actionInfo(r.action), chips = detailChips(r.detail);
      return `<li class="ev"><span class="ico ${cls}" aria-hidden="true">${icon}</span><div class="evbody">
        <div class="evhead"><b>${esc(label)}</b><span class="mute">${esc(actorLabel(r.actor))} · ${esc(d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}))}</span></div>
        ${chips ? `<div class="evdetail">${chips}</div>` : ""}</div></li>`; }).join("")}</ul>`).join("")
      : `<div class="empty"><div class="emptyico">🗂</div><b>No activity ${actFilter === "all" ? "yet" : "in this view"}</b><p class="mute">${actFilter === "all" ? "Actions appear here as you update your profile, search jobs and prepare applications." : "Try another filter."}</p></div>`}
  </div>`;
  document.querySelectorAll("[data-f]").forEach(b => b.onclick = () => { actFilter = b.dataset.f; activity(); });
}

// ---------------------------------------------------------------- shell
const views = {dashboard, profile, jobs, applications, activity};
function setTab(t) { tab = t; render(); }
async function render() {
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("on", a.dataset.tab === tab));
  $("#view").onclick = null;   // each view installs its own delegated handler; drop the previous tab's
  try { await views[tab](); }
  catch (e) { $("#view").innerHTML = `<div class="card"><h2>Something went wrong</h2><p class="err">${esc(e.message)}</p><button id="retry">Try again</button></div>`; $("#retry").onclick = render; toast(e.message); }
}
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("jp_theme", t);
  const b = $("#theme"); b.textContent = t === "dark" ? "☀️" : "🌙";
  b.title = b.ariaLabel = t === "dark" ? "Switch to light mode" : "Switch to dark mode";
}
async function boot() {
  if (!token) return authView();
  try { me = await api("/me"); } catch { return authView(); }
  $("#nav").hidden = $("#who").hidden = false; $("#whoText").textContent = me.email;
  render();
}
$("#nav").onclick = e => e.target.dataset.tab && setTab(e.target.dataset.tab);
$("#logout").onclick = signOut;
$("#theme").onclick = () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
applyTheme(document.documentElement.dataset.theme || "light");
fetch("/api/storage").then(r => r.json()).then(s => {
  if (s.temporary) document.querySelector("header").insertAdjacentHTML("afterend", '<div class="demo-banner" role="alert">Demo mode: no database is connected, so accounts and data are erased without warning. Do not enter real personal details.</div>');
}).catch(() => {});
boot();
