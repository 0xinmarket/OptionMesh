# OptionMesh Academy — Chapter 8: Delta, gamma, vega, theta and rho

**Course:** Understanding options
**Level:** I1 — Intermediate
**Estimated duration:** 1 hour 45 minutes
**Contents:** 6 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

An option price depends on several inputs. The Greeks describe how the theoretical price reacts locally when only one input varies and the others remain fixed.

They give a language of sensitivity, not a certainty about the next price observed. This distinction is essential before reading the aggregate exposures d-OptionMesh.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- distinguish slope, curvature and full scenario;
- calculate and interpret delta and gamma;
- read vega by volatility point;
- distinguish calendar time $t$ and remaining maturity $T$;
- convert theta annualised to theta daily;
- interpret rho and its scale conventions;
- explain why a Greek is neither a universal probability nor a forecast.

## Prerequisites

- Chapter 3 — payoff, value and moneyness;
- Chapter 5 — discounting and forwards;
- Chapter 7 — BSM, $d_1$, $d_2$ and implied volatility.

---

# Lesson 8.1 — What is local sensitivity?

**Duration:** about 15 minutes
**Prerequisites:** Chapter 7
**Formulas:** preparation of F‑20 and F‑21

## Objectives

At the end of this lesson, you can:

- define a derivative as a local slope;
- distinguish slope and curvature;
- explain "anything else equal";
- recognize the limited region where a local approximation is reliable;
- identify the variable and unit of a Greek.

## Short answer

A local sensitivity measures the variation in the theoretical price around a specific point. The slope describes the first order reaction; the curvature describes how this slope evolves.

If the spot, time or volatility moves away from the initial point, the sensitivities change. They must then be recalculated.

## 1. A function of several variables

The theoretical price can be written:

$$
V=V(S,\sigma,T,r,q,K,\ldots)
$$

A partial derivative varies one input and maintains the other constants. For example, $\partial V/\partial S$ studies the spot without simultaneously changing IV or time.

In the real market, several inputs can change together. A Greek isolates one model effect.

## 2. Pent and curvature

- **pent** indicates how much $V$ varies approximately for a small input movement;
- **curvature** indicates how this slope changes;
- The approximation is better near the point of calculation;
- it deteriorates when displacement grows or the market becomes discontinuous.

For a small change $\Delta S$:

$$
\begin{aligned}
\Delta V &\approx \frac{\partial V}{\partial S}\Delta S \\
&\quad +\frac{1}{2}\frac{\partial^2V}{\partial S^2}(\Delta S)^2
\end{aligned}
$$

The first term is linear. The second corrects part of the curvature.

## 3. Always ask unit

An unconventional number is incomplete. You must know:

- one input varies;
- The chosen amplitude is `1 USD`, `1 volatility point`, `1 day` or `1 rate point`;
- the currency of the price;
- the contract multiplier;
- moment and calculation model.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Consider three points of a theoretical curve:

| Spot | Theoretical price of call |
|---:|---:|
| 99 | 9,823 |
| 100 | 10,451 |
| 101 | 11,097 |

Around `100`, the central slope is approximately:

$$
\frac{11.097-9.823}{101-99}\approx0.637
$$

This slope describes the vicinity of `100`. It does not say that call will add exactly `0,637` for every dollar, regardless of the new spot.

## In OptionMesh

- Greeks are timed model outputs;
- the model and its inputs must remain identifiable;
- The interface specifies the scale of vega, theta and rho;
- a missing value remains `null`, never zero by default;
- aggregate exposures inherit the boundaries of the unitary Greek.

## Common mistakes

### "Local means valid everywhere"

Local means precisely the opposite: valid near the calculation point.

### "All things equal describes the real market"

It's a model experience. Spot, IV and time can move together.

### "More decimals means more truth"

Display accuracy does not remove any risk of modeling or noise of inputs.

## What this lesson does not establish

A slope or curvature does not provide future direction, probability, or execution price.

## Check your understanding

### Question 1

What is kept fixed in a partial derivative?

### Question 2

Why is curvature becoming important?

### Question 3

Why should we know the Greek scale?

<details>
<summary>View answers</summary>

1. All other model inputs in the experiment considered.
2. Because the slope itself changes when the entrance moves.
3. Because `1,00`, a percentage point and a day do not represent the same variation.

