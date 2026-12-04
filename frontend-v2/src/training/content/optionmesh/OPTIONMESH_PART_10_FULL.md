# OptionMesh Academy — Chapter 11: Diagnosis, synthesis and autonomy

**Duration:** 35 minutes
**Prerequisites:** OptionMesh full curriculum
**Dataset:** `capstone-optionmesh-v1` — no live data

# Lesson 11.1 — What should I do with loading, stale, partial or unavailable states?

**Duration:** 11 minutes

## Objectives

- distinguish six states;
- choose an appropriate check;
- preserve other modules;
- refuse silent replacement data.

## Short answer

Loading means the resource is being retrieved. Refreshing may retain the previous value during revalidation. Stale identifies an old observation. Partial indicates incomplete coverage. Unavailable means that no usable value is available. Error describes a technical failure. Each state calls for a different action, never an invented value.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| State | View | Reasonable action |
|---|---|---|
| loading | skeleton + wording | wait or change module |
| Refreshing | old marked value | check time |
| Stale | value + age | reduce the conclusion, restart |
| partial | value + coverage | name available scope |
| unavailable | `—` + reason | consult diagnostic/other module |
| error | isolated module + retry | try again without blocking the terminal |

The message `FLOW FEED UNAVAILABLE · local market-data service unavailable` describes an unavailability of service. It does not mean zero print.

## In OptionMesh

Each module has an error boundary. A local failure must not bring down the entire shell. Retry requests the resource again; it does not guarantee that the external source will respond.

## Common mistakes

- replace unavailable by zero;
- name live stale;
- hide partial coverage;
- reload the entire application for an isolated failure.

## What this screen does not establish

A technical state does not describe the economic activity of the market.

## Check your understanding

1. What does stale mean? 2. Is unavailable equivalent to zero? 3. What is a boundary used for?

<details><summary>Reply</summary>

1. Last old value. 2. No. 3. Isolate module failure.

</details>

## Key takeaway

- The resource state is part of the data.
- A breakdown is not a market observation.
- The terminal remains navigable where possible.

## Sources

Error Boundary module, resource store and API states.

## Add to my notes

Write the right action for each of the six states.

---

# Lesson 11.2 — How to check a discrepancy between two screens?

**Duration:** 12 minutes
**Prerequisites:** Lesson 11.1

## Objectives

- apply a diagnostic procedure;
- distinguish definition difference and bug;
- produce a reproducible report;
- do not modify the data to match them.

## Short answer

Check the definition, source, unit, scope, timestamp, mode, cache, rounding and transformation in sequence. Most differences can be explained by this framework. A difference that persists with identical inputs becomes an anomaly to document.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Comparison | Explanation |
|---|---|
| Chain IV 62, Volatility IV 63 | mark IV vs mid IV |
| Live Flow 18 prints, Interval 17 | an off-bucket print closed |
| OI Explorer covers 103 BTC; GEX covers 93 BTC | Strike excluded because its Greek is unavailable |
| Contract strike 70,000, detail 7,000 | same contract/unit/snapshot: bug |

Minimum ratio: URL, version, time, ticker, mode, venues, filters, header captures, expected/observed values and steps.

## In OptionMesh

Research and deep-links facilitate reproduction. Sensitive data must remain within the local scope; the report does not contain credentials.

## Common mistakes

- report without time;
- compare two different definitions;
- forget the cache;
- round up to mask a factor ten.

## What this screen does not establish

Solving a discrepancy does not validate the entire module; the verdict relates to the case reproduced.

## Check your understanding

1. Why 62/63? 2. Why 18/17? 3. What difference is a bug?

<details><summary>Reply</summary>

1. Prices IV different. 2. Bucket Window. 3. Strike 70,000/7,000.

</details>

## Key takeaway

- Align definitions before numbers.
- A diagnosis keeps all metadata.
- A persistent anomaly is not mentally corrected.

## Sources

Diagnostic procedure OptionMesh and contract tests.

## Add to my notes

Write the minimum ratio of the strike bug.

---

# Lesson 11.3 — How do I produce a complete OptionMesh analysis summary?

**Duration:** 12 minutes
**Prerequisites:** all parties

## Objectives

- structure a synthesis in six paragraphs;
- connect seven modules;
- separate observations and transformations;
- End up with limits, not action.

## Short answer

A complete synthesis describes: scope, observations, calculations, aggregations, assumptions and limits. It can connect multiple screens if their hours and scopes are compatible. It does not transform this coherence into advice.

## Guided demonstration — capstone

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**  
> Dataset: frozen capstone folder covering seven modules.

### 1. scope

BTC, 12:02 UTC, options venues A and B, AGGREGATED mode, Binance spot; main expiry 25SEP26. Venue B has partial coverage and does not include the 75k strike.

### 2. Comments

Spot 71 250; Chain call 70k bid/ask 9 900/10 100; OI call 61 BTC; 18 prints selected on 24 h, including a print 0.10 BTC at 9 980.

