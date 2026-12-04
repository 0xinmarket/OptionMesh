# OptionMesh Academy — Chapter 11: Smile, skew, term structure and surface

**Course:** Understanding options
**Level:** I2 — Advanced intermediate
**Estimated duration:** 1 hour 30 minutes
**Contents:** 5 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

A single volatility does not generally describe all the prices of a chain. IV varies according to the strike and expiry. Smile, skew, term structure and surface organize these differences without automatically assigning them a single cause.

This chapter first learns to distinguish observed points, reversed values and interpolation.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- build a smile IV by expiry;
- calculate a 25-delta skew;
- choose between strike, moneyness, log-moneyness and delta;
- build a term structure ATM;
- distinguish observation, interpolation and rejection;
- check key static no-arbitrage constraints;
- maintain uncertainty when quotes are lacking.

## Prerequisites

- Chapter 3 — moneyness;
- Chapter 5 — forward, parity and boundaries;
- Chapter 7 — Inversion of IV;
- Chapters 8 and 10 — delta and volatility history.

---

# Lesson 11.1 — Why is IV not constant across strikes?

**Duration:** about 17 minutes
**Prerequisites:** Chapters 7 and 10
**Formulas:** F‑19 applied contract by contract and F‑05

## Objectives

At the end of this lesson, you can:

- build an IV/strike curve for an expiration;
- define smile and skew;
- connecting the curve to the limit of $\sigma$ constant;
- control the source of each IV;
- refuse a unique causal explanation.

## Short answer

Each option price can produce its own IV under the same model. When these IV differ depending on the strike, the curve forms a smile or asymmetry.

This form shows that the constant volatility model does not reproduce the entire chain with a single $\sigma$. It alone does not reveal why the market has this form.

## 1. Minimum construction

For a given expiration:

1. select valid and synchronized quotes;
2. choose the source price: mark, mid or other declared convention;
3. reverse F‑19 contract by contract;
4. keep strike, type, IV, source and timestamp;
5. draw IV on a clearly identified axis.

A point without a solution from IV is not replaced by zero.

## 2. Smile and asymmetry

- **smile**: IV higher in wings than near ATM;
- **skew**: slope or asymmetry between sides put and call;
- ** surface**: extension to several strikes and expiries.

The terms describe geometry. Possible causes — non-lognormal distributions, demand, constraints, liquidity — cannot be identified by form alone.

## 3. Moneyness F‑05

Log-moneyness forward allows standardization:

$$
k=\ln(K/F)
$$

A value close to zero means a strike close to the forward, not necessarily the spot.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Even expiry, prices reversed under a common methodology:

| Strike | IV obtained | Source |
|---:|---:|---|
| 80 | 72 % | observed, IV calculated |
| 90 | 62 % | observed, IV calculated |
| 100 | 55 % | observed, IV calculated |
| 110 | 57 % | observed, IV calculated |
| 120 | 63 % | observed, IV calculated |

The curve falls and then rises. It invalidates the idea that one constant $\sigma$ exactly reproduces all five prices, but does not prove any particular causal history.

## In OptionMesh

- the Volatility group module first by expiry;
- each point retains contract, strike, type, source price and timing;
- mark IV from venue and IV are distinguished;
- invalid or out-of-bounds points remain absent with a stated reason;
- an interpolated line never receives the "observed" status.

## Common mistakes

### "A smooth curve means clean quotes"

Smoothing can mask holes or errors.

### "Smile is a directly observed distribution"

It comes from reverse prices under a model.

### "All points have the same timestamp"

It must be checked; an asynchronous chain can distort the curve.

## What this lesson does not establish

Smile alone does not identify a single cause, predict the spot, or automatically qualify an option.

## Check your understanding

### Question 1

Why do you have to fix an expiration before you draw a smile?

### Question 2

What does an IV vary according to the strike?

### Question 3

Is an interpolated IV observed?

<details>
<summary>View answers</summary>

1. To avoid mixing the effect of the strike and the effect of time.
2. That only one BSM sigma does not exactly reproduce all the selected prices.
3. No, it is estimated between observations using a method.

</details>

## Key takeaway

- a smile is built to expire fixed;
- each IV comes from a price and a model;
- observed form and causal explanation remain separate.

## Sources

- Hull, volatility smile;
- Gatheral, The Volatility Surface;
- OptionMesh F‑05 and F‑19.