</details>

## Key takeaway

- a Greek is a local derivative;
- slope and curvature answer two different questions;
- unit and variables maintained fixed are part of the result.

## Sources

- Hull, sensitivities of options;
- Black–Scholes–Merton;
- OptionMesh F‑20 and F‑21.

## Add to my notes

Note in one sentence the difference between a local sensitivity and a complete scenario.

---

# Lesson 8.2 — Delta: how much does price vary locally with spot?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 8.1
**Formula:** F‑20

## Objectives

At the end of this lesson, you can:

- define delta;
- calculate delta call and put under BSM;
- interpret its sign, boundaries and unit;
- compare approximate delta and repeat accurate;
- refute the idea that delta is always a probability.

## Short answer

Delta measures the local change in theoretical price for a one-unit change in spot, with all other inputs held constant.

Under BSM spot, a call usually has a delta between `0` and $e^{-qT}$; a put between $-e^{-qT}$ and `0`.

## Academic formula F‑20 — Delta

**Role:** measure the price slope relative to the spot.

$$
\Delta=\frac{\partial V}{\partial S}
$$

Under BSM:

$$
\Delta_C=e^{-qT}N(d_1)
\qquad
\Delta_P=e^{-qT}\left[N(d_1)-1\right]
$$

**Plain-language reading:** call delta is the discounted carry factor multiplied by the cumulative normal probability evaluated at $d_1$.

**Legend:**

- $V$ : theoretical value of the option, in quote currency ;
- $S$: spot, in the same currency per unit of underlying;
- $q$: carry rate or continuous yield, per year;
- $T$: remaining maturity in years;
- $N$: normal distribution function;
- $d_1$: variable defined by F‑17;
- $\Delta$: variation of option price per spot unit, before multiplier.

**Assumptions:** European BSM framework, local constant inputs and sufficiently small variation.

## Worked example

$S=K=100$, $T=1$, $r=5\%$, $q=0$, and $\sigma=20\%$, $d_1=0.35$.

$$
\Delta_C=N(0.35)=0.6368
$$

$$
\Delta_P=0.6368-1=-0.3632
$$

A small spot move of `+1 USD` therefore produces approximately `+0.6368 USD` for the call and `−0.3632 USD` for the put, if the other inputs do not change.

## Intuition and limits

The call increases locally when the spot rises; put loses. But delta changes with spot, time and IV. It is therefore not a constant coefficient.

Delta may look like certain probabilities under precise assumptions and measurement. It is not, in general, the real probability that the option expires ITM.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Initial price of call: `10,4506`. Initial Delta: `0,6368`.

| New Spot | Approximation delta | Repricing BSM | Difference |
|---:|---:|---:|---:|
| 101 | 11,0874 | 11,0967 | 0,0093 |
| 110 | 16,8189 | 17,6630 | 0,8441 |

Error increases with displacement, as delta increases and curvature is no longer negligible.

## In OptionMesh

- delta is calculated by option and time stamp;
- it is dimensionless within the meaning of the ratio of two unit prices, before multiplier;
- `Delta Flow` can combine observed prints, delta, multiplier and spot;
- this aggregation is a model proxy, not a certain position of the provider;
- RAW or AGG must remain visible.

## Common mistakes

### "Delta 0.40 means 40% chance"

No. This reading mixes sensitivity, probability measurement and model assumptions.

### "Delta remains the same after movement"

Gamma describes its local variation.

### "Delta positive announces an increase"

It describes the reaction of call if the spot varies; it does not foresee variation.

## What this lesson does not establish

Delta does not reveal the spot's next move, a print's intent or a universal real-world probability.

## Check your understanding

### Question 1

What does a delta call from `0,40` mean?

### Question 2

Why is approximation less accurate for `+10` than for `+1`?

### Question 3

What is the usual sign of delta put?

<details>
<summary>View answers</summary>

1. About `+0,40` of theoretical value for local spot `+1` and all things equal.
2. Because delta changes with the spot and linear approximation ignores curvature.
3. Negative, in the standard setting.

</details>

## Key takeaway

- delta is the slope from the spot;
- it depends on the point of calculation;
- It is neither a signal nor a universal probability.

## Sources

- Black–Scholes–Merton;
- Hull, delta and local approximation;
- OptionMesh F‑20.

## Add to my notes

