# OptionMesh Academy — Chapter 12: Model-free variance, VIX and VI30

**Course:** Understanding options
**Level:** I2 — Advanced intermediate
**Estimated duration:** 1 hour 15 minutes
**Contents:** 4 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

VI30 summarizes an implicit variance of 30 days from a strip options. It is not a question of taking a single IV ATM, but of selecting multiple strikes, calculating variance by expiry and then interpolating variance-time.

The method is called model-free in a precise sense: it avoids assuming a constant BSM volatility across strikes. It is not free of assumptions, data requirements or conventions.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- select the OTM options in a strip;
- extract the forward and determine $K_0$;
- calculate the spacing $\Delta K_i$ and contributions;
- obtain a variance by maturity;
- interpolate variance-time to 30 days;
- convert variance to index;
- distinguish VI30, VIB30 and Cboe VIX;
- explain why missing maturity produces `null`.

## Prerequisites

- Chapter 5 — forwards, discounting and parity;
- Chapter 7 — implied volatility;
- Chapter 11 — Smile, term and surface quality.

---

# Lesson 12.1 — Why use a strip of OTM options?

**Duration:** about 18 minutes
**Prerequisites:** Chapters 5, 7 and 11
**Formula:** preparation of F‑38

## Objectives

At the end of this lesson, you can:

- define the selected OTM strip;
- distinguish puts under $K_0$, calls above and midpoint at $K_0$;
- reject an invalid quote;
- apply the two zero bid rule;
- explain why number of strikes and quality differ.

## Short answer

The methodology uses several OTM options across different strike regions: puts below $K_0$, calls above $K_0$, and the average of the call and put at $K_0$.

Missing, negative, cross-quote or no valid depth are rejected. Adding bad points degrades the measurement instead of improving it.

## 1. Selection from $K_0$

| Strike region | Selected quote $Q(K)$ |
|---|---|
| $K<K_0$ | put OTM |
| $K=K_0$ | average prices call and put |
| $K>K_0$ | call OTM |

The price is ideally a valid midpoint between Bid and Ask. The exact convention must be documented.

## 2. quote checks

A quote is excluded if, in particular:

- Bid or ask essential missing;
- negative value;
- Bid higher than Ask;
- price not finished;
- contract expired;
- incompatible currency or multiplier ;
- timestamp too old according to the rule of freshness.

On one wing, two consecutive zero bids stop selection beyond that point. This rule limits the influence of very distant quotes with no usable bid value.

## 3. Model-free does not mean data-free

Variance replication is based on a theoretical continuum of strikes. In practice, the strip is discrete, truncated and affected by microstructure. The result therefore depends on the quality, number and spacing of available strikes.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Suppose $K_0=100$:

| Strike | Put bid/ask | Call bid/ask | Decision |
|---:|---|---|---|
| 75 | 0/0,2 | — | first zero bid put |
| 80 | 0/0,2 | — | second zero bid: low wing stop |
| 85 | 0,2/0,4 | — | not retained because situated beyond the stop |
| 90 | 0,8/1,2 | — | put retained |
| 95 | 1,8/2,2 | — | put retained |
| 100 | 2,8/3,2 | 4,8/5,2 | average call-put at midpoint |
| 105 | — | 1,8/2,2 | call retained |
| 110 | — | 0,8/1,2 | call retained |
| 115 | — | 0/0,2 | first zero bid call |
| 120 | — | 0/0,2 | second zero bid: stop |
| 125 | — | 0,1/0,3 | not retained beyond the judgment |
| 130 | — | 0,4/0,3 | rejected: cross-market |

## In OptionMesh

- VI30 shall set out the shares retained and rejected with cause;
- two consecutive zero bids stop each wing;
- missing, negative and cross-referenced data are excluded;
- the currency and multiplier are standardized before summation;
- insufficient stripping does not produce artificial variance.

## Common mistakes

### "More Strikes Always Means Better"

Only valid and comparable strikes add information.

### "Zero bid means price zero certain"

Above all, it can report no rated exploitable request.

### "Model-free means no model or assumption"

The method retains selection, interpolation and quality choices.

## What this lesson does not establish

The strip does not represent a cost-free executable portfolio and does not anticipate future realized volatility.

## Check your understanding

### Question 1

What option is used under $K_0$?

### Question 2

What are we doing at $K_0$?

### Question 3

Why stop after two zero bids?

