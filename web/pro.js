"use strict";
// Career-platform views (Resume Studio, Interviews, Career, Billing). Uses the helpers defined in app.js.

const card = (title, body, extra = "") => `<div class="card" ${extra}><h2>${title}</h2>${body}</div>`;
const opts = (list, sel) => list.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(sel ?? "") ? "selected" : ""}>${esc(l)}</option>`).join("");
const emptyNote = t => `<p class="mute">${t}</p>`;
const nice = s => String(s).replace(/_/g, " ");
const FEATURE_LABELS = {applications_prepared: "Applications prepared", llm_calls: "AI calls", ats_checks: "ATS checks", mock_interviews: "Mock interview answers",
  career_agent_runs: "Career agent runs", exports: "Resume exports", linkedin_tools: "LinkedIn tools", daily_applications: "Applications per day"};
const meter = (used, limit) => `<div class="meter"><i style="width:${Math.min(100, limit ? 100 * used / limit : 100)}%" class="${used >= limit ? "full" : ""}"></i></div>`;

// Authenticated binary download (PDF, DOCX, ICS, CSV).
async function download(path, filename) {
  const r = await fetch("/api" + path, {headers: {Authorization: "Bearer " + token}});
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Download failed");
  const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
const jobOptions = async (first = "No specific job") => [["", first], ...(await api("/jobs?limit=100")).map(j => [j.id, `${j.title} @ ${j.company}`])];

Object.assign(ACTIONS, {
  preferences_updated: ["Preferences updated", "⚙", "applied"], resume_edited: ["Resume edited", "✏", "interview"],
  resume_imported: ["Resume imported", "📥", "applied"], resume_exported: ["Resume exported", "⬇", "applied"], ats_checked: ["ATS check run", "🧪", "interview"],
  linkedin_analyzed: ["LinkedIn profile analysed", "🔗", "interview"], linkedin_converted: ["LinkedIn converted to draft", "🔗", "applied"],
  interview_session_started: ["Mock interview started", "🎤", "interview"], interview_answer_evaluated: ["Answer evaluated", "🎓", "interview"],
  interview_session_completed: ["Mock interview completed", "🏁", "offer"], interview_scheduled: ["Interview scheduled", "📅", "offer"],
  interview_reminders_sent: ["Interview reminder sent", "⏰", "action"], interview_event_removed: ["Interview removed", "🗑", "rejected"],
  career_agent_started: ["Career agent started", "🤖", "applied"], career_agent_completed: ["Career agent finished", "🤖", "offer"],
  checkout_started: ["Checkout started", "💳", "action"], subscription_started: ["Subscription active", "💳", "offer"],
  subscription_ended: ["Subscription ended", "💳", "rejected"],
});

// ================================================================ Resume Studio
views.studio = async function () {
  const [list, templates, jobsList] = await Promise.all([api("/resumes"), api("/resume-templates"), jobOptions("Base resume (no specific job)")]);
  $("#view").innerHTML = card("Resume Studio", `
    <p class="mute">Every version is built only from facts in your Profile. Edits are fact-checked and saved as a new version.</p>
    <div class="row"><select id="sjob" class="grow">${opts(jobsList)}</select><select id="stpl">${opts(templates.map(t => [t.id, t.id[0].toUpperCase() + t.id.slice(1)]))}</select><button id="snew">Create resume</button></div>`)
    + card("Versions", list.length ? list.map(r => `<div class="row listrow"><div class="grow"><b>${esc(r.label)}</b>
        <div class="mute">${esc(new Date(r.created_at).toLocaleString())}${r.report?.keyword_coverage != null ? ` · keyword coverage ${r.report.keyword_coverage}%` : ""}${typeof r.report?.ats === "number" ? ` · ATS ${r.report.ats}` : ""}</div></div>
        <button class="sec" data-open="${r.id}">Open</button></div>`).join("")
      + (list.length > 1 ? `<div class="row" style="margin-top:12px"><span class="mute">Compare</span><select id="ca">${opts(list.map(r => [r.id, r.label]), list[1].id)}</select><select id="cb">${opts(list.map(r => [r.id, r.label]), list[0].id)}</select><button class="sec" id="cmp">Compare</button></div><div id="cmpout"></div>` : "")
      : emptyNote("No resumes yet. Create one above."))
    + `<div id="rdetail"></div>`
    + card("LinkedIn optimiser", `<p class="mute">Paste the text of your LinkedIn profile (we never log in to or scrape LinkedIn). Leave empty to review your saved profile.</p>
      <textarea id="litext" placeholder="Headline: ...&#10;About&#10;...&#10;Experience&#10;..."></textarea>
      <div class="row" style="margin-top:8px"><button id="lian">Analyse</button></div><div id="liout"></div>`);

  const open = async id => {
    const r = await api(`/resumes/${id}`), c = r.content;
    $("#rdetail").innerHTML = card(esc(r.label), `
      <div class="row"><select id="rjob" class="grow">${opts(await jobOptions("ATS: general check"), r.job_id ?? "")}</select><button id="ats">Run ATS check</button></div>
      <div id="atsout"></div>
      <div class="row" style="margin:12px 0"><span class="mute">Download:</span>${["pdf", "docx", "html", "txt"].map(f => `<button class="sec" data-dl="${f}">${f.toUpperCase()}</button>`).join("")}</div>
      <details><summary>Preview</summary><pre class="preview">${esc(r.text)}</pre></details>
      <details><summary>Edit this version</summary>
        <label>Headline</label><input id="eh" value="${esc(c.headline || "")}">
        <label>Summary</label><textarea id="es">${esc(c.summary || "")}</textarea>
        <label>Skills (comma separated - must already be in your Profile)</label><input id="ek" value="${esc((c.skills || []).join(", "))}">
        <label>Template</label><select id="et">${opts(templates.map(t => [t.id, t.id]), c.template || "classic")}</select>
        ${(c.experience || []).map((e, i) => `<label>${esc(e.title)} ${e.company ? "@ " + esc(e.company) : ""} - bullets (one per line)</label><textarea data-bul="${i}">${esc((e.bullets || []).join("\n"))}</textarea>`).join("")}
        <div class="row" style="margin-top:8px"><button id="esave">Save as new version</button></div></details>`);
    $("#ats").onclick = act(async () => {
      const jid = $("#rjob").value, a = await api(`/resumes/${id}/ats${jid ? `?job_id=${jid}` : ""}`), k = a.keywords;
      $("#atsout").innerHTML = `<div class="row" style="margin-top:10px"><div class="score ${scoreCls(a.score)}">${a.score}</div><div><b>${esc(a.grade)}</b><div class="mute">${a.word_count} words${a.job_specific ? " · scored against the job" : ""}</div></div></div>
        ${a.breakdown.map(b => `<div class="barrow"><span>${esc(b.name)}</span>${meter(b.score, b.max).replace('class="full"', 'class=""')}<span class="mute">${Math.round(b.score)}/${b.max}</span></div>`).join("")}
        ${a.suggestions.length ? `<div class="ai-note"><b>Fix next</b>${a.suggestions.map(s => `<div>• ${esc(s)}</div>`).join("")}</div>` : ""}
        ${a.job_specific ? `<div style="margin-top:8px">${k.matched.map(s => `<span class="tag ok">✓ ${esc(s)}</span>`).join("")}${k.missing_required.concat(k.missing_preferred).map(s => `<span class="tag miss">✗ ${esc(s)}</span>`).join("")}</div>
          ${k.other_terms.length ? `<div class="mute">Other words this posting repeats (use only if true): ${esc(k.other_terms.join(", "))}</div>` : ""}` : ""}`;
    });
    $("#rdetail").querySelectorAll("[data-dl]").forEach(b => b.onclick = act(() => download(`/resumes/${id}/export?format=${b.dataset.dl}`, `resume-${id}.${b.dataset.dl}`)));
    $("#esave").onclick = act(async () => {
      const experience = (c.experience || []).map((e, i) => ({...e, bullets: split($(`[data-bul="${i}"]`).value)}));
      const n = await api(`/resumes/${id}`, {method: "PUT", body: {headline: $("#eh").value, summary: $("#es").value, skills: $("#ek").value.split(",").map(s => s.trim()).filter(Boolean), template: $("#et").value, experience}});
      toast("Saved as a new version"); await views.studio(); window.studioOpen(n.id);
    });
    $("#rdetail").scrollIntoView({behavior: "smooth"});
  };
  window.studioOpen = open;
  $("#view").onclick = act(async e => { if (e.target.dataset.open) await open(e.target.dataset.open); });
  $("#snew").onclick = act(async () => {
    const jid = $("#sjob").value;
    const r = await api("/resumes", {method: "POST", body: {job_id: jid ? +jid : null, template: $("#stpl").value}});
    toast("Resume created"); await views.studio(); await window.studioOpen(r.id);
  });
  if ($("#cmp")) $("#cmp").onclick = act(async () => {
    const c = await api(`/resumes/${$("#ca").value}/compare-detail/${$("#cb").value}`);
    $("#cmpout").innerHTML = `<p>ATS ${c.a.ats} → <b>${c.b.ats}</b> · ${c.bullets_added} bullet(s) added, ${c.bullets_removed} removed · summary ${c.summary_changed ? "changed" : "unchanged"}</p>
      <div>${c.skills_added.map(s => `<span class="tag ok">+ ${esc(s)}</span>`).join("")}${c.skills_removed.map(s => `<span class="tag miss">− ${esc(s)}</span>`).join("")}</div><pre class="preview">${esc(c.diff || "(identical)")}</pre>`;
  });
  $("#lian").onclick = act(async () => {
    const r = await api("/linkedin/analyze", {method: "POST", body: {text: $("#litext").value}});
    $("#liout").innerHTML = `<div class="row" style="margin-top:10px"><div class="score ${scoreCls(r.score)}">${r.score}</div><b>Profile strength</b></div>
      ${r.findings.map(f => `<div class="${f.status === "ok" ? "mute" : "warn"}">${f.status === "ok" ? "✓" : "⚠"} <b>${esc(f.area)}:</b> ${esc(f.message)}</div>`).join("")}
      <h3>Headline options</h3>${r.headline_options.map(h => `<div>• ${esc(h)}</div>`).join("") || emptyNote("Add a target title and skills to your profile.")}
      <h3>About draft</h3><textarea>${esc(r.about_draft)}</textarea><p class="mute">${esc(r.note)}</p>`;
  });
};

// ================================================================ Interviews
let ivOpen = null;
views.interviews = async function () {
  const [sessions, stats, events, apps, jobsList] = await Promise.all([api("/interviews"), api("/interviews/analytics"), api("/interviews/events"), api("/applications"), jobOptions("General practice")]);
  const appOpts = [["", "Not linked to an application"], ...apps.map(a => [a.id, `${a.job?.title} @ ${a.job?.company}`])];
  $("#view").innerHTML = card("Mock interview", `<div class="row"><select id="ik">${opts([["mixed", "Mixed"], ["technical", "Technical"], ["behavioral", "Behavioural"]])}</select>
      <select id="ij" class="grow">${opts(jobsList)}</select><select id="ic">${opts([[3, "3 questions"], [6, "6 questions"], [10, "10 questions"]], 6)}</select><button id="istart">Start</button></div>`)
    + `<div id="isession"></div>`
    + card("Performance", stats.answers ? `<div class="grid"><div class="stat"><b>${stats.average}</b><span>average score</span></div><div class="stat"><b>${stats.answers}</b><span>answers graded</span></div>
        <div class="stat"><b>${stats.improvement == null ? "–" : (stats.improvement > 0 ? "+" : "") + stats.improvement}</b><span>change since first session</span></div><div class="stat"><b>${esc(stats.weakest_area || "–")}</b><span>weakest area</span></div></div>
        ${Object.entries(stats.by_category).map(([k, v]) => `<div class="barrow"><span>${esc(k)}</span>${meter(v, 100).replace('class="full"', 'class=""')}<span class="mute">${v}</span></div>`).join("")}
        ${stats.common_improvements.length ? `<div class="ai-note"><b>Recurring advice</b>${stats.common_improvements.map(x => `<div>• ${esc(x)}</div>`).join("")}</div>` : ""}`
      : emptyNote("Answer a few questions to see your trend."))
    + card("History", sessions.length ? sessions.slice(0, 10).map(s => `<div class="row listrow"><div class="grow"><b>${esc(s.title)}</b><div class="mute">${esc(new Date(s.created_at).toLocaleString())} · ${s.answered}/${s.total} answered${s.average != null ? ` · avg ${s.average}` : ""}</div></div>${pill(s.status === "completed" ? "completed" : "pending")}<button class="sec" data-sess="${s.id}">Open</button></div>`).join("") : emptyNote("No sessions yet."))
    + card("Schedule & reminders", `<div class="grid"><div><label>Application</label><select id="ea">${opts(appOpts)}</select></div><div><label>When (your local time)</label><input id="ew" type="datetime-local"></div>
        <div><label>Type</label><input id="ek" value="interview"></div><div><label>Location / link</label><input id="el"></div></div><label>Notes</label><input id="en"><div class="row" style="margin-top:8px"><button id="eadd">Add interview</button></div>
        ${events.length ? events.map(e => `<div class="row listrow"><div class="grow"><b>${esc(e.kind)}</b> ${e.job ? `· ${esc(e.job.title)} @ ${esc(e.job.company)}` : ""}<div class="mute">${esc(new Date(e.starts_at).toLocaleString())} · ${esc(e.location)}</div></div>
          ${e.in_hours <= 48 && !e.past ? pill("interview") : ""}<button class="sec" data-ics="${e.id}">Add to calendar</button><button class="bad" data-edel="${e.id}">Remove</button></div>`).join("") : emptyNote("Nothing scheduled. You'll be reminded 48 hours before.")}`);

  const show = s => { ivOpen = s.id; renderSession(s); };
  $("#istart").onclick = act(async () => {
    const jid = $("#ij").value;
    show(await api("/interviews", {method: "POST", body: {kind: $("#ik").value, job_id: jid ? +jid : null, count: +$("#ic").value}}));
  });
  $("#eadd").onclick = act(async () => {
    const when = $("#ew").value; if (!when) throw new Error("Pick a date and time");
    const aid = $("#ea").value;
    await api("/interviews/events", {method: "POST", body: {application_id: aid ? +aid : null, starts_at: new Date(when).toISOString(), kind: $("#ek").value || "interview", location: $("#el").value, notes: $("#en").value}});
    toast("Interview added"); views.interviews();
  });
  $("#view").onclick = act(async e => {
    const d = e.target.dataset;
    if (d.sess) show(await api(`/interviews/${d.sess}`));
    else if (d.ics) await download(`/interviews/events/${d.ics}.ics`, `interview-${d.ics}.ics`);
    else if (d.edel) { await api(`/interviews/events/${d.edel}`, {method: "DELETE"}); views.interviews(); }
  });
  if (ivOpen) { const s = sessions.find(x => x.id === ivOpen); if (s) renderSession(s); }
};

const fbHtml = f => `<div class="ai-note"><b>${f.score}/100 - ${esc(f.verdict)}</b>${f.strengths.map(x => `<div>✓ ${esc(x)}</div>`).join("")}${f.improvements.map(x => `<div>→ ${esc(x)}</div>`).join("")}</div>${f.warnings.map(w => `<div class="err">⚠ ${esc(w)}</div>`).join("")}`;

function renderSession(s) {
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  $("#isession").innerHTML = card(esc(s.title), s.turns.map((t, i) => `<div class="turn" data-turn="${i}"><b>${i + 1}. ${esc(t.question)}</b> <span class="tag">${esc(t.category)}</span>
    <textarea data-a="${i}" placeholder="Type or dictate your answer...">${esc(t.answer)}</textarea>
    <div class="buddy mute" data-buddy="${i}"></div>
    <div class="row"><button data-grade="${i}">Get feedback</button><button class="sec" data-star="${i}">STAR help</button>${Speech ? `<button class="sec" data-mic="${i}">🎙 Dictate</button>` : ""}</div>
    <div data-fb="${i}">${t.feedback ? fbHtml(t.feedback) : ""}</div><div data-starout="${i}"></div></div>`).join(""), 'id="sesscard"');
  const root = $("#sesscard"), timers = {}, started = {};
  const coach = i => {
    started[i] ||= Date.now(); clearTimeout(timers[i]);
    timers[i] = setTimeout(act(async () => {
      const r = await api("/interviews/buddy", {method: "POST", body: {question: s.turns[i].question, partial: $(`[data-a="${i}"]`).value, seconds: Math.min(3600, (Date.now() - started[i]) / 1000)}});
      $(`[data-buddy="${i}"]`).innerHTML = `Interview Buddy · ${r.words} words` + r.hints.map(h => `<div class="${h.level === "warn" ? "warn" : ""}">• ${esc(h.text)}</div>`).join("");
    }), 700);
  };
  root.oninput = e => { if (e.target.dataset.a !== undefined) coach(+e.target.dataset.a); };
  let rec = null;
  root.onclick = act(async e => {
    e.stopPropagation();
    const d = e.target.dataset;
    if (d.grade !== undefined) {
      const i = +d.grade, r = await api(`/interviews/${s.id}/answer`, {method: "POST", body: {index: i, answer: $(`[data-a="${i}"]`).value}});
      s.turns = r.session.turns; $(`[data-fb="${i}"]`).innerHTML = fbHtml(r.feedback);
    } else if (d.star !== undefined) {
      const i = +d.star, r = await api("/interviews/star-assist", {method: "POST", body: {question: s.turns[i].question, notes: $(`[data-a="${i}"]`).value}});
      $(`[data-starout="${i}"]`).innerHTML = `<div class="ai-note"><b>STAR outline</b>${r.star.map(p => `<div>${p.covered ? "✓" : "○"} <b>${esc(p.part)}:</b> ${esc(p.prompt)}</div>`).join("")}
        <div style="margin-top:6px"><b>Material from your profile</b>${r.your_material.map(m => `<div>• ${esc(m.bullet)} <span class="mute">(${esc(m.from)})</span></div>`).join("") || " none yet"}</div></div>`;
    } else if (d.mic !== undefined) {
      const i = +d.mic, box = $(`[data-a="${i}"]`);
      if (rec) { rec.stop(); rec = null; e.target.textContent = "🎙 Dictate"; return; }
      rec = new Speech(); rec.continuous = true; rec.lang = "en-US";
      rec.onresult = ev => { for (let k = ev.resultIndex; k < ev.results.length; k++) if (ev.results[k].isFinal) box.value = (box.value + " " + ev.results[k][0].transcript).trim(); coach(i); };
      rec.onerror = ev => toast("Dictation unavailable: " + ev.error);
      rec.start(); e.target.textContent = "⏹ Stop";
    }
  });
}

// ================================================================ Career
views.career = async function () {
  if (!await api("/profile")) {
    $("#view").innerHTML = card("Career agent", `<p class="mute">Create your candidate profile first - the agent, recommendations and roadmap are all built from it.</p><button id="mkprofile">Create profile</button>`);
    $("#mkprofile").onclick = () => setTab("profile");
    return;
  }
  const [brief, prefs, recs, road, runs, me_] = await Promise.all([
    api("/career/brief"), api("/application-preferences"), api("/jobs/recommendations?limit=5"), api("/career/roadmap"), api("/workflows"), api("/me")]);
  me = me_;
  const agentRuns = runs.filter(r => r.kind === "career_agent"), last = agentRuns[0];
  const running = last && ["queued", "running"].includes(last.status);
  $("#view").innerHTML = card("Career agent", `<p class="mute">Scans your sources, ranks jobs, optionally prepares applications, and drafts follow-ups. It never submits or sends anything.</p>
      <div class="row"><button id="agent" ${running ? "disabled" : ""}>${running ? "Running…" : "Run career agent"}</button><span class="mute">${me.usage.used.career_agent_runs}/${me.usage.limits.career_agent_runs} runs this month</span></div>
      ${last ? `<div class="row" style="margin-top:10px">Run #${last.id} ${pill(last.status)}<span class="steps">${last.steps.map(x => `${pill(x.status)} <span class="mute">${esc(nice(x.name))}</span>`).join(" ")}</span></div>
        ${last.error ? `<div class="err">${esc(last.error)}</div>` : ""}${last.steps.filter(x => x.detail).map(x => `<div class="mute">• ${esc(nice(x.name))}: ${esc(x.detail)}</div>`).join("")}
        ${(last.state.followup_drafts || []).map(d => `<details><summary>Follow-up draft (application #${d.application_id})</summary><pre class="preview">${esc(d.text)}</pre></details>`).join("")}` : ""}
      <details style="margin-top:10px"><summary>Application preferences</summary><div class="grid">
        <div><label>Minimum match score</label><input id="pmin" type="number" min="0" max="100" value="${prefs.min_score}"></div>
        <div><label>Daily application limit</label><input id="pday" type="number" min="0" max="100" value="${prefs.daily_limit}"></div>
        <div><label>Max prepared per run</label><input id="prun" type="number" min="1" max="20" value="${prefs.max_per_run}"></div></div>
        <label class="row"><input type="checkbox" id="pauto" ${prefs.auto_prepare ? "checked" : ""}> Let the agent prepare applications (you still approve each one)</label>
        <div class="row"><button class="sec" id="psave">Save preferences</button></div></details>`)
    + card("Next best actions", brief.actions.length ? brief.actions.map(a => `<div class="row listrow"><span class="pill ${a.priority <= 1 ? "action" : a.priority <= 2 ? "interview" : "applied"}">${esc(a.type)}</span><span class="grow">${esc(a.text)}</span><button class="sec" data-go="${a.tab}">Open</button></div>`).join("") : emptyNote("You're up to date."))
    + card("Recommended jobs", recs.recommendations.length ? recs.recommendations.map(r => `<div class="listrow"><div class="row"><div class="score ${scoreCls(r.score)}">${Math.round(r.score)}</div><div class="grow"><b>${esc(r.job.title)}</b><div class="mute">${esc(r.job.company)}</div></div><button data-rprep="${r.job.id}">Prepare</button></div>
        ${r.reasons.slice(0, 3).map(x => `<div class="mute">✓ ${esc(x)}</div>`).join("")}${r.concerns.slice(0, 2).map(x => `<div class="warn">⚠ ${esc(x)}</div>`).join("")}</div>`).join("") : emptyNote("Search for jobs (or run the agent) to get recommendations."))
    + card("Career roadmap", `${road.readiness != null ? `<div class="barrow"><span>Readiness for target roles</span>${meter(road.readiness, 100).replace('class="full"', 'class=""')}<span class="mute">${road.readiness}%</span></div>` : ""}
      ${road.phases.map(ph => `<h3>${esc(ph.name)} <span class="mute">(${esc(ph.timeframe)})</span></h3>${ph.items.map(i => `<div class="listrow"><b>${esc(i.skill)}</b><div class="mute">${esc(i.why)}</div><div class="mute">${esc(i.project)}</div>${i.resources.map(x => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.label)} ↗</a>`).join(" · ")}</div>`).join("")}`).join("") || emptyNote(esc(road.note || "No skill gaps found in your target postings."))}
      ${road.experience_gap ? `<div class="warn">${esc(road.experience_gap)}</div>` : ""}`)
    + `<div class="grid wide">${card("Salary insights", `<div class="row"><input id="st" class="grow" placeholder="Job title (blank = your target)"><input id="sl" placeholder="Location"><button id="sgo">Estimate</button></div><div id="sout"></div>`)}
      ${card("Company research", `<div class="row"><input id="cn" class="grow" placeholder="Company name"><button id="cgo">Research</button></div><div id="cout"></div>`)}</div>`;

  $("#agent").onclick = act(async () => { await api("/career/agent/run", {method: "POST"}); toast("Career agent started"); views.career(); });
  $("#psave").onclick = act(async () => {
    await api("/application-preferences", {method: "PUT", body: {min_score: +$("#pmin").value, daily_limit: +$("#pday").value, max_per_run: +$("#prun").value, auto_prepare: $("#pauto").checked}});
    toast("Preferences saved");
  });
  $("#view").onclick = act(async e => {
    const d = e.target.dataset;
    if (d.go) setTab(d.go);
    else if (d.rprep) { await api(`/jobs/${d.rprep}/prepare`, {method: "POST"}); toast("Prepared - review it under Applications"); setTab("applications"); }
  });
  $("#sgo").onclick = act(async () => {
    const r = await api(`/career/salary?title=${encodeURIComponent($("#st").value)}&location=${encodeURIComponent($("#sl").value)}`), $$ = v => "$" + v.toLocaleString();
    $("#sout").innerHTML = `<p><b>${esc(r.title)}</b> · ${r.sample_size} posting(s) with pay · confidence ${esc(r.confidence)}</p>
      ${r.median ? `<div class="grid"><div class="stat"><b>${$$(r.low)}</b><span>25th percentile</span></div><div class="stat"><b>${$$(r.median)}</b><span>median</span></div><div class="stat"><b>${$$(r.high)}</b><span>75th percentile</span></div></div>` : ""}
      ${r.advice.map(a => `<div class="mute">• ${esc(a)}</div>`).join("")}<p class="mute">${esc(r.basis)}</p>`;
  });
  $("#cgo").onclick = act(async () => {
    const r = await api(`/career/company?name=${encodeURIComponent($("#cn").value)}`);
    $("#cout").innerHTML = `<p><b>${esc(r.company)}</b> · ${r.open_roles} saved role(s)${r.pay_midpoint_median ? ` · median pay $${r.pay_midpoint_median.toLocaleString()}` : ""}${r.average_posting_trust != null ? ` · posting trust ${r.average_posting_trust}` : ""}</p>
      ${r.note ? emptyNote(esc(r.note)) : `<div>${r.top_skills.map(x => `<span class="tag">${esc(x.skill)}</span>`).join("")}</div>`}
      ${r.links.map(x => `<div><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.label)} ↗</a></div>`).join("")}<p class="mute">${esc(r.basis)}</p>`;
  });
  if (running) setTimeout(() => { if (tab === "career") views.career().catch(e => toast(e.message)); }, 1500);
};

