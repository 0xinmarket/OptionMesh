# Understand Options - Chapter 6: Binomial trees and risk-neutral valuation

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 6
- Lessons: 5
- Formulas: 17

## Course essentials

### 6.1 - How to represent uncertainty with two states?

- F-11 builds factors dimensionless.
- Terminal prices are $S_0u$ and $S_0d$.

### 6.2 - What is a risk-neutral probability?

- F-12 calculates a valuation weight.
- The condition of no-arbitrage governs this weight. $p^*$ is not a real belief. $r-q$ defines the port of the model.

### 6.3 - How do I replicate and value the option?

- F-13 and F-14 express the same no-arbitrage.
- The expectation uses $p^*$ and then discounting.

### 6.4 - How do I extend a tree to multiple steps?

- A CRR tree recombines its paths.
- Terminal payoffs start induction.

### 6.5 - How does the binomial tree converge toward Black-Scholes-Merton?

- CRR converges to BSM under common assumptions.
- Convergence can oscillate.

## Formula deck

### 6.1

$$
S_u=S_0u
\qquad
S_d=S_0d
$$

### 6.1

$$
u=e^{\sigma\sqrt{\Delta t}}
\qquad
d=e^{-\sigma\sqrt{\Delta t}}=\frac1u
$$

### 6.1

$$
u=e^{0.20}\approx1.22140
\qquad
d=e^{-0.20}\approx0.81873
$$

### 6.1

$$
S_u\approx122.14
\qquad
S_d\approx81.87
$$

### 6.2

$$
d<e^{(r-q)\Delta t}<u
$$

### 6.2

$$
p^*=\frac{e^{(r-q)\Delta t}-d}{u-d}
$$

### 6.2

$$
p^*=\frac{e^{0.05}-0.81873}{1.22140-0.81873}\approx0.57749
$$

### 6.2

$$
p^*u+(1-p^*)d=e^{(r-q)\Delta t}
$$

### 6.3

$$
V_0=e^{-r\Delta t}\left[p^*V_u+(1-p^*)V_d\right]
$$

### 6.3

$$
\Delta=\frac{V_u-V_d}{S_u-S_d}
$$

### 6.3

$$
V_0=e^{-0.05}[0.577493\times22.1403]\approx12.1623
$$

### 6.3

$$
\Delta=\frac{22.1403-0}{122.1403-81.8731}\approx0.549834
$$

### 6.3

$$
B_0=V_0-\Delta S_0\approx12.1623-54.9834=-42.8211
$$

### 6.4

$$
S_0ud=S_0du=S_0
$$

### 6.4

$$
V=e^{-r\Delta t}[p^*V_{up}+(1-p^*)V_{down}]
$$

### 6.4

$$
\Delta t=1/3,\quad u\approx1.122401,\quad d\approx0.890947,\quad p^*\approx0.543777
$$

### 6.5

$$
\Delta t=\frac{T}{N}
$$

## Common misconceptions

- **6.1 - Read up/down as two forecasts:** These are discretization states.
- **6.1 - Enter 20 for 20%:** The formula uses 0,20.
- **6.1 - Forget $\Delta t$ root:** It ensures the temporal scale of movement.
- **6.2 - Call $p^*$ probability of real increase:** It belongs to a valuation measure.
- **6.2 - Accept $p^* 1$:** This indicates a violation of the model condition.
- **6.2 - Forget $q$:** The relevant growth factor is $r-q$.
- **6.3 - Forget the discount factor of F-13:** Future values must be reduced today.
- **6.3 - Use subjective probability:** F-13 uses $p^*$ under this model.
- **6.3 - Reverse the denominator of F-14:** Keep the same order up less down to the numerator and denominator.
- **6.4 - Start Induction Today:** Terminal values must be known first.
- **6.4 - Count $2^n$ distinct knots in a recombinant tree:** The paths meet.
- **6.4 - Round $p^*$ to one decimal place:** The error is repeated every step.
- **6.5 - Saying that 200 periods prove the model:** They only prove a numerical convergence towards its limit.
- **6.5 - Require monotonous convergence:** Values can oscillate according to the grid.
- **6.5 - Compare with BSM using other inputs:** The parameters must be identical.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **6.1:** F-11 builds factors dimensionless.
- **6.2:** F-12 calculates a valuation weight.
- **6.3:** F-13 and F-14 express the same no-arbitrage.
- **6.4:** A CRR tree recombines its paths.
- **6.5:** CRR converges to BSM under common assumptions.

### Key distinctions

- **6.1:** Terminal prices are $S_0u$ and $S_0d$.
- **6.2:** The condition of no-arbitrage governs this weight. $p^*$ is not a real belief. $r-q$ defines the port of the model.
- **6.3:** The expectation uses $p^*$ and then discounting.
- **6.4:** Terminal payoffs start induction.
- **6.5:** Convergence can oscillate.

