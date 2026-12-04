# OptionMesh Academy — Chapter 9: Advanced Greeks and local approximation

**Course:** Understanding options
**Level:** I2 — Advanced intermediate
**Estimated duration:** 1 hour 30 minutes
**Contents:** 5 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

First order Greeks implicitly assume that each slope remains stable and that the factors can be separated. Vanna, vomma and charm show how these slopes change with another variable.

The objective is not to accumulate complex terms. It is to understand where a simple approximation ceases to be sufficient and to strictly control the units.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- define a cross derivative and a secondary derivative;
- interpret vanna, vomma and charm;
- convert their conventions by point or day;
- apply simplified Taylor expansion;
- identify an approximation residual;
- audit the factors `100`, `365` and the multiplier;
- distinguish modelled exposure from an observed market position or force.

## Prerequisites

- Chapter 7 — BSM and implied volatility;
- Chapter 8 — delta, gamma, vega, theta and rho.

---

# Lesson 9.1 — Vanna: how do spot and volatility interact?

**Duration:** about 18 minutes
**Prerequisites:** Chapters 7 and 8
**Formula:** F‑25

## Objectives

At the end of this lesson, you can:

- define a cross derivative;
- read vanna as variation of delta with volatility;
- recognize its mathematical symmetry with the variation of vega depending on the spot;
- convert vanna by volatility point;
- explain the limit of the VEX proxy.

## Short answer

Vanna measures an interaction between spot and volatility. It can be read as the local variation of delta when $\sigma$ varies, or as the local variation of vega when the spot varies, under the conditions of regularity of the model.

OptionMesh expresses vanna by volatility point. An aggregated vanna remains a constructed exposure, not a directly observed pressure.

## Academic formula F‑25 — Vanna

**Role:** measure local spot-volatility interaction.

$$
\begin{aligned}
\operatorname{Vanna}
&=\frac{\partial^2 V}{\partial S\,\partial\sigma} \\[0.55em]
&=\frac{\partial\Delta}{\partial\sigma} \\[0.55em]
&=\frac{\partial\mathcal V}{\partial S}
\end{aligned}
$$

Under BSM:

$$
\text{Vanna}
=-e^{-qT}\phi(d_1)\frac{d_2}{\sigma}
$$

Convention by item:

$$
\text{Vanna}_{1\,point}=0.01\times\text{Vanna}
$$

**Plain-language reading:** vanna indicates how much delta changes locally when volatility changes by one decimal unit; the per-point version corresponds to `+1` percentage point.

**Legend:**

- $V$: theoretical option price;
- $S$: spot;
- $\sigma$: annualized volatility in decimals;
- $\Delta$: delta;
- $\mathcal V$: vega crude;
- $q,T,d_1,d_2$: BSM conventions of Chapters 5 and 7;
- vanna gross: change in delta for a `+1.00` change in volatility, expressed in fractional units;
- vanna per point: variation of delta for `+0,01`.

**Assumptions:** European BSM, continuous derivatives, small movement and other fixed inputs.

## Worked example

With $S=K=100$, $T=0.5$, $r=q=0$ and $\sigma=45\%$:

$$
d_1=0.15910,
\qquad
d_2=-0.15910
$$

$$
\text{Vanna}
=-\phi(0.15910)\frac{-0.15910}{0.45}
=0.13927
$$

By point of volatility:

$$
0.13927\times0.01=0.001393
$$

A local increase from `45 %` to `46 %` therefore increases delta here by about `0,001393`. Repricing gives `0,564597 − 0,563205 = 0,001392`.

## Intuition and limits

Vanna is not just another Greek. It warns that delta is not independent of IV. If spot and IV change together, a separate addition of delta and vega may omit their interaction.

