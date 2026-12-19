"""Rules in plain English: the operator writes a sentence, the LLM drafts a rule, the code checks it.

    "Alert me if a vehicle stays at the loading bay over 5 minutes after 9 pm"
      -> LLM drafts {cls: [vehicle], zone: [loading_bay], min_dwell_min: 5, time_between: ["21:00", "06:00"]}
      -> validate(): every key and value checked against the engine's vocabulary (no free-form code runs)
      -> describe(): the rule read back in plain English FROM THE RULE, not from the LLM, so the operator
         sees exactly what will be checked
      -> test_rule(): replay today's mission with only this rule: which frames would it have fired on?

The LLM never decides whether an alert fires. It only translates; the deterministic engine evaluates.
"""
from __future__ import annotations

import re

from .config import Site
from .llm import LLM
from .perception import ACTIONS, ANIMALS, CUES, TYPES
from .rules import SEVERITY_ORDER, Rule, RulesEngine
from .store import Store

# Shown as one-click examples in the dashboard (keep in sync with RulesView.tsx); their drafts are cached.
EXAMPLES = [
    "Alert me if any vehicle stays at the loading bay for more than 5 minutes after 9 pm",
    "Warn me when anyone in a hoodie is on site at night",
    "Tell me whenever an animal goes near the fence or the substation",
]

CLASSES = ["vehicle", "person", "animal", "hazard"]
OBJECT_TYPES = sorted(set(TYPES.values()) | ANIMALS | {"smoke", "fire"})
ACTION_NAMES = [a for a, _ in ACTIONS] + ["present"]
COLORS = ["blue", "white", "silver", "grey", "black", "red", "green", "yellow", "brown", "dark", "orange"]
PLACEHOLDERS = {"subject", "zone", "dwell", "visits", "battery"}
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def vocabulary(site: Site) -> dict:
    return {
        "cls": CLASSES, "type": OBJECT_TYPES, "zone": list(site.zones), "zone_kind": sorted({z.kind for z in site.zones.values()}),
        "action": ACTION_NAMES, "cue_any": sorted(CUES), "color": COLORS,
    }


SYSTEM = """You translate a security operator's request into ONE alert rule for a drone security agent.
Reply with JSON only. The rule is evaluated by a deterministic engine on every detection; all "when"
conditions must hold. Use ONLY these condition keys and values:

  cls          list of {cls}
  type         list of {type}
  zone         list of {zone}        (zone ids; site zones: {zone_names})
  zone_kind    list of {zone_kind}
  action       list of {action}
  cue_any      list of {cue_any}      (behaviour cues seen in the frame)
  color        list of {color}
  attire_any   list of clothing words, e.g. ["hoodie"], ["hi-vis", "vest"]
  time_between ["HH:MM", "HH:MM"] 24 h local time; may cross midnight, e.g. ["21:00", "06:00"]
  after_hours  true/false (site business hours are {business})
  night        true/false (22:00-05:30)
  new_entity   true/false (first time this object is seen today)
  known        true/false (matches the property's allowlist of staff, deliveries and guards)
  min_dwell_min      number: minutes the object has stayed in its current zone
  min_visits_24h     number: separate visits in the last 24 h
  max_secs_after_other_entry  number: another vehicle/person came through the same entry this many seconds earlier

Other fields:
  id: short snake_case; name: short title; category: security | safety | operations
  severity: {severities}. Pick it from the operator's words; default "high" for security after dark, else "medium".
  scope: "entity" (cooldown per object, usual), "zone" or "global"; cooldown_min: minutes, usually 15-30
  message: alert text using placeholders {{subject}} {{zone}} {{dwell}} {{visits}}, e.g. "{{subject}} at {{zone}} for {{dwell}} min"
  explanation: one sentence restating the rule in plain English
  assumptions: list of the interpretations you had to make (e.g. "'9 pm' read as 21:00 until 06:00")
  unsupported: list of parts of the request these conditions cannot express (empty if none)
Rules:
- Values inside one list are alternatives (OR): "the fence or the substation" is zone: ["north_fence", "substation"].
  Different keys must ALL hold (AND).
- "after 9 pm" / "at night after X" with no end time means until the end of the night: ["21:00", "06:00"].
- Use the fewest conditions that capture the request. Never invent condition keys or values.
- "anyone"/"someone" means cls person; "anything"/"any object" means omit cls only if the request truly covers all.
- "stays", "for more than N minutes", "idle" mean min_dwell_min. "near the fence" means zone_kind perimeter.
- Do not add after_hours or known unless the request implies them ("unknown", "strangers", "not staff" mean known=false)."""

SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"}, "name": {"type": "string"},
        "category": {"type": "string", "enum": ["security", "safety", "operations"]},
        "severity": {"type": "string", "enum": SEVERITY_ORDER},
        "when": {"type": "object"},
        "scope": {"type": "string", "enum": ["entity", "zone", "global"]},
        "cooldown_min": {"type": "number"},
        "message": {"type": "string"},
        "explanation": {"type": "string"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "unsupported": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["id", "name", "category", "severity", "when", "scope", "cooldown_min", "message",
                 "explanation", "assumptions", "unsupported"],
}

LIST_KEYS = {"cls", "type", "zone", "zone_kind", "action", "cue_any", "color", "attire_any"}
BOOL_KEYS = {"after_hours", "night", "new_entity", "known"}
NUM_KEYS = {"min_dwell_min": (0, 24 * 60), "min_visits_24h": (1, 50), "battery_below": (1, 100),
            "max_secs_after_other_entry": (1, 3600)}


def draft(text: str, site: Site, llm: LLM) -> dict | None:
    voc = vocabulary(site)
    system = SYSTEM.format(**{k: ", ".join(v) for k, v in voc.items()},
                           zone_names=", ".join(f"{z.id}={z.name}" for z in site.zones.values()),
                           business=f"{site.business_start:%H:%M}-{site.business_end:%H:%M}",
                           severities=", ".join(SEVERITY_ORDER))
    return llm.json(system, text.strip(), SCHEMA)


def validate(d: dict, site: Site) -> tuple[Rule | None, list[str]]:
    """Strict check of an LLM draft. Returns the Rule, or None and the list of problems."""
    voc, errs = vocabulary(site), []
    when = d.get("when")
    if not isinstance(when, dict) or not when:
        return None, ["The rule has no conditions."]
    clean = {}
    for k, v in when.items():
        if v is None:
            continue
        if k in LIST_KEYS:
            vals = v if isinstance(v, list) else [v]
            vals = [str(x).lower().strip() for x in vals]
            if k in voc:
                bad = [x for x in vals if x not in voc[k]]
                if bad:
                    errs.append(f"'{k}' has unknown value(s) {bad}; allowed: {', '.join(voc[k])}")
            if not vals:
                errs.append(f"'{k}' is empty")
            clean[k] = vals
        elif k in BOOL_KEYS:
            if not isinstance(v, bool):
                errs.append(f"'{k}' must be true or false")
            clean[k] = bool(v)
        elif k in NUM_KEYS:
            lo, hi = NUM_KEYS[k]
            if not isinstance(v, (int, float)) or not lo <= v <= hi:
                errs.append(f"'{k}' must be a number between {lo} and {hi}")
            clean[k] = v
        elif k == "time_between":
            if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) and TIME.match(x) for x in v)):
                errs.append("'time_between' must be two times like [\"21:00\", \"06:00\"]")
            clean[k] = v
        else:
            errs.append(f"unknown condition '{k}'")
    if d.get("severity") not in SEVERITY_ORDER:
        errs.append(f"severity must be one of {SEVERITY_ORDER}")
    msg = str(d.get("message") or "{subject} at {zone}")
    bad_ph = set(re.findall(r"{(\w+)}", msg)) - PLACEHOLDERS
    if bad_ph:
        errs.append(f"message uses unknown placeholder(s) {sorted(bad_ph)}")
    if errs:
        return None, errs
    rid = "custom_" + re.sub(r"[^a-z0-9_]+", "_", str(d.get("id") or "rule").lower()).strip("_")[:40]
    rule = Rule(id=rid, name=str(d.get("name") or rid)[:80], category=d.get("category") or "security",
                severity=d["severity"], when=clean, message=msg, scope=d.get("scope") or "entity",
                cooldown_min=float(d.get("cooldown_min") or 20), suppress_if_known=False)
    return rule, []


