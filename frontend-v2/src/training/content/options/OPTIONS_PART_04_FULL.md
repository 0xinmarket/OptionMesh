# OptionMesh Academy — Chapter 5: Time, forwards and no-arbitrage

**Course:** Understanding options
**Level:** D1 — Foundations
**Estimated duration:** 1 hour 40 minutes
**Contents:** 6 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

A euro today and a euro paid later are not necessarily equivalent. This time-value difference links spot to forward and imposes relationships among calls, puts and bonds.

These no-arbitrage relationships do not predict the market. They define mathematical consistency under explicit assumptions and prevent a model from producing a value from impossible inputs.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- discount a future amount with a continuous rate;
- calculate a simple theoretical forward;
- distinguish between moneyness spot and forward;
- explain the put-call parity by two equivalent portfolios;
- calculate the European call and put bounds;
- use these bounds as a control before calculating IV;
- explain why an apparent deviation is not automatically exploitable;
- identify the assumptions $r=0$ or $q=0$ used by OptionMesh.

## Prerequisites

- Chapter 3 — payoff, value and moneyness;
- Chapter 4 — quotes, timestamps and settlement prices;
- exponential and logarithm presented with a guided reading.

---

# Lesson 5.1 — Why should a future amount be discounted?

**Duration:** about 16 minutes
**Prerequisites:** Chapter 3
**Formula:** F‑06

## Objectives

At the end of this lesson, you can:

- distinguish present and future values;
- apply continuous discounting;
- maintain the rate and time;
- compare zero, positive and negative rates;
- to recognize a rate assumption rather than an observed data.

## Short answer

Discounting transforms a future amount into an equivalent amount today under a rate convention. With a positive continuous rate, the present value is lower than the future amount. With a zero rate, they're equal.

The rate used must have a source, maturity, currency and convention. Taking $r=0$ simplifies a calculation but does not describe a universal property of crypto markets.

## Formula sheet F‑06 — Continuous discounting

### Role

Calculate the present value $PV$ of a future amount $FV$.

### Formula

$$
PV=FV e^{-rT}
$$

The inverse relationship is:

$$
FV=PV e^{rT}
$$

### Plain-language reading

The future amount is multiplied by the exponential minus the continuous rate multiplied by time.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $PV$ | Present value | Value Today | Currency |
| $FV$ | Future value | Expiry amount | Same currency |
| $r$ | Continuous rate | Continuously compound annualised rate | Decimal/year |
| $T$ | Time | Duration until payment | Split year |
| $e$ | exponential base | Mathematical Constant | Dimensionless |

### Assumptions

- the same currency for $PV$ and $FV$;
- $r$ applicable on the horizon $T$;
- continuous capitalization;
- constant rate over the interval in the example;
- lack of credit risk or liquidity in the simple relationship.

### Worked example

To receive `1 000 USD` in a year with $r=5\%=0.05$:

$$
PV=1\,000e^{-0.05}\approx951.23\ \text{USD}
$$

### Intuition

At a positive rate, a smaller sum today is growing towards the future amount. At a negative rate, the present calculated value may exceed the future amount.

### Limits

A single rate does not necessarily represent the complete curve, credit risk, financing specific to venue or collateral yield.

## 1. Convert time

With a base of 365 calendar days:

$$
T=\frac{DTE}{365}
$$

For example, `30 days` corresponds to about `0.08219 years`. Mix an annualized rate with an unconverted DTE multiple error.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $FV=1\,000$ USD and $T=1$ year:

| Continuous rate | Calculation | $PV$ |
|---:|---|---:|
| −2 % | $1\,000e^{0.02}$ | USD 1,020.20 |
| 0 % | $1\,000e^0$ | USD 1,000.00 |
| +5 % | $1\,000e^{-0.05}$ | 951.23 USD |

One variable changes at a time. The table does not indicate what rate will be observed.

## In OptionMesh

- a rate provided by a source remains an observation with currency and expiry;
- where rate/carry is not available, some calculations use $r=q=0$ as a documented assumption;
- DTE is converted into a fraction of a year before the formulae;
- The interface displays percentage rates, equations use decimals;
- an assumption is never presented as data from venue.

## Common mistakes

### Introduce `5` instead of `0,05`

The interface can display `5 %`, but the formula uses the decimal `0,05`.

### Use 30 as $T$

With an annualized rate, you have to convert days into years.

### Mix simple and continuous capitalization

The formulas differ. The convention must be stated.

### Saying that $r=0$ is always accurate in crypto

It is often a modelling simplification, not a directly observed market fact.

## What this lesson does not establish

