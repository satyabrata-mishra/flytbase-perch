"""Generate a simulated 24h drone mission for the Riverside Logistics Depot.

Output (backend/data/):
  mission_day1.jsonl  - one frame per line: timestamp, telemetry, text description, ground truth
  expected_alerts.json - the alerts a correct agent should raise (used by the eval harness)

The storyline is scripted (deterministic) and patrol filler frames are generated around it.
Ground truth (`truth`) is NEVER read by the agent; it exists only to score the agent.
"""
from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DAY0 = datetime(2026, 12, 17, 0, 0, 0)
rng = random.Random(17)

site = yaml.safe_load((DATA / "site.yaml").read_text())
ZONES = {z["id"]: z for z in site["zones"]}
ORIGIN = site["site"]["origin"]


def t(hhmm: str, day: int = 0) -> datetime:
    h, m, *s = (int(x) for x in hhmm.split(":"))
    return DAY0 + timedelta(days=day, hours=h, minutes=m, seconds=s[0] if s else 0)


def obj(cls, **kw):
    return {"cls": cls, **kw}


# ---------------------------------------------------------------------------
# Scripted storyline. Each entry: (time, zone, description, truth objects, tags)
# gt = ground-truth identity used to score entity resolution.
# ---------------------------------------------------------------------------
S = []


def add(ts, zone, desc, truth=(), tags=()):
    S.append({"ts": ts, "zone": zone, "description": desc, "truth": list(truth), "tags": list(tags)})


COROLLA = dict(type="car", color="silver", make="toyota", model="corolla", plate="MH12AB1234", gt="corolla")
FRESHCO = dict(type="box_truck", color="white", make="isuzu", gt="freshco")
F150 = dict(type="pickup", color="blue", make="ford", model="f150", gt="f150")
HIVIS = dict(attire="hi-vis vest", gt="staff_hivis")
HOODIE = dict(attire="grey hoodie", gt="hoodie_man")
GUARD = dict(attire="black uniform", gt="guard")
COURIER = dict(attire="brown uniform", gt="courier")
LOITERER = dict(attire="dark jacket", gt="loiterer")

# Morning: staff arrive
add(t("07:46"), "main_gate", "Silver Toyota Corolla, plate MH12AB1234, entering through the main gate.",
    [obj("vehicle", **COROLLA, action="entering")], ["routine"])
add(t("07:48"), "parking", "Silver Toyota Corolla parked in the parking lot. Woman in hi-vis vest walking towards the office.",
    [obj("vehicle", **COROLLA, action="parked"), obj("person", **HIVIS, action="walking")], ["routine"])
add(t("07:50"), "office", "Woman in hi-vis vest unlocking the office door.",
    [obj("person", **HIVIS, action="standing")], ["routine"])

# Known delivery inside its window
add(t("09:12"), "main_gate", "White Isuzu box truck entering the main gate, FreshCo logo on the side.",
    [obj("vehicle", **FRESHCO, action="entering")], ["routine", "delivery"])
add(t("09:15"), "loading_bay", "White Isuzu box truck reversing into the loading bay. Woman in hi-vis vest guiding it.",
    [obj("vehicle", **FRESHCO, action="parked"), obj("person", **HIVIS, action="standing")], ["routine", "delivery"])
add(t("09:24"), "loading_bay", "White box truck parked at the loading bay, pallets being unloaded by woman in hi-vis vest.",
    [obj("vehicle", **FRESHCO, action="parked"), obj("person", **HIVIS, action="working")], ["routine", "delivery"])
add(t("09:36"), "main_gate", "White Isuzu box truck leaving through the main gate.",
    [obj("vehicle", **FRESHCO, action="leaving")], ["routine", "delivery"])

# F150 first visit (business hours, unknown vehicle)
add(t("10:02"), "main_gate", "Blue Ford F150 pickup truck entering through the main gate, plate partially visible KA05.",
    [obj("vehicle", **F150, action="entering")], ["visitor"])
add(t("10:05"), "garage", "Blue Ford F150 parked next to the garage. Man in grey hoodie stepping out of the driver side.",
    [obj("vehicle", **F150, action="parked"), obj("person", **HOODIE, action="walking")], ["visitor"])
