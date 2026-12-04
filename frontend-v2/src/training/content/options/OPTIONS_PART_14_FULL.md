# OptionMesh Academy — Chapter 15: Exposures, model risk and synthesis

**Course:** Understanding options
**Level:** I1 to I2 — Intermediate
**Estimated duration:** 2 hours 1 minute
**Contents:** 6 lessons, 2 chapter quizzes, 2 review sheets, 1 guided synthesis and 1 capstone
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

The metrics DEX, GEX, VEX and CEX transform unit Greeks and open interest into aggregate exposure proxies. They are useful if their units, scope and sign assumption are explicit.

This last part then brings together all the rules of reading: source, calculation, assumption, quality, limit and permitted conclusion.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- convert OI to USD;
- calculate DEX, GEX, VEX and CEX;
- distinguish aggregated OI and observed prints;
- explain the conventional sign assumption;
- define a repriced gamma flip;
- audit a metric with a common grid;
- calculate and limit a Sharpe ratio;
- produce a complete descriptive sheet without strategy.

## Prerequisites

- Chapters 8 and 9 — Greeks;
- Chapter 13 — Volume, OI and flow;
- Chapter 14 — units, multipliers and multi-venue data.

---

# Lesson 15.1 — How do I convert open interest to USD notional?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 13.4 and Lesson 14.4
**Formula:** F‑41

## Objectives

At the end of this lesson, you can:

- move from native contracts to underlying units;
- convert these units to USD notional;
- identify each unit;
- refuse a line without multiplier or spot;
- limit the interpretation of notional value.

## Short answer

Open-interest notional multiplies the number of open contracts by the multiplier and reference spot. It allows economic comparison after standardization.

It does not reveal the owner, the long/short direction, or the entry price.

## Academic formula F‑41 — Open-interest notional

**Role:** convert an open-contract stock into a common notional value.

$$
OI_{USD}=OI\times multiplier\times spot
$$

**Plain-language reading:** open contracts multiplied by the units of underlying per contract and then by the USD per unit of underlying.

**Legend:**

- $OI$: number of contracts opened to snapshot;
- $multiplier$: units of underlying per contract;
- $spot$: USD per unit of underlying;
- $OI_{USD}$: Conceptual in USD;
- source and timing: attached to each factor.

**Assumptions:** linear contract or equivalent normalization correctly documented, known multiplier and valid spot.

## Worked example

Line BTC: $OI=100$, multiplier `0,1 BTC`, spot `60 000 USD/BTC`.

$$
OI_{USD}=100\times0.1\times60\,000=600\,000\ USD
$$

Line ETH: $OI=50$, multiplier `1 ETH`, spot `3 000 USD/ETH`.

$$
OI_{USD}=150\,000\ USD
$$

These amounts become comparable in units, without making the two risks identical.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Line RAW | OI | Multiplier | Spot | Result |
|---|---:|---:|---:|---:|
| BTC A | 100 | 0.1 BTC | 60 000 | USD 600,000 |
| BTC B | 1 000 | 0.01 BTC | 60 000 | USD 600,000 |
| ETH C | 50 | 1 ETH | 3 000 | USD 150,000 |
| BTC D | 200 | missing | 60 000 | `null` |

The fourth line never receives the `1` implicit multiplier.

## In OptionMesh

- `oi_notional_usd` retains all three factors;
- the spot displays source and freshness;
- a missing input produces `null` and a diagnostic reason;
- OI
- The aggregate shows its contributory coverage.

## Common mistakes

### "Nominal means money invested"

It is an exposure scale, not an observed cash flow.

### "OI indicates long"

Each open contract connects two sides; the net property is unknown.

### "The banner spot is enough"

The module must identify its own spot and timing.

## What this lesson does not establish

$OI_{USD}$ does not reveal any net direction, collateral, P&L, or future action by a stakeholder.

## Check your understanding

### Question 1

Calculate OI notional of 20 contracts, multiplier `0,5`, spot `2 000`.

### Question 2

What if the spot is missing?

### Question 3