// ================================================================ Billing
views.billing = async function () {
  const b = await api("/billing"), u = b.usage, order = ["free", "starter", "professional", "premium"];
  const label = k => nice(k).replace(/^./, c => c.toUpperCase());
  $("#view").innerHTML = card("Subscription", `<p><b>${label(b.plan)}</b> plan ${b.status !== "none" ? pill(b.status === "active" ? "completed" : "paused") + " " + esc(nice(b.status)) : ""}
      ${b.current_period_end ? `<span class="mute">· ${b.cancel_at_period_end ? "ends" : "renews"} ${esc(b.current_period_end)}</span>` : ""}</p>
      ${b.configured ? `<button class="sec" id="portal">Manage billing</button>` : `<div class="ai-note">Payments aren't configured on this server yet, so upgrades are disabled. An administrator needs to set the Stripe keys (see README).</div>`}`)
    + card("Usage this month", Object.keys(u.limits).map(k => `<div class="barrow"><span>${esc(FEATURE_LABELS[k] || label(k))}</span>${meter(u.used[k] || 0, u.limits[k])}<span class="mute">${u.used[k] || 0}/${u.limits[k]}</span></div>`).join(""))
    + `<div class="grid plans">${order.map(p => card(label(p), `${Object.entries(b.plans[p]).map(([k, v]) => `<div class="mute"><b>${v.toLocaleString()}</b> ${esc(FEATURE_LABELS[k] || nice(k))}</div>`).join("")}
      <div style="margin-top:10px">${p === b.plan ? `<span class="tag ok">✓ Current plan</span>` : p === "free" ? "" : `<button data-plan="${p}" ${b.configured && b.purchasable.includes(p) ? "" : "disabled"}>Choose ${label(p)}</button>`}</div>`)).join("")}</div>`
    + card("Billing history", b.invoices.length ? b.invoices.map(i => `<div class="row listrow"><span class="grow">${esc(i.date)} · ${esc(i.number)}</span><b>${esc(i.currency)} ${i.amount.toFixed(2)}</b>${pill(i.status === "paid" ? "completed" : "failed")}${i.url ? `<a href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">Invoice ↗</a>` : ""}</div>`).join("") : emptyNote("No invoices yet. Card details are handled by Stripe and never stored here."));
  if ($("#portal")) $("#portal").onclick = act(async () => { location.href = (await api("/billing/portal", {method: "POST"})).url; });
  $("#view").onclick = act(async e => { if (e.target.dataset.plan) location.href = (await api("/billing/checkout", {method: "POST", body: {plan: e.target.dataset.plan}})).url; });
};

// ================================================================ Dashboard additions
async function dashboardExtras() {
  const [d, brief] = await Promise.all([api("/dashboard"), api("/career/brief").catch(() => null)]);
  if (tab !== "dashboard" || $("#extras")) return;
  const perf = Object.entries(d.resumes.performance_by_template);
  const stat = (n, l) => `<div class="card stat"><b>${n ?? "–"}</b><span>${l}</span></div>`;
  $("#view").insertAdjacentHTML("beforeend", `<div id="extras">
    <div class="grid">${stat(d.discovery.strong_matches, "strong matches")}${stat(d.discovery.average_match, "average match")}${stat(d.practice.average, "interview practice score")}${stat(d.resumes.best_ats, "best ATS score")}</div>
    <div class="grid wide">
    ${card("Next actions", brief?.actions.length ? brief.actions.slice(0, 4).map(a => `<div>• ${esc(a.text)}</div>`).join("") : emptyNote("Create your profile and search for jobs to get started."))}
    ${card("Upcoming interviews", d.upcoming_interviews.length ? d.upcoming_interviews.map(e => `<div>• ${esc(new Date(e.starts_at).toLocaleString())} - ${esc(e.kind)} ${e.job ? esc("@ " + e.job.company) : ""}</div>`).join("") : emptyNote("None scheduled."))}
    ${card("Agent status", d.agent_runs.length ? d.agent_runs.map(r => `<div>${pill(r.status)} ${r.kind === "career_agent" ? "Career agent" : "Job pipeline"} #${r.id}<div class="mute">${esc(r.summary)}</div></div>`).join("") : emptyNote("No runs yet."))}
    ${card("Resume performance", perf.length ? perf.map(([t, v]) => `<div>${esc(t)}: ${v.submitted} submitted · ${v.responses} responses · ${v.interviews} interviews</div>`).join("") : emptyNote("Appears after you submit applications."))}
    ${card("Recent automation", d.recent_activity.map(a => `<div class="mute">${esc(actionInfo(a.action)[1])} ${esc(actionInfo(a.action)[0])} · ${esc(actorLabel(a.actor))}</div>`).join(""))}
    </div></div>`);
}

// Stripe sends the browser back with ?billing=success|cancelled
const billingReturn = new URLSearchParams(location.search).get("billing");
if (billingReturn) {
  toast(billingReturn === "success" ? "Payment received - your plan updates as soon as Stripe confirms it." : "Checkout cancelled.");
  history.replaceState(null, "", location.pathname);
  tab = "billing";
}
