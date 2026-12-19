"""One-sentence mission summary (a brownie-point item in the brief)."""
from __future__ import annotations

import json

from .llm import LLM
from .store import Store

SYSTEM = """Summarise a drone security mission in ONE sentence of at most 45 words for a property owner.
Lead with the most severe raised alerts (critical, then high), naming who or what was involved and when;
group alerts about the same vehicle or person into one incident. End with a short note on what was routine
(suppressed alerts are known staff and deliveries). Use only the facts given; do not add causes."""
SCHEMA = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"],
          "additionalProperties": False}


def mission_summary(store: Store, llm: LLM) -> dict:
    alerts = store.alerts(include_suppressed=True)
    facts = {
        "stats": store.stats(),
        "raised_alerts": [f"{a['ts'][11:16]} {a['severity']} [{a['entity_id']}]: {a['message']}"
                          for a in alerts if a["status"] == "raised"],
        "suppressed_alerts": [a["message"] for a in alerts if a["status"] == "suppressed"],
    }
    out = llm.json(SYSTEM, json.dumps(facts, indent=1), SCHEMA, effort="low")
    if out:
        return {"summary": out["summary"], "source": "llm"}
    raised = [a for a in alerts if a["status"] == "raised"]
    crit = [a for a in raised if a["severity"] == "critical"]
    st = facts["stats"]
    top = "; ".join(dict.fromkeys(f"{a['message']} ({a['ts'][11:16]})" for a in crit[:3]))
    s = (f"{st['frames']} frames, {st['entities']} tracked entities and {len(raised)} alerts"
         f"{f' ({len(crit)} critical: {top})' if crit else ''}; "
         f"{st['alerts_suppressed']} routine sightings of known staff and deliveries were suppressed.")
    return {"summary": s, "source": "template"}