<details>
<summary>View answers</summary>

1. put OTM.
2. Average call and put prices use the midpoint convention.
3. To truncate a wing whose following shares are no longer considered exploitable.

</details>

## Key takeaway

- the strip assembly puts OTM, $K_0$ and calls OTM;
- each quote passes a quality control;
- a rejected data remains visible in the diagnosis.

## Sources

- Cboe, VIX White Paper;
- crypto volatility indices methodologies;
- conventions OptionMesh VI30.

## Add to my notes

Draw the strip around $K_0$ and note the stopping rules for each wing.

---

# Lesson 12.2 — How to extract the forward and choose $K_0$?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 5.4 and Lesson 12.1
**Formulas:** F‑37 and reminder F‑08

## Objectives

At the end of this lesson, you can:

- extract a forward from parity;
- select the strike where $|C-P|$ is minimal;
- choose the largest strike less than or equal to $F$;
- distinguish spot, forward and $K_0$;
- Diagnose an inconsistent maturity.

## Short answer

The method searches for the strike where call and put are closest, then extracts the forward with parity. $K_0$ is then the largest available strike less than or equal to this forward.

Replace $F$ with the spot changes the methodology and can move the separation between puts and calls OTM.

## Academic formula F‑37 — Forward extracted from call-put parity

**Role:** obtain the implicit forward at maturity from comparable call-put prices.

$$
F=K+e^{rT}\left[C(K)-P(K)\right]
$$

**Plain-language reading:** add the capitalised call-put difference to the strike until the expiration.

**Legend:**

- $F$: implicit forward for expiry;
- $K$: strike retained;
- $C(K),P(K)$: call and put of the same strike and maturity;
- $r$: annualized continuous rate;
- $T$: maturity in years.

**Assumptions:** comparable style and settlement, synchronized quotes, applicable parity, aligned units and multipliers.

## Choice of $K_0$

After calculating $F$:

$$
K_0=\max\{K_i:K_i\le F\}
$$

$K_0$ is a strike on the grid, not the forward itself unless the two happen to coincide.

## Worked example

Take $r=0$ and three strikes:

| $K$ | Call | Put | $|C-P|$ | Forward extracted |
|---:|---:|---:|---:|---:|
| 95 | 9 | 2 | 7 | 102 |
| 100 | 5 | 3 | 2 | 102 |
| 105 | 2 | 5 | 3 | 102 |

The minimum of $|C-P|$ is `100`. The formula gives $F=100+(5-3)=102$.

In an `95, 100, 105` grid, the largest strike less than or equal to `102` is:

$$
K_0=100
$$

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Two diagnoses:

| State | Result |
|---|---|
| The three forwards extracted are worth approximately 102 | consistent parity in rounding |
| Forwards extracted are 98, 102 and 115 | asynchronous quotes, unit error or inconsistency to be examined |

The procedure must not silently choose the most practical result when the diagnoses differ greatly.

## In OptionMesh

- forward, minimum difference strike and $K_0$ are exposed;
- the dispersal of candidate forwards is part of the diagnosis;
- the rate used is displayed, including the default `r=0`;
- spot and forward keep separate labels;
- an inconsistent maturity may be rejected before F‑38.

## Common mistakes

### "$K_0=F$ by definition"

$K_0$ must belong to the grid and is located just below or on $F$.

### "The spot can always replace the forward"

This ignores carry, rates and parity methodology.

### "Only one call-put pair is enough without control"

Comparing multiple strikes helps detect inconsistencies.

## What this lesson does not establish

An extract forward is not necessarily a directly executable price and does not predict the future spot.

## Check your understanding

### Question 1

Which strike is first used to extract $F$?

### Question 2

If $F=107$ and the grid is `100, 105, 110`, what is $K_0$?

### Question 3

Why compare multiple forwards candidates?

<details>
<summary>View answers</summary>

1. The one where $|C-P|$ is minimal according to the method.
2. `105`.
3. To diagnose synchronization, units and consistency of parity.

</details>

## Key takeaway

- F‑37 extracts the forward by parity;
- $K_0$ is the grid strike immediately under or on $F$;
- forward, spot and $K_0$ are three distinct objects.

## Sources

- Cboe, VIX White Paper;
- call-put parity;
- OptionMesh F‑08 and F‑37.

## Add to my notes

Reproduce the three-strike array and the selection rule from $K_0$.

