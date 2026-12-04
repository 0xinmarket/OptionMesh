# OptionMesh Academy — Chapter 3: Data truth, freshness and quality

**Duration:** 48 minutes
**Level:** starting to intermediate
**Prerequisites:** Chapter 1 and Chapter 2
**Version:** 1.0 — 1 September 2026

# Lesson 3.1 — Observed, calculated, aggregated, interpolated or assumed?

**Duration:** 11 minutes
**Prerequisites:** Lesson 1.3

## Objectives

- assigning evidence status to a value;
- describe the processing chain;
- recognize a model assumption;
- limit a conclusion according to status.

## Short answer

An **observed** value comes from a source. A **calculated value** applies a formula. An **aggregated value** combines observations. An **interpolated value** estimates a point between observations. An **assumed value** depends on a convention that is not itself observed.

These statuses may be combined. An aggregated GEX is calculated from observed OI, grouped between contracts and dependent on a sign assumption.

## Courses explained

| Status | Control issue | Example |
|---|---|---|
| Observed | What source has it published? | bid/ask, print, OI |
| Calculated | Which formula and inputs? | DTE, midpoint, local IV |
| Aggregate | Which lines were grouped? | OI multi-venue |
| Interpolated | Which points bracket the target? | VI30 between two maturities |
| Suppose | What convention could be changed? | sign of a proxy GEX |

An `mark` published by a venue is observed as the value of venue, even if it results from an internal calculation not visible. A local IV OptionMesh is calculated as the terminal reverses a price according to a documented model.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**  
> Game `quality-states-v1`

| Field | Value | Main status |
|---|---:|---|
| Ask Deribit | 0.049 BTC | observed |
| midpoint | 0.047 BTC | calculated |
| DTE | 24.58 days | calculated |
| OI two venues | 154.2 BTC | then aggregated |
| VI30 | 63,4 % | then interpolated |
| GEX | +1.8 M USD | calculated, aggregated and assumed |
| intention of the trader | — | unknown |

The word "main" avoids masking previous steps. For VI30, the assessments are observed, the contributions of variance are calculated and then two maturities are interpolated.

## In OptionMesh

The status appears in labels, info-bullets, methodological panels or scope strips. If the status is not visible nearby, check the context lesson before using the value.

## Common mistakes

- call "data" any number displayed without specifying its status;
- believing that the aggregate means observed;
- present an interpolated value as a directly quoted maturity;
- hide an assumption because the formula is correct.

## What this screen does not establish

The status does not consider a value to be good or bad. It indicates the nature of the evidence and the appropriate controls.

## Check your understanding

1. Is a midpoint observed?
2. Why does GEX have several statuses?
3. Is a 30-day constant maturity necessarily quoted directly?

<details><summary>Reply</summary>

1. No, it is calculated from valid Bid and Ask.
2. It aggregates inputs, applies a formula and depends on a sign assumption.
3. No. It is usually interpolated between two bracketing maturities.

</details>

## Key takeaway

- The status describes the chain of evidence.
- Several statuses may be combined.
- An assumption remains visible even if the calculation is reproducible.

## Sources

Editorial chart, methodologies GEX and Volatility Index.

## Add to my notes

Classify five values on your screen using the five statuses.

---

# Lesson 3.2 — Source, snapshot, timestamp and freshness: what is the difference?

**Duration:** 12 minutes
**Prerequisites:** Lesson 3.1

## Objectives

- Differentiating source time, collection and reading;
- calculate the OM-F01 age;
- qualify fresh, old or unknown;
- understanding cache and revalidation.

## Short answer

The source identifies the origin. The snapshot brings together a coherent state. Timestamp indicates when an observation or calculation has been produced. The freshness compares this hour to the reading hour according to a dataset specific rule.

A timestamped value can be old. A recently calculated value can be based on an older source snapshot. Important timestamps must remain traceable.

## Formula sheet OM-F01 — Data age

$$
\mathrm{age}=t_{read}-t_{data}
$$

**Reading:** The reading time is subtracted from the data.
**Unit:** seconds, minutes or hours.
**Limit:** age is neither complete nor accurate.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Reading time: `12:02:00 UTC`.

| Dataset | Time | Age | Educational status |
|---|---:|---:|---|
| Chain A | 12:01:42 | 18 s | Fresh |
| OI B | 11:45:00 | 17 min | old for this comparison |
| VI30 cache | 12:00:30 | 90 s | recent cache, to be reported |
| quote without hours | unknown | unknown | unknown freshness |

Thresholds depend on the dataset. Ten minutes may be acceptable for a snapshot of OI daily and too long for a print flow.

