"""Generate 14 days of prior sightings (the property's 'pattern of life').

Output: backend/data/history_14d.jsonl, one sighting per line:
  {"ts": ISO, "cls": ..., "attrs": {...}, "zone": ...}
The agent compares today's activity with this history ("first time after 22:00 in 14 nights").
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
rng = random.Random(42)
MISSION_DAY = datetime(2026, 12, 17)

COROLLA = {"type": "car", "color": "silver", "make": "toyota", "model": "corolla", "plate": "MH12AB1234"}
FRESHCO = {"type": "box_truck", "color": "white", "make": "isuzu"}
HIVIS = {"attire": "hi-vis vest", "gender": "woman"}
GUARD = {"attire": "black uniform", "gender": "guard"}
COURIER = {"attire": "brown uniform", "gender": "courier"}
WHITE_VAN = {"type": "van", "color": "white"}

rows = []


def at(day: datetime, hh: int, mm: int, jitter: int = 10) -> datetime:
    return day + timedelta(hours=hh, minutes=mm + rng.randint(-jitter, jitter))


def add(ts, cls, attrs, zone):
    rows.append({"ts": ts.isoformat(), "cls": cls, "attrs": attrs, "zone": zone})


for back in range(14, 0, -1):
    day = MISSION_DAY - timedelta(days=back)
    weekday = day.weekday()  # 0 = Monday
    if weekday < 6:  # staff Mon-Sat
        add(at(day, 7, 45), "vehicle", COROLLA, "main_gate")
        add(at(day, 7, 50), "person", HIVIS, "parking")
        add(at(day, 12, 30, 60), "person", HIVIS, "loading_bay")
        add(at(day, 17, 35), "vehicle", COROLLA, "main_gate")
        add(at(day, 9, 20, 20), "vehicle", FRESHCO, "main_gate")
        add(at(day, 9, 35, 20), "vehicle", FRESHCO, "loading_bay")
    if rng.random() < 0.6:
        add(at(day, 12, 0, 90), "person", COURIER, "main_gate")
    for hh in (19, 22, 1, 4):  # night guard rounds
        d = day if hh >= 12 else day + timedelta(days=1)
        add(at(d, hh, 15, 15), "person", GUARD, rng.choice(["warehouse_door", "loading_bay", "north_fence"]))
    if rng.random() < 0.3:
        add(at(day, 14, 0, 120), "animal", {"type": "dog"}, "parking")

# One genuine anomaly in history: a late van, 9 nights before the mission
odd = MISSION_DAY - timedelta(days=9)
add(odd + timedelta(hours=22, minutes=31), "vehicle", WHITE_VAN, "main_gate")
add(odd + timedelta(hours=22, minutes=40), "vehicle", WHITE_VAN, "loading_bay")

rows.sort(key=lambda r: r["ts"])
with (DATA / "history_14d.jsonl").open("w", encoding="utf-8") as fh:
    for r in rows:
        fh.write(json.dumps(r) + "\n")
print(f"history sightings: {len(rows)}")
