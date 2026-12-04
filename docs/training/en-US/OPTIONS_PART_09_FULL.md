# OptionMesh Academy — Chapter 10: Realized, implied and historical volatility

**Course:** Understanding options
**Level:** I1 — Intermediate
**Estimated duration:** 1 hour 45 minutes
**Contents:** 6 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

The word "volatility" covers several concepts. Realized volatility summarizes the dispersion of a historical return series. Implied volatility is inferred from a current option price. IV Rank and IV Percentile then place a current IV within its own history.

These measures become comparable only after alignment of the horizon, frequency, timing and method.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- calculate log returns;
- calculate variance and sample standard deviation;
- Annualize a crypto RV according to frequency;
- separate IV and past RV;
- calculate a simplified movement scale;
- calculate volatility drift and descriptive VRP;
- distinguish IV Rank and IV Percentile;
- refuse any conclusion of "cost" or automatic convergence.

## Prerequisites

- average calculations, logarithm and square root;
- Chapter 7 — implied volatility.

---

# Lesson 10.1 — Why use log returns?

**Duration:** about 16 minutes
**Prerequisites:** elementary calculations
**Formula:** F‑29

## Objectives

At the end of this lesson, you can:

- distinguish a price level from a return;
- calculate simple and log returns;
- explain the temporal additivity of log returns;
- verify the order and regularity of the observations;
- detect a missing interval.

## Short answer

A log return transforms two successive prices into a comparable change that is additive over time. It requires strictly positive, chronologically ordered prices observed at consistent intervals.

A price series should not be used directly as a return series.

## Academic formula F‑29 — Log return

**Role:** measure the compound variation between two observations.

$$
r_t=\ln\left(\frac{P_t}{P_{t-1}}\right)
$$

Simple return, for comparison:

$$
R_t=\frac{P_t-P_{t-1}}{P_{t-1}}
$$

**Plain-language reading:** log-return is the natural logarithm of the relationship between final and initial prices.

**Legend:**

- $P_{t-1}$: previous price, strictly positive;
- $P_t$: current, strictly positive price;
- $r_t$: decimal log-return;
- $R_t$: simple decimal return;
- $t$: observation timestamp.

**Assumptions:** comparable prices, same source and definition, ordered timestamps and controlled frequency.

## Worked example

From `100` to `102`:

$$
r_1=\ln(102/100)=0.019803
$$

or approximately `1.9803%`. The simple return is `2%`. For small movements, the two are close but not identical.

Additive:

$$
\ln(P_2/P_0)
=\ln(P_1/P_0)+\ln(P_2/P_1)
$$

This property facilitates temporal aggregation.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Observation | Prices | Log-return since previous one |
|---:|---:|---:|
| 0 | 100 | — |
| 1 | 102 | +0,019803 |
| 2 | 101 | −0,009852 |
| 3 | 104 | +0,029270 |
| 4 | 103 | −0,009662 |
| 5 | 106 | +0,028710 |

Six prices produce five returns. If observation 3 were missing, the interval `101 → 103` would be twice as long as the others and would require explicit treatment.

## In OptionMesh

- the RV uses an identified public OHLCV history;
- frequency, window, number of observations and last timestamp are exposed;
- duplicates and holes are checked;
- the source or closing-price definition does not change silently;
- insufficient history leaves the metric unavailable.

## Common mistakes

### "Six prices give six returns"

The first price has no precedent: it gives five returns.

### "Intervals don't matter"

The variance of hourly and daily observations did not have the same scale.

### "2 % simple equals exactly log-performance"

Equality is only approximate for small variations.

## What this lesson does not establish

A series of past returns do not predict the next return or future volatility.

## Check your understanding

### Question 1

How many returns do we get with ten prices?

### Question 2

Why should timestamps be ordered?

### Question 3

What property makes the log returns addictive?

<details>
<summary>View answers</summary>

1. Nine.
2. So that each report matches the right time interval.
3. Logarithm turns a report product into a sum.

</details>

## Key takeaway

- volatility is calculated from returns, not raw price levels;
- frequency and timestamps are part of the data;
- $n+1$ prices produce $n$ returns.

## Sources

- Hull, returns and historical volatility;
- basic financial statistics;
- OptionMesh F‑29.

## Add to my notes

Calculate the simple return and log return between two prices of your choice.

---

# Lesson 10.2 — How do I move from returns to variance and volatility?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 10.1
**Formula:** F‑30

