"""Robustness test: run the full pipeline on re-captioned frames and score it against the same ground truth.

    python scripts/robustness.py [data/robustness/reworded_v1.json ...]

The AI layer is off (LLM.offline()): perception, memory and rules are deterministic, so this measures them alone.
Writes data/robustness/results.json for the dashboard.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from perch.config import DATA, load_site  # noqa: E402
from perch.evaluate import evaluate  # noqa: E402
from perch.llm import LLM  # noqa: E402
from perch.pipeline import Pipeline, load_frames  # noqa: E402
from perch.store import Store  # noqa: E402


def run(frames, site):
    store = Store()
    Pipeline(store, site, LLM.offline()).run(frames)
    return store


def score(store, frames, lenient):
    ev = evaluate(store, frames, lenient=lenient)
    p, i, a = ev["perception"], ev["identity"], ev["alerts"]
    return {"perception_precision": round(p["precision"], 3), "perception_recall": round(p["recall"], 3),
            "identity_accuracy": round(i["accuracy"], 3), "split": i["split_identities"], "merged": i["merged_identities"],
            "alert_precision": round(a["precision"], 3), "alert_recall": round(a["recall"], 3),
            "raised": a["raised"], "expected": a["expected"], "missed": a["missed"], "false_alarms": a["false_alarms"]}


def misses(store, frames):
    """Per-frame objects the parser did not find (class level)."""
    out = []
    for fr in frames:
        got = [d["cls"] for d in store.detections(frame_id=fr["frame_id"])]
        for t in fr.get("truth", []):
            if t["cls"] in got:
                got.remove(t["cls"])
            else:
                out.append({"frame_id": fr["frame_id"], "missing": t["cls"], "gt": t.get("gt"), "caption": fr["description"]})
        out += [{"frame_id": fr["frame_id"], "spurious": c, "caption": fr["description"]} for c in got]
    return out


def main(paths):
    site = load_site()
    base = load_frames(DATA / "mission_day1.jsonl")
    results = {"original": {"strict": score(run(base, site), base, False)}}
    for path in paths:
        rew = json.loads(Path(path).read_text(encoding="utf-8"))
        frames = [{**f, "description": rew.get(str(f["frame_id"]), f["description"])} for f in base]
        store = run(frames, site)
        name = Path(path).stem
        results[name] = {"frames_reworded": sum(k.isdigit() for k in rew), "about": rew.get("_about", ""),
                         "strict": score(store, frames, False), "lenient": score(store, frames, True),
                         "object_misses": misses(store, frames)}
    for name, r in results.items():
        print(f"\n== {name}")
        for mode in ("strict", "lenient"):
            if mode in r:
                s = r[mode]
                print(f"  {mode:8} perception P/R {s['perception_precision']:.2f}/{s['perception_recall']:.2f} | identity "
                      f"{s['identity_accuracy']:.2f} split={s['split']} merged={s['merged']} | alerts P/R "
                      f"{s['alert_precision']:.2f}/{s['alert_recall']:.2f} ({s['raised']} raised, {s['expected']} expected)")
                for m in s["missed"]:
                    print("     missed alert:", m)
                for f in s["false_alarms"]:
                    print("     false alarm:", f)
        for m in r.get("object_misses", []):
            print("   ", m)
    out = DATA / "robustness" / "results.json"
    out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print("\nwrote", out)


if __name__ == "__main__":
    main(sys.argv[1:] or [str(DATA / "robustness" / "reworded_v1.json")])
