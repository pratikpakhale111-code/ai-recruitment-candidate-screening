# AI Recruitment & Candidate Screening System

Shortlist helps recruiters compare resumes against a job description. Each match links to the original resume text so a reviewer can check the evidence, ask follow-up questions and record a decision.

[Live dashboard](https://recruitment-screening-pwdo.onrender.com/dashboard/) · [Swagger API docs](https://recruitment-screening-pwdo.onrender.com/docs) · [Health check](https://recruitment-screening-pwdo.onrender.com/health) · [Postman collection](postman/recruitment.postman_collection.json) · [Development log](ROADMAP.md)

## Evaluator walkthrough

The hosted demo requires the recruiter credentials shared privately by the project owner. The service may take a minute to wake up. Use the synthetic applicants in the shared demo workspace.

1. Sign in, select **Backend Developer (demo)** and open **Job details**. The role requires Python, SQL and two years of experience. Docker is preferred.
2. Choose **Run screening**. Check the analysis mode above the results to see whether the model or keyword fallback supplied the evidence.
3. Select **Demo Applicant A**. Open **Evidence** and find the SQL example about monthly reports. Check the same sentence under **Resume**.
4. Select **Compare candidates**. Applicant B describes SQL work but gives no total years of experience. Look for an unverified experience requirement. Open **Interview questions** to see what the recruiter could ask next.
5. On a demo profile, choose **Hold** or **Advance**, add a note and confirm. Reopen **History** to verify the saved decision. **Export report** provides CSV and print-to-PDF options.

![Recruiter dashboard showing two synthetic applicants, a saved decision and a score breakdown](docs/recruiter-dashboard.png)

The screenshot shows a local walkthrough with the same synthetic profiles as the hosted demo. In this run, Applicant B received 37.5 points. SQL covered one of two required skills, Docker had no evidence, and the experience category was unscored. The weighted calculation was `(50 × 0.60 + 0 × 0.20) / 0.80 = 37.5`. The recruiter recorded a hold to clarify the missing information.

## How screening works

FastAPI receives a job and applicant profiles. LangGraph coordinates four steps for each run.

| Step | What happens |
|---|---|
| Job requirements | LangChain requests structured fields from Groq. The recruiter can edit the job draft before saving. |
| Candidate evidence | The workflow checks extracted quotes against the resume and filters mentions attributed to other teams. |
| Scoring and retrieval | Python calculates the weighted scores and ranks. Chroma retrieves supporting passages from each applicant's own resume using hashed term vectors. |
| Explanation | The model can select evidence passages. Python formats the summary and suggests a next step. The recruiter records the decision separately. |

The Render deployment uses PostgreSQL for application records and Upstash Redis for short-lived model responses.

## Start locally

For a fresh checkout on Windows, run these commands in Anaconda Prompt. Skip the environment creation step if you already have `aiproject`.

```bat
git clone https://github.com/pratikpakhale111-code/ai-recruitment-candidate-screening.git
cd ai-recruitment-candidate-screening
conda create -n aiproject python=3.11 -y
conda activate aiproject
python -m pip install -r requirements.txt
if not exist .env copy .env.example .env
python -m uvicorn app.main:app --reload
```

Open the [local dashboard](http://127.0.0.1:8000/dashboard/) or [local Swagger docs](http://127.0.0.1:8000/docs). On the first local visit, choose a username and a password of at least 12 characters. The default setup uses SQLite and can run with keyword matching. Configure Groq and Redis as described below for the full workflow.

Choose **New job** to paste and review a posting. Under **Add candidates**, check saved profiles or select multiple PDF resumes. Review the names suggested from filenames and choose **Add to job**. Successful entries leave the list so you can correct and retry individual failures. **Run screening** ranks active applicants. Choose a candidate to inspect evidence and confirm an advance, hold, or reject decision. **History** shows the notes and decisions for that application, newest first.

The overview suggests a next step using saved screening evidence. It suggests advancing when work examples cover all required skills and any positive experience minimum is met. Missing or limited evidence and jobs with no mandatory criteria prompt a hold. Only reported experience below a stated minimum prompts consideration of rejection, subject to recruiter verification. Preferred skills guide interview questions. Suggestions never change a decision or score.

## Recruiter tools

- **Compare candidates** opens two selectors for the same job and screening run. Choose two screened applicants to compare evidence, scores, gaps, suggestions and actual decisions.
- **Interview questions** in the Overview tab generates up to five draft questions. It prioritizes required gaps and unverified experience. Groq receives draft questions about job criteria without names or resume text. When model output is unavailable or invalid, the dashboard labels the template fallback.
- **Export report** includes all active applicants in the latest screening for this job. Choose CSV or use the browser print dialog to save a PDF. The report excludes unscreened candidates and ignores dashboard filters.
- **Duplicate detection** compares the full extracted resume text within one job, ignoring letter case and whitespace. A renamed duplicate returns HTTP 409. The same person can apply to a different job through saved candidates. An unchanged upload retry with the same `upload_id` returns its existing application.

## Access and caching

The first-account form works only on localhost in development with an empty recruiter table. Run `python -m app.create_recruiter` from a trusted terminal to provision additional recruiters or the first production account. All recruiters share one workspace. Use HTTPS and `ENVIRONMENT=production` on a public host. Sessions expire after eight hours. For Swagger or Postman, sign in with a JSON body containing `username` and `password` at `POST /api/v1/auth/login` and retain the session cookie on subsequent requests.

Point `REDIS_URL` at a private Redis service. For local development with Docker, run `docker run --rm -p 127.0.0.1:6379:6379 redis:7-alpine`. Use a dedicated Redis instance with an appropriate memory limit. Cached model responses may contain resume excerpts. Keys hash the model, schema and prompt. Entries expire after 15 minutes. Redis failures bypass caching for 30 seconds. Scoring, ranking and recruiter decisions are never returned from the model cache.

For tests, install `python -m pip install -r requirements-dev.txt` and run `python -m unittest discover -s tests -v`. The test suite uses an isolated SQLite database, simulated model outputs and a Redis emulator.

## Current API routes

The API is available under `/api/v1`; the interactive Swagger page at `/docs` lists request fields and response schemas.

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/api/v1/auth/session` | Check sign-in and first-time setup availability |
| `POST` | `/api/v1/auth/setup` | Create the first local recruiter |
| `POST` | `/api/v1/auth/login` | Start a recruiter session |
| `POST` | `/api/v1/auth/logout` | Revoke the session |
| `GET` | `/api/v1/cache/status` | Check Redis availability |
| `POST` | `/api/v1/screening-runs/{run_id}/applications/{application_id}/questions` | Draft interview questions for a screened application |
| `POST` | `/api/v1/jobs` | Create a job |
| `POST` | `/api/v1/jobs/parse-description` | Paste a full job post as plain text and receive an evidence-backed draft for review |
| `GET` | `/api/v1/jobs` | List jobs |
| `GET` | `/api/v1/jobs/{job_id}` | Get a job |
| `POST` | `/api/v1/candidates` | Create a candidate profile |
| `GET` | `/api/v1/candidates` | List candidate profiles |
| `GET` | `/api/v1/candidates/{candidate_id}` | Get a candidate profile |
| `POST` | `/api/v1/applications` | Link a candidate to a job |
| `GET` | `/api/v1/applications` | List applications; optionally filter with `?job_id=...` |
| `POST` | `/api/v1/jobs/{job_id}/applications/upload` | Upload a PDF/DOCX resume, extract text, and create the candidate application |
| `GET` | `/api/v1/applications/{application_id}/resume` | Read extracted text and check PDF availability for an active application |
| `GET` | `/api/v1/applications/{application_id}/resume/pdf` | Open the original PDF when available |
| `POST` | `/api/v1/jobs/{job_id}/analyze` | Extract job skills and experience requirements with source evidence |
| `POST` | `/api/v1/candidates/{candidate_id}/analyze` | Extract candidate skill and experience mentions with source evidence |
| `POST` | `/api/v1/jobs/{job_id}/screen` | Score and rank active applications for a job |
| `GET` | `/api/v1/screening-runs/{run_id}` | Retrieve a saved screening run and its evidence |
| `GET` | `/api/v1/jobs/{job_id}/review` | Review active applications, decisions, and the latest completed run |
| `POST` | `/api/v1/applications/{application_id}/decisions` | Record a decision and optional note. Pass the latest decision ID as `previous_decision_id` (0 initially) to detect stale edits |
| `GET` | `/api/v1/applications/{application_id}/decisions` | Read the decision history |

To parse a copied job posting, send its full text as the raw `text/plain` request body to `POST /api/v1/jobs/parse-description`. The endpoint uses the configured Groq model when available and the keyword baseline otherwise. It returns suggested title, location, required and preferred skills, experience, and source quotes. Review the draft in the dashboard before saving the job.

Select a candidate and open **Resume** to read the full extracted text before or after screening. New PDF uploads also store the original in the database for **Open original PDF**. Earlier uploads and DOCX files have text only. Uploads are limited to 10 MB and 50 PDF pages. Scanned image-only PDFs are unsupported.

Use synthetic resumes for public demos. Keep login credentials, reports, database files and candidate documents private.

The current profile analyzer uses a small exact-keyword skill catalog and evidence snippets. It does not yet understand synonyms beyond listed aliases or judge skill proficiency; review its extracted matches before using them in a screening decision.

Rubric 1.3 weights required skills at 60%, preferred skills at 20%, and experience at 20%. Within each skill category, a work example earns 100% credit, a reported practical use earns 75%, a listed skill earns 50%, and missing evidence earns 0%. These are project defaults based on wording in the evidence. Recruiters can inspect the passages behind each match.

Unknown total experience is flagged for review and excluded from the weighted average. Explicit internship durations appear separately. A duration associated with an internship across separated PDF lines requires confirmation. Saved runs retain their original scores and rubric versions.

## LLM and agent workflow

`app/agents/screening_workflow.py` defines the LangGraph workflow with job-requirement, candidate-evidence, scoring, and explanation nodes. `app/agents/schemas.py` defines the structured outputs. The graph runs during screening at `POST /api/v1/jobs/{job_id}/screen`; the job-requirements agent is also used to parse pasted job postings. Screening stores its analysis mode with the screening run.

The workflow uses LangChain's Groq integration with this model ID. Put your Groq API key in the `LLM_API_KEY` setting in your local `.env` file; do not paste it into source code or commit it:

```text
LLM_PROVIDER=groq
LLM_API_KEY=your-groq-key
LLM_MODEL=openai/gpt-oss-120b
```

Restart the API after changing settings. With no API key, the LangGraph workflow still runs but uses the keyword baseline; the response reports `analysis_mode: "keyword_baseline"` and `llm_status: "api_key_missing"`. The app only allows the configured Groq model ID, `openai/gpt-oss-120b`. Groq provides a Free tier with rate limits, but this model has published Developer-tier prices of $0.15 per million input tokens and $0.60 per million output tokens. Keep your account on Groq's Free tier and do not upgrade to Developer if you want to avoid charges; check your account tier before use because the app cannot enforce provider-side billing. LLM calls send the job description and resume text to Groq, so only send candidate data when authorized. The workflow validates extracted quotes against the source text, and the recruiter remains responsible for decisions. See Groq's [GPT-OSS 120B model and pricing](https://console.groq.com/docs/model/openai/gpt-oss-120b), [Free and Developer tier billing details](https://console.groq.com/docs/billing-faqs), [rate limits](https://console.groq.com/docs/rate-limits), the [ChatGroq integration reference](https://reference.langchain.com/python/langchain-groq/chat_models/ChatGroq), and the [LangGraph quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart).

## Database

No PostgreSQL installation is required for local dashboard use. To repeat the PostgreSQL integration tests, set `TEST_POSTGRES_URL` to a disposable PostgreSQL database using a `postgresql+psycopg://` URL and run `python -m unittest discover -s tests -v`. The test account needs permission to create and remove test schemas. Without this variable the suite runs on SQLite.

SQLAlchemy supports both databases through the same models. The local quick start uses SQLite, so you can run the project without a separate database service. PostgreSQL is supported through `DATABASE_URL` and is the intended deployment database. To use PostgreSQL locally, set a connection string such as `postgresql+psycopg://USER:PASSWORD@localhost:5432/ai_recruitment` in `.env` and make sure the PostgreSQL server and database are available.

## Deploy the evaluator demo on Render

1. In Render, create a **Blueprint** from the GitHub branch containing `render.yaml`. Review the proposed free web service and free PostgreSQL database. The database accepts internal connections from the service.
2. Enter `RECRUITER_USERNAME` and `RECRUITER_PASSWORD` for the evaluator account. Use a username of 3–80 letters, numbers, underscores, dots, @ signs or hyphens and a password of 12–200 characters. Enter the Upstash TLS connection string as `REDIS_URL` and the Groq key as `LLM_API_KEY` in Render. The Blueprint supplies the database URL.
3. Apply the Blueprint. On first startup the service creates the schema, the recruiter account, and a synthetic job with two sample candidates. Repeated starts preserve saved work. Local SQLite data stays on your computer.
4. From the service's assigned HTTPS address, visit `/health`, open `/dashboard/`, sign in and run screening on **Backend Developer (demo)**. Open interview questions, compare both results and export a report. Use the same host with `/docs` for Swagger. Share the dashboard URL and provide evaluator credentials privately.

Render's free PostgreSQL instance expires after 30 days. Schedule the evaluation within that window. [Render free service details](https://render.com/docs/free)

## Run the Postman walkthrough

Import the [Postman collection](postman/recruitment.postman_collection.json). Create a private environment with local values for `username`, `password` and `baseUrl`. Use `http://127.0.0.1:8000` locally or `https://recruitment-screening-pwdo.onrender.com` for the hosted demo. Run all 12 requests in order with cookies enabled. Each run creates a new synthetic job and two applicants and uses their returned IDs for screening and interview questions.

## Project layout

```text
app/
  agents/       LangGraph workflow and structured LLM output schemas
  api/          HTTP routes
  db/           SQLAlchemy base, connection, and sessions
  models/       Jobs, candidates, applications, screening, and decisions
  main.py       FastAPI application
  settings.py   Environment-based configuration
ROADMAP.md      15-day plan and progress log
```

## Configuration

Copy `.env.example` to `.env` for local settings. Keep credentials in `.env` or deployment secrets; never commit secrets or real candidate files.

## Responsible use

This tool supports initial screening. It must present job-related evidence and uncertainty, and a recruiter must make every hiring decision. Do not use protected characteristics to score or rank candidates.
