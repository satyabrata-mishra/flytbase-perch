"""Declarative rules engine. Rules live in data/rules.yaml; this module only evaluates them."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from .config import DATA

SEVERITY_ORDER = ["info", "low", "medium", "high", "critical"]


@dataclass
class Rule:
    id: str
    name: str
    category: str
    severity: str
    when: dict
    message: str
    scope: str = "entity"
    cooldown_min: float = 30
    suppress_if_known: bool = False
    severity_if_night: str | None = None

    @property
    def frame_level(self) -> bool:
        """Rules with no object condition are evaluated once per frame (e.g. telemetry)."""
        return "cls" not in self.when


@dataclass
class RuleContext:
    """Everything a rule may look at, flattened for one detection (or one frame)."""
    ts: datetime
    frame_id: int
    cls: str | None = None
    type: str | None = None
    zone: str | None = None
    zone_kind: str | None = None
    action: str | None = None
    cues: list[str] = field(default_factory=list)
    after_hours: bool = False
    night: bool = False
    new_entity: bool = False
    dwell_min: float = 0.0
    visits_24h: int = 0
    known_in_schedule: bool = False
    battery: float | None = None
    secs_since_other_entry: float | None = None  # another entity came through the same entry this recently
    entity_id: str | None = None
    color: str | None = None
    attire: str | None = None
    known: bool = False            # matches an allowlist entry (in or out of its schedule)
    subject: str = ""
    zone_name: str = ""


@dataclass
class RuleHit:
    rule: Rule
    ctx: RuleContext
    severity: str
    message: str
    suppressed: bool
    suppress_reason: str | None = None


def load_rules(path: Path | None = None) -> list[Rule]:
    raw = yaml.safe_load((path or DATA / "rules.yaml").read_text(encoding="utf-8"))
    return [Rule(**r) for r in raw["rules"]]


def _in_window(t: datetime, window: list[str]) -> bool:
    """window = ["HH:MM", "HH:MM"]; may cross midnight (["21:00", "05:00"])."""
    lo, hi = (int(x[:2]) * 60 + int(x[3:5]) for x in window)
    m = t.hour * 60 + t.minute
    return lo <= m < hi if lo <= hi else (m >= lo or m < hi)


def _matches(rule: Rule, c: RuleContext) -> bool:
    w = rule.when
    checks = {
        "cls": lambda v: c.cls in v,
        "type": lambda v: c.type in v,
        "zone": lambda v: c.zone in v,
        "zone_kind": lambda v: c.zone_kind in v,
        "action": lambda v: c.action in v,
        "cue_any": lambda v: bool(set(v) & set(c.cues)),
        "after_hours": lambda v: c.after_hours == v,
        "night": lambda v: c.night == v,
        "new_entity": lambda v: c.new_entity == v,
        "min_dwell_min": lambda v: c.dwell_min >= v,
        "min_visits_24h": lambda v: c.visits_24h >= v,
        "battery_below": lambda v: c.battery is not None and c.battery < v,
        "max_secs_after_other_entry": lambda v: c.secs_since_other_entry is not None and c.secs_since_other_entry <= v,
        "time_between": lambda v: _in_window(c.ts, v),
        "color": lambda v: c.color in v,
        "attire_any": lambda v: bool(c.attire) and any(w in c.attire.split() for w in v),
        "known": lambda v: c.known == v,
    }
    for key, val in w.items():
        if key not in checks:
            raise ValueError(f"rule {rule.id}: unknown condition '{key}'")
        if not checks[key](val):
            return False
    return True


class RulesEngine:
    def __init__(self, rules: list[Rule] | None = None):
        self.rules = rules if rules is not None else load_rules()
        self._last_fired: dict[tuple, datetime] = {}

    def _key(self, rule: Rule, c: RuleContext) -> tuple:
        if rule.scope == "global":
            return (rule.id,)
        if rule.scope == "zone":
            return (rule.id, c.zone, c.type)  # smoke and fire in one zone are separate alerts
        return (rule.id, c.entity_id)

    def evaluate(self, ctx: RuleContext, frame_level: bool = False) -> list[RuleHit]:
        hits = []
        for rule in self.rules:
            if rule.frame_level != frame_level or not _matches(rule, ctx):
                continue
            key = self._key(rule, ctx)
            last = self._last_fired.get(key)
            if last and ctx.ts - last < timedelta(minutes=rule.cooldown_min):
                continue
            self._last_fired[key] = ctx.ts
            sev = rule.severity_if_night if (rule.severity_if_night and ctx.night) else rule.severity
            msg = rule.message.format(subject=ctx.subject, zone=ctx.zone_name, dwell=round(ctx.dwell_min),
                                      visits=ctx.visits_24h, battery=round(ctx.battery or 0))
            suppressed = rule.suppress_if_known and ctx.known_in_schedule
            reason = "Known entity inside its usual schedule" if suppressed else None
            hits.append(RuleHit(rule, ctx, sev, msg, suppressed, reason))
        return hits
