# Process log: how this was built

This log goes into the report and the 20% "process" part of the video. It records prompts, decisions and the places I overrode the AI.

## 0. Before prompting
- Read the FlytBase brief. Noted that **code is not reviewed**: only the live link, the report and the video count.
- Scoring weights: innovation 30%, context/scalability 25%, correctness 25%, docs/process 20%.

## 1. First prompt (Claude Code, Opus)
A "hackathon co-founder" brief: analyse the problem before coding, generate 5–10 ideas, score them, pick one, define the MVP and architecture, then **wait for my approval**.

Output: 9 ideas scored on 8 dimensions. Selected concept: **Perch**, a memory-first security agent
(entity memory + context-aware triage + grounded Q&A), with pattern-of-life and real-video ingestion as the wow layer.

## 2. Key decisions (mine vs. the AI's)
| Decision | Why |
|---|---|
| Two-tier pipeline: deterministic perception/memory/rules on every frame, LLM only on rule hits | Cost/latency scale with *events*, not frames (86,400 frames/day/drone at 1 fps) |
| Rules are deterministic and unit-tested; the LLM only enriches (severity, reasoning, recommendation) | Tests stay reproducible; the LLM can't silently suppress a safety alert |
| LLM outputs cached on disk and shipped with the deploy | The live demo works even if the API key or quota fails |
| No LangChain; a hand-written tool loop for Q&A | ~100 lines, easier to explain and debug than a framework |
| Synthetic mission with **ground truth** per frame | Lets me measure perception and alert precision/recall instead of eyeballing |

## 3. Build log: what broke and what changed
| Found by | Problem | Fix |
|---|---|---|
| Printing parser output for every scripted frame | Attire regex swallowed the rest of the clause, so a second person in one sentence was lost, and so were their verbs | Cap attire at 3 words; detect actions from the text between mentions |
| Same check | "walking *towards* the office" placed the person at the office | Only preposition phrases of location (at/in/near/through…) override the camera zone |
| Same check | "beside *the* pickup" created a second vehicle | A bare type after "the" is anaphora, so it is skipped |
| Same check | "fire extinguisher" / "No smoke visible" read as fire | Strip "fire extinguisher"; negation guard |
| Evaluation harness | Smoke→fire reported as a merged identity | Intended (one incident); relabelled ground truth |
| Evaluation harness | 2 missed people (two people in one clause) | Same attire fix as above. Perception recall 97% → 100% |
| Scenario lab (manual) | "climbing over the main gate" only raised a generic after-hours alert | New `climbing` rule keyed on behaviour, not zone |
| Scenario lab (manual) | Unknown truck following the delivery truck through the gate went unnoticed | Cross-entity context: `tailgating` rule (another entity entered the same zone ≤ 90 s earlier) |
| Browser test | Ask tab crashed: effect returned `scrollIntoView()`'s Promise | Braced effect body |
| Browser test | Fixed-viewport layout squeezed the feed on shorter screens | Natural page height, fixed panel heights |

### LLM layer: switching providers and reviewing the output
Claude API credit was not available, so the LLM layer became provider-agnostic: one adapter for any
OpenAI-compatible endpoint, run on Groq's free tier (`openai/gpt-oss-120b`). Claude stays the default when a key exists.

| Found by reading the model's output | Fix |
|---|---|
| Triage tied the 19:14 fire to the 23:38 pickup ("incendiary devices", "coordinated") | Context window cut to the last 30 min; prompt allows links only via same entity or zone |
| Claimed a drone "coverage gap" during the fire; "entered twice after hours" (once was 10:02) | Prompt: no drone/battery claims unless in evidence; escalate only on a stated fact |
| Called the allowlisted night guard "unfamiliar" | Recent-activity lines now carry `(allowlisted: …)` |
| Evidence said the fire was "not on the allowlist"; guard "seen on 15 of 14 days" | Allowlist line only for vehicles/people; operational-day counting in the baseline |
| Q&A: "What happened overnight?" skipped the warehouse-door attempt; F150 answer missed the night visit | Prompt: start from `list_alerts`; use `get_entity` for one vehicle/person |
| Citations as `[​F256]`, `[ F37 ]`, `【F279】` broke the frame links | `_clean()` normalises Unicode and citation forms |
| Groq rejected `null` for optional tool fields | Optional schema fields made nullable; nulls dropped before the tool runs |
| Free tier: 100 requests/day. The retry loop slept for 14 min on the daily limit | Fail fast on long waits so the app falls back to offline answers in <0.5 s |

### Feature: incident case files (reasoning across the whole video)
Frame-level alerts were correct but disconnected: the 23:38 pickup, the 23:46 door attempt and the 23:52 idling
were five separate cards. Incidents group them deterministically and let the LLM write one report on top.

| Decision | Why |
|---|---|
| Link alerts only through the **same entity** or entities **seen together in a frame** (≤ 45 min apart) | The driver stepping out of the pickup is observed evidence; a shared zone is not |
| Same gate, 6 min later → a **"possibly related, unconfirmed"** note, not a merge | The loiterer at 00:01 may or may not be connected; the agent should not claim what it cannot see |
| Same vehicle in two incidents hours apart → an explicit memory link | "V-03 was here at 10:02" is the point of having memory |
| Timeline also includes people without alerts in the same zone | Shows the guard putting out the fire, i.e. how the incident ended |
| Scenario-lab incidents use the template report | Protects the free-tier LLM quota; the grouping itself is the same code |