Why can two equal notionals have different risks?

<details><summary>See responses</summary>

1. `20 000 USD`.
2. Return `null` with a diagnostic reason.
3. Underlying, expiry, Greeks, liquidity and contract may differ.

</details>

## Key takeaway

- F‑41 normalizes a size, not a net position;
- multiplier and spot are mandatory;
- source and coverage accompany the result.

## Sources

- open interest from venues;
- catalogue OptionMesh F‑41;
- standards conventions OptionMesh.

## Add to my notes

Write F‑41 with the cancelling units and the remaining ones.

---

# Lesson 15.2 — What is aggregated dollar delta?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 8.2 and Lesson 15.1
**Formula:** F‑42

## Objectives

At the end of this lesson, you can:

- convert delta to notional exposure;
- calculate DEX line per line;
- aggregate by strike, expiry or venue;
- distinguish open-interest DEX from Delta Flow;
- identify the total scope.

## Short answer

The dollar delta multiplies the delta of the model by the notional USDd OI. It gives a local exposure to the spot in the chosen convention.

A stock is used at DEX d Delta Flow uses print on a window. Both metrics are not interchangeable.

## Academic formula F‑42 — Dollar delta

**Role:** express delta on the notional scale of OI.

$$
DEX=\Delta\times OI_{USD}
$$

**Plain-language reading:** sensitivity delta unit multiplied by standard notional size.

**Legend:**

- $\Delta$: delta of the model, dimensionless before conventions;
- $OI_{USD}$: notional F‑41;
- $DEX$: USD proxies delta;
- Model, IV, timestamp and convention: identical or aligned in aggregate.

**Assumptions:** delta valid, OI and comparable spot, aggregation without double counting.

## Worked example

For $OI_{USD}=600\,000$ and delta call `0,40`:

$$
DEX=0.40\times600\,000=240\,000\ USD
$$

For a put of the same concept and delta `−0,30`:

$$
DEX=-180\,000\ USD
$$

The net amount is `60 000 USD`; the gross sum of the absolute values is `420 000 USD`. They answer two separate questions.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Contract | Delta | OI notional | DEX |
|---|---:|---:|---:|
| Call A | +0,40 | 600 000 | +240 000 |
| Put B | −0,30 | 600 000 | −180 000 |
| Call C | +0,20 | 150 000 | +30 000 |
| Put D | −0,10 | 150 000 | −15 000 |

Net: `+75 000`. Gross: `465 000`. These values describe the chosen universe, not an observed dealer portfolio.

## In OptionMesh

- Exposure Table and Venue Exposure use OI snapshot;
- Delta Flow starts from the selected prints in the window;
- the headings indicate `OI` or `PRINTS`;
- net and gross aggregation are distinguished;
- Strike, expiration, venue and mode remain filterable.

## Common mistakes

### "DEX positive means observed purchase"

The sign comes from delta and the scope, not from an observed property.

### "DEX and Delta Flow must coincide"

Stock of OI and flow of print are different.

### "Low net means no exposure"

Large opposite amounts can be offset.

## What this lesson does not establish

DEX does not reveal identity, effective coverage, next transaction or spot direction.

## Check your understanding

### Question 1

Calculate DEX for delta `−0,25` and OI conceptual `200 000`.

### Question 2

What difference separates net and gross?

### Question 3

Which module is based on print?

<details><summary>See responses</summary>

1. `−50 000 USD`.
2. The net keeps the signs; the gross sum the absolute values.
3. Delta Flow.

</details>

## Key takeaway

- F‑42 puts delta at OI;
- stock and flow keep separate modules;
- net and gross are not synonymous.

## Sources

- catalogue OptionMesh F‑42;
- Exposure Table and Delta Flow conventions;
- limits on public data from OI.

## Add to my notes

Calculate net total and gross total on four lines.

---

# Lesson 15.3 — How are GEX, VEX and CEX constructed?

**Duration:** about 20 minutes
**Prerequisites:** Chapters 8, 9 and Lesson 15.1
**Formulas:** F‑43, F‑44 and F‑45