---

# Chapter 12 review — Block 1
1. Which contracts make up the strip around $K_0$?
2. What does the zero bid rule mean?
3. Provide three reasons for rejection of a quote.
4. Write F‑37.
5. Why are we looking for the minimum of $|C-P|$?
6. How do we select $K_0$ after obtaining $F$?
7. Are Spot and Forward interchangeable?
8. What if the candidates' forwards diverge sharply?

<details>
<summary>View answer key</summary>

1. Puts under $K_0$, average call-put at $K_0$, call above.
2. Stop one wing after two consecutive null bids.
3. Missing, negative, crossed, expired or stale.
4. $F=K+e^{rT}[C(K)-P(K)]$.
5. To select the pair close to the forward according to the methodology.
6. The largest available strike less than or equal to $F$.
7. No.
8. Report or reject maturity after diagnosis.

</details>

---

## Essential note — OTM strip, forward and $K_0$

**Reading time:** 3 minutes
**scope:** Lesson 12.1 and Lesson 12.2

## Essentials

Model-free variance uses a discrete strip of OTM options. Below $K_0$, it retains puts; above $K_0$, calls; at $K_0$, it uses the average of the call and put according to the midpoint convention. Missing, negative, crossed, expired or stale quotes are rejected. Two consecutive zero bids stop selection in a wing.

The forward is extracted from parity: $F=K+e^{rT}[C(K)-P(K)]$. The call-put pair at the strike where $|C-P|$ is minimal is used for the main method. Comparing forwards candidates to multiple strikes provides an additional diagnosis. Large dispersal can reveal asynchronism, incompatible units, or bad quotes.

$K_0$ is the largest grid strike of less than or equal to $F$. It is neither the spot nor necessarily equal to the forward. This distinction determines which side of the strip uses puts and which side uses calls.

"Model-free" means that the variance formula does not assume a single constant BSM smile. This does not mean no choice: source, midpoint, rate, maturity, quoting rules, wing trimming and normalization remain.

OptionMesh sets out the retained and rejected shares, forward, selected pair, $K_0$, rate and maturity diagnosis. An insufficient strip does not produce zero: it remains unavailable.

## Mini glossary

- **strip** : set of strikes of the same expiration;
- **OTM**: outside the currency according to forward separation;
- **zero bid** : bid rated at zero;
- **forward extracted**: value derived from parity;
- **$K_0$**: grid strike immediately below or on the forward.

## Five review questions

1. What type of option is used under $K_0$?
2. Why is a cross-market rejected?
3. What pair is used to extract the main forward?
4. How do we define $K_0$?
5. Does Model-free mean no assumption?

## Short answers

1. Puts OTM.
2. A bid above the ask forms a crossed, inconsistent quote.
3. The one that minimizes $|C-P|$.
4. Larger available strike less than or equal to forward.
5. No.

## Sources

- Cboe, VIX White Paper;
- call-put parity;
- OptionMesh F‑37 and preparation F‑38.

---

# Lesson 12.3 — How does each strike contribute to variance?

**Duration:** about 20 minutes
**Prerequisites:** Chapter 12
**Formula:** F‑38

## Objectives

At the end of this lesson, you can:

- calculate $\Delta K_i$;
- define $Q(K_i)$;
- calculate a weighted contribution;
- apply forward/$K_0$ correction;
- Diagnosis a non-positive variance.

## Short answer

Each quote contributes according to its price, its spacing in the grid and a weight inversely proportional to the square of the strike. The sum is annualised by $2/T$ and then corrected for the difference between forward and $K_0$.

Prices must be in a common unit before summation.

## Academic formula F‑38 — Variance of maturity

**Role:** approximate the annualized implied variance of an expiry from the discrete option strip.

$$
\begin{aligned}
\sigma^2(T)
&=\frac{2}{T}\sum_i
\frac{\Delta K_i}{K_i^2}\,e^{rT}Q(K_i) \\[0.55em]
&\quad-\frac{1}{T}\left(\frac{F}{K_0}-1\right)^2
\end{aligned}
$$

**Plain-language reading:** sum up the OTM prices weighted by their strike width and $1/K^2$, capitalize, multiply by $2/T$, then remove the forward correction.

**Legend:**

