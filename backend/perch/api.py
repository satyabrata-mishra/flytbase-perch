"""HTTP API + static dashboard. Run: uvicorn perch.api:app --port 8000"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import Agent
from .config import DATA, ROOT, load_site
from .evaluate import evaluate
from .incidents import build_incidents
from . import nl_rules
from .response import Planner, plan_responses
from .rules import RulesEngine, load_rules
from .llm import get_llm
from .pipeline import Pipeline, load_frames
from .store import Store
from .summary import mission_summary

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("perch.api")
MISSION_FILE = DATA / "mission_day1.jsonl"
STATE: dict = {}


def build_mission() -> None:
    t0 = time.perf_counter()
    site = load_site()
    frames = load_frames(MISSION_FILE)
    store = Store()
    results = Pipeline(store, site).run(frames)
    llm = get_llm()
    incidents = build_incidents(store, site, llm)
    STATE.update(site=site, store=store, frames=frames, results=results, incidents=incidents, custom_rules=[],
                 agent=Agent(store, site.name, llm, incidents=incidents), summary=mission_summary(store, llm),
                 responses=plan_responses(incidents, results, site),
                 evaluation=evaluate(store, frames), build_ms=round((time.perf_counter() - t0) * 1000))
    log.info("mission built: %d frames in %d ms (llm live=%s)", len(frames), STATE["build_ms"], llm.live)


@asynccontextmanager
async def lifespan(_: FastAPI):
    build_mission()
    yield


app = FastAPI(title="Perch: Drone Security Analyst Agent", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def no_stale_pages(request: Request, call_next):
    """HTML pages must be revalidated, or browsers keep showing an old dashboard after a redeploy.
    Hashed assets under /_next/static/ stay cacheable."""
    resp = await call_next(request)
    if resp.headers.get("content-type", "").startswith("text/html"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp

# --- tiny per-IP rate limit for endpoints that may call the LLM live ---
_hits: dict[str, deque] = defaultdict(deque)


def _limit(req: Request, n: int = 30, per_s: int = 3600) -> None:
    ip = req.headers.get("x-forwarded-for", req.client.host if req.client else "?").split(",")[0]
    q, now = _hits[ip], time.time()
    while q and now - q[0] > per_s:
        q.popleft()
    if len(q) >= n:
        raise HTTPException(429, "Rate limit reached for live AI calls. Try again later.")
    q.append(now)


def _store() -> Store:
    return STATE["store"]


@app.get("/api/health")
def health():
    llm = get_llm()
    return {"ok": True, "llm_live": llm.live, "model": llm.label, "build_ms": STATE.get("build_ms")}


@app.get("/api/mission")
def mission():
    site = STATE["site"]
    fr = STATE["frames"]
    return {
        "site": {"name": site.name, "size": site.raw["site"]["size"],
                 "zones": [z.__dict__ for z in site.zones.values()],
                 "known": [{"id": k.id, "label": k.label, "schedule": f"{k.schedule_start:%H:%M}–{k.schedule_end:%H:%M}"}
                           for k in site.known],
                 "business_hours": f"{site.business_start:%H:%M}–{site.business_end:%H:%M}"},
        "start": fr[0]["ts"], "end": fr[-1]["ts"], "stats": _store().stats(),
        "summary": STATE["summary"], "evaluation": STATE["evaluation"], "llm_live": get_llm().live, "llm_model": get_llm().label, "llm_name": get_llm().display_name,
    }


@app.get("/api/replay")
def replay():
    """Per-frame pipeline output in arrival order; the dashboard replays it at any speed."""
    return STATE["results"]


@app.get("/api/frames")
def frames(start: str | None = None, end: str | None = None, zone: str | None = None, q: str | None = None,
           obj: str | None = None, entity: str | None = None, limit: int = 500, offset: int = 0):
    rows = _store().frames(start=start, end=end, zone=zone, q=q, obj=obj, entity=entity, limit=min(limit, 1000),
                           offset=offset)
    ids = {r["id"] for r in rows}
    dets = defaultdict(list)
    for d in _store().detections(limit=100000):
        if d["frame_id"] in ids:
            dets[d["frame_id"]].append({"entity_id": d["entity_id"], "cls": d["cls"], "type": d["type"],
                                        "action": d["action"], "summary": d["summary"]})
    alert_frames = {a["frame_id"] for a in _store().alerts()}
    return [{**r, "detections": dets.get(r["id"], []), "has_alert": r["id"] in alert_frames} for r in rows]


@app.get("/api/frames/{frame_id}")
def frame(frame_id: int):
    f = _store().frame(frame_id)
    if not f:
        raise HTTPException(404, "frame not found")
    return f


@app.get("/api/alerts")
def alerts(include_suppressed: bool = False, severity: str | None = None):
    return _store().alerts(severity=severity, include_suppressed=include_suppressed)


@app.get("/api/events")
def events():
    return _store().events()


@app.get("/api/robustness")
def robustness():
    """Scores on re-captioned frames (scripts/robustness.py). Before = before the parser fixes."""
    d = DATA / "robustness"
    if not (d / "results.json").exists():
        raise HTTPException(404, "run scripts/robustness.py first")
    final = json.loads((d / "results.json").read_text(encoding="utf-8"))
    before = {}
    # each set's score from the run before the parser was fixed on it
    for f, key in (("results_before_fixes.json", "reworded_v1"), ("results_heldout_first_run.json", "heldout_gpt-oss-120b")):
        if (d / f).exists():
            before[key] = json.loads((d / f).read_text(encoding="utf-8"))[key]

    def row(r):
        s = r.get("lenient") or r["strict"]
        return {k: s[k] for k in ("perception_precision", "perception_recall", "identity_accuracy",
                                  "alert_precision", "alert_recall", "raised", "expected")}
    sets = [
        ("original", "Original scripted captions", "scenario script", "baseline"),
        ("reworded_v1", "Reworded by hand (synonyms, other phrasing)", "Claude, as test author", "dev: parser fixed on it"),
        ("heldout_gpt-oss-120b", "Re-captioned by another model, natural style", "gpt-oss-120b", "held-out, then fixed on it"),
        ("heldout_gpt-oss-120b_terse", "Re-captioned by another model, terse operator log", "gpt-oss-120b", "held-out, never tuned on"),
    ]
    return [{"id": k, "label": label, "author": author, "role": role, "after": row(final[k]),
             "before": row(before[k]) if k in before and k != "original" else None}
            for k, label, author, role in sets if k in final]


@app.get("/api/entities")
def entities():
    return _store().entities()


@app.get("/api/entities/{entity_id}")
def entity(entity_id: str):
    e = _store().entity(entity_id)
    if not e:
        raise HTTPException(404, "entity not found")
    return e


@app.get("/api/incidents")
def incidents():
    """Case files: related alerts grouped into incidents, newest-severity first in the UI."""
    return STATE["incidents"]


@app.get("/api/incidents/{incident_id}")
def incident(incident_id: str):
    inc = next((i for i in STATE["incidents"] if i["id"] == incident_id.upper()), None)
    if not inc:
        raise HTTPException(404, "incident not found")
    return inc


@app.get("/api/responses")
def responses():
    """Autonomous response flights the agent proposes, one per serious incident. Simulated: no drone is connected,
    and approval happens in the operator's browser."""
    return STATE["responses"]


