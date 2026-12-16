"use strict";

const deletionActions = {
  applications: {
    action:"Remove from job",
    effect:"Only this application and its history will be deleted. The saved profile, resume and other applications will stay.",
    done:"Application removed. The profile is still in All candidates."
  },
  candidates: {
    action:"Delete candidate",
    effect:"This permanently deletes the saved profile, resume and every linked application, including those on archived jobs.",
    done:"Candidate profile and linked applications deleted."
  },
  jobs: {
    action:"Delete job",
    effect:"The job and all its applications, screenings and decisions will be deleted. Candidate profiles and resumes will stay.",
    done:"Job deleted. Saved candidate profiles and resumes are still available."
  }
};

async function confirmRemoval(resource, id) {
  const path = "/"+resource+"/"+id;
  const info = deletionActions[resource];
  openForm(info.action, '<p id="checking">Checking affected records…</p>');
  const checking = $("checking");
  try {
    const preview = await api(path+"/deletion-preview");
    if (!modal.open || !checking.isConnected) return;
    const counts = [["Applications",preview.applications],["Screening results",preview.screening_results],
      ["Decision history entries",preview.decisions]];
    if (resource==="jobs") counts.unshift(["Jobs",1],["Screening runs",preview.screening_runs]);
    if (resource==="candidates") counts.unshift(["Candidate profiles",1],["Resume PDFs",preview.pdfs]);
    openForm(info.action+"?", `
      <h3>${escapeText(preview.label)}</h3><p>${info.effect}</p>
      <dl class="impact">${counts.map(([label,n])=>`<div><dt>${label}</dt><dd>${n}</dd></div>`).join("")}</dl>
      <p class="warn">This affects everyone in the workspace and cannot be undone.</p>`,
      info.action, async () => {
        const result = await api(path, {method:"DELETE", headers:{"X-Deletion-Confirmation":preview.confirmation}});
        modal.close();
        if (resource==="jobs") {
          jobs = jobs.filter(item=>item.id!==id);
          chooseJob();
        } else if (job) {
          refresh().catch(report);
        }
        $("feedback").textContent = info.done + (result.cache_cleared ? "" :
          " Redis cleanup was unavailable. Cached entries expire within 15 minutes.");
      });
    $("submit").classList.add("destructive");
    $("cancel").focus();
  } catch (error) {
    if (checking.isConnected) checking.textContent = error.message;
  }
}

function manageCandidate(person) {
  openForm("Manage candidate", `
    <h3>${escapeText(person.name)} · #${person.candidate_id}</h3>
    <section class="management">
      <p>Remove the application for <strong>${escapeText(job.title)} · #${job.id}</strong> and keep the saved candidate.</p>
      <button type="button" id="removeApplication">Remove from job</button>
    </section>
    <section class="management">
      <p>Delete the candidate’s profile and resume across all jobs.</p>
      <button type="button" class="rejectBtn" id="deleteCandidate">Delete candidate</button>
    </section>`);
  $("removeApplication").onclick = () => confirmRemoval("applications", person.id);
  $("deleteCandidate").onclick = () => confirmRemoval("candidates", person.candidate_id);
}

function confirmStatus() {
  const archive = job.status!=="archived";
  const action = archive ? "Archive job" : "Restore job";
  const effect = archive
    ? "All records will stay available. New applications, screenings and decisions will pause until you restore the job."
    : "Recruiters will be able to add candidates, run screening and record decisions again.";
  openForm(action+"?", `<h3>${escapeText(job.title)} · #${job.id}</h3>
    <p>${applicants.length} active applications. ${effect}</p>`, action, async () => {
    const updated = await api("/jobs/"+job.id+"/status", {
      method:"PATCH", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({status:archive ? "archived" : "open"})
    });
    Object.assign(job, updated);
    modal.close();
    refresh().catch(report);
    $("feedback").textContent = archive ? "Job archived. Find it under Archived jobs in the job selector." : "Job restored.";
  });
}
$("restore").onclick = confirmStatus;
$("manageJob").onclick = () => {
  const archived = job.status==="archived";
  openForm("Manage job", `
    <h3>${escapeText(job.title)} · #${job.id}</h3>
    <section class="management">
      <p>${archived ? "Reopen this job to resume screening." : "Pause recruitment and keep all applications and results."}</p>
      <button type="button" id="statusAction">${archived ? "Restore job" : "Archive job"}</button>
    </section>
    <section class="management">
      <p>Remove this job and its history permanently.</p>
      <button type="button" class="rejectBtn" id="deleteJob">Delete job</button>
    </section>`);
  $("statusAction").onclick = confirmStatus;
  $("deleteJob").onclick = () => confirmRemoval("jobs", job.id);
};

// Keep profiles accessible even when their last application or the last job is gone.
$("directory").onclick = async () => {
  openForm("All candidates", `
    <p class="sub">Saved profiles across all jobs, including people without an application.</p>
    <label>Search by name, email or ID<input type="search" id="directorySearch"></label>
    <div id="directoryRows">Loading candidates…</div>`);
  const rows = $("directoryRows");
  try {
    const people = await allPages("/candidates");
    if (!modal.open || !rows.isConnected) return;
    function filterDirectory() {
      const query = $("directorySearch").value.trim().toLowerCase();
      rows.innerHTML = people.filter(p=>[p.id,p.full_name,p.email].join(" ").toLowerCase().includes(query))
        .map(p=>`<div class="row directoryRow">
          <div><strong>${escapeText(p.full_name)}</strong><small>#${p.id} · ${escapeText(p.email || "No email")}</small></div>
          <button type="button" data-delete="${p.id}" class="rejectBtn" aria-label="Delete candidate #${p.id}">Delete</button>
        </div>`).join("") || '<p class="empty">No candidates found.</p>';
    }
    rows.onclick = e => {
      const target = e.target.closest("[data-delete]");
      if (target) confirmRemoval("candidates", Number(target.dataset.delete));
    };
    $("directorySearch").oninput = filterDirectory;
    filterDirectory();
  } catch (error) {
    rows.textContent = error.message;
  }
};
