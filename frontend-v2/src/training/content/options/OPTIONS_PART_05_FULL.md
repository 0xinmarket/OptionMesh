# OptionMesh Academy — Chapter 6: Binomial trees and risk-neutral valuation

**Course:** Understanding options
**Level:** I1 — Intermediate
**Estimated duration:** 1 hour 30 minutes
**Contents:** 5 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

The binomial tree transforms an unknown continuous evolution into a series of small states `up/down`. This simplification makes replication, discounting and risk-neutral valuation visible.

The branches are not two predictions. They form a discrete model whose assumptions and calculations can be verified node by node.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- build up/down prices of a CRR tree;
- calculate terminal payoffs;
- calculate and interpret $p^*$ as valuation quantity;
- verify the no-arbitrage condition of the model;
- value by updated risk-neutral expectation;
- find the same value by replication;
- apply backward induction to several periods;
- explain numerical convergence and economic limitations.

## Prerequisites

- Chapter 3 — payoffs F‑01/F‑02 ;
- Chapter 5 — discounting, forwards and no-arbitrage.

---

# Lesson 6.1 — How to represent uncertainty with two states?

**Duration:** about 17 minutes
**Prerequisites:** Chapter 5
**Formula:** F‑11 with F‑01/F‑02

## Objectives

At the end of this lesson, you can:

- calculate the up and down factors ;
- build two terminal prices;
- apply call and put payoffs to each state;
- check the property $ud=1$;
- explain what the two branches do not represent.

## Short answer

A one-period tree replaces all possible future prices with two educational statements:

$$
S_u=S_0u
\qquad
S_d=S_0d
$$

The CRR model selects $u$ and $d$ based on volatility and time. Payoffs are then calculated in each state.

## Formula sheet F‑11 — Cox–Ross–Rubinstein factors

### Role

Define the amplitude of up/down movements of a binomial step.

### Formulas

$$
u=e^{\sigma\sqrt{\Delta t}}
\qquad
d=e^{-\sigma\sqrt{\Delta t}}=\frac1u
$$

### Plain-language reading

The up factor is the exponential of volatility multiplied by the square root of the time step. The down factor is its reciprocal.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $u,d$ | Factors up/down | Dimensionless | Calculated |
| $\sigma$ | Model volatility | Annualized decimal | Supposed or calibrated |
| $\Delta t$ | Duration of one step | Year | Calculated |
| $S_0$ | Initial price | Currency per unit of underlying | Observed/scenario |

### Assumptions

- RRC binomial dynamics;
- constant volatility on the move;
- strictly positive prices;
- Even not temporal for up and down;
- Educational branches, not predictive.

### Worked example

With $S_0=100$, $\sigma=20\%=0.20$ and $\Delta t=1$ year:

$$
u=e^{0.20}\approx1.22140
\qquad
d=e^{-0.20}\approx0.81873
$$

$$
S_u\approx122.14
\qquad
S_d\approx81.87
$$

### Intuition

A volatility or a step greater spreads both branches. When $\Delta t$ decreases, $u$ and $d$ approach 1.

### Limits

Two states do not describe a whole distribution. The assumed volatility and CRR construction are model choices.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

With $K=100$:

| State | Terminal price | Payoff call | Payoff put |
|---|---:|---:|---:|
| Up | 122,1403 | 22,1403 | 0 |
| Down | 81,8731 | 0 | 18,1269 |

Payoffs come from F‑01/F‑02. No probabilistic weights have been applied yet.

## In OptionMesh

- The tree is an educational model, not a motor displayed by the terminal;
- prepares the reader for theoretical BSM prices and local Greeks;
- $S_0$, $K$, $T$ and $\sigma$ retain the OptionMesh conventions;
- an IV displayed as `20%` becomes $0.20$ in the formula;
- the result is not a data from venue.

## Common mistakes

### Read up/down as two forecasts

These are discretization states.

