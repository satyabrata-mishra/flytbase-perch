"""Autonomous response flights: which incidents get a flight, and the hard limits every plan keeps."""
import pytest

from perch.config import load_site
from perch.incidents import build_incidents
from perch.pipeline import Pipeline
from perch.response import Planner, plan_responses
from perch.store import Store


@pytest.fixture(scope="module")
def plans(mission_frames):
    site = load_site()
    store = Store()
    results = Pipeline(store, site).run(mission_frames)
    incidents = build_incidents(store, site, None)
    return {p["incident_id"]: p for p in plan_responses(incidents, results, site)}, site


def test_only_serious_incidents_get_a_flight(plans):
    by_inc, _ = plans
    # INC-01 (low: new vehicle) and INC-02 (the drone's own battery) get no flight.
    assert set(by_inc) == {"INC-03", "INC-04", "INC-05"}
    assert [by_inc[i]["mode"] for i in ("INC-03", "INC-04", "INC-05")] == ["hazard", "vehicle", "person"]


def test_intrusion_plan_retargets_and_follows_the_pickup_out(plans):
    p = plans[0]["INC-04"]
    texts = " ".join(u["text"] for u in p["updates"])
    assert "Loading Bay" in texts and "Warehouse Door" in texts
    assert p["updates"][-1]["text"].startswith("23:55 V-03 is leaving") and "plate" in p["updates"][-1]["text"]
    assert p["waypoints"][-1]["kind"] == "return"


def test_every_waypoint_stays_inside_the_geofence(plans):
    by_inc, site = plans
    w, h = site.raw["site"]["size"]["w"], site.raw["site"]["size"]["h"]
    m = site.raw["response"]["geofence_margin_m"]
    for p in by_inc.values():
        for wp in p["waypoints"]:
            assert m <= wp["x"] <= w - m and m <= wp["y"] <= h - m, (p["id"], wp)


def test_coverage_is_measured_from_the_real_patrol(plans):
    cov = plans[0]["INC-04"]["coverage"]
    # The scripted patrol had the pickup or the man in view in 7 of the 18 frames between 23:38 and 23:55.
    assert cov["frames"] == 18 and cov["patrol_frames_with_target"] == 7
    assert "Electrical Substation" in cov["elsewhere_zones"]


def test_low_battery_means_no_hold(plans):
    _, site = plans
    inc = {"id": "INC-09", "kind": "Loitering", "severity": "critical", "end": "2026-12-18T00:10:00",
           "alerts": [{"id": 1, "ts": "2026-12-18T00:05:00", "frame_id": 1, "rule_id": "loitering",
                       "rule_name": "Loitering", "severity": "critical", "zone": "main_gate", "entity_id": "P-09"}],
           "entities": [{"id": "P-09", "label": "Person", "allowlist": None}], "zones": [], "frames": []}
    p = Planner(site).plan(inc, None, start={"x": 75, "y": 113, "battery": 31, "where": "the dock", "source": "dock"})
    assert p["hold_max_min"] == 0 and "hand over" in p["steps"][-1]["text"]
    loud = [s for s in p["steps"] if s.get("needs_approval")]
    assert loud, "deterrence (loudspeaker) must always need its own approval"