Write the unit and the three conditions that accompany a correct reading of delta.

---

# Lesson 8.3 — Gamma: why does delta change?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 8.2
**Formulas:** F‑21 and term gamma from F‑28

## Objectives

At the end of this lesson, you can:

- define gamma as curvature;
- calculate gamma under BSM;
- approximate a variation of delta;
- add a quadratic correction to the price;
- explain the units of gamma.

## Short answer

Gamma measures the local variation of delta when the spot varies. It explains why an approximation based solely on delta is deteriorating.

In the standard BSM model, European calls and puts have the same gamma.

## Academic formula F‑21 — Gamma

**Role:** measure the curvature of the price relative to the spot.

$$
\begin{aligned}
\Gamma
&=\frac{\partial^2 V}{\partial S^2} \\[0.55em]
&=\frac{\partial\Delta}{\partial S} \\[0.55em]
&=\frac{e^{-qT}\,\phi(d_1)}{S\,\sigma\sqrt{T}}
\end{aligned}
$$

**Plain-language reading:** gamma is the local variation of delta per additional spot unit.

**Legend:**

- $\phi(d_1)$: standard normal density evaluated at $d_1$;
- $S$: spot;
- $\sigma$: annualized volatility in decimals;
- $T$: maturity in years;
- $q$: continuous carry;
- $\Gamma$: variation of delta per spot unit, i.e. a reverse spot unit.

**Assumptions:** European BSM model, differentiability, valid inputs and a local variation.

## Worked example

For the previous example, $\phi(0.35)\approx0.3752$:

$$
\Gamma=\frac{0.3752}{100\times0.20\times1}
=0.01876
$$

For `+1 USD` spot:

$$
\Delta_{nouveau}\approx0.6368+0.01876\times1=0.6556
$$

The repricing gives a delta of `0,6553`, close to this local approximation.

The second order price correction is:

$$
\Delta V\approx\Delta\,\Delta S+\frac{1}{2}\Gamma(\Delta S)^2
$$

For $\Delta S=1$, it gives `0,6462`, against `0,6461` observed by repricing.

## Intuition and limits

A convex curve has a growing slope. Gamma is often more concentrated near the ATM and near the Expiry, but its shape also depends on the IV and the carry.

The presence of a high gamma does not give the direction of the next movement. It only reports that delta is locally sensitive to the spot.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Spot | Delta call | Gamma |
|---:|---:|---:|
| 100 | 0,6368 | 0,01876 |
| 101 | 0,6553 | 0,01823 |
| 110 | 0,7958 | 0,01289 |

Gamma is not constant. Repeating 10 times the initial gamma would give an approximation, not the exact revalued delta at a spot price of `110`.

## In OptionMesh

- gamma is expressed by moving `1 USD` from the local convention;
- the multiplier and size are involved in aggregate exposures;
- the GEX proxy is based on sign and position assumptions that must be displayed;
- a calculated exposure is not an observed order;
- the words "support" and "resistance" should not actually transform a proxy.

## Common mistakes

### "Gamma is a price change"

Gamma is first a variation of delta per spot unit.

### "High Gamma indicates meaning"

It measures an amplitude of curvature, not a future direction.

### "The same gamma is worth after a big trip"

It must be recalculated at the new point.

## What this lesson does not establish

Gamma alone does not reveal dealers' actual positions, their hedges, or the market's future direction.

## Check your understanding

### Question 1

What does gamma measure?

### Question 2

With delta `0,30`, gamma `0,02` and $\Delta S=2$, which delta is it considered?

### Question 3

Why do comparable call and put have the same gamma under BSM?

<details>
<summary>View answers</summary>

1. The local variation of delta per spot unit, hence the curvature of the price.
2. About `0,34`.
3. The call-put parity adds linear terms in spot and cash, whose second derivative compared to the spot is zero.

</details>

## Key takeaway

- gamma is the derivative of delta from the spot;
- corrects part of the linear error;
- it changes when inputs change.

## Sources

- Black–Scholes–Merton;
- Hull, gamma and convexity;
- OptionMesh F‑21 and F‑28.

## Add to my notes

Note the local update formula of delta and its unit.

---

