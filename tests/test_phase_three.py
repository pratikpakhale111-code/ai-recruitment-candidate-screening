"""Offline regression cases for qualification wording, credit and question relevance."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.agents.schemas import SkillEvidence
from app.services.interview import QuestionDraft, interview_guide
from app.services.profile_analyzer import analyze_job_description
from app.services.scoring import score_candidate, unique_criteria


def score(text, required, preferred=(), minimum=None):
    job = SimpleNamespace(required_skills=required, preferred_skills=preferred,
                          min_experience_years=minimum)
    candidate = SimpleNamespace(resume_text=text, experience_years=None, skills=[])
    return score_candidate(job, candidate)


class PhaseThreeTests(unittest.TestCase):
    def test_long_and_short_labels_produce_the_same_rubric(self):
        lines = [
            "Comfort operating in a 0-to-1 setting",
            "Prior experience building autonomous agents",
            "Strong background in predictive modeling on user behavior",
            "Prior experience working in a globally distributed team",
        ]
        text = ("Required:\n5 years of experience\nPython\n" + lines[0] +
                "\nDesired:\n" + "\n".join(lines[1:]) + "\nLocation\nSQL")
        expected = analyze_job_description(text)
        self.assertEqual(expected["required_skills"], ["Python", "0-to-1 development"])
        self.assertEqual(expected["preferred_skills"], [
            "Autonomous Agents", "Predictive modeling on user behavior", "Globally distributed teams"])
        for labels in (lines, ["operating in a 0-to-1 setting", "autonomous agents",
                               "predictive modeling on user behavior", "globally distributed team"]):
            items = [("preferred" if i else "required", SkillEvidence(skill=label, quote=lines[i]))
                     for i, label in enumerate(labels)]
            draft = analyze_job_description(text, items)
            self.assertEqual(draft, expected)
            result = score("Python", draft["required_skills"], draft["preferred_skills"], 5)
            self.assertEqual(result["provisional_score"], 18.8)

    def test_grounded_new_qualification_does_not_need_a_catalog_entry(self):
        line = "Prior experience with demand forecasting"
        item = SkillEvidence(skill=line, quote=line)
        self.assertEqual(analyze_job_description("Desired:\n" + line, [("preferred", item)])[
            "preferred_skills"], ["demand forecasting"])
        self.assertFalse(analyze_job_description("Desired:\nSQL", [("preferred", item)])["required_skills"])
        self.assertEqual(analyze_job_description("Desired:\nSQL", [("preferred", item)])[
            "preferred_skills"], ["SQL"])

    def test_explicit_work_examples_and_credit_risk_aliases(self):
        text = ("I applied software engineering practices to build integration tests.\n"
                "I evaluated LLMs for customer support.\n"
                "Built credit-risk models for loan defaults.")
        result = score(text, ["Software Engineering", "Large Language Models"],
                       ["Domain knowledge in credit risk"])
        self.assertEqual([m["credit"] for m in result["matches"]], [100, 100, 100])
        self.assertEqual(unique_criteria(["Credit Risk", "Domain knowledge in credit risk"]), ["Credit Risk"])
        self.assertEqual(score("Built risk dashboards.", ["Credit Risk"])["matches"], [])
        self.assertEqual(score("Skills: credit risk", ["Credit Risk"])["suitability_score"], 50)

    def test_unrelated_work_and_negations_are_excluded(self):
        for text in ("I applied for a software engineering internship.",
                     "The platform team evaluated LLMs for customer support.",
                     "Our team applied software engineering practices.",
                     "I have not evaluated LLMs.", "LLMs were not evaluated.",
                     "I plan to evaluate LLMs.", "Built models without credit risk data."):
            with self.subTest(text=text):
                self.assertFalse(score(text, ["Software Engineering", "Large Language Models",
                                              "Credit Risk"])["matches"])

    @patch("app.services.interview._get_chat_model", return_value=(object(), "ready"))
    @patch("app.services.interview.structured_call")
    def test_mixed_guide_keeps_only_relevant_questions(self, generate, _):
        gaps = [{"category": "required_skill", "criterion": name, "status": "missing"}
                for name in ("Software Engineering", "PyTorch")]
        generate.return_value = QuestionDraft(questions=[
            "What software engineering practices help maintain a payments service?",
            "How would you test an LLM with PyTorch after fine-tuning?",
        ])
        guide = interview_guide([], gaps, focus="generative AI")
        self.assertEqual(guide["source"], "mixed")
        self.assertEqual([q["source"] for q in guide["questions"]], ["template", "llm"])
        self.assertIn("generative AI", guide["questions"][0]["question"])
        self.assertEqual(guide["questions"][1]["question"], generate.return_value.questions[1])