# ---------------- rules in plain English ----------------
class RuleTextIn(BaseModel):
    text: str = Field(min_length=5, max_length=400)


class RuleIn(BaseModel):
    rule: dict


def _rule_payload(rule) -> dict:
    site = STATE["site"]
    return {"rule": nl_rules.rule_to_dict(rule), "readback": nl_rules.describe(rule, site),
            "yaml": nl_rules.to_yaml(rule), "test": nl_rules.test_rule(rule, STATE["frames"], site)}


@app.post("/api/rules/draft")
def rules_draft(body: RuleTextIn, req: Request):
    """Sentence -> LLM draft -> strict validation -> read-back -> test run on today's mission."""
    _limit(req, n=20)
    site = STATE["site"]
    d = nl_rules.draft(body.text, site, get_llm())
    if d is None:
        raise HTTPException(503, "The AI model is unavailable right now (no key or quota used up). "
                                 "Try one of the example requests, which are cached.")
    meta = {k: d.get(k) for k in ("explanation", "assumptions", "unsupported")}
    rule, errors = nl_rules.validate(d, site)
    if errors:
        return {"ok": False, "errors": errors, "draft": d, **meta}
    return {"ok": True, **meta, **_rule_payload(rule)}


@app.post("/api/rules/test")
def rules_test(body: RuleIn):
    rule, errors = nl_rules.rule_from_dict(body.rule, STATE["site"])
    if errors:
        raise HTTPException(422, "; ".join(errors))
    return _rule_payload(rule)