F‑06 does not select the right rate and does not measure the risk of an issuer. It applies a convention to already defined entries.

## Check your understanding

### Question 1

Calculate $PV$ from `500 USD` in a year with $r=0$.

### Question 2

With $r=10\%$, is $PV$ higher or lower than `500 USD`?

### Question 3

Convert 90 DTE to 365.

### Question 4

Why should we know the currency of the rate?

<details>
<summary>View explained answers</summary>

1. `500 USD`.
2. Lower: $500e^{-0.10}\approx452.42$ USD.
3. $90/365\approx0.24658$ year.
4. Rates and financing may differ according to currency; a USD rate does not apply silently to any asset.

</details>

## Key takeaway

- discounting means comparing two dates.
- F‑06 uses a continuous decimal rate and one time per year.
- Positive, zero and negative rates produce different relationships.
- $r=0$ is an assumption when no data are provided.
- Source, currency and time horizon of the rate must be visible.

## Sources

- Hull, time value of money;
- continuous capitalization agreements;
- Catalogue F‑06;
- rate assumptions OptionMesh.

## Add to my notes

Recalculate three amounts while stating currency, horizon, day-count basis and rate convention.

---

# Lesson 5.2 — How do spot, rates, carry and forwards relate?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 5.1
**Formula:** F‑07

## Objectives

At the end of this lesson, you can:

- distinguish spot and forward;
- calculate a simple theoretical forward;
- explain the roles of $r$, $q$ and $T$;
- modify one entry at a time;
- Distinguish observed carry from the carry implied by the forward model.

## Short answer

The forward $F_{0,T}$ is a reference price for a delivery or future horizon. In the simple continuous model, it links the spot to the financing cost $r$, the yield/carry $q$ and the time $T$.

If $r>q$, the theoretical forward exceeds the spot. If $r<q$, it is below. This relationship depends on the conventions chosen.

## Formula sheet F‑07 — Theoretical forward price

### Role

Link the spot to the maturity forward $T$ under a continuous port cost model.

### Formula

$$
F_{0,T}=S_0e^{(r-q)T}
$$

### Plain-language reading

The spot is multiplied by continuous growth based on the difference between funding rates and return/carry.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $F_{0,T}$ | Forward | Reference price for expiry $T$ | Currency vian underlying |
| $S_0$ | Spot | Current price of underlying | Same unit |
| $r$ | Rate of funding | Annualized continuous rate | Decimal/year |
| $q$ | Performance/carry | Continuous or opposite cost | Decimal/year |
| $T$ | Maturity | Time remaining | Year |

### Assumptions

- continuous financing and carry, constant on the horizon;
- lack of friction and obstacles to replication;
- the same currency, underlying and expiry;
- spot and temporally consistent rates;
- definition of $q$ documented for the relevant market.

### Worked example

With $S_0=100$, $r=5\%$, $q=2\%$ and $T=0.5$:

$$
F_{0,T}=100e^{(0.05-0.02)0.5}\approx101.51
$$

### Intuition

The forward transports the spot to the expiration by adding funding and cutting off the return/carry received during economic detention.

### Limits

An observed crypto forward may include specific funding, collateral constraints, supply/demand, risk of venue and segmentation that the simple model does not capture.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $S_0=100$ and $T=0.5$:

| $r$ | $q$ | Forward | Spot relationship |
|---:|---:|---:|---|
| 0 % | 0 % | 100,00 | Equal |
| 5 % | 2 % | 101,51 | Above |
| 2 % | 5 % | 98,51 | Below |

If it doubles $T$ keeping $r-q$, the compound deviation also changes.

## 1. Market forward and implicit forward

A forward may come from:

- a future/forwards market;
- a carry model;
- call-put parity;
- a methodology of venue.

These sources must be named. Two forwards built differently are not automatically contradictory.

## In OptionMesh

- volatility views use a forward according to their methodology;
- ATM and log-moneyness depend on the chosen reference;
- VI30 extracts a forward from prices call/put according to the method;
- a calculated local forward does not silently replace a value of venue;
- if $r=q=0$, the simple forward equals the spot by assumption.

## Common mistakes

### Forward consolidation and forecasting

Forward is a no-arbitrage or market price, not necessarily the subjective expectation of the future spot.

### Mix percentages and decimals

`5 %` becomes `0,05`.

### Use undefined carry

The role of $q$ depends on the underlying and the Convention.

### Compare different maturity

Each forward carries an exact expiry.

## What this lesson does not establish

F‑07 does not predict $S_T$ and does not guarantee that an observed forward will follow exactly the simple model.

## Check your understanding

### Question 1

With $S_0=200$, $r=q$, what is the theoretical forward?

