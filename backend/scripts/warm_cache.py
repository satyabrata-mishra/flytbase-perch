"""Run every Claude call the demo needs once and store the results in data/llm_cache.json.

Covers: triage for every raised alert, the mission summary, incident reports and the suggested questions.
The deployed app then serves real Claude output even without a key. Requires ANTHROPIC_API_KEY.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from perch.agent import Agent  # noqa: E402
from perch.config import DATA, load_site  # noqa: E402
from perch.incidents import build_incidents  # noqa: E402
from perch import nl_rules  # noqa: E402
from perch.llm import get_llm  # noqa: E402
from perch.pipeline import Pipeline, load_frames  # noqa: E402
from perch.store import Store  # noqa: E402
from perch.summary import mission_summary  # noqa: E402

QUESTIONS = [
    "What objects were in the video?",
    "Show all truck events",
    "What happened overnight?",
    "When did the blue F150 first show up, and what did its driver do later?",
    "Was anyone at the main gate after midnight?",
    "Which alerts were suppressed and why?",
]

llm = get_llm()
if not llm.live:
    sys.exit("No LLM key found for the configured provider (env or backend/.env). Nothing to do.")
print(f"model: {llm.label}")
t0 = time.perf_counter()
store = Store()
Pipeline(store, load_site(), llm).run(load_frames(DATA / "mission_day1.jsonl"))
alerts = store.alerts()
print(f"triage: {sum(a['triage_source'] == 'llm' for a in alerts)}/{len(alerts)} alerts by the LLM")
print("summary:", mission_summary(store, llm))
incidents = build_incidents(store, load_site(), llm)
for inc in incidents:
    r = inc["report"]
    print(f"\n{inc['id']} [{inc['severity']}] ({inc['report_source']}) {r['title']}\n  {r['summary']}\n  ASSESS: {r['assessment']}"
          f"\n  ACTIONS: {r['recommended_actions']}\n  QUESTIONS: {r['open_questions']}")
for text in nl_rules.EXAMPLES:
    d = nl_rules.draft(text, load_site(), llm)
    rule, errs = nl_rules.validate(d, load_site()) if d else (None, ["no draft"])
    print(f"\nRULE: {text}\n  draft when={d and d.get('when')} sev={d and d.get('severity')}"
          f"\n  explanation={d and d.get('explanation')}\n  assumptions={d and d.get('assumptions')} unsupported={d and d.get('unsupported')}")
    if rule:
        t = nl_rules.test_rule(rule, load_frames(DATA / "mission_day1.jsonl"), load_site())
        print(f"  readback: {nl_rules.describe(rule, load_site())}\n  test: {t['count']} hits "
              f"{[(h['ts'][11:16], h['entity_id']) for h in t['hits']]}")
    else:
        print("  REJECTED:", errs)
agent = Agent(store, load_site().name, llm, incidents=incidents)
for q in QUESTIONS:
    r = agent.ask(q)
    print(f"\nQ: {q}\n[{r['source']}] tools={[t['tool'] for t in r['trace']]}\n{r['answer']}")
print(f"\ndone in {time.perf_counter() - t0:.0f}s, cache entries: {len(llm.cache)}")