- $T$: time to expiration in years;
- $K_i$: strike from $i$;
- $\Delta K_i$: width represented by this strike;
- $Q(K_i)$: OTM, or average price at $K_0$;
- $r$: continuous rate;
- $F$: forward extracted from F‑37;
- $K_0$: strike immediately under or on $F$;
- $\sigma^2(T)$: annualized maturity variance.

**Assumptions:** valid strip, homogeneous units, ordered grid and documented truncation.

## Calculation of spacing

For an inside strike:

$$
\Delta K_i=\frac{K_{i+1}-K_{i-1}}{2}
$$

At the ends, the difference with the available neighbour is used according to the methodology.

## Worked example

Take $T=0.05$, $r=0$, $F=102$, $K_0=100$, and a regular step grid `5`:

| $K_i$ | $Q(K_i)$ | $\Delta K_i$ | Contribution $\frac{2}{T}\frac{\Delta K_i}{K_i^2}Q(K_i)$ |
|---:|---:|---:|---:|
| 90 | 1 | 5 | 0,024691 |
| 95 | 2 | 5 | 0,044321 |
| 100 | 4 | 5 | 0,080000 |
| 105 | 2 | 5 | 0,036281 |
| 110 | 1 | 5 | 0,016529 |

Gross sum: `0,201823`.

Correction:

$$
\frac1{0.05}\left(\frac{102}{100}-1\right)^2=0.008
$$

Variance:

$$
\sigma^2(T)=0.201823-0.008=0.193823
$$

## Intuition and limits

$\Delta K_i$ gives each quote the grid width it represents. The factor $1/K_i^2$ comes from the replication of variance and reinforces the need for coherent units.

A negative or zero variance after correction indicates an input, selection or strip incompatible with a valid output. It must be diagnosed, never replaced by zero before root.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Line-by-line audit:

1. Strikes sorted and unique;
2. $\Delta K_i>0$;
3. $Q(K_i)\ge0$ and valid quote;
4. the same currency and contract scale;
5. finished gross sum;
6. correction calculated with the same $F,K_0,T$;
7. strictly positive final variance.

Failure at any stage produces a diagnostic state, not a fabricated numeric value.

## In OptionMesh

- Strike contributions are available;
- variance, correction and gross sum are separated;
- expiry and venue keep their diagnoses;
- currency, multiplier and pricing convention are standardized;
- non-positive variance returns `null` with a diagnostic reason.

## Common mistakes

### "All $\Delta K_i$ are equal"

Only on a regular strike grid; otherwise calculate each interval separately.

### "We can sum prices BTC and USD"

No, the units must be homogeneous.

### "A negative variance is zero"

It indicates an invalid calculation or inconsistent selection.

## What this lesson does not establish

The strip variance does not guarantee any future realized volatility or executable replication without friction.

## Check your understanding

### Question 1

What does $\Delta K_i$ represent?

### Question 2

What price is used at $K_0$?

### Question 3

What to do with a negative final variance?

<details>
<summary>View answers</summary>

1. The strike width represented by the quote.
2. The average call-put according to the convention chosen.
3. Return an unavailable state with a diagnosis and check the inputs.

</details>

## Key takeaway

- each strike has a weight and contribution;
- the forward correction is subtracted after the sum;
- units and quality of the strip condition the result.

## Sources

- Cboe, VIX White Paper;
- Demeterfi et al., More Than You Ever Wanted to Know About Volatility Swaps;
- OptionMesh F‑38.

## Add to my notes

Repeat a contribution line and note each unit.

---

# Lesson 12.4 — How do I build a constant 30-day maturity?

**Duration:** about 19 minutes
**Prerequisites:** Lesson 12.3
**Formulas:** F‑39 and F‑40

## Objectives

At the end of this lesson, you can:

- select two expiries for 30 days;
- interpolate variance-time;
- convert a target variance to an index;
- handle a missing bracketing pair;
- to distinguish several volatility indices.

## Short answer

A constant maturity of 30 days requires an expiry before and an expiry after the target. The **total variance**, $\sigma^2T$, is interpolated at $T_{target}$ before taking the square root.

Without a valid bracket, OptionMesh does not extrapolate: VI30 remains `null`.

## Academic formula F‑39 — Interpolation at constant maturity

**Role:** Combine two maturity variances into a target time variance.

$$
\sigma^2_{target}T_{target}
=w_1\sigma_1^2T_1
+w_2\sigma_2^2T_2
$$

With time linear interpolation:

