# OptionMesh Academy — Chapter 7: Black–Scholes–Merton and implied volatility

**Course:** Understanding options
**Level:** I1 to A1 — Intermediate with optional academic deepening
**Estimated duration:** 2 hours 7 minutes
**Contents:** 7 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

Black–Scholes–Merton provides a common language for linking price, time, volatility, rates and sensitivities. Its power comes from precise assumptions, not a perfect description of the market.

Implied volatility then inverts this model: the price is known and volatility is the unknown. This inversion is valid only when the data and no-arbitrage bounds admit a solution.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- cite BSM's main assumptions;
- read each term in the PDE without requiring full proof;
- calculate $d_1$, $d_2$ and European call and put prices;
- check these prices with parity;
- define IV as the root of an equation;
- distinguish venue mark IV and local IV;
- explain Brent's bracketing, tolerance and failure modes;
- separate numerical convergence, precision and model risk.

## Prerequisites

- Chapter 5 — discounting, forwards, bounds and parity;
- Chapter 6 — Risk-neutral replication and valuation;
- derivatives presented intuitively; the full derivation remains optional.

---

# Lesson 7.1 — Which assumptions underlie BSM?

**Duration:** about 17 minutes
**Prerequisites:** Chapters 5 and 6
**Formula:** context of F‑18

## Objectives

At the end of this lesson, you can:

- distinguish assumption, consequence and limit;
- cite the assumptions of the standard European model;
- explain what constant volatility simplifies;
- link continuous replication and lack of friction;
- identify the local conventions of OptionMesh.

## Short answer

BSM includes a European option, an underlying with lognormal dynamics, volatility and constant rates in the model, continuous replication and absence of friction.

These assumptions make the calculation possible. They do not describe exactly all crypto options, whose smiles, jumps, costs, collateral and liquidity may vary.

## 1. The main assumptions

| Assumption | What it allows | What it simplifies |
|---|---|---|
| European option | Single terminal condition | No early exercise |
| Continuous price lognormal | Differential calculation and positive price | Real jumps and tails |
| $\sigma$ constant | Single volatility | Smile and surface dynamics |
| $r,q$ constants | Simple discounting | Various curves and funding |
| Market without friction | Theoretical replication | Spreads, fees, impact and constraints |
| Continuous adjustment | Infinitesimal hedging | Discrete rebalancing |
| Access to borrowing and lending | Replicating portfolio | Collateral constraints |

## 2. Assumption and observed entry

The spot can be observed, the strike comes from the contract and the time is calculated. However:

- the volatility used can be assumed or reversed;
- $r$ and $q$ may be supplied or fixed to zero;
- The model itself is a choice.

A precise output does not make assumptions observable.

## 3. Lognormality

In the model, log returns follow a normal diffusion and the asset price remains positive. This structure makes the differential equation and closed-form solution possible.

It does not perfectly capture the jumps, discontinuities, regimes or fat tails observed in cryptoassets.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Classify eight statements:

| Statement | Category |
|---|---|
| The option is European | Contractual assumption of the model |
| $S_0=100$ | Observed entry |
| $r=q=0$ due to lack of source | Assumption OptionMesh |
| The formula produces `10,45` | Calculated result |
| IV varies depending on the strike | Observation incompatible with a single global $\sigma$ |
| The market jumps at night | Limit of continuous dissemination |
| The solver converges | Digital result |
| The price is executable | Conclusion not proven by BSM |

## In OptionMesh

- the local model is identified as `BLACK_SCHOLES_SPOT` when used;
- $r=q=0$ is the default convention if no rate/carry is provided;
- IV is a decimal, the interface displays percentage points;
- non-European options or invalid entries are not silently forced;
- mark, theoretical value and executable price remain three distinct objects.

## Common mistakes

### "A standard assumption is true"

It is useful in a framework, not universal.

### "$\sigma$ constant means IV identical in the market"

The observed smile shows precisely the limit of the constant model.

### "Without friction means observed zero spread"

It's an abstraction of replication.

### "Digital Convergence Validates Model Economy"

It only validates the algorithm on its entries.

## What this lesson does not establish

Knowing the assumptions does not prove the quality of the theoretical price, the future volatility, or the executability of a quote.

## Check your understanding

### Question 1

Why is European style important?

### Question 2

What assumption ignores spreads?

### Question 3

Is the spot an assumption or an observation when it comes from an index?

### Question 4

What does a smile show compared to $\sigma$ constant?

### Question 5

Is $r=q=0$ universal?

<details>
<summary>View explained answers</summary>

1. It sets a terminal condition without early exercise.
2. No friction.
3. A bent observation, even if the index is built.
4. That implied volatility is not constant between contracts.
5. No, it's an assumption when entries are missing.

</details>

## Key takeaway

- BSM is a model under assumptions.
- Observation, convention and result remain separate.
- Constant volatility and continuous diffusion simplify the market.
- Numerical precision does not establish economic accuracy.
- OptionMesh makes its local assumptions visible.

## Sources