### Question 2

If $r>q$, on which side of the spot is it located in F‑07?

### Question 3

Why can the forward differ from an average forecast?

### Question 4

Name two possible sources of a forward in OptionMesh.

<details>
<summary>View explained answers</summary>

1. `200`, regardless of $T$, because $r-q=0$.
2. Above the spot.
3. It reflects a financing/carry relationship or a market price, not a single subjective belief.
4. For example, carry model, call-put parity, future market or venue methodology.

</details>

## Key takeaway

- Forward and spot have two different dates.
- F‑07 depends on $r-q$ and $T$.
- A forward is not a definite forecast.
- Its source and expiry must be displayed.
- The moneyness and surface depend on this reference.

## Sources

- Hull, port cost and forwards;
- Catalogue F‑07;
- forward methodologies OptionMesh and VI30.

## Add to my notes

Calculate three forwards by changing only $r$, then only $q$, then only $T$.

---

# Lesson 5.3 — Spot or forward: which should define moneyness?

**Duration:** about 15 minutes
**Prerequisites:** Lesson 3.5 and Lesson 5.2
**Formulas:** F‑05 and F‑07

## Objectives

At the end of this lesson, you can:

- choose a spot- or forward-based convention according to the question;
- explain a different ATM forward from ATM spot;
- calculate log-moneyness on a chain;
- compare expiries without mixing axes;
- justify the convention used.

## Short answer

The moneyness spot describes the strike's position in relation to the current price. The moneyness forward compares the strike to the reference of the same expiry.

For immediate contractual reading, the spot is natural. To compare smiles or maturities, the forward aligns better the horizon. The important thing is to name the convention and not mix it.

## 1. Two different questions

| Question | Natural reference |
|---|---|
| What is the current intrinsic spot? | $S_0$ |
| Which strike is close to the center of expiry? | $F_{0,T}$ |
| How do I compare two smiles? | Standard axis, often $K/F$ or delta |
| What payoff if the settlement took place now? | Spot, as an explicit scenario |

## 2. Background

$$
m=\frac{S_0}{K}
\qquad
k=\ln\left(\frac{K}{F_{0,T}}\right)
$$

Both measures are dimensionless, but use different references.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

With $S_0=100$ and $F_{0,T}=105$:

| Strike | $S_0/K$ | $\ln(K/F)$ | Play spot call | Reading forward |
|---:|---:|---:|---|---|
| 95 | 1,0526 | −0,1001 | ITM | Under the forward |
| 100 | 1,0000 | −0,0488 | ATM spot | Under the forward |
| 105 | 0,9524 | 0,0000 | OTM spot | ATM forward |
| 110 | 0,9091 | +0,0465 | OTM spot | Over the Forward |

Both the `100` strike and the `105` strike can be called ATM if the convention is not specified, thus creating avoidable ambiguity.

## 3. Compare two expiries

If the 30-day forward is `102` and the forward 180 days `108`, compare the same raw strike to the two expiries mix two different centers. $K/F$ or $\ln(K/F)$ puts each strike in relation to its own forward.

This does not clear all the differences: liquidity, smile, rates and agreements may still vary.

## In OptionMesh

- Chain options can use the spot for simple intrinsic playback;
- Volatility announces the surface axis and the reference ATM;
- the VI30 ATM selection follows its own forward methodology;
- a fallback spot when the forward is missing must be visible;
- Two curves are superimposed only after control of the axis and expiry.

## Common mistakes

### Mix ATM spot and ATM forward

Both can select different strikes.

### Compare raw strikes when the spot has changed

The economic distance is no longer the same.

### Present $k$ as a probability

It is a logarithmic distance dimensionless.

### Hide a fallback

A substituted reference changes the convention and must be reported.

## What this lesson does not establish

Choosing an axis does not give the future value or direction. It makes comparison defined and reproducible.

## Check your understanding

### Question 1

To calculate an intrinsic spot, what reference do you use?

### Question 2

To focus a maturity smile $T$, which reference is often preferable?

### Question 3

If $K=F$, how much is $k$?

### Question 4

Why do you have to display a fallback from the forward to the spot?

<details>
<summary>View explained answers</summary>

1. $S_0$.
2. The forward $F_{0,T}$ of the same expiration.
3. Zero.
4. Because the definition of ATM and distance changes.

</details>

## Key takeaway

- Spot and forward respond to different horizons.
- ATM must always cite its convention.
- The log-moneyness center axis on the forward.
- Normalizing helps comparison without making contracts identical.
- Any fallback is visible.

## Sources

- Hull and Gatheral, forward moneyness;
- F‑05/F‑07;
- ATM and surfaces OptionMesh.