The sign of vanna varies with the parameters, including moneyness. A positive sign does not announce an increase in volatility or spot.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Scenario | Delta recalculated | Change since 0.563205 |
|---|---:|---:|
| IV 45%, spot 100 | 0,563205 | — |
| IV 46%, spot 100 | 0,564597 | +0,001392 |
| IV 45%, spot 101 | value modified by gamma | spot effect |
| IV 46%, spot 101 | combined effects | present interaction |

The last line is not necessarily the exact sum of the two intermediate lines. Vanna approaches a part of the interaction.

## In OptionMesh

- vanna is calculated by volatility point;
- `VEX` can add size, multiplier and sign assumptions;
- the source of the IV, the model and timestamp remain visible;
- `VEX` is labelled as an exposure or proxy, not as an observed buy or sell;
- the aggregations RAW and AGG retain their scope.

## Common mistakes

### "Vanna indicates a market direction"

No. It is a cross derivative of the model.

### "Gross value is already per point"

The convention must be checked; OptionMesh applies the factor `0,01`.

### "Spot and IV are still independent"

The derivative mathematically isolates the effects, without asserting their empirical independence.

## What this lesson does not establish

Vanna does not reveal the next movement of the surface, the real position of a dealer, or a certain mechanical force on the spot.

## Check your understanding

### Question 1

What two equivalent readings of vanna can be given?

### Question 2

How to convert a gross vanna from `0,20` per point?

### Question 3

Why is VEX a proxy?

<details>
<summary>View answers</summary>

1. Change in delta with $\sigma$, or change in vega with $S$.
2. `0,20 × 0,01 = 0,002` per point.
3. Because it combines a model output with sizes and assumptions without observing every position or hedge.

</details>

## Key takeaway

- vanna is a spot-volatility cross derivative;
- its per-volatility-point convention must be explicit;
- an exposure vanna is not an observed market movement.

## Sources

- Hull, Greeks of higher order;
- Black–Scholes–Merton;
- OptionMesh F‑25.

## Add to my notes

Write the two variables linked by vanna and state the per-point unit.

---

# Lesson 9.2 — Vomma: why does vega change with IV?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 8.4
**Formula:** F‑26

## Objectives

At the end of this lesson, you can:

- define vomma, also called volga;
- distinguish vega from vomma;
- convert a second derivative to convention per square point;
- add a quadratic volatility correction;
- explain why the sign may vary.

## Short answer

Vomma measures local variation of vega when volatility varies. This is the curvature of the theoretical price compared to $\sigma$.

Vega provides the linear term; vomma adds a second order term. Both must be recalculated after significant displacement.

## Academic formula F‑26 — Vomma or volga

**Role:** measure price curvature against volatility.

$$
\begin{aligned}
\operatorname{Vomma}
&=\frac{\partial^2 V}{\partial\sigma^2} \\[0.55em]
&=\frac{\partial\mathcal V}{\partial\sigma} \\[0.55em]
&=\mathcal V\,\frac{d_1d_2}{\sigma}
\end{aligned}
$$

Approximation with correction:

$$
\Delta V_{\sigma}
\approx
\mathcal V\,\Delta\sigma
+\frac{1}{2}\text{Vomma}(\Delta\sigma)^2
$$

**Plain-language reading:** vomma indicates how the slope vega curves when the IV changes.

**Legend:**

- $\mathcal V$: vega crude, by variation of $\sigma$ from `1,00`;
- $d_1,d_2$: BSM variables;
- $\sigma$: annualized volatility in decimals;
- gross vomma: value per unit of volatility squared;
- vomma per square point: gross vomma multiplied by $0.01^2=0.0001$.

**Assumptions:** European BSM, derivatives and local displacement of volatility.

## Worked example

In the example $S=K=100$, $T=0.5$, $r=q=0$, $\sigma=45\%$:

$$
\mathcal V=27.8547
$$

$$
\text{Vomma}=27.8547\times
\frac{0.15910\times(-0.15910)}{0.45}
=-1.5668
$$

By square point, this is equal to `−0,0001567`. The negative sign here means that vega decreases slightly when $\sigma$ increases around the initial point.

