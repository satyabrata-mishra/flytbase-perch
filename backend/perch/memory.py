"""Entity memory: decides whether a detection is something the agent has seen before.

This is what lets the agent say "the blue F150 entered *twice* today" rather than "a truck".
Each detection is resolved to a persistent Entity by attribute matching:
  vehicles  plate wins; otherwise >=2 agreeing attributes and no conflicting ones
  people    attire must agree (the only stable cue in a caption), gender must not conflict
  animals   same species within 10 min (no long-term identity)
  hazards   same zone within 15 min (smoke -> fire is one incident)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import Site
from .perception import Detection

VEHICLE_KEYS = ("color", "make", "model", "type")
PREFIX = {"vehicle": "V", "person": "P", "animal": "A", "hazard": "H"}
# how long an unobserved object is assumed to stay in the same zone (for dwell time)
ZONE_TOLERANCE = {"vehicle": timedelta(minutes=20), "person": timedelta(minutes=6)}
VISIT_GAP = timedelta(hours=3)


def _same(key: str, va, vb) -> bool:
    """'truck' is a less specific word for a box truck or a pickup, not a different vehicle."""
    return va == vb or (key == "type" and bool(va) and bool(vb) and
                        ({va, vb} <= {"pickup", "truck"} or {va, vb} <= {"box_truck", "truck"}))


def attrs_match(cls: str, a: dict, b: dict) -> bool:
    """Do two attribute sets describe the same physical object?"""
    if cls == "vehicle":
        if a.get("plate") and b.get("plate"):
            pa, pb = a["plate"], b["plate"]
            if pa.startswith(pb) or pb.startswith(pa):
                return True
            return False
        agree = 0
        for k in VEHICLE_KEYS:
            va, vb = a.get(k), b.get(k)
            if va and vb:
                if not _same(k, va, vb):
                    return False
                agree += 1
        return agree >= 2
    if cls == "person":
        if not a.get("attire") or not b.get("attire") or a["attire"] != b["attire"]:
            return False
        ga, gb = a.get("gender"), b.get("gender")
        gendered = {"man", "woman"}
        return not (ga in gendered and gb in gendered and ga != gb)
    if cls == "animal":
        return a.get("type") == b.get("type")
    return True


@dataclass
class Sighting:
    frame_id: int
    ts: datetime
    zone: str | None
    action: str


@dataclass
class Visit:
    start: datetime
    end: datetime
    entered: bool  # seen coming through the gate


@dataclass
class Entity:
    id: str
    cls: str
    attrs: dict
    label: str
    first_seen: datetime
    last_seen: datetime
    known_id: str | None = None
    known_label: str | None = None
    known_in_schedule: bool = False
    sightings: list[Sighting] = field(default_factory=list)
    visits: list[Visit] = field(default_factory=list)
    zone: str | None = None
    zone_since: datetime | None = None
    last_action: str = "present"

    def dwell_min(self, now: datetime) -> float:
        return 0.0 if not self.zone_since else (now - self.zone_since).total_seconds() / 60

    def visits_within(self, now: datetime, hours: int = 24) -> int:
        return sum(1 for v in self.visits if now - v.start <= timedelta(hours=hours))

    def to_dict(self) -> dict:
        return {
            "id": self.id, "cls": self.cls, "label": self.label, "attrs": self.attrs,
            "first_seen": self.first_seen.isoformat(), "last_seen": self.last_seen.isoformat(),
            "known_id": self.known_id, "known_label": self.known_label,
            "sightings": len(self.sightings), "visits": [
                {"start": v.start.isoformat(), "end": v.end.isoformat(), "entered": v.entered} for v in self.visits],
            "zones": sorted({s.zone for s in self.sightings if s.zone}),
        }


@dataclass
class Resolution:
    entity: Entity
    is_new: bool
    visit_started: bool


class EntityMemory:
    def __init__(self, site: Site):
        self.site = site
        self.entities: dict[str, Entity] = {}
        self._counters: dict[str, int] = {}

    def _new_id(self, cls: str) -> str:
        self._counters[cls] = self._counters.get(cls, 0) + 1
        return f"{PREFIX.get(cls, 'X')}-{self._counters[cls]:02d}"

    def _candidates(self, det: Detection, ts: datetime):
        attrs = _attrs(det)
        for e in sorted(self.entities.values(), key=lambda e: e.last_seen, reverse=True):
            if e.cls != det.cls:
                continue
            if det.cls == "animal" and ts - e.last_seen > timedelta(minutes=10):
                continue
            if det.cls == "hazard":
                if e.zone == det.zone and ts - e.last_seen <= timedelta(minutes=15):
                    yield e
                continue
            if attrs_match(det.cls, attrs, e.attrs):
                yield e

    def link_known(self, e: Entity, ts: datetime) -> None:
        for k in self.site.known:
            m = k.match
            if m.get("cls") != e.cls:
                continue
            if all(_same(key, e.attrs.get(key), val) for key, val in m.items() if key != "cls"):
                e.known_id, e.known_label = k.id, k.label
                e.known_in_schedule = k.in_schedule(ts)
                return
        e.known_id = e.known_label = None
        e.known_in_schedule = False

    def resolve(self, det: Detection, ts: datetime, frame_id: int) -> Resolution:
        attrs = _attrs(det)
        entity = next(self._candidates(det, ts), None)
        is_new = entity is None
        if is_new:
            entity = Entity(self._new_id(det.cls), det.cls, attrs, "", ts, ts)
            self.entities[entity.id] = entity
        else:
            for k, v in attrs.items():  # enrich with newly observed attributes
                if v and not entity.attrs.get(k):
                    entity.attrs[k] = v
            if det.cls == "hazard" and det.type == "fire":
                entity.attrs["type"] = "fire"  # escalate the incident's type, never downgrade
        entity.label = f"{entity.id} · {Detection(det.cls, **{k: entity.attrs.get(k) for k in ('type', 'color', 'make', 'model', 'attire', 'gender')}).describe()}"

        # visits: a new visit starts on first sighting, after an explicit exit, or after a long gap
        visit_started = is_new or entity.last_action == "leaving" or ts - entity.last_seen > VISIT_GAP
        if visit_started:
            entity.visits.append(Visit(ts, ts, det.action == "entering"))
        else:
            entity.visits[-1].end = ts
            entity.visits[-1].entered |= det.action == "entering"

        # dwell: continuous presence in one zone, tolerating short unobserved gaps
        tol = ZONE_TOLERANCE.get(det.cls, timedelta(minutes=6))
        if entity.zone != det.zone or entity.zone_since is None or ts - entity.last_seen > tol or visit_started:
            entity.zone, entity.zone_since = det.zone, ts

        entity.sightings.append(Sighting(frame_id, ts, det.zone, det.action))
        entity.last_seen, entity.last_action = ts, det.action
        self.link_known(entity, ts)
        return Resolution(entity, is_new, visit_started)


def _attrs(det: Detection) -> dict:
    keys = ("type", "color", "make", "model", "plate", "attire", "gender")
    return {k: getattr(det, k) for k in keys if getattr(det, k)}
