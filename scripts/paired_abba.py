"""Paired real-model ABBA runs; first warmup is excluded from results."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from dataclasses import asdict
from agent import run_agent
if os.getenv("REQUIRE_REAL_MODEL") != "1" or not (os.getenv("MODEL_PATH") or os.getenv("MODEL_API_KEY")):
    raise SystemExit("Set REQUIRE_REAL_MODEL=1 and MODEL_PATH or MODEL_API_KEY")
warmup = run_agent("v2")  # excluded: model load/JIT/cache warmup
order = ["v1", "v2", "v2", "v1"]
runs = [asdict(run_agent(v)) for v in order]
out = {"warmup_excluded": True, "warmup_verdict": warmup.verdict, "order": order, "runs": runs}
path = os.getenv("PAIRED_OUT", "runs/paired-abba-real.json")
with open(path, "w", encoding="utf-8") as f: json.dump(out, f, ensure_ascii=False, indent=2)
print(json.dumps({"order":order,"verdicts":[r["verdict"] for r in runs],
 "tokens":[(r["input_tokens"],r["output_tokens"]) for r in runs],
 "validation":[r["model_validation"] for r in runs],"out":path},indent=2))
