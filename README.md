# Perch: a drone security analyst that remembers

An agent that watches a property through a docked drone. It turns telemetry and video captions into a
**memory of entities**, raises **explained alerts** grounded in that memory and in the site's 14-day pattern of life,
and indexes every frame so it can be queried by time, object, zone, entity or free text.

```
frame (caption + telemetry)
  → perception      structured detections           every frame, deterministic
  → entity memory   "seen before?" · visits · dwell  every frame, deterministic
  → events          entered / exited / returned / hazard / tampering
  → rules           data/rules.yaml                  deterministic, unit-tested
  → triage          evidence + LLM reasoning         only on rule hits (~4% of frames)
  → index           SQLite + FTS5                    query by time / object / zone / entity / text
  → incidents       related alerts → one case file    same entity or seen together; LLM writes the report
  → response flight per serious incident             deterministic planner, operator approval, simulated flight
  → dashboard       replay · incidents · index · entities · Ask (tool-using agent) · Rules · Scenario lab · Evaluation

Rules in plain English: an operator sentence → LLM draft → strict validator → read-back generated from the rule
→ test run on the mission → activate (session only; copy the YAML into rules.yaml to keep it).
```

## Run locally
```powershell
cd backend
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest -q          # 66 tests
cd ..; sh build_frontend.sh                 # builds the dashboard into backend/static
backend\.venv\Scripts\python -m uvicorn perch.api:app --app-dir backend --port 8000
```
Open http://localhost:8000. The AI layer (alert triage, mission summary, Q&A agent) works with any provider; copy
`backend/.env.example` to `backend/.env` and set either `ANTHROPIC_API_KEY` (Claude, the default) or
`PERCH_PROVIDER=groq` + `GROQ_API_KEY` (free tier). `PERCH_PROVIDER=openai_compat` + `PERCH_LLM_BASE_URL` covers
any other OpenAI-compatible server, such as a local Ollama.
Without a key the app still works: template triage, cached AI output (`data/llm_cache.json`) and a keyword router for questions.

## Deploy
One container (`Dockerfile`): Next.js is built to static files and served by FastAPI. `render.yaml` deploys it on Render's
free plan; set `ANTHROPIC_API_KEY` in the dashboard.

## Layout
| Path | What |
|---|---|
| `backend/perch/perception.py` | caption → detections (vehicles, people, animals, hazards, behavioural cues) |
| `backend/perch/memory.py` | entity resolution, visits, dwell time, allowlist linking |
| `backend/perch/baseline.py` | 14-day pattern of life (`data/history_14d.jsonl`) |
| `backend/perch/rules.py` + `data/rules.yaml` | declarative rules engine |
| `backend/perch/triage.py` | evidence + LLM reasoning; the LLM may escalate but never downgrade |
| `backend/perch/incidents.py` | groups alerts into incidents (case files) with timeline, memory links and an AI report |
| `backend/perch/response.py` | autonomous response flights: target, pattern, re-targeting, geofence, battery reserve, coverage vs the real patrol (simulated: no drone connected) |
| `backend/perch/nl_rules.py` | rules in plain English: LLM draft, validation, read-back, test run |
| `backend/perch/store.py` | SQLite + FTS5 frame index |
| `backend/perch/agent.py` | Q&A agent: LLM with 6 index tools (incl. incidents), answers cite frames `[F123]` |
| `backend/perch/evaluate.py` | scores perception, identity and alerts against ground truth |
| `backend/scripts/robustness.py` | re-scores the mission on reworded captions (`data/robustness/`) |
| `backend/scripts/` | mission and history generators (scripted storyline + ground truth) |
| `frontend/` | Next.js dashboard |
| `docs/PROCESS.md` | prompts, decisions and what changed after testing |
