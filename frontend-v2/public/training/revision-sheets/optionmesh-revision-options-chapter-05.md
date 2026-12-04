# Understand Options - Chapter 5: Time, forwards and no-arbitrage

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 5
- Lessons: 6
- Formulas: 18

## Course essentials

### 5.1 - Why should a future amount be discounted?

- discounting means comparing two dates.
- F-06 uses a continuous decimal rate and one time per year.

### 5.2 - How do spot, rates, carry and forwards relate?

- Forward and spot have two different dates.
- F-07 depends on $r-q$ and $T$.

### 5.3 - Spot or forward: which should define moneyness?

- Spot and forward respond to different horizons.
- ATM must always cite its convention.

### 5.4 - What does put-call parity show?

- F-08 comes from identical terminal payoffs.
- Call and put must be strictly comparable.

### 5.5 - What bounds apply to an option price?

- F-09/F-10 define intervals, not a single price.
- Inputs must be consistent and traceable to their sources.

### 5.6 - How do no-arbitrage checks protect IV calculation?

- IV is a model root.
- The bounds protect the solver.

## Formula deck

### 5.1

$$
PV=FV e^{-rT}
$$

### 5.1

$$
FV=PV e^{rT}
$$

### 5.1

$$
PV=1\,000e^{-0.05}\approx951.23\ \text{USD}
$$

### 5.1

$$
T=\frac{DTE}{365}
$$

### 5.2

$$
F_{0,T}=S_0e^{(r-q)T}
$$

### 5.2

$$
F_{0,T}=100e^{(0.05-0.02)0.5}\approx101.51
$$

### 5.3

$$
m=\frac{S_0}{K}
\qquad
k=\ln\left(\frac{K}{F_{0,T}}\right)
$$

### 5.4

$$
C-P=S_0e^{-qT}-Ke^{-rT}
$$

### 5.4

$$
C+Ke^{-rT}=P+S_0e^{-qT}
$$

### 5.4

$$
S_0e^{-qT}\approx99.5012
\qquad
Ke^{-rT}\approx102.9209
$$

### 5.4

$$
C-P\approx-3.4196
$$

### 5.4

$$
P=7+3.4196=10.4196
$$

### 5.4

$$
F_{0,T}=K+e^{rT}(C-P)
$$

### 5.5

$$
\max(S_0e^{-qT}-Ke^{-rT},0)\leq C\leq S_0e^{-qT}
$$

### 5.5

$$
\max(Ke^{-rT}-S_0e^{-qT},0)\leq P\leq Ke^{-rT}
$$

### 5.5

$$
0\leq C\leq99.5012
$$

### 5.5

$$
3.4196\leq P\leq102.9209
$$

### 5.6

$$
f(\sigma)=V_{BSM}(\sigma)-V_{market}=0
$$

## Common misconceptions

- **5.1 - Introduce 5 instead of 0,05:** The interface can display 5 %, but the formula uses the decimal 0,05.
- **5.1 - Use 30 as $T$:** With an annualized rate, you have to convert days into years.
- **5.1 - Mix simple and continuous capitalization:** The formulas differ. The convention must be stated.
- **5.2 - Forward consolidation and forecasting:** Forward is a no-arbitrage or market price, not necessarily the subjective expectation of the future spot.
- **5.2 - Mix percentages and decimals:** 5 % becomes 0,05.
- **5.2 - Use undefined carry:** The role of $q$ depends on the underlying and the Convention.
- **5.3 - Mix ATM spot and ATM forward:** Both can select different strikes.
- **5.3 - Compare raw strikes when the spot has changed:** The economic distance is no longer the same.
- **5.3 - Present $k$ as a probability:** It is a logarithmic distance dimensionless.
- **5.4 - Compare two different expiries:** Parity requires the same maturity.
- **5.4 - Use a European call and an American put:** Rights differ and the simple relationship does not apply as it is.
- **5.4 - Employment of older workers:** Unaligned timestamps create an artificial gap.
- **5.5 - Apply European bounds to an American contract without a note:** Style changes rights and certain boundaries.
- **5.5 - Forget the discount factor:** The bounds contain $e^{-rT}$ and $e^{-qT}$.
- **5.5 - Declare a "reliable" internal quote:** It is only compatible with this control.
- **5.6 - Turn null to zero:** Zero is a value; null means no valid solution.
- **5.6 - Force $T=1/365$ to expire:** This changes the contract and produces an artificial measure.
- **5.6 - Use cross-quote:** The midpoint becomes misleading even before the solver.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **5.1:** discounting means comparing two dates.
- **5.2:** Forward and spot have two different dates.
- **5.3:** Spot and forward respond to different horizons.
- **5.4:** F-08 comes from identical terminal payoffs.
- **5.5:** F-09/F-10 define intervals, not a single price.
- **5.6:** IV is a model root.

### Key distinctions

- **5.1:** F-06 uses a continuous decimal rate and one time per year.
- **5.2:** F-07 depends on $r-q$ and $T$.
- **5.3:** ATM must always cite its convention.
- **5.4:** Call and put must be strictly comparable.
- **5.5:** Inputs must be consistent and traceable to their sources.
- **5.6:** The bounds protect the solver.

