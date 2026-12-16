import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.agents import screening_workflow as workflow
from app.agents.schemas import CandidateProfileOutput
from app.services.profile_analyzer import analyze_candidate_resume
from app.services.scoring import score_candidate
from app.services.screening_summary import recommendation


class ScreeningEvidenceTests(unittest.TestCase):
    def test_reporting_profile(self):
        resume = (
            "Skills: planning, problem-solving, teamwork.\n"
            "Used Excel and Python to organize data and communicate findings through charts.\n"
            "Designed a database and executed SQL queries."
        )
        job = dict(
            description="Reporting",
            required_skills=["Python", "Excel", "API", "Problem-solving", "Communication"],
            preferred_skills=["SQL", "n8n", "Make", "Zapier", "Power Automate", "Design Portfolio", "GitHub"],
            min_experience_years=0,
        )
        candidate = dict(application_id=1, candidate_id=1, candidate_name="Example", resume_text=resume)
        with patch.object(workflow, "_get_chat_model", return_value=(None, "offline_test")):
            state = workflow.initial_screening_state(job, [candidate])
            result = workflow.get_screening_workflow().invoke(state)["results"][0]
        self.assertEqual(result["category_scores"], {"required_skills": 70, "preferred_skills": 14.3, "experience": None})
        evidence = {item["criterion"]: item for item in result["evidence"]}
        self.assertEqual(evidence["Problem-solving"]["credit"], 50)
        self.assertEqual(evidence["Communication"]["credit"], 100)
        self.assertIn("communicate findings", evidence["Communication"]["citations"][0]["quote"])
        self.assertEqual([g["criterion"] for g in result["gaps"] if g["category"] == "required_skill"], ["API"])
        self.assertNotIn("experience_years", evidence)
        advice = recommendation(result["matches"], result["gaps"])
        self.assertIn("API", advice["reason"])
        self.assertIn("problem-solving", advice["reason"].lower())
        self.assertNotIn("Communication", advice["reason"])

    def test_model_omissions_do_not_hide_resume_evidence(self):
        resume = "Skills: problem solving.\nCommunicated key results to colleagues."
        empty = CandidateProfileOutput(skills=[], experience_years=None, experience_quote="")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=empty):
            analysis = workflow.analyze_resume_profile(1, resume)
        self.assertEqual(analysis["analyzer"], "llm")
        self.assertCountEqual(analysis["skills"], ["Communication", "Problem-solving"])

    def test_other_teams_negation_and_technical_communication(self):
        for text in ("Two services communicate with a queue.", "The team communicated results to finance.",
                     "I did not communicate findings.", "Collaborated with team members."):
            with self.subTest(text=text):
                self.assertNotIn("Communication", analyze_candidate_resume(text)["skills"])

    def test_no_minimum_excludes_experience_even_when_stated(self):
        job = SimpleNamespace(required_skills=["SQL"], preferred_skills=[], min_experience_years=0)
        for years in (None, 0, 5):
            candidate = SimpleNamespace(skills=["SQL"], resume_text="", experience_years=years, experience_summary=None)
            result = score_candidate(job, candidate)
            self.assertIsNone(result["category_scores"]["experience"])
            self.assertEqual(result["suitability_score"], 50)
            self.assertFalse(result["gaps"])
            self.assertNotIn("experience_years", [item["criterion"] for item in result["matches"]])