## Intuition and limits

Vomma plays a similar role for vega to gamma for delta. But the units are different: add gamma and vomma does not make sense.

Vomma may be positive or negative according to $d_1d_2$. Its sign is not a judgment on the option; it describes the local form of the model.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Transition from `45 %` to `55 %`, i.e. $\Delta\sigma=0.10$:

- Initial price: `12,6409`;
- exact replicating: `15,4180`;
- approximation vega alone: $12.6409+27.8547\times0.10=15.4264$;
- with vomma: $15.4264+\tfrac12(-1.5668)(0.10)^2=15.4186$.

The second-order term reduces the residual here, without guaranteeing universal accuracy.

## In OptionMesh

- vomma is available in the quantitative engine;
- it is mainly taught as the limit of the vega linear;
- any exposure must document the scale per square point;
- an intervening comparison requires the same conventions;
- the value does not become a signal because it is aggregated.

## Common mistakes

### "Vomma and vega have the same unit"

No. Vomma is an additional derivative to volatility.

### "Two volatility points mean $\Delta\sigma=2$"

They mean `0.02` in the gross formula.

### "The second order is always correct"

There's still a truncated approximation.

## What this lesson does not establish

Vomma does not predict the next IV and does not guarantee that the surface will move in parallel.

## Check your understanding

### Question 1

Which slope does vomma vary?

### Question 2

What factor converts gross vomma per square point?

### Question 3

What is the use of $1/2$ in approximation?

<details>
<summary>View answers</summary>

1. Vega.
2. $0.01^2=0.0001$.
3. It comes from the quadratic term Taylor's expansion.

</details>

## Key takeaway

- vomma is the volatility of the price;
- its unit is different from vega;
- It improves local approximation without making it exact.

## Sources

- Hull, Greeks of higher order;
- Taylor, local development;
- OptionMesh F‑26.

## Add to my notes

Write the full term vega-vomma and $\Delta\sigma$ units.

---

# Lesson 9.3 — Charm: how does delta evolve over time?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 8.2 and Lesson 8.5
**Formula:** F‑27

## Objectives

At the end of this lesson, you can:

- define charm;
- distinguish derived according to $t$ and $T$;
- read the closed formula of call;
- convert charm annualized per day;
- explain the limit of the CEX proxy.

## Short answer

Charm measures local variation of delta when calendar time advances, at spot, IV, constant rates and carry.

As $T$ decreases when $t$, the sign should be treated carefully. OptionMesh expresses charm per day UTC.

## Academic formula F‑27 — Charm

**Role:** measure the temporal sensitivity of delta.

$$
\text{Charm}
=\frac{\partial\Delta}{\partial t}
=-\frac{\partial\Delta}{\partial T}
$$

For a call BSM:

$$
\text{Charm}_C
=q e^{-qT}N(d_1)
-e^{-qT}\phi(d_1)
\frac{2(r-q)T-d_2\sigma\sqrt T}
{2T\sigma\sqrt T}
$$

For a put, the first term becomes $q e^{-qT}[N(d_1)-1]$; the second remains the same.

Daily Convention:

$$
\text{Charm}_{day}=\frac{\text{Charm}_{annual}}{365}
$$

**Plain-language reading:** charm per day estimates the variation in delta due only to an expired calendar day.

**Legend:**

- $t$: calendar time;
- $T$: remaining maturity;
- $\Delta$: delta call or put;
- $r,q,\sigma,d_1,d_2$: BSM inputs and intermediate terms;
- charm annualised: variation of delta per year;
- charm per day: change based on 365.

**Assumptions:** European BSM, all other inputs held constant and an explicit time convention.

## Worked example

Call ATM, $S=K=100$, $T=30/365$, $r=q=0$, $\sigma=45\%$:

- delta to 30 days: `0,525716`;
- charm annualised: `−0,156223`;
- charm per day: `−0,000428`.