## Objectives

At the end of this lesson, you can:

- calculate three exposure proxies;
- control their units and scale factors;
- apply a conventional sign;
- aggregate without confusing metrics;
- explain why they are not observed dealer inventory.

## Short answer

GEX, VEX and CEX apply gamma, vanna per volatility percentage point and charm per day respectively to OI notional. GEX includes a spot move of `1 %`.

The sign call positive / put negative is a representational assumption, not an observed property.

## Academic formula F‑43 — Proxy from gamma exposure

$$
GEX=sign\times\Gamma\times OI_{USD}\times spot\times1\%
$$

**Reading:** variation of delta related to a 1% spot motion applied to the notional, with a conventional sign.

## Academic formula F‑44 — Proxy from vanna exposure

$$
VEX=sign\times Vanna_{/pt\ de\ vol}\times OI_{USD}
$$

**Reading:** delta variation for one IV point, applied to notional value.

## Academic formula F‑45 — Proxy from charm exposure

$$
CEX=sign\times Charm_{/day}\times OI_{USD}
$$

**Reading:** daily variation of delta, applied to the notional.

**Common legend:** $sign$ is the aggregation assumption; Greeks use OptionMesh; $OI_{USD}$ comes from F‑41; the results are proxies in their respective units.

**Assumptions:** Greeks valid at the same timestamp, already converted units, OI comparable and visible sign convention.

## Worked example

Call: $OI_{USD}=600\,000$, spot `60 000`, gamma `0,00002/USD`, vanna `0,0012/point`, charm `−0,0004/day`, sign `+1`.

$$
GEX=0.00002\times600\,000\times60\,000\times0.01=7\,200
$$

$$
VEX=0.0012\times600\,000=720
$$

$$
CEX=-0.0004\times600\,000=-240
$$

The three numbers do not add up: their shocks and units differ.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

The same line is calculated twice:

| Sign assumption | GEX | VEX | CEX |
|---|---:|---:|---:|
| call positive | +7 200 | +720 | −240 |
| call negative | −7 200 | −720 | +240 |

OI, spot and Greeks have not changed. Only the representation assumption has changed.

## In OptionMesh

- GEX/DEX/Vanna/Charm display the formula and unit;
- `CALL_POSITIVE_PUT_NEGATIVE_PROXY` is explicitly named;
- each total keeps net, gross, timestamp and coverage;
- the words "support" and "resistance" are avoided as facts;
- a missing Greek produces a contribution `null`, not zero.

## Common mistakes

### "GEX is the real gamma of market makers"

Ownership of public positions is not observed.

### "VEX and CEX are flow executed"

These are transformations of OI and Greeks.

### "The three proxies can be added"

They correspond to different shocks and units.

## What this lesson does not establish

These proxies do not allow to know the real books, the rules of coverage or the future behavior of the actors.

## Check your understanding

### Question 1

What impact does GEX normalize here?

### Question 2

What convention of vanna requires F‑44?

### Question 3

Why should the sign be visible?

<details><summary>See responses</summary>

1. A spot movement from `1 %`.
2. Vanna by point of volatility.
3. Because it is supposed and can reverse the entire map.

</details>

## Key takeaway

- F‑43 at F‑45 produce separate proxies;
- units and reference impact are essential;
- the sign convention is not an observation.

## Sources

- OptionMesh F‑43 F‑45;
- Greek management literature;
- methodology OptionMesh Exposure.

## Add to my notes

Write down the three formulas and highlight the different scale factors.

---

# Chapter 15 review — Block 1
1. Write F‑41.
2. What information does the notion of OI not reveal?
3. Write F‑42.
4. What is the difference between DEX and Delta Flow?
5. What spot movement normalizes F‑43?
6. Which unit of vanna uses F‑44?
7. Which time unit uses F‑45?
8. Why do these exposures remain proxies?

<details><summary>See corrected</summary>