# Chapter 8 review — Block 1
1. Does local sensitivity remain accurate after a large displacement?
2. What does "all other things equal" mean?
3. Write the general definition of delta.
4. What is the usual sign of a put delta?
5. Is Delta still a probability of expiry ITM?
6. Write the general definition of gamma.
7. If delta is `0,50`, gamma `0,03` and the spot wins `2`, which delta is it considered?
8. Why should the multiplier be known before aggregation?

<details>
<summary>View answer key</summary>

1. No; its validity is local and the Greeks change.
2. Only one input varies in the model exercise.
3. $\Delta=\partial V/\partial S$.
4. Negative in the standard frame.
5. No; this interpretation requires additional assumptions and remains imperfect.
6. $\Gamma=\partial^2V/\partial S^2=\partial\Delta/\partial S$.
7. `0,56`.
8. Because the unitary Greek must be converted to the economic scale of the contract.

</details>

---

## Essential note — Derivatives, delta, gamma and units

**Reading time:** 3 minutes
**scope:** Lesson 8.1 to Lesson 8.3

## Essentials

A Greek is a model sensitivity calculated around a point. A partial derivative varies one input while keeping the others fixed. This framework isolates an effect; it does not necessarily reproduce a real movement in which spot, IV, liquidity and time change together.

Delta, $\partial V/\partial S$, is the slope of the theoretical price relative to the spot. A delta call from `0,40` means that an increase of `1` adds approximately `0,40` to the unit price of call, locally and all things equal. This does not mean that 40% of chances are certain, nor does it mean an increase. The delta put is normally negative in the standard BSM framework.

Gamma, $\partial^2V/\partial S^2$, is the local variation of delta per spot unit. It represents the curvature. A first price approximation uses delta; a second order approximation adds $\tfrac12\Gamma(\Delta S)^2$. To estimate the new delta, $\Delta_{nouveau}\approx\Delta_{initial}+\Gamma\Delta S$.

Units are inseparable from values. Delta is calculated before applying the multiplier. Gamma depends on the convention used for a spot move. An aggregate exposure adds size, multiplier and sometimes spot; it must therefore document each factor. In OptionMesh, missing data remain `null`. RAW or AGGREGATED mode, model, timestamp and source are never implicit.

## Mini glossary

- **pent**: first order variation;
- **curvature**: slope variation;
- **local**: near the calculation point;
- **repricing**: complete recalculation of the model with new inputs;
- **proxy**: constructed estimate, distinct from a directly observed fact.

## Five review questions

1. What variable does delta vary?
2. What variable does gamma vary directly?
3. Why is the approximation delta deteriorating?
4. What must be added before moving from a per-contract Greek to an exposure?
5. What directional conclusion does gamma allow?

## Short answers

1. The spot.
2. Delta, when the spot varies.
3. Because the slope changes and other inputs can move as well.
4. Size, multiplier, scale convention and, depending on the metric, spot.
5. None; gamma does not predict future direction.

## Sources

- Black–Scholes–Merton;
- Hull, Greeks;
- OptionMesh F‑20, F‑21 and F‑28.

---

# Lesson 8.4 — Vega: what changes when volatility moves by one point?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 8.1 and Chapter 7
**Formula:** F‑22

## Objectives

At the end of this lesson, you can:

- define vega;
- calculate the gross vega under BSM;
- convert it by volatility point;
- compare the approximation with full revaluation;
- avoid double conversion by `0,01`.

## Short answer

Vega measures the local variation in the theoretical price when the volatility of the model changes. Its gross formula corresponds to a volatility change of `1,00`, i.e. 100 percentage points.

OptionMesh expresses it per volatility point, so raw vega must be multiplied by `0.01` exactly once.

## Academic formula F‑22 — Vega

**Role:** measure the price slope relative to volatility.

$$
\mathcal{V}=\frac{\partial V}{\partial\sigma}
=S e^{-qT}\phi(d_1)\sqrt T
$$

Convention by volatility point:

$$
\mathcal{V}_{1\,point}=0.01\times\mathcal{V}
$$

**Plain-language reading:** vega crude is the theoretical variation for a volatility variation of `1,00`. The vega displayed per point estimates the effect of a passage, for example, from `45 %` to `46 %`.

**Legend:**

- $S$: spot;
- $q$: annualized continuous carry;
- $T$: maturity in years;
- $\phi(d_1)$: normal density at $d_1$;
- $\sigma$: annualized volatility in decimals;
- $\mathcal V$: value of the option per decimal volatility unit;
- $\mathcal V_{1\,point}$: value per percentage point of volatility.