## Add to my notes

Draw the five-point curve and mark ATM, wing put and wing call.

---

# Lesson 11.2 — What is 25-delta skew?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 11.1 and Chapter 8
**Formula:** F‑34

## Objectives

At the end of this lesson, you can:

- select call and put close to absolute 25-delta;
- calculate the 25-delta skew;
- interpret its sign descriptively;
- verify that expiry is common;
- identify a non-comparable fallback.

## Short answer

The skew 25-delta subtracts the IV from call close to delta `+0,25` at IV from put close to delta `−0,25` for the same expiration and under the same convention.

A positive skew means that the selected IV is higher. It does not foresee the direction of the spot.

## Academic formula F‑34 — Skew 25-delta

**Role:** summarize the asymmetry between two comparable wings by delta.

$$
\text{Skew}_{25\Delta}
=IV_{put,25\Delta}-IV_{call,25\Delta}
$$

**Plain-language reading:** implied volatility from put 25-delta minus implied volatility from call 25-delta.

**Legend:**

- $IV_{put,25\Delta}$: IV from put with delta close to `−0,25`;
- $IV_{call,25\Delta}$: IV from call with delta close to `+0,25`;
- result: volatility points if IV are in percentage;
- expiry, model of delta and price source: common to both points.

**Assumptions:** points sufficiently close to 25-delta, valid quotes, comparable timestamps and identical agreements.

## Worked example

Even expiry:

- put delta `−0,247`, IV `68 %`;
- call delta `+0,253`, IV `57 %`.

$$
\text{Skew}_{25\Delta}=68-57=+11\ points
$$

Authorized reading: IV from put selected exceeds by 11 points that of the selected call wing.

## Why use delta?

Delta partially normalizes the position of a contract on its curve. Two identical strikes do not represent the same moneyness when spot, forward or maturity change.

Delta, however, depends on the model and IV. Standardization is therefore not independent of any convention.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Chain | Suspected | Call retained | Skew |
|---|---|---|---:|
| A, expiration 30 j | −0,247 ; 68 % | +0,253 ; 57 % | +11 pts |
| B, expiration 90 j | −0,251 ; 61 % | +0,249 ; 59 % | +2 pts |

The skews can be compared as two separate expiries. However, taking the A put and the B call does not produce a valid 25-delta.

## In OptionMesh

- the convention is `put IV − call IV`;
- expiry and target delta are displayed;
- If deltas are missing, a fallback near-ATM is explicitly labelled and is not presented as 25-delta;
- the actual distance to `0,25` accompanies the selection;
- mark, bid or Ask are not mixed.

## Common mistakes

### "Skew positive announces a decline"

It describes a deviation from IV, not a future movement.

### "Difference d-IV equals premium difference"

Prices and IV have different units and dependencies.

### "Two deltas of different maturity are interchangeable"

The skew requires a common expiration.

## What this lesson does not establish

The skew does not reveal a single physical probability, market intent or direction.

## Check your understanding

### Question 1

What sign of delta is intended for put?

### Question 2

Calculate the skew if put IV is `65 %` and call IV `58 %`.

### Question 3

Why should an ATM fallback be renamed?

<details>
<summary>View answers</summary>

1. About `−0,25`.
2. `+7 points`.
3. Because it does not measure the same pair of wings as the 25-delta skew.

</details>

## Key takeaway

- F‑34 compares two wings of the same expiration;
- the sign depends on the order put minus call;
- the metric is descriptive and depends on delta conventions.

## Sources

- Gatheral, implied volatility;
- reverse risk agreements;
- OptionMesh F‑34.

## Add to my notes

Write the formula, subtraction order and three comparability conditions.

---

# Lesson 11.3 — Strike, moneyness or delta: which axis to choose?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 3.5, Lesson 5.3 and Lesson 11.1
**Formulas:** F‑05, F‑07 and F‑20

## Objectives

At the end of this lesson, you can:

- distinguish four surface axes;
- normalize a strike by the forward;
- choose an axis according to the comparison;
- explain the dependence of delta on the model;
- avoid misleading overlay.

## Short answer

The strike is concrete but not comparable when spot levels differ. $K/F$, log-moneyness and delta normalize the position of the contract, each with its own assumptions.

There is no universally higher axis. The axis must be announced and remain consistent in comparison.

## 1. Four axes

