import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.agents import screening_workflow as workflow
from app.agents.schemas import JobRequirementsOutput
from app.services.profile_analyzer import analyze_candidate_resume, analyze_job_description
from app.services.resume_retrieval import add_resume_citations
from app.services.scoring import score_candidate, unique_criteria


POSTING = """Full job description
AI Intern: Example Logistics
Location: Delhi
Duration: 6-12 months
What you will do
Build workflows with Zapier and Excel. Use Claude to classify emails.
Must have
Currently pursuing or recently completed a B.Tech / BCA / MCA / B.Sc / M.Sc or a related degree (freshers welcome)
Basic knowledge of Python
Good command of Excel or Google Sheets
Understanding of how APIs and JSON work
Strong problem-solving skills and curiosity to learn
Good communication skills
Good to have
Experience with n8n, Make, Zapier, Power Automate or similar tools
Hands-on experience with prompt writing or an AI API
Basic SQL
Personal or college projects in AI or automation (share a GitHub link or portfolio)
What you will gain
Docker training and a certificate
"""
REQUIRED = ["Python", "Excel or Google Sheets", "API", "JSON", "Problem-solving", "Communication"]
PREFERRED = ["n8n or Make or Zapier or Power Automate or Similar automation tool",
             "Prompt writing or AI API", "SQL", "AI project or Automation project", "GitHub link or Portfolio"]


def score(text, required, preferred=None):
    profile = analyze_candidate_resume(text)
    candidate = SimpleNamespace(skills=profile["skills"], resume_text=text, experience_years=None)
    job = SimpleNamespace(required_skills=required, preferred_skills=preferred, min_experience_years=None)
    return score_candidate(job, candidate, profile["skill_evidence"])


