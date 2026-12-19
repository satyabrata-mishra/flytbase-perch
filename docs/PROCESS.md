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

## 4. Honest caveats
- Captions are scripted, so the 100% scores are **in-distribution**. Next: paraphrase the captions with an LLM and
  measure how the deterministic parser degrades against an LLM extractor.
- Identity from captions relies on attire/colour; two people in identical clothing would merge.

## 5. Prompt log
(appended as the build goes)