### Enter `20` for 20%

The formula uses `0,20`.

### Forget $\Delta t$ root

It ensures the temporal scale of movement.

### Round $u,d$ before calculating payoffs

Keep accuracy until final result.

## What this lesson does not establish

The tree does not say that the market will reach one of these two exact prices. It builds a discrete price-evolution lattice.

## Check your understanding

### Question 1

If $\sigma=0$, how many $u$ and $d$?

### Question 2

With $S_0=50$, $u=1.2$, $d=0.8$, calculate $S_u,S_d$.

### Question 3

For $K=55$, calculate both payoffs call.

### Question 4

Why $ud=1$ in CRR?

<details>
<summary>View explained answers</summary>

1. Both are worth one.
2. `60` and `40`.
3. `5` in state up, `0` in state down.
4. The exponentials have opposite exponents, so their product equals $e^0=1$.

</details>

## Key takeaway

- F‑11 builds factors dimensionless.
- Terminal prices are $S_0u$ and $S_0d$.
- Payoffs then apply to each state.
- Volatility and not temporal control spacing.
- The branches are not forecasts.

## Sources

- Cox, Ross and Rubinstein (1979);
- Hull, binomial trees;
- catalogue F‑11.

## Add to my notes

Build a tree at a step and write price, payoff, unit and assumption at each node.

---

# Lesson 6.2 — What is a risk-neutral probability?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 6.1
**Formula:** F‑12

## Objectives

At the end of this lesson, you can:

- calculate $p^*$;
- verify that it belongs to `[0,1]`;
- apply the condition of no-arbitrage;
- distinguish risk-neutral probability and subjective belief;
- explain the role of $r-q$.

## Short answer

$p^*$ is a valuation weight that increases on average the underlying at the port rate under the model. It is not automatically the real probability of an increase.

The condition:

$$
d<e^{(r-q)\Delta t}<u
$$

here guarantees an $p^*$ strictly between 0 and 1.

## Formula sheet F‑12 — Binomial risk-neutral probability

### Role

Define the weight up that makes the updated dynamics consistent with no-arbitrage.

### Formula

$$
p^*=\frac{e^{(r-q)\Delta t}-d}{u-d}
$$

### Plain-language reading

We place the port factor between down and up factors, then normalize its distance.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $p^*$ | Risk-neutral weight up | Dimensionless | Calculated |
| $1-p^*$ | Down weight | Dimensionless | Calculated |
| $r,q$ | Rates and carry | Decimal/year | Observed or assumed |
| $\Delta t$ | No time | Year | Calculated |
| $u,d$ | CRR | Dimensionless | F‑11 |

### Assumptions

- same assumptions as F‑11;
- condition of no-arbitrage satisfied;
- continuous and consistent carry/rates;
- Two-state model complete on the step;
- $p^*$ used to value, not as an empirical estimate.

### Worked example

With $r=5\%$, $q=0$, $\Delta t=1$, $u=1.22140$, $d=0.81873$:

$$
p^*=\frac{e^{0.05}-0.81873}{1.22140-0.81873}\approx0.57749
$$

The down weight is about `0,42251`.

### Intuition

$p^*$ is chosen so that:

$$
p^*u+(1-p^*)d=e^{(r-q)\Delta t}
$$

It encodes the consistency of model valuation.

### Limits

$p^*$ depends on parameters and does not directly measure the actual frequency of increases. A subjective or historical probability may be different.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Quantity | Value | Role |
|---|---:|---|
| Fictive subjective probability | 70 % | Belief provided |
| $p^*$ calculated | 57,749 % | Valuation weight |
| Future empirical frequency | Unknown | Result of a future sample |

These three numbers are not interchangeable.

## In OptionMesh

- $p^*$ is not displayed as a market metric;
- it explains the risk-neutral basis of the models;
- $r=q=0$ remains a visible assumption when used;
- no branch up/down becomes a reported scenario;
- Chapter 7 will link this principle to BSM.