1. $OI\times multiplier\times spot$.
2. Owner, clear direction and entry price.
3. $\Delta\times OI_{USD}$.
4. Stock of OI against prints on a window.
5. `1 %`.
6. By point of volatility.
7. A day.
8. Real property and coverage are not observed.

</details>

---

## Essential note — OI notional, DEX, GEX, VEX and CEX

**Reading time:** 3 minutes
**scope:** Lesson 15.1 to Lesson 15.3

## Essentials

$OI_{USD}=OI\times multiplier\times spot$ converts native contracts to a notional scale. Any missing factor produces `null`. The result does not reveal ownership, net direction or entry price.

$DEX=\Delta\times OI_{USD}$ puts delta on a stock-scale basis. It stands out from Delta Flow based on observed prints. Net and gross totals must remain separate: net allows compensation, gross measures absolute magnitude.

GEX applies gamma to a 1% spot move; VEX applies vanna to a one-point volatility move; and CEX applies charm over one day. Their units differ and must not be added together. The positive-call/negative-put convention is an explicit assumption, not observed dealer inventory.

Each calculation retains the model, timestamp, spot, OI, multiplier, Greek, sign convention and coverage. An impossible contribution is not zero. RAW lets you return to source rows; AGGREGATED documents its buckets and conventions.

## Mini glossary

- **notional**: standard economic scale;
- **DEX**: delta applied to the concept;
- **GEX**: proxy gamma for a defined spot shock;
- **VEX**: proxy vanna per volatility percentage point;
- **CEX**: proxy charm per day.

Professional interpretation always starts with scope: the OI snapshot, contributing venues, spot timestamp, model version and treatment of missing rows. Two identical totals may come from very different compositions and should not be considered equivalent without this audit.

## Five review questions

1. What factors make up F‑41?
2. Why do DEX and Delta Flow differ?
3. What additional factor contains GEX?
4. Why don't the proxies add up?
5. What does the sign assumption change?

## Short answers

1. OI, multiplier and spot.
2. The first uses a stock, the second a flow.
3. Spot × `1 %`, with gamma.
4. Their units and shocks differ.
5. The sign of contributions and the aggregated map.

## Sources

- OptionMesh F‑41 F‑45;
- exposure conventions;
- limits of ownership of OI public.

---

# Lesson 15.4 — Why does the sign assumption change the whole exposure map?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 15
**Formulas:** F‑43 to F‑45 and resolution of GEX total

## Objectives

At the end of this lesson, you can:

- distinguish data and ownership assumption;
- calculate net total and gross total;
- explain the effect of a sign reversal;
- define a repriced gamma flip;
- replace causal formulations with proxy formulations.

## Short answer

OI public does not say who owns which side. OptionMesh therefore applies a visible convention, e.g. positive calls and negative puts. Reversing this convention can reverse aggregates without changing any observations.

The gamma flip is a zero of the total GEX after repeating options on a spot grid. It is neither an observed support nor a simple bar interpolation by strike.

## 1. Constant data, variable assumption

Remain constant:

- OI and multiplier;
- source spot at the start;
- Strikes and expiries;
- model parameters;
- Greeks recalculated at each grid spot.

The assumed sign convention may vary. The result therefore depends on the convention as well as the data.

## 2. Net and gross

$$
GEX_{net}(S)=\sum_i GEX_i(S)
$$

$$
GEX_{brut}(S)=\sum_i |GEX_i(S)|
$$

The crude is not negative. The net can pass through zero by compensation.

## 3. Gamma flip

A root $S^*$ such as:

$$
GEX_{net}(S^*)=0
$$

At each candidate spot, $d_1$, gamma and every contribution are recalculated. If there is no sign change across the grid, the flip remains `null`. A numerical root requires a documented bracket and tolerance.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Repeated spot | Net GEX, convention A | Net GEX, reversed convention |
|---:|---:|---:|
| 55 000 | -8 M | +8 M |
| 60 000 | -2 M | +2 M |
| 62 000 | +1 M | -1 M |
| 65 000 | +5 M | -5 M |