## Add to my notes

Classify four strikes on the spot, then on the forward, and explain the difference in two sentences.

---

# Chapter 5 review — Block 1: Time and Forward
## Question 1 — Discounting

What is $PV$ if $r=0$?

## Question 2 — Unit

How to convert 30 DTE to $T$ based on 365?

## Question 3 — Forward

What is F‑07 if $r=q$?

## Question 4 — Sign

If $r<q$, is the simple forward above or under the spot?

## Question 5 — ATM

With `100` and forward `105`, which strikes are ATM spot and ATM forward?

## Question 6 — Log-moneyness

What does $k<0$ mean?

## Question 7 — Assumption

Why should $r=q=0$ be displayed?

## Question 8 — Conclusion impossible

Does the forward necessarily predict the final spot?

<details>
<summary>View full answer</summary>

1. $PV=FV$.
2. $T=30/365\approx0.08219$.
3. $F=S_0$.
4. Under the spot.
5. `100` is ATM spot; `105` ATM forward.
6. The strike is under the forward in the $k=\ln(K/F)$ convention.
7. Because it is a calculation convention in the absence of entry, not a universal observation.
8. No. It is a contractual price relationship derived under stated no-arbitrage assumptions.

</details>

## Control criterion

The chapter is included with at least 6/8, correct units and a clear distinction between spot, forward and forecast.

---

## Essential note — Discounting, carry and forwards

**Reading time:** 3-4 minutes
**Scope:** Lessons 5.1–5.4

## The objective in one sentence

Compare values across two dates and choose a moneyness reference appropriate for the expiry.

## Essential concepts

1. Discounting turns a future amount into present value.
2. The annualized rate and time in years must use consistent conventions.
3. F‑07 transports the spot at $r-q$.
4. A forward is not a definite forecast.
5. Spot moneyness and forward moneyness answer two questions.
6. $k=0$ when strike and forward are equal.
7. $r=q=0$ is an assumption if rates are not provided.
8. Source, currency, horizon and fallback remain visible.

## Terms to know

| Term | Short definition |
|---|---|
| Discounting | Conversion from future to present value |
| Continuous rate | Rate used in an exponential |
| Carry | Return or cost associated with carry |
| Forward | Price reference for an expiry |
| ATM forward | Strike close to the forward |

## The formulae to be used

$$PV=FVe^{-rT}$$

$$F_{0,T}=S_0e^{(r-q)T}$$

$$k=\ln(K/F_{0,T})$$

## The mini example

$S_0=100$, $r=5\%$, $q=2\%$, $T=0.5$, $F\approx101.51$.

## In OptionMesh

- **Modules:** Volatility, surfaces and VI30;
- **Entries:** spot, forward, rate, carry, expiry;
- **To be verified:** source, unit, expiry and assumptions $r/q$.

## Three common mistakes

1. Use `5` for `5 %` → enter `0,05`.
2. Call forward forecast → distinguish price and belief.
3. Mix ATM spot/forward → name the axis.

## What this chapter does not establish

It does not provide $S_T$ and does not prove that a simple model captures all crypto costs.

## Quick review

1. What does F‑06 calculate?
2. What does F‑07 calculate?
3. What does $r>q$ mean in the simple model?
4. When $k=0$?
5. Why view $r=q=0$?

<details>
<summary>View answers</summary>

1. The present value of a future amount.
2. A mature theoretical forward $T$.
3. The forward is above the spot.
4. When $K=F$.
5. To identify a calculation assumption.

</details>

## Chapter sources

- Hull and Gatheral;
- F‑05 at F‑07;
- methodologies OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Lesson 5.4 — What does put-call parity show?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 5
**Formula:** F‑08

## Objectives

At the end of this lesson, you can:

- explain parity by two identical payoff portfolios;
- calculate the missing price from call or from put;
- extract an implicit call-put forward;
- check units, expiry and style;
- distinguish a theoretical gap from a genuinely executable opportunity.

## Short answer

For European options with the same strike and expiry, the call, put, prepaid forward and bond cannot be valued independently under no-arbitrage assumptions.

Parity follows from identical terminal payoffs. However, an observed deviation may arise from unsynchronized quotes, spreads, costs or differing conventions before it represents anything executable.

## Formula sheet F‑08 — European put-call parity

### Role

Link the prices of call and put to the discounted values of underlying and Strike.

### Formula

$$
C-P=S_0e^{-qT}-Ke^{-rT}
$$

Portfolio form:

$$
C+Ke^{-rT}=P+S_0e^{-qT}
$$

### Plain-language reading

