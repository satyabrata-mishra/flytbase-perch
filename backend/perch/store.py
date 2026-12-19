"""Frame-by-frame index in SQLite (+ FTS5 full-text search).

Queryable by time range, object class/type, zone, entity and free text. SQLite is the right
size for one site; the same schema maps directly to Postgres/Timescale at fleet scale.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, description TEXT NOT NULL, zone TEXT, zone_name TEXT,
  lat REAL, lon REAL, x REAL, y REAL, alt_m REAL, heading_deg REAL, battery_pct REAL, mode TEXT,
  objects TEXT, image TEXT, source TEXT DEFAULT 'text'
);
CREATE INDEX IF NOT EXISTS ix_frames_ts ON frames(ts);
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(description, objects, zone_name, content='frames', content_rowid='id');
CREATE TABLE IF NOT EXISTS detections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id INTEGER, ts TEXT, entity_id TEXT, cls TEXT, type TEXT,
  color TEXT, make TEXT, model TEXT, plate TEXT, attire TEXT, action TEXT, zone TEXT, cues TEXT, summary TEXT
);
CREATE INDEX IF NOT EXISTS ix_det_ts ON detections(ts);
CREATE INDEX IF NOT EXISTS ix_det_cls ON detections(cls, type);
CREATE INDEX IF NOT EXISTS ix_det_entity ON detections(entity_id);
CREATE TABLE IF NOT EXISTS entities (
  id TEXT PRIMARY KEY, cls TEXT, label TEXT, attrs TEXT, known_label TEXT, first_seen TEXT, last_seen TEXT,
  sightings INTEGER, visits TEXT, zones TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, frame_id INTEGER, entity_id TEXT, type TEXT, zone TEXT, summary TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, frame_id INTEGER, entity_id TEXT, rule_id TEXT, rule_name TEXT,
  category TEXT, severity TEXT, zone TEXT, message TEXT, status TEXT, suppress_reason TEXT,
  headline TEXT, reasoning TEXT, recommendations TEXT, evidence TEXT, triage_source TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

# words people use -> (cls, types) in the index
OBJECT_SYNONYMS = {
    "truck": ("vehicle", ["pickup", "truck", "box_truck"]), "trucks": ("vehicle", ["pickup", "truck", "box_truck"]),
    "pickup": ("vehicle", ["pickup"]), "car": ("vehicle", ["car"]), "cars": ("vehicle", ["car"]),
    "van": ("vehicle", ["van"]), "vehicle": ("vehicle", None), "vehicles": ("vehicle", None),
    "person": ("person", None), "people": ("person", None), "persons": ("person", None),
    "man": ("person", None), "woman": ("person", None),
    "animal": ("animal", None), "animals": ("animal", None), "dog": ("animal", ["dog"]), "fox": ("animal", ["fox"]),
    "fire": ("hazard", ["fire"]), "smoke": ("hazard", ["smoke"]), "hazard": ("hazard", None),
}


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).unlink(missing_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()

    # ---------------- writes ----------------
    def add_frame(self, f: dict) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO frames (id, ts, description, zone, zone_name, lat, lon, x, y, alt_m, heading_deg, battery_pct,"
                " mode, objects, image, source) VALUES (:id,:ts,:description,:zone,:zone_name,:lat,:lon,:x,:y,:alt_m,"
                ":heading_deg,:battery_pct,:mode,:objects,:image,:source)", f)
            self.db.execute("INSERT INTO frames_fts(rowid, description, objects, zone_name) VALUES (?,?,?,?)",
                            (f["id"], f["description"], f["objects"], f["zone_name"]))

    def add_detection(self, d: dict) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO detections (frame_id, ts, entity_id, cls, type, color, make, model, plate, attire, action,"
                " zone, cues, summary) VALUES (:frame_id,:ts,:entity_id,:cls,:type,:color,:make,:model,:plate,:attire,"
                ":action,:zone,:cues,:summary)", d)

    def add_event(self, e: dict) -> None:
        with self.lock:
            self.db.execute("INSERT INTO events (ts, frame_id, entity_id, type, zone, summary) VALUES "
                            "(:ts,:frame_id,:entity_id,:type,:zone,:summary)", e)

    def add_alert(self, a: dict) -> int:
        with self.lock:
            a = {**a, "recommendations": json.dumps(a.get("recommendations") or []),
                 "evidence": json.dumps(a.get("evidence") or [])}
            cur = self.db.execute(
                "INSERT INTO alerts (ts, frame_id, entity_id, rule_id, rule_name, category, severity, zone, message, status,"
                " suppress_reason, headline, reasoning, recommendations, evidence, triage_source) VALUES (:ts,:frame_id,"
                ":entity_id,:rule_id,:rule_name,:category,:severity,:zone,:message,:status,:suppress_reason,:headline,"
                ":reasoning,:recommendations,:evidence,:triage_source)", a)
            return cur.lastrowid

    def upsert_entity(self, e: dict) -> None:
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO entities (id, cls, label, attrs, known_label, first_seen, last_seen, sightings,"
                " visits, zones) VALUES (:id,:cls,:label,:attrs,:known_label,:first_seen,:last_seen,:sightings,:visits,:zones)",
                {**e, "attrs": json.dumps(e["attrs"]), "visits": json.dumps(e["visits"]), "zones": json.dumps(e["zones"])})

    def set_meta(self, key: str, value) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))

    def commit(self) -> None:
        with self.lock:
            self.db.commit()

    # ---------------- reads ----------------
    def _rows(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def meta(self, key: str, default=None):
        rows = self._rows("SELECT value FROM meta WHERE key=?", (key,))
        return json.loads(rows[0]["value"]) if rows else default

    def frames(self, start: str | None = None, end: str | None = None, zone: str | None = None,
               q: str | None = None, obj: str | None = None, entity: str | None = None,
               limit: int = 500, offset: int = 0) -> list[dict]:
        """The index query: any combination of time range, zone, free text, object word and entity."""
        where, args = [], []
        if start:
            where.append("f.ts >= ?"); args.append(start)
        if end:
            where.append("f.ts <= ?"); args.append(end)
        if zone:
            where.append("f.zone = ?"); args.append(zone)
        if q:
            terms = " ".join(f'"{w}"' for w in q.replace('"', " ").split() if w)
            if terms:
                where.append("f.id IN (SELECT rowid FROM frames_fts WHERE frames_fts MATCH ?)"); args.append(terms)
        if obj:
            cls, types = OBJECT_SYNONYMS.get(obj.lower().strip(), (obj.lower().strip(), None))
            sub = "SELECT frame_id FROM detections WHERE cls = ?"
            args.append(cls)
            if types:
                sub += f" AND type IN ({','.join('?' * len(types))})"; args.extend(types)
            where.append(f"f.id IN ({sub})")
        if entity:
            where.append("f.id IN (SELECT frame_id FROM detections WHERE entity_id = ?)"); args.append(entity)
        sql = "SELECT f.* FROM frames f" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY f.ts LIMIT ? OFFSET ?"
        return self._rows(sql, (*args, limit, offset))

    def frame(self, frame_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM frames WHERE id=?", (frame_id,))
        if not rows:
            return None
        f = rows[0]
        f["detections"] = self._rows("SELECT * FROM detections WHERE frame_id=? ORDER BY id", (frame_id,))
        f["alerts"] = self.alerts(frame_id=frame_id, include_suppressed=True)
        return f

    def detections(self, frame_id: int | None = None, obj: str | None = None, entity: str | None = None,
                   start: str | None = None, end: str | None = None, limit: int = 1000) -> list[dict]:
        where, args = [], []
        if frame_id is not None:
            where.append("frame_id = ?"); args.append(frame_id)
        if obj:
            cls, types = OBJECT_SYNONYMS.get(obj.lower(), (obj.lower(), None))
            where.append("cls = ?"); args.append(cls)
            if types:
                where.append(f"type IN ({','.join('?' * len(types))})"); args.extend(types)
        if entity:
            where.append("entity_id = ?"); args.append(entity)
        if start:
            where.append("ts >= ?"); args.append(start)
        if end:
            where.append("ts <= ?"); args.append(end)
        sql = "SELECT * FROM detections" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts, id LIMIT ?"
        return self._rows(sql, (*args, limit))

    def events(self, entity: str | None = None, limit: int = 1000) -> list[dict]:
        if entity:
            return self._rows("SELECT * FROM events WHERE entity_id=? ORDER BY ts, id LIMIT ?", (entity, limit))
        return self._rows("SELECT * FROM events ORDER BY ts, id LIMIT ?", (limit,))

    def alerts(self, severity: str | None = None, frame_id: int | None = None, include_suppressed: bool = False,
               start: str | None = None, end: str | None = None) -> list[dict]:
        where, args = [], []
        if not include_suppressed:
            where.append("status = 'raised'")
        if severity:
            where.append("severity = ?"); args.append(severity)
        if frame_id is not None:
            where.append("frame_id = ?"); args.append(frame_id)
        if start:
            where.append("ts >= ?"); args.append(start)
        if end:
            where.append("ts <= ?"); args.append(end)
        rows = self._rows("SELECT * FROM alerts" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY ts, id", args)
        for r in rows:
            r["recommendations"] = json.loads(r["recommendations"] or "[]")
            r["evidence"] = json.loads(r["evidence"] or "[]")
        return rows

    def entities(self) -> list[dict]:
        rows = self._rows("SELECT * FROM entities ORDER BY first_seen")
        for r in rows:
            for k in ("attrs", "visits", "zones"):
                r[k] = json.loads(r[k])
        return rows

    def entity(self, entity_id: str) -> dict | None:
        rows = [e for e in self.entities() if e["id"] == entity_id]
        if not rows:
            return None
        e = rows[0]
        e["detections"] = self.detections(entity=entity_id)
        e["alerts"] = [a for a in self.alerts(include_suppressed=True) if a["entity_id"] == entity_id]
        return e

    def stats(self) -> dict:
        one = lambda sql: self._rows(sql)[0]["n"]
        return {
            "frames": one("SELECT COUNT(*) n FROM frames"),
            "detections": one("SELECT COUNT(*) n FROM detections"),
            "entities": one("SELECT COUNT(*) n FROM entities"),
            "alerts_raised": one("SELECT COUNT(*) n FROM alerts WHERE status='raised'"),
            "alerts_suppressed": one("SELECT COUNT(*) n FROM alerts WHERE status='suppressed'"),
            "by_class": {r["cls"]: r["n"] for r in self._rows(
                "SELECT cls, COUNT(DISTINCT entity_id) n FROM detections GROUP BY cls")},
        }
