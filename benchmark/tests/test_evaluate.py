import unittest

from benchmark.evaluate import answer_matches_json, score


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "mode": "live", "repeats": 2,
            "cases": [{"id": "research", "review": {"sources": "Cite each filing.", "facts": "Verify all figures."}}],
        }
        first = {
            "case": "research", "repetition": 1, "run_id": "a", "checks": {"tools": True},
            "elapsed_seconds": 1.0, "model_round_count": 2, "model_request_count": 2,
            "tool_call_count": 1, "sec_request_count": 2, "requests_with_unknown_usage": 0,
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}, "response_models": ["recorded"],
        }
        second = {**first, "repetition": 2, "run_id": "b", "elapsed_seconds": 5.0,
                  "usage": None, "requests_with_unknown_usage": 2}
        self.results = [first, second]

    def test_pending_reviews_suppress_pass_rate_and_unknown_usage_is_not_zero(self):
        result = score(self.manifest, self.results, {
            "a": {"sources": True, "facts": True}, "b": {"sources": True, "facts": None},
        })["overall"]
        self.assertEqual((result["passed"], result["failed"], result["pending_review"]), (1, 0, 1))
        self.assertIsNone(result["pass_rate"])
        self.assertEqual(result["elapsed_seconds"], {"p50": 3.0, "p95_nearest_rank": 5.0})
        self.assertEqual(result["reported_usage_sum"]["total_tokens"], 15)
        self.assertEqual(result["counts"]["requests_with_unknown_usage"], 2)

    def test_failure_dominates_pending_review_and_manual_pass_cannot_rescue_machine_failure(self):
        self.results[1]["checks"] = {"tools": False}
        result = score(self.manifest, self.results, {
            "a": {"sources": False}, "b": {"sources": True, "facts": True},
        })["overall"]
        self.assertEqual((result["failed"], result["pending_review"], result["pass_rate"]), (2, 0, 0))

    def test_review_cannot_change_the_run_matrix_or_bypass_rubric(self):
        with self.assertRaises(ValueError):
            score(self.manifest, self.results[:1], {})
        with self.assertRaises(ValueError):
            score(self.manifest, self.results, {"wrong": {"sources": True}})
        for grades in ({"unexpected": True}, {"sources": 1}, ["sources"]):
            with self.subTest(grades=grades), self.assertRaises(ValueError):
                score(self.manifest, self.results, {"a": grades})

    def test_exact_financial_json_rejects_duplicates_extra_keys_and_wrong_types(self):
        self.assertTrue(answer_matches_json('{"revenue": 1}', {"revenue": 1}))
        for text in ('{"revenue": true}', '{"revenue": 1.0}', '{"revenue": 0, "revenue": 1}',
                     '{"revenue": 1, "other": 2}', '```json\n{"revenue": 1}\n```'):
            with self.subTest(text=text):
                self.assertFalse(answer_matches_json(text, {"revenue": 1}))