## Objectives

At the end of this lesson, you can:

- calculate the average return;
- build deviations to average;
- calculate variance with $n-1$;
- obtain the periodic standard deviation;
- recognise insufficient sample.

## Short answer

Variance averages squared deviations around the mean. Standard deviation, the square root of variance, is expressed in the same unit as the returns.

To estimate the variance of a population from a sample, it is commonly divided by $n-1$.

## Academic formula F‑30 — Sample variance and volatility

**Role:** measure the dispersion of observed returns.

$$
\bar r=\frac{1}{n}\sum_{t=1}^{n}r_t
$$

$$
s^2=\frac{1}{n-1}\sum_{t=1}^{n}(r_t-\bar r)^2
\qquad
s=\sqrt{s^2}
$$

**Plain-language reading:** Subtract the mean from each return, square the deviations, divide their sum by $n-1$, then take the square root.

**Legend:**

- $n$: number of valid returns;
- $r_t$: return over interval $t$;
- $\bar r$: sample average;
- $s^2$: variance by period;
- $s$: volatility, or standard deviation, by period.

**Assumptions:** homogeneous frequency, comparable observations, documented sampling method.

## Worked example

For the five returns from the previous lesson:

$$
\bar r=0.011654
$$

| $r_t$ | $r_t-\bar r$ | square of the deviation |
|---:|---:|---:|
| 0,019803 | 0,008149 | 0,0000664 |
| −0,009852 | −0,021506 | 0,0004625 |
| 0,029270 | 0,017617 | 0,0003103 |
| −0,009662 | −0,021316 | 0,0004544 |
| 0,028710 | 0,017056 | 0,0002909 |

Sum: `0,0015845`.

$$
s^2=0.0015845/(5-1)=0.0003961
$$

$$
s=\sqrt{0.0003961}=0.019903
$$

The periodic volatility of this sample is `1,9903 %`.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Compare three states:

| Background | Calculation allowed? | Reason |
|---|---|---|
| 5 valid returns | Yes, with caution | small but computable sample |
| 1 return | No for sample variance | denominator $n-1$ is zero |
| 5 values, 2 of which are synthetic | Not as observed RV | data are not all observed |

Numerical calculation never replaces the origin of history.

## In OptionMesh

- RV remains `null` if the number of valid observations is insufficient;
- no synthetic history replaces a real hole;
- the window and partial coverage are displayed;
- $n-1$ is documented;
- outliers are not deleted without explicit rules.

## Common mistakes

### "No data equals zero volatility"

No. Zero is a measure; absence is a condition of quality.

### "$n$ and $n-1$ are interchangeable"

They correspond to different estimation conventions.

### "A long series is automatically clean"

Doubles, holes and source changes can invalidate.

## What this lesson does not establish

A historical standard deviation does not describe the entire distribution, its tails or future jumps.

## Check your understanding

### Question 1

Why are the gaps raised squarely?

### Question 2

Which unit has $s$?

### Question 3

Why are at least two returns required when using $n-1$?

<details>
<summary>View answers</summary>

1. To make all the differences positive and weight their amplitude.
2. The same decimal unit per period as the returns.
3. With one return, the denominator $n-1$ is zero.

</details>

## Key takeaway

- variance and standard deviation measure observed dispersion;
- $s$ is expressed in the return unit;
- the quality and size of the sample remain visible.

## Sources

- sample statistics;
- Hull, volatility estimate;
- OptionMesh F‑30.

## Add to my notes

Reproduce the calculation of $s^2$ and explain the presence of $n-1$.

---

# Lesson 10.3 — How do I annualize volatility in a 24/7 crypto market?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 10.2
**Formula:** F‑31

## Objectives

At the end of this lesson, you can:

- identify the frequency of a sample;
- select the number of annual periods $N$;
- apply the rule as the root of time;
- identify 365 days and 252 meetings;
- explain the assumptions of annualization.

## Short answer

Periodic volatility is annualized through $\sqrt N$, where $N$ is the number of periods of this frequency in a year.

For a 24/7 crypto market, OptionMesh uses `365` days, `8 760` hours or `105 120` five-minute intervals.

## Academic formula F‑31 — Annualization of realized volatility

**Role:** convert periodic volatility to an annual scale.

$$
\sigma_{ann}=s\sqrt N
$$

**Plain-language reading:** annual volatility is the volatility of a period multiplied by the root of the number of annual periods.

