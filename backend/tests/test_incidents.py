"""Incident case files: grouping, memory links and the report fallback."""
from perch.config import load_site
from perch.incidents import build_incidents

from conftest import frame


def _by_kind(incs):
    return {i["kind"]: i for i in incs}


def test_mission_groups_into_five_incidents(mission):
    incs = build_incidents(mission, load_site())
    assert [i["kind"] for i in incs] == ["New vehicle on site", "Drone coverage gap", "Fire",
                                        "Attempted intrusion", "Loitering"]
    # every raised alert lands in exactly one incident
    ids = [a for i in incs for a in i["alert_ids"]]
    assert sorted(ids) == sorted(a["id"] for a in mission.alerts())


def test_driver_and_vehicle_are_one_intrusion(mission):
    inc = _by_kind(build_incidents(mission, load_site()))["Attempted intrusion"]
    assert {e["label"] for e in inc["entities"]} == {"Blue Ford F150 pickup", "Man in grey hoodie"}
    assert len(inc["alert_ids"]) == 5 and inc["severity"] == "critical"
    assert inc["start"][11:16] == "23:38" and inc["end"][11:16] == "23:55"   # until the pickup leaves
    assert any("10:02" in h["text"] for h in inc["history"])                 # memory of the morning visit
    assert 264 in inc["frames"]                                             # the door-handle frame


def test_same_gate_is_only_a_possible_link(mission):
    incs = _by_kind(build_incidents(mission, load_site()))
    loiter, intrusion = incs["Loitering"], incs["Attempted intrusion"]
    assert {e["id"] for e in loiter["entities"]}.isdisjoint({e["id"] for e in intrusion["entities"]})
    [note] = [r for r in loiter["related"] if r["kind"] == "possible"]
    assert note["incident_id"] == intrusion["id"] and "unconfirmed" in note["text"]


def test_morning_visit_points_to_night_return(mission):
    incs = _by_kind(build_incidents(mission, load_site()))
    [link] = [r for r in incs["New vehicle on site"]["related"] if r["kind"] == "same_entity"]
    assert link["incident_id"] == incs["Attempted intrusion"]["id"]


def test_fire_timeline_includes_guard_response(mission):
    fire = _by_kind(build_incidents(mission, load_site()))["Fire"]
    assert len(fire["alert_ids"]) == 2                                      # smoke + fire, one incident
    assert any("Guard" in t["text"] and t["ts"][11:16] == "19:19" for t in fire["timeline"])


def test_unrelated_people_far_apart_stay_separate(run):
    s = run([frame(1, "22:30", "main_gate", "Man in red jacket standing at the main gate", day=17),
             frame(2, "23:40", "main_gate", "Woman in green coat standing at the main gate", day=17)])
    assert len(build_incidents(s, load_site())) == 2


def test_report_falls_back_to_template_without_llm(mission):
    inc = build_incidents(mission, load_site(), llm=None)[3]
    assert inc["report_source"] == "template"
    assert "[F264]" in inc["report"]["summary"] and inc["report"]["recommended_actions"]


def test_incidents_api_and_agent_tool():
    from fastapi.testclient import TestClient
    from perch.api import app
    with TestClient(app) as client:
        _check_api(client)


def _check_api(client):
    incs = client.get("/api/incidents").json()
    assert len(incs) == 5
    assert client.get(f"/api/incidents/{incs[3]['id']}").json()["kind"] == "Attempted intrusion"
    assert client.get("/api/incidents/INC-99").status_code == 404
    ans = client.post("/api/ask", json={"question": "Are the night events connected?"}).json()
    assert "INC-04" in ans["answer"]
