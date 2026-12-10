# AI Recruitment & Candidate Screening System

## 15-day MVP roadmap

**Schedule:** November 25–December 9, 2026. Day 1 is today; each day ends with a usable, reviewable increment.

**MVP outcome:** A recruiter can create a job, upload candidate resumes, review extracted job-relevant evidence, compare candidates using a transparent score, and make a human-controlled shortlist decision in a web dashboard.

| Day | Focus | Deliverable |
|---|---|---|
| 1 · Nov 25 | Scope and project foundation | Working FastAPI project, configuration template, setup guide, and this roadmap |
| 2 · Nov 26 | Data model and persistence | Jobs, candidates, applications, screening runs/results, and recruiter decisions stored through SQLAlchemy; REST routes for creating and listing jobs, candidates, and applications |
| 3 · Nov 27 | Resume intake | Validated PDF upload, 10 MB and 50-page limits, file signature and encryption checks, safe filename handling, and text extraction without saving the original file |
| 4 · Nov 28 | Job description analysis | Paste-in endpoint for a complete job posting; agent extracts a reviewable title, location, must-have/preferred skills, and experience with source snippets |
| 5 · Nov 29 | Candidate profile extraction | Normalized skill mentions and experience with supporting text snippets; later replace/augment the baseline with LLM extraction |
| 6 · Nov 30 | Explainable scoring | Versioned rubric with criterion-level matches, gaps, scores, and evidence; unknown experience is not treated as zero |
| 7 · Dec 1 | Ranking and agent workflow | LangGraph nodes for job analysis, candidate evidence, deterministic scoring, and explanations; Groq GPT-OSS calls when configured and a visible fallback when unavailable |
| 8 · Dec 2 | Knowledge retrieval | Resume evidence retrieval for each criterion using a vector store; citations point back to candidate text |
| 9 · Dec 3 | AI explanations | Improve grounded summaries of strengths, gaps, and uncertainty, with source quote validation and a deterministic fallback |
| 10 · Dec 4 | Recruiter dashboard | Paste a job post, review/edit extracted fields, save the job, add candidates, and inspect ranked results with evidence |
| 11 · Dec 5 | Shortlisting workflow | Recruiter-controlled advance/reject/hold decisions, notes, and a basic decision history |
| 12 · Dec 6 | Recruiter access and reliability | Authentication, Redis caching and duplicate resume detection |
| 13 · Dec 7 | Recruiter review tools | Side-by-side comparisons, interview questions and CSV or printable reports |
| 14 · Dec 8 | Release candidate | Deployed app, sample job/candidates, usable public URL, and setup/deployment documentation |
| 15 · Dec 9 | Submission package | Final walkthrough, GitHub repository cleanup, project showcase material, and LinkedIn final post |

## Working principles

- Keep a recruiter in control. The system recommends and explains; it does not make or execute hiring decisions.
- Score only job-relevant criteria. Do not infer protected traits or use them in ranking.
- Show evidence and uncertainty next to every recommendation so a recruiter can inspect the source.
- Keep an API-first design. The dashboard calls the same REST API that can be explored through Swagger and Postman.
- Make external AI services optional during development. Never commit API keys or candidate resumes.
- Commit each finished increment with a clear message. Share progress posts around Days 1, 3, 7, 10, and 15.

## Initial scope choices

- **Backend:** Python + FastAPI REST API.
- **Data:** SQLAlchemy with SQLite for the local quick start and PostgreSQL for deployment.
- **Dashboard:** A small web UI served by the application to keep the 15-day delivery manageable.
- **Agent workflow:** LangGraph for explicit screening steps, added after the core data flow exists.
- **Retrieval:** A vector store for finding evidence in resume text; choose the smallest deployment-friendly option during implementation.
- **Cache/state:** Redis for a concrete cache or background state use, not as a requirement for local startup.

## Risks to manage

