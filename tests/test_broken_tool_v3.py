import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from agent import run_agent

class BrokenToolAndV3Test(unittest.TestCase):
    def setUp(self):
        for k in ("SENTRY_DSN","MODEL_API_KEY","MODEL_PATH","REQUIRE_REAL_MODEL"):
            os.environ.pop(k, None)

    def test_broken_tool_error_span_and_explicit_recovery(self):
        r = run_agent("v3", scenario="broken_tool")
        self.assertEqual(r.verdict, "tool_error_recovered")
        self.assertNotEqual(r.verdict, "clean")
        self.assertEqual(r.mismatches, [])
        self.assertEqual(len(r.tool_errors), 1)
        self.assertEqual(r.tool_calls, len([e for e in r.trace_events if e["op"] == "gen_ai.execute_tool"]))
        self.assertEqual(r.tool_errors[0]["locale"], "ur")
        errors = [e for e in r.trace_events if e["status"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["op"], "gen_ai.execute_tool")
        self.assertEqual(errors[0]["attributes"]["gen_ai.tool.name"], "fetch_locale_page")
        self.assertEqual(errors[0]["attributes"]["error.type"], "ToolUnavailableError")
        # retry succeeded and ur cells graded accepted_current
        ur = [e for e in r.trace_events if e["op"] == "pricetruth.verify_price"
              and e["attributes"]["pricetruth.language"] == "ur"]
        self.assertTrue(ur)
        self.assertTrue(all(e["attributes"]["pricetruth.check_outcome"] == "accepted_current" for e in ur))
        root = r.trace_events[0]
        self.assertEqual(root["attributes"]["pricetruth.verdict"], "tool_error_recovered")
        self.assertEqual(root["attributes"]["pricetruth.tool_error_count"], 1)

    def test_broken_tool_envelope_carries_error(self):
        envelopes = []
        from sentry_sdk.transport import Transport
        class Capture(Transport):
            def capture_envelope(self, e): envelopes.append(e)
            def flush(self, timeout, callback=None): return None
            def kill(self): return None
            def record_lost_event(self, *a, **k): return None
            def is_healthy(self): return True
        os.environ["SENTRY_DSN"] = "https://public@example.invalid/1"
        try:
            r = run_agent("v3", scenario="broken_tool", sentry_transport=Capture())
        finally:
            os.environ.pop("SENTRY_DSN", None)
        self.assertEqual(r.mode, "sentry")
        payload = b"".join(i.payload.get_bytes() for e in envelopes for i in e.items
                            if hasattr(i.payload, "get_bytes"))
        for needle in (b"ToolUnavailableError", b"tool_error_recovered",
                       b"pricetruth.tool_error_count", b"broken_tool"):
            self.assertIn(needle, payload)

    def test_heldout_v3_separates_drift_mismatch_extra_formatting(self):
        r = run_agent("v3", scenario="heldout_v3")
        self.assertEqual(r.verdict, "mismatch")
        got = {(m["locale"], m["dish"], m["expected"], m["shown"]) for m in r.mismatches}
        self.assertEqual(got, {("ru", "serpme_kahvalti", 1350, 1400),
                               ("zh", "phantom_soup", None, 77)})
        # ko old-but-correct = drift only, ur formatting normalized away
        self.assertEqual([d["locale"] for d in r.version_drifts], ["ko"])
        outcomes = {(e["attributes"]["pricetruth.language"], e["attributes"]["pricetruth.dish"]):
                    e["attributes"]["pricetruth.check_outcome"]
                    for e in r.trace_events if e["op"] == "pricetruth.verify_price"}
        self.assertEqual(outcomes[("ko", "vali_kebabi")], "version_drift_only")
        self.assertEqual(outcomes[("ru", "serpme_kahvalti")], "rejected_current")
        self.assertEqual(outcomes[("zh", "phantom_soup")], "rejected_current")
        self.assertEqual(outcomes[("ur", "adana_urfa")], "accepted_current")
        self.assertEqual(r.model_validation, "passed")

    def test_v3_stale_cache_still_recovers(self):
        r = run_agent("v3", scenario="stale_cache")
        self.assertEqual(r.verdict, "stale_detected_and_recovered")
        self.assertEqual(len(r.recovered_mismatches), 6)

if __name__ == "__main__":
    unittest.main()