| Axis | Value | Limit |
|---|---|---|
| Strike $K$ | directly contractual | Depends on the price level |
| Ratio $K/F$ | normalised by the forward | requires a reliable forward |
| $k=\ln(K/F)$ | ATM center around zero | less intuitive at the beginning |
| Delta | closer to sensitivity regions | depends on model and IV |

The forward shall include:

$$
F=S_0e^{(r-q)T}
$$

## 2. Same contract, three coordinates

If $F=100$ and $K=110$:

$$
K/F=1.10
\qquad
k=\ln(1.10)=0.09531
$$

Its delta then depends on $T$, $\sigma$, $r$ and $q$. It cannot be deducted from the ratio alone.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Two assets:

| Assets | Forward | Strike | $K/F$ | $\ln(K/F)$ |
|---|---:|---:|---:|---:|
| A | 100 | 110 | 1,10 | 0,0953 |
| B | 2 000 | 2 200 | 1,10 | 0,0953 |

On the strike axis, the points seem very far away. On the moneyness axis, they occupy the same relative position. This does not render their IV or liquidity identical.

## In OptionMesh

- the active axis is displayed in the title and export;
- ATM selection is based on the proximity of log-moneyness to forward;
- the forward and its method are traceable;
- delta displays model and convention;
- no superposition changes silently.

## Common mistakes

### "Same strike means even moneyness"

Only if the forwards are themselves comparable.

### "Delta is an observed coordinate"

It is calculated by a model.

### "Standardize removes all differences"

Expiry, IV, carry and liquidity remain distinct.

## What this lesson does not establish

The choice of axis does not make two markets economically identical and does not provide any forecasts.

## Check your understanding

### Question 1

Which centre axis naturally l-ATM forward near zero?

### Question 2

Why does the raw strike not compare two actives of different levels?

### Question 3

What additional dependency does the delta axis have?

<details>
<summary>View answers</summary>

1. Log-moneyness $\ln(K/F)$.
2. Because it is not standardized by the level of underlying or forward.
3. It depends on a model and its inputs, notably IV.

</details>

## Key takeaway

- The axis is a methodological decision;
- $K/F$ and log-moneyness normalize through forward;
- delta also normalizes, but remains modelled.

## Sources

- Gatheral, surface parameterization;
- Black–Scholes–Merton;
- OptionMesh F‑05, F‑07 and F‑20.

## Add to my notes

Choose a case for each of the four axes and justify it.

---

# Chapter 11 review — Block 1
1. Why is a smile built in fixed expiration?
2. What does an IV vary according to the strike?
3. Write F‑34.
4. What conditions make two points 25-delta comparable?
5. What axis does the ATM forward place near zero?
6. Why is delta not a modelless axis?
7. Is an interpolation an observation?
8. Does a positive skew predict a drop in the spot?

<details>
<summary>View answer key</summary>

1. To isolate the strike dimension from the time dimension.
2. That a unique BSM sigma does not exactly reproduce the entire chain.
3. $IV_{put,25\Delta}-IV_{call,25\Delta}$.
4. Even expiry, source, model, timestamp and close absolute deltas.
5. $\ln(K/F)$.
6. Because delta is calculated from model inputs and a convention.
7. No.
8. No.

</details>

---

## Essential note — Smile, skew and moneyness axes

**Reading time:** 3 minutes
**scope:** Lesson 11.1 to Lesson 11.3

## Essentials

A smile is a curve of IV per strike for a fixed expiration. Each point comes from a source price and an inversion under a model. If IV, a single constant sigma does not exactly reproduce the entire string. However, this form does not provide a single cause.

The 25-delta skew compares the IV of a put close to delta `−0.25` with that of a call close to `+0.25` on the same expiry: $IV_{put}-IV_{call}$. A positive result means only that the selected put IV is higher. Delta depends on the model, so the actual distance from the target must be displayed. An ATM fallback is not a 25-delta skew and must be labelled differently.

Four axes are common. Strike is contractual but depends on the price level. $K/F$ normalizes strike by the forward. Log-moneyness $\ln(K/F)$ places the ATM-forward region close to zero. Delta helps compare sensitivity regions but depends on IV and the model. The appropriate axis depends on the question and must remain explicit.

OptionMesh keeps for each expiry point, contract, source price, IV, model and timing. The points observed, calculated, interpolated or rejected have separate statuses. A visually smooth curve does not replace this source.