$$
w_1=\frac{T_2-T_{target}}{T_2-T_1}
\qquad
w_2=\frac{T_{target}-T_1}{T_2-T_1}
$$

**Plain-language reading:** weight the total variances of the two expires according to their distance to the target.

**Legend:** $T_1<T_{target}<T_2$, $w_1+w_2=1$, and $\sigma_j^2$ is the annualized variance of each strip.

**Assumptions:** two valid expiries that bracket or touch the target, consistent conventions and no extrapolation.

## Academic formula F‑40 — Conversion from variance to volatility index

**Role:** express the target volatility in index points.

$$
VI=100\sqrt{\sigma^2_{target}}
$$

**Plain-language reading:** take root of the target annualized variance and convert it to percentage.

**Legend:** $\sigma^2_{target}$ is decimal variance; `VI` is expressed in volatility points.

## Worked example

Suppose:

- $T_1=20/365$, $\sigma_1^2=0.49$;
- $T_2=45/365$, $\sigma_2^2=0.36$;
- $T_{target}=30/365$.

Weights are:

$$
w_1=0.60,
\qquad
w_2=0.40
$$

The total interpolated variance is `0,0338630`, therefore:

$$
\sigma^2_{30}=0.0338630/(30/365)=0.4120
$$

$$
VI30=100\sqrt{0.4120}=64.19
$$

## VI30, VIB30 and VIX

- **VI30 OptionMesh**: crypto index calculated according to methodology and the announced venues;
- **VIB30**: other methodology or crypto scope according to its source;
- **Cboe VIX**: index associated with SPX options and its official methodology.

They belong to the same conceptual family, but are not interchangeable. VI30 is not necessarily a tradable instrument.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Valid expirations | Result 30 days |
|---|---|
| 20 days and 45 days | interpolation permitted |
| 7 days and 20 days only | `null`: no expiry after 30 days |
| 45 days and 60 days only | `null`: no expiry before 30 days |
| 30j exact | variance of this expiry, under controls |

Transforming the two unframed cases into zero would suggest zero volatility; extrapolating would invent an additional assumption.

## In OptionMesh

- the target uses `30/365` with exact time;
- both expiries and weights are displayed;
- no extrapolation is carried out;
- VI30 is identified as a methodological crypto index;
- source, freshness, coverage and any cache use are visible.

## Common mistakes

### "We directly interpolate volatility"

The method interpolates the variance-time.

### "Only one expiration is always enough"

Only if it matches exactly the target according to the rules.

### "VI30 is the VIX"

Underlyings, venues, contracts and methodologies differ.

## What this lesson does not establish

VI30 does not accurately predict the RV of the next 30 days, does not provide a price point and is not a recommendation.

## Check your understanding

### Question 1

Why do we interpolate $\sigma^2T$?

### Question 2

What if all valid expiries are within 30 days?

### Question 3

How to move from target variance to VI?

<details>
<summary>View answers</summary>

1. Because the aggregate amount linearly in this method is the total variance.
2. Return `null`, without extrapolating.
3. $100\sqrt{\sigma^2_{target}}$.

</details>

## Key takeaway

- 30 days requires a valid framework;
- F‑39 interpolates variance-time;
- VI30 is a separate methodological index from Cboe VIX.

## Sources

- Cboe, VIX White Paper;
- crypto index methodologies;
- OptionMesh F‑39 and F‑40.

## Add to my notes

Write the two time weights and the exact case that produces `null`.

---

# Chapter 12 review — Block 2
1. Write F‑38.
2. How do we calculate $\Delta K_i$ for an inner strike?
3. What quote is used at $K_0$?
4. What does a non-positive final variance mean?
5. How much does F‑39 interpolate?
6. Why do two expiries have to frame 30 days?
7. How is F‑40 calculated?
8. Are VI30 and Cboe VIX the same clue?

<details>
<summary>View answer key</summary>

1. Weighted sum of $Q(K_i)$ minus correction forward, according to the lesson formula.
2. $(K_{i+1}-K_{i-1})/2$.
3. The average call-put according to the convention.
4. The result is invalid and must be diagnosed.
5. Total variance $\sigma^2T$.
6. To interpolate without extrapolating.
7. $100\sqrt{\sigma^2_{target}}$.
8. No.

</details>

---

## Essential note — Variance, interpolation and VI30

**Reading time:** 3 minutes
**scope:** Lesson 12.3 and Lesson 12.4

