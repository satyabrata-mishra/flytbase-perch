"""Follow-up Q&A agent: Claude with tools over the frame index and entity memory.

The model never sees the raw mission; it has to *query* the index (like an analyst would), and it
must cite frames as [F123] so every claim links back to evidence in the dashboard.
A hand-written loop (~60 lines) instead of a framework: easier to debug, explain and cap.
Without an API key a deterministic keyword router answers the common questions.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

from .llm import LLM, get_llm
from .store import OBJECT_SYNONYMS, Store

log = logging.getLogger("perch.agent")
MAX_STEPS = 6

SYSTEM = """You are Perch, a security analyst agent for {site}. A docked drone patrolled the property from
{start} to {end}. Answer the operator's question using ONLY the tools; never guess.
- For "what happened", incidents or a time period: call list_alerts first (it holds the security events),
  then search_frames for detail. For a specific vehicle or person: find it with list_entities, then call
  get_entity, which has every sighting across all visits.
- Cite the frames that support each claim as [F<frame id>], e.g. [F256]. Cite 1-4 frames per claim.
- Use 24 h times (HH:MM). Mention entity ids (V-03, P-02) when you refer to tracked objects.
- Every detail (time, zone, action, lights, plate) must appear in a tool result. Do not add details.
- Write citations exactly as [F256], one frame per bracket, plain ASCII, no ranges.
- Be brief: 2-6 sentences or a short list. If the data does not answer the question, say so."""


def _clean(text: str) -> str:
    """Normalise model text so frame citations always render as links."""
    text = text.translate({0x200b: None, 0x2060: None, 0xfeff: None, 0x2010: "-", 0x2011: "-",
                           0x2012: "-", 0x2013: "-", 0x202f: " ", 0x00a0: " ",
                           0x3010: "[", 0x3011: "]", 0xff3b: "[", 0xff3d: "]"})
    text = re.sub(r"\[\s*F\s*(\d+)\s*\]", r"[F\1]", text)
    return re.sub(r"\[F(\d+)\s*-\s*F(\d+)\]", r"[F\1][F\2]", text)

TOOLS = [
    {"name": "search_frames",
     "description": "Search the frame-by-frame index. Combine any filters. Returns frames with time, zone and description.",
     "input_schema": {"type": "object", "properties": {
         "object": {"type": "string", "description": "Object word: truck, car, vehicle, person, animal, fire, smoke, dog..."},
         "zone": {"type": "string", "enum": ["main_gate", "parking", "garage", "office", "loading_bay", "warehouse_door",
                                             "substation", "north_fence", "dock"]},
         "text": {"type": "string", "description": "Full-text keywords matched against frame descriptions"},
         "start": {"type": "string", "description": "ISO time lower bound, e.g. 2026-12-17T22:00"},
         "end": {"type": "string", "description": "ISO time upper bound"},
         "entity_id": {"type": "string"},
         "limit": {"type": "integer", "description": "Max frames (default 25)"}},
         "additionalProperties": False}},
    {"name": "list_alerts",
     "description": "Alerts raised by the rules engine, with evidence and recommendations. Optionally include suppressed ones.",
     "input_schema": {"type": "object", "properties": {
         "start": {"type": "string"}, "end": {"type": "string"},
         "severity": {"type": "string", "enum": ["info", "low", "medium", "high", "critical"]},
         "include_suppressed": {"type": "boolean"}}, "additionalProperties": False}},
    {"name": "list_entities",
     "description": "Every tracked entity (vehicles, people, animals, hazards) with first/last seen, visits and allowlist match. "
                    "One call answers 'what objects / vehicles / people were seen': no frame search needed.",
     "input_schema": {"type": "object", "properties": {
         "cls": {"type": "string", "enum": ["vehicle", "person", "animal", "hazard"]}}, "additionalProperties": False}},
    {"name": "get_entity",
     "description": "Full history of one entity: every sighting (frame, time, zone, action) and its alerts.",
     "input_schema": {"type": "object", "properties": {"entity_id": {"type": "string"}},
                      "required": ["entity_id"], "additionalProperties": False}},
    {"name": "list_incidents",
     "description": "Incidents: related alerts grouped into one story (same vehicle/person or people seen together), "
                    "each with a report, timeline frames, earlier visits and possibly-related incidents. Best first "
                    "call for 'what happened', 'what was the most serious thing' or 'are these events connected'.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "mission_stats",
     "description": "Counts of frames, detections, entities and alerts, plus the mission time range.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
]


class Tools:
    def __init__(self, store: Store, incidents: list[dict] | None = None):
        self.s = store
        self.incidents = incidents or []

    def list_incidents(self):
        return [{"id": i["id"], "kind": i["kind"], "severity": i["severity"], "title": i["report"]["title"],
                 "time": f"{i['start'][5:16].replace('T', ' ')} to {i['end'][11:16]}",
                 "entities": [f"{e['id']} {e['label']}" for e in i["entities"]],
                 "summary": i["report"]["summary"], "frames": [f"F{f}" for f in i["frames"]],
                 "earlier_visits": [h["text"] for h in i["history"]], "related": [r["text"] for r in i["related"]]}
                for i in self.incidents]

    def search_frames(self, object=None, zone=None, text=None, start=None, end=None, entity_id=None, limit=25):
        rows = self.s.frames(start=start, end=end, zone=zone, q=text, obj=object, entity=entity_id, limit=min(limit or 25, 60))
        return [{"frame": f"F{r['id']}", "time": r["ts"][5:16].replace("T", " "), "zone": r["zone_name"],
                 "description": r["description"]} for r in rows]

    def list_alerts(self, start=None, end=None, severity=None, include_suppressed=False):
        return [{"frame": f"F{a['frame_id']}", "time": a["ts"][5:16].replace("T", " "), "rule": a["rule_name"],
                 "severity": a["severity"], "status": a["status"], "message": a["message"],
                 "entity": a["entity_id"], "evidence": a["evidence"], "recommendations": a["recommendations"]}
                for a in self.s.alerts(severity=severity, start=start, end=end, include_suppressed=include_suppressed)]

    def list_entities(self, cls=None):
        return [{"id": e["id"], "label": e["label"], "allowlist": e["known_label"], "first_seen": e["first_seen"][5:16],
                 "last_seen": e["last_seen"][5:16], "sightings": e["sightings"], "visits": len(e["visits"]),
                 "zones": e["zones"]} for e in self.s.entities() if not cls or e["cls"] == cls]

    def get_entity(self, entity_id):
        e = self.s.entity(entity_id)
        if not e:
            return {"error": f"no entity {entity_id}"}
        return {"id": e["id"], "label": e["label"], "allowlist": e["known_label"], "visits": e["visits"],
                "sightings": [{"frame": f"F{d['frame_id']}", "time": d["ts"][11:16], "zone": d["zone"],
                               "action": d["action"]} for d in e["detections"]],
                "alerts": [{"frame": f"F{a['frame_id']}", "rule": a["rule_name"], "status": a["status"]} for a in e["alerts"]]}

    def mission_stats(self):
        fr = self.s.frames(limit=100000)
        return {**self.s.stats(), "start": fr[0]["ts"] if fr else None, "end": fr[-1]["ts"] if fr else None}

    def call(self, name: str, args: dict):
        if name not in {t["name"] for t in TOOLS}:
            raise ValueError(f"unknown tool {name}")
        return getattr(self, name)(**{k: v for k, v in args.items() if v is not None})


def _nullable(schema: dict) -> dict:
    """Let optional fields be null: some OpenAI-compatible models send null instead of omitting them,
    and the provider rejects the call against a strict schema."""
    req = set(schema.get("required", []))
    props = {}
    for k, v in schema.get("properties", {}).items():
        v = dict(v)
        if k not in req and "type" in v:
            v["type"] = [v["type"], "null"]
            if "enum" in v:
                v["enum"] = [*v["enum"], None]
        props[k] = v
    return {**schema, "properties": props}


def _frame_ids(text: str) -> list[int]:
    return sorted({int(x) for x in re.findall(r"\[F(\d+)\]", text)})


class Agent:
    def __init__(self, store: Store, site_name: str, llm: LLM | None = None, incidents: list[dict] | None = None):
        self.store = store
        self.tools = Tools(store, incidents)
        self.llm = llm or get_llm()
        self.site_name = site_name

    def _system(self) -> str:
        st = self.tools.mission_stats()
        return SYSTEM.format(site=self.site_name, start=st["start"], end=st["end"])

    def ask(self, question: str) -> dict:
        key = self.llm._key("ask", SYSTEM, question.strip().lower(), self.store.stats())
        if (hit := self.llm.cached(key)) is not None:
            return {**hit, "cached": True}
        if self.llm.live:
            try:
                ans = self._ask_llm(question)
                self.llm.store(key, ans)
                return ans
            except Exception as e:  # noqa: BLE001 - fall back on any API/tool failure
                log.warning("agent failed, using fallback: %s", e)
        return self._ask_fallback(question)

    def _ask_llm(self, question: str) -> dict:
        if self.llm.provider != "anthropic":
            return self._ask_openai(question)
        messages = [{"role": "user", "content": question}]
        trace = []
        for _ in range(MAX_STEPS):
            resp = self.llm.client.messages.create(
                model=self.llm.model, max_tokens=4000, system=self._system(), tools=TOOLS,
                messages=messages, output_config={"effort": "low"})
            if resp.stop_reason != "tool_use":
                text = _clean("\n".join(b.text for b in resp.content if b.type == "text")).strip()
                if resp.stop_reason == "refusal" or not text:
                    raise RuntimeError(f"no answer (stop_reason={resp.stop_reason})")
                return {"answer": text, "frames": _frame_ids(text), "trace": trace, "source": "llm"}
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in resp.content:
                if b.type != "tool_use":
                    continue
                try:
                    out = self.tools.call(b.name, dict(b.input))
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out)[:20000]})
                except Exception as e:  # noqa: BLE001 - report tool errors back to the model
                    results.append({"type": "tool_result", "tool_use_id": b.id, "content": str(e), "is_error": True})
                trace.append({"tool": b.name, "input": dict(b.input)})
            messages.append({"role": "user", "content": results})
        raise RuntimeError("agent exceeded step limit")

    def _ask_openai(self, question: str) -> dict:
        """Same tool loop over an OpenAI-compatible chat API (Groq, Ollama...)."""
        tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": _nullable(t["input_schema"])}} for t in TOOLS]
        messages = [{"role": "system", "content": self._system()}, {"role": "user", "content": question}]
        trace = []
        for _ in range(MAX_STEPS):
            out = self.llm.chat({"messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0.2})
            msg = out["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            if not calls:
                text = _clean(msg.get("content") or "").strip()
                if not text:
                    raise RuntimeError("no answer")
                return {"answer": text, "frames": _frame_ids(text), "trace": trace, "source": "llm"}
            messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                    content = json.dumps(self.tools.call(name, args))[:8000]
                except Exception as e:  # noqa: BLE001 - report tool errors back to the model
                    args, content = {}, f"error: {e}"
                trace.append({"tool": name, "input": args})
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": content})
        raise RuntimeError("agent exceeded step limit")

    # ---------------- deterministic fallback ----------------
    def _ask_fallback(self, q: str) -> dict:
        ql = q.lower()
        t = self.tools
        words = set(re.findall(r"[a-z]+", ql))
        obj = next((w for w in words if w in OBJECT_SYNONYMS), None)
        if any(k in ql for k in ("what objects", "what was in", "what did you see", "which objects", "entities")):
            ents = t.list_entities()
            by = {}
            for e in ents:
                by.setdefault(e["id"][0], []).append(e["label"].split(" · ")[1])
            names = {"V": "Vehicles", "P": "People", "A": "Animals", "H": "Hazards"}
            lines = [f"- {names.get(k, k)}: {', '.join(v)}" for k, v in by.items()]
            return self._fb("Objects tracked across the mission:\n" + "\n".join(lines), [], "list_entities")
        if self.tools.incidents and any(k in ql for k in ("incident", "connected", "related", "linked", "most serious")):
            lines = [f"- {i['id']} [{i['severity']}] {i['report']['title']} ({i['start'][11:16]}–{i['end'][11:16]}): "
                     f"{len(i['alert_ids'])} alert(s) [F{i['alerts'][0]['frame_id']}]"
                     + "".join(f"\n  - {r['text']}" for r in i["related"]) for i in self.tools.incidents]
            return self._fb(f"{len(lines)} incidents:\n" + "\n".join(lines), [], "list_incidents")
        if "suppress" in ql or "ignored" in ql:
            al = [a for a in t.list_alerts(include_suppressed=True) if a["status"] == "suppressed"]
            def who(a):
                m = re.search(r"allowlist entry '([^']+)'", " ".join(a["evidence"]))
                return m.group(1) if m else "allowlisted"
            lines = [f"- {a['time'][6:]} {a['message']} [{a['frame']}]: {who(a)}, inside its usual schedule" for a in al]
            return self._fb(f"{len(al)} alerts were suppressed rather than raised:\n" + "\n".join(lines), [], "list_alerts")
        ent = self._match_entity(ql)
        if ent:
            e = t.get_entity(ent)
            s = e["sightings"]
            lines = [f"- {x['time']} {x['zone']} ({x['action']}) [{x['frame']}]" for x in s]
            raised = [a for a in e["alerts"] if a["status"] == "raised"]
            al = "".join(f"\n- {a['rule']} [{a['frame']}]" for a in raised)
            return self._fb(
                f"{e['label']} was first seen at {s[0]['time']} [{s[0]['frame']}] and made {len(e['visits'])} visit(s). "
                f"Sightings:\n" + "\n".join(lines) + (f"\nAlerts raised:{al}" if raised else ""), [], "get_entity")
        zone, start, end = self._zone_time(ql)
        alertish = any(k in ql for k in ("alert", "suspicious", "threat", "incident", "happened"))
        if zone or (start and not alertish):
            fr = [f for f in self.store.frames(zone=zone, start=start, end=end, limit=400)]
            dets = [d for f in fr for d in self.store.detections(frame_id=f["id"])]
            where = f" at {self.store.frames(zone=zone, limit=1)[0]['zone_name']}" if zone and fr else ""
            when = f" between {start[11:16]} and {end[11:16]}" if start else ""
            if not dets:
                return self._fb(f"Nothing was detected{where}{when} ({len(fr)} frames checked).", [], "search_frames")
            lines = [f"- {d['ts'][11:16]} {d['summary']} [F{d['frame_id']}]" for d in dets[:20]]
            return self._fb(f"{len(dets)} sightings{where}{when}:\n" + "\n".join(lines), [], "search_frames")
        if any(k in ql for k in ("alert", "suspicious", "overnight", "night", "threat", "incident", "happened")):
            al = t.list_alerts()
            if "night" in ql or "overnight" in ql:
                al = [a for a in al if a["time"][6:] >= "20:00" or a["time"][6:] < "06:00"]
            lines = [f"- {a['time'][6:]} [{a['severity']}] {a['message']} [{a['frame']}]" for a in al]
            return self._fb(f"{len(al)} alerts:\n" + "\n".join(lines), [], "list_alerts")
        if obj:
            fr = t.search_frames(object=obj, limit=40)
            lines = [f"- {f['time'][6:]} {f['zone']}: {f['description']} [{f['frame']}]" for f in fr[:15]]
            more = f"\n(+{len(fr) - 15} more)" if len(fr) > 15 else ""
            return self._fb(f"{len(fr)} frames with a {obj}:\n" + "\n".join(lines) + more, [], "search_frames")
        fr = t.search_frames(text=q, limit=10)
        if fr:
            lines = [f"- {f['time'][6:]} {f['zone']}: {f['description']} [{f['frame']}]" for f in fr]
            return self._fb("Matching frames:\n" + "\n".join(lines), [], "search_frames")
        return self._fb("I could not find that in the index. Try asking about trucks, people, alerts or a time range.", [], "none")

    def _match_entity(self, ql: str) -> str | None:
        """Entity whose attributes the question names, e.g. 'the blue F150' or 'man in the grey hoodie'."""
        q = re.sub(r"\bf[- ]?150\b", "f150", ql)
        m = re.search(r"\b([vpah]-\d{2})\b", q)
        if m:
            return m.group(1).upper()
        best, score = None, 0
        for e in self.store.entities():
            words = {w for v in e["attrs"].values() for w in str(v).lower().replace("_", " ").split()}
            s = sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", q))
            s += 2 if e["attrs"].get("model") and e["attrs"]["model"] in q else 0
            if s > score:
                best, score = e["id"], s
        return best if score >= 2 else None

    def _zone_time(self, ql: str) -> tuple[str | None, str | None, str | None]:
        from .perception import ZONE_ALIASES
        zone = next((ZONE_ALIASES[a] for a in sorted(ZONE_ALIASES, key=len, reverse=True)
                     if len(a) > 4 and re.search(rf"\b{a}\b", ql)), None)
        st = self.tools.mission_stats()
        day0, end = st["start"][:10], st["end"]
        nxt = (datetime.fromisoformat(day0) + timedelta(days=1)).date().isoformat()
        start = None
        if "after midnight" in ql:
            start = f"{nxt}T00:00"
        elif m := re.search(r"after (\d{1,2})(?::(\d{2}))?\s*(pm)?", ql):
            h = int(m.group(1)) + (12 if m.group(3) and int(m.group(1)) < 12 else 0)
            start = f"{nxt if h < 6 else day0}T{h:02d}:{m.group(2) or '00'}"
        elif "overnight" in ql or "at night" in ql:
            start = f"{day0}T20:00"
        return zone, start, (end if start else None)

    def _fb(self, text: str, _frames, tool: str) -> dict:
        return {"answer": text, "frames": _frame_ids(text), "trace": [{"tool": tool}], "source": "keyword"}
