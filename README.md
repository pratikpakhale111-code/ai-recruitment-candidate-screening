# AI Recruitment & Candidate Screening System

An API-first recruitment screening MVP that extracts job-relevant resume evidence, compares it with a job description, ranks candidates transparently, and leaves shortlist decisions with the recruiter.

## Start locally

1. Activate the Conda environment you already created: `conda activate aiproject`.
2. Use Python 3.11 or newer in that environment: `python --version`.
3. Install the project dependencies: `python -m pip install -r requirements.txt`.
4. Copy `.env.example` to `.env` and adjust settings if needed: `copy .env.example .env` (Anaconda Prompt on Windows).
5. Start the API: `uvicorn app.main:app --reload`.
6. Open `http://127.0.0.1:8000/docs` for the interactive REST API or `http://127.0.0.1:8000/health` for the health check.

The API foundation, SQLAlchemy schema, resume intake, profile analysis, and explainable ranking are implemented. The screening endpoint runs a LangGraph workflow and can use OpenAI's open-weight gpt-oss-120b through Groq when configured; otherwise it reports when it uses the keyword fallback.

## Current API routes

The API is available under `/api/v1`; the interactive Swagger page at `/docs` lists request fields and response schemas.

| Method | Route | Purpose |
|---|---|---|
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
| `POST` | `/api/v1/jobs/{job_id}/analyze` | Extract job skills and experience requirements with source evidence |
| `POST` | `/api/v1/candidates/{candidate_id}/analyze` | Extract candidate skill and experience mentions with source evidence |
| `POST` | `/api/v1/jobs/{job_id}/screen` | Score and rank active applications for a job |
| `GET` | `/api/v1/screening-runs/{run_id}` | Retrieve a saved screening run and its evidence |

To parse a copied job posting, send its full text as the raw `text/plain` request body to `POST /api/v1/jobs/parse-description`. The endpoint uses the configured Groq model when available and the keyword baseline otherwise. It returns suggested title, location, required and preferred skills, experience, and source quotes. It does not save the job: the recruiter should review and correct the draft before creating it. The dashboard will provide this as a paste-and-review flow without asking recruiters to construct API JSON.

Resume upload accepts files up to 10 MB and 50 PDF pages. The original file is not saved; extracted text and the supplied filename are kept with the candidate profile for screening. Scanned image-only PDFs are not supported until OCR is added.

The current profile analyzer uses a small exact-keyword skill catalog and evidence snippets. It does not yet understand synonyms beyond listed aliases or judge skill proficiency; review its extracted matches before using them in a screening decision.

Screening scores use a 60% required-skills, 20% preferred-skills, and 20% experience rubric. The weights are normalized across criteria with available data. Unknown experience is excluded from the calculation and shown as unknown, rather than treated as zero. Results include criterion-level matches, gaps, source snippets, and a recruiter-review notice; the score is decision support, not an automated hiring decision.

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

SQLAlchemy supports both databases through the same models. The local quick start uses SQLite, so you can run the project without a separate database service. PostgreSQL is supported through `DATABASE_URL` and is the intended deployment database. To use PostgreSQL locally, set a connection string such as `postgresql+psycopg://USER:PASSWORD@localhost:5432/ai_recruitment` in `.env` and make sure the PostgreSQL server and database are available.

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