**Legend:**

- $s$: standard deviation of returns at the observed frequency;
- $N$: periods per year;
- $\sigma_{ann}$: annualized volatility in decimals;
- crypto daily: $N=365$;
- timetable: $N=365\times24=8\,760$;
- five minutes: $N=365\times24\times12=105\,120$.

**Assumptions:** sufficiently comparable increments, regular frequency and relevant time root rule. Autocorrelation and regimes may limit it.

## Worked example

If $s_{day}=1.9903\%$:

$$
\sigma_{ann}=0.019903\sqrt{365}=0.38025
$$

`38,02 %` annualized.

To arbitrarily use $\sqrt{252}$ would give about `31,59 %`, a different convention that is not adapted to the continuous calendar here.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Three periodic volatility values consistent with `38.02%` annualised:

| Frequency | $s$ periodic | $N$ | Annualized |
|---|---:|---:|---:|
| day | 1,9903 % | 365 | 38,02 % |
| time | 0,4063 % | 8 760 | 38,02 % |
| 5 minutes | 0,1173 % | 105 120 | 38,02 % |

Using `1,9903 %` as an hourly volatility would result in an inconsistent result: frequency is part of the measurement.

## In OptionMesh

- crypto RV is annualized on `365` days;
- frequency is explicit or inferred with timing control;
- the actual number of observations and coverage are displayed;
- an irregular frequency triggers a quality state;
- the comparisons use the same annualization convention.

## Common mistakes

### "All markets use 252"

This convention often targets traditional sessions, not necessarily the 24/7 crypto.

### "We multiply by $N$"

Volatility takes place at the root of time in the simplified framework.

### "Annualized means annual forecast"

It's a scale, not a sure projection.

## What this lesson does not establish

Annualization does not guarantee that volatility will remain stable or that returns will be independent.

## Check your understanding

### Question 1

What $N$ is used for crypto hourly returns?

### Question 2

How do you annualise a daily volatility of `2%`?

### Question 3

Why should timestamps be checked before selecting $N$?

<details>
<summary>View answers</summary>

1. `8 760`.
2. $0.02\sqrt{365}\approx38.21\%$.
3. To verify that the reported frequency corresponds to the actual intervals.

</details>

## Key takeaway

- Annualisation = periodic volatility × root of annual periods;
- the reference crypto calendar is 365 days;
- the rule is a convention under stated assumptions, not a forecast.

## Sources

- Hull, rule in the root of time;
- crypto conventions 24/7;
- OptionMesh F‑31.

## Add to my notes

Write $N$ for day, hour and five minutes frequencies.

---

# Chapter 10 review — Block 1
1. How many returns produce six prices?
2. Write F‑29.
3. Why is irregular frequency a problem?
4. Write the sample variance F‑30.
5. What does `null` mean?
6. What factor an annualizes daily crypto volatility?
7. Which $N$ corresponds to hourly observations?
8. Does Annualizing transform a past measure into a forecast?

<details>
<summary>View answer key</summary>

1. Five.
2. $r_t=\ln(P_t/P_{t-1})$.
3. The returns no longer cover comparable durations.
4. $s^2=\sum(r_t-\bar r)^2/(n-1)$.
5. The measure is unavailable; it is not equal to zero.
6. $\sqrt{365}$.
7. `8 760`.
8. No, it's just a scale-up.

</details>

---

## Essential note — Returns, variance and annualization

**Reading time:** 3 minutes
**scope:** Lesson 10.1 to Lesson 10.3

## Essentials

Volatility begins with a series of strictly positive, orderly and regularly spaced prices. With $n+1$ price, we calculate $n$ log-returns: $r_t=\ln(P_t/P_{t-1})$. Log returns are additive over time, but their frequency must remain known.

The mean $\bar r$ is used to calculate deviations. The sample variance is $s^2=\sum(r_t-\bar r)^2/(n-1)$; its square root $s$ is volatility per period. Dividing by $n-1$ applies the usual sample-variance correction. A history that is insufficient, contains gaps or is synthetic must not be presented as fully observed.

To annualize, use $\sigma_{ann}=s\sqrt N$. OptionMesh uses a 24/7 crypto calendar: `365` daily observations, `8,760` hours or `105,120` five-minute intervals per year. The factor must correspond to the actual frequency observed in timestamps. Square-root-of-time scaling assumes a sufficiently stable structure; it does not predict future volatility.

