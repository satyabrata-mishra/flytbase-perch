from perch.perception import parse_description


def test_truck_parsed_with_make_model_colour_and_action():
    [d] = parse_description("Blue Ford F150 pickup truck entering through the main gate, plate partially visible KA05.",
                            "main_gate")
    assert (d.cls, d.color, d.make, d.model, d.type) == ("vehicle", "blue", "ford", "f150", "pickup")
    assert d.action == "entering" and d.zone == "main_gate" and d.plate == "KA05"


def test_spelling_variants_normalise_to_same_vehicle():
    [d] = parse_description("Blue F-150 still parked at the loading bay.", "main_gate")
    assert (d.color, d.make, d.model, d.type, d.action) == ("blue", "ford", "f150", "pickup", "parked")
    assert d.zone == "loading_bay"  # text overrides the camera zone when it names where the object is


def test_two_people_in_one_clause():
    dets = parse_description("Courier in brown uniform handing a parcel to woman in hi-vis vest at the main gate.", "main_gate")
    assert sorted(d.attire for d in dets) == ["brown uniform", "hi-vis vest"]


def test_destination_is_not_location():
    dets = parse_description("Woman in hi-vis vest walking towards the office.", "parking")
    assert dets[0].zone == "parking"


def test_anaphora_does_not_create_second_vehicle():
    dets = parse_description("Blue F-150 parked. Man in grey hoodie standing beside the pickup.", "loading_bay")
    assert [d.cls for d in dets].count("vehicle") == 1


def test_extinguisher_and_negation_are_not_fire():
    assert parse_description("Guard using a fire extinguisher on the dumpster.", "warehouse_door")[0].cls == "person"
    assert not [d for d in parse_description("Fire extinguished. No smoke visible.", "warehouse_door") if d.cls == "hazard"]


def test_flames_are_fire_and_suspicious_cues_are_tagged():
    assert parse_description("Smoke thickening, small flames visible.", "warehouse_door")[0].type == "fire"
    [d] = parse_description("Man in grey hoodie at the warehouse door, trying the handle.", "warehouse_door")
    assert d.action == "tampering" and "tampering" in d.cues
