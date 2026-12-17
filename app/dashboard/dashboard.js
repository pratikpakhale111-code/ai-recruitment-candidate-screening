"use strict";

const $ = id => document.getElementById(id);
const escapeText = value => String(value ?? "").replace(/[&<>"']/g, char =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
const paths = {
  case:"M3 7h18v14H3z M8 7V4h8v3 M3 12q9 5 18 0 M12 13v3",
  plus:"M12 5v14 M5 12h14",
  upload:"M12 16V3 M6 9l6-6 6 6 M3 15v5h18v-5",
  play:"M6 3l14 9-14 9z",
  pin:"M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0 M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  search:"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0 M15 15l6 6",
  users:"M14 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M2 21v-2q0-5 8-5t8 5v2 M17 4q6 4 0 8 M20 15q3 1 2 6",
  check:"M5 12l5 5L20 6",
  clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M12 7v6l4 2",
  cross:"M6 6l12 12 M6 18L18 6",
  file:"M5 3h10l4 4v14H5z M14 3v6h5 M9 13h6 M9 17h4"
};
const icon = key => `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[key]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach(el => el.innerHTML = icon(el.dataset.icon));
const labels = {pending:"Pending", advance:"Advanced", hold:"On hold", reject:"Rejected"};
const tag = status => `<span class="tag ${escapeText(status)}">${escapeText(labels[status] || status)}</span>`;
const tabs = ["Overview", "Evidence", "Resume", "History"];
let jobs = [], job, applicants = [], run, currentRubric, selected, tab = "Overview", loadId = 0;
const screening = new Set();
const dateText = date => new Date(/Z$|[+-]\d\d:\d\d$/.test(date) ? date : date+"Z").toLocaleString();

async function api(path, options = {}) {
  const response = await fetch("/api/v1"+path, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status===401 && !path.startsWith("/auth/")) location.reload();
    const detail = body?.detail;
    throw new Error(Array.isArray(detail) ? detail.map(e => e.msg).join(". ") : detail || "Request failed ("+response.status+")");
  }
  return body;
}
const post = (path, data) => api(path, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
async function allPages(path) {
  const rows = [];
  while (true) {
    const page = await api(path+"?limit=100&offset="+rows.length);
    rows.push(...page);
    if (page.length < 100) return rows;
  }
}
function report(error) {
  $("message").textContent = error.message+" ";
  const retry = document.createElement("button");
  retry.textContent = "Refresh";
  retry.onclick = () => location.reload();
  $("message").append(retry);
}
async function init() {
  jobs = await allPages("/jobs");
  chooseJob(Number(new URLSearchParams(location.search).get("job")));
}
function jobOptions() {
  $("jobs").innerHTML = ["Open", "Archived"].map(group => {
    const items = jobs.filter(j => (j.status==="archived") === (group==="Archived"));
    if (!items.length) return "";
    return `<optgroup label="${group} jobs">${items.map(j =>
      `<option value="${j.id}">${escapeText(j.title)} · #${j.id}</option>`).join("")}</optgroup>`;
  }).join("");
  if (job) $("jobs").value = job.id;
}
function chooseJob(id) {
  $("feedback").textContent = "";
  job = jobs.find(item => item.id === id) || jobs.find(item => item.status!=="archived") || jobs[0];
  jobOptions();
  if (!job) {
    ++loadId;
    applicants = [];
    run = selected = null;
    $("workspace").hidden = true;
    $("list").replaceChildren();
    $("detail").replaceChildren();
    $("jobs").disabled = true;
    $("message").textContent = "No jobs yet. Create a new job or browse all saved candidates.";
    history.replaceState(null, "", location.pathname);
    return;
  }
  $("jobs").disabled = false;
  history.replaceState(null, "", "?job="+job.id);
  $("query").value = $("filter").value = "";
  selected = null;
  tab = "Overview";
  refresh().catch(report);
}
$("jobs").onchange = e => chooseJob(Number(e.target.value));

async function refresh() {
  const request = ++loadId;
  $("workspace").hidden = true;
  $("message").textContent = "Loading candidates…";
  const data = await api("/jobs/"+job.id+"/review");
  if (request !== loadId) return;
  job.status = data.job_status || job.status;
  jobOptions();
  run = data.run;
  if (run) run.requirementsChanged = data.requirements_changed;
  currentRubric = data.current_rubric_version;
  const results = new Map((run?.results || []).map(r => [r.application_id, r]));
  applicants = data.applications.map(a => ({...a, result:results.get(a.id)}));
  applicants.sort((a,b) => (a.result?.rank ?? Infinity) - (b.result?.rank ?? Infinity) || a.id - b.id);
  $("title").textContent = job.title;
  $("meta").innerHTML = [
    job.status==="archived" && '<span class="tag hold">Archived</span>',
    job.location && `<span>${icon("pin")}${escapeText(job.location)}</span>`,
    job.min_experience_years != null && `<span>${icon("case")}${job.min_experience_years===0 ? "No experience minimum" : job.min_experience_years+"+ years"}</span>`,
    `<button class="link" id="requirements">${icon("file")}Job details</button>`
  ].filter(Boolean).join("");
  $("requirements").onclick = showJob;
  $("message").textContent = "";
  $("workspace").hidden = false;
  render();
}
function render() {
  const busy = screening.has(job.id);
  const archived = job.status==="archived";
  $("restore").hidden = !archived;
  $("screen").hidden = $("add").hidden = archived;
  $("screen").disabled = busy || archived || !applicants.length;
  $("add").disabled = busy || archived;
  $("manageJob").disabled = busy;
  const scored = applicants.filter(a=>a.result).length;
  $("compare").disabled = scored < 2;
  $("compare").title = scored < 2 ? "Screen at least two candidates to compare them" : "";
  $("report").disabled = !scored;
  $("screen").innerHTML = busy ? "Screening…" : icon("play")+"Run screening";
  const metrics = [["users","Candidates",null],["check","Advanced","advance"],["clock","On hold","hold"],["cross","Rejected","reject"]];
  $("metrics").innerHTML = metrics.map(([symbol,title,status]) => `
    <div class="metric"><span class="badge">${icon(symbol)}</span><div>
      <small>${title}</small><b>${applicants.filter(a=>!status || a.decision===status).length}</b>
    </div></div>`).join("");
  const mode = {llm:"AI assisted", mixed_fallback:"Partial fallback", keyword_baseline:"Keyword baseline"};
  $("analysis").innerHTML = run ? `Screening #${run.id} · ${escapeText(mode[run.analysis_mode] || run.analysis_mode)} · ${dateText(run.completed_at || run.created_at)}
    ${run.analysis_notice ? '<span class="warn">'+escapeText(run.analysis_notice)+'</span>' : ""}` : "";
  if (run && currentRubric && run.rubric_version !== currentRubric) {
    $("analysis").innerHTML += `<span class="warn">These are saved results. Run screening to apply rubric ${escapeText(currentRubric)}.</span>`;
  }
  if (run?.requirementsChanged) {
    $("analysis").innerHTML += '<span class="warn">Requirements changed. Run screening to update these saved results.</span>';
  }
  renderList();
}
function avatar(person) {
  const initials = person.name.trim().split(/\s+/).slice(0,2).map(w=>w[0]).join("").toUpperCase();
  return `<span class="avatar tone${person.candidate_id % 3}">${escapeText(initials)}</span>`;
}
function renderList() {
  const query = $("query").value.trim().toLowerCase();
  const visible = applicants.filter(a => (!$("filter").value || a.decision === $("filter").value)
    && (a.name+" "+(a.email || "")).toLowerCase().includes(query));
  const person = visible.find(a => a.id === selected) || visible[0];
  if (person?.id !== selected) tab = "Overview";
  selected = person?.id;
  $("list").innerHTML = visible.map(a => `
    <button class="person" data-id="${a.id}" aria-pressed="${a.id===selected}">
      ${avatar(a)}<span class="name"><b>${escapeText(a.name)}</b>${tag(a.decision)}</span>
      <span class="points">${a.result?.suitability_score ?? "—"}<small>${a.result?.rank ? "Rank "+a.result.rank : a.result ? "Unranked" : "New"}</small></span>
    </button>`).join("") || '<p class="empty">'+(applicants.length ? "No matching candidates" : "No candidates yet")+'</p>';
  renderDetail(person);
}
$("list").onclick = e => {
  const button = e.target.closest("[data-id]");
  if (!button) return;
  selected = Number(button.dataset.id);
  tab = "Overview";
  renderList();
};
$("query").oninput = renderList;
$("filter").onchange = renderList;
function chips(items, style="") {
  return '<div class="chips">'+items.map(item => `<span class="chip ${style}">${escapeText(item)}</span>`).join("")+'</div>';
}
function overview(r) {
  const advice = r.recommendation;
  const actions = {advance:"Advance to interview", hold:"Hold for clarification", reject:"Consider rejection",
    request_evidence:"Request supporting evidence"};
  const sources = {llm:"AI-assisted", keyword_baseline:"Keyword baseline", candidate_profile:"Saved profile",
    saved_requirements:"Saved requirements",
    llm_grounded:"AI-selected", deterministic:"Rule-based", no_matching_passage:"No matched passages"};
  const categories = {required_skills:"Required skills", preferred_skills:"Preferred skills",
    experience:job.min_experience_years===0 ? "Experience (no minimum)" : "Experience"};
  const breakdown = Object.entries(categories).map(([key,label]) => {
    const score = r.category_scores[key];
    return `<div class="scale"><span>${label}</span><div class="track"><i style="width:${score ?? 0}%"></i></div><b>${score == null ? "Unscored" : score+"%"}</b></div>`;
  }).join("");
  const levels = {demonstrated:"Work example", practical:"Reported use", listed:"Listed"};
  const groups = [["required_skill","Required skills"], ["preferred_skill","Preferred skills"]];
  const skills = groups.map(([category,label]) => {
    const matches = r.matches.filter(m=>m.category===category && m.status==="matched");
    const gaps = r.gaps.filter(g=>g.category===category);
    if (!matches.length && !gaps.length) return "";
    const matched = matches.map(m=>{
      const name = m.matched_skill && m.criterion!==m.matched_skill ?
        m.matched_skill+" (for "+m.criterion+")" : m.criterion;
      return m.evidence_level ? name+" · "+levels[m.evidence_level]+" · "+m.credit+"%" : name;
    });
    const missing = gaps.map(g=>g.criterion+(g.status==="unknown" ? " · unknown" : " · no evidence"));
    return `<h3>${label} <small>· ${matches.length} of ${matches.length+gaps.length} matched</small></h3>
      <div class="chips">${matched.map(text=>`<span class="chip">${escapeText(text)}</span>`).join("")}
      ${missing.map(text=>`<span class="chip hold">${escapeText(text)}</span>`).join("")}</div>`;
  }).join("");
  const internships = r.evidence.filter(e=>e.category==="internship").map(e=>
    (e.date_range ? e.date_range+" · "+e.months+" calendar months" : e.months+"-month internship")+
    (e.needs_review ? " · confirm duration" : ""));
  const education = r.evidence.filter(e=>e.category==="education").map(e=>
    e.experience_route_met ? "Experience alternative met" :
    e.alternative_years != null ? "Verify "+e.alternative_years+" years or the stated degree" :
    (e.degrees.join(", ") || "No exact degree match")+" · review eligibility");
  const gaps = [...r.gaps,...r.matches.filter(m=>m.status==="below")]
    .filter(g=>g.category==="experience" && g.required_years>0)
    .map(g=>g.status==="unknown" ? "Verify "+g.required_years+"-year minimum" : g.candidate_years+" of "+g.required_years+" years");
  return `<div class="row questionRow"><h3>Screening summary</h3><button id="questions" class="link">Interview questions</button></div><p>${escapeText(r.explanation)}</p>
    ${r.profile_source ? `<p class="sub">Job analysis · ${sources[run.job_source] || "Unknown"} &nbsp; Profile · ${sources[r.profile_source] || "Unknown"} &nbsp; Summary evidence · ${sources[r.explanation_source] || "Unknown"}</p>` : ""}
    ${r.provisional_score != null ? `<p class="warn">Provisional skills score · ${r.provisional_score}/100. Overall score and rank are pending experience verification.</p>` : ""}
    ${advice ? `<section class="guidance">
      <small>Recommendation</small>
      <h3>${actions[advice.action]}</h3>
      <p><strong>Reasoning</strong> · ${escapeText(advice.reason)}</p>
      <p><strong>Suggested follow-up</strong> · ${escapeText(advice.follow_up)}</p>
    </section>` : '<section class="guidance"><h3>Recommendation unavailable</h3><p>Refresh the dashboard to load the latest review.</p></section>'}
    <h3>Score breakdown ${run.rubric_version ? "<small> · Rubric "+escapeText(run.rubric_version)+"</small>" : ""}</h3>${breakdown}
    ${skills}
    ${education.length ? "<h3>Education · review only</h3>"+chips(education,"hold") : ""}
    ${internships.length ? "<h3>Internship evidence</h3>"+chips(internships,"hold") : ""}
    ${gaps.length ? "<h3>Experience to verify</h3>"+chips(gaps,"hold") : ""}`;
}
function evidence(r) {
  return r.evidence.map(item => {
    const passages = item.citations?.length ? item.citations.map(c=>c.quote) : (item.snippets || []);
    const quotes = [...new Set(passages.map(text=>text.trim()).filter(Boolean))];
    const heading = item.category==="internship" ? "Internship · "+item.months+" months" :
      item.criterion==="experience_years" ? "Experience" : escapeText(item.criterion);
    const context = item.requirement ? `<p>${escapeText(item.requirement)}</p>` :
      item.matched_skill && item.matched_skill!==item.criterion ? `<p>Matched through ${escapeText(item.matched_skill)}</p>` : "";
    const source = item.source==="resume" ? "Resume" : "Candidate profile";
    if (!quotes.length) return `<h3>${heading}</h3>${context}<p>No supporting text available.</p>`;
    return `<h3>${heading} <small>· ${source}</small></h3>${context}`+
      quotes.map(text=>`<blockquote>${escapeText(text)}</blockquote>`).join("");
  }).join("") || "No evidence available.";
}
async function showResume(applicationId, panel) {
  const path = "/applications/"+applicationId+"/resume";
  try {
    const resume = await api(path);
    if (!panel.isConnected) return;
    if (!resume.text && !resume.has_pdf) {
      panel.textContent = "No resume was uploaded for this candidate.";
      return;
    }
    panel.innerHTML = `<h3>${escapeText(resume.filename || "Resume")}</h3>
      ${resume.has_pdf ? `<a class="link" href="/api/v1${path}/pdf" target="_blank" rel="noopener noreferrer">${icon("file")}Open original PDF ↗</a>`
        : "<small>Only the extracted text is available for this upload.</small>"}
      <div class="resumeText"></div>`;
    panel.querySelector(".resumeText").textContent = resume.text || "";
  } catch (error) {
    panel.textContent = "Unable to load the resume. "+error.message;
  }
}

function renderDetail(a) {
  if (!a) {
    $("detail").innerHTML = '<p class="empty">'+(applicants.length ? "Change your search or decision filter." :
      job.status==="archived" ? "Restore this job to add candidates." : "Add a candidate to begin reviewing this job.")+'</p>';
    return;
  }
  const r = a.result, score = r?.suitability_score;
  let content;
  if (tab==="Resume") {
    content = '<div id="resumePanel" aria-live="polite">Loading resume…</div>';
  } else if (tab==="History") {
    content = a.history.map(d => `<div class="entry">${tag(d.decision)}
      <small>${escapeText(d.recruiter_name || "Recruiter")} · ${dateText(d.created_at)}</small><p>${escapeText(d.note)}</p></div>`).join("") || "No decisions recorded yet.";
  } else if (!r) content = job.status==="archived" ? "No saved results. Restore the job to run screening." : "Run screening to see this candidate’s results.";
  else content = tab==="Overview" ? overview(r) : evidence(r);
  $("detail").innerHTML = `
    <div class="row summary">
      <div class="identity">${avatar(a)}<div><h2>${escapeText(a.name)}</h2>
      <div class="sub">${escapeText(a.email || "Candidate #"+a.candidate_id)}</div>
      <button id="manageCandidate" class="link" ${screening.has(job.id) ? "disabled" : ""}>Manage candidate</button></div></div>
      <div class="ring" style="--value:${score ?? 0}%"><div>${score ?? "—"}<small>/ 100</small></div></div>
    </div>
    <div class="tabs">${tabs.map(t=>`<button data-tab="${t}" class="${t===tab ? "active" : ""}">${t}${t==="History" ? " ("+a.history.length+")" : ""}</button>`).join("")}</div>
    <footer><b>${tag(a.decision)}</b>
      ${job.status==="archived" ? "<small>Restore the job to record decisions.</small>" : `
      <button data-action="reject" class="rejectBtn">${icon("cross")}Reject</button>
      <button data-action="hold">${icon("clock")}Hold</button>
      <button data-action="advance" class="primary">${icon("check")}Advance</button>`}
    </footer>
    <div class="content">${content}</div>`;
  if (tab==="Resume") showResume(a.id, $("resumePanel"));
  $("manageCandidate").onclick = () => manageCandidate(a);
  if ($("questions")) $("questions").onclick = ()=>showQuestions(a);
  $("detail").querySelectorAll("[data-tab]").forEach(btn=>btn.onclick=()=>{tab=btn.dataset.tab;renderDetail(a)});
  $("detail").querySelectorAll("[data-action]").forEach(btn=>btn.onclick=()=>decision(a,btn.dataset.action));
}

const modal = $("modal");
function openForm(title, fields, action, save) {
  $("submit").classList.remove("destructive");
  $("dialogTitle").textContent = title;
  $("fields").innerHTML = fields;
  $("error").textContent = "";
  $("submit").hidden = !action;
  $("submit").style.display = action ? "" : "none";
  $("submit").textContent = action || "";
  $("cancel").textContent = action ? "Cancel" : "Close";
  $("form").onsubmit = async event => {
    event.preventDefault();
    if (!action || $("submit").disabled) return;
    const data = new FormData(event.target);
    $("error").textContent = "";
    $("submit").disabled = $("cancel").disabled = $("close").disabled = true;
    $("submit").textContent = "Working…";
    try {
      await save(data);
    } catch (err) {
      $("error").textContent = err.message;
    } finally {
      $("submit").disabled = $("cancel").disabled = $("close").disabled = false;
      if ($("submit").textContent === "Working…") $("submit").textContent = action;
    }
  };
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}
modal.oncancel = event => { if ($("submit").disabled) event.preventDefault() };
$("close").onclick = $("cancel").onclick = () => modal.close();

function degreeRequirements(source) {
  if (!source.education_requirements?.length) return "";
  return "<h3>Education · review only</h3>"+source.education_requirements.map(item=>
    `<p><strong>${item.alternative_years != null ? "Alternative qualification" : escapeText(item.category)}</strong> · ${escapeText(item.quote)}</p>`).join("");
}
function requirementFields(draft) {
  return `
    <label>Minimum years of experience<input name="years" type="number" step="any" min="0" max="80" value="${draft.min_experience_years ?? ""}"></label>
    <p class="description">Enter one criterion per line. Join alternatives with “or” to count them once, for example Excel or Google Sheets.</p>
    <label>Required skills<textarea name="required" rows="6">${escapeText(draft.required_skills.join("\n"))}</textarea></label>
    <label>Preferred skills<textarea name="preferred" rows="6">${escapeText(draft.preferred_skills.join("\n"))}</textarea></label>
    ${degreeRequirements(draft)}
    <details class="description"><summary>Check source wording</summary>
      ${draft.skill_evidence.map(item=>`<h3>${escapeText(item.skill)}</h3>${item.evidence.map(line=>
        `<blockquote>${escapeText(line)}</blockquote>`).join("")}`).join("") || "No supporting text found."}
    </details>`;
}
function reviewedCriteria(form) {
  const skills = key => form.get(key).split(/[,\n]/).map(s=>s.trim()).filter(Boolean);
  return {required_skills:skills("required"),preferred_skills:skills("preferred"),
    min_experience_years:form.get("years")==="" ? null : Number(form.get("years"))};
}
const parseDescription = description => api("/jobs/parse-description",{
  method:"POST", headers:{"Content-Type":"text/plain"}, body:description
});
function showJob() {
  openForm(job.title, `
    <h3>Required skills</h3>${chips(job.required_skills) || ""}
    <h3>Preferred skills</h3>${chips(job.preferred_skills)}
    ${degreeRequirements(job)}
    ${job.status!=="archived" ? '<div class="management"><button type="button" id="reparse">Re-extract requirements</button></div>' : ""}
    <h3>Description</h3><p class="description">${escapeText(job.description)}</p>`);
  if (!$("reparse")) return;
  $("reparse").onclick = async event => {
    const button = event.currentTarget;
    button.disabled = true;
    button.textContent = "Extracting…";
    try {
      const draft = await parseDescription(job.description);
      if (!modal.open || !button.isConnected) return;
      openForm("Review requirements", `
        <p>${escapeText(job.title)} · #${job.id}</p>
        <p class="warn">Saving replaces the current criteria for future runs. Existing applications and past results stay intact.</p>
        <p class="sub">${draft.analyzer==="llm" ? "AI-assisted extraction" : "Keyword baseline"}</p>
        <details><summary>View current requirements</summary>
          <h3>Required</h3>${chips(job.required_skills)}
          <h3>Preferred</h3>${chips(job.preferred_skills)}
        </details>
        ${requirementFields(draft)}`, "Save requirements", async form=>{
        const updated = await api("/jobs/"+job.id+"/requirements", {
          method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify(reviewedCriteria(form))
        });
        Object.assign(job,updated);
        modal.close();
        $("feedback").textContent = "Requirements saved. Run screening to apply them.";
        refresh().catch(report);
      });
    } catch (error) {
      if (button.isConnected) {
        $("error").textContent = error.message;
        button.disabled = false;
        button.textContent = "Re-extract requirements";
      }
    }
  };
}
$("newJob").onclick = () => {
  openForm("New job", '<label>Job description<textarea name="description" required minlength="20" maxlength="30000" rows="9" placeholder="Paste the full job posting"></textarea></label>',
    "Extract requirements", async data => {
      const description = data.get("description").trim();
      const draft = await parseDescription(description);
      openForm("Review job", `
        ${draft.analyzer==="keyword_baseline" ? '<span class="warn">Draft extracted using the keyword baseline.</span>' : ""}
        <label>Job title<input name="title" maxlength="200" required value="${escapeText(draft.title)}"></label>
        <label>Location<input name="location" maxlength="200" value="${escapeText(draft.location)}"></label>
        ${requirementFields(draft)}
        <label>Description<textarea required name="description" maxlength="30000">${escapeText(description)}</textarea></label>`,
        "Save job", async form => {
          const saved = await post("/jobs",{
            title:form.get("title").trim(), description:form.get("description").trim(),
            location:form.get("location").trim() || null,
            ...reviewedCriteria(form)
          });
          jobs.unshift(saved);
          modal.close();
          chooseJob(saved.id);
        });
    });
};
function updateBatchCount() {
  const count = document.querySelectorAll("#savedList input:checked, .uploadRow").length;
  $("submit").textContent = count ? "Add to job (" + count + ")" : "Add to job";
  const visible = [...document.querySelectorAll("#savedList label")].filter(label => !label.hidden);
  const checked = visible.filter(label => label.querySelector("input").checked).length;
  $("selectAll").disabled = !visible.length;
  $("selectAll").checked = visible.length > 0 && checked === visible.length;
  $("selectAll").indeterminate = checked > 0 && checked < visible.length;
}

function queueFiles() {
  for (const file of $("pdfs").files) {
    const name = file.name.replace(/\.pdf$/i, "").replace(/[_-]+/g, " ").trim();
    const row = document.createElement("div");
    row.className = "uploadRow";
    row.innerHTML = `
      <div class="row"><b>${escapeText(file.name)}</b>
        <button type="button" class="link">Remove</button>
      </div>
      <div class="fileFields">
        <label>Full name<input name="full_name" maxlength="200" required pattern=".*\\S.*" value="${escapeText(name)}"></label>
        <label>Email (optional)<input type="email" name="email" maxlength="320"></label>
      </div>
      <small role="alert"></small>`;
    row.querySelector("button").onclick = () => {
      row.remove();
      updateBatchCount();
    };
    const uploadId = crypto.randomUUID();
    row.save = async () => {
      if (!/\.pdf$/i.test(file.name)) throw new Error("Select a PDF resume.");
      if (file.size > 10 * 1024 * 1024) throw new Error("The PDF exceeds 10 MB.");
      const data = new FormData();
      data.set("upload_id", uploadId);
      data.set("resume", file);
      data.set("full_name", row.querySelector("[name=full_name]").value.trim());
      const email = row.querySelector("[name=email]").value.trim();
      if (email) data.set("email", email);
      const saved = await api("/jobs/"+job.id+"/applications/upload", {method:"POST", body:data});
      return saved.application_id;
    };
    $("files").append(row);
  }
  $("pdfs").value = "";
  updateBatchCount();
}

async function addSelected() {
  const rows = [...document.querySelectorAll("#savedList input:checked")]
    .map(box => box.closest("label")).concat([...$("files").children]);
  if (!rows.length) throw new Error("Choose saved candidates or select PDF resumes first.");
  $("batch").disabled = true;
  const added = [];
  for (const [index, row] of rows.entries()) {
    $("submit").textContent = "Adding " + (index + 1) + " of " + rows.length;
    try {
      const id = await row.save();
      added.push(id);
      row.remove();
    } catch (error) {
      row.querySelector("[role=alert]").textContent = error.message;
    }
  }
  $("batch").disabled = false;
  if (added.length) {
    $("filter").value = $("query").value = "";
    selected = added[0];
    tab = "Overview";
    refresh().catch(report);
  }
  if (added.length === rows.length) {
    modal.close();
    return;
  }
  $("savedSearch").value = "";
  filterSaved();
  $("error").textContent = added.length+" added. Review the remaining entries and try again.";
  $("cancel").textContent = "Close";
}

function filterSaved() {
  const query = $("savedSearch").value.trim().toLowerCase();
  for (const label of $("savedList").children) {
    label.hidden = !label.textContent.toLowerCase().includes(query);
  }
  $("noSaved").hidden = !!$("savedList").querySelector("label:not([hidden])");
  $("noSaved").textContent = query ? "No matching candidates." : "No more saved candidates to add.";
  updateBatchCount();
}

async function addCandidates() {
  openForm("Add candidates", `
    <p class="sub">${escapeText(job.title)} · #${job.id}</p>
    <fieldset id="batch">
      <h3>Saved candidates</h3>
      <input id="savedSearch" type="search" placeholder="Search by name or email" aria-label="Search saved candidates">
      <label class="pick"><input type="checkbox" id="selectAll" disabled>Select all visible</label>
      <div id="savedList"></div>
      <p id="noSaved" class="sub">Loading candidates…</p>
      <label>Upload PDF resumes (10 MB each)
        <input type="file" id="pdfs" accept=".pdf,application/pdf" multiple>
      </label>
      <p class="sub">Review the names suggested from filenames before adding.</p>
      <div id="files"></div>
    </fieldset>`, "Add to job", addSelected);
  $("pdfs").onchange = queueFiles;
  $("savedSearch").oninput = filterSaved;
  $("savedList").onchange = updateBatchCount;
  $("selectAll").onchange = event => {
    for (const box of document.querySelectorAll("#savedList label:not([hidden]) input")) {
      box.checked = event.target.checked;
    }
    updateBatchCount();
  };
  const list = $("savedList");
  try {
    const linked = new Set(applicants.map(a => a.candidate_id));
    const candidates = await allPages("/candidates");
    if (!modal.open || !list.isConnected) return;
    for (const candidate of candidates) {
      if (linked.has(candidate.id)) continue;
      linked.add(candidate.id);
      const label = document.createElement("label");
      label.className = "pick";
      label.innerHTML = `<input type="checkbox" value="${candidate.id}">
        <span>${escapeText(candidate.full_name)}
          <small>#${candidate.id} · ${escapeText(candidate.email || "No email")}</small>
          <small role="alert"></small>
        </span>`;
      label.save = async () => {
        const saved = await post("/applications", {job_id:job.id, candidate_id:candidate.id});
        return saved.id;
      };
      list.append(label);
    }
    filterSaved();
  } catch (error) {
    if (list.isConnected) $("noSaved").textContent = error.message;
  }
}
$("add").onclick = addCandidates;
function decision(a, action) {
  const verb = {advance:"Advance",reject:"Reject",hold:"Hold"}[action];
  openForm(verb+" "+a.name, `
    <label>Decision note (optional)<textarea name="note" maxlength="4000" placeholder="Record your reasoning"></textarea></label>`,
    "Confirm "+action, async data => {
      const entry = await post("/applications/"+a.id+"/decisions",{
        decision:action, previous_decision_id:a.history[0]?.id ?? 0,
        note:data.get("note").trim()
      });
      modal.close();
      tab = "History";
      $("filter").value = "";
      a.history.unshift(entry);
      a.decision = entry.decision;
      render();
    });
}
$("screen").onclick = async () => {
  const id = job.id;
  screening.add(id);
  render();
  try {
    await api("/jobs/"+id+"/screen",{method:"POST"});
    if (id===job?.id) await refresh();
  } catch(err) {
    if (id===job?.id) report(err);
  } finally {
    screening.delete(id);
    if (id===job?.id) render();
  }
};
async function watchCacheStatus() {
  // Wait past the backend's 30-second cooldown following a failed Redis command.
  let delay = 35000;
  async function check() {
    if (!document.hidden) {
      try {
        const data = await api("/cache/status", {cache:"no-store"});
        if (data.redis_available) {
          $("cacheStatus").textContent = "Redis cache connected";
          return;
        }
        $("cacheStatus").textContent = "Redis unavailable · Screening runs without caching · Retrying";
      } catch {
        $("cacheStatus").textContent = "Cache status unavailable · Retrying";
      }
    }
    setTimeout(check, delay);
    delay = Math.min(delay * 2, 300000);
  }
  return check();
}
async function start() {
  const session = await api("/auth/session");
  if (session.username) {
    document.querySelector("header").hidden = false;
    $("logout").title = "Sign out "+session.username;
    watchCacheStatus();
    return init();
  }
  $("message").textContent = "";
  const form = $("login");
  form.hidden = false;
  const button = form.querySelector("button");
  if (session.setup) {
    $("loginTitle").textContent = "Create your recruiter account";
    $("loginHelp").textContent = "First-time setup for this workspace. Choose a password of at least 12 characters.";
    form.elements.password.autocomplete = "new-password";
    button.textContent = "Create account";
  }
  form.onsubmit = async event => {
    event.preventDefault();
    button.disabled = true;
    try {
      await post(session.setup ? "/auth/setup" : "/auth/login", Object.fromEntries(new FormData(form)));
      location.reload();
    } catch (error) {
      $("loginError").textContent = error.message;
      button.disabled = false;
    }
  };
}
$("logout").onclick = async () => {
  try { await post("/auth/logout", {}); location.reload(); } catch (error) { report(error); }
};
window.addEventListener("pageshow", event=>{ if (event.persisted) location.reload(); });
start().catch(report);
