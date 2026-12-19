import os
import sys
from pathlib import Path

import pytest

os.environ["PERCH_LLM"] = "off"  # tests are deterministic: template triage, no network
os.environ["PERCH_LLM_CACHE"] = str(Path(__file__).parent / "_test_llm_cache.json")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from perch.pipeline import Pipeline, load_frames  # noqa: E402
from perch.config import DATA  # noqa: E402
from perch.store import Store  # noqa: E402


@pytest.fixture(scope="session")
def mission_frames():
    return load_frames(DATA / "mission_day1.jsonl")


@pytest.fixture(scope="session")
def mission(mission_frames):
    store = Store()
    Pipeline(store).run(mission_frames)
    return store


def frame(fid, hhmm, zone, text, day=17, battery=80.0):
    """Build a single simulated frame for scenario tests."""
    return {"frame_id": fid, "ts": f"2026-12-{day}T{hhmm}:00", "description": text,
            "telemetry": {"camera_zone": zone, "battery_pct": battery, "mode": "patrol"}}


@pytest.fixture
def run():
    def _run(frames):
        store = Store()
        Pipeline(store).run(frames)
        return store
    return _run
