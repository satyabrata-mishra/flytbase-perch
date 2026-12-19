"""Site configuration and time helpers shared by every pipeline stage."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    """Minimal .env reader (KEY=value lines). Real environment variables always win."""
    import os
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _hm(s: str) -> time:
    h, m = (int(x) for x in s.split(":"))
    return time(h, m)


def in_window(ts: datetime, start: time, end: time) -> bool:
    """True if ts's clock time is inside [start, end); handles windows crossing midnight."""
    t = ts.time()
    return start <= t < end if start <= end else (t >= start or t < end)


@dataclass
class Zone:
    id: str
    name: str
    kind: str
    x: float
    y: float
    w: float
    h: float


@dataclass
class KnownEntity:
    id: str
    label: str
    match: dict
    schedule_start: time
    schedule_end: time

    def in_schedule(self, ts: datetime) -> bool:
        return in_window(ts, self.schedule_start, self.schedule_end)


@dataclass
class Site:
    name: str
    zones: dict[str, Zone]
    known: list[KnownEntity]
    business_start: time
    business_end: time
    night_start: time
    night_end: time
    raw: dict = field(default_factory=dict)

    def after_hours(self, ts: datetime) -> bool:
        return not in_window(ts, self.business_start, self.business_end)

    def is_night(self, ts: datetime) -> bool:
        return in_window(ts, self.night_start, self.night_end)

    def zone_name(self, zone_id: str | None) -> str:
        return self.zones[zone_id].name if zone_id in self.zones else (zone_id or "unknown area")


@lru_cache(maxsize=4)
def load_site(path: str | None = None) -> Site:
    raw = yaml.safe_load(Path(path or DATA / "site.yaml").read_text(encoding="utf-8"))
    s = raw["site"]
    zones = {z["id"]: Zone(z["id"], z["name"], z["kind"], z["x"], z["y"], z["w"], z["h"]) for z in raw["zones"]}
    known = [
        KnownEntity(k["id"], k["label"], k["match"], _hm(k["schedule"]["start"]), _hm(k["schedule"]["end"]))
        for k in raw.get("known_entities", [])
    ]
    return Site(
        name=s["name"], zones=zones, known=known,
        business_start=_hm(s["business_hours"]["start"]), business_end=_hm(s["business_hours"]["end"]),
        night_start=_hm(s["night_hours"]["start"]), night_end=_hm(s["night_hours"]["end"]),
        raw=raw,
    )