Convention A has a bracketed root between `60 000` and `62 000`. Inversion keeps the same zero but reverses the signs. Other more complex conventions can also move the root.

## In OptionMesh

- `CALL_POSITIVE_PUT_NEGATIVE_PROXY` appears in the methodology;
- the flip takes over the wallet at each spot;
- grid, tolerance and root interval are exposed;
- absence of root gives `null`;
- text uses "model zone" or "proxy zero", not "sure support".

## Common mistakes

### "The sign comes from OI"

OI public is a stock without observed directional property.

### "The flip is the strike where two bars cross"

The calculation requires a repeat on a continuous spot variable or a fine grid.

### "Zero GEX imposes a market reaction"

This is a zero of the proxy under assumptions.

## What this lesson does not establish

The card does not prove any book dealers, coverage behavior, support/resistance, or future reaction of the spot.

## Check your understanding

### Question 1

What data changes with a simple inversion of convention?

### Question 2

Why should gamma be repeated?

### Question 3

What to do without changing the sign on the grid?

<details><summary>See responses</summary>

1. The observations do not change; only the assumed sign changes.
2. Gamma depends on the spot and the point of calculation.
3. Show `null`, not invent a root.

</details>

## Key takeaway

- the sign convention can reverse the card;
- the flip is a bracketed root;
- a proxy zone is not an observed force.

## Sources

- methodology OptionMesh GEX;
- catalogue F‑43 at F‑45;
- numerical root search methods.

## Add to my notes

Separate in two columns fixed observations and editable assumptions.

---

# Lesson 15.5 — How do I assess a metric and its model risk?

**Duration:** about 20 minutes
**Prerequisites:** all previous parts
**Formula:** F‑50 with revision of F‑19, F‑33, F‑38, F‑39, F‑48, and F‑49

## Objectives

At the end of this lesson, you can:

- apply a common audit grid;
- calculate an annualized Sharpe ratio;
- align returns and the risk-free rate by frequency;
- distinguish empirical and causal results;
- state a reasoned verdict.

## Short answer

Before relying on a number, identify its source, unit, horizon, formula, assumptions, sample, freshness, stability and behavior when data are missing.

A historical result like Sharpe describes a sample using a method. It does not guarantee future performance.

## Academic formula F‑50 — Annualized Sharpe ratio

**Role:** relate average excess return to return dispersion, then annualize the ratio.

$$
SR=\frac{\bar r-r_f}{s_r}\sqrt N
$$

**Plain-language reading:** subtract the comparable risk-free return from the average return per period, divide by the standard deviation of returns, then multiply by the square root of the number of periods per year.

**Legend:**

- $\bar r$: average sample return per period;
- $r_f$: risk-free at the same frequency;
- $s_r$: standard deviation of returns per period;
- $N$: number of periods per year, such as `365` for daily crypto returns;
- $SR$: annualized ratio dimensionless.

**Assumptions:** comparable returns, a sufficient sample, a stable observation frequency and cautious interpretation of annualization.

## Worked example

Daily returns: average `0.10%`, daily risk-free return `0`, standard deviation `2%`, annualization base `365`.

$$
SR=\frac{0.001}{0.02}\sqrt{365}=0.955
$$

This number describes the sample. With ten observations, it would be very unstable; with repeated intraday refreshments, it would be artificially oversampled.

## Ten-question audit grid

1. What's the primary source?
2. What is the timestamp and freshness?
3. What unit and what standardization?
4. What horizon or what window?
5. What formula and version?
6. What model or sign assumptions?
7. What size and sample coverage?
8. What happens to `null`, rejected inputs and outputs?
9. Is the result stable with reasonable choices?
10. What conclusion is proven, and which is not?

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Map | Critical control | Possible verdict |
|---|---|---|
| IV | source price, thresholds, convergence | valid under model / unavailable |
| VI30 | stripping and framing 30 j | valid / insufficient coverage |
| Sharpe ratio | daily frequency and sample size | stable or fragile description |
| GEX | sign, OI, repricing | documented / non-comparable proxy |
| VPIN | Warmup and calibration | calibrated / warmup |

