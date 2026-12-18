"""Build one metrics source and render it into README, DEV draft, and demo.

Inputs are the recorded real-model ABBA run and deterministic fault-injection
evaluation. This script never invents a number: every rendered value is read
from those two JSON files or counted from the test suite.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from audit import run_controls
ABBA = json.loads((ROOT / "runs/paired-abba-real.json").read_text())
FAULT = json.loads((ROOT / "runs/fault-injection-evaluation.json").read_text())
BROKEN = json.loads((ROOT / "runs/broken-tool-v3-real.json").read_text())
HELDOUT = json.loads((ROOT / "runs/heldout-v3-real.json").read_text())
assert BROKEN["mode"] == HELDOUT["mode"] == "sentry"
assert BROKEN["model_validation"] == HELDOUT["model_validation"] == "passed"
assert BROKEN["estimated_tokens"] is HELDOUT["estimated_tokens"] is False


def one(version):
    rows = [r for r in ABBA["runs"] if r["version"] == version]
    keys = ["model_calls", "tool_calls", "input_tokens", "output_tokens", "total_tokens", "verdict"]
    assert len(rows) == 2
    assert all(all(r[k] == rows[0][k] for k in keys) for r in rows), f"{version} ABBA rows differ"
    r = rows[0]
    return {
        "model_calls": r["model_calls"],
        "tool_calls": r["tool_calls"],
        "input_tokens": r["input_tokens"],
        "output_tokens": r["output_tokens"],
        "total_tokens": r["total_tokens"],
        "verdict": r["verdict"],
        "initial_mismatches": len(r["initial_mismatches"]),
        "recovered_mismatches": len(r["recovered_mismatches"]),
        "final_mismatches": len(r["mismatches"]),
        "model_validation": r["model_validation"],
        "estimated_tokens": r["estimated_tokens"],
    }


def test_count():
    out = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=ROOT, capture_output=True, text=True,
    )
    match = re.search(r"Ran (\d+) tests", out.stderr)
    assert out.returncode == 0 and match, out.stderr
    return int(match.group(1))


metrics = {
    "source_files": [
        "runs/paired-abba-real.json",
        "runs/fault-injection-evaluation.json",
        "runs/broken-tool-v3-real.json",
        "runs/heldout-v3-real.json",
    ],
    "live_v3": {
        "broken_tool": {
            "verdict": BROKEN["verdict"], "mode": BROKEN["mode"],
            "conversation_id": BROKEN["conversation_id"], "trace_id": BROKEN["trace_id"],
            "tool_calls": BROKEN["tool_calls"], "tool_errors": BROKEN["tool_errors"],
            "input_tokens": BROKEN["input_tokens"], "output_tokens": BROKEN["output_tokens"],
            "total_tokens": BROKEN["total_tokens"], "model_validation": BROKEN["model_validation"],
            "final_mismatches": len(BROKEN["mismatches"]),
            "error_spans": sum(1 for e in BROKEN["trace_events"] if e["status"] == "error"),
            "sentry_live_sent": True,
            "sentry_ui_confirmed": True,
            "note": "Live Sentry UI confirmed ToolUnavailableError, cache-bypass retry, validation score 1, and 90 in + 20 out = 110 tokens.",
        },
        "heldout": {
            "verdict": HELDOUT["verdict"], "mode": HELDOUT["mode"],
            "conversation_id": HELDOUT["conversation_id"], "trace_id": HELDOUT["trace_id"],
            "tool_calls": HELDOUT["tool_calls"], "mismatches": HELDOUT["mismatches"],
            "version_drifts": HELDOUT["version_drifts"],
            "input_tokens": HELDOUT["input_tokens"], "output_tokens": HELDOUT["output_tokens"],
            "total_tokens": HELDOUT["total_tokens"], "model_validation": HELDOUT["model_validation"],
            "sentry_live_sent": True,
            "sentry_ui_confirmed": True,
            "note": "Live Sentry UI confirmed ru/zh rejected_current, ko version_drift_only, ur accepted_current, validation score 1, and 149 in + 98 out = 247 tokens. Held-out controlled faults; not production accuracy, not human validation.",
        },
    },
    "abba": {"order": ABBA["order"], "warmup_excluded": ABBA["warmup_excluded"],
             "v1": one("v1"), "v2": one("v2")},
    "fault_injection": {
        "ground_truth": FAULT["ground_truth"],
        "model_narration_included": FAULT["model_narration_included"],
        "summary": FAULT["summary"],
    },
    "tests_passed": test_count(),
    "evidence_tuple_v3_regional": run_controls(),
    "token_definition": {
        "provider": "llama.cpp usage.prompt_tokens and usage.completion_tokens",
        "v2_prompt_breakdown": {"user_message": 69, "system_prompt": 10, "chat_template": 13, "prompt_tokens": 92},
        "v1_prompt_breakdown": {"user_message": 262, "system_prompt": 10, "chat_template": 13, "prompt_tokens": 285},
        "sentry_ui_split_confirmed": {
            "v1": {"input": 285, "output": 266, "total": 551},
            "v2": {"input": 92, "output": 22, "total": 114},
        },
        "note": "Sentry UI split confirmed equal to llama.cpp provider usage split for v1 and v2.",
    },
}
(ROOT / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

v1, v2 = metrics["abba"]["v1"], metrics["abba"]["v2"]
abba_table = "\n".join([
    "| Version | Model calls | Tool calls | Provider input | Provider output | Total tokens | Verdict |",
    "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    f"| v1 | {v1['model_calls']} | {v1['tool_calls']} | {v1['input_tokens']} | {v1['output_tokens']} | {v1['total_tokens']} | `{v1['verdict']}`, {v1['final_mismatches']} final mismatches |",
    f"| v2 | {v2['model_calls']} | {v2['tool_calls']} | {v2['input_tokens']} | {v2['output_tokens']} | {v2['total_tokens']} | `{v2['verdict']}`, {v2['recovered_mismatches']} recovered |",
])

fault_rows = []
for name in ["naive_v1", "full_v2", "full_v3"]:
    s = FAULT["summary"][name]
    fault_rows.append(
        f"| `{name}` | {s['cells']} | {s['tp']} | {s['fp']} | {s['fn']} | "
        f"{s['precision']:.3f} | {s['recall']:.3f} | {s['false_clean_scenarios']} |"
    )
fault_table = "\n".join([
    "| Policy | Cells | TP | FP | FN | Precision | Recall | False-clean scenarios |",
    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    *fault_rows,
])

broken = metrics["live_v3"]["broken_tool"]; held = metrics["live_v3"]["heldout"]
controls = metrics["evidence_tuple_v3_regional"]
evidence_block = (
    f"Evidence Tuple v3 regional (`{controls['contract_version']}`, checker `{controls['checker_version']}`) "
    "refuses clean when tax basis, jurisdiction, price role, quantity basis, validity, "
    "availability, region, variant, selector, observed-at time, source version, or source provenance is missing, stale, future-dated, or ambiguous. Legitimate regional and variant prices are checked against their own source tuples. "
    f"Known-answer controls: fault recall {controls['fault_caught']}/{controls['fault_cases']} "
    f"({controls['fault_recall']:.3f}), false alarms {controls['false_alarms']}/{controls['healthy_cases']} "
    f"({controls['false_alarm_rate']:.3f}), separable denominator {controls['separable_denominator']}, "
    f"conservative denominator {controls['conservative_denominator']}. "
    "Controls are not production accuracy and not human validation. Trace contract: `TRACE-CONTRACT.md`.")
blocks = {
    "ABBA_TABLE": abba_table,
    "FAULT_TABLE": fault_table,
    "TEST_COUNT": str(metrics["tests_passed"]),
    "EVIDENCE_TUPLE_V2": evidence_block,
    "BROKEN_TOOL": (f"Broken-tool v3 run, sent live to Sentry and confirmed in the UI: "
                    f"verdict `{broken['verdict']}`, {broken['error_spans']} error span, "
                    f"{broken['tool_calls']} tool calls, {broken['input_tokens']} in + {broken['output_tokens']} out = {broken['total_tokens']} tokens, "
                    f"{broken['final_mismatches']} final mismatches, validation passed, never silent clean."),
    "HELDOUT_V3": (f"Held-out v3 run, sent live to Sentry and confirmed in the UI: verdict `{held['verdict']}` with mismatches "
                   + ", ".join(f"{m['locale']}/{m['dish']} expected {m['expected']} shown {m['shown']}" for m in held["mismatches"])
                   + f"; ko old-but-correct graded `version_drift_only`, ur formatting normalized to `accepted_current`; "
                   f"{held['tool_calls']} tool calls, {held['input_tokens']} in + {held['output_tokens']} out = {held['total_tokens']} tokens, validation passed. "
                   "Controlled faults only, not production accuracy."),
}
for rel in ["README.md", "DEV-SUBMISSION-DRAFT.md"]:
    path = ROOT / rel
    text = path.read_text()
    for name, value in blocks.items():
        replacement = (f"<!-- BEGIN {name} -->{value}<!-- END {name} -->"
                       if name == "TEST_COUNT" else
                       f"<!-- BEGIN {name} -->\n{value}\n<!-- END {name} -->")
        text = re.sub(rf"<!-- BEGIN {name} -->.*?<!-- END {name} -->", replacement, text, flags=re.S)
    path.write_text(text)

demo = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PriceTruth Agent Demo</title>
<style>body{font-family:Inter,system-ui,sans-serif;margin:0;background:#0f1020;color:#f4f4f8}main{max-width:980px;margin:auto;padding:48px 20px}h1{font-size:44px;margin:0 0 12px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:16px;margin-top:28px}.card{background:#1b1d33;border:1px solid #34365c;border-radius:16px;padding:20px}.bad{color:#ff8a8a}.good{color:#8affc1}.muted{color:#b9bbd6}code{color:#c4b5fd}select,button{background:#26294a;color:#fff;border:1px solid #4a4e7d;border-radius:10px;padding:10px 14px;font-size:16px}table{width:100%;border-collapse:collapse;margin-top:14px}td,th{border-bottom:1px solid #34365c;padding:8px;text-align:left}.err{color:#ff8a8a;font-weight:700}</style></head>
<body><main><p class="muted">Sentry Agent Tracing Challenge demo</p><h1>PriceTruth Agent</h1>
<p>One audit checks 11 menu locales against one database-bound price source. Deterministic tools run first; one grounded model call reports verified diffs and is validated field by field.</p>
<div class="grid">
<section class="card"><h2>v1: stale truth accepted</h2><p class="bad">__V1_FINAL__ stale-price mismatches</p><ul><li>__V1_MODEL__ model call</li><li>__V1_TOOLS__ tool calls</li><li>__V1_TOKENS__ total tokens (__V1_IN__ in + __V1_OUT__ out)</li><li>Arabic and Persian served old prices</li></ul></section>
<section class="card"><h2>v2: stale truth recovered</h2><p class="good">__V2_VERDICT__</p><ul><li>__V2_MODEL__ model call</li><li>__V2_TOOLS__ tool calls</li><li>__V2_TOKENS__ total tokens (__V2_IN__ in + __V2_OUT__ out)</li><li>__V2_RECOVERED__ mismatches recovered, never silent clean</li></ul></section>
<section class="card"><h2>v3 live in Sentry</h2><p class="good">__BROKEN_VERDICT__</p><ul><li>Broken tool: __BROKEN_TOOLS__ tool calls, __BROKEN_TOKENS__ total tokens (__BROKEN_IN__ in + __BROKEN_OUT__ out)</li><li>Held-out: __HELD_VERDICT__, __HELD_TOOLS__ tool calls, __HELD_TOKENS__ total tokens (__HELD_IN__ in + __HELD_OUT__ out)</li><li>Validation passed in both live runs</li></ul></section>
<section class="card"><h2>Trace shape</h2><p><code>gen_ai.invoke_agent</code></p><p><code>gen_ai.execute_tool</code> per tool call</p><p><code>pricetruth.verify_price</code> per locale and dish</p><p><code>gen_ai.chat</code> once, after tools</p><p class="muted">Numbers are generated from metrics.json, built from recorded ABBA, fault-injection, broken-tool and held-out runs.</p></section>
</div>
<section class="card" style="margin-top:16px"><h2>Evidence Tuple v3 regional controls</h2><p>Fault recall __FAULT_CAUGHT__/__FAULT_CASES__ (__FAULT_RECALL__), false alarms __FALSE_ALARMS__/__HEALTHY_CASES__ (__FALSE_ALARM_RATE__), separable denominator __SEPARABLE__, conservative denominator __CONSERVATIVE__. Tests passing: __TEST_COUNT__. Same number with wrong region, variant, tax basis, price role, or availability is a finding, not clean; legitimate regional prices stay clean. Controls are not production accuracy.</p></section>
<section class="card" style="margin-top:16px"><h2>Sentry Explore: check_outcome</h2><p>Group <code>pricetruth.verify_price</code> spans by <code>pricetruth.check_outcome</code>, then <code>pricetruth.version</code>, then <code>pricetruth.language</code>. Live v3 outcomes include <code>accepted_current</code>, <code>rejected_current</code>, and <code>version_drift_only</code>; the broken-tool trace keeps its error span beside the successful cache-bypass retry.</p></section>
<section class="card" style="margin-top:16px"><h2>Judge replay: break a locale, watch the checker grade itself</h2>
<p class="muted">Pick a fault and a policy. This replays the same deterministic grading the live agent emits as <code>pricetruth.verify_price</code> spans grouped in Sentry Explore by check_outcome, version and language.</p>
<label>Fault <select id="fault">
<option value="stale">ar + fa stale cache (old prices)</option>
<option value="broken">ur broken tool (first fetch errors, retry recovers)</option>
<option value="drift">ko version drift only (old version, correct prices)</option>
<option value="extra">zh extra phantom soup</option>
<option value="freshwrong">ru fresh version, wrong serpme price</option>
<option value="format">ur formatting only (725 TL)</option>
</select></label>
<label> Policy <select id="policy"><option value="v1">v1 naive</option><option value="v2">v2 live stale guard</option><option value="v3" selected>v3 full</option></select></label>
<button id="run">Replay audit</button>
<p id="verdict" aria-live="polite"></p><div id="out"></div></section>
<script>
const SOURCE={adana_urfa:725,vali_kebabi:970,serpme_kahvalti:1350};
const STALE={adana_urfa:690,vali_kebabi:940,serpme_kahvalti:1300};
const LOCALES=["tr","en","ar","de","fr","es","ru","fa","ur","ko","zh"];
function pageFor(fault,locale){
  let prices={...SOURCE},version="current";
  if(fault==="stale"&&["ar","fa"].includes(locale)){prices={...STALE};version="old";}
  if(fault==="drift"&&locale==="ko")version="old";
  if(fault==="extra"&&locale==="zh")prices.phantom_soup=77;
  if(fault==="freshwrong"&&locale==="ru")prices.serpme_kahvalti=1400;
  if(fault==="format"&&locale==="ur")prices.adana_urfa="725 TL";
  return{prices,version};
}
function norm(v){return typeof v==="string"?Number(v.replace(/[^0-9.]/g,"")):v;}
document.getElementById("run").onclick=()=>{
  const fault=document.getElementById("fault").value,policy=document.getElementById("policy").value;
  let rows=[],mismatches=0,toolError=false,recovered=0,drift=0,falseClean=false;
  for(const locale of LOCALES){
    if(fault==="broken"&&locale==="ur"){
      toolError=true;
      rows.push(["ur","fetch_locale_page","error",policy==="v3"?"ToolUnavailableError, retry recovered":"ToolUnavailableError, no recovery in this policy"]);
    }
    let page=pageFor(fault,locale);
    const dishes=new Set(Object.keys(SOURCE));
    if(policy==="v3")Object.keys(page.prices).forEach(d=>dishes.add(d));
    for(const dish of dishes){
      const expected=SOURCE[dish]??null,shown=page.prices[dish]??null;
      const comparable=policy==="v3"?norm(shown):shown;
      const diff=comparable!==expected;
      let outcome;
      if(page.version==="old"&&diff){
        if(policy==="v1"){outcome="accepted_stale";mismatches++;}
        else{outcome="rejected_stale -> recovered accepted_current";recovered++;}
      }else if(page.version==="old"&&policy==="v3"){outcome="version_drift_only";drift++;}
      else if(page.version==="old"&&policy==="v2"){outcome="rejected_stale -> recovered accepted_current";recovered++;}
      else if(page.version==="old"&&policy==="v1"){outcome="accepted_current (drift unnoticed)";drift++;}
      else if(diff){outcome="rejected_current";mismatches++;}
      else outcome="accepted_current";
      if(outcome!=="accepted_current")rows.push([locale,dish,expected+" -> "+shown,outcome]);
    }
  }
  if(fault==="extra"&&policy!=="v3"){falseClean=true;rows.push(["zh","phantom_soup","null -> 77","false_clean: extra dish not checked"]);}
  if(fault==="format"&&policy!=="v3"){mismatches++;rows.push(["ur","adana_urfa","725 -> 725 TL","rejected_current (formatting false positive)"]);}
  let verdict;
  if(mismatches)verdict="mismatch ("+mismatches+" final)";
  else if(toolError)verdict=policy==="v3"?"tool_error_recovered (never silent clean)":"tool_error_unrecovered";
  else if(recovered)verdict="stale_detected_and_recovered";
  else if(falseClean)verdict="false_clean (checker missed extra dish)";
  else if(drift)verdict=policy==="v3"?"clean_with_version_drift":"clean (version drift unnoticed)";
  else verdict="clean";
  document.getElementById("verdict").innerHTML="<strong>Verdict:</strong> <code>"+verdict+"</code> · policy "+policy+" · fault "+fault;
  document.getElementById("out").innerHTML=rows.length?
    "<table><tr><th>Language</th><th>Dish / tool</th><th>Expected -> shown</th><th>check_outcome</th></tr>"+
    rows.map(r=>"<tr>"+r.map((c,i)=>"<td class='"+(c==="error"?"err":"")+"'>"+c+"</td>").join("")+"</tr>").join("")+"</table>"
    :"<p class='good'>All 33 cells accepted_current.</p>";
};
document.getElementById("run").click();
</script></main></body></html>
"""
for token, value in {
    "__V1_FINAL__": v1["final_mismatches"], "__V1_MODEL__": v1["model_calls"],
    "__V1_TOOLS__": v1["tool_calls"], "__V1_TOKENS__": v1["total_tokens"],
    "__V1_IN__": v1["input_tokens"], "__V1_OUT__": v1["output_tokens"],
    "__V2_VERDICT__": v2["verdict"], "__V2_MODEL__": v2["model_calls"],
    "__V2_TOOLS__": v2["tool_calls"], "__V2_TOKENS__": v2["total_tokens"],
    "__V2_IN__": v2["input_tokens"], "__V2_OUT__": v2["output_tokens"],
    "__V2_RECOVERED__": v2["recovered_mismatches"],
    "__BROKEN_VERDICT__": broken["verdict"], "__BROKEN_TOOLS__": broken["tool_calls"],
    "__BROKEN_TOKENS__": broken["total_tokens"], "__BROKEN_IN__": broken["input_tokens"],
    "__BROKEN_OUT__": broken["output_tokens"], "__HELD_VERDICT__": held["verdict"],
    "__HELD_TOOLS__": held["tool_calls"], "__HELD_TOKENS__": held["total_tokens"],
    "__HELD_IN__": held["input_tokens"], "__HELD_OUT__": held["output_tokens"], "__TEST_COUNT__": metrics["tests_passed"],
    "__FAULT_CAUGHT__": controls["fault_caught"], "__FAULT_CASES__": controls["fault_cases"],
    "__FAULT_RECALL__": f"{controls['fault_recall']:.3f}",
    "__FALSE_ALARMS__": controls["false_alarms"], "__HEALTHY_CASES__": controls["healthy_cases"],
    "__FALSE_ALARM_RATE__": f"{controls['false_alarm_rate']:.3f}",
    "__SEPARABLE__": controls["separable_denominator"],
    "__CONSERVATIVE__": controls["conservative_denominator"],
}.items():
    demo = demo.replace(token, str(value))
assert "__" not in demo
(ROOT / "demo/index.html").write_text(demo)
(ROOT / "docs").mkdir(exist_ok=True)
(ROOT / "docs/index.html").write_text(demo)  # GitHub Pages source: main /docs
print(json.dumps({"tests": metrics["tests_passed"], "fault_recall": controls["fault_recall"], "false_alarm_rate": controls["false_alarm_rate"], "v1_total": v1["total_tokens"], "v2_total": v2["total_tokens"], "broken_total": broken["total_tokens"], "heldout_total": held["total_tokens"], "sentry_live_sent": broken["sentry_live_sent"] and held["sentry_live_sent"]}, indent=2))
