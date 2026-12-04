# Understand Options - Chapter 7: Black-Scholes-Merton and implied volatility

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 7
- Lessons: 7
- Formulas: 15

## Course essentials

### 7.1 - Which assumptions underlie BSM?

- BSM is a model under assumptions.
- Observation, convention and result remain separate.

### 7.2 - What does the BSM partial differential equation express?

- F-18 balance time, curvature, carry and discounting.
- The replication neutralizes the first-order risk locally.

### 7.3 - How should I read $d_1$ and $d_2$?

- F-17 normalizes the distance to the strike.
- All inputs use consistent conventions. $d_2=d_1-\sigma\sqrt T$. $N(d)$ is a model CDF.

### 7.4 - How do I calculate the theoretical price of a call and a put?

- F-15/F-16 give European theoretical values.
- F-17 provides intermediaries.

### 7.5 - Why is IV inferred from the option price?

- IV reverses a price through BSM.
- Its origin depends on the price chosen.

### 7.6 - How does a solver like Brent find IV?

- Brent resolves F-19 in an interval.
- Change of sign, tolerance and status are essential.

### 7.7 - Venue mark IV or local IV: why might they differ?

- mark IV and local IV serve different methodological purposes; their comparison requires aligned entries; both values and their source must be kept; a descriptive deviation is neither signal nor forecast.

## Formula deck

### 7.2

$$
\begin{aligned}
\frac{\partial V}{\partial t}
&\; + \; \frac{1}{2}\,\sigma^2 S^2\,\frac{\partial^2 V}{\partial S^2} \\[0.9em]
&\; + \; (r-q)\,S\,\frac{\partial V}{\partial S} \\[0.75em]
&\; - \; rV = 0
\end{aligned}
$$

### 7.2

$$
V(S,T)=\max(S-K,0)
$$

### 7.2

$$
V(S,T)=\max(K-S,0)
$$

### 7.3

$$
d_1=\frac{\ln(S_0/K)+(r-q+\tfrac12\sigma^2)T}{\sigma\sqrt T}
$$

### 7.3

$$
d_2=d_1-\sigma\sqrt T
$$

### 7.3

$$
d_1=0.35
\qquad
d_2=0.15
$$

### 7.3

$$
N(d_1)\approx0.636831
\qquad
N(d_2)\approx0.559618
$$

### 7.4

$$
C=S_0e^{-qT}N(d_1)-Ke^{-rT}N(d_2)
$$

### 7.4

$$
P=Ke^{-rT}N(-d_2)-S_0e^{-qT}N(-d_1)
$$

### 7.4

$$
C\approx10.4506\ \text{USD}
$$

### 7.4

$$
P\approx5.5735\ \text{USD}
$$

### 7.4

$$
C-P\approx4.8771
$$

### 7.4

$$
S_0-Ke^{-rT}=100-100e^{-0.05}\approx4.8771
$$

### 7.5

$$
f(\sigma)=V_{BSM}(\sigma)-V_{market}=0
$$

### 7.6

$$
f(\sigma_{min})\times f(\sigma_{max})\le0
$$

## Common misconceptions

- **7.1 - "A standard assumption is true":** It is useful in a framework, not universal.
- **7.1 - "$\sigma$ constant means IV identical in the market":** The observed smile shows precisely the limit of the constant model.
- **7.1 - "Without friction means observed zero spread":** It's an abstraction of replication.
- **7.2 - Read each term in a different unit:** All must result in a change in value per time.
- **7.2 - Consolidate gamma and volatility:** Gamma is a derivative of $V$; $\sigma$ is an entry.
- **7.2 - Forget the terminal condition:** The PDE alone does not specify the contract.
- **7.3 - Use logarithm with incompatible units:** $S_0/K$ must be a dimensionless ratio.
- **7.3 - Use DTE directly as $T$:** We have to convert to a year.
- **7.3 - Enter IV as percentage points:** 20 becomes 0,20.
- **7.4 - Use $N(d)$ as density:** $N$ is the CDF; density is $\phi$.
- **7.4 - Forget $e^{-qT}$ or $e^{-rT}$:** The components are updated/prepaid.
- **7.4 - Round $d_1,d_2$ too soon:** Error spreads in CDFs.
- **7.5 - Call IV future volatility:** It is a model price reversal.
- **7.5 - Mix 45 and 0.45:** Display and formula use two scales.
- **7.5 - Forget the entry price:** An IV without mid, mark or print is incomplete.
- **7.6 - Increase the interval indefinitely:** This may mask an invalid quote rather than correct it.
- **7.6 - Consolidate price tolerance and d-IV:** They carry different units.
- **7.6 - Force last iteration as result:** Without convergence, the status must remain a failure.
- **7.7 - "Two different IV prove an error":** They can be from different prices, forwards or conventions.
- **7.7 - "Mark IV is a physical observation of volatility":** It remains a methodological output published by the venue.
- **7.7 - "L的local IV is more true":** It is only more transparent about the local conventions used.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **7.1:** BSM is a model under assumptions.
- **7.2:** F-18 balance time, curvature, carry and discounting.
- **7.3:** F-17 normalizes the distance to the strike.
- **7.4:** F-15/F-16 give European theoretical values.
- **7.5:** IV reverses a price through BSM.
- **7.6:** Brent resolves F-19 in an interval.
- **7.7:** mark IV and local IV serve different methodological purposes; their comparison requires aligned entries; both values and their source must be kept; a descriptive deviation is neither signal nor forecast.

### Key distinctions

- **7.1:** Observation, convention and result remain separate.
- **7.2:** The replication neutralizes the first-order risk locally.
- **7.3:** All inputs use consistent conventions. $d_2=d_1-\sigma\sqrt T$. $N(d)$ is a model CDF.
- **7.4:** F-17 provides intermediaries.
- **7.5:** Its origin depends on the price chosen.
- **7.6:** Change of sign, tolerance and status are essential.
- **7.7:** Venue mark IV or local IV: why might they differ?