A verdict is not just "good" or "bad": it indicates the field in which the metric can be read.

## In OptionMesh

- intraday refreshments are reduced to a daily UTC fence for Sharpe;
- Minimum history and window size are displayed;
- methodology and warnings are accessible by module;
- `null`, stale, partial, cached and fallback remain distinct;
- changes in methodology break or annotate the series.

## Common mistakes

### "A high Sharpe ratio guarantees performance"

It depends on the window, frequency and distribution observed.

### "More refreshments give more days"

They are not independent daily observations.

### "A published metric validates its inputs"

Data quality remains a separate control.

## What this lesson does not establish

The audit and Sharpe do not predict future returns, regime stability or causality between metrics and markets.

## Check your understanding

### Question 1

Why should $r_f$ share the frequency of $\bar r$?

### Question 2

Why reduce refreshments to a daily fence?

### Question 3

What difference between stability and causal truth?

<details><summary>See responses</summary>

1. To subtract returns measured over the same period.
2. To avoid counting several times the same day.
3. A measurement can be robust to the parameters without proving a causal relationship.

</details>

## Key takeaway

- a metric is a number accompanied by a methodological contract;
- F‑50 remains historical and depends on the sample;
- quality, stability and causality are three separate controls.

## Sources

- Sharpe, risk-adjusted performance;
- Lo, Sharpe ratio statistics;
- catalogue OptionMesh F‑50;
- methodologies of the OptionMesh modules.

## Add to my notes

Apply the ten questions to a metric of your choice.

---

# Lesson 15.6 — Can an options concept be explained without inventing a strategy?

**Duration:** about 29 minutes
**Prerequisites:** full curriculum
**Formulas:** justified selection of F‑01 at F‑50

## Objectives

At the end of this lesson, you can:

- build a complete contract sheet;
- separate observations, calculations and assumptions;
- link prices, IV, Greeks, flow and exposure;
- cite the unit, source, horizon and applicable bounds;
- draft a synthesis without recommendation.

## Short answer

Yes. A complete explanation describes the contract, data, calculations, conventions, relationships and limitations. It stops before turning these elements into an entry, exit, signal or promise.

The quality of a synthesis is measured by its traceability and by what it refuses to affirm.

## The six-point form

1. **contract**: underlying, type, strike, expiry, style, settlement, multiplier.
2. **Viewed market**: Bid, Ask, Mark, Volume, OI, Source and timestamp.
3. **Valuation**: model, inputs, IV, bounds and numerical result.
4. **Sensibilities**: delta, gamma, vega, theta and units.
5. ** Context**: Smile, term, prints, OI and clearly qualified proxy.
6. **Limitations**: missing data, assumptions, quality and prohibited conclusions.

## Guided demonstration — capstone

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**  
> Dataset: frozen capstone file combining contract, market, valuation, sensitivities and limits.

### 1. Contract

European BTC call, strike `60,000 USD`, expiry in `30 days`, multiplier `0.1 BTC`, settlement according to the venue specification.

### 2. Market observed

Index `59,000`, bid `0.045 BTC`, ask `0.049 BTC`, mark `0.047 BTC`, OI `100 contracts`, timestamp `12:00 UTC`. The midpoint is `0.047 BTC`; it coincides here with the mark without becoming a guaranteed execution price.

### 3. Development

IV is inferred from the stated source price using BSM and local conventions. The solver converges to `62%` after checking the no-arbitrage bounds. This IV is an implicit parameter, not a forecast of RV.

### 4. Sensitivity

Delta `0,48`, gamma `0,00003/USD`, vega `0,06 BTC/point` according to the convention displayed, theta `−0,001 BTC/day`. Each is local and must be recalculated after a large movement.

### 5. Background OptionMesh

The smile of the same expiration places this contract near ATM forward. Two recent prints are observed, but their opening/closing is unknown. OI notional and proxy GEX/VEX/CEX use multiplier, spot and sign assumption declared. VI30 describes a multistrike strip distinct from the contract's IV.