@app.get("/api/rules")
def rules_list():
    site = STATE["site"]
    return {"builtin": [{**nl_rules.rule_to_dict(r), "readback": nl_rules.describe(r, site)} for r in load_rules()],
            "custom": [{**nl_rules.rule_to_dict(r), "readback": nl_rules.describe(r, site)} for r in STATE["custom_rules"]]}


@app.post("/api/rules/activate")
def rules_activate(body: RuleIn):
    """Session-only: active custom rules also run in the Scenario lab. Not written to rules.yaml."""
    rule, errors = nl_rules.rule_from_dict(body.rule, STATE["site"])
    if errors:
        raise HTTPException(422, "; ".join(errors))
    STATE["custom_rules"] = [r for r in STATE["custom_rules"] if r.id != rule.id][-9:] + [rule]
    return rules_list()


@app.delete("/api/rules/{rule_id}")
def rules_delete(rule_id: str):
    STATE["custom_rules"] = [r for r in STATE["custom_rules"] if r.id != rule_id]
    return rules_list()


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)


@app.post("/api/ask")
def ask(body: AskIn, req: Request):
    _limit(req)
    return STATE["agent"].ask(body.question)


# ---------------- custom scenario: the live pipeline on user input ----------------
class ScenarioIn(BaseModel):
    text: str = Field(max_length=8000)
    date: str = "2026-12-19"


LINE = re.compile(r"^\s*(\d{1,2}:\d{2})\s*[|,]?\s*([A-Za-z _]+?)\s*[|:]\s*(.+)$")


def parse_scenario(text: str, date: str, zones: dict) -> list[dict]:
    """Lines like '23:40 | loading_bay | Blue van parked, engine running'."""
    by_name = {**{z.id: z.id for z in zones.values()}, **{z.name.lower(): z.id for z in zones.values()}}
    frames, day = [], datetime.fromisoformat(date)
    prev = None
    for i, raw in enumerate(l for l in text.splitlines() if l.strip()):
        m = LINE.match(raw)
        if not m:
            raise HTTPException(422, f"Line {i + 1} must look like 'HH:MM | zone | description'")
        hh, mm = map(int, m.group(1).split(":"))
        zone = by_name.get(m.group(2).strip().lower().replace(" ", "_")) or by_name.get(m.group(2).strip().lower())
        if not zone:
            raise HTTPException(422, f"Line {i + 1}: unknown zone '{m.group(2)}'. Use one of: {', '.join(zones)}")
        ts = day.replace(hour=hh, minute=mm)
        if prev and ts < prev:  # crossed midnight
            ts += timedelta(days=1)
        prev = ts
        z = zones[zone]
        frames.append({"frame_id": i + 1, "ts": ts.isoformat(), "description": m.group(3).strip(),
                       "telemetry": {"camera_zone": zone, "x": z.x + z.w / 2, "y": z.y + z.h / 2,
                                     "battery_pct": 80.0, "mode": "track", "alt_m": 45.0}})
    if len(frames) > 60:
        raise HTTPException(422, "Max 60 frames per scenario")
    return frames


@app.post("/api/scenario")
async def scenario(body: ScenarioIn, req: Request):
    _limit(req, n=20)
    site = STATE["site"]
    frames = parse_scenario(body.text, body.date, site.zones)
    store = Store()
    pipe = Pipeline(store, site, rules=RulesEngine(load_rules() + STATE["custom_rules"]))

    async def stream():
        for fr in frames:
            res = await asyncio.to_thread(pipe.process_frame, fr)
            yield f"data: {json.dumps(res, default=str)}\n\n"
            await asyncio.sleep(0.35)
        # Scenario incidents use the template report: live LLM calls here would burn the free-tier quota.
        incs = await asyncio.to_thread(build_incidents, store, site, None)
        yield f"data: {json.dumps({'incidents': incs}, default=str)}\n\n"
        # Scenario frames have no real telemetry, so response flights launch from the dock with a full battery.
        dock = Planner(site).dock
        plans = plan_responses(incs, None, site, start={**dock, "battery": 100.0, "where": "the dock", "source": "dock"})
        yield f"data: {json.dumps({'responses': plans}, default=str)}\n\n"
        yield "data: {\"done\": true}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")


STATIC = ROOT / "static"
if STATIC.exists():
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
