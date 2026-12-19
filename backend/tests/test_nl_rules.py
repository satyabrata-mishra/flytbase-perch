"""Rules in plain English: the LLM drafts, the code validates, explains and test-runs."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from perch import nl_rules
from perch.config import load_site
from perch.rules import RuleContext, _in_window, _matches

SITE = load_site()
IDLE = {"id": "loading bay idle", "name": "Idle at loading bay", "category": "security", "severity": "high",
        "when": {"cls": ["vehicle"], "zone": ["loading_bay"], "min_dwell_min": 5, "time_between": ["21:00", "06:00"]},
        "scope": "entity", "cooldown_min": 20, "message": "{subject} at {zone} for {dwell} min"}


@pytest.mark.parametrize("hhmm,inside", [("20:59", False), ("21:00", True), ("23:52", True), ("05:59", True), ("06:00", False)])
def test_time_window_crosses_midnight(hhmm, inside):
    t = datetime.fromisoformat(f"2026-12-17T{hhmm}")
    assert _in_window(t, ["21:00", "06:00"]) is inside


def test_new_conditions_in_engine():
    rule, errs = nl_rules.validate({**IDLE, "when": {"cls": ["person"], "attire_any": ["hoodie"], "known": False}}, SITE)
    assert not errs
    ctx = dict(ts=datetime(2026, 12, 17, 23, 43), frame_id=1, cls="person")
    assert _matches(rule, RuleContext(**ctx, attire="grey hoodie"))
    assert not _matches(rule, RuleContext(**ctx, attire="grey hoodie", known=True))
    assert not _matches(rule, RuleContext(**ctx, attire="hi-vis vest"))


def test_validation_rejects_invented_keys_and_values():
    rule, errs = nl_rules.validate({"severity": "urgent", "message": "{who}",
                                    "when": {"cls": ["drone"], "colour": ["red"], "zone": ["roof"]}}, SITE)
    assert rule is None and len(errs) == 5
    assert any("colour" in e for e in errs) and any("roof" in e for e in errs)


def test_readback_comes_from_the_rule():
    rule, _ = nl_rules.validate(IDLE, SITE)
    assert rule.id == "custom_loading_bay_idle" and not rule.suppress_if_known
    assert nl_rules.describe(rule, SITE) == ["a vehicle", "at Loading Bay", "that has stayed there at least 5 min",
                                             "between 21:00 and 06:00"]


def test_test_run_finds_the_night_pickup(mission_frames):
    rule, _ = nl_rules.validate(IDLE, SITE)
    out = nl_rules.test_rule(rule, mission_frames, SITE)
    assert out["count"] == 1 and out["hits"][0]["ts"][11:16] == "23:52"   # the 09:15 delivery truck is outside the window


def test_api_draft_test_activate_flow(monkeypatch):
    from perch import api
    monkeypatch.setattr(api.nl_rules, "draft", lambda text, site, llm: {
        **IDLE, "explanation": "Alerts when a vehicle idles at the loading bay at night.",
        "assumptions": ["'after 9 pm' read as 21:00-06:00"], "unsupported": []})
    with TestClient(api.app) as c:
        r = c.post("/api/rules/draft", json={"text": "vehicle idling at the loading bay after 9 pm"}).json()
        assert r["ok"] and r["test"]["count"] == 1 and r["rule"]["id"] == "custom_loading_bay_idle"
        assert "custom_loading_bay_idle" in r["yaml"]

        rules = c.post("/api/rules/activate", json={"rule": r["rule"]}).json()
        assert [x["id"] for x in rules["custom"]] == ["custom_loading_bay_idle"]
        # an active custom rule runs in the Scenario lab
        text = "22:10 | loading_bay | Red van parked at the loading bay\n22:20 | loading_bay | Red van still idle at the loading bay"
        assert '"custom_loading_bay_idle"' in c.post("/api/scenario", json={"text": text}).text
        assert c.delete("/api/rules/custom_loading_bay_idle").json()["custom"] == []

        bad = c.post("/api/rules/test", json={"rule": {**IDLE, "when": {"zone": ["roof"]}}})
        assert bad.status_code == 422


def test_api_draft_without_ai_is_a_clear_503(monkeypatch):
    from perch import api
    monkeypatch.setattr(api.nl_rules, "draft", lambda *a: None)
    with TestClient(api.app) as c:
        r = c.post("/api/rules/draft", json={"text": "alert on red cars"})
        assert r.status_code == 503 and "unavailable" in r.json()["detail"]
