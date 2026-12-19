"""Incident case files: group related alerts into one incident and explain it as a whole.

A frame-level alert says "man at warehouse door after hours". An incident says "a pickup that visited this
morning came back with its lights off, its driver tried the warehouse door, then they left". This is the
reasoning-across-the-video layer.

Grouping is deterministic and testable. Two raised alerts belong to the same incident when they are at most
LINK_MIN minutes apart and involve the same entity, or entities the drone saw together in a frame (a driver
stepping out of a vehicle). Sharing a zone is NOT enough: it is reported as a "possibly related" note so the
operator sees the coincidence without the agent claiming a link it cannot see. The LLM only writes the report
on top of that structure; a template report is the fallback.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from .config import Site
from .llm import LLM
from .rules import SEVERITY_ORDER
from .store import Store

LINK_MIN = 45            # max gap between linked alerts
CONTEXT_BEFORE = 5       # timeline starts this many minutes before the first alert
CONTEXT_AFTER = 15       # ... and follows involved entities this long after the last alert
RELATED_MIN = 30         # another incident starting this soon after, in a shared zone, gets a note

# (rule ids, incident kind); first match wins, so the most serious reading comes first
KINDS = [
    ({"restricted_access_attempt", "perimeter_breach", "climbing"}, "Attempted intrusion"),
    ({"fire_or_smoke"}, "Fire"),
    ({"tailgating"}, "Tailgating at the gate"),
    ({"loitering"}, "Loitering"),
    ({"vehicle_after_hours", "vehicle_idle_after_hours", "repeat_vehicle"}, "Unknown vehicle after hours"),
    ({"person_after_hours"}, "Person on site after hours"),
    ({"new_vehicle"}, "New vehicle on site"),
    ({"drone_low_battery"}, "Drone coverage gap"),
]

SYSTEM = """You are Perch, a security analyst agent. Several alerts from a drone patrol were grouped into ONE
incident because they involve the same vehicle or person, or people seen together. Write the incident report
for the site manager.
- Use only the facts given. Every time, place and action must come from the timeline or evidence.
- Cite frames as [F123] (one frame per bracket) for each key moment in the summary.
- summary: 3-5 sentences telling what happened in order, as one story. If "earlier_visits" or
  "same_vehicle_or_person_in_other_incidents" are given, the summary MUST say so (e.g. the vehicle had already
  visited at 10:02): connecting the day is the point of this report. If "possibly_related" is given, end with
  one sentence about it, saying the link is unconfirmed.
- assessment: 1-2 sentences on how serious this is and why. Base it only on the facts given: do not claim
  trends, increases or patterns that are not stated.
