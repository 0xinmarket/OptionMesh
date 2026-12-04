# Understand Options - Chapter 11: Smile, skew, term structure and surface

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 11
- Lessons: 5
- Formulas: 5

## Course essentials

### 11.1 - Why is IV not constant across strikes?

- a smile is built to expire fixed; each IV comes from a price and a model; observed form and causal explanation remain separate.

### 11.2 - What is 25-delta skew?

- F-34 compares two wings of the same expiration; the sign depends on the order put minus call; the metric is descriptive and depends on delta conventions.

### 11.3 - Strike, moneyness or delta: which axis to choose?

- The axis is a methodological decision; $K/F$ and log-moneyness normalize through forward; delta also normalizes, but remains modelled.

### 11.4 - What is the volatility term structure?

- a term structure requires a stable ATM rule;
- DTE, forward and quality are retained; the form remains descriptive.

### 11.5 - How do I build a surface without masking bad data?

- a surface is a chain of traceable transformations; interpolation never becomes observation;
- Static stresses and quality of quotes precede aesthetics.

## Formula deck

### 11.1

$$
k=\ln(K/F)
$$

### 11.2

$$
\text{Skew}_{25\Delta}
=IV_{put,25\Delta}-IV_{call,25\Delta}
$$

### 11.2

$$
\text{Skew}_{25\Delta}=68-57=+11\ points
$$

### 11.3

$$
F=S_0e^{(r-q)T}
$$

### 11.3

$$
K/F=1.10
\qquad
k=\ln(1.10)=0.09531
$$

## Common misconceptions

- **11.1 - "A smooth curve means clean quotes":** Smoothing can mask holes or errors.
- **11.1 - "Smile is a directly observed distribution":** It comes from reverse prices under a model.
- **11.1 - "All points have the same timestamp":** It must be checked; an asynchronous chain can distort the curve.
- **11.2 - "Skew positive announces a decline":** It describes a deviation from IV, not a future movement.
- **11.2 - "Difference d-IV equals premium difference":** Prices and IV have different units and dependencies.
- **11.2 - "Two deltas of different maturity are interchangeable":** The skew requires a common expiration.
- **11.3 - "Same strike means even moneyness":** Only if the forwards are themselves comparable.
- **11.3 - "Delta is an observed coordinate":** It is calculated by a model.
- **11.3 - "Standardize removes all differences":** Expiry, IV, carry and liquidity remain distinct.
- **11.4 - "ATM always means strike equal to the spot":** The method used here is ATM forward.
- **11.4 - "One can take the most liquid point at each expiration":** This potentially changes the moneyness and the measured question.
- **11.4 - "A curve must be smooth":** Quality is not measured by aesthetics.
- **11.5 - "Interpolated means probable":** It means produced by a rule between points, not future truth.
- **11.5 - "Every irregularity is an arbitrage opportunity":** Asynchronism, spread, quote errors and conventions can also explain an apparent anomaly.
- **11.5 - "L的IV should increase with maturity":** The relevant constraint relates more subtly to prices or total variance under comparable coordinates.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **11.1:** a smile is built to expire fixed; each IV comes from a price and a model; observed form and causal explanation remain separate.
- **11.2:** F-34 compares two wings of the same expiration; the sign depends on the order put minus call; the metric is descriptive and depends on delta conventions.
- **11.3:** The axis is a methodological decision; $K/F$ and log-moneyness normalize through forward; delta also normalizes, but remains modelled.
- **11.4:** a term structure requires a stable ATM rule;
- **11.5:** a surface is a chain of traceable transformations; interpolation never becomes observation;

### Key distinctions

- **11.1:** Why is IV not constant across strikes?
- **11.2:** What is 25-delta skew?
- **11.3:** Strike, moneyness or delta: which axis to choose?
- **11.4:** DTE, forward and quality are retained; the form remains descriptive.
- **11.5:** Static stresses and quality of quotes precede aesthetics.