Call plus present value of strike equals put plus prepaid value of underlying, under the assumptions given.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $C$ | call | Currency per unit | Observed or model |
| $P$ | put | Same unit | Observed or model |
| $S_0$ | Spot | Currency vian underlying | Observed |
| $K$ | Strike | Same currency | Contract |
| $r,q$ | Continuous rates and carry | Decimal/year | Observed or assumed |
| $T$ | Maturity | Year | Calculated |

### Assumptions

- European options, including underlying, strike, expiry and settlement;
- shares comparable to the same timestamp;
- lack of friction, costs and replication constraints;
- consistent rate/carry;
- linear contracts and aligned multipliers.

### Worked example

With $S_0=100$, $K=105$, $T=0.5$, $r=4\%$, $q=1\%$:

$$
S_0e^{-qT}\approx99.5012
\qquad
Ke^{-rT}\approx102.9209
$$

Therefore:

$$
C-P\approx-3.4196
$$

If $C=7$, the coherent put in this model is:

$$
P=7+3.4196=10.4196
$$

### Intuition

At expiry, both portfolios produce the same result in each state $S_T<K$, $S_T=K$ or $S_T>K$. They must therefore share a value today under no-arbitrage.

### Limits

Accurate parity requires synchronized inputs and truly comparable instruments. Bid/ask, fresh, collateral, different styles or indices create a practical gap band.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

At expiry, compare `call + K` and `put + underlying` without discounting in the payoff table:

| $S_T$ | Call + K | Put + $S_T$ | Equality |
|---:|---:|---:|---|
| 80 | 0 + 105 = 105 | 25 + 80 = 105 | Yes |
| 105 | 0 + 105 = 105 | 0 + 105 = 105 | Yes |
| 130 | 25 + 105 = 130 | 0 + 130 = 130 | Yes |

Discounting to today brings back the future components of this reasoning.

## 1. Forward extract of options

Parity can be written:

$$
F_{0,T}=K+e^{rT}(C-P)
$$

In the example, this relationship gives about `101,5113`, consistent with F‑07. This extraction requires a comparable call and put.

## In OptionMesh

- VI30 searches for the strike where call and put are close to extract a forward;
- the quotes used carry even strike, expiry and timing consistent;
- a missing or cross-quote does not produce a reliable forward;
- the multipliers and units of venue are standardized before comparison;
- The parity gap is a diagnosis, not a promise of profit.

## Common mistakes

### Compare two different expiries

Parity requires the same maturity.

### Use a European call and an American put

Rights differ and the simple relationship does not apply as it is.

### Employment of older workers

Unaligned timestamps create an artificial gap.

### Treat every parity gap as an arbitrage opportunity

It is necessary to integrate bid/ask, costs, execution and conventions.

## What this lesson does not establish

A digital gap does not prove a feasible transaction or a certain gain. F‑08 is first and foremost a coherence relationship.

## Check your understanding

### Question 1

What call and put attributes should they share?

### Question 2

If the right-hand member of $C-P$ is `−2` and $C=5$, how much is $P$?

### Question 3

Why are two lasts of different timestamps dangerous?

### Question 4

What does $K+e^{rT}(C-P)$ allow to extract?

<details>
<summary>View explained answers</summary>

1. Underlying, strike, expiry, style, settlement, multiplier and similar conventions.
2. $5-P=-2$, therefore $P=7$.
3. They describe two market states and can create a false gap.
4. An implicit forward call-put under the assumptions of parity.

</details>

## Key takeaway

- F‑08 comes from identical terminal payoffs.
- Call and put must be strictly comparable.
- Parity allows for forward control and extraction.
- Timestamps and spreads matter.
- Theoretical deviation does not mean achievable profit.

## Sources

- Stoll, put-call relationship;
- Hull, no-arbitrage;
- Catalogue F‑08;
- VI30 forward methodology OptionMesh.

## Add to my notes

Build the two portfolios for three values from $S_T$, then list the assumptions needed today.

---

# Lesson 5.5 — What bounds apply to an option price?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 5.4
**Formulas:** F‑09 and F‑10

## Objectives

At the end of this lesson, you can:

- calculate the European call and put bounds;
- explain the lower and upper bounds;
- test a quote with consistent entries;
- distinguish an impossible quote, a crossed quote and missing data;
- return a diagnosis rather than a forced value.

## Short answer

Under simple European assumptions, an option price must remain between a lower and an upper bound. A quote outside this interval must not enter an IV solver.

The bounds depend on style, spot, strike, time, rates and carry. An apparent breach may therefore reveal an invalid input rather than an anomaly in the contract.

## Formula sheet F‑09 — Bounds for a European call