Prompt fixes after reading the first reports: INC-04 left out the morning visit, INC-04/05 skipped the
6-minute coincidence, and INC-02 invented "a recent increase in perimeter activity". The prompt now requires
memory links and possible links in the summary, and forbids trends not in the facts.

### Feature: rules in plain English
A site manager should not have to edit YAML. They type "alert me if a vehicle idles at the loading bay after
9 pm"; the LLM translates; the code decides whether the translation is allowed.

| Decision | Why |
|---|---|
| The LLM only fills a fixed vocabulary (condition keys and values come from the engine and the site map) | A draft with an unknown zone, object or condition is rejected with the reason, never "best-effort" run |
| The read-back ("a vehicle · at Loading Bay · stayed ≥ 5 min · 21:00–06:00") is generated from the rule, not by the LLM | The operator checks what will actually run, not the model's description of it |
| Every draft is test-run on today's mission before activation (offline: no LLM, no shared cache) | Shows instantly whether it would fire on 3 frames or 300 |
| The LLM lists its assumptions and what it could not express | "'after 9 pm' read as 21:00–06:00" is visible, not hidden |
| Activated rules are session-only and run in the Scenario lab; not written to disk | A public demo must not let visitors change the shipped rules |
| Engine gained `time_between` (crosses midnight), `color`, `attire_any`, `known` | Needed for the requests operators actually phrase |

What the first drafts got wrong: "after 9 pm" became 21:00–23:59 (missed the night after midnight), and "the fence
or the substation" dropped the substation, with the model claiming OR was impossible. Both were prompt problems
(the prompt never said list values are alternatives); fixed in the prompt, and the validator would have caught
neither, which is why the read-back and the test run are shown to the operator.

### Robustness test: does it survive other wording?
The 100% scores were on captions written together with the parser, so they prove little. I re-captioned the
57 frames that contain objects (same timestamps, zones, ground truth) and re-scored with the AI layer off.

| Caption set | Role | Objects found | Identity | Alert precision | Alert recall |
|---|---|---|---|---|---|
| Original scripted | baseline | 100% | 100% | 100% | 100% |
| Reworded by hand | dev set: fixed on it | 96% → 100% | 55% → 100% | 48% → 100% | 80% → 100% |
| gpt-oss, natural style | held-out, then fixed on it | 100% → 100% | 55% → 91% | 80% → 100% | 90% → 100% |
| gpt-oss, terse operator log | **held-out, never tuned on** | **100%** | **64%** | **92%** | **100%** |

(Objects found = class-level recall; identity = each real object maps to exactly one id.)

What broke: "car park" parsed as a car (7 false "new vehicle" alerts); unknown synonyms ("gray", "high-visibility",
"lorry", "someone", "front gate", "loading dock") split one person into up to six ids; "fire out, no smoke left"
still raised a critical fire alarm; "climbs out of the driver's seat" fired the climbing rule; a Unicode
non-breaking hyphen in "F‑150" split the pickup and hid the repeat-entry alert.

Fixes were generic (synonym normalisation before parsing, attire ends at the garment noun, pre-modifier attire
"brown-uniformed courier", fire supersedes smoke within a frame, narrower climbing), and a regression in the
existing tests ("climbing the main gate" stopped counting) was caught and fixed.

Deliberately not fixed: "guard in black" is not merged with "guard in black uniform". Looser attire matching
would let a stranger in black inherit the guard's allowlist status. Still open on the terse set: shorthand
"Man grey hoodie" (no "in") splits identities. Alerts are robust anyway (no misses, one duplicate) because rules
key on class, zone and time; identity is the weak point. Next step: an LLM extractor as a fallback when the parser
sees a person with no attire.

### Feature: autonomous response flights (the agent acts)
Asked for three "next level" options; I chose the drone acting on its own alerts over an operator-feedback loop and
an anomaly detector, because it turns the analyst into an agent and matches what docked-drone platforms do.

Decisions: the planner is deterministic code with hard limits (geofence 3 m inside the boundary, 30% battery reserve,
altitude per target type), not the LLM, and nothing flies without operator approval; a loudspeaker warning needs its
own approval. Battery drain (0.8%/min) is the median measured from the mission telemetry, not a guess. Approvals stay
in the browser, so one visitor's approval never changes what the next one sees. No drone is connected: flights are
simulated on the map and labelled as such.

What testing changed: the first plans said "fly 3 m to the Main Gate" because the trigger frame already has the drone
overhead, so plans now say "stay on target instead of resuming patrol"; a person leaving was told to "record the
plate"; and the replay originally showed the whole plan at 23:38, leaking re-targets that only happen at 23:43 and
23:46, so every waypoint now carries the time it was decided. A test caught hold time rounded up (0.75 min shown as
1 min while the text said "hand over"); hold time now rounds down, since battery is a hard limit.

The measurable result: during the night intrusion the scripted patrol had the intruders in view in 7 of 18 minutes,
and the fire in 2 of 11. The plan keeps the target in view.

## 4. Honest caveats
- The headline 100% scores are on scripted captions (in-distribution). On a held-out caption set written by another
  model the core still finds every object and raises every expected alert, but identity drops to 64% (see the
  robustness section). The reworded sets have one author each; a real VLM over real footage would be the true test.
- Identity from captions relies on attire/colour; two people in identical clothing would merge.

## 5. Prompt log
(appended as the build goes)
