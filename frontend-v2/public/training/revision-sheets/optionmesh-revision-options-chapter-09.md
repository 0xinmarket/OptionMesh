# Understand Options - Chapter 9: Advanced Greeks and local approximation

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 9
- Lessons: 5
- Formulas: 22

## Course essentials

### 9.1 - Vanna: how do spot and volatility interact?

- vanna is a spot-volatility cross derivative; its per-volatility-point convention must be explicit; an exposure vanna is not an observed market movement.

### 9.2 - Vomma: why does vega change with IV?

- vomma is the volatility of the price; its unit is different from vega;
- It improves local approximation without making it exact.

### 9.3 - Charm: how does delta evolve over time?

- charm is theta from delta; the temporal convention shall fix its sign; charm per day remains a local approximation.

### 9.4 - How do I approximate a value change with multiple Greeks?

- F-28 is a local expansion, not a universal identity; each term requires compatible units; the residual is useful information about the approximation error.

### 9.5 - How do I avoid unit errors with Greeks?

- convention and value form a single data; the factors 100, 365 and multiplier are the priority controls;
- A comparison requires documented standardization.

## Formula deck

### 9.1

$$
\begin{aligned}
\operatorname{Vanna}
&=\frac{\partial^2 V}{\partial S\,\partial\sigma} \\[0.55em]
&=\frac{\partial\Delta}{\partial\sigma} \\[0.55em]
&=\frac{\partial\mathcal V}{\partial S}
\end{aligned}
$$

### 9.1

$$
\text{Vanna}
=-e^{-qT}\phi(d_1)\frac{d_2}{\sigma}
$$

### 9.1

$$
\text{Vanna}_{1\,point}=0.01\times\text{Vanna}
$$

### 9.1

$$
d_1=0.15910,
\qquad
d_2=-0.15910
$$

### 9.1

$$
\text{Vanna}
=-\phi(0.15910)\frac{-0.15910}{0.45}
=0.13927
$$

### 9.1

$$
0.13927\times0.01=0.001393
$$

### 9.2

$$
\begin{aligned}
\operatorname{Vomma}
&=\frac{\partial^2 V}{\partial\sigma^2} \\[0.55em]
&=\frac{\partial\mathcal V}{\partial\sigma} \\[0.55em]
&=\mathcal V\,\frac{d_1d_2}{\sigma}
\end{aligned}
$$

### 9.2

$$
\Delta V_{\sigma}
\approx
\mathcal V\,\Delta\sigma
+\frac{1}{2}\text{Vomma}(\Delta\sigma)^2
$$

### 9.2

$$
\mathcal V=27.8547
$$

### 9.2

$$
\text{Vomma}=27.8547\times
\frac{0.15910\times(-0.15910)}{0.45}
=-1.5668
$$

### 9.3

$$
\text{Charm}
=\frac{\partial\Delta}{\partial t}
=-\frac{\partial\Delta}{\partial T}
$$

### 9.3

$$
\text{Charm}_C
=q e^{-qT}N(d_1)
-e^{-qT}\phi(d_1)
\frac{2(r-q)T-d_2\sigma\sqrt T}
{2T\sigma\sqrt T}
$$

### 9.3

$$
\text{Charm}_{day}=\frac{\text{Charm}_{annual}}{365}
$$

### 9.3

$$
\Delta_{29j}\approx0.525716-0.000428=0.525288
$$

### 9.4

$$
\begin{aligned}
\Delta V &\approx \Delta\,\Delta S \\
&\quad +\frac{1}{2}\Gamma(\Delta S)^2 \\
&\quad +\mathcal V\,\Delta\sigma \\
&\quad +\Theta\,\Delta t
\end{aligned}
$$

### 9.4

$$
+\text{Vanna}\,\Delta S\,\Delta\sigma
+\frac{1}{2}\text{Vomma}(\Delta\sigma)^2
$$

### 9.4

$$
\text{Delta}=0.563205\times2=1.12641
$$

### 9.4

$$
\text{Gamma}=\frac{1}{2}\times0.012380\times2^2=0.02476
$$

### 9.4

$$
\text{Vega}=27.8547\times0.02=0.55709
$$

### 9.4

$$
\text{Theta}=-0.03434\times1=-0.03434
$$

### 9.4

$$
\Delta V\approx1.67392
$$

### 9.5

$$
\begin{aligned}
\text{Exposure}
&=\text{Greek per unit}\times\text{size} \\
&\quad\times\text{multiplier}\times\text{normalization factors}
\end{aligned}
$$

## Common misconceptions

- **9.1 - "Vanna indicates a market direction":** No. It is a cross derivative of the model.
- **9.1 - "Gross value is already per point":** The convention must be checked; OptionMesh applies the factor 0,01.
- **9.1 - "Spot and IV are still independent":** The derivative mathematically isolates the effects, without asserting their empirical independence.
- **9.2 - "Vomma and vega have the same unit":** No. Vomma is an additional derivative to volatility.
- **9.2 - "Two volatility points mean $\Delta\sigma=2$":** They mean 0.02 in the gross formula.
- **9.2 - "The second order is always correct":** There's still a truncated approximation.
- **9.3 - "Charm in $t$ and $T$ have the same sign":** They are opposed by definition.
- **9.3 - "Delta only changes if the spot moves":** Time, IV and other inputs also change delta.
- **9.3 - "CEX is an observed flow":** It is a proxy calculated from sensitivities and assumptions.
- **9.4 - "I mix vega with $\Delta\sigma=0.02$":** With a vega already per point, it is necessary to multiply by 2, not by 0,02.
- **9.4 - "The residual is necessarily a code error":** It can simply reflect truncated terms.
- **9.4 - "The same Greeks are worth on arrival":** They belong to the initial point and change during the scenario.
- **9.5 - "The symbol % is enough":** Whether it is a level, a point or a relative variation is still to be seen.
- **9.5 - "All the venues publish the same conventions":** Time bases, multipliers and definitions may differ.
- **9.5 - "A plausible result is validated":** A factor error can remain visually plausible.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **9.1:** vanna is a spot-volatility cross derivative; its per-volatility-point convention must be explicit; an exposure vanna is not an observed market movement.
- **9.2:** vomma is the volatility of the price; its unit is different from vega;
- **9.3:** charm is theta from delta; the temporal convention shall fix its sign; charm per day remains a local approximation.
- **9.4:** F-28 is a local expansion, not a universal identity; each term requires compatible units; the residual is useful information about the approximation error.
- **9.5:** convention and value form a single data; the factors 100, 365 and multiplier are the priority controls;

### Key distinctions

- **9.1:** Vanna: how do spot and volatility interact?
- **9.2:** It improves local approximation without making it exact.
- **9.3:** Charm: how does delta evolve over time?
- **9.4:** How do I approximate a value change with multiple Greeks?
- **9.5:** A comparison requires documented standardization.

