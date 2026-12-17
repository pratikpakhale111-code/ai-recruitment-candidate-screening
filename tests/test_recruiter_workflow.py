import os
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import fakeredis
from fastapi.testclient import TestClient
from redis import ConnectionError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.agents.schemas import ScreeningExplanationOutput
from app.api.auth import LoginSession
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Job, ScreeningResult
from app.models.entities import ResumeFingerprint, ResumePDF, ResumeUploadRequest
from app.prepare_demo import prepare
from app.services import llm_cache
from app.services.interview import QuestionDraft, interview_guide
from app.settings import settings


class RecruiterTests(unittest.TestCase):
    def setUp(self):
        if url := os.getenv("TEST_POSTGRES_URL"):
            schema = "test_" + uuid4().hex
            admin = create_engine(url)
            self.addCleanup(admin.dispose)
            with admin.begin() as conn:
                conn.execute(CreateSchema(schema))
            def drop_schema():
                with admin.begin() as conn:
                    conn.execute(DropSchema(schema, cascade=True))
            self.addCleanup(drop_schema)
            engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
        else:
            engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine, expire_on_commit=False)

        def database():
            with self.sessions() as db:
                yield db

        app.dependency_overrides[get_db] = database
        self.addCleanup(app.dependency_overrides.clear)
        self.addCleanup(engine.dispose)
        self.enterContext(patch.object(settings, "environment", "development"))
        self.enterContext(patch.object(settings, "llm_provider", "offline_test"))
        self.enterContext(patch.object(settings, "redis_url", ""))
        self.client = TestClient(app, base_url="http://localhost/api/v1/", client=("127.0.0.1", 1234))
        self.addCleanup(self.client.close)
        self.credentials = {"username": "reviewer", "password": "test-only-secret"}
        self.post = self.client.post
        self.get = self.client.get

    def setup_account(self):
        self.assertEqual(self.post("auth/setup", json=self.credentials).status_code, 201)

    def test_review_and_replace_job_criteria(self):
        path = "jobs/1/requirements"
        self.assertEqual(self.client.patch(path, json={}).status_code, 401)
        self.setup_account()
        description = ("Intern\nMust have\nBCA or a related degree\nExcel or Google Sheets\n"
                       "Good to have\nPython or Java")
        job = self.post("jobs", json={"title":"Intern", "description":description,
                                     "required_skills":["Excel", "Google Sheets"]}).json()
        self.assertEqual(job["education_requirements"][0]["degrees"], ["BCA"])
        self.post("candidates", json={"full_name":"Example", "skills":["Google Sheets"]})
        self.post("applications", json={"job_id":1, "candidate_id":1})
        old = self.post("jobs/1/screen").json()
        draft = self.post("jobs/parse-description", content=description, headers={"Content-Type":"text/plain"}).json()
        payload = {k:draft[k] for k in ("required_skills", "preferred_skills", "min_experience_years")}
        self.assertEqual(self.get("jobs/1").json(), job)
        self.assertEqual(self.client.patch(path, json=payload).status_code, 200)
        self.assertTrue(self.get("jobs/1/review").json()["requirements_changed"])
        self.assertEqual(self.post("jobs/1/analyze").json()["required_skills"], ["Excel or Google Sheets"])
        new = self.post("jobs/1/screen").json()["results"][0]
        self.assertEqual(new["matches"][0]["matched_skill"], "Google Sheets")
        self.assertEqual(new["category_scores"]["required_skills"], 50)
        self.assertEqual(self.get(f"screening-runs/{old['id']}").json(), old)
        self.assertFalse(self.get("jobs/1/review").json()["requirements_changed"])
        self.client.patch("jobs/1/status", json={"status":"archived"})
        self.assertEqual(self.client.patch(path, json=payload).status_code, 409)

    def preview(self, path):
        response = self.get(path + "/deletion-preview")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def remove(self, path, preview=None):
        token = (preview or self.preview(path))["confirmation"]
        return self.client.delete(path, headers={"X-Deletion-Confirmation": token})

    def shared_candidate(self):
        self.setup_account()
        for title in ("Role A", "Role B"):
            self.post("jobs", json={"title": title, "description": "Python", "required_skills": ["Python"]})
        with patch("app.api.resumes.extract_resume_text", return_value=("file.pdf", "Built a Python service.")):
            response = self.post("jobs/1/applications/upload",
                                 data={"full_name": "Example", "upload_id": str(uuid4())},
                                 files={"resume": ("file.pdf", b"%PDF-test", "application/pdf")})
            self.assertEqual(response.status_code, 201)
        self.assertEqual(self.post("applications", json={"job_id": 2, "candidate_id": 1}).status_code, 201)
        for i in (1, 2):
            self.post(f"applications/{i}/decisions", json={"decision": "hold"})
            self.assertEqual(self.post(f"jobs/{i}/screen").status_code, 201)

    def test_remove_one_application_and_reapply(self):
        self.shared_candidate()
        preview = self.preview("applications/1")
        self.assertEqual((preview["applications"], preview["screening_results"], preview["decisions"]), (1, 1, 1))
        self.assertEqual(self.remove("applications/1", preview).status_code, 200)
        self.assertEqual(self.get("jobs/1/review").json()["applications"], [])
        self.assertEqual(self.get("screening-runs/1").json()["results"], [])
        self.assertEqual(self.get("applications/1/decisions").status_code, 404)
        self.assertEqual(self.get("applications/2/resume/pdf").content, b"%PDF-test")
        self.assertEqual(len(self.get("applications/2/decisions").json()), 1)
        self.assertEqual(self.get("screening-runs/2").json()["results"][0]["rank"], 1)
        with self.sessions() as db:
            self.assertEqual(db.query(ResumeUploadRequest).count(), 0)
            self.assertEqual(db.query(ResumeFingerprint).count(), 1)
        self.assertEqual(self.post("applications", json={"job_id": 1, "candidate_id": 1}).status_code, 201)

    def test_delete_profile_across_jobs_and_clear_only_its_cache(self):
        self.shared_candidate()
        self.client.patch("jobs/2/status", json={"status": "archived"})
        preview = self.preview("candidates/1")
        self.assertEqual((preview["applications"], preview["decisions"], preview["pdfs"]), (2, 2, 1))
        store = fakeredis.FakeRedis()
        self.enterContext(patch.object(settings, "redis_url", "redis://localhost"))
        self.enterContext(patch.object(llm_cache, "client", return_value=store))
        self.enterContext(patch.object(llm_cache, "_retry_at", 0))
        for scope in ("job:1", "candidate:1", "explanation:1", "questions:1", "questions:2", "candidate:2"):
            store.set(llm_cache._key(scope), "test")
        self.assertTrue(self.remove("candidates/1", preview).json()["cache_cleared"])
        self.assertEqual(store.dbsize(), 2)
        self.assertTrue(store.exists(llm_cache._key("candidate:2")))
        self.assertTrue(store.exists(llm_cache._key("job:1")))
        self.assertEqual(self.get("candidates/1").status_code, 404)
        self.assertEqual(self.get("applications").json(), [])
        for i in (1, 2):
            self.assertEqual(self.get(f"screening-runs/{i}").json()["results"], [])
        with self.sessions() as db:
            for model in (ResumePDF, ResumeFingerprint, ResumeUploadRequest):
                self.assertEqual(db.query(model).count(), 0)

    def test_delete_jobs_preserves_profiles_and_empty_workspace(self):
        self.shared_candidate()
        preview = self.preview("jobs/1")
        self.assertEqual(preview["screening_runs"], 1)
        with patch("app.api.removal.invalidate", return_value=False):
            self.assertEqual(self.remove("jobs/1", preview).json(), {"deleted": True, "cache_cleared": False})
        self.assertEqual(self.get("jobs/1").status_code, 404)
        self.assertEqual(self.get("screening-runs/1").status_code, 404)
        self.assertEqual(self.get("applications/2/resume/pdf").status_code, 200)
        self.assertEqual(self.remove("jobs/2").status_code, 200)
        with self.sessions() as db:
            prepare(db)
            self.assertEqual(db.query(Job).count(), 0)
            self.assertEqual(db.query(ResumePDF).count(), 1)
        self.assertEqual(len(self.get("candidates").json()), 1)
        self.assertEqual(self.remove("candidates/1").status_code, 200)

    def test_confirmations_and_auth(self):
        for path in ("jobs/1", "applications/1", "candidates/1"):
            self.assertEqual(self.client.delete(path).status_code, 401)
            self.assertEqual(self.get(path+"/deletion-preview").status_code, 401)
        self.assertEqual(self.client.patch("jobs/1/status", json={"status":"archived"}).status_code, 401)
        self.shared_candidate()
        self.assertEqual(self.client.delete("jobs/1").status_code, 422)
        self.assertEqual(self.client.delete("jobs/1", headers={"Origin":"https://example.org"}).status_code, 403)
        stale = self.preview("jobs/1")
        self.post("applications/1/decisions", json={"decision":"advance"})
        self.assertEqual(self.remove("jobs/1", stale).status_code, 409)
        self.assertEqual(self.remove("jobs/2", stale).status_code, 409)
        self.assertEqual(len(self.get("applications/1/decisions").json()), 2)
        self.assertEqual(self.get("jobs/999/deletion-preview").status_code, 404)

    def test_archive_and_restore(self):
        self.shared_candidate()
        path = "jobs/1/status"
        self.assertEqual(self.client.patch(path, json={"status":"invalid"}).status_code, 422)
        self.assertEqual(self.client.patch(path, json={"status":"archived"}).json()["status"], "archived")
        review = self.get("jobs/1/review").json()
        self.assertEqual(review["job_status"], "archived")
        self.assertEqual(len(review["run"]["results"]), 1)
        for endpoint in ("jobs/1/screen", "jobs/1/analyze"):
            self.assertEqual(self.post(endpoint).status_code, 409)
        self.assertEqual(self.post("jobs/1/applications/upload", data={"full_name":"New"},
                                   files={"resume": ("file.pdf", b"%PDF-test")}).status_code, 409)
        self.assertEqual(self.post("applications", json={"job_id":1,"candidate_id":999}).status_code, 409)
        self.assertEqual(self.post("applications/1/decisions", json={"decision":"reject"}).status_code, 409)
        self.assertEqual(self.client.patch(path, json={"status":"open"}).json()["status"], "open")
        self.assertEqual(self.post("applications/1/decisions", json={"decision":"advance"}).status_code, 201)
        self.assertEqual(self.post("jobs/1/screen").status_code, 201)

    def test_reranks_every_affected_run_without_rescoring(self):
        self.shared_candidate()
        for i in range(2, 6):
            self.post("candidates", json={"full_name": f"Person {i}"})
            self.post("applications", json={"job_id": 1, "candidate_id": i})
        runs = [self.post("jobs/1/screen").json()["id"] for _ in range(2)]
        with self.sessions() as db:
            for run_id in runs:
                rows = db.query(ScreeningResult).filter_by(screening_run_id=run_id).order_by(ScreeningResult.application_id)
                for result, score in zip(rows, [95, 80, 80, 45, None], strict=True):
                    result.suitability_score = score
            db.commit()
        self.assertEqual(self.remove("candidates/1").status_code, 200)
        for run_id in runs:
            results = self.get(f"screening-runs/{run_id}").json()["results"]
            self.assertEqual([(r["rank"],r["suitability_score"]) for r in results],
                             [(1,80), (1,80), (3,45), (None,None)])

    def test_screening_reuses_saved_criteria_until_review(self):
        self.setup_account()
        self.post("jobs", json={"title": "Engineer", "description":
                  "Required: Python and SQL\n5 years of experience\nDesired: Autonomous agents"})
        self.post("candidates", json={"full_name": "Example", "skills": ["Python"]})
        self.post("applications", json={"candidate_id": 1, "job_id": 1})
        first = self.post("jobs/1/screen").json()
        job = self.get("jobs/1").json()
        self.assertEqual(job["preferred_skills"], ["Autonomous Agents"])
        self.assertEqual(job["min_experience_years"], 5)
        with patch("app.agents.screening_workflow._baseline_job", side_effect=AssertionError("reparsed")):
            repeat = self.post("jobs/1/screen").json()
            self.assertEqual(repeat["job_source"], "saved_requirements")
            self.assertEqual(first["results"], repeat["results"])
            payload = {"required_skills": ["Python"], "preferred_skills": [], "min_experience_years": None}
            self.assertEqual(self.client.patch("jobs/1/requirements", json=payload).status_code, 200)
            reviewed = self.post("jobs/1/screen").json()["results"][0]
            self.assertEqual(reviewed["suitability_score"], 50)
            self.assertFalse(reviewed["gaps"])
        self.assertIsNone(self.post("jobs/1/analyze").json()["min_experience_years"])
        self.assertEqual(self.get("screening-runs/1").json(), first)

    def test_questions_use_original_job_focus_and_no_identity(self):
        self.setup_account()
        self.post("jobs", json={"title": "GenAI researcher", "description": "Internal description",
                                "required_skills": ["PyTorch"]})
        self.post("candidates", json={"full_name": "Private Example", "skills": ["PyTorch"]})
        self.post("applications", json={"candidate_id": 1, "job_id": 1})
        self.assertEqual(self.post("jobs/1/screen").status_code, 201)
        with self.sessions() as db:
            db.get(Job, 1).title = "Backend Engineer"
            db.commit()
        with patch("app.services.interview._get_chat_model", return_value=(object(), "ready")), \
             patch("app.services.interview.structured_call") as generate:
            generate.return_value = QuestionDraft(questions=["How would you predict sales using PyTorch?"])
            guide = self.post("screening-runs/1/applications/1/questions").json()
        prompt = generate.call_args.args[2]
        self.assertNotIn("Private Example", prompt)
        self.assertNotIn("Internal description", prompt)
        self.assertIn("generative AI", prompt)
        self.assertEqual(guide["source"], "templates")
        self.assertRegex(guide["questions"][0]["question"], "generative AI|LLM")

    def test_provisional_scores_and_saved_suggestions(self):
        self.setup_account()
        self.post("jobs", json={"title":"Engineer", "description":"Engineering", "min_experience_years":5,
                                "required_skills":["Python","Machine Learning"]})
        for i, skills in enumerate([["SQL"], ["Python", "ML"]], 1):
            self.post("candidates", json={"full_name":f"Sample {i}", "skills":skills})
            self.post("applications", json={"candidate_id":i, "job_id":1})
        run = self.post("jobs/1/screen").json()
        first, second = run["results"]
        self.assertIsNone(second["rank"])
        self.assertIsNone(second["suitability_score"])
        self.assertEqual(second["provisional_score"], 50)
        self.assertEqual(first["recommendation"]["action"], "request_evidence")
        with patch("app.api.screening.recommendation", side_effect=AssertionError("Already stored")):
            self.assertEqual(self.get("screening-runs/1").json(), run)
        # Older records have category scores but no stored suggestion.
        with self.sessions() as db:
            result = db.query(ScreeningResult).filter_by(application_id=1).one()
            result.matches = [{"status":"category_scores", "category_scores":first["category_scores"]}]
            db.commit()
        self.assertEqual(self.get("screening-runs/1").json()["results"][0]["recommendation"]["action"], "hold")

    def test_auth(self):
        for path in ["jobs", "candidates", "applications/1/resume", "applications/1/resume/pdf",
                     "jobs/1/review", "screening-runs/1", "cache/status"]:
            self.assertEqual(self.get(path).status_code, 401)
        with patch.object(settings, "environment", "production"):
            self.assertEqual(self.post("auth/setup", json=self.credentials).status_code, 403)
        self.setup_account()
        self.assertEqual(self.post("auth/setup", json=self.credentials).status_code, 403)
        self.assertEqual(self.get("jobs").status_code, 200)
        self.assertEqual(self.post("auth/logout", headers={"Origin":"https://example.org"}).status_code, 403)
        token = self.client.cookies.get("shortlist_session")
        self.post("auth/logout")
        self.assertEqual(self.get("jobs", headers={"Cookie": "shortlist_session="+token}).status_code, 401)
        self.assertEqual(self.post("auth/login", json={**self.credentials,"password":"invalid-password"}).status_code, 401)
        self.assertEqual(self.post("auth/login", json=self.credentials).status_code, 200)
        with self.sessions() as db:
            db.query(LoginSession).update({"expires": 1})
            db.commit()
        self.assertEqual(self.get("jobs").status_code, 401)

    def test_upload_and_reuse(self):
        self.setup_account()
        for i in range(2):
            self.post("jobs", json={"title":"Role", "description":"Python developer"})
        data = {"full_name":"Test Candidate", "upload_id":str(uuid4())}
        with patch("app.api.resumes.extract_resume_text",return_value=("resume.pdf","Python SQL")) as parser:
            def upload(job, fields):
                return self.post(f"jobs/{job}/applications/upload", data=fields,
                                 files={"resume":("resume.pdf",b"%PDF-test","application/pdf")})
            first = upload(1, data)
            self.assertEqual(first.status_code, 201)
            self.assertEqual(upload(1, data).json(), first.json())
            parser.return_value = ("renamed.pdf","python  SQL")
            self.assertEqual(upload(1, {"full_name":"Other"}).status_code, 409)
            self.assertEqual(len(self.get("candidates").json()), 1)
            other = upload(2, {"full_name":"Other"})
            self.assertEqual(other.status_code, 201)
            self.assertEqual(self.post("applications",json={"job_id":1,"candidate_id":other.json()["candidate_id"]}).status_code,409)
        decision = self.post("applications/1/decisions", json={"decision":"hold","recruiter_name":"spoof"})
        self.assertEqual(decision.json()["recruiter_name"],"reviewer")
        self.assertEqual(self.get("applications/1/resume/pdf").content,b"%PDF-test")

    def test_interview(self):
        self.setup_account()
        self.post("jobs",json={"title":"Backend", "description":"Build APIs", "required_skills":["SQL"]})
        self.post("candidates",json={"full_name":"Test","skills":["Python"]})
        self.post("applications",json={"job_id":1,"candidate_id":1})
        run = self.post("jobs/1/screen")
        self.assertEqual(run.status_code,201)
        questions = self.post("screening-runs/1/applications/1/questions").json()
        self.assertEqual(questions["source"], "templates")
        self.assertIn("SQL",questions["questions"][0]["question"])
        self.assertEqual(self.post("screening-runs/1/applications/2/questions").status_code,404)
        self.assertEqual(self.get("applications/1/decisions").json(),[])

    def test_cache(self):
        store = fakeredis.FakeRedis()
        self.enterContext(patch.object(llm_cache, "client", return_value=store))
        self.enterContext(patch.object(llm_cache, "_retry_at", 0))
        self.enterContext(patch.object(settings, "redis_url", "redis://localhost"))
        model = MagicMock()
        invoke = model.with_structured_output.return_value.invoke
        invoke.return_value = ScreeningExplanationOutput(selections=[1])
        def call(text):
            return llm_cache.structured_call(model, ScreeningExplanationOutput, text)
        self.assertEqual(call("original"), call("original"))
        self.assertEqual(invoke.call_count, 1)
        key = store.keys()[0]
        self.assertNotIn(b"original",key)
        self.assertTrue(0 < store.ttl(key) <= 900)
        store.expireat(key, 1)
        self.assertFalse(store.exists(key))
        call("original")
        call("changed")
        self.assertEqual(invoke.call_count,3)
        with patch.object(store, "get", side_effect=ConnectionError()):
            self.assertEqual(call("changed").selections,[1])
        self.assertEqual(invoke.call_count,4)

    def test_record_cache_requires_the_same_prompt(self):
        store = fakeredis.FakeRedis()
        self.enterContext(patch.object(llm_cache, "client", return_value=store))
        self.enterContext(patch.object(llm_cache, "_retry_at", 0))
        self.enterContext(patch.object(settings, "redis_url", "redis://localhost"))
        model = MagicMock()
        invoke = model.with_structured_output.return_value.invoke
        invoke.return_value = ScreeningExplanationOutput(selections=[1])
        for prompt in ("a", "a", "b"):
            llm_cache.structured_call(model, ScreeningExplanationOutput, prompt, scope="explanation:1")
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual(store.dbsize(), 1)
        self.assertTrue(llm_cache.invalidate(["explanation:1"]))
        self.assertEqual(store.dbsize(), 0)

    @patch("app.services.interview._get_chat_model", return_value=(MagicMock(), "ready"))
    @patch("app.services.interview.structured_call")
    def test_generated_questions(self, generate, model):
        gap = [{"criterion":"SQL", "status":"missing", "category":"required_skill"}]
        generate.return_value = QuestionDraft(questions=["How would you investigate a slow SQL query?"])
        self.assertEqual(interview_guide([],gap)["source"],"llm")
        generate.return_value = QuestionDraft(questions=["Tell us about Docker?"])
        self.assertEqual(interview_guide([],gap)["source"],"templates")