## Common mistakes

### Call $p^*$ probability of real increase

It belongs to a valuation measure.

### Accept $p^*<0$ or $p^*>1$

This indicates a violation of the model condition.

### Forget $q$

The relevant growth factor is $r-q$.

### Use steps in another unit

$\Delta t$ must be in years with annualized rates.

## What this lesson does not establish

$p^*$ does not provide subjective market probability, future direction or guaranteed empirical frequency.

## Check your understanding

### Question 1

Should the weights $p^*$ and $1-p^*$ be 1?

### Question 2

Does $p^*=0.6$ mean 60% real chance of increase?

### Question 3

What is the position of $p^*$ in `[0,1]`?

### Question 4

What happens if the port factor exceeds $u$?

### Question 5

Why does $q$ intervene?

<details>
<summary>View explained answers</summary>

1. Yes.
2. No. It's a weight of valuation.
3. $d\le e^{(r-q)\Delta t}\le u$, strictly for an inner weight.
4. $p^*>1$; the model violates the condition of no-arbitrage on this step.
5. It represents the return/carry against financing in risk-neutral growth.

</details>

## Key takeaway

- F‑12 calculates a valuation weight.
- The condition of no-arbitrage governs this weight.
- $p^*$ is not a real belief.
- $r-q$ defines the port of the model.
- A value outside `[0,1]` invalidates the setting.

## Sources

- Cox, Ross and Rubinstein (1979);
- risk-neutral valuation theory;
- catalogue F‑12.

## Add to my notes

Write a separate sentence for subjective probability, empirical frequency, and risk-neutral probability.

---

# Lesson 6.3 — How do I replicate and value the option?

**Duration:** about 20 minutes
**Prerequisites:** Lesson 6.2
**Formulas:** F‑13 and F‑14

## Objectives

At the end of this lesson, you can:

- calculate an updated risk-neutral value;
- calculate the replication ratio;
- build the risk-free component;
- verify the equality of payoffs in both states;
- explain why the ratio is not an instruction.

## Short answer

Two methods give the same value under the assumptions:

1. discount the expected payoff with $p^*$;
2. build a portfolio of underlying and risk-free asset that reproduces both payoffs.

This equality expresses the no-arbitrage of the model.

## Formula sheet F‑13 — Valuation recurrence

### Role

Discount the risk-neutral value of both states.

### Formula

$$
V_0=e^{-r\Delta t}\left[p^*V_u+(1-p^*)V_d\right]
$$

### Plain-language reading

The two future values are weighed with $p^*$ and updated at the continuous rate.

## Formula sheet F‑14 — Binomial replication ratio

### Role

Calculate the theoretical amount of underlying that reproduces the payoff difference between states.

### Formula

$$
\Delta=\frac{V_u-V_d}{S_u-S_d}
$$

### Plain-language reading

The variation of the option value is divided by the variation of underlying between the two states.

## Common legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $V_0$ | Present value | Currency per unit | Calculated |
| $V_u,V_d$ | Values in states | Same unit | Payoffs or calculated values |
| $S_u,S_d$ | Underlying price | Currency per unit of underlying | Tree |
| $p^*$ | Risk-neutral weight | Dimensionless | F‑12 |
| $\Delta$ | Replication ratio | Units of underlying per option | Calculated |

### Assumptions

- binomial market without friction, possible replication;
- same rates, carry and not F‑12;
- payoffs and underlying in coherent units;
- theoretical loan available at $r$ ;
- no enforcement counsel.

### Example resolved — risk-neutral method

For the call of the first lesson: $V_u=22.1403$, $V_d=0$, $p^*=0.577493$, $r=5\%$:

$$
V_0=e^{-0.05}[0.577493\times22.1403]\approx12.1623
$$

### Example resolved — replication

$$
\Delta=\frac{22.1403-0}{122.1403-81.8731}\approx0.549834
$$