### Role

Define the static interval within which the price of a European call should be under the assumptions announced.

### Formula

$$
\max(S_0e^{-qT}-Ke^{-rT},0)\leq C\leq S_0e^{-qT}
$$

### Plain-language reading

The call is at least the actual positive difference between underlying and strike, and at most the prepaid value of underlying.

## Formula sheet F‑10 — Bounds for a European put

### Role

Define the static interval within which the price of a European put should be under the same assumptions.

### Formula

$$
\max(Ke^{-rT}-S_0e^{-qT},0)\leq P\leq Ke^{-rT}
$$

### Plain-language reading

The put is at least the current positive difference between strike and underlying, and at most the present value of strike.

## Common legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $C,P$ | Price call/put | Currency per unit | quote or model |
| $S_0e^{-qT}$ | Prepaid value of underlying | Same unit | Calculated |
| $Ke^{-rT}$ | Present Strike Value | Same unit | Calculated |
| $r,q,T$ | Rate, carry and maturity | Decimal/year, year | Sourced or assumed inputs |

### Assumptions

- European linear options;
- positive and temporally consistent inputs;
- frictionless markets and static no-arbitrage;
- the same currency and multiplier;
- correctly identified style and settlement.

### Worked example

With entries from the previous lesson:

$$
0\leq C\leq99.5012
$$

$$
3.4196\leq P\leq102.9209
$$

### Intuition

An option cannot cost less than a portfolio that reproduces a minimum value or more than the maximum amount consistent with its entitlement under these assumptions.

### Limits

The bounds do not validate the freshness or executability of a quote. A quote within the bounds can still be stale, crossed, or expressed in the wrong unit.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| quote | Value | Verdict |
|---|---:|---|
| Call A | −1 | Rejection: negative |
| Call B | 7 | Within the bounds |
| Call C | 100 | Rejection: above 99,5012 |
| Put A | 2 | Rejection: under 3.4196 |
| Put B | 10,42 | Within the bounds |
| Put C | 103 | Rejection: above 102.9209 |
| Call D | `—` | Not available, not zero |
| Put D | bid 12, ask 11 | Cross-quote, separate control |

Each rejection retains an explicit reason.

## In OptionMesh

- the bounds checked before calculating IV;
- an out-of-bound quote returns `null` with diagnosis;
- mark IV from venue remains separate from IV from local refused;
- an absent price is never replaced by zero;
- RAW retains the source quote and the reason for exclusion;
- the right multiplier and currency are checked before comparison.

## Common mistakes

### Apply European bounds to an American contract without a note

Style changes rights and certain boundaries.

### Forget the discount factor

The bounds contain $e^{-rT}$ and $e^{-qT}$.

### Declare a "reliable" internal quote

It is only compatible with this control.

### Force closest terminal

This invents a correction and hides the source data.

## What this lesson does not establish

The bounds do not determine the correct price and do not prove the overall quality of a quote. They eliminate certain inconsistencies under stated assumptions.

## Check your understanding

### Question 1

Does a negative premium respect the limits?

### Question 2

With $r=q=0$, what is the upper end of call?

### Question 3

With $r=q=0$, what is the upper end of put?

### Question 4

Can a quote within the bounds be stale?

### Question 5

What does OptionMesh return if the quote is out of bound?

### Question 6

Why do you have to check the style?

<details>
<summary>View explained answers</summary>

1. No.
2. $S_0$.
3. $K$.
4. Yes. The controls are complementary.
5. No valid local result: `null`/not available with reason.
6. The points presented imply a European option.

</details>

## Key takeaway

- F‑09/F‑10 define intervals, not a single price.
- Inputs must be consistent and traceable to their sources.
- A quote within the bounds can still be invalid for another reason.
- An out-of-bounds quote must not be corrected silently.
- The diagnosis accompanies `null`.

## Sources

- Hull, no-arbitrage bounds;
- catalogue F‑09/F‑10;
- conditions of the solver IV OptionMesh.

## Add to my notes

Test four quotes by writing the two bounds, the verdict and the assumptions.

---

# Lesson 5.6 — How do no-arbitrage checks protect IV calculation?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 5.5
**Formulas:** F‑09, F‑10 and introduction F‑19

## Objectives

At the end of this lesson, you can:

- explain why not every quote has a valid IV;
- describe the preconditions of a solver;
- understand the root, interval and monotonicity;
- distinguish data failure from numerical failure;
- accept an unavailable result rather than an artificial number.

## Short answer

IV is the volatility that makes a model price coincide with a quote. If the quote violates the parameters of the model, no permissible volatility can replicate it.

