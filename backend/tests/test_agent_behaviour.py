"""Behaviour tests on the full 24 h mission and on hand-built scenarios."""
from conftest import frame


# ---------------- logging & memory ----------------
def test_truck_logged_correctly(mission):
    logs = [d["summary"] for d in mission.detections(obj="truck")]
    assert "Blue Ford F150 pickup parked at Garage, 10:05." in logs
    assert any(s.startswith("White Isuzu box truck entering via Main Gate, 09:12") for s in logs)


def test_f150_is_one_entity_that_entered_twice(mission):
    f150 = [e for e in mission.entities() if e["attrs"].get("model") == "f150"]
    assert len(f150) == 1
    assert len(f150[0]["visits"]) == 2


def test_same_person_reidentified_across_the_day(mission):
    hoodie = [e for e in mission.entities() if e["attrs"].get("attire") == "grey hoodie"]
    assert len(hoodie) == 1 and len(hoodie[0]["visits"]) == 2


# ---------------- alerts ----------------
def test_alert_raised_at_midnight_for_loiterer(mission):
    a = {x["rule_id"]: x for x in mission.alerts(start="2026-12-18T00:00", end="2026-12-18T00:15")}
    assert a["person_after_hours"]["ts"] == "2026-12-18T00:01:00"
    assert a["loitering"]["severity"] == "critical"  # escalated because it is night


def test_f150_return_raises_repeat_and_after_hours(mission):
    rules = {a["rule_id"] for a in mission.alerts(start="2026-12-17T23:38", end="2026-12-17T23:39")}
    assert {"repeat_vehicle", "vehicle_after_hours"} <= rules


def test_alert_evidence_uses_history(mission):
    [a] = [a for a in mission.alerts() if a["rule_id"] == "repeat_vehicle"]
    assert any("Never seen in the prior 14 days" in e for e in a["evidence"])
    assert any("Previous visit 10:02" in e for e in a["evidence"])


def test_known_entities_are_suppressed_not_raised(mission):
    sup = mission.alerts(include_suppressed=True)
    sup = [a for a in sup if a["status"] == "suppressed"]
    assert {a["rule_id"] for a in sup} == {"new_vehicle", "loitering"}  # staff car, delivery truck, night guard
    assert not [a for a in mission.alerts() if "Corolla" in a["message"] or "Isuzu" in a["message"]]


def test_courier_short_stop_is_not_loitering(mission):
    assert not mission.alerts(start="2026-12-17T12:00", end="2026-12-17T12:30")


def test_fire_escalation_raises_both_smoke_and_fire(mission):
    hz = [a for a in mission.alerts() if a["rule_id"] == "fire_or_smoke"]
    assert [a["message"].split()[0] for a in hz] == ["Smoke", "Fire"]
    assert all(a["severity"] == "critical" for a in hz)


def test_low_battery_safety_alert(mission):
    [a] = [a for a in mission.alerts() if a["rule_id"] == "drone_low_battery"]
    assert a["category"] == "safety" and a["ts"].startswith("2026-12-17T14:59")


# ---------------- index ----------------
def test_index_query_by_object_and_time(mission):
    trucks = mission.frames(obj="truck")
    assert {f["id"] for f in trucks} >= {f["id"] for f in mission.frames(q="F150")}
    night = mission.frames(obj="truck", start="2026-12-17T22:00", end="2026-12-18T06:00")
    assert night and all(f["ts"] >= "2026-12-17T22:00" for f in night)


def test_index_full_text_search(mission):
    hits = mission.frames(q="warehouse door handle")
    assert [f["ts"] for f in hits] == ["2026-12-17T23:46:00"]


# ---------------- dynamic / emergency scenarios ----------------
def test_perimeter_climb_at_3am(run):
    s = run([frame(1, "03:00", "north_fence", "Person in black hoodie climbing over the north perimeter fence.", day=18)])
    rules = {a["rule_id"]: a for a in s.alerts()}
    assert rules["perimeter_breach"]["severity"] == "critical"


def test_known_staff_car_outside_schedule_is_not_suppressed(run):
    s = run([frame(1, "02:10", "main_gate", "Silver Toyota Corolla entering through the main gate.", day=18)])
    [a] = [a for a in s.alerts() if a["rule_id"] == "vehicle_after_hours"]
    assert any("OUTSIDE its usual schedule" in e for e in a["evidence"])


def test_different_coloured_pickup_is_a_different_entity(run):
    s = run([frame(1, "10:00", "main_gate", "Blue Ford F150 pickup entering through the main gate."),
             frame(2, "10:10", "main_gate", "Red Ford F150 pickup entering through the main gate.")])
    assert len([e for e in s.entities() if e["cls"] == "vehicle"]) == 2


def test_alert_cooldown_prevents_spam(run):
    frames = [frame(i, f"00:{i:02d}", "main_gate", "Person in dark jacket standing at the main gate.", day=18)
              for i in range(1, 12)]
    s = run(frames)
    assert len([a for a in s.alerts() if a["rule_id"] == "person_after_hours"]) == 1


def test_tailgating_unknown_truck_behind_known_delivery(run):
    s = run([frame(1, "08:58", "main_gate", "White Isuzu box truck entering through the main gate"),
             frame(2, "08:58", "main_gate", "Red Tata truck entering through the main gate right behind the box truck")])
    [a] = [a for a in s.alerts() if a["rule_id"] == "tailgating"]
    assert "Red Tata truck" in a["message"]


def test_climbing_the_gate_is_critical(run):
    s = run([frame(1, "01:12", "main_gate", "Person in black hoodie climbing over the main gate", day=18)])
    assert {a["rule_id"]: a["severity"] for a in s.alerts()}["climbing"] == "critical"


def test_offline_qa_answers_follow_up_questions(mission):
    from perch.agent import Agent
    a = Agent(mission, "Depot")
    f150 = a.ask("When did the blue F150 first show up, and what did its driver do later?")["answer"]
    assert "10:02" in f150 and "[F256]" in f150 and "2 visit" in f150
    gate = a.ask("Was anyone at the main gate after midnight?")["answer"]
    assert "dark jacket" in gate and "F150" not in gate
    sup = a.ask("Which alerts were suppressed and why?")["answer"]
    assert sup.startswith("3 alerts were suppressed") and "Night guard" in sup
    assert "[critical]" in a.ask("What happened overnight?")["answer"]