The current risk-free component is:

$$
B_0=V_0-\Delta S_0\approx12.1623-54.9834=-42.8211
$$

The negative sign represents theoretical borrowing in the decomposition. At expiry, $\Delta S+B_0e^{rT}$ reproduces `22,1403` in the up state and `0` in the down state.

### Intuition

$\Delta$ chooses the slope between the two states. $B_0$ then moves the level to match the payoffs.

### Limits

The exact replication assumes only two states, no cost and possible adjustment. The calculated ratio explains the valuation; it is not a transaction recommendation.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Method | Value obtained |
|---|---:|
| Updated risk-neutral expectation | 12,1623 |
| Replication $\Delta+B$ | 12,1623 |
| Difference after rounding | 0,0000 |

Equality follows from using the same assumptions and inputs.

## In OptionMesh

- The tree remains educational;
- F‑14 prepares the delta BSM of Chapter 8;
- `theo` in OptionMesh uses a documented continuous model, not this one-step tree;
- no replication ratio is displayed as action to perform;
- units by option and contract are distinguished.

## Common mistakes

### Forget the discount factor of F‑13

Future values must be reduced today.

### Use subjective probability

F‑13 uses $p^*$ under this model.

### Reverse the denominator of F‑14

Keep the same order up less down to the numerator and denominator.

### Read $\Delta$ as instruction

It is a quantity of theoretical replication.

## What this lesson does not establish

Equality of methods does not validate the chosen volatility or lack of friction in the real market.

## Check your understanding

### Question 1

Why is expectation updated?

### Question 2

What probability does F‑13 use?

### Question 3

What does F‑14 measure?

### Question 4

Do two coherent methods have to give two different prices?

### Question 5

What does a negative $B_0$ mean in decomposition?

<details>
<summary>View explained answers</summary>

1. To bring a future value back to today.
2. $p^*$, risk-neutral weight.
3. The replication slope between variation of option and variation of underlying.
4. No, under the same assumptions and without error.
5. A theoretical loan in the replicating portfolio.

</details>

## Key takeaway

- F‑13 and F‑14 express the same no-arbitrage.
- The expectation uses $p^*$ and then discounting.
- The replication combines $\Delta$ and safe active.
- Units must be consistent.
- The ratio is not a trading instruction.

## Sources

- Cox, Ross and Rubinstein;
- Harrison and Pliska, risk-neutral valuation;
- catalogue F‑13/F‑14.

## Add to my notes

Repeat the calculation by both methods and explain equality without using the word "forecast".

---

# Chapter 6 review — Block 1: Tree at a Period
## Question 1 — Factors

What do $u$ and $d$ calculate?

## Question 2 — Payoffs

$S_u=120$, $S_d=80$, $K=100$: what are the payoffs call?

## Question 3 — Condition

What inequality surrounds the carry factor?

## Question 4 — Interpretation

Does $p^*=0.7$ mean 70% real increase?

## Question 5 — Valuation

Write F‑13.

## Question 6 — Replication

With $V_u=20$, $V_d=0$, $S_u=120$, $S_d=80$, calculate $\Delta$.

## Question 7 — Consistency

Why do both methods give the same value?

## Question 8 — Limit

What does a two-state tree simplify?

<details>
<summary>View full answer</summary>

1. Price multipliers up/down.
2. `20` and `0`.
3. $d<e^{(r-q)\Delta t}<u$.
4. No.
5. $V_0=e^{-r\Delta t}[p^*V_u+(1-p^*)V_d]$.
6. $(20-0)/(120-80)=0.5$.
7. They reproduce the same payoffs under no-arbitrage.
8. Continuous distribution, friction and intermediate paths.

</details>

## Control criterion

The chapter is included with at least 6/8 and a complete calculation of which the units and interpretation of $p^*$ are correct.

---

## Essential note — Trees, risk neutrality and replication