The correct result is then `unavailable`, accompanied by a reason. Forcing a minimum, maximum or fictitious maturity would mask the problem.

## 1. Introduction to F‑19

$$
f(\sigma)=V_{BSM}(\sigma)-V_{market}=0
$$

The solver is looking for a root: a value of $\sigma$ for which the BSM price equals the entry price.

For a standard European option with valid inputs, price generally increases with $\sigma$. This monotonicity helps bracket the root.

## 2. Checks before the solver

1. type, strike and expiry valid;
2. $S_0>0$, $K>0$, $T>0$;
3. positive input price and an uncrossed quote;
4. coherent units and multipliers;
5. prices at F‑09/F‑10;
6. rate/carry defined or assumptions displayed;
7. Allowable volatility interval configured.

## 3. Three families failed

| Failure | Example | Expected result |
|---|---|---|
| Data | ask absent, stale spot | `null` + data reason |
| Contract | expired maturity, incompatible style | `null` + contractual reason |
| Digital | no sign change in the interval | `null` + solver diagnosis |

These categories avoid presenting all failures as "IV at 0%".

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Cases | quote | Monitoring | The solver starts? |
|---|---|---|---|
| A | Call `7`, bounds `[0 ; 99,5012]` | Valid | Yes |
| B | Call `100` | Off high terminal | No |
| C | Bid `12`, ask `11` | Crossing | No for midpoint |
| D | Call `—` | Absent | No |
| E | Call `7`, $T=0$ | Expires | No; calculate payoff, not IV |

Case A may still fail if the $\sigma$ interval is inappropriate or if other inputs are inconsistent. Passing the initial checks does not guarantee convergence.

## 4. Brent — overview

The Brent method combines robust approaches in an interval where the function changes sign. It reduces the interval until it reaches tolerance or declares failure.

The numerical details will be studied in Chapter 7. Here, the essential principle is: **frame, verify, resolve or fail properly**.

## In OptionMesh

- local IV uses a Brent method when preconditions pass;
- the mark IV published by the venue is not overwritten by the local IV;
- an impossible quote returns null and a diagnosis;
- $T$ is not forced to a small positive value after expiry;
- the assumptions $r/q$ and the input price are traceable;
- aggregations do not invent an IV for an invalid line.

## Common mistakes

### Turn null to zero

Zero is a value; null means no valid solution.

### Force $T=1/365$ to expire

This changes the contract and produces an artificial measure.

### Use cross-quote

The midpoint becomes misleading even before the solver.

### Numerical convergence does not guarantee economic validity

A solver can converge even when its inputs are invalid.

## What this lesson does not establish

A computable IV is not necessarily a good estimate of future volatility. It is the model-implied volatility conditional on a price and a set of assumptions.

## Check your understanding

### Question 1

Why does a quote outside the F‑09 bounds not have a valid BSM IV?

### Question 2

What does `null` mean here?

### Question 3

Should the solver start with $T=0$?

### Question 4

Why keep the IV mark from venue if local IV fails?

### Question 5

What three families fail?

<details>
<summary>View explained answers</summary>

1. No eligible MDB prices under these assumptions reach this quote.
2. No valid local solution is available; this is not 0%.
3. No. At expiry, we apply the payoff.
4. These are two different fields of origin; Local failure does not erase published observation.
5. Data, contract and digital.

</details>

## Key takeaway

- IV is a model root.
- The bounds protect the solver.
- Static validity, quote quality and convergence are distinct.
- A clean failure is preferable to an artificial number.
- Mark IV and local IV

## Sources

- Brent, root search method;
- Black–Scholes–Merton;
- F‑09/F‑10/F‑19;
- solver and diagnostics OptionMesh.

## Add to my notes

Create a grid "can/can't start" with the exact reason for five quotes.

---

# Chapter 5 review — Block 2: Parity, bounds and control of IV
## Question 1 — Parity

What does F‑08 demonstrate?

## Question 2 — Comparability

Name four attributes that call and put must share.

## Question 3 — Forward

How much extract $K+e^{rT}(C-P)$?

## Question 4 — Borne call

With $r=q=0$, what are the call bounds?

## Question 5 — Borne put

With $r=q=0$, what are the put bounds?

## Question 6 — Off-limit quote

What should the local calculation return?

## Question 7 — Crossing

Can a cross-quote directly feed a midpoint of IV?

## Question 8 — Interpretation

Does a computable IV predict future volatility?

<details>
<summary>View full answer</summary>

