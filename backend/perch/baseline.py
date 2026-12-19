"""Pattern-of-life baseline: what is normal for this property, learned from prior days.

Used to give alerts context a rule alone cannot: "this vehicle has never been here before",
"after-hours vehicle activity happened on 1 of the last 14 nights".
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path

from .config import DATA, Site, in_window
from .memory import attrs_match
from .perception import Detection


@dataclass
class HistSighting:
    ts: datetime
    cls: str
    attrs: dict
    zone: str


class Baseline:
    def __init__(self, site: Site, path: Path | None = None):
        self.site = site
        p = path or DATA / "history_14d.jsonl"
        self.rows: list[HistSighting] = []
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                self.rows.append(HistSighting(datetime.fromisoformat(r["ts"]), r["cls"], r["attrs"], r["zone"]))
        # an operational day runs 06:00-06:00, so a 01:00 guard round belongs to the previous day
        self.days = len({(r.ts - timedelta(hours=6)).date() for r in self.rows})

    def entity_profile(self, cls: str, attrs: dict) -> dict:
        """How often and when this entity appeared in the history window."""
        seen = [r for r in self.rows if r.cls == cls and attrs_match(cls, attrs, r.attrs)]
        if not seen:
            return {"days_seen": 0, "history_days": self.days, "usual_hours": None, "after_hours_sightings": 0}
        # Operational day starts 06:00, so a night guard's 19:00 and 04:00 rounds count as one day
        # and their usual window reads 19:00–05:00 rather than 01:00–23:00.
        op = [(r.ts.hour - 6) % 24 for r in seen]
        lo, hi = (min(op) + 6) % 24, (max(op) + 7) % 24
        return {
            "days_seen": len({(r.ts - timedelta(hours=6)).date() for r in seen}),
            "history_days": self.days,
            "usual_hours": f"{lo:02d}:00–{hi:02d}:00",
            "after_hours_sightings": sum(1 for r in seen if self.site.after_hours(r.ts)),
        }

    def _is_known(self, r: HistSighting) -> bool:
        return any(k.match.get("cls") == r.cls and all(r.attrs.get(a) == v for a, v in k.match.items() if a != "cls")
                   for k in self.site.known)

    def site_activity(self, cls: str, start: time, end: time) -> dict:
        """On how many nights did an *unknown* `cls` appear in [start, end)? Plus examples."""
        hits = [r for r in self.rows if r.cls == cls and in_window(r.ts, start, end) and not self._is_known(r)]
        # a sighting after midnight belongs to the previous evening's night
        nights = {(r.ts - timedelta(hours=12)).date() for r in hits}
        examples = []
        for r in hits[:3]:
            a = {k: r.attrs.get(k) for k in ("type", "color", "make", "model", "attire", "gender")}
            examples.append(f"{Detection(r.cls, **a).describe().lower()} on {r.ts:%b %d} at {r.ts:%H:%M}")
        return {"nights_with_activity": len(nights), "history_days": self.days, "examples": examples}

    def context_for(self, cls: str, attrs: dict, ts: datetime) -> dict:
        prof = self.entity_profile(cls, attrs)
        ctx = {"entity": prof}
        if cls in ("vehicle", "person") and self.site.after_hours(ts):
            ctx["after_hours_" + cls] = self.site_activity(cls, time(22, 0), time(5, 30)) if self.site.is_night(ts) \
                else self.site_activity(cls, self.site.business_end, self.site.business_start)
        return ctx
