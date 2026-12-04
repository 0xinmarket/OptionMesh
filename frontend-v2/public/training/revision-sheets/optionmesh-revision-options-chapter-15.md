# Understand Options - Chapter 15: Exposures, model risk and synthesis

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 15
- Lessons: 6
- Formulas: 17

## Course essentials

### 15.1 - How do I convert open interest to USD notional?

- F-41 normalizes a size, not a net position; multiplier and spot are mandatory; source and coverage accompany the result.

### 15.2 - What is aggregated dollar delta?

- F-42 puts delta at OI; stock and flow keep separate modules; net and gross are not synonymous.

### 15.3 - How are GEX, VEX and CEX constructed?

- F-43 at F-45 produce separate proxies; units and reference impact are essential; the sign convention is not an observation.

### 15.4 - Why does the sign assumption change the whole exposure map?

- the sign convention can reverse the card; the flip is a bracketed root; a proxy zone is not an observed force.

### 15.5 - How do I assess a metric and its model risk?

- a metric is a number accompanied by a methodological contract;
- F-50 remains historical and depends on the sample; quality, stability and causality are three separate controls.

### 15.6 - Can an options concept be explained without inventing a strategy?

- a full explanation is not a strategy; each source port number, unit, horizon and status; the specified limit is part of the knowledge.

## Formula deck

### 15.1

$$
OI_{USD}=OI\times multiplier\times spot
$$

### 15.1

$$
OI_{USD}=100\times0.1\times60\,000=600\,000\ USD
$$

### 15.1

$$
OI_{USD}=150\,000\ USD
$$

### 15.2

$$
DEX=\Delta\times OI_{USD}
$$

### 15.2

$$
DEX=0.40\times600\,000=240\,000\ USD
$$

### 15.2

$$
DEX=-180\,000\ USD
$$

### 15.3

$$
GEX=sign\times\Gamma\times OI_{USD}\times spot\times1\%
$$

### 15.3

$$
VEX=sign\times Vanna_{/pt\ de\ vol}\times OI_{USD}
$$

### 15.3

$$
CEX=sign\times Charm_{/day}\times OI_{USD}
$$

### 15.3

$$
GEX=0.00002\times600\,000\times60\,000\times0.01=7\,200
$$

### 15.3

$$
VEX=0.0012\times600\,000=720
$$

### 15.3

$$
CEX=-0.0004\times600\,000=-240
$$

### 15.4

$$
GEX_{net}(S)=\sum_i GEX_i(S)
$$

### 15.4

$$
GEX_{brut}(S)=\sum_i |GEX_i(S)|
$$

### 15.4

$$
GEX_{net}(S^*)=0
$$

### 15.5

$$
SR=\frac{\bar r-r_f}{s_r}\sqrt N
$$

### 15.5

$$
SR=\frac{0.001}{0.02}\sqrt{365}=0.955
$$

## Common misconceptions

- **15.1 - "Nominal means money invested":** It is an exposure scale, not an observed cash flow.
- **15.1 - "OI indicates long":** Each open contract connects two sides; the net property is unknown.
- **15.1 - "The banner spot is enough":** The module must identify its own spot and timing.
- **15.2 - "DEX positive means observed purchase":** The sign comes from delta and the scope, not from an observed property.
- **15.2 - "DEX and Delta Flow must coincide":** Stock of OI and flow of print are different.
- **15.2 - "Low net means no exposure":** Large opposite amounts can be offset.
- **15.3 - "GEX is the real gamma of market makers":** Ownership of public positions is not observed.
- **15.3 - "VEX and CEX are flow executed":** These are transformations of OI and Greeks.
- **15.3 - "The three proxies can be added":** They correspond to different shocks and units.
- **15.4 - "The sign comes from OI":** OI public is a stock without observed directional property.
- **15.4 - "The flip is the strike where two bars cross":** The calculation requires a repeat on a continuous spot variable or a fine grid.
- **15.4 - "Zero GEX imposes a market reaction":** This is a zero of the proxy under assumptions.
- **15.5 - "A high Sharpe ratio guarantees performance":** It depends on the window, frequency and distribution observed.
- **15.5 - "More refreshments give more days":** They are not independent daily observations.
- **15.5 - "A published metric validates its inputs":** Data quality remains a separate control.
- **15.6 - "A synthesis must end with an action":** Theoretical training can end with understanding and limitations.
- **15.6 - "All numbers have the same status":** Observed, calculated, interpolated and assumed must remain separate.
- **15.6 - "More metrics means more certainty":** Correlated metrics, or metrics based on the same inputs, are not independent evidence.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **15.1:** F-41 normalizes a size, not a net position; multiplier and spot are mandatory; source and coverage accompany the result.
- **15.2:** F-42 puts delta at OI; stock and flow keep separate modules; net and gross are not synonymous.
- **15.3:** F-43 at F-45 produce separate proxies; units and reference impact are essential; the sign convention is not an observation.
- **15.4:** the sign convention can reverse the card; the flip is a bracketed root; a proxy zone is not an observed force.
- **15.5:** a metric is a number accompanied by a methodological contract;
- **15.6:** a full explanation is not a strategy; each source port number, unit, horizon and status; the specified limit is part of the knowledge.

### Key distinctions

- **15.1:** How do I convert open interest to USD notional?
- **15.2:** What is aggregated dollar delta?
- **15.3:** How are GEX, VEX and CEX constructed?
- **15.4:** Why does the sign assumption change the whole exposure map?
- **15.5:** F-50 remains historical and depends on the sample; quality, stability and causality are three separate controls.
- **15.6:** Can an options concept be explained without inventing a strategy?