**Assumptions:** European BSM, a small IV change and all other inputs held constant.

## Worked example

With $S=K=100$, $T=1$, $r=5\%$, $q=0$, and $\sigma=20\%$:

$$
\mathcal V=100\times\phi(0.35)\times1=37.5240
$$

Therefore:

$$
\mathcal V_{1\,point}=37.5240\times0.01=0.3752
$$

A local increase from `20 %` to `21 %` adds approximately `0,3752` to the call and to the comparable European BSM put.

## Intuition and limits

More volatility expands the terminal distribution of the model. As the payoff is convex and the buyer's loss limited to the premium, the theoretical value generally increases with $\sigma$.

Vega changes with the spot, expiry and IV. A unique vega does not describe the entire surface.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Take $S=K=100$, $T=0.5$, $r=q=0$, and $\sigma=45\%$.

- Initial price: `12,6409`;
- vega by point: `0,2785`;
- approximation to `46 %`: `12,9195`;
- `46 %`: `12,9194`.

The deviation is minimal for one point. For a larger change, it is necessary to recalculate because vega also varies.

## In OptionMesh

- vega is displayed **by volatility point**;
- `45 % → 46 %` corresponds to `+1 point`, not `+1,00`;
- IV de mark, IV bid and IV ask must remain distinguished;
- a missing IV does not produce a null vega;
- the source price used to infer IV must be visible.

## Common mistakes

### "I multiply again by 0.01"

Not if OptionMesh already displays vega by point.

### "Vega measures realized volatility"

It measures sensitivity to the volatility entered into the model.

### "Even vega on the whole surface"

Vega depends on the strike, spot, time and IV.

## What this lesson does not establish

Vega does not predict the next change in IV, realized volatility, or the quality of a quote.

## Check your understanding

### Question 1

What variation represents the gross vega?

### Question 2

How do you convert raw vega of `25` to vega per volatility percentage point?

### Question 3

Why should we repeat after a big change of IV?

<details>
<summary>View answers</summary>

1. A change of $\sigma$ from `1,00`, i.e. 100 percentage points.
2. `25 × 0,01 = 0,25` per point.
3. Because vega is local and changes with the inputs.

</details>

## Key takeaway

- vega is the slope from $\sigma$;
- gross and per point differ by a factor `100`;
- OptionMesh displays the convention by point.

## Sources

- Black–Scholes–Merton;
- Hull, vega;
- OptionMesh F‑22.

## Add to my notes

Write an example distinguishing `+0,01` from volatility and `+1,00`.

---

# Lesson 8.5 — Theta: how does one day passing affect the model?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 3.6 and Lesson 8.1
**Formula:** F‑23

## Objectives

At the end of this lesson, you can:

- distinguish calendar time $t$ and remaining maturity $T$;
- include the sign convention of theta;
- read the forms call and put;
- convert an annualized value per day;
- explain why theta is not a certain loss observed.

## Short answer

Theta measures the local variation of the theoretical price when calendar time advances, with all other inputs remaining fixed. As $T$ decreases when $t$, $\partial V/\partial t=-\partial V/\partial T$.

OptionMesh expresses theta per day UTC. This value is an isolated model effect, not a promise to change the mark during the next day.

## Academic formula F‑23 — Theta

**Role:** measure sensitivity to the passage of time.

$$
\Theta=\frac{\partial V}{\partial t}
=-\frac{\partial V}{\partial T}
$$

Under BSM, for a call:

$$
\Theta_C=
-\frac{S e^{-qT}\phi(d_1)\sigma}{2\sqrt T}
-rKe^{-rT}N(d_2)
+qSe^{-qT}N(d_1)
$$

For a put:

$$
\Theta_P=
-\frac{S e^{-qT}\phi(d_1)\sigma}{2\sqrt T}
+rKe^{-rT}N(-d_2)
-qSe^{-qT}N(-d_1)
$$

Simple Daily Convention:

$$
\Theta_{day}=\frac{\Theta_{annual}}{365}
$$

**Plain-language reading:** theta estimates the effect of one day less to run, at spot, IV, unchanged rates and carry.

**Legend:**

