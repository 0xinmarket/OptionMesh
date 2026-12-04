# Understand Options - Chapter 12: Model-free variance, VIX and VI30

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 12
- Lessons: 4
- Formulas: 13

## Course essentials

### 12.1 - Why use a strip of OTM options?

- the strip assembly puts OTM, $K_0$ and calls OTM; each quote passes a quality control; a rejected data remains visible in the diagnosis.

### 12.2 - How to extract the forward and choose $K_0$?

- F-37 extracts the forward by parity; $K_0$ is the grid strike immediately under or on $F$; forward, spot and $K_0$ are three distinct objects.

### 12.3 - How does each strike contribute to variance?

- each strike has a weight and contribution; the forward correction is subtracted after the sum; units and quality of the strip condition the result.

### 12.4 - How do I build a constant 30-day maturity?

- 30 days requires a valid framework;
- F-39 interpolates variance-time;

## Formula deck

### 12.2

$$
F=K+e^{rT}\left[C(K)-P(K)\right]
$$

### 12.2

$$
K_0=\max\{K_i:K_i\le F\}
$$

### 12.2

$$
K_0=100
$$

### 12.3

$$
\begin{aligned}
\sigma^2(T)
&=\frac{2}{T}\sum_i
\frac{\Delta K_i}{K_i^2}\,e^{rT}Q(K_i) \\[0.55em]
&\quad-\frac{1}{T}\left(\frac{F}{K_0}-1\right)^2
\end{aligned}
$$

### 12.3

$$
\Delta K_i=\frac{K_{i+1}-K_{i-1}}{2}
$$

### 12.3

$$
\frac1{0.05}\left(\frac{102}{100}-1\right)^2=0.008
$$

### 12.3

$$
\sigma^2(T)=0.201823-0.008=0.193823
$$

### 12.4

$$
\sigma^2_{target}T_{target}
=w_1\sigma_1^2T_1
+w_2\sigma_2^2T_2
$$

### 12.4

$$
w_1=\frac{T_2-T_{target}}{T_2-T_1}
\qquad
w_2=\frac{T_{target}-T_1}{T_2-T_1}
$$

### 12.4

$$
VI=100\sqrt{\sigma^2_{target}}
$$

### 12.4

$$
w_1=0.60,
\qquad
w_2=0.40
$$

### 12.4

$$
\sigma^2_{30}=0.0338630/(30/365)=0.4120
$$

### 12.4

$$
VI30=100\sqrt{0.4120}=64.19
$$

## Common misconceptions

- **12.1 - "More Strikes Always Means Better":** Only valid and comparable strikes add information.
- **12.1 - "Zero bid means price zero certain":** Above all, it can report no rated exploitable request.
- **12.1 - "Model-free means no model or assumption":** The method retains selection, interpolation and quality choices.
- **12.2 - "$K_0=F$ by definition":** $K_0$ must belong to the grid and is located just below or on $F$.
- **12.2 - "The spot can always replace the forward":** This ignores carry, rates and parity methodology.
- **12.2 - "Only one call-put pair is enough without control":** Comparing multiple strikes helps detect inconsistencies.
- **12.3 - "All $\Delta K_i$ are equal":** Only on a regular strike grid; otherwise calculate each interval separately.
- **12.3 - "We can sum prices BTC and USD":** No, the units must be homogeneous.
- **12.3 - "A negative variance is zero":** It indicates an invalid calculation or inconsistent selection.
- **12.4 - "We directly interpolate volatility":** The method interpolates the variance-time.
- **12.4 - "Only one expiration is always enough":** Only if it matches exactly the target according to the rules.
- **12.4 - "VI30 is the VIX":** Underlyings, venues, contracts and methodologies differ.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **12.1:** the strip assembly puts OTM, $K_0$ and calls OTM; each quote passes a quality control; a rejected data remains visible in the diagnosis.
- **12.2:** F-37 extracts the forward by parity; $K_0$ is the grid strike immediately under or on $F$; forward, spot and $K_0$ are three distinct objects.
- **12.3:** each strike has a weight and contribution; the forward correction is subtracted after the sum; units and quality of the strip condition the result.
- **12.4:** 30 days requires a valid framework;

### Key distinctions

- **12.1:** Why use a strip of OTM options?
- **12.2:** How to extract the forward and choose $K_0$?
- **12.3:** How does each strike contribute to variance?
- **12.4:** F-39 interpolates variance-time;