## Mini glossary

- **smile** : curve IV on a strike axis or moneyness;
- **skew**: asymmetry between wings;
- **25-delta**: point with delta absolute approaching 0.25;
- **log-moneyness**: $\ln(K/F)$;
- **interpolation**: estimation between observations.

## Five review questions

1. What dimension should remain fixed in a smile?
2. Which subtraction order uses F‑34?
3. Why isn't a fallback ATM worth 25-delta?
4. Which axis better compares very different price levels?
5. Does a surface shape identify a cause?

## Short answers

1. Expiry.
2. Put IV minus call IV.
3. It selects a different region of the curve.
4. $K/F$, log-moneyness or delta as required.
5. No. It remains descriptive.

## Sources

- Hull, smiles;
- Gatheral, The Volatility Surface;
- OptionMesh F‑05, F‑19 and F‑34.

---

# Lesson 11.4 — What is the volatility term structure?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 11
**Formula:** selection ATM based on F‑05

## Objectives

At the end of this lesson, you can:

- select a representative IV by expiry;
- build an ATM curve according to time;
- read slope and curvature descriptively;
- keep the exact DTE;
- detect a non-comparable expiry.

## Short answer

A term structure compares a representative IV for several expiries. A simple method selects, at each expiration, the point closest to ATM forward according to $|\ln(K/F)|$.

It describes the time dimension of the surface. It must not arbitrarily mix strikes or smooth an expiry of poor quality.

## 1. Selection method

For each expiration:

1. calculate or source the forward;
2. calculate $k=\ln(K/F)$ for valid quotes;
3. select the minimum of $|k|$;
4. keep IV, DTE, strike, source and quality;
5. link comparable expiries without inventing absent ones.

Another method — interpolation ATM or delta 50 — may be valid but must not be mixed silently.

## 2. Description reading

- rising slope: IV higher representative with long horizons;
- descending slope: IV higher at short horizons;
- hump or hollow: local shape around an expiration;
- break: can be economic, contractual or data-related.

No form guarantees its own return to an average.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Expiry | DTE exact | $|\ln(K/F)|Minimum $ | ATM IV retained | Quality |
|---|---:|---:|---:|---|
| E1 | 7,2 | 0,004 | 72 % | observed/calculated |
| E2 | 29,8 | 0,002 | 61 % | observed/calculated |
| E3 | 59,9 | 0,006 | 58 % | observed/calculated |
| E4 | 91,1 | 0,003 | 60 % | observed/calculated |

The curve goes down and then goes up slightly. It should not be described as "7/30/60/90 days" without keeping the exact DTE.

## In OptionMesh

- IV reference near 30 days first chooses the nearest available expiry;
- ATM of this expiry minimizes absolute log-moneyness;
- no inter-expiries point is averaged without announced method;
- the quality of each expiration accompanies the curve;
- an expiration without comparable quote remains missing.

## Common mistakes

### "ATM always means strike equal to the spot"

The method used here is ATM forward.

### "One can take the most liquid point at each expiration"

This potentially changes the moneyness and the measured question.

### "A curve must be smooth"

Quality is not measured by aesthetics.

## What this lesson does not establish

The term structure does not predict the future trajectory of IV, nor does it predict convergence between expiries.

## Check your understanding

### Question 1

How much is minimized to select ATM forward?

### Question 2

Why keep the exact DTE?

### Question 3

What to do with an expiration without a comparable point?

<details>
<summary>View answers</summary>

1. $|\ln(K/F)|$.
2. Because real expiries do not always coincide with round horizons.
3. Leave it missing or interpolate only with an explicit method.

</details>

## Key takeaway

- a term structure requires a stable ATM rule;
- DTE, forward and quality are retained;
- the form remains descriptive.

## Sources

- Gatheral, term structure;
- Hull, volatility by maturity;
- OptionMesh F‑05.

## Add to my notes

Write the five selection steps of one point ATM by expiry.

---

# Lesson 11.5 — How do I build a surface without masking bad data?

**Duration:** about 20 minutes
**Prerequisites:** Lesson 11.3 and Lesson 11.4
**Formulas:** F‑05, F‑08 to F‑10 and F‑19 as controls

## Objectives

At the end of this lesson, you can:

- separate observations, transformations and interpolation;
- build a small strike-maturity grid;
- keep missing values;
- cite two static no-arbitrage checks;
- display the uncertainty of a surface.