- $t$: calendar time moving forward;
- $T$: time remaining until expiry, in years;
- $r,q$: annualized continuous rates;
- the other symbols follow F‑17;
- $\Theta_{annual}$: value per calendar year;
- $\Theta_{day}$: value per day according to the chosen base.

**Assumptions:** European BSM, infinitesimal passage of time and other fixed inputs. The division by `365` is a crypto calendar convention.

## Worked example

With $S=K=100$, $T=1$, $r=5\%$, $q=0$, and $\sigma=20\%$:

$$
\Theta_C\approx-6.4140\ \text{per year}
$$

$$
\Theta_{C,day}\approx\frac{-6.4140}{365}=-0.01757
$$

The corresponding put has here a theta about `−0,00454` per day. Both values differ because of discounting and parity.

## Intuition and limits

For a standard long option, the time value is generally reduced to near the expiration, but its rhythm is not linear. The sign and amplitude also depend on rates, carry, moneyness and style.

Mark may increase despite a negative theta if the spot or IV moves sufficiently.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Call ATM, $S=K=100$, $r=q=0$, $\sigma=45\%$:

| Time remaining | Theoretical price | Change after one day |
|---:|---:|---:|
| 30 days | 5,1432 | -0.0863 to 29 days |
| 7 days | 2,4857 | -0.1843 around 6 days |

At fixed parameters, the daily effect accelerates here near expiry. This table does not describe a real mark whose IV and the spot can change.

## In OptionMesh

- theta is displayed per UTC day;
- the annual base and exact time of expiry must be documented;
- certain Deribit contracts have special agreements in the last day;
- `DTE=1` does not always mean exactly 24 hours;
- The calculation timestamp must accompany the value.

## Common mistakes

### "Theta -0.10 guarantees a 0.10 loss tomorrow"

No. This is the isolated effect of time in the model.

### "$t$ and $T$ increase together"

When the calendar progresses, the remaining time decreases.

### "The decay is linear"

The rhythm depends on the point of the curve and other inputs.

## What this lesson does not establish

Theta does not make it possible to predict the mark of tomorrow or to separate ex post the effect of time without controlling the other factors.

## Check your understanding

### Question 1

Why $\partial V/\partial t=-\partial V/\partial T$?

### Question 2

How to convert an annualized theta from `−36,5` on a 365 basis?

### Question 3

Can a mark go up with a negative theta?

<details>
<summary>View answers</summary>

1. Because an additional calendar day withdraws one day at the remaining maturity.
2. `−36,5 / 365 = −0,10` per day.
3. Yes, if other inputs—spot or IV in particular—offset the time effect.

</details>

## Key takeaway

- theta covers calendar time;
- OptionMesh converts it per UTC day;
- It isolates time and does not predict the future mark.

## Sources

- Black–Scholes–Merton;
- Hull, theta;
- catalogue OptionMesh F‑23;
- Deribit contractual agreements for expiry time.

## Add to my notes

Note the difference between $t$, $T$ and DTE, then the conversion base used.

---

# Lesson 8.6 — Rho: why do interest rates affect option value?

**Duration:** about 18 minutes
**Prerequisites:** Chapters 5 and 7
**Formula:** F‑24 with F‑06 and F‑07

## Objectives

At the end of this lesson, you can:

- define rho;
- link rate, discount and forward;
- calculate rho call and put under BSM;
- convert gross rho per rate point;
- identify OptionMesh's rate convention.

## Short answer

Rho measures the local variation in the theoretical price when the risk-free rate $r$ varies. The rate changes the current value of the strike and the implicit forward.

The gross formula corresponds to a rate change of `1,00`. By percentage point, it is multiplied by `0,01`.

## Academic formula F‑24 — Rho

**Role:** measure the price slope relative to the continuous rate $r$.

$$
\rho=\frac{\partial V}{\partial r}
$$

Under BSM:

$$
\rho_C=KTe^{-rT}N(d_2)
$$

$$
\rho_P=-KTe^{-rT}N(-d_2)
$$

Convention by rate point:

$$
\rho_{1\,point}=0.01\times\rho
$$

**Plain-language reading:** rho call measures the local effect of a rate increase on call; rho put measures the same effect on put.

**Legend:**

- $K$ : strike ;
- $T$: maturity in years;
- $r$: annualized continuous rate in decimals;
- $N(d_2)$: cumulative normal function;
- $\rho$: value by rate change of `1,00`;
- $\rho_{1\,point}$: value by change of `1` percentage point.