def describe(rule: Rule, site: Site) -> list[str]:
    """What the engine will actually check, generated from the rule itself (not from the LLM)."""
    w, out = rule.when, []
    zn = lambda ids: " or ".join(site.zone_name(z) for z in ids)
    if "cls" in w:
        out.append(("an " if w["cls"][0][0] in "aeiou" else "a ") + " or ".join(w["cls"]))
    else:
        out.append("checked once per frame (no object condition)")
    for k, label in (("type", "of type"), ("color", "coloured"), ("action", "that is"), ("cue_any", "showing")):
        if k in w:
            out.append(f"{label} {' or '.join(x.replace('_', ' ') for x in w[k])}")
    if "attire_any" in w:
        out.append(f"wearing {' or '.join(w['attire_any'])}")
    if "zone" in w:
        out.append(f"at {zn(w['zone'])}")
    if "zone_kind" in w:
        out.append(f"in any {' or '.join(w['zone_kind'])} zone")
    if "min_dwell_min" in w:
        out.append(f"that has stayed there at least {w['min_dwell_min']:g} min")
    if "min_visits_24h" in w:
        out.append(f"on at least its visit no. {w['min_visits_24h']} in 24 h")
    if "time_between" in w:
        out.append(f"between {w['time_between'][0]} and {w['time_between'][1]}")
    for k, yes, no in (("after_hours", "outside business hours", "during business hours"),
                       ("night", "at night (22:00-05:30)", "not at night"),
                       ("new_entity", "seen for the first time today", "already seen earlier today"),
                       ("known", "on the allowlist", "NOT on the allowlist")):
        if k in w:
            out.append(yes if w[k] else no)
    if "battery_below" in w:
        out.append(f"drone battery below {w['battery_below']:g}%")
    if "max_secs_after_other_entry" in w:
        out.append(f"within {w['max_secs_after_other_entry']:g} s of another entry through the same zone")
    return out


def test_rule(rule: Rule, frames: list[dict], site: Site, limit: int = 40) -> dict:
    """Replay the mission with only this rule (no LLM, no shared cache) and report where it fires."""
    from .pipeline import Pipeline
    store = Store()
    Pipeline(store, site, LLM.offline(), rules=RulesEngine([rule])).run(frames)
    hits = store.alerts(include_suppressed=True)
    descs = {f["frame_id"]: f["description"] for f in frames}
    return {
        "count": len(hits),
        "entities": sorted({h["entity_id"] for h in hits if h["entity_id"]}),
        "hits": [{"ts": h["ts"], "frame_id": h["frame_id"], "entity_id": h["entity_id"], "severity": h["severity"],
                  "message": h["message"], "description": descs.get(h["frame_id"], "")} for h in hits[:limit]],
    }


def rule_to_dict(rule: Rule) -> dict:
    return {"id": rule.id, "name": rule.name, "category": rule.category, "severity": rule.severity, "when": rule.when,
            "scope": rule.scope, "cooldown_min": rule.cooldown_min, "message": rule.message}


def rule_from_dict(d: dict, site: Site) -> tuple[Rule | None, list[str]]:
    return validate({**d, "id": str(d.get("id", "rule")).removeprefix("custom_")}, site)


def to_yaml(rule: Rule) -> str:
    import yaml
    return yaml.safe_dump({"rules": [rule_to_dict(rule)]}, sort_keys=False, allow_unicode=True)