add(t("10:07"), "office", "Man in grey hoodie standing at the office entrance talking to woman in hi-vis vest.",
    [obj("person", **HOODIE, action="standing"), obj("person", **HIVIS, action="standing")], ["visitor"])
add(t("10:31"), "garage", "Man in grey hoodie getting back into the blue Ford F150 pickup by the garage.",
    [obj("person", **HOODIE, action="walking"), obj("vehicle", **F150, action="parked")], ["visitor"])
add(t("10:33"), "main_gate", "Blue Ford F150 pickup leaving through the main gate.",
    [obj("vehicle", **F150, action="leaving")], ["visitor"])

# Courier at the gate: short dwell, must NOT trigger loitering
add(t("12:15"), "main_gate", "Courier in brown uniform at the main gate holding a parcel.",
    [obj("person", **COURIER, action="standing")], ["routine", "near_miss"])
add(t("12:16"), "main_gate", "Courier in brown uniform handing a parcel to woman in hi-vis vest at the main gate.",
    [obj("person", **COURIER, action="standing"), obj("person", **HIVIS, action="standing")], ["routine", "near_miss"])
add(t("12:18"), "main_gate", "Courier in brown uniform walking away from the main gate along the road.",
    [obj("person", **COURIER, action="leaving")], ["routine", "near_miss"])

# Animal
add(t("13:42"), "parking", "Stray dog crossing the parking lot.",
    [obj("animal", type="dog", gt="dog", action="walking")], ["animal"])

# Staff leave
add(t("17:32"), "parking", "Woman in hi-vis vest walking to the silver Toyota Corolla in the parking lot.",
    [obj("person", **HIVIS, action="walking"), obj("vehicle", **COROLLA, action="parked")], ["routine"])
add(t("17:35"), "main_gate", "Silver Toyota Corolla leaving through the main gate.",
    [obj("vehicle", **COROLLA, action="leaving")], ["routine"])

# Evening: safety hazard
add(t("19:10"), "warehouse_door", "Security guard in black uniform patrolling past the warehouse door.",
    [obj("person", **GUARD, action="walking")], ["routine"])
add(t("19:14"), "warehouse_door", "Light smoke rising from a dumpster beside the warehouse door.",
    [obj("hazard", type="smoke", gt="dumpster_fire")], ["emergency"])
add(t("19:16"), "warehouse_door", "Smoke thickening near the warehouse door dumpster, small flames visible.",
    [obj("hazard", type="fire", gt="dumpster_fire")], ["emergency"])
add(t("19:19"), "warehouse_door", "Security guard in black uniform using a fire extinguisher on the dumpster.",
    [obj("person", **GUARD, action="working")], ["emergency"])
add(t("19:24"), "warehouse_door", "Dumpster fire extinguished, guard in black uniform standing by. No smoke visible.",
    [obj("person", **GUARD, action="standing")], ["emergency"])

# Night: F150 returns (the core "context" moment)
add(t("23:38"), "main_gate", "Blue Ford F150 pickup entering through the main gate with headlights off.",
    [obj("vehicle", **F150, action="entering")], ["intrusion"])
add(t("23:40"), "loading_bay", "Blue Ford F150 pickup parked at the loading bay, engine off.",
    [obj("vehicle", **F150, action="parked")], ["intrusion"])
add(t("23:43"), "loading_bay", "Blue F-150 still parked at the loading bay. Man in grey hoodie standing beside the pickup.",
    [obj("vehicle", **F150, action="parked"), obj("person", **HOODIE, action="standing")], ["intrusion"])
add(t("23:46"), "warehouse_door", "Man in grey hoodie at the warehouse door, trying the handle.",
    [obj("person", **HOODIE, action="standing")], ["intrusion"])
add(t("23:49"), "warehouse_door", "Man in grey hoodie still at the warehouse door, looking around.",
    [obj("person", **HOODIE, action="standing")], ["intrusion"])
add(t("23:52"), "loading_bay", "Blue Ford pickup still idle at the loading bay, man in grey hoodie walking back to it.",
    [obj("vehicle", **F150, action="parked"), obj("person", **HOODIE, action="walking")], ["intrusion"])
add(t("23:55"), "main_gate", "Blue Ford F150 pickup leaving through the main gate, headlights still off.",
    [obj("vehicle", **F150, action="leaving")], ["intrusion"])

