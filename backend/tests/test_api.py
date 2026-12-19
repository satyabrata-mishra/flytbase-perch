import json

from fastapi.testclient import TestClient

from perch.api import app


def test_api_end_to_end():
    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"]
        m = c.get("/api/mission").json()
        assert m["stats"]["frames"] == 316 and m["summary"]["summary"]
        trucks = c.get("/api/frames", params={"obj": "truck"}).json()
        assert trucks and all(any(d["cls"] == "vehicle" for d in f["detections"]) for f in trucks)
        assert c.get(f"/api/frames/{trucks[0]['id']}").json()["detections"]
        assert c.get("/api/entities/V-03").json()["label"].endswith("Blue Ford F150 pickup")
        ans = c.post("/api/ask", json={"question": "show all truck events"}).json()
        assert "F150" in ans["answer"] and ans["frames"]
        ans = c.post("/api/ask", json={"question": "What objects were in the video?"}).json()
        assert "Vehicles" in ans["answer"]


def test_custom_scenario_streams_alerts():
    text = "23:58 | main_gate | Person in balaclava climbing the main gate\n00:03 | north_fence | Person in balaclava at the north fence"
    with TestClient(app) as c:
        r = c.post("/api/scenario", json={"text": text})
        events = [l for l in r.text.splitlines() if l.startswith("data:")]
        assert len(events) == 5 and '"perimeter_breach"' in r.text
        incs = json.loads(events[2][6:])["incidents"]
        assert len(incs) == 1 and incs[0]["kind"] == "Attempted intrusion"
        plans = json.loads(events[3][6:])["responses"]  # response flights launch from the dock in scenarios
        assert len(plans) == 1 and plans[0]["start"]["source"] == "dock" and plans[0]["mode"] == "person"
        assert c.get("/api/responses").json()
        assert c.post("/api/scenario", json={"text": "nonsense"}).status_code == 422