**Reading time:** 3-4 minutes
**Scope:** Lessons 6.1–6.4

## The objective in one sentence

Value the same payoff using both risk-neutral expectation and replication.

## Essential concepts

1. F‑11 builds up/down factors.
2. Branches are model states, not forecasts.
3. F‑12 calculates a valuation weight.
4. The condition of no-arbitrage keeps $p^*$ in `[0,1]`.
5. F‑13 updates the weighted future values.
6. F‑14 calculates the replication slope.
7. expectation and replication give the same value under assumptions.
8. Rounding, costs and units can create differences.

## Terms to know

| Term | Short definition |
|---|---|
| Node | Price statement at a tree date |
| Factor up/down | Multiplier applied to underlying |
| Neutral risk | Valuation measure, actual non-belief |
| Replication | Portfolio reproducing the model's payoffs |
| Induction | Calculation of a knot from its successors |

## The formulae to be used

$$u=e^{\sigma\sqrt{\Delta t}},\quad d=e^{-\sigma\sqrt{\Delta t}}$$

$$p^*=\frac{e^{(r-q)\Delta t}-d}{u-d}$$

$$V_0=e^{-r\Delta t}[p^*V_u+(1-p^*)V_d]$$

$$\Delta=\frac{V_u-V_d}{S_u-S_d}$$

## The mini example

$S_0=100$, $\sigma=20\%$, $r=5\%$, $T=1$, $u=1.22140$, $d=0.81873$, $p^*=0.57749$, and call ATM at `12,1623` in the tree at a pace.

## In OptionMesh

- **Role:** educational model preparing BSM and delta;
- **Category:** fully calculated under assumptions;
- **To be checked:** $S,K,T,\sigma,r,q$ and units.

## Three common mistakes

1. Read $p^*$ as actual frequency → valuation weight.
2. Forget $e^{-r\Delta t}$ → update.
3. Present $\Delta$ as order → theoretical sensitivity/replication.

## What this chapter does not establish

It does not anticipate the actual branch and does not validate market assumptions.

## Quick review

1. What does F‑11 determine?
2. When is $p^*$ valid?
3. What is F‑13 doing?
4. What does F‑14 measure?
5. Why do methods coincide?

<details>
<summary>View answers</summary>

1. The amplitude up/down.
2. When the carry factor is between $d$ and $u$.
3. It updates the risk-neutral expectation.
4. The slope of replication.
5. They reproduce the same payoff under no-arbitrage.

</details>

## Chapter sources

- Cox, Ross and Rubinstein;
- Hull and Harrison–Pliska;
- F‑11 at F‑14;
- version 0.1 verified on September 1, 2026.

---

# Lesson 6.4 — How do I extend a tree to multiple steps?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 6
**Formulas:** application of F‑11 through F‑13

## Objectives

At the end of this lesson, you can:

- build a recombinant tree;
- calculate payoffs at the last level;
- apply backward induction;
- maintain the accuracy of nodes;
- explain why the calculation starts from expiry.

## Short answer

In a tree with several periods, prices and terminal payoffs are first calculated. Then each previous value is obtained by discounting the following two values with F‑13.

Expiry is being worked on today because the terminal condition of the option is known, while intermediate values depend on it.

## 1. Recombinant tree

With $d=1/u$, an up move followed by a down move reaches the same node as a down move followed by an up move:

$$
S_0ud=S_0du=S_0
$$

At $n$, a recombinant tree has separate $n+1$ nodes, not $2^n$. This structure reduces the cost of calculation.

## 2. backward induction

At each node:

$$
V=e^{-r\Delta t}[p^*V_{up}+(1-p^*)V_{down}]
$$

The same relationship is repeated to the initial node.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Parameters: $S_0=100$, $K=100$, $\sigma=20\%$, $r=5\%$, $q=0$, $T=1$, `3 periods`.

