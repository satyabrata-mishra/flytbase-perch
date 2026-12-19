from perch.evaluate import evaluate
from perch.rules import RuleContext, RulesEngine, load_rules
from perch.triage import triage


class FakeLLM:
    """Stands in for Claude: returns a canned answer so the guard rails can be tested."""
    def __init__(self, answer):
        self.answer = answer

    def json(self, *a, **k):
        return dict(self.answer)


def _fire_hit():
    from datetime import datetime
    ctx = RuleContext(ts=datetime(2026, 12, 17, 19, 14), frame_id=1, cls="hazard", type="smoke",
                      zone="warehouse_door", subject="Smoke", zone_name="Warehouse Door")
    [hit] = RulesEngine(load_rules()).evaluate(ctx)
    return hit


def test_llm_cannot_downgrade_a_safety_alert():
    out, src = triage(_fire_hit(), [], [], FakeLLM({"severity": "low", "headline": "h", "reasoning": "r",
                                                    "recommended_actions": ["a"]}))
    assert src == "llm" and out["severity"] == "critical"


def test_llm_may_escalate():
    hit = _fire_hit()
    hit.severity = "high"
    out, _ = triage(hit, [], [], FakeLLM({"severity": "critical", "headline": "h", "reasoning": "r",
                                          "recommended_actions": ["a"]}))
    assert out["severity"] == "critical"


def test_template_fallback_when_no_llm():
    class NoLLM:
        def json(self, *a, **k):
            return None  # what LLM.json returns with no key or on API failure
    out, src = triage(_fire_hit(), ["x"], [], NoLLM())
    assert src == "template" and out["recommended_actions"]


def test_mission_scores(mission, mission_frames):
    r = evaluate(mission, mission_frames)
    assert r["alerts"]["recall"] == 1.0 and r["alerts"]["precision"] == 1.0
    assert r["identity"]["accuracy"] == 1.0
    assert r["perception"]["recall"] >= 0.95