- recommended_actions: 2-4 concrete steps, most urgent first.
- open_questions: 1-3 things the evidence cannot answer that a guard should check.
- "possibly_related" items are coincidences in time and place: mention them as such, never as proven links."""

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Short incident title, max 10 words"},
        "summary": {"type": "string"},
        "assessment": {"type": "string"},
        "recommended_actions": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "summary", "assessment", "recommended_actions", "open_questions"],
    "additionalProperties": False,
}


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _hm(s: str) -> str:
    return s[11:16]


class _DSU:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, i: int) -> int:
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i

    def union(self, a: int, b: int) -> None:
        self.p[self.find(a)] = self.find(b)


def _associations(store: Store) -> dict[str, set[str]]:
    """Entities the drone saw together in at least one frame."""
    by_frame: dict[int, set[str]] = defaultdict(set)
    for d in store.detections(limit=1_000_000):
        if d["entity_id"]:
            by_frame[d["frame_id"]].add(d["entity_id"])
    assoc: dict[str, set[str]] = defaultdict(set)
    for ents in by_frame.values():
        for e in ents:
            assoc[e] |= ents - {e}
    return assoc


def group_alerts(alerts: list[dict], assoc: dict[str, set[str]]) -> list[list[dict]]:
    dsu = _DSU(len(alerts))
    for i, a in enumerate(alerts):
        for j in range(i + 1, len(alerts)):
            b = alerts[j]
            if (_dt(b["ts"]) - _dt(a["ts"])) > timedelta(minutes=LINK_MIN):
                continue
            ea, eb = a["entity_id"], b["entity_id"]
            if ea and eb and (ea == eb or eb in assoc.get(ea, ())):
                dsu.union(i, j)
    groups: dict[int, list[dict]] = defaultdict(list)
    for i, a in enumerate(alerts):
        groups[dsu.find(i)].append(a)
    return sorted(groups.values(), key=lambda g: g[0]["ts"])


def _kind(rule_ids: set[str]) -> str:
    return next((k for ids, k in KINDS if rule_ids & ids), "Security event")


def _label(e: dict | None, eid: str) -> str:
    return e["label"].split(" · ", 1)[-1] if e else eid


def build_incidents(store: Store, site: Site, llm: LLM | None = None) -> list[dict]:
    alerts = store.alerts()
    if not alerts:
        return []
    assoc = _associations(store)
    ents = {e["id"]: e for e in store.entities()}
    alerted = {a["entity_id"] for a in alerts if a["entity_id"]}
    all_dets = store.detections(limit=1_000_000)
    incidents = []

    for n, group in enumerate(group_alerts(alerts, assoc), start=1):
        involved = sorted({a["entity_id"] for a in group if a["entity_id"]})
        t0 = _dt(group[0]["ts"]) - timedelta(minutes=CONTEXT_BEFORE)
        t_last = _dt(group[-1]["ts"])
        zones = list(dict.fromkeys(a["zone"] for a in group if a["zone"]))

        # Timeline: involved entities until they leave (or CONTEXT_AFTER), plus anyone without alerts of
        # their own who was in the incident's zones meanwhile (e.g. the guard putting out the fire).
        timeline, frames = [], set()
        for d in all_dets:
            ts = _dt(d["ts"])
            if d["entity_id"] in involved and t0 <= ts <= t_last + timedelta(minutes=CONTEXT_AFTER):
                pass
            elif (d["entity_id"] not in alerted and d["zone"] in zones
                  and t0 <= ts <= t_last + timedelta(minutes=10)):
                pass
            else:
                continue
            timeline.append({"ts": d["ts"], "frame_id": d["frame_id"], "entity_id": d["entity_id"],
                             "kind": "sighting", "text": d["summary"]})
            frames.add(d["frame_id"])
        for a in group:
            timeline.append({"ts": a["ts"], "frame_id": a["frame_id"], "entity_id": a["entity_id"],
                             "kind": "alert", "severity": a["severity"], "text": a["message"]})
            frames.add(a["frame_id"])
        timeline.sort(key=lambda x: (x["ts"], x["kind"] != "sighting"))
        start, end = timeline[0]["ts"], timeline[-1]["ts"]

        # Memory: earlier visits of the people and vehicles involved.
        history = []
        for eid in involved:
            e = ents.get(eid)
            for v in (e or {}).get("visits", []):
                if v["end"] < start:
                    firsts = [d for d in all_dets if d["entity_id"] == eid and v["start"] <= d["ts"] <= v["end"]]
                    where = ", ".join(dict.fromkeys(site.zone_name(d["zone"]) for d in firsts if d["zone"]))
                    history.append({"entity_id": eid, "text": f"{eid} {_label(e, eid)}: earlier visit "
                                    f"{_hm(v['start'])}–{_hm(v['end'])} ({where})",
                                    "frame_id": firsts[0]["frame_id"] if firsts else None})
        evidence = list(dict.fromkeys(x for a in group for x in a["evidence"]))
        sev = max((a["severity"] for a in group), key=SEVERITY_ORDER.index)
        kind = _kind({a["rule_id"] for a in group})
        order = list(dict.fromkeys(t["entity_id"] for t in timeline if t["entity_id"] in involved))
        people_vehicles = [e for e in order if e[0] in "PV"]
        who = " & ".join(_label(ents.get(e), e) for e in people_vehicles[:2])
        incidents.append({
            "id": f"INC-{n:02d}", "kind": kind, "severity": sev, "start": start, "end": end,
            "title": f"{kind}: {who}" if who else f"{kind} at {site.zone_name(zones[0])}" if zones and involved else kind,
            "entities": [{"id": e, "label": _label(ents.get(e), e), "allowlist": (ents.get(e) or {}).get("known_label")}
                         for e in order],
            "zones": [{"id": z, "name": site.zone_name(z)} for z in zones],
            "alert_ids": [a["id"] for a in group], "alerts": group, "frames": sorted(frames),
            "timeline": timeline, "history": history, "evidence": evidence, "related": [],
        })

    _link_related(incidents, all_dets)
    _link_same_entity(incidents)
    for inc in incidents:
        inc["report"], inc["report_source"] = _report(inc, llm)
    return incidents


def _link_related(incidents: list[dict], dets: list[dict]) -> None:
    """Note incidents that start soon after another one, in a zone the earlier incident's entities used last."""
    for a in incidents:
        ids = {e["id"] for e in a["entities"]}
        mine = [d for d in dets if d["entity_id"] in ids and a["start"] <= d["ts"] <= a["end"]]
        if not mine:
            continue
        last = mine[-1]
        for b in incidents:
            if b is a or b["start"] <= last["ts"]:
                continue
            gap = (_dt(b["start"]) - _dt(last["ts"])).total_seconds() / 60
            if gap <= RELATED_MIN and last["zone"] in {z["id"] for z in b["zones"]} and not ids & {e["id"] for e in b["entities"]}:
                zone = next(z["name"] for z in b["zones"] if z["id"] == last["zone"])
                note = (f"{b['id']} began {gap:.0f} min after {last['entity_id']} left via {zone} [F{last['frame_id']}]; "
                        f"no shared person or vehicle was seen, so the link is unconfirmed.")
                a["related"].append({"incident_id": b["id"], "kind": "possible", "text": note})
                b["related"].append({"incident_id": a["id"], "kind": "possible",
                                     "text": note.replace(f"{b['id']} began", "This began", 1)})


