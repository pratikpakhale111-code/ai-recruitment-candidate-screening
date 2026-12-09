import unittest

from app.services.screening_summary import recommendation, screening_summary


class ReviewTests(unittest.TestCase):
    skill = dict(category="required_skill", criterion="SQL", status="matched", evidence_level="demonstrated")
    experience = dict(category="experience", criterion="experience_years", required_years=3)

    def test_preferred_gap_is_an_interview_topic(self):
        matches = [self.skill, dict(self.experience, candidate_years=3, status="meets")]
        gaps = [dict(category="preferred_skill", criterion="AWS", status="missing")]
        advice = recommendation(matches, gaps)
        self.assertEqual(advice["action"], "advance")
        self.assertIn("AWS", advice["follow_up"])

    def test_unknown_experience_calls_for_verification(self):
        gaps = [dict(self.experience, status="unknown")]
        advice = recommendation([self.skill], gaps)
        self.assertEqual(advice["action"], "hold")
        self.assertIn("employment dates", advice["follow_up"])

    def test_explicit_shortfall_needs_confirmation(self):
        below = dict(self.experience, status="below", candidate_years=1)
        for matches, gaps in [([self.skill], [below]), ([self.skill, below], [])]:
            advice = recommendation(matches, gaps)
            self.assertEqual(advice["action"], "reject")
            self.assertIn("Verify", advice["follow_up"])

    def test_limited_or_absent_evidence(self):
        for level in ["listed", "practical", None]:
            skill = dict(self.skill, evidence_level=level)
            self.assertEqual(recommendation([skill], [])["action"], "hold")
            self.assertNotIn("documented experience", screening_summary([skill], [], []))
        self.assertEqual(recommendation([], [])["action"], "hold")
        gap = dict(self.skill, status="missing")
        self.assertEqual(recommendation([], [gap])["action"], "hold")

    def test_no_experience_minimum(self):
        gap = dict(self.experience, required_years=0, status="unknown")
        self.assertEqual(recommendation([self.skill], [gap])["action"], "advance")

    def test_summary_distinguishes_listed_skills_from_work_examples(self):
        listed = dict(self.skill, criterion="AWS", evidence_level="listed")
        evidence = [dict(self.skill, citations=[{"quote": "Built a SQL report for finance."}])]
        summary = screening_summary([self.skill, listed], [], evidence)
        self.assertIn("built a SQL report for finance", summary)
        self.assertIn("lists AWS", summary)