$$
\Delta t=1/3,\quad u\approx1.122401,\quad d\approx0.890947,\quad p^*\approx0.543777
$$

### Price of underlying

| Time | Nodes from lowest to highest |
|---|---|
| $t_0$ | 100,0000 |
| $t_1$ | 89,0947 ; 112,2401 |
| $t_2$ | 79,3787 ; 100,0000 ; 125,9784 |
| $t_3$ | 70,7222 ; 89,0947 ; 112,2401 ; 141,3982 |

### Call values by backward induction

| Level | Lowest to highest values |
|---|---|
| Payoffs $t_3$ | 0 ; 0 ; 12,2401 ; 41,3982 |
| Values $t_2$ | 0 ; 6,5459 ; 27,6312 |
| Values $t_1$ | 3,5007 ; 17,7139 |
| Value $t_0$ | 11,0439 |

The three-period educational price is worth `11,0439`.

## 3. Why not round up early?

Each node uses the precedents. A round of $u$, $d$, or $p^*$ is spread at all levels. The calculations therefore retain an internal accuracy greater than the display.

## 4. American option — overview only

For a U.S. contract, each node compares continuation value with exercise value. This extension will be treated separately if it enters an advanced annex. The main example remains European and does not apply early exercise.

## In OptionMesh

- The multi-period tree remains an academic demonstration;
- the displayed value `theo` uses the documented terminal template;
- educational calculations preserve the inputs and final rounding;
- each node has a tabular alternative to the graph;
- no branch is labelled probable scenario.

## Common mistakes

### Start Induction Today

Terminal values must be known first.

### Count $2^n$ distinct knots in a recombinant tree

The paths meet.

### Round $p^*$ to one decimal place

The error is repeated every step.

### Adding an American exercise to a European contract

Style is a specification, not an option of calculation.

## What this lesson does not establish

A finer grid does not make economic assumptions accurate. It only reduces the discretization error of the model under consideration.

## Check your understanding

### Question 1

How many distinct nodes does level 4 of a recombinant tree have?

### Question 2

Why are terminal payoffs calculated first?

### Question 3

What formula links a knot to its two successors?

### Question 4

Why keep intermediate accuracy?

<details>
<summary>View explained answers</summary>

1. Five.
2. They provide the known terminal condition.
3. F‑13 applied in one step.
4. Rounds spread during backward induction.

</details>

## Key takeaway

- A CRR tree recombines its paths.
- Terminal payoffs start induction.
- F‑13 is repeated at each node.
- Internal accuracy is maintained.
- More periods improve discretization, not assumptions.

## Sources

- Cox, Ross and Rubinstein;
- Hull, backward induction;
- F‑11 at F‑13.

## Add to my notes

Copy the four levels of the example and check one node of each step.

---

# Lesson 6.5 — How does the binomial tree converge toward Black–Scholes–Merton?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 6.4
**Formulas:** F‑11 at F‑14; transition to F‑15 at F‑18

## Objectives

At the end of this lesson, you can:

- explain the effect of an increasing number of periods;
- read a convergence table;
- distinguish discretization error from model risk;
- explain the precision/cost compromise;
- Link the CRR tree and BSM without confusing their respective roles.

## Short answer

Under common assumptions and when the step becomes small, the European CRR tree converges to Black–Scholes–Merton.

This convergence is numerical and theoretical. It does not prove that volatility, rate or lognormal dynamics perfectly describe the market.

## 1. Reduce the pace

With $N$ periods:

$$
\Delta t=\frac{T}{N}
$$

When $N$ increases, $\Delta t$ decreases, the up/down factors approach 1 and the discrete distribution becomes finer.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

European call with the same inputs: $S_0=100$, $K=100$, $T=1$, $\sigma=20\%$, $r=5\%$, $q=0$.

