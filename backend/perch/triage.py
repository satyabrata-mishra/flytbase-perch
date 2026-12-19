"""Alert triage: turn a rule hit into an explained, actionable alert.

Two layers:
  evidence   deterministic facts from entity memory, the pattern-of-life baseline and the frame.
             Always shown, so every alert is auditable.
  judgement  headline, reasoning, recommended actions. Written by the LLM from the evidence, with a
             template fallback. The LLM may raise severity but never lower it below the rule's
             level, so a model mistake cannot hide a safety alert.
"""
from __future__ import annotations

import json
from datetime import datetime

from .baseline import Baseline
from .config import Site
from .llm import LLM
from .memory import Entity
from .rules import SEVERITY_ORDER, RuleHit

CUE_TEXT = {
    "lights_off": "headlights off",
    "tampering": "tried the door handle",
    "surveilling": "looking around / through the gate",
    "phone": "using a phone",
    "masked": "face covered",
}

PLAYBOOK = {
    "fire_or_smoke": ["Call the fire brigade and alert the on-site guard now",
                      "Keep the drone on station and stream the incident to the control room",
                      "Check that no one is near the warehouse door"],
    "restricted_access_attempt": ["Dispatch the guard to the warehouse door",
                                  "Switch on floodlights and play the PA warning",
                                  "Keep the drone tracking the person and save the clip as evidence"],
    "perimeter_breach": ["Dispatch the guard to the fence line", "Keep the drone tracking the person",
                         "Inspect the fence for damage once clear"],
    "loitering": ["Hold the drone over the gate with the spotlight on", "Play the PA warning",
                  "Notify the on-call guard; call the police if the person stays"],
    "person_after_hours": ["Check the person against the staff roster", "Send the guard to verify"],
    "vehicle_after_hours": ["Orbit the vehicle to capture the full plate", "Notify the on-call guard"],
    "repeat_vehicle": ["Review the earlier visit's footage for its purpose",
                       "Add the vehicle to the watchlist or allowlist"],
    "vehicle_idle_after_hours": ["Orbit the vehicle and capture the plate", "Send the guard to the loading bay",
                                 "Check whether the loading bay shutters are secure"],
    "new_vehicle": ["Confirm the visitor with the office", "Allowlist the vehicle if it is expected"],
    "drone_low_battery": ["Coverage gap until the drone recharges (about 40 min)",
                          "Ask the guard to cover the perimeter meanwhile"],
}

SYSTEM = """You are Perch, a security analyst agent watching a logistics depot through a docked drone.
A deterministic rule has fired. You are given the rule, the evidence from the agent's memory and the
site's 14-day pattern of life. Write a short, specific triage for the on-call guard.
- Use only the evidence given. Do not invent plates, names, times, causes or events.
- "recent_site_activity" is background from the last 30 minutes. Link this alert to another event only
  if it involves the same entity id or the same zone; never speculate about sabotage, arson or coordination.
- Do not mention drone coverage, battery or allowlisted staff unless the evidence itself does.
- Raise severity above the rule's only for a stated fact in the evidence (e.g. tampering, lights off,
  a repeat visit, a person never seen before at night); otherwise keep the rule's severity.
- Reasoning: 2-3 sentences. Say why this matters *given the history*, not just what the rule says.
- Recommended actions: 2-3 concrete steps, most urgent first.
- Severity: one of info, low, medium, high, critical. Never below the rule's severity."""