After one day:

$$
\Delta_{29j}\approx0.525716-0.000428=0.525288
$$

delta recalculated at 29 days is worth `0,525285`.

## Intuition and limits

Even with spot and IV fixed, an option changes profile as the expiry approach approaches. Charm locally quantifies this migration from delta.

The sign depends on moneyness, option type, rates and carry. A convention at $T$ would produce the sign against the calendar convention at $t$.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Measurement | 30 days | 29 days | Change |
|---|---:|---:|---:|
| Delta call | 0,525716 | 0,525285 | −0,000432 |
| Charm estimate | — | 0.525288 | residual −0.000003 |

The deal comes from the little move. It does not prove that the spot and IV will remain fixed during the actual day.

## In OptionMesh

- charm is displayed per UTC day;
- the proxy `CEX` increases a modelled sensitivity;
- the $\partial\Delta/\partial t$ sign convention is displayed;
- The exact time of expiration and DTE remain necessary;
- `CEX` does not describe actual coverage.

## Common mistakes

### "Charm in $t$ and $T$ have the same sign"

They are opposed by definition.

### "Delta only changes if the spot moves"

Time, IV and other inputs also change delta.

### "CEX is an observed flow"

It is a proxy calculated from sensitivities and assumptions.

## What this lesson does not establish

Charm does not predict tomorrow's observed delta, a participant's hedging action, or the spot's movement.

## Check your understanding

### Question 1

What relationship links charm to $t$ and derives from $T$?

### Question 2

How to convert an annualized charm from `−0,365` per day?

### Question 3

Why can delta differ from the estimate charm?

<details>
<summary>View answers</summary>

1. $\partial\Delta/\partial t=-\partial\Delta/\partial T$.
2. `−0,365 / 365 = −0,001` per day.
3. Because spot, IV, rate, data or model can also change.

</details>

## Key takeaway

- charm is theta from delta;
- the temporal convention shall fix its sign;
- charm per day remains a local approximation.

## Sources

- Hull, cross sensitivities;
- Black–Scholes–Merton;
- OptionMesh F‑27.

## Add to my notes

Note the exact time convention used by OptionMesh and its unit.

---

# Chapter 9 review — Block 1
1. What variables does vanna link?
2. How do you convert raw vanna to vanna per volatility percentage point?
3. Why is VEX still a proxy?
4. What is the difference between vega and vomma?
5. What factor converts gross vomma per square point?
6. What is $\partial\Delta/\partial t$ compared to $\partial\Delta/\partial T$?
7. How to convert charm annualized per day on 365 basis?
8. What common point limits vanna, vomma and charm?

<details>
<summary>View answer key</summary>

1. Spot and volatility.
2. By multiplying by `0,01`.
3. It combines model, sizes and assumptions without observing all positions.
4. Vega is a slope; vomma is the variation of this slope with $\sigma$.
5. `0,0001`.
6. They're opposite.
7. Divided by `365`.
8. These are local approximations dependent on the model and inputs.

</details>

---

## Essential note — Vanna, vomma, charm and conventions

**Reading time:** 3 minutes
**scope:** Lesson 9.1 to Lesson 9.3

## Essentials

Advanced Greeks show that first-order sensitivities change. Vanna is a spot–volatility cross derivative: $\partial\Delta/\partial\sigma=\partial\mathcal V/\partial S$. It locally measures how delta responds to IV, or how vega responds to spot. Its raw value uses a `1.00` volatility change; OptionMesh expresses it per point after multiplying by `0.01`.

Vomma, or volga, is $\partial^2V/\partial\sigma^2=\partial\mathcal V/\partial\sigma$. It is to vega what gamma is to delta: a measure of curvature. The second-order term is $\tfrac12\text{Vomma}(\Delta\sigma)^2$. Vomma per square point requires the factor $0.01^2=0.0001$. Its sign may vary; it does not express a directional view.

