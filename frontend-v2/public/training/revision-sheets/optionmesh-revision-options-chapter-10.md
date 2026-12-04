# Understand Options - Chapter 10: Realized, implied and historical volatility

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 10
- Lessons: 6
- Formulas: 22

## Course essentials

### 10.1 - Why use log returns?

- volatility is calculated from returns, not raw price levels; frequency and timestamps are part of the data; $n+1$ prices produce $n$ returns.

### 10.2 - How do I move from returns to variance and volatility?

- variance and standard deviation measure observed dispersion; $s$ is expressed in the return unit; the quality and size of the sample remain visible.

### 10.3 - How do I annualize volatility in a 24/7 crypto market?

- Annualisation = periodic volatility × root of annual periods; the reference crypto calendar is 365 days; the rule is a convention under stated assumptions, not a forecast.

### 10.4 - How to compare IV and RV without confusing them?

- IV and RV have different temporal natures; a comparison requires aligned conventions;
- A descriptive difference is not a value judgment.

### 10.5 - What is the displayed variance risk premium?

- Drift and VRP respond on two different scales; the VRP compares squares of decimal volatility; its sign remains descriptive.

### 10.6 - IV Rank and IV Percentile: why do they give different answers?

- Rank measures a position in an extent;
- Percentile measures an empirical frequency; window and quality of story are part of the result.

## Formula deck

### 10.1

$$
r_t=\ln\left(\frac{P_t}{P_{t-1}}\right)
$$

### 10.1

$$
R_t=\frac{P_t-P_{t-1}}{P_{t-1}}
$$

### 10.1

$$
r_1=\ln(102/100)=0.019803
$$

### 10.1

$$
\ln(P_2/P_0)
=\ln(P_1/P_0)+\ln(P_2/P_1)
$$

### 10.2

$$
\bar r=\frac{1}{n}\sum_{t=1}^{n}r_t
$$

### 10.2

$$
s^2=\frac{1}{n-1}\sum_{t=1}^{n}(r_t-\bar r)^2
\qquad
s=\sqrt{s^2}
$$

### 10.2

$$
\bar r=0.011654
$$

### 10.2

$$
s^2=0.0015845/(5-1)=0.0003961
$$

### 10.2

$$
s=\sqrt{0.0003961}=0.019903
$$

### 10.3

$$
\sigma_{ann}=s\sqrt N
$$

### 10.3

$$
\sigma_{ann}=0.019903\sqrt{365}=0.38025
$$

### 10.4

$$
\text{Scale}(T)\approx S_0\sigma\sqrt T
$$

### 10.4

$$
100\times0.60\times\sqrt{30/365}\approx17.20
$$

### 10.5

$$
VRP=\left(\frac{IV}{100}\right)^2
-\left(\frac{RV}{100}\right)^2
$$

### 10.5

$$
\text{drift\_vol\_points}=IV-RV
$$

### 10.5

$$
\text{drift}=60-45=15\ points
$$

### 10.5

$$
VRP=0.60^2-0.45^2
=0.36-0.2025=0.1575
$$

### 10.5

$$
\text{drift}=-5\ points,
\qquad
VRP=0.25-0.3025=-0.0525
$$

### 10.6

$$
IV\ Rank=100\times
\frac{IV_{current}-IV_{min}}
{IV_{max}-IV_{min}}
$$

### 10.6

$$
IV\ Percentile=100\times
\frac{\#\{IV_{historical}<IV_{current}\}}
{\#\{IV_{historical}\}}
$$

### 10.6

$$
IV\ Rank=100\times\frac{60-40}{90-40}=40
$$

### 10.6

$$
IV\ Percentile=100\times\frac7{10}=70
$$

## Common misconceptions

- **10.1 - "Six prices give six returns":** The first price has no precedent: it gives five returns.
- **10.1 - "Intervals don't matter":** The variance of hourly and daily observations did not have the same scale.
- **10.1 - "2 % simple equals exactly log-performance":** Equality is only approximate for small variations.
- **10.2 - "No data equals zero volatility":** No. Zero is a measure; absence is a condition of quality.
- **10.2 - "$n$ and $n-1$ are interchangeable":** They correspond to different estimation conventions.
- **10.2 - "A long series is automatically clean":** Doubles, holes and source changes can invalidate.
- **10.3 - "All markets use 252":** This convention often targets traditional sessions, not necessarily the 24/7 crypto.
- **10.3 - "We multiply by $N$":** Volatility takes place at the root of time in the simplified framework.
- **10.3 - "Annualized means annual forecast":** It's a scale, not a sure projection.
- **10.4 - "IV looks at the future, so it anticipates exactly":** It is implicit in a current price under a model, not a certain forecast.
- **10.4 - "RV30 is waiting for the next 30 days":** It describes the 30 days that have passed.
- **10.4 - "IV > Past RV means overvaluation":** This conclusion ignores risk, convexity, uncertainty premium, liquidity and future evolution.
- **10.5 - "602 - 452 is the VRP":** The percentages must be converted to decimals before they are squared.
- **10.5 - "VRP is in volatility points":** No. The volatility spread is in points; VRP is a difference in variances.
- **10.5 - "Positive means profitable convergence":** No convergence, no horizon, no result is guaranteed.
- **10.6 - "Rank 80 means 80% of the days below":** That's the definition of percentile, not Rank.
- **10.6 - "Percentile measures maximum distance":** It counts observations; it does not measure their distance from one another.
- **10.6 - "High value implies next drop":** History does not produce this involvement.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **10.1:** volatility is calculated from returns, not raw price levels; frequency and timestamps are part of the data; $n+1$ prices produce $n$ returns.
- **10.2:** variance and standard deviation measure observed dispersion; $s$ is expressed in the return unit; the quality and size of the sample remain visible.
- **10.3:** Annualisation = periodic volatility × root of annual periods; the reference crypto calendar is 365 days; the rule is a convention under stated assumptions, not a forecast.
- **10.4:** IV and RV have different temporal natures; a comparison requires aligned conventions;
- **10.5:** Drift and VRP respond on two different scales; the VRP compares squares of decimal volatility; its sign remains descriptive.
- **10.6:** Rank measures a position in an extent;

### Key distinctions

- **10.1:** Why use log returns?
- **10.2:** How do I move from returns to variance and volatility?
- **10.3:** How do I annualize volatility in a 24/7 crypto market?
- **10.4:** A descriptive difference is not a value judgment.
- **10.5:** What is the displayed variance risk premium?
- **10.6:** Percentile measures an empirical frequency; window and quality of story are part of the result.