# Midnight loiterer at the main gate
add(t("00:01", 1), "main_gate", "Person in dark jacket standing outside the main gate.",
    [obj("person", **LOITERER, action="standing")], ["loitering"])
add(t("00:03", 1), "main_gate", "Person in dark jacket still at the main gate, looking through the bars.",
    [obj("person", **LOITERER, action="standing")], ["loitering"])
add(t("00:05", 1), "main_gate", "Person in dark jacket pacing along the main gate.",
    [obj("person", **LOITERER, action="walking")], ["loitering"])
add(t("00:07", 1), "main_gate", "Person in dark jacket standing at the main gate, using a phone.",
    [obj("person", **LOITERER, action="standing")], ["loitering"])
add(t("00:10", 1), "main_gate", "Person in dark jacket walking away from the main gate heading east.",
    [obj("person", **LOITERER, action="leaving")], ["loitering"])

# Wildlife at night
add(t("02:14", 1), "north_fence", "Fox moving along the north perimeter fence.",
    [obj("animal", type="fox", gt="fox", action="walking")], ["animal"])

# ---------------------------------------------------------------------------
# Patrol sorties: (start, end, reason). Filler frames every 60 s, cycling the route.
# ---------------------------------------------------------------------------
ROUTE = ["main_gate", "parking", "office", "garage", "loading_bay", "warehouse_door", "substation", "north_fence"]
SORTIES = [
    (t("06:00"), t("06:16"), "dawn patrol"),
    (t("07:42"), t("07:56"), "gate trigger"),
    (t("09:08"), t("09:40"), "gate trigger"),
    (t("10:00"), t("10:36"), "gate trigger"),
    (t("12:12"), t("12:22"), "gate trigger"),
    (t("13:30"), t("15:08"), "extended perimeter survey"),  # drains battery -> low-battery RTD
    (t("17:30"), t("17:40"), "gate trigger"),
    (t("19:05"), t("19:30"), "evening patrol"),
    (t("21:00"), t("21:12"), "lock-up check"),
    (t("23:36"), t("23:58"), "gate trigger"),
    (t("23:59"), t("00:14", 1), "gate trigger"),
    (t("02:10", 1), t("02:20", 1), "night patrol"),
    (t("05:30", 1), t("05:42", 1), "pre-dawn patrol"),
]

QUIET = {
    "main_gate": ["Main gate closed, road outside empty.", "Main gate closed, no movement at the entrance."],
    "parking": ["Parking lot, no movement.", "Parking lot quiet, no people visible."],
    "office": ["Office entrance, door closed, nobody outside.", "Office building, no activity."],
    "garage": ["Garage doors closed, area clear.", "Garage area, no activity."],
    "loading_bay": ["Loading bay empty.", "Loading bay clear, shutters down."],
    "warehouse_door": ["Warehouse door closed, area clear.", "Warehouse door, no activity."],
    "substation": ["Electrical substation fenced and closed, no one inside.", "Substation area clear."],
    "north_fence": ["North perimeter fence intact, no movement.", "North fence line clear."],
}
DAY_EXTRA = {"parking": "Silver Toyota Corolla parked in the parking lot."}

frames = []
scripted_times = {s["ts"] for s in S}


def parked_corolla(ts):
    return t("07:48") <= ts <= t("17:34")


for start, end, reason in SORTIES:
    ts, i = start, rng.randrange(len(ROUTE))
    while ts <= end:
        if not any(abs((ts - st).total_seconds()) < 45 for st in scripted_times):
            zone = ROUTE[i % len(ROUTE)]
            desc = rng.choice(QUIET[zone])
            truth = []
            if zone == "parking" and parked_corolla(ts):
                desc = DAY_EXTRA["parking"] + " " + desc.replace("Parking lot, no movement.", "No movement.")
                truth = [obj("vehicle", **COROLLA, action="parked")]
            frames.append({"ts": ts, "zone": zone, "description": desc, "truth": truth, "tags": ["patrol"], "sortie": reason})
            i += 1
        ts += timedelta(seconds=60)

for s in S:
    frames.append({**s, "sortie": "event"})
frames.sort(key=lambda f: f["ts"])

