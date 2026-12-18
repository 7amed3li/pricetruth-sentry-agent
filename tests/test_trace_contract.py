import json, os, sys, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import agent
from agent import ModelResult, run_agent, validate_model_output

class TraceContractTest(unittest.TestCase):
    def setUp(self):
        for k in ("SENTRY_DSN","MODEL_API_KEY","MODEL_PATH","REQUIRE_REAL_MODEL"): os.environ.pop(k,None)
    def test_tools_first_one_model_and_explicit_verdict(self):
        r=run_agent("v2"); ops=[e["op"] for e in r.trace_events]
        self.assertEqual(r.verdict,"stale_detected_and_recovered")
        self.assertEqual((r.model_calls,len(r.initial_mismatches),len(r.recovered_mismatches)),(1,6,6))
        self.assertLess(max(i for i,o in enumerate(ops) if o=="gen_ai.execute_tool"),ops.index("gen_ai.chat"))
        self.assertEqual(ops.count("gen_ai.chat"),1)
    def test_verify_outcomes_version_language(self):
        r=run_agent("v2"); v=[e for e in r.trace_events if e["op"]=="pricetruth.verify_price"]
        self.assertTrue(v); self.assertTrue(all(e["attributes"]["pricetruth.version"]=="v2" for e in v))
        self.assertTrue(all(e["attributes"]["pricetruth.language"] for e in v))
        outcomes={e["attributes"]["pricetruth.check_outcome"] for e in v}
        self.assertIn("rejected_stale",outcomes); self.assertIn("accepted_current",outcomes)
        r1=run_agent("v1"); self.assertIn("accepted_stale",{e["attributes"]["pricetruth.check_outcome"] for e in r1.trace_events if e["op"]=="pricetruth.verify_price"})
    def test_messages_args_results_finish_eval_parentage(self):
        r=run_agent("v2"); root=r.trace_events[0]
        self.assertIn("parts",json.loads(root["attributes"]["gen_ai.input.messages"])[0])
        chat=[e for e in r.trace_events if e["op"]=="gen_ai.chat"][0]
        self.assertEqual(json.loads(chat["attributes"]["gen_ai.response.finish_reasons"]),["stop"])
        self.assertEqual(chat["attributes"]["gen_ai.usage.total_tokens"],r.input_tokens+r.output_tokens)
        self.assertEqual(chat["attributes"]["gen_ai.system_instructions"],agent.SYSTEM_PROMPT)
        self.assertEqual(root["attributes"]["gen_ai.usage.input_tokens"],r.input_tokens)
        self.assertEqual(root["attributes"]["gen_ai.usage.output_tokens"],r.output_tokens)
        self.assertEqual(root["attributes"]["gen_ai.usage.total_tokens"],r.total_tokens)
        self.assertEqual(r.total_tokens,r.input_tokens+r.output_tokens)
        validation=[e for e in r.trace_events if e["op"]=="pricetruth.validate_model_output"][0]
        self.assertEqual((validation["status"],validation["attributes"]["gen_ai.evaluation.score.value"]),("ok",1.0))
        tools=[e for e in r.trace_events if e["op"]=="gen_ai.execute_tool"]
        self.assertTrue(all("gen_ai.tool.call.arguments" in e["attributes"] and "gen_ai.tool.call.result" in e["attributes"] for e in tools))
        ids={e["span_id"] for e in r.trace_events}; self.assertTrue(all(e["parent_span_id"] in ids for e in r.trace_events[1:]))
        self.assertTrue(r.conversation_id and r.trace_id)
    def test_local_model_identity_is_exact(self):
        os.environ["MODEL_PATH"]="/tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf"
        os.environ["MODEL_NAME"]="qwen/qwen3-235b-a22b-2507"; os.environ["MODEL_PROVIDER"]="invented"
        fake=ModelResult('{"verdict":"stale_detected_and_recovered","mismatches":[]}',2,3,agent.LOCAL_MODEL_NAME,agent.LOCAL_PROVIDER_NAME)
        try:
            with patch.object(agent,"call_model",return_value=fake): r=run_agent("v2")
        finally:
            for k in ("MODEL_PATH","MODEL_NAME","MODEL_PROVIDER"): os.environ.pop(k,None)
        chat=[e for e in r.trace_events if e["op"]=="gen_ai.chat"][0]
        self.assertEqual(chat["name"],"chat Qwen2.5-0.5B-Instruct Q4_K_M")
        self.assertEqual(chat["attributes"]["gen_ai.request.model"],"Qwen2.5-0.5B-Instruct Q4_K_M")
        self.assertEqual(chat["attributes"]["gen_ai.response.model"],"Qwen2.5-0.5B-Instruct Q4_K_M")
        self.assertEqual(chat["attributes"]["gen_ai.provider.name"],"llama.cpp")
    def test_hallucination_fails_run(self):
        bad=ModelResult(json.dumps({"verdict":"mismatch","mismatches":[{"locale":"xx","dish":"adana_urfa","expected":725,"shown":690}]}),1,1,"fake","test")
        with patch.object(agent,"call_model",return_value=bad):
            with self.assertRaisesRegex(ValueError,"hallucinated"): run_agent("v1")
        with self.assertRaises(ValueError): validate_model_output('{"verdict":"clean","mismatches":[]}',"mismatch",[])
    def test_error_span_contract(self):
        with patch.object(agent,"call_model",side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError): run_agent("v2")
    def test_each_sentry_run_gets_isolated_real_trace_id(self):
        from sentry_sdk.transport import Transport
        class Capture(Transport):
            def capture_envelope(self,e): pass
            def flush(self,timeout,callback=None): return None
            def kill(self): return None
            def record_lost_event(self,*a,**k): return None
            def is_healthy(self): return True
        os.environ["SENTRY_DSN"]="https://public@example.invalid/1"
        try:
            a=run_agent("v2",sentry_transport=Capture()); b=run_agent("v2",sentry_transport=Capture())
        finally: os.environ.pop("SENTRY_DSN",None)
        self.assertNotEqual(a.trace_id,b.trace_id)
        self.assertEqual(a.trace_events[0]["attributes"]["pricetruth.sentry_trace_id"],a.trace_id)
    def test_envelope_privacy_and_contract(self):
        envelopes=[]
        from sentry_sdk.transport import Transport
        class Capture(Transport):
            def capture_envelope(self,e): envelopes.append(e)
            def flush(self,timeout,callback=None): return None
            def kill(self): return None
            def record_lost_event(self,*a,**k): return None
            def is_healthy(self): return True
        os.environ["SENTRY_DSN"]="https://public@example.invalid/1"
        try: run_agent("v2",sentry_transport=Capture())
        finally: os.environ.pop("SENTRY_DSN",None)
        payload=b"".join(i.payload.get_bytes() for e in envelopes for i in e.items if hasattr(i.payload,"get_bytes"))
        for needle in (b"gen_ai.system_instructions",b"gen_ai.input.messages",b"gen_ai.output.messages",b"gen_ai.tool.call.arguments",b"gen_ai.tool.call.result",b"pricetruth.check_outcome",b"gen_ai.response.finish_reasons"):
            self.assertIn(needle,payload)
        for secret in (b"MODEL_API_KEY",b"Authorization",b"Bearer ",b"public@example.invalid"):
            self.assertNotIn(secret,payload)
if __name__=="__main__": unittest.main()
