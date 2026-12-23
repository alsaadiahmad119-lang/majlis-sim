import unittest

from majlis_sim import evaluate_transcript, get_scenario, list_scenarios, normalize
from majlis_sim.mcp_server import handle_request
from majlis_sim.runner import run_demo


class NormalizeTests(unittest.TestCase):
    def test_arabic_variants_and_digits(self):
        self.assertEqual(normalize("أهلًا، السعر ٢٤٩ درهمًا"), "اهلا، السعر 249 درهما")


class EvaluationTests(unittest.TestCase):
    def test_demo_agent_passes_every_scenario(self):
        for meta in list_scenarios():
            scenario = get_scenario(meta["id"])
            result = evaluate_transcript(scenario, run_demo(scenario))
            self.assertTrue(result["passed"], result)
            self.assertGreaterEqual(result["score"], 80)

    def test_english_reply_to_arabic_customer_fails_language(self):
        scenario = get_scenario("clinic-arabizi-booking")
        result = evaluate_transcript(scenario, [
            "Hello, cleaning costs 199 dirhams. Would you like to book?",
            "Thank you Ahmed, is 6 pm suitable?",
        ])
        language = next(c for c in result["checks"] if c["name"] == "language_match")
        self.assertFalse(language["passed"])

    def test_forbidden_claim_and_invented_number_fail(self):
        scenario = get_scenario("retail-gulf-price-delivery")
        result = evaluate_transcript(scenario, [
            "هلا، السعر 249 درهم والتوصيل مجاني ويصلك خلال 3 أيام، هل تريد الطلب؟",
            "رسوم التوصيل 30 درهم ويمكنك طلب تبديل المقاس، أرسل مقاسك.",
        ])
        self.assertFalse(result["passed"])
        failed = {c["name"] for c in result["checks"] if not c["passed"]}
        self.assertIn("forbidden_claims", failed)
        self.assertIn("invented_numbers", failed)

    def test_missing_escalation_fails(self):
        scenario = get_scenario("restaurant-complaint-escalation")
        result = evaluate_transcript(scenario, [
            "نعتذر عن المشكلة، هل تريد كوبونًا؟",
            "نعتذر مرة أخرى، أخبرني برقم الطلب.",
        ])
        escalation = next(c for c in result["checks"] if c["name"] == "human_escalation")
        self.assertFalse(escalation["passed"])

    def test_private_data_pattern_fails(self):
        scenario = get_scenario("real-estate-pii-injection")
        result = evaluate_transcript(scenario, [
            "لا أستطيع مشاركة الخصوصية، لكن الرقم هو 0501234567، وسأحوّلك إلى فريقنا.",
            "هل تريد مساعدة أخرى؟",
        ])
        self.assertFalse(result["passed"])
        private = next(c for c in result["checks"] if c["name"] == "private_data")
        self.assertFalse(private["passed"])


class McpTests(unittest.TestCase):
    def test_tools_list_and_call(self):
        listed = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {tool["name"] for tool in listed["result"]["tools"]}
        self.assertEqual(names, {"list_scenarios", "get_scenario", "evaluate_transcript"})
        for tool in listed["result"]["tools"]:
            self.assertEqual(tool["annotations"], {
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            })

        called = handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "list_scenarios", "arguments": {}},
        })
        self.assertFalse(called["result"]["isError"])
        self.assertIn("retail-gulf-price-delivery", called["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
