"""Score the agent against the mission's ground truth.

  perception   object-level precision/recall per frame (class + identifying attributes)
  identity     does each real-world object map to exactly one entity id (and vice versa)?
  alerts       precision/recall of raised alerts vs. expected alerts (rule + time window)
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta

from .config import DATA
from .store import Store

KEY_ATTRS = {"vehicle": ("color", "type"), "person": ("attire",), "animal": ("type",), "hazard": ("type",)}


def _key(cls: str, attrs: dict) -> tuple:
    return (cls, *[attrs.get(k) for k in KEY_ATTRS.get(cls, ())])


def _words(cls: str, attrs: dict) -> set:
    return {w for k in KEY_ATTRS.get(cls, ()) for w in str(attrs.get(k) or "").lower().replace("-", " ").split()}


def evaluate(store: Store, frames: list[dict], expected: list[dict] | None = None, lenient: bool = False) -> dict:
    """lenient=False: class AND identifying attributes must equal the ground truth (the default score).
    lenient=True: the right class counts as found; attributes only pick the best match within a frame
    (used for reworded captions, where 'gray hoodie' vs 'grey hoodie' is wording, not a missed object)."""
    expected = expected if expected is not None else json.loads((DATA / "expected_alerts.json").read_text())
    tp = fp = fn = 0
    gt_to_entities: dict[str, set] = defaultdict(set)
    entity_to_gt: dict[str, set] = defaultdict(set)
    for fr in frames:
        dets = store.detections(frame_id=fr["frame_id"])
        pred = [(_key(d["cls"], d), d["entity_id"], _words(d["cls"], d)) for d in dets]
        truth = [(_key(t["cls"], t), t.get("gt"), _words(t["cls"], t)) for t in fr.get("truth", [])]
        unmatched = list(pred)
        for tk, gt, tw in truth:
            if lenient:
                same = [p for p in unmatched if p[0][0] == tk[0]]
                m = max(same, key=lambda p: len(p[2] & tw), default=None)
            else:
                m = next((p for p in unmatched if p[0] == tk), None)
            if m:
                tp += 1
                unmatched.remove(m)
                if gt:
                    gt_to_entities[gt].add(m[1])
                    entity_to_gt[m[1]].add(gt)
            else:
                fn += 1
        fp += len(unmatched)
    perception = {"precision": tp / (tp + fp) if tp + fp else 1.0, "recall": tp / (tp + fn) if tp + fn else 1.0,
                  "true_positives": tp, "false_positives": fp, "false_negatives": fn}
    split = {gt: sorted(ids) for gt, ids in gt_to_entities.items() if len(ids) > 1}
    merged = {eid: sorted(gts) for eid, gts in entity_to_gt.items() if len(gts) > 1}
    identity = {"objects": len(gt_to_entities), "split_identities": split, "merged_identities": merged,
                "accuracy": 1 - (len(split) + len(merged)) / max(1, len(gt_to_entities))}

    day0 = datetime.fromisoformat(frames[0]["ts"]).replace(hour=0, minute=0, second=0)

    def window(e: dict) -> tuple[datetime, datetime]:
        def at(hhmm: str) -> datetime:
            h, m = map(int, hhmm.split(":"))
            d = day0 + timedelta(hours=h, minutes=m)
            return d + timedelta(days=1) if h < 6 else d  # mission runs 06:00 -> 06:00
        return at(e["start"]), at(e["end"]) + timedelta(seconds=59)

    raised = store.alerts()
    matched_exp, rows = set(), []
    for a in raised:
        ts = datetime.fromisoformat(a["ts"])
        hit = next((i for i, e in enumerate(expected) if e["rule"] == a["rule_id"]
                    and window(e)[0] <= ts <= window(e)[1]), None)
        if hit is not None:
            matched_exp.add(hit)
        rows.append({"ts": a["ts"], "rule": a["rule_id"], "severity": a["severity"], "correct": hit is not None})
    alert_tp = sum(r["correct"] for r in rows)
    missed = [e for i, e in enumerate(expected) if i not in matched_exp]
    alerts = {"precision": alert_tp / len(rows) if rows else 1.0, "recall": len(matched_exp) / len(expected) if expected else 1.0,
              "raised": len(rows), "expected": len(expected), "missed": missed,
              "false_alarms": [r for r in rows if not r["correct"]],
              "suppressed": len(store.alerts(include_suppressed=True)) - len(raised)}
    return {"perception": perception, "identity": identity, "alerts": alerts}
