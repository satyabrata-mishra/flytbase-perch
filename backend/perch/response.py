"""Autonomous response flights: the agent decides where the drone should be.

For every incident at or above the configured severity, the planner turns the incident into a flight plan
for the docked drone: break off patrol, fly to the target, run a pattern that suits the target (orbit a
person, hold on a vehicle's plate, stand off from a fire), re-target as the incident develops, and come
home with a battery reserve. Every waypoint stays inside the property's geofence.

The planner is deterministic on purpose. Flight commands come from code with hard limits (altitude,
geofence, battery reserve), never from the LLM, and nothing flies until an operator approves the plan.
No real drone is connected: plans are executed as a simulation in the dashboard.

Coverage compares the plan with what really happened: in how many minutes of the incident did the
scripted patrol actually have the target in view, and where was it looking instead?
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import Site

SEV = ["info", "low", "medium", "high", "critical"]
NO_FLIGHT_RULES = {"drone_low_battery"}  # alerts about the drone itself: nothing to fly to


@dataclass
class Policy:
    min_severity: str = "high"
    cruise_mps: float = 10.0
    drain_pct_per_min: float = 0.8
    reserve_pct: float = 30.0
    max_hold_min: float = 20.0
    geofence_margin_m: float = 3.0
    alt_person: float = 30.0
    alt_vehicle: float = 35.0
    alt_hazard: float = 45.0
    orbit_radius_m: float = 15.0

    @classmethod
    def from_site(cls, site: Site) -> "Policy":
        r = site.raw.get("response", {}) or {}
        alt = r.get("altitude_m", {}) or {}
        p = cls()
        for k in ("min_severity", "cruise_mps", "drain_pct_per_min", "reserve_pct", "max_hold_min",
                  "geofence_margin_m", "orbit_radius_m"):
            if k in r:
                setattr(p, k, r[k])
        p.alt_person = alt.get("person", p.alt_person)
        p.alt_vehicle = alt.get("vehicle", p.alt_vehicle)
        p.alt_hazard = alt.get("hazard", p.alt_hazard)
        return p


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _hm(s: str) -> str:
    return s[11:16]


def _dist(a: dict, b: dict) -> float:
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


class Planner:
    def __init__(self, site: Site, policy: Policy | None = None):
        self.site = site
        self.p = policy or Policy.from_site(site)
        size = site.raw["site"]["size"]
        self.w, self.h = size["w"], size["h"]
        dock = site.zones.get("dock")
        self.dock = {"x": dock.x + dock.w / 2, "y": dock.y + dock.h / 2} if dock else {"x": 0.0, "y": 0.0}

    # ---------- geometry ----------
    def _fence(self, x: float, y: float) -> dict:
        m = self.p.geofence_margin_m
        return {"x": round(min(max(x, m), self.w - m), 1), "y": round(min(max(y, m), self.h - m), 1)}

    def _centre(self, zone_id: str) -> dict:
        z = self.site.zones[zone_id]
        return self._fence(z.x + z.w / 2, z.y + z.h / 2)

    def _orbit(self, c: dict, r: float, alt: float, n: int = 8) -> list[dict]:
        return [{**self._fence(c["x"] + r * math.cos(2 * math.pi * i / n), c["y"] + r * math.sin(2 * math.pi * i / n)),
                 "alt": alt, "kind": "orbit"} for i in range(n + 1)]

    # ---------- targets ----------
    def _mode(self, alert: dict) -> str:
        if alert["rule_id"] == "fire_or_smoke" or (alert.get("entity_id") or "").startswith("H-"):
            return "hazard"
        if (alert.get("entity_id") or "").startswith("V-"):
            return "vehicle"
        return "person"

    def _alt(self, mode: str) -> float:
        return {"hazard": self.p.alt_hazard, "vehicle": self.p.alt_vehicle}.get(mode, self.p.alt_person)

    def _pattern(self, mode: str, target: dict, came_from: dict) -> tuple[list[dict], str]:
        alt = self._alt(mode)
        if mode == "hazard":
            # Stand off on the side the drone arrived from, away from smoke, and keep the fire and access route in frame.
            d = _dist(target, came_from) or 1.0
            k = 25.0 / d
            pt = self._fence(target["x"] + (came_from["x"] - target["x"]) * k, target["y"] + (came_from["y"] - target["y"]) * k)
            return [{**pt, "alt": alt, "kind": "hold"}], (f"stand off 25 m at {alt:.0f} m, thermal camera on, keep the "
                                                          "fire and the responders' access route in frame")
        if mode == "vehicle":
            pt = self._fence(target["x"], target["y"] - 12)
            return [{**pt, "alt": alt, "kind": "hold"}], (f"hold 12 m off at {alt:.0f} m with the number plate in frame, "
                                                          "follow the vehicle if it moves")
        r = self.p.orbit_radius_m
        return self._orbit(target, r, alt), (f"orbit at {r:.0f} m radius and {alt:.0f} m, spotlight on, keep the "
                                              "person in frame")

    # ---------- plan ----------
    def plan(self, inc: dict, results: list[dict] | None, start: dict | None = None) -> dict | None:
        """start: drone state {x, y, battery, where, source}; default = the mission telemetry at the trigger frame."""
        alerts = sorted(inc["alerts"], key=lambda a: (a["ts"], -SEV.index(a["severity"])))
        alerts = [a for a in alerts if a["rule_id"] not in NO_FLIGHT_RULES and a.get("zone") in self.site.zones]
        trig = next((a for a in alerts if SEV.index(a["severity"]) >= SEV.index(self.p.min_severity)), None)
        if not trig:
            return None
        frames = {r["frame"]["id"]: r for r in results or []}
        if start is None:
            f = frames.get(trig["frame_id"], {}).get("frame", {})
            if f.get("x") is None:
                start = {**self.dock, "battery": 100.0, "where": "the dock", "source": "dock"}
            else:
                start = {"x": f["x"], "y": f["y"], "battery": f.get("battery_pct") or 100.0,
                         "where": f.get("zone_name") or "patrol", "source": "patrol"}
        p = self.p
        cur = {"x": start["x"], "y": start["y"]}
        waypoints = [{**self._fence(cur["x"], cur["y"]), "alt": None, "kind": "start", "ts": trig["ts"]}]
        steps, updates = [], []
        mode = self._mode(trig)
        target = self._centre(trig["zone"])
        alt = self._alt(mode)
        leave = "Break off patrol" if start["source"] == "patrol" else "Launch from the dock"
        d0 = _dist(cur, target)
        if d0 < 20 and start["source"] == "patrol":
            steps.append({"ts": trig["ts"], "text": f"Already over {self.site.zone_name(trig['zone'])}: stay on the "
                                                     f"target instead of resuming the patrol route, at {alt:.0f} m."})
        else:
            where = f" over {start['where']}" if start["source"] == "patrol" else ""
            steps.append({"ts": trig["ts"], "text": f"{leave}{where} and climb to {alt:.0f} m."})
            steps.append({"ts": trig["ts"], "text": f"Fly to {self.site.zone_name(trig['zone'])}: {d0:.0f} m, "
                                                     f"about {max(1, round(d0 / p.cruise_mps))} s."})
        pattern, how = self._pattern(mode, target, cur)
        waypoints += [{**w, "ts": trig["ts"]} for w in [{**target, "alt": alt, "kind": "transit"}] + pattern]
        steps.append({"ts": trig["ts"], "text": f"On station: {how}."})
        if mode == "person":
            steps.append({"ts": trig["ts"], "text": "Loudspeaker warning prepared; it plays only if the operator approves it.",
                          "needs_approval": True})
        cur = pattern[-1]

        # Re-target as the incident develops: new zones, and entities leaving the property.
        last_zone, last_mode = trig["zone"], mode
        ent_ids = {e["id"] for e in inc.get("entities", [])}
        later = [("alert", a) for a in alerts if a["ts"] > trig["ts"] or (a["ts"] == trig["ts"] and a is not trig)]
        later += [("leaving", d) for fid in inc.get("frames", []) for r in [frames.get(fid)] if r
                  for d in r["detections"] if d["entity_id"] in ent_ids and d["action"] == "leaving"
                  and d["ts"] > trig["ts"]]
        later.sort(key=lambda x: x[1]["ts"])
        for kind, x in later:
            if kind == "alert":
                z, m = x["zone"], self._mode(x)
                if z == last_zone and m == last_mode:
                    continue
                tgt = self._centre(z)
                pattern, how = self._pattern(m, tgt, cur)
                who = x.get("entity_id") or "target"
                text = f"{_hm(x['ts'])} new alert ({x['rule_name']}, {who}) at {self.site.zone_name(z)}: re-target, {how}."
                updates.append({"ts": x["ts"], "alert_id": x["id"], "zone": z, "text": text})
                waypoints += [{**w, "ts": x["ts"]} for w in [{**tgt, "alt": self._alt(m), "kind": "transit"}] + pattern]
                cur, last_zone, last_mode = pattern[-1], z, m
            else:
                gate = self._centre(x["zone"]) if x.get("zone") in self.site.zones else self._centre("main_gate")
                what = "the plate and exit direction" if x["entity_id"].startswith("V-") else "which way they go"
                text = (f"{_hm(x['ts'])} {x['entity_id']} is leaving via {self.site.zone_name(x.get('zone'))}: follow to "
                        f"the boundary, record {what}, then stop. The drone does not leave the property.")
                updates.append({"ts": x["ts"], "alert_id": None, "zone": x.get("zone"), "text": text})
                waypoints.append({**gate, "alt": self._alt("vehicle"), "kind": "follow", "ts": x["ts"]})
                cur, last_zone = gate, x.get("zone")
                break  # the incident ends when they leave

        # Battery: transit there and back, then the longest hold the reserve allows.
        path = sum(_dist(a, b) for a, b in zip(waypoints, waypoints[1:]))
        home = _dist(cur, self.dock)
        fly_min = (path + home) / p.cruise_mps / 60
        usable = start["battery"] - p.reserve_pct - fly_min * p.drain_pct_per_min
        hold = math.floor(max(0.0, min(p.max_hold_min, usable / p.drain_pct_per_min)))  # round down: battery is a hard limit
        steps.append({"ts": None, "text": (f"Hold until the incident is closed, for up to {hold:.0f} min, then return to the dock "
                                           f"({home:.0f} m) with at least {p.reserve_pct:.0f}% battery."
                                           if hold >= 1 else
                                           f"Battery too low to hold on station: hand over to a guard and return to the dock.")})
        waypoints.append({**self.dock, "alt": None, "kind": "return", "ts": trig["ts"]})

        plan = {
            "id": inc["id"].replace("INC", "RSP"), "incident_id": inc["id"], "severity": inc["severity"],
            "trigger": {"alert_id": trig["id"], "frame_id": trig["frame_id"], "ts": trig["ts"],
                        "rule_name": trig["rule_name"], "zone": trig["zone"]},
            "mode": mode, "title": {"hazard": "Hazard overwatch", "vehicle": "Track vehicle",
                                    "person": "Orbit and observe"}[mode]
                                   + f": {self.site.zone_name(trig['zone'])}",
            "start": {"x": round(start["x"], 1), "y": round(start["y"], 1), "battery": round(start["battery"], 1),
                      "where": start["where"], "source": start["source"]},
            "dock": self.dock, "waypoints": waypoints, "steps": steps, "updates": updates,
            "distance_m": round(path + home), "transit_s": round(d0 / p.cruise_mps), "hold_max_min": round(hold),
            "battery": {"now": round(start["battery"]), "reserve": p.reserve_pct,
                        "after_flight_only": round(start["battery"] - fly_min * p.drain_pct_per_min)},
            "why": self._why(inc, trig),
            "limits": [f"Geofence: stays {p.geofence_margin_m:.0f} m inside the property boundary",
                       f"Altitude {min(p.alt_person, p.alt_vehicle, p.alt_hazard):.0f}–"
                       f"{max(p.alt_person, p.alt_vehicle, p.alt_hazard):.0f} m",
                       f"Lands with ≥{p.reserve_pct:.0f}% battery",
                       "Flies only after operator approval"],
            "coverage": self._coverage(inc, trig, results) if start["source"] == "patrol" else None,
            "simulated": True,
        }
        return plan

    def _why(self, inc: dict, trig: dict) -> list[str]:
        why = [f"{inc['severity'].capitalize()} incident {inc['id']}: {trig['rule_name']} at {_hm(trig['ts'])}."]
        unknown = [e["label"] for e in inc.get("entities", []) if not e.get("allowlist") and e["id"][0] in "PV"]
        if unknown:
            why.append(f"Not on the allowlist: {', '.join(unknown[:3])}.")
        if self.site.after_hours(_dt(trig["ts"])):
            why.append("After hours: no staff on site to check in person.")
        if inc["kind"] == "Fire":
            why.append("A fire can spread fast; responders need a live view from above.")
        return why

    def _coverage(self, inc: dict, trig: dict, results: list[dict] | None) -> dict | None:
        """What the scripted patrol actually saw between the trigger and the end of the incident."""
        if not results:
            return None
        t0, t1 = _dt(trig["ts"]), _dt(inc["end"]) + timedelta(minutes=1)
        ent_ids = {e["id"] for e in inc.get("entities", [])}
        win = [r for r in results if t0 <= _dt(r["frame"]["ts"]) < t1]
        if not win:
            return None
        seen = [r for r in win if any(d["entity_id"] in ent_ids for d in r["detections"])]
        away = Counter(r["frame"]["zone_name"] for r in win if r not in seen and r["frame"].get("zone") not in
                       {z["id"] for z in inc.get("zones", [])})
        minutes = max(1, round((t1 - t0).total_seconds() / 60))
        return {"from": trig["ts"], "to": inc["end"], "minutes": minutes, "frames": len(win),
                "patrol_frames_with_target": len(seen),
                "patrol_looking_elsewhere": len([r for r in win if r not in seen]),
                "elsewhere_zones": [z for z, _ in away.most_common(4)]}


def plan_responses(incidents: list[dict], results: list[dict] | None, site: Site,
                   start: dict | None = None) -> list[dict]:
    planner = Planner(site)
    out = []
    for inc in incidents:
        plan = planner.plan(inc, results, start=start)
        if plan:
            out.append(plan)
    return out