### 6. Limits

quotes can evolve, spread limits executability, model simplifies surface, OI does not reveal property and proxies are not book dealers. The file does not indicate any decision to be taken.

## In OptionMesh

- Contract Look-Up provides identity and specifications;
- Option Chain provides quotes, OI and Greeks;
- Volatility provides smile, term and historical;
- Flow provides public prints and their heuristics;
- VI30 and Exposure provide aggregated measurements with methodology;
- user can record one note per chapter without creating a signal.

## Common mistakes

### "A synthesis must end with an action"

Theoretical training can end with understanding and limitations.

### "All numbers have the same status"

Observed, calculated, interpolated and assumed must remain separate.

### "More metrics means more certainty"

Correlated metrics, or metrics based on the same inputs, are not independent evidence.

## What this lesson does not establish

Capstone does not provide any strategy, signal, recommendation, or certain price or volatility scenarios.

## Check your understanding

### Question 1

What fields describe the contract before any calculation?

### Question 2

Why should the source price of IV be named?

### Question 3

What final sentence respects the theoretical scope?

<details><summary>See responses</summary>

1. Underlying, type, strike, expiry, style, settlement and multiplier.
2. Bid, Ask, Mark and Midpoint can produce different IV.
3. A sentence describing the limits and what remains unknown, without any proposed action.

</details>

## Key takeaway

- a full explanation is not a strategy;
- each source port number, unit, horizon and status;
- the specified limit is part of the knowledge.

## Sources

- All primary sources of the curriculum;
- editorial charter OptionMesh;
- catalogue F‑01 at F‑50;
- Audited methodologies of modules.

## Add to my notes

Write your own sheet in six paragraphs on the frozen file.

---

# Chapter 15 review — Block 2
1. What is the difference between OI and sign assumption?
2. How is a gamma flip defined?
3. Why must gamma be recalculated across the spot grid?
4. Write F‑50 and its time units.
5. Why does Sharpe depend on frequency?
6. Name five audit grid questions.
7. What data status should be separated?
8. What six paragraphs make up the final sheet?

<details><summary>See corrected</summary>

1. OI is observed; the ownership sign is assumed.
2. A root of GEX net replicated according to the spot.
3. Gamma changes with the spot.
4. $(\bar r-r_f)\sqrt N/s_r$, with returns and rates measured over the same period.
5. Average, dispersion and factor $N$ change.
6. Source, freshness, unit, horizon, formula, assumptions, sample, null state, stability and conclusion.
7. Observed, calculated/inferred, interpolated, assumed, missing or rejected.
8. Contract, market, valuation, sensitivities, context and limitations.

</details>

---

## Essential note — Sign conventions, gamma flip, Sharpe and model risk

**Reading time:** 4 minutes
**scope:** Lesson 15.4 to Lesson 15.6

## Essentials

OI public does not reveal ownership of positions. The convention `CALL_POSITIVE_PUT_NEGATIVE_PROXY` is therefore an assumption. Inverse can reverse GEX, VEX and CEX without changing the observations. Net and gross aggregates answer different questions.

A gamma flip is a root $S^*$ of $GEX_{net}(S)=0$. Each option is repriced at every candidate spot because gamma depends on spot. If no valid root exists, the result remains `null`. This model-derived zero is neither observed support nor observed resistance.

The annualized Sharpe ratio is $(\bar r-r_f)\sqrt N/s_r$. Performance and rates must share the same frequency. OptionMesh reduces refreshments to a daily UTC fence and uses $N=365$. Short window, thick tails, autocorrelation and regime change limit interpretation.

The audit grid checks source, freshness, unit, horizon, formula, version, assumptions, sample, treatment of missing data, stability and permitted conclusions. A robust metric does not necessarily establish causality.

The final sheet describes contract, observed market, valuation, sensitivities, context and limits. It distinguishes observation, calculation, interpolation and assumption. It never ends with a market decision.

## Mini glossary