# ---------------------------------------------------------------------------
# Telemetry: position over the camera zone, altitude, battery, mode.
# Battery drains 0.85 %/min in flight, charges 1.2 %/min when docked.
# The drone returns to dock automatically when battery < 25 %.
# ---------------------------------------------------------------------------
DOCK = ZONES["dock"]


def latlon(x, y):
    lat = ORIGIN["lat"] + y / 111_320
    lon = ORIGIN["lon"] + x / (111_320 * math.cos(math.radians(ORIGIN["lat"])))
    return round(lat, 6), round(lon, 6)


battery, prev_ts, prev_xy = 100.0, None, (DOCK["x"] + 5, DOCK["y"] + 5)
out, rtd_until = [], None
for n, f in enumerate(frames, 1):
    ts = f["ts"]
    if prev_ts is not None:
        gap = (ts - prev_ts).total_seconds() / 60
        if gap <= 3:
            battery -= 0.85 * gap
        else:
            battery = min(100.0, battery + 1.2 * max(0.0, gap - 2) - 0.85 * 2)
    z = ZONES[f["zone"]]
    x = z["x"] + z["w"] / 2 + rng.uniform(-4, 4)
    y = z["y"] + z["h"] / 2 + rng.uniform(-4, 4)
    heading = (math.degrees(math.atan2(x - prev_xy[0], y - prev_xy[1])) + 360) % 360
    mode = "patrol" if f["sortie"] != "event" else "track"
    lat, lon = latlon(x, y)
    tags = list(f["tags"])
    if battery < 25 and rtd_until is None:
        mode, tags = "return_to_dock", tags + ["low_battery"]
        rtd_until = ts
    out.append({
        "frame_id": n,
        "ts": ts.isoformat(),
        "telemetry": {
            "lat": lat, "lon": lon, "x": round(x, 1), "y": round(y, 1),
            "alt_m": round(rng.uniform(38, 55), 1), "heading_deg": round(heading),
            "battery_pct": round(battery, 1), "mode": mode, "camera_zone": f["zone"],
        },
        "description": f["description"],
        "truth": f["truth"],
        "tags": tags,
    })
    prev_ts, prev_xy = ts, (x, y)
    if rtd_until is not None and mode == "return_to_dock":
        # the rest of this sortie is skipped: drone flies home and charges
        pass

# Drop the remaining frames of the drained sortie after RTD (drone is charging)
if rtd_until is not None:
    survey_end = t("15:08")
    out = [fr for fr in out if not (rtd_until < datetime.fromisoformat(fr["ts"]) <= survey_end)]
    for i, fr in enumerate(out, 1):
        fr["frame_id"] = i

with (DATA / "mission_day1.jsonl").open("w", encoding="utf-8") as fh:
    for fr in out:
        fh.write(json.dumps(fr) + "\n")

expected = [
    {"rule": "new_vehicle", "start": "10:02", "end": "10:03", "gt": "f150"},
    {"rule": "fire_or_smoke", "start": "19:14", "end": "19:20", "zone": "warehouse_door"},
    {"rule": "repeat_vehicle", "start": "23:38", "end": "23:41", "gt": "f150"},
    {"rule": "vehicle_after_hours", "start": "23:38", "end": "23:41", "gt": "f150"},
    {"rule": "person_after_hours", "start": "23:43", "end": "23:47", "gt": "hoodie_man"},
    {"rule": "restricted_access_attempt", "start": "23:46", "end": "23:50", "gt": "hoodie_man"},
    {"rule": "vehicle_idle_after_hours", "start": "23:48", "end": "23:56", "gt": "f150"},
    {"rule": "person_after_hours", "start": "00:01", "end": "00:02", "gt": "loiterer"},
    {"rule": "loitering", "start": "00:04", "end": "00:08", "gt": "loiterer"},
    {"rule": "drone_low_battery", "start": "13:30", "end": "15:30"},
]
(DATA / "expected_alerts.json").write_text(json.dumps(expected, indent=2))

low = [fr for fr in out if "low_battery" in fr["tags"]]
print(f"frames={len(out)} scripted={len(S)} low_battery_at={[fr['ts'] for fr in low]}")
print(f"min battery={min(fr['telemetry']['battery_pct'] for fr in out)}")