### 3. Calculations

Midpoint 10,000; premium print 998 USD; mark IV 62 %; Delta Flow exploitable +6 737.5 USD-delta.

### 4. Aggregations

Interval Flow closes four buckets; Market Tide juxtaposes window premium and OI; Exposure Table aggregates by strike and expiry; VI30 uses several strikes and two maturities.

### 5. Assumptions

GEX +1.2 M to strike 70k depends on the sign call positive/put negative.

### 6. Limits

Opening or closing status, other legs, account ownership and dealer inventory remain unknown. Venue B has partial coverage. Neither a proxy nor a displayed row predicts direction. No screen prescribes an action.

## In OptionMesh

Each paragraph may contain a link to the corresponding module. Personal notes keep the synthesis locally; they do not become a shared signal.

## Common mistakes

- mix observations and calculations in one sentence;
- forget the different telescopes;
- accumulate correlated metrics as independent evidence;
- Finally, "so you have to...".

## What this screen does not establish

A coherent synthesis provides no certainty, strategy or recommendation.

## Check your understanding

1. What are the six paragraphs? 2. Which metric depends on the sign? 3. What final sentence respects the scope?

<details><summary>Reply</summary>

1. scope, observations, calculations, aggregations, assumptions, limits. 2. GEX. 3. A sentence exposing the unknown and refusing the action.

</details>

## Key takeaway

- A synthesis retains the hierarchy of evidence.
- The links between screens require compatible contexts.
- The limits are the conclusion.

## Sources

All methodologies OptionMesh and editorial charter.

## Add to my notes

Rewrite the capstone in six sentences, one per paragraph.

---

# Chapter 11 review — Block 1
1. Does stale mean absent? 2. Should a partial state identify the missing coverage? 3. Is unavailable equal to zero? 4. Does a module error block the entire shell? 5. What should be checked before reporting a bug? 6. Do mark IV and mid IV use the same definition? 7. What should a report contain? 8. Does one case verdict validate the entire module?

<details><summary>Corrected</summary>

1. No. 2. Yes. 3. No. 4. No, when isolation works. 5. Definition, source, unit, scope, time, mode, cache and rounding. 6. No. 7. URL, context, time, screenshots, steps and expected/observed result. 8. No.

</details>

## Essential note — Diagnosis of a state or divergence

## Essential note

Loading, refreshing, stale, partial, unavailable and error describe different states. Refreshing can retain an older value; stale displays its age; partial identifies the missing coverage; unavailable gives a reason; error remains isolated and offers a retry. No technical state describes market activity.

For a divergence, align the definition, source, unit, scope, timing, mode, cache, rounding and transformation. An explained difference is not a bug. A persistent incompatibility with the same inputs must be documented with the URL, context, screenshots and reproduction steps.

## Common mistakes

- turning a failure into zero;
- call live stale;
- compare different fields of definitions;
- report without reproduction;
- generalize a local verdict.

## Review questions

1. Distinguish stale and unavailable. 2. What does partial mean? 3. Why isolate the module? 4. What divergence checklist? 5. What does a report contain?

# Chapter 11 review — Block 2
1. What are the six sections? 2. Do observations and calculations have the same status? 3. Is GEX assumption-dependent? 4. Does CDF indicate direction? 5. Should partial venue coverage be disclosed? 6. Are several correlated metrics independent? 7. Should a synthesis end with an action? 8. Do notes become a signal?

<details><summary>Corrected</summary>

1. scope, observations, calculations, aggregations, assumptions, limits. 2. No. 3. Its sign, yes. 4. No. 5. Yes. 6. No. 7. No. 8. No.

</details>

## Essential note — Auditable summary

## Essential note

An OptionMesh synthesis follows six blocks. The fixed scope ticker, sources, mode, windows and hours. Observations cite public data. Calculations name formulas and units. Aggregations explain clustering and coverage. The assumptions set out signs, models and parameters. The limits say what remains unknown.

Connecting screens requires compatible contexts. A repeated measurement in several forms does not become several independent evidence. The text remains descriptive and ends with uncertainties, never with action.

## Common mistakes

- Clear the provenance;
- mix the statuses;
- add together the apparent certainties;
- o Provide coverage;
- propose a strategy.

## Review questions

1. Why start with the scope? 2. What does the calculation block contain? 3. Why separate assumptions? 4. What are related evidence? 5. How can I conclude?

# Final evaluation — Understanding OptionMesh

The final evaluation contains 36 questions in `OPTIONMESH_FINAL_ASSESSMENT.md`. It checks navigation, quality, contracts, flow, OI, graphs, exposures, volatility and synthesis. No item asks for a trading decision.

# Final summary

You have finished when you can take any terminal value and explain where it appears, what it measures, where it comes from, when it was observed, how it was transformed, which unit it uses, what it describes and what it does not prove.