## Short answer

A surface connects IV on two dimensions: moneyness and maturity. Its construction begins with validated quotes, then applies transformations and possibly a clearly identified interpolation.

A visually smooth surface is not necessarily a reliable surface. Gaps, extrapolations and interpolation distances must remain visible.

## 1. Pipeline of provenance

```text
observed quote
→ timestamp and bounds check
→ inverted IV
→ normalized coordinate
→ accepted or rejected point
→ optional interpolation
→ rendered with status
```

Each arrow adds a transformation. The user must be able to trace back to the source point.

## 2. Basic static checks

For a fixed expiry, the price of call must include:

- comply with F‑09;
- decrease when the strike increases;
- remain convex according to the strike.

For a comparable strike or moneyness, calendar consistency must be examined on the total **variance** and with appropriate assumptions. A naive rule applied only to IV can produce false releases.

The parity F‑08 also helps to detect a call-put inconsistency when contracts and timestamps are comparable.

## 3. Interpolation and uncertainty

An interpolated value shall be:

- the method;
- neighbours used;
- distance to observations;
- possible extrapolation;
- a quality indicator.

OptionMesh prefers absence to uncontrolled extrapolation.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Log-moneyness | 30 days | 60 days | 90 days |
|---:|---:|---:|---:|
| −0,10 | 68% obs. | 63% obs. | 61% obs. |
| 0,00 | 60% obs. | ** missing** | 58% obs. |
| +0,10 | 57% obs. | 56% obs. | 57% obs. |

The central point 60 days can be estimated according to a chosen method, but its rendering must remain "interpolated". If one of its neighbours is rejected, the surface retains the hole instead of making up the uncertainty.

Example of violation: call `12`, `13`, `8` for increasing strikes violates the decline between the first two points, even if the calculated IV appear smooth after aggressive treatment.

## In OptionMesh

- The surface history retains observations and provenance;
- `observed`, `derived`, `interpolated`, `rejected` and `missing` are distinct;
- no `null` is converted to zero;
- static violations are reported without silent correction;
- a filter displays either observed points only or the completed surface.

## Common mistakes

### "Interpolated means probable"

It means produced by a rule between points, not future truth.

### "Every irregularity is an arbitrage opportunity"

Asynchronism, spread, quote errors and conventions can also explain an apparent anomaly.

### "L的IV should increase with maturity"

The relevant constraint relates more subtly to prices or total variance under comparable coordinates.

## What this lesson does not establish

An interpolated surface does not guarantee executable prices, complete absence of arbitrage violations, or correct future dynamics.

## Check your understanding

### Question 1

What difference separates a point derived from an interpolated point?

### Question 2

Name two static controls according to the strike.

### Question 3

Why can keeping a hole be more honest?

<details>
<summary>View answers</summary>

1. The derivative point transforms an observation into the same contract; interpolated estimates between several points.
2. Decreasing call prices and convexity with respect to strike, within valid bounds.
3. Because it makes visible the lack of evidence rather than creating artificial precision.

</details>

## Key takeaway

- a surface is a chain of traceable transformations;
- interpolation never becomes observation;
- Static stresses and quality of quotes precede aesthetics.

## Sources

- Gatheral, The Volatility Surface;
- Carr and Madan, static constraints;
- OptionMesh F‑05, F‑08 F‑10 and F‑19.

## Add to my notes

Reproduce the pipeline and add status at each step.

---

# Chapter 11 review — Block 2
1. What simple rule selects ATM forward?
2. Why should the exact DTE be kept?
3. Should a term structure be smoothed at all costs?
4. What dimensions make up a surface of IV?
5. What difference between observation and interpolation?
6. Name two static controls of call depending on the strike.
7. What to do with an off-limit quote?
8. Does a smooth surface prove the absence of arbitrage violations?

<details>
<summary>View answer key</summary>

1. Minimize $|\ln(K/F)|$ among valid points.
2. Not to confuse nominal horizon with actual maturity.
3. No.
4. Moneyness/strike and maturity.
5. An observation comes from the market; interpolation comes from a stated method applied to observed points.
6. Monotonicity and convexity, within valid bounds.
7. Reject it with a stated reason rather than forcing a value.
8. No.

</details>

---

## Essential note — Term structure, surface and quality