| Periods | CRR | Difference to BSM `10,4506` |
|---:|---:|---:|
| 1 | 12,1623 | +1,7117 |
| 3 | 11,0439 | +0,5933 |
| 10 | 10,2534 | −0,1972 |
| 50 | 10,4107 | −0,0399 |
| 200 | 10,4406 | −0,0100 |
| BSM | 10,4506 | 0 |

Convergence can oscillate around the limit. It is not necessarily monotonous at each $N$.

## 2. Two families apart

| Difference | Cause | Answer |
|---|---|---|
| Discretion | Number of periods completed | Increase $N$, control convergence |
| Model | Constant volatility, absent friction, etc. | Document, compare to observations |

Increase $N$ processes first, not second.

## 3. Accuracy and cost

A thinner tree requires more knots and calculations. For simple European options, the closed BSM formula is fast. The tree remains useful for intuition and for contracts whose intermediate decisions count.

## 4. Transition to BSM

Parties 6-8 will take up the same ideas in continuous form:

- risk-neutral discounting;
- replication;
- terminal condition;
- delta and gamma;
- volatility as model input.

## In OptionMesh

- OptionMesh uses a local BSM form for comparable prices and Greeks when entries are valid;
- tree does not replace this method in the product;
- Convergence serves as an educational demonstration;
- local model, venue mark and executable price remain distinct;
- $r=q=0$ assumptions are visible.

## Common mistakes

### Saying that 200 periods prove the model

They only prove a numerical convergence towards its limit.

### Require monotonous convergence

Values can oscillate according to the grid.

### Compare with BSM using other inputs

The parameters must be identical.

### Accuracy and economic accuracy

A precise calculation can be based on an inadequate assumption.

## What this lesson does not establish

Convergence does not validate constant future volatility and does not transform theoretical value into executable price.

## Check your understanding

### Question 1

What happens to $\Delta t$ when $N$ increases?

### Question 2

Should convergence be monotonous?

### Question 3

What error decreases with $N$?

### Question 4

What error does not disappear with $N$?

### Question 5

Why can OptionMesh prefer a closed formula for repeated calculations?

<details>
<summary>View explained answers</summary>

1. It's decreasing.
2. No.
3. The discretization error.
4. Model risk and bad entries.
5. It is fast and directly comparable when assumptions are set.

</details>

## Key takeaway

- CRR converges to BSM under common assumptions.
- Convergence can oscillate.
- More periods reduce discretization.
- Model risk remains.
- Theoretical price, mark and execution are distinct.

## Sources

- Cox, Ross and Rubinstein;
- Black and Scholes, Merton;
- binomial convergence results;
- Model conventions OptionMesh.

## Add to my notes

Write two columns: "improved by more periods" and "not corrected by more periods".

---

# Chapter 6 review — Block 2: Multi-periods and convergence
## Question 1 — Recombination

Why do up-down and down-up join in CRR?

## Question 2 — Number of knots

How many separate nodes at $N=10$?

## Question 3 — Directorate of Calculation

How does induction work?

## Question 4 — Rounding

Why not round each knot?

## Question 5 — Convergence

To what model does the European tree converge here?

## Question 6 — Monotonicity

Should the value always approach the same side?

## Question 7 — Discretion

What does a larger $N$ correct?

## Question 8 — Model

What does a larger $N$ not correct?

<details>
<summary>View full answer</summary>

1. Because $ud=du=1$.
2. Eleven.
3. From expiry to today.
4. Errors accumulate during induction.
5. BSM under common assumptions.
6. No, convergence can oscillate.
7. Grid error/discretization.
8. Economic assumptions, incorrect data and friction.

</details>

## Control criterion

The chapter is included with at least 6/8 and the ability to separate numerical convergence from economic validity.

---

## Essential note — Backward induction and convergence

**Reading time:** 3-4 minutes
**Scope:** Lessons 6.5–6.8

## The objective in one sentence

Work backward from expiry to today and correctly interpret numerical convergence.

## Essential concepts