## Essentials

The variance of maturity adds up the OTM, weighted by $\Delta K_i/K_i^2$, applies $2e^{rT}/T$, and subtracts the $(F/K_0-1)^2/T$. For an indoor strike, $\Delta K_i=(K_{i+1}-K_{i-1})/2$. $Q(K_i)$ is put under $K_0$, call above, and the average call-put at the central point.

All quotes must share currency, multiplier, expiry and pricing convention. An undefined, null or negative variance does not become zero; it produces a diagnosis and `null`.

To obtain 30 constant days, two valid expiries must frame the target. Total variance is interpolated: $\sigma^2_{target}T_{target}=w_1\sigma_1^2T_1+w_2\sigma_2^2T_2$. Weights reflect temporal distances and sum to one. Target volatility is then $VI=100\sqrt{\sigma^2_{target}}$.

If one bracketing expiry is missing, OptionMesh does not extrapolate. An exact 30-day expiry can be used according to the method controls. Expiries, weights, variances, source, freshness and coverage remain visible.

VI30 belongs to the family of volatility indices derived from a strip, but is neither the Cboe VIX on SPX, nor automatically VIB30, nor necessarily a tradable instrument. Its level is an implicit methodological measure, not the guaranteed achievement of the next 30 days.

## Mini glossary

- **$\Delta K_i$**: Strike width represented;
- **$Q(K_i)$**: price OTM selected;
- **total variance**: $\sigma^2T$;
- **constant maturity**: fixed horizon obtained by method;
- **extrapolation**: estimate outside the observed range.

The gross sum, forward correction and final variance must remain searchable separately so that a result can be verified without rebuilding the entire service.

## Five review questions

1. Why does the weight contain $\Delta K_i$?
2. Where does the forward correction take place?
3. How much is interpolated?
4. What does OptionMesh do without supervision?
5. Is VI30 a certain forecast?

## Short answers

1. To represent the local width of the grid.
2. It is subtracted after the weighted sum.
3. Time variance.
4. It returns `null`.
5. No.

## Sources

- Cboe, VIX White Paper;
- Demeterfi et al.;
- OptionMesh F‑38 F‑40.

---

# Guided summary — Chapter 12

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

The complete pipeline is: validated quotes → call-put pair of minimum difference → forward → $K_0$ → strip $K_0$4 → contributions $K_0$1 → variance by expiry → framework 30 days → interpolation F‑39 → root F‑40.

Each step can fail properly. The final value is displayed only if the entire string is traceable.

### Question 1

Why are we using multiple strikes?

### Question 2

How does the strip separate puts and calls?

### Question 3

How do we extract the forward?

### Question 4

What difference separates forward and $K_0$?

### Question 5

What does $\Delta K_i$ represent?

### Question 6

Why normalize units before the sum?

### Question 7

How much is interpolated around 30 days?

### Question 8

Why does the absence of bracketing expiries produce `null`?

### Question 9

Why isn't VI30 the Cboe VIX?

### Question 10

What does VI30 not predict?

<details>
<summary>View synthesis answers</summary>

1. To approximate variance replication across multiple strike regions.
2. Puts under $K_0$, calls above, center average.
3. With F‑37 from a comparable call-put pair.
4. Forward is an implicit value; $K_0$ is a discrete grid strike.
5. The local width represented by a strike.
6. A sum of different currencies or multipliers does not make sense.
7. $\sigma^2T$.
8. Any value would require unauthorized extrapolation.
9. Underlying, contracts, venues and methodological details differ.
10. Accurate volatility or market direction.

</details>

---

# Final validation grid — Chapter 12

The game is acquired if the learner knows:

- [ ] select the strip OTM;
- [ ] apply discards and zero bid rule;
- [ ] write F‑37 to F‑40;
- [ ] extract $F$ and choose $K_0$;
- [ ] calculate $\Delta K_i$ and a contribution;
- [ ] obtain a variance of maturity;
- [ ] interpolate variance-time;
- [ ] treat the absence of a valid bracket as `null`;
- [ ] distinguish VI30, VIB30 and VIX;
- [ ] refuse any definite interpretation of forecast.

## Conclusion

VI30 is the result of a methodological chain, not a simple volatility figure. Its credibility comes from the selection of assessments, the transparency of contributions and the ability to display nothing when the calculation conditions are not met.