SCHEMA = {
    "type": "object",
    "properties": {
        "severity": {"type": "string", "enum": SEVERITY_ORDER},
        "headline": {"type": "string"},
        "reasoning": {"type": "string"},
        "recommended_actions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["severity", "headline", "reasoning", "recommended_actions"],
    "additionalProperties": False,
}


def _t(ts: datetime) -> str:
    return ts.strftime("%H:%M")


def build_evidence(hit: RuleHit, entity: Entity | None, baseline: Baseline, site: Site, now: datetime) -> list[str]:
    ev: list[str] = []
    c = hit.ctx
    if entity:
        today = [s for s in entity.sightings if (now - s.ts).total_seconds() <= 86400]
        first = today[0]
        ev.append(f"{entity.id} first seen today at {_t(first.ts)} ({site.zone_name(first.zone)}); "
                  f"{len(today)} sightings, {entity.visits_within(now)} visit(s) in 24 h.")
        if len(entity.visits) > 1:
            prev = entity.visits[-2]
            ev.append(f"Previous visit {_t(prev.start)}–{_t(prev.end)}.")
        if entity.known_label:
            sched = "inside" if entity.known_in_schedule else "OUTSIDE"
            ev.append(f"Matches allowlist entry '{entity.known_label}', {sched} its usual schedule.")
        elif entity.cls in ("vehicle", "person"):
            ev.append("Not on the property's allowlist.")
        prof = baseline.entity_profile(entity.cls, entity.attrs)
        if prof["days_seen"] == 0 and entity.cls in ("vehicle", "person"):
            ev.append(f"Never seen in the prior {prof['history_days']} days.")
        elif prof["days_seen"]:
            ev.append(f"Seen on {prof['days_seen']} of {prof['history_days']} prior days, usually {prof['usual_hours']}.")
        if c.dwell_min >= 1:
            ev.append(f"In {c.zone_name} for {round(c.dwell_min)} min.")
    if c.cues:
        ev.append("Behaviour: " + ", ".join(CUE_TEXT.get(x, x) for x in c.cues) + ".")
    if entity and entity.cls in ("vehicle", "person") and c.after_hours:
        ctx = baseline.context_for(entity.cls, entity.attrs, now)
        act = ctx.get(f"after_hours_{entity.cls}")
        if act:
            noun = "vehicles" if entity.cls == "vehicle" else "people"
            window = "after 22:00" if c.night else "after hours"
            line = f"Unknown {noun} {window}: {act['nights_with_activity']} of {act['history_days']} prior nights"
            ev.append(line + (f" ({act['examples'][0]})." if act["examples"] else "."))
    if c.battery is not None and hit.rule.id == "drone_low_battery":
        ev.append(f"Battery {c.battery:.0f}% at {_t(now)}; auto return-to-dock triggered.")
    return ev


def _fallback(hit: RuleHit, evidence: list[str]) -> dict:
    why = {
        "repeat_vehicle": "A vehicle coming back the same day is worth checking, especially if the second visit is after hours.",
        "vehicle_after_hours": "No unknown vehicle is expected on site after hours.",
        "vehicle_idle_after_hours": "A vehicle parked with its engine off at the loading bay after hours fits a theft pattern.",
        "restricted_access_attempt": "Someone at a secured entry after hours is the most direct sign of attempted entry.",
        "loitering": "Lingering at an entry point at night is a common sign of reconnaissance before a break-in.",
        "person_after_hours": "Nobody except the night guard is expected on site after hours.",
        "fire_or_smoke": "Smoke next to the warehouse can spread to stored goods within minutes.",
        "drone_low_battery": "While the drone recharges, the site is not watched from the air.",
        "new_vehicle": "A vehicle seen for the first time during business hours is probably a visitor; logged for reference.",
        "perimeter_breach": "A person at the fence line is outside any normal access path.",
    }.get(hit.rule.id, hit.rule.name + ".")
    # lead with the facts that carry the most context: history, behaviour, repeat visits
    ranked = sorted(evidence, key=lambda e: next((i for i, k in enumerate(
        ("Never seen", "prior nights", "Behaviour", "Previous visit", "OUTSIDE", "Battery", "In ")) if k in e), 99))
    facts = " ".join(ranked[:2])
    return {
        "severity": hit.severity,
        "headline": hit.message,
        "reasoning": f"{why} {facts}".strip(),
        "recommended_actions": PLAYBOOK.get(hit.rule.id, ["Review the footage"]),
    }


def triage(hit: RuleHit, evidence: list[str], recent: list[str], llm: LLM) -> tuple[dict, str]:
    """Returns (triage, source) where source is 'llm' or 'template'."""
    user = json.dumps({
        "rule": {"id": hit.rule.id, "name": hit.rule.name, "severity": hit.severity, "category": hit.rule.category},
        "alert": hit.message,
        "time": hit.ctx.ts.strftime("%Y-%m-%d %H:%M"),
        "evidence": evidence,
        "recent_site_activity": recent[-8:],
    }, indent=1)
    out = llm.json(SYSTEM, user, SCHEMA, effort="low")
    if not out:
        return _fallback(hit, evidence), "template"
    floor = SEVERITY_ORDER.index(hit.severity)
    if SEVERITY_ORDER.index(out.get("severity", hit.severity)) < floor:
        out["severity"] = hit.severity  # the LLM may escalate, never de-escalate
    return out, "llm"
