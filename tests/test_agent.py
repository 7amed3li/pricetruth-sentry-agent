import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from agent import run_agent  # noqa: E402


class PriceTruthTest(unittest.TestCase):
    def setUp(self):
        os.environ.pop("SENTRY_DSN", None)
        os.environ.pop("MODEL_API_KEY", None)

    def test_v1_exposes_stale_locales_and_repeated_source_fetches(self):
        report = run_agent("v1")
        self.assertEqual(report.verdict, "mismatch")
        self.assertEqual(len(report.mismatches), 6)
        source_fetches = [e for e in report.trace_events if e["name"].endswith("fetch_price_source")]
        self.assertEqual(len(source_fetches), 11)

    def test_v2_is_clean_and_fetches_source_once(self):
        report = run_agent("v2")
        self.assertEqual(report.verdict, "stale_detected_and_recovered")
        self.assertEqual(report.mismatches, [])
        source_fetches = [e for e in report.trace_events if e["name"].endswith("fetch_price_source")]
        self.assertEqual(len(source_fetches), 1)
        self.assertLess(report.input_tokens, run_agent("v1").input_tokens)

    def test_trace_shape_has_agent_model_and_tool_spans(self):
        report = run_agent("v2")
        ops = {event["op"] for event in report.trace_events}
        self.assertEqual(ops, {"gen_ai.invoke_agent", "gen_ai.chat", "gen_ai.execute_tool", "pricetruth.verify_price", "pricetruth.validate_model_output"})


if __name__ == "__main__":
    unittest.main()

class SentryEnvelopeTest(unittest.TestCase):
    def test_sentry_transport_receives_genai_transaction(self):
        envelopes = []

        from sentry_sdk.transport import Transport

        class CaptureTransport(Transport):
            def capture_envelope(self, envelope):
                envelopes.append(envelope)

            def flush(self, timeout, callback=None):
                return None

            def kill(self):
                return None

            def record_lost_event(self, *args, **kwargs):
                return None

            def is_healthy(self):
                return True

        os.environ["SENTRY_DSN"] = "https://public@example.invalid/1"
        try:
            report = run_agent("v2", sentry_transport=CaptureTransport())
        finally:
            os.environ.pop("SENTRY_DSN", None)
        self.assertEqual(report.mode, "sentry")
        self.assertTrue(envelopes)
        payload = b"".join(
            item.payload.get_bytes() if hasattr(item.payload, "get_bytes") else b""
            for envelope in envelopes
            for item in envelope.items
        )
        self.assertIn(b"gen_ai.invoke_agent", payload)
        self.assertIn(b"gen_ai.chat", payload)
        self.assertIn(b"gen_ai.execute_tool", payload)
        self.assertIn(b"gen_ai.usage.input_tokens", payload)
