"use strict";

async function showQuestions(a) {
  openForm("Interview questions", '<p id="guide" role="status">Preparing questions…</p>');
  const target = $("guide");
  try {
    const guide = await post("/screening-runs/"+run.id+"/applications/"+a.id+"/questions", {});
    if (!target.isConnected) return;
    const source = guide.source==="llm" ? "AI-generated draft" : guide.source==="mixed" ?
      "AI-generated draft with individual template questions" : "Template questions · AI unavailable or response could not be verified";
    target.outerHTML = `<h3>${escapeText(a.name)}</h3><small>${source}</small>
      <ol class="guide">${guide.questions.map(item=>`<li><strong>${escapeText(item.topic)}</strong>${guide.source==="mixed" ? (item.source==="llm" ? " · AI" : " · Template") : ""}
        <p>${escapeText(item.question)}</p></li>`).join("")}</ol>
      <small>Review these questions before the interview.</small>`;
  } catch (error) { target.textContent = error.message; }
}

const suggestionNames = {advance:"Advance to interview", hold:"Hold for clarification", reject:"Consider rejection",
  request_evidence:"Request supporting evidence"};
const scoreText = value => value == null ? "Unscored" : value+"%";
function gapText(r) {
  return r.gaps.filter(g=>g.category!=="experience" || g.required_years>0).map(g=>g.category==="experience" ?
    (g.status==="unknown" ? "Experience unverified" : g.candidate_years+" of "+g.required_years+" years") :
    g.criterion+" ("+g.status+")").join(", ") || "None recorded";
}
function criteriaText(r) {
  return r.matches.filter(m=>m.status==="matched").map(m=>m.criterion+
    (m.matched_skill && m.matched_skill!==m.criterion ? " via "+m.matched_skill : "")+
    (m.evidence_level ? " ("+m.evidence_level+")" : "")).join(", ") || "None recorded";
}
const reviewFields = [
  ["Rank", a=>a.result.rank ?? "Unranked"],
  ["Score", a=>scoreText(a.result.suitability_score)],
  ["Provisional skills score", a=>a.result.provisional_score == null ? "—" : scoreText(a.result.provisional_score)],
  ["Profile analysis", a=>a.result.profile_source || "Unknown"],
  ["Summary evidence", a=>a.result.explanation_source || "Unknown"],
  ["Required skills", a=>scoreText(a.result.category_scores.required_skills)],
  ["Preferred skills", a=>scoreText(a.result.category_scores.preferred_skills)],
  ["Experience", a=>scoreText(a.result.category_scores.experience)],
  ["Skill evidence", a=>criteriaText(a.result)],
  ["Education review", a=>a.result.evidence.filter(e=>e.category==="education")
    .map(e=>e.requirement+" · "+(e.degrees.join(", ") || "Verify qualification")).join(" / ") || "None requested"],
  ["Internships", a=>a.result.evidence.filter(e=>e.category==="internship")
    .map(e=>(e.date_range || e.months+" months")+(e.needs_review ? " (verify)" : "")).join(", ") || "None recorded"],
  ["Gaps", a=>gapText(a.result)],
  ["Summary", a=>a.result.explanation],
  ["Recommendation", a=>suggestionNames[a.result.recommendation.action]],
  ["Reasoning", a=>a.result.recommendation.reason],
  ["Follow-up", a=>a.result.recommendation.follow_up],
  ["Recruiter decision", a=>labels[a.decision]],
];
$("compare").onclick = () => {
  const group = applicants.filter(a=>a.result);
  const options = group.map(a=>`<option value="${a.id}">${escapeText(a.name)} · #${a.candidate_id}</option>`).join("");
  openForm("Compare candidates", `<div id="comparison">
    <p class="sub">${escapeText(job.title)} · Screening #${run.id}</p>
    <div class="pair"><label>First candidate<select id="first">${options}</select></label>
    <label>Second candidate<select id="second">${options}</select></label></div>
    <div id="differences"></div></div>`);
  const left = $("first"), right = $("second");
  left.value = (group.find(a=>a.id===selected) || group[0]).id;
  right.value = group.find(a=>a.id!==Number(left.value)).id;
  function update() {
    const pair = [left,right].map(select=>group.find(a=>a.id===Number(select.value)));
    $("differences").innerHTML = left.value===right.value ? '<p class="warn">Choose two different candidates.</p>' :
      reviewFields.map(([label,get])=>`<h3>${label}</h3><div class="pair">${pair.map(a=>`<div>${escapeText(get(a))}</div>`).join("")}</div>`).join("");
  }
  left.onchange = right.onchange = update;
  update();
};

function csvCell(value) {
  let text = String(value ?? "");
  if (/^\s*[=+\-@]/.test(text)) text = "'"+text;
  return '"'+text.replaceAll('"','""')+'"';
}
function downloadCSV(group) {
  const rows = [["Job","Run","Mode","Rubric","Candidate ID","Name",...reviewFields.map(([label])=>label)],
    ...group.map(a=>[job.title,run.id,run.analysis_mode,run.rubric_version,a.candidate_id,a.name,
      ...reviewFields.map(([,get])=>get(a))])];
  const url = URL.createObjectURL(new Blob(["\uFEFF", rows.map(row=>row.map(csvCell).join(",")).join("\r\n")],
    {type:"text/csv;charset=utf-8"}));
  const link = document.createElement("a");
  link.href=url;
  link.download="job-"+job.id+"-screening-"+run.id+".csv";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url), 10000);
}
function printScreening(group) {
  modal.close();
  $("printReport").innerHTML = `<h1>${escapeText(job.title)}</h1>
    <p>Screening #${run.id} · ${dateText(run.completed_at)} · ${escapeText(run.analysis_mode)} · Rubric ${escapeText(run.rubric_version)}</p>
    <p>${escapeText(run.notice)}</p>` + group.map(a=>`<article><h2>${escapeText(a.name)} · #${a.candidate_id}</h2>
      ${reviewFields.map(([label,get])=>`<p><b>${label}</b> · ${escapeText(get(a))}</p>`).join("")}</article>`).join("");
  window.print();
}
window.addEventListener("afterprint", ()=>$("printReport").replaceChildren());
$("report").onclick = () => {
  const group = applicants.filter(a=>a.result);
  openForm("Export screening report", `<h3>${escapeText(job.title)}</h3>
    <p>Includes all ${group.length} active applicants in screening #${run.id}, regardless of dashboard filters. Excludes unscreened candidates.</p>
    <div class="actions"><button type="button" id="csv">Download CSV</button>
    <button type="button" id="print" class="primary">Print / Save PDF</button></div>`);
  $("csv").onclick = ()=>downloadCSV(group);
  $("print").onclick = ()=>printScreening(group);
};
