import json
import os
import unittest
from unittest.mock import Mock, call, patch

from finanalyst_agent import deepseek_adapter, edgar, financial_tools
from finanalyst_agent.assisted_planner import model_prompt, route_request, validate_plan
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.pev_harness import run_assisted_pev_agent
from finanalyst_agent.run_trace import _trace_data
from test_analysis import sec_fixtures
from test_tool_calling import reply


REQUEST = "微软 FY2025 的经营活动真正带回来多少现金？"
PLAN = {"decision": "execute", "company": "MSFT", "fiscal_years": [2025], "metrics": ["operating_cash_flow"],
        "delivery": "answer", "money_unit": "USD", "reconcile": False}


class AssistedPlannerTests(unittest.TestCase):
    def setUp(self):
        submissions, facts = sec_fixtures()
        payloads = {edgar.SUBMISSIONS_URL: submissions, edgar.COMPANY_FACTS_URL: {"facts": {"us-gaap": facts}}}
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=lambda url, _: payloads[url]))
        self.registry = financial_tools.create_financial_tools("private contact")
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "local-test-key"}))
        self.http = self.enterContext(patch.object(deepseek_adapter, "urlopen"))

    def test_routes_standard_conversation_and_scope_without_assistance(self):
        for prompt, route in (("Hi there!", "chat"), ("微软 FY2026 营收", "fast"), ("Apple FY2025 net income", "unsupported"),
                              ("微软 FY2035 营收", "unsupported"), ("微软 FY2025 Q3 营收", "unsupported"),
                              (REQUEST, "assisted")):
            with self.subTest(prompt=prompt):
                self.assertEqual(route_request(prompt)[0], route)

    def test_structured_plan_rejects_unapproved_fields_company_fiscal_year_metrics_and_delivery(self):
        mutations = [{"tool": "analyze_msft"}, {"company": "AAPL"}, {"fiscal_years": [2026]}, {"fiscal_years": [True]},
                     {"metrics": ["unrecognized"]}, {"metrics": ["revenue", "revenue"]}, {"delivery": "excel"},
                     {"reconcile": True}, {"money_unit": "EUR"}, {"decision": "clarify"}]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate_plan(json.dumps({**PLAN, **mutation}), REQUEST)
        with self.assertRaises(ValueError):
            validate_plan(json.dumps(PLAN)[:-1] + ',"company":"MSFT"}', REQUEST)
        self.assertEqual(validate_plan(json.dumps(PLAN), REQUEST).metrics, ("operating_cash_flow",))

    def test_does_not_guess_calendar_year_or_accept_model_decline_with_tool_intent(self):
        ambiguous = "帮我看看微软 2025 那段财务。"
        for years in ([], [2025]):
            with self.subTest(years=years), self.assertRaises(ValueError):
                validate_plan(json.dumps({**PLAN, "fiscal_years": years}), ambiguous)
        declined = dict(decision="clarify", company=None, fiscal_years=[], metrics=[], delivery="answer",
                        money_unit="USD", reconcile=0)
        with self.assertRaises(ValueError):
            validate_plan(json.dumps(declined), REQUEST)

    def test_compact_planning_request_precedes_sec_and_never_contains_financial_payload(self):
        def respond(request, **kwargs):
            self.sec.assert_not_called()
            body = json.loads(request.data)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(body["max_tokens"], 512)
            self.assertEqual(len(body["messages"]), 1)
            self.assertNotIn("tools", body)
            self.assertNotIn("company_facts_url", body["messages"][0]["content"])
            self.assertNotIn("private contact", body["messages"][0]["content"])
            return reply("stop", content=json.dumps(PLAN))

        self.http.side_effect = respond
        result = run_assisted_pev_agent(DeepSeekTextModel(), self.registry, REQUEST)
        self.assertEqual((result.status, result.model_request_count, result.verification.status), ("completed", 1, "verified"))
        self.assertIn("136,162,000,000", result.text)
        self.assertEqual(self.sec.call_args_list, [call(edgar.SUBMISSIONS_URL, "private contact"),
                                                   call(edgar.COMPANY_FACTS_URL, "private contact")])
        trace = json.dumps(_trace_data(result, frozenset({"analyze_msft"}), "private contact", None), ensure_ascii=False)
        self.assertNotIn(REQUEST, trace)
        self.assertNotIn("136162000000", trace)

    def test_schema_failure_and_exhausted_budget_leave_no_tool_side_effects(self):
        self.http.return_value = reply("stop", content=json.dumps({**PLAN, "metrics": ["bad"]}))
        result = run_assisted_pev_agent(DeepSeekTextModel(), self.registry, REQUEST, max_model_requests=1)
        self.assertEqual((result.error, result.model_request_count), ("invalid_research_plan", 1))
        self.http.reset_mock()
        self.http.side_effect = TimeoutError()
        result = run_assisted_pev_agent(DeepSeekTextModel(), self.registry, REQUEST, max_model_requests=1)
        self.assertEqual((result.termination, result.model_request_count), ("model_request_limit", 1))
        self.http.assert_called_once()
        self.sec.assert_not_called()

    def test_exact_fast_path_and_rejected_scope_do_not_request_model(self):
        model = Mock()
        model.model = "test"
        fast = run_assisted_pev_agent(model, self.registry, "微软 FY2026 营收")
        blocked = run_assisted_pev_agent(model, self.registry, "微软 FY2035 营收")
        self.assertEqual((fast.planning["route"], blocked.planning["route"]), ("fast", "unsupported"))
        self.assertEqual(blocked.executions, ())
        model.plan_json.assert_not_called()
        model.next_turn.assert_not_called()

    def test_request_limit_keeps_private_tail_out_of_model_transport(self):
        with self.assertRaises(ValueError):
            model_prompt(REQUEST + "私" * 3000)
        result = run_assisted_pev_agent(DeepSeekTextModel(), self.registry, REQUEST + "私" * 3000)
        self.assertEqual(result.error, "planning_input_limit")
        self.http.assert_not_called()
        self.sec.assert_not_called()
