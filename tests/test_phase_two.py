"""Regression cases from the screening audit. All data here is fictional."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.agents import screening_workflow as workflow
from app.agents.schemas import CandidateProfileOutput, JobRequirementsOutput
from app.services.interview import QuestionDraft, interview_guide
from app.services.profile_analyzer import analyze_candidate_resume, analyze_job_description
from app.services.scoring import score_candidate, competition_ranks
from app.services.screening_summary import recommendation
from app.services.resume_retrieval import add_resume_citations


def score(text, required, minimum=None, years=None, education=None):
    candidate = SimpleNamespace(resume_text=text, skills=[], experience_years=years, experience_summary=None)
    job = SimpleNamespace(required_skills=required, preferred_skills=[], min_experience_years=minimum,
                          education_requirements=education or [])
    return score_candidate(job, candidate)


class JobExtractionTests(unittest.TestCase):
    def test_source_sections_not_job_title_duties_or_benefits(self):
        text = ("PhD research internship\nResponsibilities\nBuild prototypes in Figma.\n"
                "*Required:\nPhD in computer science\nDeep learning and software engineering with PyTorch\n"
                "Desired:\nPython\nPay Range Transparency\nEveryone can excel.")
        draft = analyze_job_description(text)
        self.assertEqual(len(draft["education_requirements"]), 1)
        self.assertEqual(draft["required_skills"], ["Deep Learning", "Software Engineering", "PyTorch"])
        self.assertEqual(draft["preferred_skills"], ["Python"])

    def test_minimums_and_ranges(self):
        for phrase, expected in [
            ("5+ years applied ML/AI experience", 5), ("2–4 years of relevant experience", 2),
            ("4 to 6 years of accounting experience", 4), ("2+ years in a support role", 2),
            ("**Minimum Experience:** 4 Years\nMust have\nSQL", 4),
            ("At least 3 years building products", 3), ("0-2 years of experience", 0),
            ("5 years of experience preferred", None), ("Internship duration: 2 years", None),
            ("Up to 4 years of professional experience", None),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(analyze_job_description(phrase)["min_experience_years"], expected)

    def test_alternative_stays_intact_even_with_truncated_model_quote(self):
        line = "2+ years of experience as an ML engineer or a PhD in a related field"
        model = JobRequirementsOutput(required_skills=[], preferred_skills=[], min_experience_years=2,
                                      experience_quote="2+ years of experience")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=model):
            draft = workflow.analyze_job_posting("What we look for\n"+line)
        self.assertIsNone(draft["min_experience_years"])
        edu = draft["education_requirements"]
        self.assertEqual(edu[0]["alternative_years"], 2)
        for years, action in [(1, "hold"), (2, "advance")]:
            result = score("Built a Python service.", ["Python"], years=years, education=edu)
            self.assertEqual(recommendation(result["matches"], result["gaps"], result["evidence"])["action"], action)
        for text in ("PhD or 3 years of experience", "3 years or a PhD"):
            self.assertEqual(analyze_job_description(text)["education_requirements"][0]["alternative_years"], 3)
        self.assertEqual(analyze_job_description("2 years of experience and a PhD")["min_experience_years"], 2)

    def test_tools_as_examples_count_once(self):
        draft = analyze_job_description("What we look for\nSpark or Ray\nTools such as pandas, NumPy, XGBoost and Kubeflow")
        self.assertEqual(draft["required_skills"], ["Spark or Ray", "pandas or NumPy or XGBoost or Kubeflow"])
        result = score("Skills: NumPy, XGBoost and Spark", draft["required_skills"])
        self.assertEqual(len(result["matches"]), 2)

    def test_invented_years_rejected(self):
        model = JobRequirementsOutput(required_skills=[], preferred_skills=[], min_experience_years=9,
                                      experience_quote="9 years of work experience")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=model):
            draft = workflow.analyze_job_posting("Required:\n5+ years applied ML/AI experience")
        self.assertEqual(draft["min_experience_years"], 5)


class EvidenceTests(unittest.TestCase):
    def test_negation_and_attribution(self):
        for line in ["Built a SQL pipeline without Python.", "No Python experience.",
                     "I have never used Python.", "I plan to learn Python next year.",
                     "Worked with a team that used Python.", "The job requires Python.",
                     "Python was not used.", "Built SQL reports, not Python scripts.",
                     "The infrastructure team operated Python services."]:
            with self.subTest(line=line):
                result = score(line, ["Python"])
                self.assertEqual(result["suitability_score"], 0)
                self.assertNotEqual(recommendation(result["matches"], result["gaps"])["action"], "advance")
        self.assertEqual(score("Built a SQL pipeline without Python.", ["SQL"])["suitability_score"], 100)

    def test_model_cannot_restore_negation_or_unsupported_skill(self):
        reply = CandidateProfileOutput(skills=[{"skill":"Python","quote":"Python"},
                                               {"skill":"Kotlin","quote":"SQL"}],
                                       experience_years=None, experience_quote="")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=reply):
            profile = workflow.analyze_resume_profile(1, "Built a SQL pipeline without Python.")
        self.assertEqual(profile["analyzer"], "llm")
        self.assertEqual(profile["skills"], ["SQL"])

    def test_citations_do_not_use_denials(self):
        text = "Built a SQL pipeline without Python.\nPython"
        result = score(text, ["Python"])
        add_resume_citations(7, text, result["evidence"])
        self.assertEqual([q["quote"] for q in result["evidence"][0]["citations"]], ["Python"])

    def test_technical_abbreviations_and_units(self):
        skills = analyze_candidate_resume("Worked with ML/DL, PyTorch and LLMs.")["skills"]
        self.assertCountEqual(skills, ["Machine Learning", "Deep Learning", "PyTorch", "Large Language Models"])
        self.assertNotIn("Machine Learning", analyze_candidate_resume("Measured 50 ml of water.")["skills"])
        self.assertNotIn("Ray", analyze_candidate_resume("Reviewed X-ray images.")["skills"])

    def test_match_prototypes_in_context(self):
        design = "Built UI prototypes in Figma."
        self.assertEqual(score(design, ["Machine Learning","Prototyping"])["matches"], [])
        self.assertEqual(len(score(design, ["Figma","Prototyping"])["matches"]), 2)
        self.assertEqual(len(score("Built machine learning prototypes.", ["Machine Learning","Prototyping"])["matches"]), 2)

    def test_no_ranking_bonus_for_omitted_years(self):
        results = [score("Built a Python service.", ["Python"], 5, y) for y in (None, 4, 5)]
        self.assertEqual(results[0]["provisional_score"], 100)
        self.assertIsNone(results[0]["category_scores"]["experience"])
        self.assertEqual([r["suitability_score"] for r in results], [None, 95, 100])
        self.assertEqual(competition_ranks(r["suitability_score"] for r in results), {100:1, 95:2})

    def test_missing_requirements_prompt_a_document_check(self):
        s = score("Design portfolio", ["Java", "Python"])
        self.assertEqual(recommendation(s["matches"], s["gaps"])["action"], "request_evidence")


class InterviewTests(unittest.TestCase):
    @patch("app.services.interview._get_chat_model", return_value=(object(), "ready"))
    @patch("app.services.interview.structured_call")
    def test_validate_each_question_independently(self, generate, _):
        gaps = [dict(category="required_skill", criterion=s, status="missing") for s in ("Communication","SQL")]
        generate.return_value = QuestionDraft(questions=["How would you communicate findings?", "What is MySQL?"])
        guide = interview_guide([], gaps)
        self.assertEqual(guide["source"], "mixed")
        self.assertEqual([q["source"] for q in guide["questions"]], ["llm","template"])
        generate.return_value = QuestionDraft(questions=["How would you communicate findings?", "How would you test SQL?"])
        self.assertEqual(interview_guide([], gaps)["source"], "llm")
