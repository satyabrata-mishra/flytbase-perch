"""Ask a different model (the configured LLM, e.g. gpt-oss via Groq) to re-caption every frame with objects.

It sees only the original captions, never the parser's vocabulary. Output: data/robustness/heldout_<model>.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from perch.config import DATA  # noqa: E402
from perch.llm import get_llm  # noqa: E402
from perch.pipeline import load_frames  # noqa: E402

SYSTEM = """You are a vision-language model that captions frames from a security drone over a logistics depot.
For each input caption, write the caption YOU would have produced for the same image. Keep every visual fact
(colours, vehicle make/model/type, clothing, what each person or vehicle is doing, where it is, plates, smoke or
fire) and add no new facts. Use your own natural wording and sentence structure: do not copy phrases from the
input. Vary style across frames the way a real captioning model does. One or two sentences each."""
STYLES = {
    "": "",
    "terse": " Style for this set: terse, telegraphic security-operator log entries; drop articles, use common"
             " abbreviations and shorthand an operator would type (e.g. 'veh', 'w/', 'nr', 'approx'), mixed word order.",
}
STYLE = sys.argv[1] if len(sys.argv) > 1 else ""
SYSTEM += STYLES[STYLE]
SCHEMA = {"type": "object", "properties": {"captions": {"type": "array", "items": {
    "type": "object", "properties": {"frame_id": {"type": "integer"}, "caption": {"type": "string"}},
    "required": ["frame_id", "caption"]}}}, "required": ["captions"]}

frames = [f for f in load_frames(DATA / "mission_day1.jsonl") if f["truth"]]
llm = get_llm()
out = {"_about": f"Held-out robustness set: re-captioned by {llm.display_name}, which never saw the parser's "
                  "vocabulary. Not used for tuning." + (f" Style: {STYLE}." if STYLE else "")}
for chunk in (frames[:29], frames[29:]):
    user = "\n".join(f'{f["frame_id"]}: {f["description"]}' for f in chunk)
    res = llm.json(SYSTEM, user, SCHEMA)
    if not res:
        sys.exit("LLM unavailable (quota?) - try again later")
    out.update({str(c["frame_id"]): c["caption"] for c in res["captions"]})
missing = [f["frame_id"] for f in frames if str(f["frame_id"]) not in out]
print("missing:", missing)
name = llm.model.split("/")[-1].replace(".", "-")
path = DATA / "robustness" / f"heldout_{name}{'_' + STYLE if STYLE else ''}.json"
path.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print("wrote", path)