- [Black and Scholes (1973), The Pricing of Options and Corporate Liabilities](https://www.journals.uchicago.edu/doi/10.1086/260062);
- [Merton (1973), Theory of Rational Option Pricing](https://www.jstor.org/stable/3003143);
- Hull, BSM assumptions;
- Quantitative Engine Conventions OptionMesh.

## Add to my notes

Match each assumption to what it allows and to an observable limit.

---

# Lesson 7.2 — What does the BSM partial differential equation express?

**Duration:** about 20 minutes
**Prerequisites:** Lesson 6.3 and Lesson 7.1
**Level:** A1 — academic reading, optional diversion
**Formula:** F‑18

## Objectives

At the end of this lesson, you can:

- read the five terms of the PDE;
- link time, delta, gamma and rate;
- explain the role of replication;
- identify the terminal condition;
- separate reading from the equation and complete resolution.

## Short answer

The BSM PDE expresses the balance between time evolution, volatility-related curvature, underlying carry and discounting of the option value.

It is obtained by building a portfolio that locally cancels the risk associated with the random movement of underlying. The terminal condition remains the payoff of the contract.

## Formula sheet F‑18 — BSM partial differential equation

### Role

Define the equation satisfied with the value $V(S,t)$ under BSM assumptions.

### Formula

$$
\begin{aligned}
\frac{\partial V}{\partial t}
&\; + \; \frac{1}{2}\,\sigma^2 S^2\,\frac{\partial^2 V}{\partial S^2} \\[0.9em]
&\; + \; (r-q)\,S\,\frac{\partial V}{\partial S} \\[0.75em]
&\; - \; rV = 0
\end{aligned}
$$

### Plain-language reading

The temporal variation, the curvature-volatility effect, the carry applied to spot sensitivity and the discounting of the value must balance.

### Legend

| Term | Reading | Global unit |
|---|---|---|
| $\partial V/\partial t$ | Change in value per unit of time | Currency/year |
| $\tfrac12\sigma^2S^2\partial^2V/\partial S^2$ | Curvature effect and volatility | Currency/year |
| $(r-q)S\partial V/\partial S$ | carry applied to delta | Currency/year |
| $-rV$ | discounting the value | Currency/year |
| $V(S,t)$ | Option value | Currency |

### Assumptions

- all those of the previous lesson;
- sufficient regular function before expiry;
- local replication continues;
- parameters compatible with the terminal condition;
- coherent time units.

### Terminal condition

For a call:

$$
V(S,T)=\max(S-K,0)
$$

For a put:

$$
V(S,T)=\max(K-S,0)
$$

### Intuition

The delta neutralizes the first-order random component locally. The remaining portfolio must evolve at the risk-free rate under assumptions, which requires the PDE.

### Limits

PDE does not make $\sigma$ future constant in the real world. If assumptions change, the equation or its parameters must be adapted.

## Mathematical demonstration — optional

Condensed reading of the diversion:

1. apply Itô's lemma at $V(S,t)$;
2. form a portfolio $\Pi=V-\Delta S$;
3. select $\Delta=\partial V/\partial S$ to cancel the local random term;
4. impose $d\Pi=r\Pi\,dt$ under no-arbitrage;
5. reorganize the terms to obtain F‑18;
6. resolve with terminal condition F‑01 or F‑02.

This section gives logic, not complete proof of stochastic analysis.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Conceptual color | Term | Question asked |
|---|---|---|
| Time | $V_t$ | What does the passage of time change? |
| Curvature | $\tfrac12\sigma^2S^2V_{SS}$ | How do volatility and gamma interact? |
| Local management | $(r-q)SV_S$ | What is the role of delta and carry? |
| Discounting | $-rV$ | How is value funded? |
| Terminal | $V(S,T)$ | What payoff should be reached? |

## In OptionMesh

- PDE is not displayed as metric;
- it underpins local theoretical prices and Greeks;
- derivatives are presented as sensitivities before they are used for valuation;
- the model and the methodological version accompany the calculated values;
- outputs are not labelled as market observations.

## Common mistakes

### Read each term in a different unit

All must result in a change in value per time.

### Consolidate gamma and volatility

Gamma is a derivative of $V$; $\sigma$ is an entry.

### Forget the terminal condition

The PDE alone does not specify the contract.

### Believing that diversion imposes the real market

It requires consistency in the model.

## What this lesson does not establish

Read F‑18 is not enough to calibrate $\sigma$, measure friction or predict surface dynamics.

## Check your understanding

### Question 1

What term contains gamma?

### Question 2

What term contains delta?

### Question 3

What role does $-rV$ play?

### Question 4

Why does it take a terminal condition?

### Question 5

What choice of $\Delta$ cancels the first-order local risk in the bypass?

<details>
<summary>View explained answers</summary>

1. $\tfrac12\sigma^2S^2V_{SS}$.
2. $(r-q)SV_S$.
3. Value discounting/financing.
4. To identify the payoff of the contract at expiry.
5. $\Delta=\partial V/\partial S$.

</details>

## Key takeaway

- F‑18 balance time, curvature, carry and discounting.
- The replication neutralizes the first-order risk locally.
- The terminal condition defines call or put.
- Each term maintains a coherent unit.
- The PDE remains a result under assumptions.

## Sources

- Black and Scholes (1973);
- Merton (1973);
- Øksendal, stochastic calculation;
- catalogue F‑18.

## Add to my notes

Translate each of the four terms into one sentence and add its unit.

---

# Lesson 7.3 — How should I read $d_1$ and $d_2$?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 7.1
**Formula:** F‑17

## Objectives

At the end of this lesson, you can:

- calculate $d_1$ and $d_2$;
- identify the effect of inputs;
- apply normal CDF $N$;
- explain their roles without a universal probability shortcut;
- Check the units.

## Short answer

$d_1$ and $d_2$ summarize the logarithmic distance to the strike, adjusted for time, rate, carry and volatility. They feed the normal weights of the BSM formulae.

$N(d_1)$ and $N(d_2)$ have precise interpretations according to measure and cash. It is misleading to call them both "real probability."

## Formula sheet F‑17 — Terms $d_1$ and $d_2$

### Role

Build the standardized variables used in F‑15/F‑16.

### Formulas

$$
d_1=\frac{\ln(S_0/K)+(r-q+\tfrac12\sigma^2)T}{\sigma\sqrt T}
$$

$$
d_2=d_1-\sigma\sqrt T
$$

### Plain-language reading

A logarithmic spot/strike distance of carry and variance is normalized and a volatility on the horizon is removed to obtain $d_2$.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $d_1,d_2$ | Standard distances | Dimensionless | Calculated |
| $S_0,K$ | Spot and Strike | Same currency | Observation/contract |
| $r,q$ | Rates and carry | Decimal/year | Source/assumption |
| $\sigma$ | Volatility | Annualized decimal | Entry |
| $T$ | Time | Year | Calculated |
| $N(x)$ | Standard normal CDF | Number in `[0,1]` | Mathematics |

### Assumptions

- $S_0,K,T,\sigma>0$;
- coherent annualised units;
- BSM conventions of Chapter 7;
- logarithm of a ratio dimensionless;
- no detached probabilistic universal interpretation of the model.

### Worked example

With $S_0=K=100$, $T=1$, $r=5\%$, $q=0$, $\sigma=20\%$:

$$
d_1=0.35
\qquad
d_2=0.15
$$

$$
N(d_1)\approx0.636831
\qquad
N(d_2)\approx0.559618
$$

### Intuition

A higher spot usually moves $d_1,d_2$ upwards; a higher strike down. The effect of time or $\sigma$ depends on several terms and is not always a single sign.

### Limits

Reduce $N(d_1)$ to delta or $N(d_2)$ to a "probability" without specifying discount, carry and measure creates misleading shortcuts.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Variant | $d_1$ | $d_2$ | Modified variable |
|---|---:|---:|---|
| Base | 0,3500 | 0,1500 | — |
| $S_0=110$ | 0,8266 | 0,6266 | Spot |
| $K=110$ | −0,1266 | −0,3266 | Strike |
| $T=0.25$ | 0,1750 | 0,0750 | Time |
| $\sigma=40\%$ | 0,3250 | −0,0750 | Volatility |

One variable changes at a time. The last line shows why the effect of $\sigma$ on $d_1$ is not a simple addition.

## In OptionMesh

- $d_1,d_2$ are intermediaries not necessarily displayed;
- they feed prices and local Greeks;
- $\sigma$ is decimal in the calculation;
- DTE is converted into years;
- a missing or invalid input produces a diagnosis rather than an artificial division.

## Common mistakes

### Use logarithm with incompatible units

$S_0/K$ must be a dimensionless ratio.

### Use DTE directly as $T$

We have to convert to a year.

### Enter IV as percentage points

`20` becomes `0,20`.

### Call $N(d_2)$ actual probability without grade

Its interpretation depends on the measurement of the model.

## What this lesson does not establish

$d_1,d_2$ do not predict the spot and do not replace an empirical distribution.

## Check your understanding

### Question 1

Which unit has $d_1,d_2$?

### Question 2

Why should $S_0/K$ be dimensionless?

### Question 3

How do we get $d_2$ from $d_1$?

### Question 4

Where does volatility appear?

### Question 5

Is $N(d_2)$ a subjective probability?

<details>
<summary>View explained answers</summary>

1. None; they are dimensionless.
2. The logarithm applies to a pure ratio.
3. $\sigma\sqrt T$ is removed.
4. In the numerator via $\tfrac12\sigma^2T$ and at the denominator via $\sigma\sqrt T$.
5. No.

</details>

## Key takeaway

- F‑17 normalizes the distance to the strike.
- All inputs use consistent conventions.
- $d_2=d_1-\sigma\sqrt T$.
- $N(d)$ is a model CDF.
- Probabilistic shortcuts require clarification.

## Sources

- Black–Scholes–Merton;
- Hull, interpretation of $d_1,d_2$;
- Catalogue F‑17;
- quantitative conventions OptionMesh.

## Add to my notes

Refresh $d_1,d_2$ by modifying a single entry and explain the observed direction without generalizing.

---

# Lesson 7.4 — How do I calculate the theoretical price of a call and a put?

**Duration:** about 20 minutes
**Prerequisites:** Lesson 7.3
**Formulas:** F‑15, F‑16, F‑17 and F‑08

## Objectives

At the end of this lesson, you can:

- apply closed forms call/put;
- keep up to date and carry;
- check the result with parity;
- distinguish theoretical price, mark and quote;
- identify a missing input.

## Short answer

The closed formulas BSM combine the prepaid underlying and the updated strike, weighted by normal functions of $d_1,d_2$.

The result is a theoretical price under assumptions. It may differ from the mark of venue and executable bid/ask prices.

## Formula sheet F‑15 — Price of a European call

### Role

Calculate the BSM value of a European call.

### Formula

$$
C=S_0e^{-qT}N(d_1)-Ke^{-rT}N(d_2)
$$

## Formula sheet F‑16 — Price of a European put

### Role

Calculate the BSM value of a European put.

### Formula

$$
P=Ke^{-rT}N(-d_2)-S_0e^{-qT}N(-d_1)
$$

### Plain-language reading

The call subtracts an updated strike component from a prepaid underlying component. put presents the inverted components with negative CDF.

### Common legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $C,P$ | Theoretical values | Currency per unit | Calculated |
| $S_0e^{-qT}$ | Underlying prepaid | Same unit | Calculated |
| $Ke^{-rT}$ | Updated Strike | Same unit | Calculated |
| $N(\pm d)$ | Normal weights | Dimensionless | Calculated |

### Assumptions

- all BSM assumptions;
- valid entries and same conventions as F‑17;
- price per unit before multiplier;
- intermediate accuracy retained;
- result not presented as a quote.

### Worked example

With previous entries:

$$
C\approx10.4506\ \text{USD}
$$

$$
P\approx5.5735\ \text{USD}
$$

Parity control with $q=0$:

$$
C-P\approx4.8771
$$

$$
S_0-Ke^{-rT}=100-100e^{-0.05}\approx4.8771
$$

### Intuition

The CDF laid down the economic components, but price remains a function of all inputs. Parity checks consistency call/put.

### Limits

A precise theoretical value does not become official mark, bid, or ask. The observed smile involves different $\sigma$ when the model is reversed contract by contract.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Step | Call | Put |
|---|---:|---:|
| Calculation $d_1,d_2$ | 0,35 ; 0,15 | same entries |
| Theoretical value | 10,4506 | 5,5735 |
| Mark from venue fictitious | 10,70 | 5,80 |
| Fictive quote | 10,20 / 11,10 | 5,40 / 6,20 |

The three price lines have different origins. None should crush others.

## In OptionMesh

- `theo` identifies the local BSM price when calculating;
- mark comes from the venue;
- bid/ask describe the quotes;
- the model and assumptions $r,q$ accompany `theo`;
- parity serves as control;
- a missing input returns `null`, not zero.

## Common mistakes

### Use $N(d)$ as density

$N$ is the CDF; density is $\phi$.

### Forget $e^{-qT}$ or $e^{-rT}$

The components are updated/prepaid.

### Round $d_1,d_2$ too soon

Error spreads in CDFs.

### Call `theo` price available

Only bid/ask are displayed.

## What this lesson does not establish

F‑15/F‑16 does not prove future volatility or the possibility of execution at theoretical price.

## Check your understanding

### Question 1

Which main components contains F‑15?

### Question 2

Why apply parity after calculation?

### Question 3

Do the mark and `theo` have the same origin?

### Question 4

When to apply the multiplier?

### Question 5

What does the calculation return if $T$ is missing?

<details>
<summary>View explained answers</summary>

1. Underlying prepaid weighted by $N(d_1)$ minus updated strike weighted by $N(d_2)$.
2. To check consistency call/put of the same entries.
3. No. Mark is published; `theo` is locally calculated.
4. After the price per unit, according to the contract.
5. No valid local price: null with diagnosis.

</details>

## Key takeaway

- F‑15/F‑16 give European theoretical values.
- F‑17 provides intermediaries.
- Parity controls the result.
- Mark, theoretical value and quote remain separate.
- Units and assumptions accompany the value.

## Sources

- Black and Scholes (1973);
- Merton (1973);
- F‑08 and F‑15 to F‑17;
- BSM engine OptionMesh.

## Add to my notes

Write a separate sheet for `mark`, `theo`, `bid/ask` with origin, timing, unit and usage.

---

# Chapter 7 review — Block 1: Understanding BSM
## Question 1 — Assumption

What does constant volatility mean in the model?

## Question 2 — PDE

What term combines $\sigma$ and gamma?

## Question 3 — Terminal

What condition distinguishes call and put?

## Question 4 — $d_2$

How is it calculated from $d_1$?

## Question 5 — Units

Which unit has $d_1,d_2$?

## Question 6 — Prices

What do F‑15/F‑16 calculate?

## Question 7 — Monitoring

Which formula verifies consistency call/put?

## Question 8 — Interpretation

Is a theoretical price executable by definition?

<details>
<summary>View full answer</summary>

1. A single $\sigma$ input over the horizon in the standard version.
2. $\tfrac12\sigma^2S^2V_{SS}$.
3. The payoff F‑01 or F‑02 to the expiry.
4. $d_2=d_1-\sigma\sqrt T$.
5. None.
6. European theoretical values under BSM.
7. F‑08, put-call parity.
8. No.

</details>

## Control criterion

The chapter includes at least 6/8, a correct reading of F‑18 and a calculation of F‑15/F‑16 whose units are kept.

---

## Essential note — Assumptions, PDE and BSM prices

**Reading time:** 3-4 minutes
**Scope:** Lessons 7.1–7.4

## The objective in one sentence

Read assumptions, intermediaries and BSM prices without confusing model and market.

## Essential concepts

1. BSM assumes European option, continuous diffusion and constant volatility.
2. Replication and absence of friction lead to PDE.
3. F‑18 time balance, gamma-volatility, delta-carry and discounting.
4. F‑01/F‑02 are terminal conditions.
5. F‑17 built $d_1,d_2$ dimensionless.
6. F‑15/F‑16 give call and put theoretical.
7. F‑08 monitors their consistency.
8. Theo, mark and quote have different origins.

## Terms to know

| Term | Short definition |
|---|---|
| PDE | Value-related equation |
| Replication | Portfolio locally reproducing the payoff |
| CDF $N$ | Normal distribution function |
| Theo | Price calculated by model |
| Terminal condition | Payoff imposed on expiry |

## The formulae to be used

$$d_1=\frac{\ln(S_0/K)+(r-q+\frac{1}{2}\sigma^2)T}{\sigma\sqrt T},\quad d_2=d_1-\sigma\sqrt T$$

$$C=S_0e^{-qT}N(d_1)-Ke^{-rT}N(d_2)$$

$$P=Ke^{-rT}N(-d_2)-S_0e^{-qT}N(-d_1)$$

## The mini example

$S_0=K=100$, $T=1$, $r=5\%$, $q=0$, $\sigma=20\%$, $d_1=0.35$, $d_2=0.15$, $C=10.4506$, $P=5.5735$,

## In OptionMesh

- **Releases:** local theo and Greeks;
- **Model:** BLACK SCHOLES SPOT;
- **Default assumption:** $r=q=0$ if absent;
- **To be verified:** source, unit, model and data status.

## Three common mistakes

1. Call observation assumption → separate the statuses.
2. Enter IV `20` in the formula → use `0,20`.
3. Call theoretical price → compare with bid/ask.

## What this chapter does not establish

It does not guarantee constant real volatility or execution at theoretical price.

## Quick review

1. What are three BSM assumptions?
2. What links F‑18?
3. What does F‑17 calculate?
4. What do F‑15/F‑16 calculate?
5. How to check call/put?

<details>
<summary>View answers</summary>

1. For example European option, $\sigma$ constant, market without friction.
2. Time, curvature-volatility, delta-carry and discounting.
3. $d_1,d_2$.
4. European theoretical prices.
5. With parity F‑08.

</details>

## Chapter sources

- Black–Scholes, Merton and Hull;
- F‑15 at F‑18;
- OptionMesh engine;
- version 0.1 verified on September 1, 2026.

---

# Lesson 7.5 — Why is IV inferred from the option price?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 7
**Formula:** F‑19 with F‑15/F‑16

## Objectives

At the end of this lesson, you can:

- identify the unknown variable in an inversion of IV;
- write the root equation;
- distinguish IV, realized volatility and forecasts;
- convert percentage points and decimal;
- explain the main causes of unavailability.

## Short answer

In direct BSM, $\sigma$ is provided to obtain a price. The inversion provides a market price and looks for $\sigma$ which reproduces this price.

IV is therefore an implicit model parameter inferred from a quote. It is not directly observed and does not guarantee future realized volatility.

## Formula sheet F‑19 — Inversion of implied volatility

### Role

Define the volatility that cancels the gap between BSM and input prices.

### Formula

$$
f(\sigma)=V_{BSM}(\sigma)-V_{market}=0
$$

### Plain-language reading

We are looking for the volatility for which the price calculated by BSM becomes equal to the price chosen in the market.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $f(\sigma)$ | Price differential | Currency | Calculated |
| $V_{BSM}$ | Theoretical price at $\sigma$ | Currency per unit | Calculated |
| $V_{market}$ | Selected entry price | Same unit | Mid, mark or sourcing print |
| $\sigma$ | IV searched | Annualized decimal | Calculated solution |

### Assumptions

- BSM model and European option;
- valid entry price and at F‑09/F‑10;
- $S_0,K,T,r,q$ valid and consistent;
- increasing BSM price with $\sigma$ in the standard case;
- an explicit annualization convention.

### Worked example

For $S_0=K=100$, $T=1$, $r=5\%$, $q=0$ and call observed at `10,4506`:

| $\sigma$ | BSM prices | $f(\sigma)$ approximate |
|---:|---:|---:|
| 10 % | 6,8050 | −3,6456 |
| 20 % | 10,4506 | 0,0000 |
| 30 % | 14,2313 | +3,7807 |
| 40 % | 18,0230 | +7,5724 |

IV of this example is `20 %`, i.e. $\sigma=0.20$ in the formulae.

### Intuition

A higher premium, all other fixed inputs, usually requires higher BSM volatility to be replicated.

### Limits

IV depends on the input price, model, expiry, rates and conventions. Mid IV, mark IV and trade IV may differ without any one being universally "true".

## 1. What price to reverse?

| Entry | Reading |
|---|---|
| Mid | IV |
| Mark | IV consistent with a reference from venue |
| Print | IV at the price of a specific transaction |
| Bid/ask | Possible range of IV if both sides are valid |

The name of the IV must keep the origin of the price.

## 2. Annualization

An IV `45 %` means an annualized volatility of `0,45` in the equation. It does not mean that underlying will move 45% over the remaining period.

Conversion to a horizon depends on a time root convention, the limits of which will be studied in Chapter 10.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

All entries are fixed except $\sigma$, and the `sigma → price` curve is constructed. The market price line cuts the curve to `20 %`.

Text Alternative: Price increases from `6,8050` to `18,0230` when $\sigma$ increases from 10% to 40%. The target `10,4506` is reached at 20%.

## In OptionMesh

- mark IV published remains an observation of venue;
- local IV is a calculated BSM diagnosis;
- The interface displays percentage points;
- the entry price and its timestamps are traceable;
- an impossible, absent or expired quote produced null;
- a local IV does not silently replace the mark IV.

## Common mistakes

### Call IV future volatility

It is a model price reversal.

### Mix 45 and 0.45

Display and formula use two scales.

### Forget the entry price

An IV without mid, mark or print is incomplete.

### Compare two IV values with different maturities or conventions

The annualization base and entries must be aligned.

## What this lesson does not establish

F‑19 does not predict realized volatility and does not explain why the market assigns this price.

## Check your understanding

### Question 1

What variable is F‑19 looking for?

### Question 2

What does $V_{market}$ represent?

### Question 3

Does an IV display `35` enter as 35 or 0.35?

### Question 4

Why can mid IV and mark IV differ?

### Question 5

Does IV equal future realized volatility?

<details>
<summary>View explained answers</summary>

1. $\sigma$.
2. The price chosen for inversion.
3. `0,35`.
4. They start from prices built differently.
5. No.

</details>

## Key takeaway

- IV reverses a price through BSM.
- Its origin depends on the price chosen.
- Percentage displayed and decimal formula differ.
- A solution requires valid inputs and no-arbitrage bounds.
- IV is neither direction nor future certainty.

## Sources

- Black–Scholes–Merton;
- Hull, implied volatility;
- Catalogue F‑19;
- methodology IV OptionMesh.

## Add to my notes

Define four possible IV values — bid, ask, mid and mark — and state the input price used for each.

---

# Lesson 7.6 — How does a solver like Brent find IV?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 7.5 and Lesson 5.6
**Formulas:** F‑19 and F‑09/F‑10

## Objectives

At the end of this lesson, you can:

- explain interval, sign change and tolerance;
- describe the Brent principle without coder;
- distinguish between convergence and validity of data;
- recognize states of failure;
- explain why null is a correct output.

## Short answer

Brent searches for a root in an interval where $f(\sigma)$ changes its sign. The method combines robustness of a frame and numerical accelerations, then stops when the error becomes less than a tolerance.

If no root is bracketed or the data is invalid, the solver must fail properly.

## 1. Frame root

For $[\sigma_{min},\sigma_{max}]$, check:

$$
f(\sigma_{min})\times f(\sigma_{max})\le0
$$

A sign change indicates that a root is bracketed for a continuous function. If the two signs are identical, the interval does not prove the existence of a root.

## 2. Tolerances

Two common criteria:

- price error $|f(\sigma)|$ sufficiently small;
- width of the range of $\sigma$ sufficiently small.

Tolerance shall be documented. Showing many decimals beyond this precision creates false accuracy.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Target: `10,4506` for call of the previous lesson.

| Candidate | $f(\sigma)$ | Conceptual decision |
|---:|---:|---|
| 10 % | −3,6456 | Model price too low |
| 40 % | +7,5724 | bracketed root between 10% and 40% |
| 30 % | +3,7807 | Reduce to the bottom |
| 20 % | ≈ 0 | Tolerance convergence |

This sequence is an educational illustration of interval reduction, not the exact diary of all Brent's internal operations.

## 3. Why Brent rather than an inverse formula

BSM does not provide simple insulating algebraic expression $\sigma$. A numerical method is needed.

Brent's method is useful because it:

- maintain a framework;
- does not always require a derivative like Newton;
- combines several steps depending on the situation;
- provides a controllable failure state.

## 4. Final States

| State | Meaning |
|---|---|
| Converged | Root within tolerance |
| Invalid input | Price, spot, strike or invalid time |
| Out of bounds | Price excluding F‑09/F‑10 |
| Not bracketed | No sign change in the interval |
| Max iterations | Tolerance not affected in time |

These states are more informative than an IV forced to 0% or 500 %.

## 5. Convergence is not validated

A solver can converge on:

- an ancient last;
- a bad multiplier;
- an unsynchronized spot;
- an option with a poorly identified style.

Convergence proves only that a numerical root satisfying the tolerance exists for the given inputs.

## In OptionMesh

- local IV uses Brent with documented ranges and tolerances;
- static checks before the solver;
- The failure state and reason accompany null;
- no artificial maturity is injected;
- mark IV remains available as a separate observation;
- rounding occurs after convergence.

## Common mistakes

### Increase the interval indefinitely

This may mask an invalid quote rather than correct it.

### Consolidate price tolerance and d-IV

They carry different units.

### Force last iteration as result

Without convergence, the status must remain a failure.

### Believe that a root validates timestamps

The quality of the entries is a separate control.

## What this lesson does not establish

Brent does not choose the right market price and does not validate BSM. It solves a well-positioned equation.

## Check your understanding

### Question 1

Why are we looking for a change of sign?

### Question 2

What does $|f(\sigma)|$ measure?

### Question 3

What does `not bracketed` mean?

### Question 4

Does convergence prove the freshness of the price?

### Question 5

Why is null better than a forced IV?

<details>
<summary>View explained answers</summary>

1. To frame a root of a continuous function.
2. Model-market price differential.
3. The chosen interval does not contain any demonstrated sign change.
4. No.
5. It preserves the information that no valid solution has been obtained.

</details>

## Key takeaway

- Brent resolves F‑19 in an interval.
- Change of sign, tolerance and status are essential.
- The bounds and data are checked before the solver.
- Numerical convergence does not validate the market data.
- An explicit failure is a correct exit.

## Sources

- Brent (1973), *Algorithms for Minimization without Derivatives*;
- Press et al., numerical methods;
- F‑09/F‑10/F‑19;
- OptionMesh.

## Add to my notes

Draw a volatility interval, place two signs, one root and three distinct causes of failure.

---

# Lesson 7.7 — Venue mark IV or local IV: why might they differ?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 7.5
**Formula:** F‑19

## Objectives

At the end of this lesson, you can:

- distinguish a mark IV published from a locally recalculated IV.
- compare their entry prices and conventions;
- diagnose a deviation without premature error;
- keep both values with their source;
- check units, model, forward and timestamp.

## Short answer

Mark IV is data published by a venue under its mark methodology. Local IV is calculated by OptionMesh from an explicit source price, model and set of inputs.

Two values may differ without necessarily being at fault. They are comparable only after price, time, forward, rates, model and unit alignment.

## 1. Two chains of origin

### Mark IV from venue

```text
venue mark methodology
→ venue parameters and conventions
→ published mark IV
```

### local IV OptionMesh

```text
selected price: bid, ask, midpoint or mark
→ local spot/forward, strike, T, r, q and model
→ inversion F‑19
→ local IV with diagnostics
```

The second value must never overwrite the first: their difference is methodological information.

## 2. Comparison grid

Before comparing, check:

1. same contract and even exact expiry;
2. identical source price;
3. spot, index or forward identical;
4. same rates and carry;
5. same model and style of option;
6. same timestamp or freshness tolerance;
7. percentage displayed against formula decimal;
8. rounding and solver tolerance.

A residual deviation after these checks can then be studied properly.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Call with $S=K=100$, $T=0.5$, $r=q=0$.

| Price used | Origin | IV obtained |
|---:|---|---:|
| 12,6409 | local midpoint | 45,00 % |
| 12,9194 | mark of venue | 46,00 % |

Both inversions are consistent with BSM. The one-point IV difference here comes only from the different input prices.

If OptionMesh mistakenly used `46` instead of `0,46` in F‑19, the deviation would no longer be methodological but a unit error. The provenance makes it possible to distinguish the two situations.

## In OptionMesh

- `mark_iv_source` retains the value published by the venue;
- `local_iv` retains source price, model, input and diagnostic;
- no value does crush the other;
- The interface displays the volatility gap;
- `null` local means inversion impossible, not IV null;
- source and timestamp remain accessible in the tooltip or contract form.

## Common mistakes

### "Two different IV prove an error"

They can be from different prices, forwards or conventions.

### "Mark IV is a physical observation of volatility"

It remains a methodological output published by the venue.

### "L的local IV is more true"

It is only more transparent about the local conventions used.

### "A difference of 1 % relative"

Switching from `45 %` to `46 %` adds one point, about `2,22 %` relative to the initial level.

## What this lesson does not establish

The difference between two IV does not allow predicting which will converge, future realized volatility or executable price.

## Check your understanding

### Question 1

What difference in origin separates mark IV and local IV?

### Question 2

Name four entries to align before comparison.

### Question 3

What does a local IV mean?

<details>
<summary>View answers</summary>

1. The first is based on the methodology published by the venue; the second of a documented local inversion.
2. Source price, spot/forward, time, rate/carry, model, timestamp or unit.
3. Inversion did not produce a valid solution with the selected data; it is not equal to zero.

</details>

## Key takeaway

- mark IV and local IV serve different methodological purposes;
- their comparison requires aligned entries;
- both values and their source must be kept;
- a descriptive deviation is neither signal nor forecast.

## Sources

- Mark documentation of venues;
- Black–Scholes–Merton and F‑19;
- quantitative conventions OptionMesh.

## Add to my notes

Create a comparison table with source price, model, forward rate, time, unit and timing.

---

# Chapter 7 review — Block 2: IV and solver
## Question 1 — Unknown

What variable is resolved in F‑19?

## Question 2 — Entry

Why should we name mid, mark or print?

## Question 3 — Scale

How to convert IV displayed `60`?

## Question 4 — Terminals

What to do about a price outside F‑09/F‑10?

## Question 5 — Bracketing

What sign of the product of the endpoint values indicates a change of sign?

## Question 6 — Tolerance

What two mistakes can we monitor?

## Question 7 — Convergence

What does convergence prove?

## Question 8 — Null

Does `null` mean 0%?

<details>
<summary>View full answer</summary>

1. $\sigma$.
2. IV depends on the reverse price.
3. `0,60` in the formula.
4. Refuse inversion and return a diagnosis.
5. A product equal to or less than zero.
6. Price error and range width in IV.
7. That a digital root satisfies the tolerance for these entries.
8. No.

</details>

## Control criterion

The chapter is included with at least 6/8, an exact definition of the IV and a specific explanation of the Brent states.

---

## Essential note — IV inversion, bounds and Brent

**Reading time:** 3-4 minutes
**Scope:** Lessons 7.5–7.7

## The objective in one sentence

Understand how a valid quote becomes a local IV or a failed diagnosis.

## Essential concepts

1. F‑19 reverses the BSM price to search for $\sigma$.
2. IV depends on mid, mark, bid, Ask or print chosen.
3. IV is annualised and enters decimal form.
4. F‑09/F‑10 filter impossible prices under assumptions.
5. Brent requires a root interval.
6. Tolerances relate to price and/or volatility.
7. Convergence does not validate data.
8. Null and 0% are never equivalent.
9. Mark IV and local IV retain distinct provenance.

## Terms to know

| Term | Short definition |
|---|---|
| IV | Reverse volatility since price |
| Root | Value where $f(\sigma)=0$ |
| Bracketing | Interval containing a sign change |
| Tolerance | Maximum accepted error |
| Brent | Robust bracketed numerical method |

## The formula to be used

$$f(\sigma)=V_{BSM}(\sigma)-V_{market}=0$$

## The mini example

Target price `10,4506`: BSM is worth `6,8050` at 10%, `10,4506` at 20% and `14,2313` at 30%. The rate of change is 20%.

## In OptionMesh

- ** Fields:** mark IV published and local IV;
- **Method:** Brent after checks;
- **Scale:** percentage points displayed;
- **Failure:** null with reason;
- **To be checked:** entry price, timing, model, $r/q$ and interval.

## Three common mistakes

1. Call IV forecast → price reversal.
2. Force a root → keep failure.
3. Crushing mark IV → keep both sources.

## What this chapter does not establish

It does not predict realized volatility and cannot choose the most representative source price without a methodology.

## Quick review

1. What does F‑19 resolve?
2. Why are the bounds checked before running Brent?
3. What does a change of sign mean?
4. What does convergence prove?
5. Why isn't null zero?

<details>
<summary>View answers</summary>

1. The volatility that reproduces the price.
2. To exclude prices without an eligible solution.
3. A root is bracketed if the function is continuous.
4. The numerical error is within the tolerance for entries.
5. Null means no valid solution; zero is a value.

</details>

## Chapter sources

- Black–Scholes–Merton, Hull and Brent;
- F‑09/F‑10/F‑19;
- solver OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Guided summary of Chapter 7

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $S_0=K=100$, $T=1$, $r=5\%$, $q=0$, and call at `10,4506`:

1. BSM assumptions are reported;
2. F‑17 gives $d_1=0.35$, $d_2=0.15$ with $\sigma=20\%$;
3. F‑15 gives `10,4506` and F‑16 `5,5735`;
4. F‑08 confirms parity;
5. F‑19 is available at $\sigma=20\%$ from call;
6. Brent is run only after the inputs and bounds have been validated.

## Final part check

### Question 1

Why is BSM a model and not an exact description?

### Question 2

What does the PDE link?

### Question 3

What is the terminal condition of a call?

### Question 4

What do $d_1,d_2$ calculate?

### Question 5

What is the difference between theo and mark?

### Question 6

What is IV?

### Question 7

Why check the bounds?

### Question 8

What's Brent doing?

### Question 9

What does convergence mean?

### Question 10

Is IV a future direction or certainty?

<details>
<summary>View explained answer</summary>

1. It depends on simplifying assumptions.
2. Time, curvature-volatility, delta-carry and discounting.
3. $\max(S_T-K,0)$.
4. Standard distances used by prices and Greeks.
5. Theo is locally calculated; mark is published by the venue.
6. BSM volatility that reproduces a given price.
7. To exclude prices without an eligible solution.
8. It searches numerically for a bracketed root.
9. The error is within the tolerance for the entries provided.
10. No.

</details>

## Validation criteria for Chapter 7

The part is controlled with at least 8/10, a correct reading from F‑15 to F‑19 and clear separation between data, model, solver and limits.

## Transition to Chapter 8

Chapter 8 will teach delta, gamma, theta, vega, and rho as price derivatives, with their units and conventions OptionMesh.

---

# Chapter 7 Editorial Validation Grid

Check: seven lessons, two sheets, F‑15 at F‑19 complete, optional but readable PDE, independent calculations, mark IV/local IV/theo separated, Brent auditable, null preserved and no predictive interpretation.