Charm is $\partial\Delta/\partial t=-\partial\Delta/\partial T$. It describes how delta changes when the calendar moves forward. OptionMesh/day display UTC based on 365. Reading a formula written according to the remaining maturity without reversing the sign is a frequent error.

VEX and CEX combine model outputs, sizes, multipliers and assumptions. These are exposure proxies, not orders, certain positions or directly observed forces. Any reading requires model, source, timestamp, unit and scope RAW/AGG.

## Mini glossary

- **cross derivative**: sensitivity linking two variables;
- ** superior order**: derived from an already derived sensitivity;
- **square volatility point**: convention for a second-order change in volatility points;
- **charm calendar**: variation of delta when $t$ advances;
- **residual**: difference between an approximation and full revaluation.

## Five review questions

1. What two readings of vanna are equivalent?
2. Which Greek describes curvature according to IV?
3. Why does vomma have a factor per square point?
4. Why does charm change the sign between $t$ and $T$?
5. Does an aggregate exposure prove future hedging?

## Short answers

1. Change in delta according to IV; variation of vega depending on the spot.
2. Vomma.
3. Because it drifts twice against a volatility expressed in decimal.
4. Because $t$ increases when $T$ decreases.
5. No, it remains a model proxy.

## Sources

- Hull, Greeks of higher order;
- Black–Scholes–Merton;
- OptionMesh F‑25 F‑27.

---

# Lesson 9.4 — How do I approximate a value change with multiple Greeks?

**Duration:** about 20 minutes
**Prerequisites:** Chapter 8 and Chapter 9
**Formula:** F‑28

## Objectives

At the end of this lesson, you can:

- read multivariate local expansion;
- distinguish first and second order;
- calculate contributions delta, gamma, vega and theta;
- measure a residual through full revaluation;
- name omitted interactions.

## Short answer

A simplified Taylor expansion adds up the local effects of the spot, its curvature, volatility and time. Each variation must be expressed in the unit expected by the Greek.

The result explains a theoretical change close to the initial point. It does not exactly reproduce a large scenario or a distorted IV surface.

## Academic Formula F‑28 — Local Approximation of Value Change

**Role:** break down a small theoretical change between main factors.

$$
\begin{aligned}
\Delta V &\approx \Delta\,\Delta S \\
&\quad +\frac{1}{2}\Gamma(\Delta S)^2 \\
&\quad +\mathcal V\,\Delta\sigma \\
&\quad +\Theta\,\Delta t
\end{aligned}
$$

An enriched version can add terms such as:

$$
+\text{Vanna}\,\Delta S\,\Delta\sigma
+\frac{1}{2}\text{Vomma}(\Delta\sigma)^2
$$

**Plain-language reading:** the change in value is approached by a sum of isolated effects and correction of curvature or interaction.

**Legend:**

- $\Delta V$: change in theoretical price;
- $\Delta S$: variation of the spot in USD in the local convention;
- $\Delta$: delta to the initial point;
- $\Gamma$: gamma per USD of spot;
- $\Delta\sigma$: volatility change in decimal if vega is raw;
- $\mathcal V$: vega crude;
- $\Delta t$: calendar time elapsed according to the unit of theta;
- $\Theta$: theta within the same time frame;
- vanna and vomma: optional cross and quadratic terms.

**Assumptions:** small variations, Greeks assessed at the same point, consistent model and conventions, sufficiently regular function.

## Worked example

Initial call: $S=K=100$, $T=0.5$, $r=q=0$, $\sigma=45\%$.

| Entry | Initial value |
|---|---:|
| Prices | 12,6409 |
| Delta | 0,563205 |
| Gamma | 0.012380 per USD |
| Gross Vega | 27,8547 |
| Theta | -0.03434 per day |

Scenario: spot `+2 USD`, IV `+2 points`, a past day.

$$
\text{Delta}=0.563205\times2=1.12641
$$

