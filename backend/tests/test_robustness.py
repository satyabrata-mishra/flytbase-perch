"""Reworded captions: the parser must keep working when the same scene is described in other words."""
import json

import pytest

from perch.config import DATA, load_site
from perch.evaluate import evaluate
from perch.llm import LLM
from perch.perception import parse_description
from perch.pipeline import Pipeline, load_frames
from perch.store import Store


@pytest.mark.parametrize("caption,expect", [
    ("Silver Corolla parked, car park otherwise empty.", [("vehicle", "car")]),          # 'car park' is a place
    ("Dumpster fire out. Guard in black uniform waiting nearby, no smoke left.", [("person", "black uniform")]),
    ("Smoke getting heavier at the dumpster; small flames now visible.", [("hazard", "fire")]),
    ("The brown-uniformed courier hands over a parcel.", [("person", "brown uniform")]),
    ("A woman wearing a high-visibility jacket heads to the office.", [("person", "hi-vis vest")]),
    ("Blue Ford F\u2011150 pickup enters through the front gate.", [("vehicle", "pickup")]),
    ("Man in a gray hoodie climbs out of the driver's seat.", [("person", "grey hoodie")]),
])
def test_paraphrases(caption, expect):
    got = [(d.cls, d.attire or d.type) for d in parse_description(caption)]
    assert got == expect


def test_climb_out_is_not_climbing_over():
    assert parse_description("Man climbs out of the van.")[0].action != "climbing"
    assert parse_description("Person in balaclava climbing the main gate")[0].action == "climbing"


@pytest.mark.parametrize("name", ["reworded_v1", "heldout_gpt-oss-120b"])
def test_reworded_mission_keeps_every_alert(name):
    rew = json.loads((DATA / "robustness" / f"{name}.json").read_text(encoding="utf-8"))
    frames = [{**f, "description": rew.get(str(f["frame_id"]), f["description"])} for f in load_frames(DATA / "mission_day1.jsonl")]
    store = Store()
    Pipeline(store, load_site(), LLM.offline()).run(frames)
    a = evaluate(store, frames)["alerts"]
    assert a["recall"] == 1.0 and a["precision"] == 1.0
