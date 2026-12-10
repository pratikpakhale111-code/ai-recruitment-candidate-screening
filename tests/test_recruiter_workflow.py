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
        self.client = TestClient(app, base_url="http://localhost/api/v1/", client=("127.0.0.1", 1234))
        self.addCleanup(self.client.close)
        self.credentials = {"username": "reviewer", "password": "test-only-secret"}
        self.post = self.client.post
        self.get = self.client.get

    def setup_account(self):
        self.assertEqual(self.post("auth/setup", json=self.credentials).status_code, 201)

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

    @patch("app.services.interview._get_chat_model", return_value=(MagicMock(), "ready"))
    @patch("app.services.interview.structured_call")
    def test_generated_questions(self, generate, model):
        gap = [{"criterion":"SQL", "status":"missing", "category":"required_skill"}]
        generate.return_value = QuestionDraft(questions=["How would you investigate a slow SQL query?"])
        self.assertEqual(interview_guide([],gap)["source"],"llm")
        generate.return_value = QuestionDraft(questions=["Tell us about Docker?"])
        self.assertEqual(interview_guide([],gap)["source"],"templates")