1. Two portfolios of the same terminal payoff have the same value under no-arbitrage.
2. Underlying, strike, expiry, style, settlement, multiplier and consistent timing.
3. An implicit forward call-put.
4. $\max(S_0-K,0)\le C\le S_0$.
5. $\max(K-S_0.0)\le P\le K$.
6. Null/unavailable with diagnosis, without silent correction.
7. No.
8. No. It's a conditional reversal.

</details>

## Control criterion

The chapter is included with at least 6/8, correctly explained parity and justified refusal of invalid entries.

---

## Essential note — Parity, bounds and computable IV

**Reading time:** 3-4 minutes
**Scope:** Lessons 5.5–5.8

## The objective in one sentence

Check the static consistency of a quote before using it in a model.

## Essential concepts

1. The parity links call, put, underlying and updated strike.
2. It also requires consistent economic contracts and timestamps.
3. It allows extracting an implicit forward.
4. F‑09/F‑10 define bounds, not a fair price.
5. An internal quote at the bounds can still be stale or crossed.
6. An out-of-bounds quote does not have a valid local IV under the model.
7. Null is not zero.
8. Mark IV and local IV are two separate fields.

## The formulae to be used

$$C-P=S_0e^{-qT}-Ke^{-rT}$$

$$\max(S_0e^{-qT}-Ke^{-rT},0)\le C\le S_0e^{-qT}$$

$$\max(Ke^{-rT}-S_0e^{-qT},0)\le P\le Ke^{-rT}$$

## The mini example

$S_0=100$, $K=105$, $T=0.5$, $r=4\%$, $q=1\%$: $C-P\approx-3.4196$. If $C=7$, then $P\approx10.4196$.

## In OptionMesh

- **Modules:** VI30, Volatility and local IV;
- **Controls:** comparability, boundaries, cross-quote, maturity and solver;
- **Invalid output:** `null` with a reason;
- **To be checked:** input price, source, timestamp, $r/q$ and style.

## Three common mistakes

1. Call profit parity gap → integrate execution and conventions.
2. Force a quote into the bounds → retain the source value and reject it from the calculation.
3. Replace null with 0% → preserve the absence of a solution.

## What this chapter does not establish

It does not determine the right price and does not convert a computable IV into a forecast.

## Quick review

1. What links F‑08?
2. What are F‑09/F‑10?
3. Why synchronize call and put?
4. When does the solver not start?
5. Why keep two IV?

<details>
<summary>View answers</summary>

1. Call, put, underlying and updated strike.
2. The coherent price interval under European assumptions.
3. To compare the same market state.
4. Missing or invalid input, zero maturity, an out-of-bounds price or a crossed quote.
5. The mark IV is published; local IV is a calculated diagnosis.

</details>

## Chapter sources

- Stoll, Hull, Black–Scholes–Merton and Brent;
- F‑08 at F‑10 and F‑19;
- methodologies OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Guided summary of Chapter 5

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

With $S_0=100$, $K=105$, $T=0.5$, $r=4\%$, $q=1\%$, call `7` and put `7`1:

1. the forward F‑07 is about `101,5113`;
2. parity gives $C-P\approx-3.4196$;
3. the forward extract of the options finds about `101,5113`;
4. call `7` respects `[0 ; 99,5012]`;
5. put `10,4196` respects `[3,4196 ; 102,9209]`;
6. the two quotes can therefore pass the static check, without guarantee of freshness or execution.

## Final part check

### Question 1

What is the forward value if $r=q$?

### Question 2

Why is $K$ updated?

### Question 3

What strike is ATM forward if $F=105$?

### Question 4

What does parity mean?

### Question 5

What is the upper bound of call in the example?

### Question 6

What is the lower end of put?

### Question 7

Is a quote within the bounds necessarily live?

### Question 8

What does a local null IV mean?

### Question 9

Why not force positive maturity?

### Question 10

Is forwards a certainty on $S_T$?

<details>
<summary>View explained answer</summary>

1. It equals the spot in F‑07.
2. To compare today a future payment.
3. `105`.
4. Two identical payoff portfolios must have the same value under assumptions.
5. `99,5012`.
6. `3,4196`.
7. No.
8. No valid local solution, not 0%.
9. This changes the expired contract and produces a measure.
10. No.

</details>

## Validation criterion for Chapter 5

The part is controlled with at least 8/10, the formulas F‑06 at F‑10 correctly read and a proper diagnosis of invalid quotes.

## Transition to Chapter 6

Chapter 6 will build a binomial model: up/down states, risk-neutral probability, discounting, replication and backward induction.

---

# Chapter 5 Editorial Validation Grid

Check: six lessons, two sheets, F‑06 at F‑10, correctly converted rate/time, visible assumptions, no promise of arbitration, preserved null and correspondence with OptionMesh.