- Resume files contain sensitive personal information. Store only what the MVP needs, restrict file types and size, avoid logging resume text, and document deletion behavior.
- LLM extraction can miss or misread evidence. Preserve source snippets, mark uncertainty, and let recruiters correct or disregard recommendations.
- A 15-day schedule is tight. Prioritize the end-to-end upload → evidence → score → dashboard → human decision path; treat advanced multi-agent behavior as an extension after that path works.

## Daily progress log

| Date | Progress | Next |
|---|---|---|
| Nov 26 | Explainable weighted scoring and ranked screening runs added; LangGraph job, candidate, scoring, and explanation nodes wired with OpenAI structured outputs and a visible baseline fallback | Configure a no-cost model provider, then improve RAG evidence retrieval |
| Nov 27 | Completed PDF resume intake with upload-size/page limits, file signature and encryption checks, safe filename handling, text extraction, and no original-file persistence; switched to Groq GPT-OSS 120B, corrected structured extraction, and added grounded explanation safeguards | Add the requested concise AI summary, then improve RAG evidence retrieval |
| Nov 28 | Verified the paste-to-draft LLM flow against the UI/UX Designer posting: title, location, 3-year minimum, quote evidence, required/preferred categories, and normalized individual skills all returned correctly | Move to Day 5: review candidate-profile skill and experience extraction against resume evidence |
| Nov 29 | Verified Groq extraction on two PDFs. The first returned three stated years. The second returned unknown experience and excluded Kubernetes attributed to another team. | Day 6 will verify criterion scores, weights, and the scoring rubric version. |
| Nov 30 | Verified rubric 1.2 on two live Groq runs using the same reviewed job requirements. Both returned scores of 100 and 87.5 and excluded unknown experience from the calculation. | Verify the ranking and agent workflow on Day 7. |
| Dec 1 | Verified the four-node screening workflow during a simulated Groq outage. Equal scores share a rank, an empty profile stays unranked, and the saved run reports the keyword fallback. | Add resume evidence retrieval on Day 8. |
| Dec 2 | Added candidate-specific Chroma passage retrieval. Verified all 21 citations against the original extracted text in live Groq run 16, including Mira's SQL evidence. AWS remained a gap for Mira. | On Day 9, distinguish listed skills from demonstrated work in AI explanations. |
| Dec 2 (Day 9) | Verified explanations in live Groq run 18. Candidate 1's explanation identified Docker and AWS as listed skills. Mira's cited her Docker project, reported missing AWS evidence, and preserved unknown experience. | Build the recruiter dashboard on Day 10. |
| Dec 6 (Days 10–11) | Verified job creation, PDF upload, candidate linking, screening, evidence review, and recruiter decisions in the dashboard. Checked saved notes, history, filters, mobile layout, and conflict detection. | Add recruiter access and review tools. |
| Dec 8 (Days 12–13) | Added recruiter login, duplicate checks, Redis integration, comparisons, interview questions and exports. Tested the cache with a Redis emulator and checked both export formats in Chrome. | Verify live Redis and Groq questions, prepare Postman examples, test PostgreSQL and deploy. |
| Dec 9 | Verified encrypted Upstash reads and writes with an expiring test entry. Confirmed that the dashboard retries a failed connection check and displays the connected status. | Verify live Groq interview questions, prepare Postman examples, test PostgreSQL and deploy. |
| Dec 9 (Days 13–14) | Verified live Groq interview questions after switching their output format. Screened two synthetic candidates on PostgreSQL 17, passed all 11 automated tests and ran all 12 requests in the Postman walkthrough. Prepared the Render Blueprint and evaluator setup. | Deploy from GitHub to a Render workspace and verify the assigned public dashboard URL. |
| Dec 10 (Day 14) | Deployed the dashboard and API on Render. Verified the public sign-in page, API schema, Swagger docs, health and protected candidate route. | Run the evaluator walkthrough and assemble submission materials. |
| Dec 10 (Day 15) | Rechecked all eight public endpoints and assets. Verified the signed-in workflow locally with synthetic applicants, live Groq screening, saved decisions, comparison and CSV export. Added a screenshot, public links and walkthrough to the README. | Publish the showcase and submit the project links. |
