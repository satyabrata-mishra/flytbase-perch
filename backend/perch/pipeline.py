"""The agent's per-frame pipeline.

    frame (text + telemetry)
      -> perception      detections                          (every frame, deterministic)
      -> entity memory   who/what is this, seen before?      (every frame, deterministic)
      -> events          entered / exited / returned / hazard
      -> rules           deterministic alert conditions
      -> triage          evidence + LLM reasoning            (ONLY on rule hits: ~5% of frames)
      -> index           SQLite + FTS5, queryable by time / object / zone / entity
"""
from __future__ import annotations

import json
from collections import deque
from datetime import datetime
from typing import Iterable

from .baseline import Baseline
from .config import Site, load_site
from .llm import LLM, get_llm
from .memory import EntityMemory
from .perception import Detection, parse_description
from .rules import RuleContext, RulesEngine
from .store import Store
from .triage import build_evidence, triage

VERB = {"entering": "entering via", "leaving": "leaving via", "parked": "parked at", "tampering": "tampering at",
        "climbing": "climbing at"}


class Pipeline:
    def __init__(self, store: Store, site: Site | None = None, llm: LLM | None = None,
                 baseline: Baseline | None = None, rules: RulesEngine | None = None):
        self.site = site or load_site()
        self.store = store
        self.llm = llm or get_llm()
        self.baseline = baseline or Baseline(self.site)
        self.rules = rules or RulesEngine()
        self.memory = EntityMemory(self.site)
        self.recent: deque[tuple[datetime, str]] = deque(maxlen=20)
        self.last_entry: dict[str, tuple[datetime, str]] = {}  # zone -> (time, entity) of the latest entry

    def _ctx(self, ts: datetime, frame_id: int, battery: float | None) -> dict:
        return dict(ts=ts, frame_id=frame_id, after_hours=self.site.after_hours(ts), night=self.site.is_night(ts),
                    battery=battery)

    def process_frame(self, fr: dict) -> dict:
        ts = datetime.fromisoformat(fr["ts"])
        tel = fr.get("telemetry", {})
        zone = tel.get("camera_zone")
        fid = fr["frame_id"]
        dets: list[Detection] = fr.get("detections_override") or parse_description(fr["description"], zone)

        out_dets, out_events, out_alerts, touched = [], [], [], {}
        hits = []
        for d in dets:
            res = self.memory.resolve(d, ts, fid)
            e = res.entity
            touched[e.id] = e
            desc = d.describe()
            summary = f"{desc} {VERB.get(d.action, 'spotted at')} {self.site.zone_name(d.zone)}, {ts:%H:%M}."
            det_row = {"frame_id": fid, "ts": fr["ts"], "entity_id": e.id, "cls": d.cls, "type": d.type,
                       "color": d.color, "make": d.make, "model": d.model, "plate": d.plate, "attire": d.attire,
                       "action": d.action, "zone": d.zone, "cues": ",".join(d.cues), "summary": summary}
            out_dets.append({**det_row, "label": e.label})

            # ---- events ----
            evs = []
            if res.is_new:
                evs.append(("first_seen", f"New {d.cls} {e.label} first seen at {self.site.zone_name(d.zone)}"))
            elif res.visit_started:
                evs.append(("returned", f"{e.label} returned (visit #{len(e.visits)}) at {self.site.zone_name(d.zone)}"))
            if d.action == "entering" and d.cls == "vehicle":
                evs.append(("entered", f"{e.label} entered via {self.site.zone_name(d.zone)}"))
            if d.action == "leaving":
                evs.append(("exited", f"{e.label} left via {self.site.zone_name(d.zone)}"))
            if d.cls == "hazard":
                evs.append(("hazard", f"{d.type} at {self.site.zone_name(d.zone)}"))
            if "tampering" in d.cues:
                evs.append(("tampering", f"{e.label} tampering at {self.site.zone_name(d.zone)}"))
            for typ, s in evs:
                ev = {"ts": fr["ts"], "frame_id": fid, "entity_id": e.id, "type": typ, "zone": d.zone,
                      "summary": f"{ts:%H:%M} {s}"}
                out_events.append(ev)
                known = f" (allowlisted: {e.known_label})" if e.known_label else ""
                self.recent.append((ts, ev["summary"] + known))

            secs_other = None
            if d.action == "entering" and d.zone:
                prev = self.last_entry.get(d.zone)
                if prev and prev[1] != e.id:
                    secs_other = (ts - prev[0]).total_seconds()
                self.last_entry[d.zone] = (ts, e.id)

            z = self.site.zones.get(d.zone)
            ctx = RuleContext(secs_since_other_entry=secs_other,**self._ctx(ts, fid, tel.get("battery_pct")), cls=d.cls, type=d.type, zone=d.zone,
                              zone_kind=z.kind if z else None, action=d.action, cues=d.cues, new_entity=res.is_new,
                              dwell_min=e.dwell_min(ts), visits_24h=e.visits_within(ts),
                              known_in_schedule=e.known_in_schedule, entity_id=e.id,
                              color=d.color, attire=d.attire, known=bool(e.known_label),
                              subject=e.label.split(" · ", 1)[-1],
                              zone_name=self.site.zone_name(d.zone))
            hits += [(h, e) for h in self.rules.evaluate(ctx)]

        frame_ctx = RuleContext(**self._ctx(ts, fid, tel.get("battery_pct")), zone=zone,
                                zone_name=self.site.zone_name(zone))
        hits += [(h, None) for h in self.rules.evaluate(frame_ctx, frame_level=True)]

        for hit, ent in hits:
            evidence = build_evidence(hit, ent, self.baseline, self.site, ts)
            alert = {"ts": fr["ts"], "frame_id": fid, "entity_id": ent.id if ent else None, "rule_id": hit.rule.id,
                     "rule_name": hit.rule.name, "category": hit.rule.category, "severity": hit.severity,
                     "zone": hit.ctx.zone, "message": hit.message, "evidence": evidence,
                     "status": "suppressed" if hit.suppressed else "raised", "suppress_reason": hit.suppress_reason,
                     "headline": hit.message, "reasoning": None, "recommendations": [], "triage_source": None}
            if not hit.suppressed:  # the LLM only runs on alerts that are actually raised
                # Only the last 30 min: older, unrelated events tempt the model into inventing links.
                recent = [txt for t0, txt in self.recent if (ts - t0).total_seconds() <= 1800]
                t, src = triage(hit, evidence, recent, self.llm)
                alert.update(severity=t["severity"], headline=t["headline"], reasoning=t["reasoning"],
                             recommendations=t["recommended_actions"], triage_source=src)
                self.recent.append((ts, f"{ts:%H:%M} ALERT {hit.message}"))
            alert["id"] = self.store.add_alert(alert)
            out_alerts.append(alert)

        frame_row = {
            "id": fid, "ts": fr["ts"], "description": fr["description"], "zone": zone,
            "zone_name": self.site.zone_name(zone), "lat": tel.get("lat"), "lon": tel.get("lon"), "x": tel.get("x"),
            "y": tel.get("y"), "alt_m": tel.get("alt_m"), "heading_deg": tel.get("heading_deg"),
            "battery_pct": tel.get("battery_pct"), "mode": tel.get("mode"),
            "objects": " ".join(f"{d.cls} {d.type or ''} {d.describe()}" for d in dets).lower(),
            "image": fr.get("image"), "source": fr.get("source", "text"),
        }
        self.store.add_frame(frame_row)
        for d in out_dets:
            self.store.add_detection({k: v for k, v in d.items() if k != "label"})
        for ev in out_events:
            self.store.add_event(ev)
        for e in touched.values():
            self.store.upsert_entity({**e.to_dict(), "sightings": len(e.sightings)})
        self.store.commit()
        return {"frame": frame_row, "detections": out_dets, "events": out_events, "alerts": out_alerts}

    def run(self, frames: Iterable[dict]) -> list[dict]:
        return [self.process_frame(f) for f in frames]


def load_frames(path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