- ** sign assumption**: convention applied to an unknown property;
- **gamma flip**: zero from GEX net;
- **Sharpe ratio**: average excess return relative to return dispersion;
- **model risk**: possible gap between representation and reality;
- **capstone**: cumulative validation file.

## Five review questions

1. What changes when the assumed sign convention is reversed?
2. Why is the flip not a strike?
3. What daily pretreatment applies OptionMesh to Sharpe?
4. What dimensions are checked before a metric?
5. How should a synthesis end without becoming a strategy?

## Short answers

1. Signs of contributions and aggregates, not OI observed.
2. It solves for a root after repricing across spot levels.
3. One UTC fence per day.
4. Source, time, unit, formula, assumptions, sample, missing, stability and conclusion.
5. By limits, unknowns and conditions of validity.

## Sources

- OptionMesh F‑43 F‑45 and F‑50;
- Sharpe and Lo;
- editorial charter OptionMesh.

---

# Guided summary — Chapter 15

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

A final metric is published only if the following chain is traceable: observation → normalization → model → exposure → aggregation → quality → limitation. A missing multiplier, Greek or bracket makes the output `null`, never zero.

### Question 1

What does F‑41 measure?

### Question 2

What is the difference between DEX and Delta Flow?

### Question 3

What shocks do GEX, VEX and CEX represent?

### Question 4

Why is the sign an assumption?

### Question 5

How is a gamma flip calculated?

### Question 6

What does F‑50 measure?

### Question 7

Why should not an intraday history be counted as several days?

### Question 8

What data status do we separate?

### Question 9

What elements make up a final sheet?

### Question 10

What is the limit common to all proxies?

<details><summary>See summary responses</summary>

1. A USD notional of OI.
2. Stock opened against flow of print.
3. Spot `1 %`, IV a point and time one day.
4. The long/short ownership of positions is not public.
5. By taking over contributions on a grid and resolving net zero.
6. Historical excess return per unit of return dispersion, annualized.
7. Refreshments are not independent daily observations.
8. Observed, calculated, interpolated, assumed, missing and rejected.
9. Contract, market, valuation, sensitivities, context and limitations.
10. They represent the contract market without observing all portfolios or the future.

</details>

---

# Capstone final — cumulative issue in 12 questions

1. Identify the contract and its currencies completely.
2. Calculate the remaining time.
3. Sort Bid, Ask, Mark and Midpoint by status.
4. Check applicable bounds and put-call parity.
5. Explain the theoretical price and IV without confusing them.
6. Interpret delta, gamma, vega, and theta with units.
7. Locate the contract on the Smile and Term Structure.
8. Distinguish print, volume and OI.
9. Calculate OI and DEX.
10. Qualify GEX/VEX/CEX as proxies under announced sign.
11. Apply the audit grid to VI30 or VPIN.
12. Write the six paragraphs and a conclusion without recommendation.

## Scale

- Contract identity and units: 15 points;
- calculations and formulas: 25 points;
- provenance and quality: 20 points;
- Greek interpretation and volatility: 20 points;
- limits and neutrality: 20 points.

**Recommended validation threshold:** 80/100, with at least 12/20 on limit and neutrality. This threshold validates an educational understanding, not an ability or authorization to take a financial risk.

---

# Final validation grid — Chapter 15

The game is acquired if the learner knows:

- [ ] write F‑41 to F‑45 and F‑50;
- [ ] calculate notional, DEX, GEX, VEX and CEX;
- [ ] distinguish stock and flow;
- [ ] explain net, crude and sign assumption;
- [ ] define a reprinted gamma flip;
- [ ] audit Sharpe and five metrics of the terminal;
- [ ] separate observation, calculation and assumption;
- [ ] draw up a six-paragraph sheet;
- [ ] cite the boundaries of each family;
- [ ] complete without strategy or recommendation.

## General conclusion of the course

Understanding options is less about memorizing numbers than linking contract, payoff, time, volatility, sensitivities, microstructure and data quality. OptionMesh organises these relations. The training learns to read them accurately, to verify their assumptions and to leave unknown any information that the data do not prove.
