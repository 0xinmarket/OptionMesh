# OptionMesh Academy — Chapter 9: Volatility and volatility index

**Duration:** 55 minutes
**Level:** Intermediate
**Prerequisites:** IV and Chapter 3
**Dataset:** `vol-surface-btc-v1` — no live data

# Lesson 9.1 — How do I read the Volatility module?

**Duration:** 13 minutes

## Objectives

- distinguish smile, skew, term, surface and historical;
- identify axes and source price of IV;
- different IV from venue and local IV;
- read rank and percentile without signal.

## Short answer

Volatility organises IV by strike or delta, expiry and time. The smile is a cut of expiry, the term structure compares the maturities, the surface combines the two axes and the historical follows a defined measurement. Each IV retains its source price and method.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Expiry | 25Δ put | ATM | 25Δ call |
|---|---:|---:|---:|
| 7D | 72 % | 64 % | 61 % |
| 30D | 69 % | 62 % | 60 % |
| 90D | 66 % | 60 % | 59 % |

The 30D Smile is the central line. The term structure ATM is 64 → 62 → 60%. The surface contains the nine points. The skew 25Δ shall specify its difference formula.

A mark IV published by the venue is observed as such. A local IV is calculated by inversion BSM. They may differ.

## In OptionMesh

The module displays ticker, mode, venues, snapshot, axis, expiry and type of IV. IV Rank and IV Percentile have a historical window and sample size.

## Common mistakes

- read 62 as 0.62 in the interface without conversion;
- compare mark IV and mid IV without saying;
- call surface a single cut;
- treat high rank as a recommendation.

## What this screen does not establish

IV does not provide direction, volatility or appropriate action.

## Check your understanding

1. What is ATM 30D? 2. What series forms the term structure ATM? 3. Why can two IV differ?

<details><summary>Reply</summary>

1. 62%. 2. 64, 62, 60%.

</details>

## Key takeaway

- Each view is a defined cut of the surface.
- IV retains source price, axis and expiry.
- Rank and percentile describe a history, not a signal.

## Sources

Volatility Module and Courses Options Chapters 7, 10 and 11.

## Add to my notes

Describe the table in three sentences: smile, term, surface.

---

# Lesson 9.2 — How to recognize a fragile or incomplete surface?

**Duration:** 14 minutes

## Objectives

- check a quote before IV;
- spot wings, sparsity and stale;
- include a declared interpolation;
- prefer absence to an invented curve.

## Short answer

A reliable surface begins with valid, timestamped quotes. Zero bids, crossed quotes, extreme spreads, illiquid wings, stale points or sparse expiries can make an IV unavailable or fragile. Interpolation must not mask the absence of observations.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Strike | Bid/ask | State | Treatment |
|---:|---:|---|---|
| 60k | 12/13 | valid | IV retained |
| 65k | 9/8 | cross-section | excluded |
| 70k | 0/5 | zero bid | excluded from strip according to rule |
| 75k | 3/3,2 | valid | retained |
| 80k | quote aged 45 min | Stale | excluded or labelled |

The final cut contains 60k and 75k. A line between them can be drawn as interpolation if it is clearly named; it does not create quotes at 65k/70k.

## In OptionMesh

The module indicates number of points, coverage, exclusions and method. The graphs have a tabular alternative showing the holes.

## Common mistakes

- reverse an IV on cross-quote;
- display zero IV for failure;
- smooth wings beyond observations;
- hide sample size of one percentile.

## What this screen does not establish

A smooth curve is not evidence of continuous liquidity or lack of arbitration.

## Check your understanding

1. Which strikes remain? 2. Does interpolation create a quote? 3. What should be done with the stale point?

<details><summary>Reply</summary>

1. 60k and 75k. 2. No. 3. Exclude or mark it according to rule.

</details>

## Key takeaway

- The quality of the quotes precedes the surface.
- Interpolated is not observed.
- An honest hole is better than an invented point.

## Sources

Surface checks and missing data charter.

## Add to my notes

Classify the five strikes and justify each exclusion.

---

# Lesson 9.3 — How does OptionMesh construct the volatility index?

**Duration:** 14 minutes

## Objectives

- describe the strip OTM;
- identify forward and K0;
- understand constant interpolation;
- distinguish VI30 and IV ATM.

## Short answer

Volatility Index combines quotes OTM on several strikes to estimate a model-free variance at each maturity, then interpolates two frames around 14, 30 or 60 days. VI30 is a multi-strike measurement; this is not IV of a contract ATM and this is not Cboe VIX.

## Form OM-F08 — Simplified contribution

$$Contribution_i\propto \frac{\Delta K_i}{K_i^2}Q(K_i)$$

Each quote contributes with a weight related to spacing and strike. The complete formula and forward correction are in the Options course.

## Formula sheet OM-F09 — Interpolation at constant maturity

For total variances `W1=σ1²T1` and `W2=σ2²T2`, the target `W*` is interpolated between `T1` and `T2` and annualized by `σ*=sqrt(W*/T*)`.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Maturities 24D and 38D frame 30D. Total educational variances 0.0100 and 0.0170. Temporal weight: 8/14 to 24D and 6/14 to 38D. `W30=0,0130`. With `T*=30/365`, `VI30=sqrt(0,0130/(30/365))≈39,77 %`.

The example is simplified to show interpolation; the actual calculation starts with the complete strip, forward and K0.

## In OptionMesh

The module displays horizon, maturities used, number of strikes, mode, venues, snapshot, freshness and diagnosis.

## Common mistakes

- directly interpolate two volatility values without a documented method;
- call VI30 "VIX crypto" without qualification;
- Confound horizon 30D and expiry sided;
- forget the excluded quotes.

