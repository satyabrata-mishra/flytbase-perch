"""Perception: turn a frame's text description into structured detections.

The frame description is what a vision model (VLM) or a human captioner would write. The default
parser here is deterministic and fast; it runs on *every* frame. An LLM extractor
(see `perch.llm_perception`) can be swapped in for free-form text it does not cover.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

COLORS = ["blue", "white", "silver", "grey", "gray", "black", "red", "green", "yellow", "brown", "dark", "orange"]
MAKES = {"ford": "ford", "toyota": "toyota", "isuzu": "isuzu", "honda": "honda", "tata": "tata", "mahindra": "mahindra"}
# model -> (make, vehicle type)
MODELS = {"f150": ("ford", "pickup"), "f-150": ("ford", "pickup"), "corolla": ("toyota", "car"),
          "innova": ("toyota", "car"), "bolero": ("mahindra", "pickup")}
TYPES = {"pickup": "pickup", "box_truck": "box_truck", "truck": "truck", "car": "car", "sedan": "car",
         "van": "van", "suv": "suv", "motorcycle": "motorcycle", "bike": "motorcycle", "lorry": "truck"}
PERSON_WORDS = (r"(?:security guard|guard|woman|man|person|courier|worker|individual|intruder|someone|somebody"
                r"|figure|guy|lady)")
# Attire ends at the garment noun: "man in a grey hoodie climbs out" -> "grey hoodie", not "grey hoodie climbs".
GARMENTS = {"vest", "jacket", "hoodie", "uniform", "coat", "shirt", "t-shirt", "top", "overalls", "sweatshirt",
            "raincoat", "suit", "cap", "helmet", "dress", "kurta", "saree", "tracksuit", "windbreaker", "balaclava",
            "mask", "hood", "beanie", "sweater", "jumper", "apron", "scarf", "turban", "overall", "fleece", "parka"}
# Same place, other words. Normalised before parsing so "car park" is never read as a car.
SYNONYMS = [
    (r"\bcar ?park\b|\bparking (?:area|space|yard)\b", "parking lot"),
    (r"\b(?:front|entrance|entry|main) (?:gate|entrance)\b", "main gate"),
    (r"\bloading (?:dock|area|zone)\b", "loading bay"),
    (r"\bwarehouse (?:entrance|entry|doors?|shutter)\b", "warehouse door"),
    (r"\bhigh[- ]?vis(?:ibility)?\b|\breflective\b(?! hi-vis)", "hi-vis"),
    (r"\bhi-vis (?:hi-vis )?(?:vest|jacket|top|coat|shirt)\b", "hi-vis vest"),
    (r"\bhi-vis\b(?! vest)", "hi-vis vest"),   # "a woman in hi-vis" names the same garment
    (r"\bhooded (?:sweatshirt|top|jacket)\b", "hoodie"),
    (r"\b(?:delivery )?lorry\b", "truck"),
]
ANIMALS = {"dog", "fox", "deer", "cat", "cow", "goat", "monkey"}
ZONE_ALIASES = {
    "main gate": "main_gate", "gate": "main_gate", "parking lot": "parking", "parking": "parking",
    "garage": "garage", "office": "office", "loading bay": "loading_bay", "warehouse door": "warehouse_door",
    "warehouse": "warehouse_door", "substation": "substation", "north perimeter fence": "north_fence",
    "north fence": "north_fence", "perimeter fence": "north_fence", "fence": "north_fence",
}
STOP = {"at", "by", "near", "on", "beside", "next", "to", "from", "and", "with", "is", "was", "still", "the",
        "holding", "talking", "into", "inside", "outside", "towards", "toward", "along", "who", "that"}
ACTIONS = [  # ordered: first match wins
    ("tampering", r"trying the handle|forcing|prying|breaking|cutting"),
    ("climbing", r"climb(?:s|ing|ed)?\b(?! (?:out|into|in|back|down|aboard|inside))|scal(?:e|es|ing) the"),
    ("entering", r"\benter|(?:pulls?|pulling|rolls?|rolling|drives?|driving|comes?|coming|turns?|turning) in\b|arriv"
                 r"|getting back into|gets back into"),
    ("leaving", r"\bleav|exit|depart|walk(?:s|ing)? (?:away|off)|(?:drives?|driving|drove|pulls?|heads?) (?:off|out|away)"),
    ("parked", r"parked|idle|engine off|reversing into"),
    ("working", r"unload|extinguisher|guiding|patrolling|unlocking"),
    ("walking", r"walk|pacing|crossing|moving|stepping"),
    ("standing", r"standing|waiting|looking|stand|handing|at the"),
]
CUES = {
    "lights_off": r"headlights? (?:still )?off|lights off",
    "tampering": r"trying the handle|forcing|prying",
    "surveilling": r"looking (?:through|around)|peering",
    "phone": r"phone",
    "masked": r"mask|balaclava",
}
PLATE = re.compile(r"\b([A-Z]{2}\d{2}(?:[A-Z]{1,2}\d{1,4})?)\b")


@dataclass
class Detection:
    cls: str                      # vehicle | person | animal | hazard
    type: str | None = None       # pickup, car, box_truck, dog, smoke, fire ...
    color: str | None = None
    make: str | None = None
    model: str | None = None
    plate: str | None = None
    attire: str | None = None
    gender: str | None = None
    action: str = "present"
    zone: str | None = None
    cues: list[str] = field(default_factory=list)
    text: str = ""

    def describe(self) -> str:
        if self.cls == "vehicle":
            model = None
            if self.model:
                model = self.model.upper() if self.model[0].isalpha() and self.model[1:].isdigit() else self.model.title()
            vtype = {"box_truck": "box truck"}.get(self.type or "", self.type)
            if vtype == "car" and model:
                vtype = None
            parts = [self.color, (self.make or "").title() or None, model, vtype]
            s = " ".join(p for p in parts if p)
            return s[:1].upper() + s[1:] if s else "Vehicle"
        if self.cls == "person":
            who = self.gender or "person"
            return f"{who.capitalize()} in {self.attire}" if self.attire else who.capitalize()
        if self.cls == "hazard":
            return (self.type or "hazard").capitalize()
        return (self.type or self.cls).capitalize()

    def to_dict(self) -> dict:
        return asdict(self)


def _norm(text: str) -> str:
    s = " " + text.lower() + " "
    s = re.sub(r"[\u2010-\u2015\u2212]", "-", s)          # unicode hyphens/dashes: "F‑150"
    # "brown-uniformed courier" -> "courier in brown uniform"
    s = re.sub(rf"\b([a-z]+(?: [a-z]+)?)[- ](uniformed|hooded|jacketed|coated|vested)\s+({PERSON_WORDS})\b",
               lambda m: f"{m.group(3)} in {m.group(1)} " + {"uniformed": "uniform", "hooded": "hoodie",
               "jacketed": "jacket", "coated": "coat", "vested": "vest"}[m.group(2)], s)
    s = s.replace("gray", "grey").replace("hi vis", "hi-vis")
    for pat, rep in SYNONYMS:
        s = re.sub(pat, rep, s)
    s = re.sub(r"\breflective hi-vis\b", "hi-vis", s)
    s = re.sub(r"\bf[- ]?150\b", "f150", s)
    s = re.sub(r"\bpick-?up truck\b", "pickup", s)
    s = re.sub(r"\bbox truck\b", "box_truck", s)
    s = s.replace("fire extinguisher", "extinguisher")
    return s


def _zone_in(text: str) -> str | None:
    """Zone the object is *at*. 'towards the office' names a destination, so it is ignored."""
    for alias in sorted(ZONE_ALIASES, key=len, reverse=True):
        if re.search(rf"\b(?:at|in|near|beside|by|inside|outside|next to|along|through|from|into)\s+(?:the\s+)?{alias}\b", text):
            return ZONE_ALIASES[alias]
    return None


def _action(window: str) -> str:
    for name, pat in ACTIONS:
        if re.search(pat, window):
            return name
    return "present"


def _cues(window: str) -> list[str]:
    return [c for c, pat in CUES.items() if re.search(pat, window)]


def _vehicle_at(tokens: list[str], i: int) -> dict:
    """Build vehicle attributes around anchor token i (a model or type word)."""
    v: dict = {}
    tok = tokens[i]
    if tok in MODELS:
        v["model"] = "f150" if tok.startswith("f") else tok
        v["make"], v["type"] = MODELS[tok]
        if i + 1 < len(tokens) and tokens[i + 1] in TYPES:
            v["type"] = TYPES[tokens[i + 1]]
    else:
        v["type"] = TYPES[tok]
    skipped = False
    for j in range(i - 1, max(-1, i - 4), -1):  # scan back for make and colour
        w = tokens[j]
        if w in MAKES:
            v.setdefault("make", MAKES[w])
        elif w in COLORS and "color" not in v:
            v["color"] = "grey" if w == "gray" else w
        elif w in MODELS:
            continue
        elif w in {"a", "the", "same", "light", "dark", "delivery"}:
            continue
        elif skipped or j == 0:
            break
        else:  # one unknown word, e.g. a brand name: "white FreshCo box truck"
            skipped = True
    return v


def parse_description(description: str, camera_zone: str | None = None) -> list[Detection]:
    """Extract detections from one frame description."""
    out: list[Detection] = []
    plates = PLATE.findall(description)
    for clause in re.split(r"(?<=[.;!])\s+", description.strip()):
        if not clause:
            continue
        low = _norm(clause)
        zone = _zone_in(low) or camera_zone
        negated = bool(re.search(r"\bno (?:more )?(?:smoke|fire|flames)\b|extinguished|\bfire (?:is )?out\b|put out", low))

        # ---- people -------------------------------------------------------
        mentions = []  # (start, end, kind, payload) in clause order
        # attire capture is capped at 3 words so a second person later in the clause is still found
        for m in re.finditer(rf"\b{PERSON_WORDS}\b(?:\s+(?:in|wearing|dressed in|clad in)\s+(?:an?\s+|the\s+)?((?:[a-z\-]+\s?){{1,4}}))?", low):
            attire, end = None, m.end() if not m.group(1) else m.start(1)
            if m.group(1):
                words, cand = [], m.group(1).split()
                g = next((k for k, w in enumerate(cand[:4]) if w in GARMENTS), None)
                if g is not None:  # stop at the garment noun
                    words = cand[:g + 1]
                else:  # no garment named: keep only colours ("guard in black stands" -> "black")
                    for w in cand:
                        if w not in COLORS or len(words) >= 2:
                            break
                        words.append(w)
                attire = " ".join(words) or None
                end = m.start(1) + len(" ".join(words))
            head = "guard" if m.group(0).startswith("security") else m.group(0).split()[0]
            mentions.append((m.start(), end, "person", {"attire": attire, "gender": head}))
        # ---- vehicles -----------------------------------------------------
        toks = [(t.group(0), t.start(), t.end()) for t in re.finditer(r"[a-z0-9_\-]+", low)]
        words = [w for w, *_ in toks]
        skip = set()
        for i, (tok, s, e) in enumerate(toks):
            make_only = (tok in MAKES and (i + 1 >= len(words) or (words[i + 1] not in MODELS and words[i + 1] not in TYPES))
                         and (i == 0 or words[i - 1] not in MAKES))
            if i in skip or not (tok in MODELS or tok in TYPES or make_only):
                continue
            if make_only:
                v = {"make": MAKES[tok]}
                if i > 0 and words[i - 1] in COLORS:
                    v["color"] = "grey" if words[i - 1] == "gray" else words[i - 1]
                mentions.append((toks[i - 1][1] if "color" in v else s, e, "vehicle", v))
                continue
            v = _vehicle_at(words, i)
            if tok in MODELS and i + 1 < len(words) and words[i + 1] in TYPES:
                skip.add(i + 1)
                e = toks[i + 1][2]
            bare = set(v) == {"type"} and i > 0 and words[i - 1] in {"the", "that", "its"}
            if bare:  # anaphora ("beside the pickup") refers to a vehicle already mentioned
                continue
            start = s
            for j in range(i - 1, max(-1, i - 4), -1):
                if words[j] in COLORS or words[j] in MAKES:
                    start = toks[j][1]
            mentions.append((start, e, "vehicle", v))
        mentions.sort(key=lambda m: m[0])

        def window_after(idx: int) -> str:
            """Text from a mention to the next mention: where its verb lives."""
            end = mentions[idx][1]
            nxt = mentions[idx + 1][0] if idx + 1 < len(mentions) else len(low)
            return low[end:nxt]

        for idx, (s, e, kind, p) in enumerate(mentions):
            w = window_after(idx)
            if kind == "person":
                out.append(Detection("person", attire=p["attire"], gender=p["gender"], action=_action(w),
                                     zone=zone, cues=_cues(w), text=clause))
            else:
                act = _action(w)
                if act in {"walking", "working", "standing"}:
                    act = "present"
                det = Detection("vehicle", type=p.get("type"), color=p.get("color"), make=p.get("make"),
                                model=p.get("model"), action=act, zone=zone, cues=_cues(w), text=clause)
                if plates and sum(1 for m in mentions if m[2] == "vehicle") == 1:
                    det.plate = plates[0]
                out.append(det)
        # ---- animals & hazards -------------------------------------------
        for a in ANIMALS:
            if re.search(rf"\b{a}s?\b", low):
                out.append(Detection("animal", type=a, action=_action(low), zone=zone, text=clause))
        if not negated:
            if re.search(r"\bfire\b|flames?", low):
                out.append(Detection("hazard", type="fire", zone=zone, text=clause))
            elif re.search(r"\bsmoke\b", low):
                out.append(Detection("hazard", type="smoke", zone=zone, text=clause))
    if any(d.cls == "hazard" and d.type == "fire" for d in out):  # "smoke ...; flames visible" is one fire
        out = [d for d in out if not (d.cls == "hazard" and d.type == "smoke")]
    return out