**Assumptions:** European BSM, locally flat rate, carry $q$ treated separately and all other inputs held constant.

## Worked example

With $S=K=100$, $T=1$, $r=5\%$, $q=0$, and $\sigma=20\%$:

$$
\rho_C=100e^{-0.05}N(0.15)=53.2325
$$

Either `0,5323` per rate point. For put:

$$
\rho_P=-100e^{-0.05}N(-0.15)=-41.8905
$$

Either `−0,4189` per point.

## Intuition and limits

When $r$ increases, the current value of the strike paid at expiry decreases. In the standard model, this generally favours call and disadvantages put.

In crypto markets, the appropriate rate may depend on collateral, currency, financing and venue convention. Setting $r=0$ simplifies the calculation but does not make the economic rate zero.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $S=K=100$, $T=1$, $q=0$, $\sigma=20\%$:

| Rates $r$ | Price call | Price put |
|---:|---:|---:|
| 0 % | 7,9656 | 7,9656 |
| 1 % | 8,4333 | 7,4383 |
| 5 % | 10,4506 | 5,5735 |

The deviation from `0 %` at `1 %` is close to the rhos calculated at the initial point, without being a constant rule over five points.

## In OptionMesh

- $r=q=0$ is the default convention if no rate or carry input is provided;
- this assumption is displayed, never hidden;
- rho measures sensitivity to the local model's interest-rate input, which may differ from a venue convention;
- The point scale shall be indicated;
- a comparison between venues requires uniform conventions.

## Common mistakes

### "Rho is still negligible"

Its importance varies with the horizon, the strike, rates and the market.

### "Zero rate means no economic cost"

This can only be an assumption for lack of source.

### "Rho call and put have the same sign"

Under standard BSM, rho call is positive and rho put is negative.

## What this lesson does not establish

Rho does not forecast future rates or validate the financing convention chosen for a product.

## Check your understanding

### Question 1

Which input does rho vary?

### Question 2

How to convert raw rho from `40` per rate point?

### Question 3

Why should the $r=0$ convention be visible?

<details>
<summary>View answers</summary>

1. The annualized continuous rate $r$.
2. `40 × 0,01 = 0,40` per point.
3. Because it is a model input that can influence price and Greeks.

</details>

## Key takeaway

- rho links the price to the model rate;
- gross and per point differ by a factor `100`;
- the relevance of the rate depends on the contract and the collateral.

## Sources

- Black–Scholes–Merton;
- Hull, rho and update;
- OptionMesh F‑06, F‑07 and F‑24.

## Add to my notes

Note the expected sign of rho call and put and the accompanying assumption.

---

# Chapter 8 review — Block 2
1. Which input does vega vary?
2. Is a change from `45 %` to `46 %` worth `+0,01` or `+1,00` in decimal?
3. How do you convert raw vega of `30` to vega per volatility percentage point?
4. Why is theta per day not a certain change in the mark?
5. What relationship links $\partial V/\partial t$ and $\partial V/\partial T$?
6. What is an annualized theta from `−73` per day based on 365?
7. What is the standard sign of rho call and rho put?
8. Why should $r=0$ be presented as an assumption?

<details>
<summary>View answer key</summary>

1. The volatility of the $\sigma$ model.
2. `+0,01`.
3. `0,30` per point.
4. Because it isolates time by keeping the other fixed inputs.
5. $\partial V/\partial t=-\partial V/\partial T$.
6. `−0,20` per day.
7. Positive for call, negative for put, under standard BSM.
8. Because an unwrapped rate is not a zero economic observation.

</details>

---

## Essential note — Vega, theta, rho and scale conventions

**Reading time:** 3 minutes
**scope:** Lesson 8.4 to Lesson 8.6

## Essentials

Vega, theta and rho isolate volatility, passage of time and the rate, respectively. Like delta and gamma, they are local: their values change when inputs change.

Vega is $\partial V/\partial\sigma$. Its raw formula corresponds to a volatility change of `1.00`, or 100 percentage points. OptionMesh reports vega per volatility point, so raw vega is multiplied by `0.01` once. A change from `45%` to `46%` is one volatility point. Vega does not measure realized volatility and does not predict the next IV.