$$
\text{Gamma}=\frac{1}{2}\times0.012380\times2^2=0.02476
$$

$$
\text{Vega}=27.8547\times0.02=0.55709
$$

$$
\text{Theta}=-0.03434\times1=-0.03434
$$

Simplified total:

$$
\Delta V\approx1.67392
$$

Full repricing at $S=102$, $\sigma=47\%$ and $T=0.5-1/365$ gives a change of `1.67602`. The residual is approximately `0.00210`.

## Intuition and limits

The decomposition answers: "Which factors contribute to the model value around the initial point?" The residual can come from higher-order terms, omitted interactions, changing Greeks or rounding.

On real data, an additional deviation may come from a change in spread, source, IV convention or liquidity.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Contribution | Value | Nature |
|---|---:|---|
| Delta | +1,12641 | first order spot |
| Gamma | +0,02476 | second order spot |
| Vega | +0,55709 | First order IV |
| Theta | −0,03434 | first order |
| Approximation | +1,67392 | sum |
| Repricing | +1,67602 | recalculated model |
| Residual | +0,00210 | omitted and rounded terms |

A color in the interface can help distinguish contributions, but should not turn their sum into forecast.

## In OptionMesh

- Contract Greeks explain the exposure metrics locally;
- all terms of decomposition must share model and timestamp;
- a chart can display each contribution, its unit and the residual;
- repricing serves as a control when the scenario is wider;
- a decomposition is not presented as guaranteed future P&L.

## Common mistakes

### "I mix vega with $\Delta\sigma=0.02$"

With a vega already per point, it is necessary to multiply by `2`, not by `0,02`.

### "The residual is necessarily a code error"

It can simply reflect truncated terms.

### "The same Greeks are worth on arrival"

They belong to the initial point and change during the scenario.

## What this lesson does not establish

The expansion does not guarantee real P&L, execution or trajectory of the spot or IV.

## Check your understanding

### Question 1

What term corrects curvature according to the spot?

### Question 2

What does the residual represent?

### Question 3

When should we prefer a complete repricing?

<details>
<summary>View answers</summary>

1. $\tfrac12\Gamma(\Delta S)^2$.
2. The difference between repricing and approximation, due in particular to omitted and rounded terms.
3. For important changes, strong interactions or a distorted surface.

</details>

## Key takeaway

- F‑28 is a local expansion, not a universal identity;
- each term requires compatible units;
- the residual is useful information about the approximation error.

## Sources

- Taylor, multivariate development;
- Hull, decomposition by Greeks;
- OptionMesh F‑28.

## Add to my notes

Reproduce the table of four contributions and add the unit of each line.

---

# Lesson 9.5 — How do I avoid unit errors with Greeks?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 9.4
**Formulas:** F‑20 at F‑28

## Objectives

At the end of this lesson, you can:

- audit the dimension of a Greek calculation;
- distinguish decimal and percentage point;
- distinguish year and day;
- apply size and multiplier;
- compare two venues only after normalization.

## Short answer

A correct formula can produce a false result by a factor `100`, `365` or multiplier if the conventions do not agree.

The minimum audit checks the variable, unit of movement, time base, contract, currency, multiplier, model and timing.

## 1. Table of conventions OptionMesh

| Measurement | Unitary Convention |
|---|---|
| Delta | price per spot unit, before multiplier |
| Gamma | variation of delta by `1 USD` |
| Vega | price via `1 point` of volatility |
| Theta | price per day UTC |
| Rho | price via `1 point` |
| Vanna | change in delta by `1 point` |
| Vomma | specify crude or square point |
| Charm | change in delta per day UTC |

## 2. From contract sensitivity to exposure

A generic form is:

$$
\begin{aligned}
\text{Exposure}
&=\text{Greek per unit}\times\text{size} \\
&\quad\times\text{multiplier}\times\text{normalization factors}
\end{aligned}
$$