class CriteriaTests(unittest.TestCase):
    def assert_draft(self, draft):
        self.assertEqual(draft["required_skills"], REQUIRED)
        self.assertEqual(draft["preferred_skills"], PREFERRED)
        self.assertEqual(draft["title"], "AI Intern: Example Logistics")
        self.assertIn("BCA", draft["education_requirements"][0]["degrees"])
        self.assertIsNone(draft["min_experience_years"])
        for finding in draft["skill_evidence"]:
            self.assertIn(finding["evidence"][0], POSTING)

    def test_fallback_and_model_failure(self):
        self.assert_draft(analyze_job_description(POSTING))
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", side_effect=ValueError("bad response")):
            with self.assertLogs(workflow.logger, level="WARNING"):
                draft = workflow.analyze_job_posting(POSTING)
            self.assertEqual(draft["analyzer"], "keyword_baseline")
            self.assert_draft(draft)

    def test_model_cannot_split_groups_promote_tools_or_invent_skills(self):
        model = JobRequirementsOutput(required_skills=[
            {"skill":"Zapier", "quote":"Zapier"}, {"skill":"Excel", "quote":"Excel"},
            {"skill":"Google Sheets", "quote":"Google Sheets"}, {"skill":"Docker", "quote":"Docker"},
            {"skill":"AWS", "quote":"Basic SQL"}, {"skill":"Design Portfolio", "quote":"portfolio"},
        ], preferred_skills=[], min_experience_years=6, experience_quote="Duration: 6-12 months")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=model):
            draft = workflow.analyze_job_posting(POSTING)
        self.assertEqual(draft["analyzer"], "llm")
        self.assert_draft(draft)

    def test_new_vocabulary_from_grounded_model_labels(self):
        line = "Experience with dbt or Airflow"
        model = JobRequirementsOutput(required_skills=[], preferred_skills=[
            {"skill":label, "quote":line} for label in ("dbt", "Airflow")
        ], min_experience_years=None, experience_quote="")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=model):
            draft = workflow.analyze_job_posting("Data Analyst\nNice to have\n"+line)
        self.assertEqual(draft["preferred_skills"], ["dbt or Airflow"])

    def test_logical_clauses_and_aliases(self):
        draft = analyze_job_description("**Required Skills:** Python or Java and SQL\n**Preferred Skills:** AWS, Azure or GCP")
        self.assertEqual(draft["required_skills"], ["Python or Java", "SQL"])
        self.assertEqual(draft["preferred_skills"], ["AWS or Azure or Google Cloud"])
        self.assertEqual(unique_criteria(["Excel or Google Sheets", "Google Sheets OR Excel"]), ["Excel or Google Sheets"])
        groups = analyze_job_description("Required: Excel or Google Sheets, Python or Java")
        self.assertEqual(groups["required_skills"], ["Excel or Google Sheets", "Python or Java"])

    def test_model_preference_for_unlabelled_job_text(self):
        line = "Familiarity with Kubernetes is a welcome extra"
        model = JobRequirementsOutput(required_skills=[], preferred_skills=[
            {"skill":"Kubernetes", "quote":line}
        ], min_experience_years=None, experience_quote="")
        with patch.object(workflow, "_get_chat_model", return_value=(object(), "ready")), \
             patch.object(workflow, "structured_call", return_value=model):
            draft = workflow.analyze_job_posting("Developer\nPython is required\n"+line)
        self.assertEqual(draft["preferred_skills"], ["Kubernetes"])
        self.assertEqual(draft["required_skills"], ["Python"])

    def test_best_option_once_with_evidence(self):
        result = score("Excel\nBuilt finance dashboards in Google Sheets.", ["Excel or Google Sheets"])
        self.assertEqual(result["suitability_score"], 100)
        self.assertEqual(len(result["matches"]), 1)
        self.assertEqual(result["matches"][0]["matched_skill"], "Google Sheets")
        self.assertNotIn("Excel", result["evidence"][0]["snippets"])
        self.assertEqual(score("SQL", ["Excel or Google Sheets"])["suitability_score"], 0)
        self.assertEqual(score("Used Workato to route requests.", [PREFERRED[0]])["suitability_score"], 100)

    def test_semantic_evidence_is_directional(self):
        result = score("Implemented a REST endpoint for orders.\nIdentified the root cause of a reporting bug.",
                       ["API", "Problem-solving"], ["AI API", "JSON"])
        self.assertEqual({m["criterion"] for m in result["matches"]}, {"API","Problem-solving"})
        self.assertEqual({g["criterion"] for g in result["gaps"]}, {"AI API","JSON"})
        text = "Used APIs to make charts.\nGitHub\nInterested in automation.\nCourse in machine learning."
        self.assertFalse(score(text, ["Make", "GitHub link or Portfolio", "AI project or Automation project"])["matches"])

    def test_projects_dates_and_education_have_separate_evidence(self):
        text = ("Data Analyst Intern | Example\nJan 2025 – Jun 2025\n"
                "Relevant Projects\nSentiment analysis | NLP\nClassified review text into positive and negative categories.\n"
                "Education\nBachelor of Computer Applications\nCertification\nFeb 2025 – Nov 2025")
        profile = analyze_candidate_resume(text)
        self.assertEqual(profile["education"][0]["degree"], "BCA")
        self.assertEqual([item["months"] for item in profile["internships"]], [6])
        self.assertTrue(profile["internships"][0]["needs_review"])
        self.assertIsNone(profile["experience_years"])
        project = score(text, [PREFERRED[3]])["evidence"][0]
        self.assertEqual(project["matched_skill"], "AI project")
        self.assertEqual(len(project["snippets"]), 2)
        self.assertTrue(all(s in text for s in project["snippets"]))

    def test_pdf_project_bullets_preserve_original_citation_offsets(self):
        title = "Review Sentiment Analysis | Python, NLP"
        action = "Cleaned and preprocessed reviews, then classified the sentiment."
        for marker in ("\x7f", "\uf0b7", "▪", "•", "-"):
            with self.subTest(marker=marker):
                text = f"RELEVANT PROJECTS\n{title}\n {marker} {action}\n {marker} Reviewed trends."
                result = score(text, [], PREFERRED)
                self.assertEqual(result["category_scores"]["preferred_skills"], 20)
                project, = result["evidence"]
                self.assertEqual(project["matched_skill"], "AI project")
                self.assertEqual(project["credit"], 100)
                add_resume_citations(1, text, [project])
                quotes = project["citations"]
                self.assertEqual(len(quotes), 2)
                self.assertTrue(any(title in c["quote"] for c in quotes))
                self.assertTrue(any(action in c["quote"] for c in quotes))
                for c in quotes:
                    self.assertEqual(c["quote"], text[c["start_char"]:c["end_char"]])
                    self.assertNotIn("\x7f", c["quote"])

    def test_pdf_project_title_alone_is_not_a_work_example(self):
        text = "Projects\nSentiment Analysis | NLP\n \x7f Course material only."
        self.assertFalse(score(text, [], PREFERRED)["matches"])