Theta is $\partial V/\partial t=-\partial V/\partial T$. Timing time $t$ advances while remaining maturity $T$ decreases. OptionMesh displays theta per day UTC, on a documented calendar convention. Theta negative does not guarantee a decrease in the mark: the spot and the IV can move simultaneously. The exact time of expiration is important, especially in the last day.

Rho is $\partial V/\partial r$. In standard BSM, call rho is generally positive and put rho negative. Like vega, its raw formula uses a `1.00` rate change and must be multiplied by `0.01` for one percentage point. For cryptoassets, the relevant rate may depend on currency, collateral and financing. OptionMesh therefore displays the $r=q=0$ default as an assumption.

In all cases, the scale, model, timing, input source and multiplier are part of the data. A missing value is not zero.

## Mini glossary

- **volatility percentage point**: one percentage point, i.e. `0.01` in decimal;
- **theta daily**: theta converted annually according to the chosen basis;
- **rho**: sensitivity to model rate;
- **carry**: yield or continuous cost represented by $q$;
- **other fixed inputs**: readability of a partial derivative.

## Five review questions

1. What conversion separates vega crude and vega per point?
2. Why do $t$ and $T$ have opposing signs?
3. What daily base does OptionMesh retain for crypto?
4. What signs are expected for rho call and put?
5. Why is a Greek not enough to explain an observed variation?

## Short answers

1. A multiplication by `0,01`.
2. The calendar progresses as the remaining time decreases.
3. A 365-day calendar base with UTC display per day.
4. Positive for call and negative for put in standard BSM.
5. Because several entries can change together and the Greek is local.

## Sources

- Black–Scholes–Merton;
- Hull, first-order Greeks;
- OptionMesh F‑22 F‑24;
- quantitative conventions OptionMesh.

---

# Guided summary — Chapter 8

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

An option displays: delta `0,55`, gamma `0,020`, `0,020`0 `0,30` per point, theta `−0,08` per day and rho `0,12` per point. Three small changes are considered separately: spot `+2`, IV `+1 point`, and then one past day.

- Second order spot effect: $0.55\times2+\tfrac12\times0.020\times2^2=1.14$;
- local IV effect: `+0,30`;
- local time effect: `−0,08`;
- illustrative sum: `+1,36`.

This addition is educational. The Greeks change during the move, cross terms are omitted, and the three changes can interact.

### Question 1

Why are the Greeks called local sensitivities?

### Question 2

What is the difference between delta and gamma?

### Question 3

How to correct the approximation delta with gamma?

### Question 4

What is an vega per point?

### Question 5

Why should not vega OptionMesh be replicated by `0,01`?

### Question 6

What is the difference between $t$ and $T$?

### Question 7

Why does theta negative not impose a decrease in the mark?

### Question 8

What's rho?

### Question 9

Why should `null` not be replaced by zero?

### Question 10

What common statement is false for all Greeks in this chapter?

<details>
<summary>View synthesis answers</summary>

1. They describe a derivative around the current point and change with the entries.
2. Delta is a slope; gamma is the variation of this slope with the spot.
3. Add $\tfrac12\Gamma(\Delta S)^2$ to $\Delta\Delta S$.
4. The local price change for a percentage point of IV.
5. Because this conversion is already included in the displayed convention.
6. $t$ advances with the calendar; $T$ is the remaining time and decreases.
7. The spot, IV, rates and liquidity may change at the same time.
8. Local sensitivity to continuous rate $r$.
9. Because lack of calculation or source is not a zero sensitivity.
10. "This Greek predicts the next movement. None do.

</details>

---

# Final validation grid — Chapter 8

The game is acquired if the learner knows:

- [ ] define partial derivative, slope and curvature;
- [ ] write F‑20 to F‑24;
- [ ] give the unit and scale of each Greek;
- [ ] calculate delta and gamma on a simple example;
- [ ] convert vega and rho per point;
- [ ] convert theta annualized per day;
- [ ] distinguish $t$ from $T$;
- [ ] explain why Greeks should be recalculated;
- [ ] read OptionMesh without confusing `null` with zero;
- [ ] refuse any automatic predictive interpretation.

## Conclusion

Greeks break down the reaction of a theoretical price locally. Their value depends on the model, inputs, units and calculation point. Well read, they make risks more understandable. Badly read, they give a false impression of certainty.