## In OptionMesh

The shell indicates the overall freshness or returns to the module. A cache is not an error if it is labelled with its time and reason. Revalidation attempts to update the resource without deleting a last usable value.

## Common mistakes

- use the reading time as the source time;
- apply the same threshold to all datasets;
- hide the cache behind the live word;
- consider an hour absent as recent.

## What this screen does not establish

A low seniority does not prove full coverage or lack of error of source.

## Check your understanding

1. How old is Chain A?
2. Can a cache be usable?
3. What to conclude without timestamp?

<details><summary>Reply</summary>

1. 18 seconds. 2. Yes, if it is appropriate and declared. 3. The freshness is unknown.

</details>

## Key takeaway

- Timestamp and freshness are different.
- The threshold depends on the type of data.
- Cache and last value must be reported.

## Sources

Resource store, revalidation rules and module methodologies.

## Add to my notes

Calculate the age of the four rows of the table without looking at the result column.

---

# Lesson 3.3 — Why are zero, dash and unavailable not equivalent?

**Duration:** 12 minutes
**Prerequisites:** Lesson 3.1

## Objectives

- Distinguish a null value from an absent value;
- name the reason for unavailability;
- preserve partial data;
- refuse silent substitution.

## Short answer

`0` is a value. `—` is an absence or inapplicability display. `null` is an internal data state that must be accompanied by a useful reason. `Partial` means that part of the scope is available. None of these states should be converted silently into another.

## Courses explained

| State | Correct phrase |
|---|---|
| `0` | the valid source or calculation returns zero |
| `—` | no exploitable value is displayed here |
| `null: missing_quote` | the calculation is impossible because no valid quote is available |
| `partial: venue_B` | the result includes venue A but not venue B |
| `not_applicable` | the measure does not apply to this field |

A zero height bar and an absent bar must also be distinguishable from colour.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Contract | Volume | OI | local IV | Coverage |
|---|---:|---:|---:|---|
| A | 0 | 120 | 58 % | Complete |
| B | — | 0 | — (`missing_quote`) | Complete |
| C | 14 | — | 61 % | OI venue B absent |

A proves zero observed volume in the window. B provides no usable volume but does provide zero OI. C allows volume and IV to be read, but not total multi-venue OI.

## In OptionMesh

The tables use `—` for visible absence. The state bands must provide the reason when known. Calculations that cannot be produced return an absence, never a zero comfort.

## Common mistakes

- add `—` as zero;
- hide a venue missing in a total;
- display a continuous graph through a hole;
- replace an impossible calculation with the last value without a static/cache badge.

## What this screen does not establish

There is no evidence of absence of activity, absence of contract or zero economic value.

## Check your understanding

1. What contract proves a zero volume?
2. Can OI of C enter a full total?
3. What is missing for IV of B?

<details><summary>Reply</summary>

1. A. 2. No, except explicitly partial total. 3. A valid quote.

</details>

## Key takeaway

- Zero is a value; the dash is an absence.
- A reason for unavailability improves diagnosis.
- Partial coverage remains partial in total.

## Sources

API contracts and truth rules OptionMesh.

## Add to my notes

Reword each row of the table without using the word "nothing".

---

# Lesson 3.4 — How do RAW, AGGREGATED, cache and fallback change the reading?

**Duration:** 13 minutes
**Prerequisites:** Lesson 3.2 and Lesson 3.3

## Objectives

- follow aggregation to sources;
- distinguish normalization, cache and fallback;
- identify loss of information;
- qualify a partial view.

## Short answer

RAW retains the identity from the venue and the source contract. AGGREGATED harmonizes units or gathers comparable observations. A cache reuses a value already obtained. A fallback uses a secondary source or convention when the principal fails. Everyone must be visible and traceable.

## Courses explained

A valid aggregation defines its keys: ticker, standard contract, expiry, strike, type, window and sometimes venue. Two close lines are not automatically equivalent. Standardization can convert contracts and currencies to a common unit without deleting source metadata.

A cache preserves continuity. A fallback changes the production path: another provider spot, default d-expiry time, or last known value. Fallback is acceptable only if it is documented and does not build confidence.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Six lines RAW: A1/A2 Deribit, B1/B2 Bybit, C Deribit, D Bybit. A1 and B1 share standard contract and window; A2 is out of window; B2 has an unstandardized incompatible multiplier; C and D are two strikes.

Result: four aggregated lines, including one A1+B1. The detail keeps both sources. B2 remains separated with good reason. A2 belongs to the next bucket. No print is deleted to make the table cleaner.