Metadata is as important as the number: OHLCV source, return definition, window, frequency, observation count, coverage and latest timestamp. An unavailable RV remains `null`. Zero would mean a series with no dispersion, which is different information.

## Mini glossary

- **log-performance**: logarithm of a price ratio;
- **variance**: adjusted average of squared deviations;
- ** standard deviation**: root of variance;
- **frequency**: duration between two observations;
- **annualisation**: change of scale via $\sqrt N$.

The observed frequency and annual base must always be archived with the calculated value.

## Five review questions

1. Why is RV not calculated on gross prices?
2. How many returns are obtained from 31 closing prices?
3. Why is $n-1$ used?
4. What is the annual calendar OptionMesh?
5. What does an missing RV data mean?

## Short answers

1. Levels are not comparable variations.
2. Thirty.
3. For the selected sample estimate.
4. 365 days, adapted to frequency.
5. Impossible calculation or insufficient history, never zero automatic.

## Sources

- sample statistics;
- Hull, historical volatility;
- OptionMesh F‑29 F‑31.

---

# Lesson 10.4 — How to compare IV and RV without confusing them?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 7 and Chapter 10
**Formula:** F‑32 with reminders F‑19 and F‑31

## Objectives

At the end of this lesson, you can:

- distinguish between the nature of IV and RV;
- align horizon, annualization and sampling;
- calculate a simplified movement scale;
- identify an invalid comparison;
- avoid the shortcut "IV top = expensive option".

## Short answer

IV is the parameter that matches a model to a current price. The RV summarizes the dispersion of a past window. They can be compared descriptively if their horizons, calendars and units are aligned.

A difference does not prove price errors or future convergence.

## Academic formula F‑32 — Simplified movement scale

**Role:** translate annualized volatility into order of magnitude over a horizon.

$$
\text{Scale}(T)\approx S_0\sigma\sqrt T
$$

**Plain-language reading:** The absolute scale is the spot multiplied by annualized volatility and the root of the fraction of year.

**Legend:**

- $S_0$: current spot;
- $\sigma$: annualized volatility in decimals;
- $T$: horizon in years;
- Result: order of magnitude in spot currency.

**Assumptions:** Simplified diffusion scale, constant volatility and lack of interpretation in bound or target.

## Worked example

With $S_0=100$, $\sigma=60\%$ and $T=30/365$:

$$
100\times0.60\times\sqrt{30/365}\approx17.20
$$

This number is a statistical scale of approximately `17,20`, not a guaranteed range, target or expected movement signed.

## Align before comparing

| Monitoring | IV30 | RV30 |
|---|---|---|
| Horizon | maturity or interpolation 30 days | window past 30 days |
| Annualization | 365 days | 365 days |
| Unit | % annualised | % annualised |
| Nature | implicit at current price | past realized |
| Timestamp | current and contracted | end of window bent |

Compare IV30 to RV7 or an existing IV mark to an annualised daily RV mixes the scales.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Comparison | Descriptively valid? | Reason |
|---|---|---|
| IV30 60% vs RV30 45%, both based 365 | Yes | horizon and aligned units |
| IV30 60 % vs RV7 42 % | Not without precision | different windows |
| IV annualised 60% vs. daily standard deviation 2% | No | different scales |
| IV mark vs Past RV | Yes with label | different natures but explicit comparison |

The first row still does not establish that the option is automatically expensive.

## In OptionMesh

- `Volatility`, `VI30` and `RV30` show method and freshness;
- IV is distinguished from an exact expiry;
- the RV window and its coverage are visible;
- Unaligned values are not merged silently;
- F‑32 scale is expressed as an order of magnitude.

## Common mistakes

### "IV looks at the future, so it anticipates exactly"

It is implicit in a current price under a model, not a certain forecast.

### "RV30 is waiting for the next 30 days"

It describes the 30 days that have passed.

### "IV > Past RV means overvaluation"

This conclusion ignores risk, convexity, uncertainty premium, liquidity and future evolution.

## What this lesson does not establish

The comparison does not make it possible to recommend a position, predict future RV or ensure convergence IV-RV.

## Check your understanding

### Question 1

What is the nature of the IV?

### Question 2

What three axes should be aligned before IV/RV?

### Question 3

Does F‑32 give a limit?

<details>
<summary>View answers</summary>

1. An inverted model parameter from a current price.
2. Horizon, annualization and frequency/method.
3. No, only a simplified scale.