## What this screen does not establish

VI30 is neither tradable instrument nor certain future variation nor direction.

## Check your understanding

1. Which maturities bracket 30 days? 2. Does VI30 use a single strike? 3. Why is VI30 not a listed expiry?

<details><summary>Reply</summary>

1. 24D and 38D. 2. No. 3. It's an interpolated target.

</details>

## Key takeaway

- The index starts from a strip OTM.
- Constant maturity is interpolated.
- VI30 differs from ATM IV and from Cboe VIX.

## Sources

OptionMesh VI14/30/60 method (local conventions verified 2 October 2026), [Cboe VIX methodology](https://cdn.cboe.com/api/global/us_indices/governance/VIX_Methodology.pdf), and Options Chapter 12. The Cboe reference explains the methodology; it does not identify OptionMesh VI as the Cboe VIX.

## Add to my notes

Write down the four steps: validate quotes, calculate variance for two maturities, then interpolate to the target horizon.

---

# Lesson 9.4 — When should the index be unavailable?

**Duration:** 14 minutes

## Objectives

- recognise a lack of supervision;
- read four diagnoses;
- distinguish cache and current calculation;
- refuse extrapolation and zero silent.

## Short answer

The index becomes unavailable when the quotes, strikes, maturities or timestamps do not allow the documented calculation. A 30D target requires valid frames. Without them, the result is `—` with reason; Never zero or hidden extrapolation.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Cases | Maturities/state | Result |
|---|---|---|
| A | 24D + 38D valid | VI30 available |
| B | 10D + 24D only | `no_bracketing_expiries` |
| C | 24D + 38D but 1 strike valid each | `insufficient_strip` |
| D | Cross quotes | `invalid_quotes` |
| E | current calculation fails, 20 min cache | cache displayed `stale`, never live |

Diagnostics are quality information. In B, the market does not have zero volatility; the product cannot build its target according to the rule.

## In OptionMesh

The error banner retains horizon, reason, coverage and last possible value. The other modules remain accessible.

## Common mistakes

- extrapolate 24D to 30D without badge;
- display 0;
- keep an old value without timestamp;
- Confound calculation failure and lack of volatility.

## What this screen does not establish

Unavailable does not mean calm, no risk or no market.

## Check your understanding

1. Why does B fail? 2. What to show for E? 3. Is Zero acceptable?

<details><summary>Reply</summary>

1. No maturity lies above the 30-day target. 2. The cached value must display both its age and stale status. 3. No.

</details>

## Key takeaway

- A target requires a valid framework.
- Every failure has a reason.
- Cache, stale and live remain distinct.

## Sources

Error contracts Volatility Index and freshness rules.

## Add to my notes

Reword B to E without using "zero".

---

# Chapter 9 review — Block 1
1. What is a smile? 2. What is a term structure? 3. Mark IV and local IV are identical? 4. Is a cross-quote valid? 5. Does Interpol mean observed? 6. Does a smooth curve prove liquidity? 7. What should IV Rank wear? 8. Does IV indicate a direction?

<details><summary>Corrected</summary>

1. Select an expiry slice. 2. Compare maturities. 3. Not necessarily. 4. No. 5. No. 6. No. 7. The observation window and sample. 8. No.

</details>

## Essential note — Volatility structure

## Essential note

The Volatility module organises IV by strike/delta, expiry and historical. Smile, skew, term structure and surface are different views. Each curve keeps ticker, venues, expiry, axis, source price and snapshot.

Quality begins with quotes. Crossed quotes, zero bids, extreme spreads, stale wings or sparse expiries may be excluded. Interpolation links points according to a method; it does not create observations. IV Rank and IV Percentile require a window and a sample.

## Common mistakes

- mix IV from different sources;
- forget the percentage/decimal scale;
- fill holes;
- take rank or skew for a signal.

## Review questions

1. Distinguish Smile and surface. 2. Why name the source price? 3. What quote controls? 4. What does interpolate mean? 5. What does IV not predict?

# Chapter 9 review — Block 2
1. Does VI30 use multiple strikes? 2. What are K0 and the forward? 3. Are two bracketing maturities required? 4. Is VI30 the same as ATM IV? 5. Is it the Cboe VIX? 6. What does `insufficient_strip` mean? 7. Is stale cached data live? 8. Does unavailable mean zero volatility?

<details><summary>Corrected</summary>

1. Yes. 2. Elements of strip construction 3. Yes. 4. No. 5. No. 6. Not enough valid strikes. 7. No. 8. No.

</details>

## Essential note — Volatility index and unavailability

## Essential note

A Volatility Index derives variance from a strip of OTM options, determines the forward and K0, calculates each maturity, then interpolates between maturities around a 14-, 30- or 60-day target. The target maturity is not necessarily quoted directly. VI30 uses multiple strikes and differs from ATM IV and the Cboe VIX.

A target requires bracketing maturities, a sufficiently complete strip and valid quotes. Diagnostics such as `no_bracketing_expiries`, `insufficient_strip` and `invalid_quotes` explain why a value is unavailable. A previous value may be displayed as stale cached data with its age, never as live data.

## Common mistakes

- silently interpolate out of range;
- replace a failure by zero;
- hide excluded strikes;
- call VI30 for sure forecast.

## Review questions

1. What steps build VI30? 2. Why are two maturities required? 3. How does VI30 differ from ATM IV? 4. When is `—` displayed? 5. What does a stale cached value mean?

# Guided summary — Chapter 9

Describe a surface reduced to two valid points and a VI30 value that is unavailable because no later bracketing expiry exists. The answer must distinguish visible interpolation on the surface from the index's inability to interpolate across maturities.