def _link_same_entity(incidents: list[dict]) -> None:
    """The same vehicle or person in two incidents hours apart: the memory link worth surfacing."""
    for i, a in enumerate(incidents):
        for b in incidents[i + 1:]:
            shared = sorted({e["id"] for e in a["entities"]} & {e["id"] for e in b["entities"]})
            if not shared:
                continue
            gap = (_dt(b["start"]) - _dt(a["end"])).total_seconds() / 3600
            names = ", ".join(shared)
            a["related"].append({"incident_id": b["id"], "kind": "same_entity",
                                 "text": f"{names} came back {gap:.0f} h later: see {b['id']} ({b['kind'].lower()})."})
            b["related"].append({"incident_id": a["id"], "kind": "same_entity",
                                 "text": f"{names} was here earlier today: see {a['id']} ({_hm(a['start'])})."})


def _facts(inc: dict) -> dict:
    return {
        "kind": inc["kind"], "severity": inc["severity"], "window": f"{inc['start'][:16]} to {inc['end'][11:16]}",
        "entities": [f"{e['id']} {e['label']}" + (f" (allowlisted: {e['allowlist']})" if e["allowlist"] else "")
                     for e in inc["entities"]],
        "timeline": [f"{_hm(t['ts'])} [F{t['frame_id']}] {'ALERT ' + t['severity'] + ': ' if t['kind'] == 'alert' else ''}"
                     f"{t['text']}" for t in inc["timeline"]],
        "earlier_visits": [h["text"] for h in inc["history"]],
        "evidence": inc["evidence"],
        "same_vehicle_or_person_in_other_incidents": [r["text"] for r in inc["related"] if r["kind"] == "same_entity"],
        "possibly_related": [r["text"] for r in inc["related"] if r["kind"] == "possible"],
    }


def _report(inc: dict, llm: LLM | None) -> tuple[dict, str]:
    import json
    out = llm.json(SYSTEM, json.dumps(_facts(inc), indent=1), SCHEMA) if llm else None
    if out and out.get("summary"):
        from .agent import _clean
        out = {k: (_clean(v) if isinstance(v, str) else [_clean(x) for x in v]) for k, v in out.items()}
        return out, "llm"
    return _template(inc), "template"


def _template(inc: dict) -> dict:
    alerts = inc["alerts"]
    steps = [f"{_hm(t['ts'])} {t['text']} [F{t['frame_id']}]" for t in inc["timeline"] if t["kind"] == "alert"]
    hist = f" Memory: {'; '.join(h['text'] for h in inc['history'])}." if inc["history"] else ""
    actions = list(dict.fromkeys(r for a in alerts for r in a["recommendations"]))[:3]
    return {
        "title": inc["title"],
        "summary": "; ".join(steps) + "." + hist,
        "assessment": f"{len(alerts)} alert(s) involving {len(inc['entities']) or 'no'} tracked "
                      f"entit{'y' if len(inc['entities']) == 1 else 'ies'}; highest severity {inc['severity']}.",
        "recommended_actions": actions,
        "open_questions": [],
    }