</details>

## Key takeaway

- IV and RV have different temporal natures;
- a comparison requires aligned conventions;
- A descriptive difference is not a value judgment.

## Sources

- Hull, implied volatility and historical;
- Catalogue OptionMesh F‑19, F‑31 and F‑32;
- methodology Volatility OptionMesh.

## Add to my notes

Create a "valid" line and a "invalid" line of comparison IV/RV.

---

# Lesson 10.5 — What is the displayed variance risk premium?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 10.4
**Formula:** F‑33

## Objectives

At the end of this lesson, you can:

- Distinguishing a volatility percentage point from a change in variance;
- Convert percentages to decimals;
- calculate a descriptive VRP;
- interpret its unit;
- dismiss any automatic recommendation.

## Short answer

The volatility drift subtracts `RV` from `IV`. The descriptive VRP compares their squares after conversion to decimals.

A positive VRP means only that the implicit variance retained exceeds the actual variance chosen from the comparison. It does not predict their convergence.

## Academic formula F‑33 — Variance risk premium descriptive

**Role:** compare an implicit variance and an aligned realized variance.

$$
VRP=\left(\frac{IV}{100}\right)^2
-\left(\frac{RV}{100}\right)^2
$$

Separate action:

$$
\text{drift\_vol\_points}=IV-RV
$$

**Plain-language reading:** convert IV and RV expressed as a percentage to decimals, each squared, then subtract.

**Legend:**

- $IV$: implied volatility as an annualised percentage;
- $RV$: annualized percentage volatility;
- $VRP$: annualized variance difference, in decimal units per square;
- drift: difference in volatility points.

**Assumptions:** horizons and conventions aligned, valid measures and purely descriptive comparison.

## Worked example

Case A: $IV=60\%$, $RV=45\%$.

$$
\text{drift}=60-45=15\ points
$$

$$
VRP=0.60^2-0.45^2
=0.36-0.2025=0.1575
$$

Case B: $IV=50\%$, $RV=55\%$.

$$
\text{drift}=-5\ points,
\qquad
VRP=0.25-0.3025=-0.0525
$$

The two metrics share the sign here, but not unit or amplitude.

## Intuition and limits

The options models work naturally in variance. Squared makes the comparison non-linear: a ten-point difference does not have the same effect between `20/30 %` as between `80/90 %`.

The measurement remains sensitive to the choice of IV, RV window, interpolation and timestamp.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| IV | RV | Drift | VRP |
|---:|---:|---:|---:|
| 60 % | 45 % | +15 pts | +0,1575 |
| 50 % | 55 % | -5 pts | −0,0525 |

Allowed conclusion: "on the measurements and windows indicated, the deviation is positive or negative". Prohibited conclusion: "we must act because the gap will close".

## In OptionMesh

- `drift_vol_points` and `variance_risk_premium` are two separate fields;
- IV, RV, horizon, source and freshness are displayed;
- a field remains `null` if any of its components are missing;
- no colour is presented as an opportunity;
- The tooltips recall descriptive nature.

## Common mistakes

### "602 - 452 is the VRP"

The percentages must be converted to decimals before they are squared.

### "VRP is in volatility points"

No. The volatility spread is in points; VRP is a difference in variances.

### "Positive means profitable convergence"

No convergence, no horizon, no result is guaranteed.

## What this lesson does not establish

The descriptive VRP is neither a strategy, a recommendation nor a forecast of P&L.

## Check your understanding

### Question 1

Why is IV and RV per 100 divided?

### Question 2

Which unit has the drift?

### Question 3

What exactly does a positive VRP mean?

<details>
<summary>View answers</summary>

1. To convert percentages to decimals before square.
2. Volatility points.
3. The implicit variance retained exceeds the actual variance retained on the displayed conventions.

</details>

## Key takeaway

- Drift and VRP respond on two different scales;
- the VRP compares squares of decimal volatility;
- its sign remains descriptive.

## Sources

- literature on premium risk variance;
- Hull, variance and volatility;
- OptionMesh F‑33.

## Add to my notes

Calculate drift and VRP for IV `70 %` and RV `50 %`, with their units.

---

# Lesson 10.6 — IV Rank and IV Percentile: why do they give different answers?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 10.4
**Formulas:** F‑35 and F‑36

## Objectives

At the end of this lesson, you can:

- calculate IV Rank;
- calculate IV Percentile;
- distinguish amplitude and empirical frequency;
- document sufficient window and history;
- treat the case $IV_{max}=IV_{min}$.

## Short answer

IV Rank located at IV between the minimum and maximum of the window. IV Percentile measures the proportion of historical observations below the current IV.

An extreme point can strongly modify Rank without changing as much Percentile. The two numbers therefore answer different questions.

## Academic formula F‑35 — IV Rank

**Role:** normalize the current position in the historical extent.

$$
IV\ Rank=100\times
\frac{IV_{current}-IV_{min}}
{IV_{max}-IV_{min}}
$$

**Plain-language reading:** minimum distance divided by the min-max range, expressed over 100.

**Legend and assumptions:** all IV use the same methodology and window. If $IV_{max}=IV_{min}$, the denominator is zero and Rank is unavailable.

## Academic formula F‑36 — IV Percentile

**Role:** measure an empirical frequency below the current level.

$$
IV\ Percentile=100\times
\frac{\#\{IV_{historical}<IV_{current}\}}
{\#\{IV_{historical}\}}
$$

**Plain-language reading:** count the observations strictly below the current level and divide by the total number.

**Legend and assumptions:** `#` indicates a count; the rule for equities, missing values and frequency must be documented.

## Worked example

History: `40, 45, 46, 48, 50, 52, 55, 60, 70, 90`. IV

$$
IV\ Rank=100\times\frac{60-40}{90-40}=40
$$

Seven in ten values are strictly below `60`:

$$
IV\ Percentile=100\times\frac7{10}=70
$$

Rank is worth `40`, Percentile `70`. Extreme `90` expands and reduces Rank; the majority of history remains under `60`.

## Intuition and limits

Rank uses only current, minimum and maximum. Percentile uses all frequencies, but ignores the distance between levels. Neither said what would happen next.

Changing the window, for example 90 days versus 365 days, can profoundly change the results.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Changes in history | Probable effect on Rank | Probable effect on Percentile |
|---|---|---|
| Add extreme maximum | important | low if only one observation |
| Add a lot of low values | variable | increase |
| Change window | potentially important | potentially important |
| Insufficient history | not available | not available |

The demonstration illustrates the structure of the metrics, not a mean-reversion signal.

## In OptionMesh

- window, frequency, minimum, maximum and number of observations are visible;
- Rank and Percentile are calculated only with sufficient history;
- the equality rule of F‑36 is documented;
- a change in methodology creates a serial break;
- a high level is not presented as an order or recommendation.

## Common mistakes

### "Rank 80 means 80% of the days below"

That's the definition of percentile, not Rank.

### "Percentile measures maximum distance"

It counts observations; it does not measure their distance from one another.

### "High value implies next drop"

History does not produce this involvement.

## What this lesson does not establish

Rank and Percentile do not make it possible to predict the meaning of IV, nor to describe an option alone as expensive or cheap.

## Check your understanding

### Question 1

What three values are enough to calculate Rank?

### Question 2

What does Percentile count?

### Question 3

What to do so minimum and maximum are identical?

<details>
<summary>View answers</summary>

1. IV current, minimum and maximum window.
2. Historical observations satisfying the rule of inferiority retained.
3. Declare Rank unavailable, because the denominator is null.

</details>

## Key takeaway

- Rank measures a position in an extent;
- Percentile measures an empirical frequency;
- window and quality of story are part of the result.

## Sources

- empirical descriptive statistics;
- methodology OptionMesh Volatility;
- OptionMesh F‑35 and F‑36.

## Add to my notes

Draw a series where Rank is low and Percentile high, then explain why.

---

# Chapter 10 review — Block 2
1. What is the temporal difference between IV and RV?
2. Does F‑32 represent a price target?
3. What elements should be aligned before comparing IV and RV?
4. Calculate the drift for IV `55 %` and RV `40 %`.
5. Write F‑33 with conversion to decimals.
6. What does IV Rank measure?
7. What does IV Percentile measure?
8. Does a high historical level predict a decline?

<details>
<summary>View answer key</summary>

1. IV is implicit in a current price; RV describes a past window.
2. No, a simplified scale only.
3. Horizon, annualization, frequency, method and freshness.
4. `+15 points`.
5. $(IV/100)^2-(RV/100)^2$.
6. Position in the min-max range.
7. The empirical proportion of historical observations below the current level.
8. No.

</details>

---

## Essential note — IV, RV, VRP, Rank and Percentile

**Reading time:** 3 minutes
**scope:** Lesson 10.4 to Lesson 10.6

## Essentials

IV is a model parameter inferred from a current option price. RV is the annualized standard deviation of historical returns. Comparing them requires the same reference horizon, calendar, annualized units and explicit methods. IV30 versus RV30 can form a descriptive comparison; IV30 against RV7 or a differently annualized daily RV mixes scales.

The $S_0\sigma\sqrt T$ scale reflects annualized volatility in absolute order of magnitude under simplified assumptions. It is neither a terminal nor a target nor a signed forecast.

The volatility drift is $IV-RV$ in points. The descriptive VRP is $(IV/100)^2-(RV/100)^2$, a difference in decimal variances. A positive VRP means only that the implicit variance retained exceeds the actual variance retained. It does not guarantee convergence or economic results.

IV Rank measures the current position in the minimum-to-maximum range: $(current-min)/(max-min)$. IV Percentile counts the proportion of historical observations below the current level. An isolated extreme strongly affects Rank, whereas the frequency distribution influences Percentile. The window, number of observations, equality rule and methodology must accompany both measures.

OptionMesh separates `drift_vol_points` and `variance_risk_premium`, keeps `null` if a component is missing and never uses these metrics as a recommendation.

## Mini glossary

- **IV**: implied volatility inferred from a quote under a model;
- **RV**: dispersion on a past window;
- ** Descriptive VRP**: difference in variances IV-RV;
- **Rank**: position in the range;
- **Percentile**: Empirical frequency below current level.

## Five review questions

1. Why are IV30 and RV7 not directly aligned?
2. Which unit has the drift?
3. Why put IV and RV squared in F‑33?
4. Which metric depends directly on the extreme maximum?
5. What does a 90 percentile prove?

## Short answers

1. Their horizons differ.
2. Volatility points.
3. To compare variances rather than standard deviations.
4. IV Rank.
5. Only 90% of the observations satisfy the rule of inferiority.

## Sources

- Hull, IV and historical volatility;
- descriptive statistics;
- OptionMesh F‑32, F‑33, F‑35 and F‑36.

---

# Guided summary — Chapter 10

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

A screen displays `IV30 60 %`, `RV30 45 %`, `drift +15 pts`, `VRP +0,1575`, `IV Rank 40`, `IV Percentile 70`.

Correct reading: horizons and conventions are aligned; the current implicit variance retained exceeds the past realized variance; IV is 40% of the min-max range but above 70% of the observations according to the rule chosen. None of these sentences foresees the next movement.

### Question 1

Why are returns calculated before RV?

### Question 2

What difference separates variance and standard deviation?

### Question 3

Why do we annualize by root of time?

### Question 4

What calendar does OptionMesh retain?

### Question 5

What difference in nature separates IV and RV?

### Question 6

What does F‑32 represent?

### Question 7

What difference is there between drift and VRP?

### Question 8

Why can Rank and Percentile diverge?

### Question 9

What should OptionMesh do if history is insufficient?

### Question 10

What conclusion is prohibited for all these metrics?

<details>
<summary>View synthesis answers</summary>

1. To transform levels into comparable variations.
2. Variance is expressed in squared units; standard deviation is its square root.
3. Under the chosen simplified distribution convention.
4. 365 days, adapted to the actual frequency.
5. IV comes from a current price under a model; RV describes historical returns.
6. A simplified statistical scale, not a boundary.
7. Drift is flying points; VRP is a difference in variances.
8. Rank depends on extent; Percentile depends on empirical frequencies.
9. Show `null` and a quality status without inventing a value.
10. A prediction, a guarantee of convergence or a recommendation.

</details>

---

# Final validation grid — Chapter 10

The game is acquired if the learner knows:

- [ ] write and calculate F‑29 at F‑33, F‑35 and F‑36;
- [ ] move from prices to returns;
- [ ] calculate variance and sample standard deviation;
- [ ] choose $N$ according to crypto frequency;
- [ ] align IV and RV before comparison;
- [ ] distinguish drift from VRP;
- [ ] distinguish Rank from Percentile;
- [ ] treat insufficient history as `null`;
- [ ] identify source, window and freshness;
- [ ] refuse any guaranteed strategy or convergence reading.

## Conclusion

Volatility is not a single number. Past measurement, implicit parameter and historical position answer different questions. A professional reading starts with the method, the window and the unit before looking at the level.