The exact factors depend on the metric. They should never be assumed to be identical between delta, GEX, VEX or CEX.

## 3. Dimensional checklist

Before validating a line:

1. Which input varies?
2. How much does it vary?
3. Is the Greek crude or already normalized?
4. Is the size in contracts or underlying?
5. What's the multiplier?
6. What currency do we get?
7. Do timestamps and models match?

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Let us correct four calculations:

| Calculation announced | Error | Correction |
|---|---|---|
| Gross Vega `30 × 2 points = 60` | items treated as units | `30 × 0,02 = 0,60` |
| Vega OptionMesh `0,30 × 0,02` | double conversion | `0,30 × 2 = 0,60` |
| Annual Theta `−36,5` read per day | base time | `−36,5 / 365 = −0,10` |
| Delta `0,5 × 10 contracts` with multiplier `0,1` forgotten | contract scale | `0,5 × 10 × 0,1 = 0,5` underlying |

A fifth common error is comparing an gamma "by USD 1" to an gamma "by 1% movement" without conversion.

## In OptionMesh

- each column has an accessible definition and unit;
- exports retain convention metadata;
- intervening comparisons are standardised or explicitly declared non-comparable;
- size, multiplier and contract currency are traceable;
- rounding of the display does not replace the calculation values.

## Common mistakes

### "The symbol `%` is enough"

Whether it is a level, a point or a relative variation is still to be seen.

### "All the venues publish the same conventions"

Time bases, multipliers and definitions may differ.

### "A plausible result is validated"

A factor error can remain visually plausible.

## What this lesson does not establish

A unit audit alone does not validate the quality of the source, model or economic interpretation.

## Check your understanding

### Question 1

What is a vega per point of `0,25` multiplied by `3 points`?

### Question 2

What factor converts an annual measurement per day based on 365?

### Question 3

Why is the multiplier part of the contract?

<details>
<summary>View answers</summary>

1. `0,75`.
2. A division by `365`.
3. It links the unit value of the model to the economic scale of a contract.

</details>

## Key takeaway

- convention and value form a single data;
- the factors `100`, `365` and multiplier are the priority controls;
- A comparison requires documented standardization.

## Sources

- Hull, Greek Conventions;
- contractual specifications of venues;
- OptionMesh F‑20 F‑28.

## Add to my notes

Create your personal checklist of the seven dimensional controls.

---

# Chapter 9 review — Block 2
1. What four terms make up F‑28 in its simplified version?
2. Why does the term gamma contain $1/2$?
3. What is an approximation residual?
4. With vega raw `20` and `+2 points`, what contribution is obtained?
5. With vega per point `0,20` and `+2 points`, what contribution is made?
6. How to convert theta annual `−18,25` per day based on 365?
7. What factors usually link a unitary Greek to a contractual exposure?
8. Why can two values with the same name remain non-comparable?

<details>
<summary>View answer key</summary>

1. Delta, gamma, vega and theta.
2. It comes from Taylor's second-order term.
3. The difference between full repricing and truncated approximation.
4. `20 × 0,02 = 0,40`.
5. `0,20 × 2 = 0,40`.
6. `−0,05` per day.
7. Size, multiplier and metric-specific normalization factors.
8. Their units, models, time bases or perimeters may differ.

</details>

---

## Essential note — Local expansion, units and residuals

**Reading time:** 3 minutes
**scope:** Lesson 9.4 and Lesson 9.5

## Essentials

Simplified local expansion writes the theoretical change as $\Delta\Delta S+\tfrac12\Gamma(\Delta S)^2+\mathcal V\Delta\sigma+\Theta\Delta t$. Delta and vega provide slopes; gamma corrects the curvature spot; theta isolates time. Vanna and vomma can enrich expansion when spot-IV interaction or curvature IV matters.

The Greeks must come from the same point, model and timestamp. For a large move, they change along the path. Full revaluation recalculates the model at the endpoint; the difference between that result and the local expansion is the residual. This residual is not automatically a bug: it can reflect truncated terms, omitted interactions and rounding.

