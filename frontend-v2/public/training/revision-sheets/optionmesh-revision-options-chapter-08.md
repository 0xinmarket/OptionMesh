# Understand Options - Chapter 8: Delta, gamma, vega, theta and rho

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 8
- Lessons: 6
- Formulas: 27

## Course essentials

### 8.1 - What is local sensitivity?

- a Greek is a local derivative; slope and curvature answer two different questions; unit and variables maintained fixed are part of the result.

### 8.2 - Delta: how much does price vary locally with spot?

- delta is the slope from the spot; it depends on the point of calculation;
- It is neither a signal nor a universal probability.

### 8.3 - Gamma: why does delta change?

- gamma is the derivative of delta from the spot; corrects part of the linear error; it changes when inputs change.

### 8.4 - Vega: what changes when volatility moves by one point?

- vega is the slope from $\sigma$; gross and per point differ by a factor 100;
- OptionMesh displays the convention by point.

### 8.5 - Theta: how does one day passing affect the model?

- theta covers calendar time;
- OptionMesh converts it per UTC day;

### 8.6 - Rho: why do interest rates affect option value?

- rho links the price to the model rate; gross and per point differ by a factor 100; the relevance of the rate depends on the contract and the collateral.

## Formula deck

### 8.1

$$
V=V(S,\sigma,T,r,q,K,\ldots)
$$

### 8.1

$$
\begin{aligned}
\Delta V &\approx \frac{\partial V}{\partial S}\Delta S \\
&\quad +\frac{1}{2}\frac{\partial^2V}{\partial S^2}(\Delta S)^2
\end{aligned}
$$

### 8.1

$$
\frac{11.097-9.823}{101-99}\approx0.637
$$

### 8.2

$$
\Delta=\frac{\partial V}{\partial S}
$$

### 8.2

$$
\Delta_C=e^{-qT}N(d_1)
\qquad
\Delta_P=e^{-qT}\left[N(d_1)-1\right]
$$

### 8.2

$$
\Delta_C=N(0.35)=0.6368
$$

### 8.2

$$
\Delta_P=0.6368-1=-0.3632
$$

### 8.3

$$
\begin{aligned}
\Gamma
&=\frac{\partial^2 V}{\partial S^2} \\[0.55em]
&=\frac{\partial\Delta}{\partial S} \\[0.55em]
&=\frac{e^{-qT}\,\phi(d_1)}{S\,\sigma\sqrt{T}}
\end{aligned}
$$

### 8.3

$$
\Gamma=\frac{0.3752}{100\times0.20\times1}
=0.01876
$$

### 8.3

$$
\Delta_{nouveau}\approx0.6368+0.01876\times1=0.6556
$$

### 8.3

$$
\Delta V\approx\Delta\,\Delta S+\frac{1}{2}\Gamma(\Delta S)^2
$$

### 8.4

$$
\mathcal{V}=\frac{\partial V}{\partial\sigma}
=S e^{-qT}\phi(d_1)\sqrt T
$$

### 8.4

$$
\mathcal{V}_{1\,point}=0.01\times\mathcal{V}
$$

### 8.4

$$
\mathcal V=100\times\phi(0.35)\times1=37.5240
$$

### 8.4

$$
\mathcal V_{1\,point}=37.5240\times0.01=0.3752
$$

### 8.5

$$
\Theta=\frac{\partial V}{\partial t}
=-\frac{\partial V}{\partial T}
$$

### 8.5

$$
\Theta_C=
-\frac{S e^{-qT}\phi(d_1)\sigma}{2\sqrt T}
-rKe^{-rT}N(d_2)
+qSe^{-qT}N(d_1)
$$

### 8.5

$$
\Theta_P=
-\frac{S e^{-qT}\phi(d_1)\sigma}{2\sqrt T}
+rKe^{-rT}N(-d_2)
-qSe^{-qT}N(-d_1)
$$

### 8.5

$$
\Theta_{day}=\frac{\Theta_{annual}}{365}
$$

### 8.5

$$
\Theta_C\approx-6.4140\ \text{per year}
$$

### 8.5

$$
\Theta_{C,day}\approx\frac{-6.4140}{365}=-0.01757
$$

### 8.6

$$
\rho=\frac{\partial V}{\partial r}
$$

### 8.6

$$
\rho_C=KTe^{-rT}N(d_2)
$$

### 8.6

$$
\rho_P=-KTe^{-rT}N(-d_2)
$$

### 8.6

$$
\rho_{1\,point}=0.01\times\rho
$$

### 8.6

$$
\rho_C=100e^{-0.05}N(0.15)=53.2325
$$

### 8.6

$$
\rho_P=-100e^{-0.05}N(-0.15)=-41.8905
$$

## Common misconceptions

- **8.1 - "Local means valid everywhere":** Local means precisely the opposite: valid near the calculation point.
- **8.1 - "All things equal describes the real market":** It's a model experience. Spot, IV and time can move together.
- **8.1 - "More decimals means more truth":** Display accuracy does not remove any risk of modeling or noise of inputs.
- **8.2 - "Delta 0.40 means 40% chance":** No. This reading mixes sensitivity, probability measurement and model assumptions.
- **8.2 - "Delta remains the same after movement":** Gamma describes its local variation.
- **8.2 - "Delta positive announces an increase":** It describes the reaction of call if the spot varies; it does not foresee variation.
- **8.3 - "Gamma is a price change":** Gamma is first a variation of delta per spot unit.
- **8.3 - "High Gamma indicates meaning":** It measures an amplitude of curvature, not a future direction.
- **8.3 - "The same gamma is worth after a big trip":** It must be recalculated at the new point.
- **8.4 - "I multiply again by 0.01":** Not if OptionMesh already displays vega by point.
- **8.4 - "Vega measures realized volatility":** It measures sensitivity to the volatility entered into the model.
- **8.4 - "Even vega on the whole surface":** Vega depends on the strike, spot, time and IV.
- **8.5 - "Theta -0.10 guarantees a 0.10 loss tomorrow":** No. This is the isolated effect of time in the model.
- **8.5 - "$t$ and $T$ increase together":** When the calendar progresses, the remaining time decreases.
- **8.5 - "The decay is linear":** The rhythm depends on the point of the curve and other inputs.
- **8.6 - "Rho is still negligible":** Its importance varies with the horizon, the strike, rates and the market.
- **8.6 - "Zero rate means no economic cost":** This can only be an assumption for lack of source.
- **8.6 - "Rho call and put have the same sign":** Under standard BSM, rho call is positive and rho put is negative.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **8.1:** a Greek is a local derivative; slope and curvature answer two different questions; unit and variables maintained fixed are part of the result.
- **8.2:** delta is the slope from the spot; it depends on the point of calculation;
- **8.3:** gamma is the derivative of delta from the spot; corrects part of the linear error; it changes when inputs change.
- **8.4:** vega is the slope from $\sigma$; gross and per point differ by a factor 100;
- **8.5:** theta covers calendar time;
- **8.6:** rho links the price to the model rate; gross and per point differ by a factor 100; the relevance of the rate depends on the contract and the collateral.

### Key distinctions

- **8.1:** What is local sensitivity?
- **8.2:** It is neither a signal nor a universal probability.
- **8.3:** Gamma: why does delta change?
- **8.4:** OptionMesh displays the convention by point.
- **8.5:** OptionMesh converts it per UTC day;
- **8.6:** Rho: why do interest rates affect option value?