## In OptionMesh

Global mode switches between RAW and AGGREGATED. Modules must display their coverage and any cache or fallback used. If a module applies its own logic, its methodological banner is authoritative.

## Common mistakes

- grouping non-comparable multipliers;
- remove the provenance;
- use a fallback as the main source without a badge;
- present a last value as live.

## What this screen does not establish

AGGREGATED is no more true than RAW. It answers a different synthesis question and may lose detail.

## Check your understanding

1. Why does B2 stay separate?
2. What does a cache keep?
3. What does a fallback change?

<details><summary>Reply</summary>

1. Its economic normalization has not been validated. 2. A previously obtained value with its timestamp. 3. The source or secondary convention used to produce the value.

</details>

## Key takeaway

- Any aggregation has keys and parentage.
- Cache and fallback are two different mechanisms.
- A simple view should not erase uncertainty.

## Sources

Data modes, local cache and fallback rules OptionMesh.

## Add to my notes

Draw the A1+B1 line to the aggregated line.

---

# Chapter 3 review — Block 1
1. Is a mark IV from venue observed or recalculated by OptionMesh?
2. Is a midpoint calculated?
3. Does VI30 use interpolation?
4. Can a value be calculated and assumed?
5. What is OM-F01?
6. Does a low age prove completeness?
7. Without timestamp, what freshness to declare?
8. Does the same threshold fit every dataset?

<details><summary>Corrected</summary>

1. Observed as published value. 2. Yes. 3. Yes. 4. Yes. 5. Age. 6. No. 7. Unknown.

</details>

## Essential note — Source and freshness

## Essential note

An OptionMesh value must carry its status. Observed means received from an identifiable source. Calculated means produced by a formula. Aggregated means grouped or standardized. Interpolated means estimated between bracketing points. Assumed means dependent on an unobserved convention. These statuses can be combined: a GEX proxy is calculated and aggregated, and depends on an assumed sign.

Source, snapshot, timing and freshness answer four different questions. The source says where the input comes from. The snapshot defines a consistent state. Timestamp dates the data or calculation. The freshness compares this hour to the reading hour. Age is calculated by `t_read − t_data`, but does not measure quality or coverage.

Thresholds depend on the dataset. An expected continuous print age is faster than an OI published by snapshot. A cache can be useful if it keeps the hour and its status. A data without timestamp has an unknown freshness, never implicitly recent.

## Common mistakes

- hide an assumption behind an exact calculation;
- describe an interpolated point as if it were quoted directly;
- take the reading hour for the source hour;
- apply a single threshold to all modules.

## Review questions

1. Name the five statuses.
2. Why can they combine?
3. Difference between timing and freshness?
4. What does a recent cache prove?
5. What should be declared without an hour?

# Chapter 3 review — Block 2
1. Is `0` an absence?
2. What should a known `null` accompany?
3. Can we add to venue missing at zero?
4. Does RAW retain provenance?
5. Does AGGREGATED invent the missing ones?
6. Are Cache and fallback synonymous?
7. Should an aggregated line keep its sources?
8. Can a last value be named live without revalidation?

<details><summary>Corrected</summary>

1. No. 2. A reason. 3. No. 4. Yes. 5. No. 6. No. 7. Yes. 8. No.

</details>

## Essential note — Absence, aggregation and fallback

## Essential note

Zero, dash, null, partial and not applicable are different states. Zero is a valid value. The dash indicates that no exploitable value is displayed. Null must keep a reason when the system knows it. Partial means that part of the scope is missing. Not applicable means that the measure does not concern the field.

RAW maintains observations by source. AGGREGATED normalizes or groups according to explicit keys. Honest aggregation retains filiation, units, multipliers, timestamps and coverage. It does not merge economically incompatible contracts and does not remove embarrassing lines.

The cache reuses a value already obtained. The fallback follows another production path. Both can improve resilience, but must display time, secondary source or convention. None should be silently presented as a main live data.

## Common mistakes

- treat the dash as zero;
- mask partial coverage;
- merge incompatible multipliers;
- losing provenance;
- Hide a fallback.

## Review questions

1. What does a zero prove?
2. What does a dash mean?
3. What difference between cache and fallback?
4. Why keep filiation?
5. Is AGGREGATED automatically more complete?

# Guided summary — Chapter 3

VI30 displays `—`, with `reason=no_bracketing_expiries`, a 12:00 snapshot and a 12:02 read time. The correct description is: calculation unavailable despite timestamped inputs because no pair of expiries brackets the target; this absence is not zero volatility.