1. A CRR tree recombines up/down.
2. $n$ has separate $n+1$ nodes.
3. Terminal payoffs are calculated first.
4. F‑13 is repeated by backward induction.
5. Intermediate calculations are not rounded prematurely.
6. Increasing $N$ reduces the pace and grid error.
7. Convergence to BSM can oscillate.
8. Model risk does not disappear.

## Terms to know

| Term | Short definition |
|---|---|
| Recombination | Several paths join the same node |
| backward induction | Calculating expiry towards today |
| Discretion | Continuous approximation with a finished grid |
| Convergence | Reconciliation to a limit when $N$ increases |
| Model risk | Difference due to assumptions, not to grid alone |

## The formulae to be used

$$\Delta t=T/N$$

$$V=e^{-r\Delta t}[p^*V_{up}+(1-p^*)V_{down}]$$

## The mini example

call educational is `12,1623` with 1 period, `10,2534` with 10, `10,4406` with 200, against `10,4506` under BSM.

## In OptionMesh

- **Role:** demonstration of discrete/continuous transition;
- **Product model:** Documented local BSM;
- **To be checked:** same entries, accuracy and assumptions.

## Three common mistakes

1. Calculate at expiry, then work backward from the terminal payoffs.
2. Round early → keep accuracy.
3. Confound convergence and truth → separate grid and model.

## What this chapter does not establish

It does not validate BSM assumptions and does not turn a theoretical price into executable quote.

## Quick review

1. Why is the tree recombinant?
2. What is backward induction?
3. What gap decreases with $N$?
4. Is convergence monotonous?
5. What remains to be checked after convergence?

<details>
<summary>View answers</summary>

1. $ud=du$.
2. Calculate each node from its successors, from expiry to today.
3. Discretization.
4. Not necessarily.
5. Assumptions, inputs, units and market spreads.

</details>

## Chapter sources

- CRR, Hull and BSM ;
- F‑11 at F‑16;
- OptionMesh conventions;
- version 0.1 verified on September 1, 2026.

---

# Guided summary of Chapter 6

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $S_0=K=100$, $\sigma=20\%$, $r=5\%$, $q=0$, $T=1$:

1. F‑11 gives $u=1.22140$, $d=0.81873$ at a step;
2. payoffs call are `22,1403` and `0`;
3. F‑12 gives $p^*=0.577493$;
4. F‑13 gives `12,1623`;
5. F‑14 gives $\Delta=0.549834$;
6. The replication is located at `12,1623`;
7. with more periods, the value converges to BSM `10,4506`.

## Final part check

### Question 1

What do up/down represent?

### Question 2

Why is $p^*$ not a belief?

### Question 3

What does the no-arbitrage condition check?

### Question 4

Why update F‑13?

### Question 5

What does $\Delta$ measure?

### Question 6

Why do replication and expectation coincide?

### Question 7

Why do we work backward from expiry?

### Question 8

What does a large $N$ reduce?

### Question 9

What does a larger $N$ not reduce?

### Question 10

Is the branch up a forecast?

<details>
<summary>View explained answer</summary>

1. Two states of discretization.
2. It is built to enhance the port rate.
3. The carry factor should be between $d$ and $u$.
4. To bring back future values today.
5. The replication slope between option and underlying.
6. They reproduce the same payoffs under the same assumptions.
7. The terminal condition is known.
8. The discretization error.
9. Model risk and bad data.
10. No.

</details>

## Chapter 6 Validation Criteria

The part is controlled with at least 8/10, a complete tree at one period, correct induction and non-predictive interpretation of $p^*$.

## Transition to Chapter 7

Chapter 7 will present the assumptions, equation, $d_1/d_2$, closed prices BSM and digital inversion of implied volatility.

---

# Chapter 6 Editorial Validation Grid

Check: five lessons, two sheets, F‑11 to F‑14 complete, reproduced calculations, table nodes, non-predictive probabilities, non-prescriptive replication and separate convergence of model risk.