**Reading time:** 3 minutes
**scope:** Lesson 11.4 and Lesson 11.5

## Essentials

A term structure compares an IV representative by expiry. The OptionMesh method selects a point ATM forward by minimizing $|\ln(K/F)|$ from among the valid quotes. Each item keeps expiry, DTE exact, strike, forward, IV, source and quality state. Mixing ATM or different moneyness methods would produce a misleading curve.

A surface adds the moneyness dimension to the maturity dimension. Its source chain ranges from the observed quote to the control, to IV inverted, to the standard coordinate, and possibly to interpolation. The statuses `observed`, `derived`, `interpolated`, `rejected`, and `missing` are not interchangeable.

Static no-arbitrage checks start with prices: valid bounds, decreasing call prices and convexity with respect to strike, and put-call parity for comparable contracts. Calendar consistency must be examined using total variance and comparable coordinates; a simple rule applied directly to IV can be misleading.

Interpolation must reveal method, neighbors and distance. It improves readability, not the amount of observations. If the frame is missing or a neighbour is rejected, keeping a hole is more honest than extrapolating silently.

OptionMesh separates observed points, fitted curves and surfaces. Anomalies are reported and never repaired without a trace. A smooth curve does not prove executable quotes, absence of arbitrage violations, or future dynamics.

## Mini glossary

- **term structure**: representative IV by expiry;
- **ATM forward**: strike closest to the forward according to the chosen rule;
- **surface**: IV represented across moneyness and maturity;
- **static no-arbitrage**: price consistency conditions that do not require a dynamic model;
- **provenance**: origin and transformation of a data.

## Five review questions

1. What rule selects the reference ATM?
2. Why does the exact DTE accompany the expiry?
3. What statuses should never be confused?
4. Where do no-arbitrage checks start: observed prices or smoothed IV?
5. When is absence better than interpolation?

## Short answers

1. The minimum of absolute log moneyness.
2. Real horizons are not always round.
3. Observed, derived, interpolated, rejected and missing.
4. On comparable prices and contracts.
5. When the data or framework is not sufficient.

## Sources

- Gatheral, volatility surfaces;
- static no-arbitrage constraints;
- OptionMesh of provenance.

---

# Guided summary — Chapter 11

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

One view contains four expiries. For each, OptionMesh retains the observed points, calculates IV, converts strike to $\ln(K/F)$, selects ATM and marks interpolated cells. The user can hide interpolation to find the raw material.

This separation lets the reader examine a smile, a skew, a term structure and the complete surface in sequence without confusing observed data with rendered values.

### Question 1

Why does a single IV not always describe a channel?

### Question 2

What does F‑34 measure?

### Question 3

Why should put and call 25-delta share expiry?

### Question 4

What axes normalize the strike?

### Question 5

Why does delta remain modelled?

### Question 6

How is an ATM forward selected?

### Question 7

What difference does term structure and surface separate?

### Question 8

Why should an interpolation be labelled?

### Question 9

What static controls precede smoothing?

### Question 10

What does a single form of surface never mean?

<details>
<summary>View synthesis answers</summary>

1. Reverse prices produce different IV depending on strike and maturity.
2. put IV minus call IV around 25-delta.
3. To compare two wings of the same horizon.
4. $K/F$, $\ln(K/F)$ and delta.
5. It depends on a model and its inputs.
6. Minimizing $|\ln(K/F)|$ according to a stable rule.
7. The first follows the time for a representative point; the second adds the moneyness.
8. To avoid presenting it as an observation.
9. Bounds, monotonicity, convexity and parity for comparable contracts.
10. A single cause, future direction or recommendation.

</details>

---

# Final Validation Grid — Chapter 11

The game is acquired if the learner knows:

- [ ] build an expiration smile;
- [ ] write and calculate F‑34;
- [ ] choose an appropriate axis;
- [ ] calculate $K/F$ and $\ln(K/F)$;
- [ ] select an ATM IV by expiration;
- [ ] distinguish term structure and surface;
- [ ] separate observation, diversion, interpolation and rejection;
- [ ] cite essential static controls;
- [ ] keep holes, source and uncertainty;
- [ ] refuse automatic causal or predictive reading.

## Conclusion

Smile, skew, term and surface organize the differences of IV. Their quality depends less on the beauty of rendering than on the comparability of contracts, the source of points and the honesty with which holes and transformations are shown.