Units are the first control. A two-point change in IV is equal to `0,02` with a gross vega, but `2` with a previously expressed point-by-point vega. Annual Theta is divided by `365` in the calendar crypto convention. A unitary Greek must then be linked to the contracts by size, multiplier and metric-specific standards.

OptionMesh document delta before multiplier, gamma by USD, vega and vanna by point, theta and charm per UTC day. Vomma must specify whether it is raw or per square point. Exports keep these metadata. An intervening comparison is valid only after harmonisation.

## Mini glossary

- **Taylor**: local development of a function;
- **first order**: linear terms;
- **second order**: curvature and interactions;
- **normalization**: conversion to a common convention;
- **repricing**: complete recalculation with the final inputs.

## Five review questions

1. What terms of F‑28 refer to the spot?
2. Why is the residual not necessarily zero?
3. How to treat `+3 points` with raw vega?
4. What three scale factors should be controlled as a priority?
5. Is a sum of contributions a certain future P&L?

## Short answers

1. Delta and gamma.
2. The expansion is truncated and the Greeks change.
3. Use $\Delta\sigma=0.03$.
4. Factor 100, base 365 and multiplier.
5. No, it's a local model decomposition.

## Sources

- Taylor, multivariate development;
- Hull, Greeks approximations;
- OptionMesh F‑20 F‑28.

---

# Guided summary — Chapter 9

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

An export line indicates: delta `0,60`, gamma `0,015/USD`, `0,015/USD` `0,28/point`, theta `−0,04/day`, vanna `0,0012/point`. The educational scenario is available at `+1`, IV `+2 points`, a past day.

- delta: `+0,60`;
- gamma: $0.5\times0.015\times1^2=+0.0075$;
- vega: `0,28 × 2 = +0,56`;
- theta: `−0,04`;
- interaction vanna illustrative: `0,0012 × 1 × 2 = +0,0024`.

The sum is equal to `+1,1299` before other terms. Only a repeat can measure the residual of the model at the end point.

### Question 1

What does vanna measure?

### Question 2

What does vomma measure?

### Question 3

What does charm measure?

### Question 4

Why do conventions by point and square point differ?

### Question 5

What is the role of the term gamma in F‑28?

### Question 6

What interactions does F‑28 simplify omit?

### Question 7

What's the use of full repricing?

### Question 8

How to recognize a double conversion of vega?

### Question 9

Why should RAW and AGG be visible on an exposure proxy?

### Question 10

What predictive conclusion do advanced Greeks allow?

<details>
<summary>View synthesis answers</summary>

1. Local interaction spot-volatility.
2. Price curvature according to volatility, or variation of vega with IV.
3. The variation of delta when calendar time increases.
4. A second volatility derivative receives two `0,01` factors.
5. Correct linear spot approximation for curvature.
6. In particular vanna, vomma and other higher order terms.
7. Recalculate the model at the endpoint and measure the residual.
8. A vega already per point is falsely multiplied by `0,01` and then by the number of points.
9. To find out if the exposure comes from unit observations or consolidation.
10. None; they describe sensitivities, not the future.

</details>

---

# Final validation grid — Chapter 9

The game is acquired if the learner knows:

- [ ] write F‑25 to F‑28;
- [ ] distinguish vanna, vomma and charm;
- [ ] convert by point, square point and day;
- [ ] read the time sign of charm correctly;
- [ ] calculate a simplified local expansion;
- [ ] identify omitted terms;
- [ ] measure a residual through full revaluation;
- [ ] audit factors 100, 365 and multiplier;
- [ ] distinguish aggregated and observed proxy;
- [ ] refuse an automatic predictive interpretation.

## Conclusion

Advanced Greeks add complexity because they show how sensitivities change. Their usefulness depends on consistent units, a common calculation point and an honest presentation of the residual and assumptions.
