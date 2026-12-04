# OptionMesh Academy — Chapter 8: Greeks and exposure proxies

**Duration:** 70 minutes
**Level:** Intermediate
**Prerequisites:** Chapter 4 and Greeks bases
**Dataset:** `exposure-btc-v1` — no live data

# Lesson 8.1 — What do GEX, DEX, Vanna and Charm show?

**Duration:** 12 minutes

## Objectives

- moving from a contractual Greek to an exposure;
- recognize OI, multiplier and spot as entries;
- read strike, expiry and unit;
- distinguish sensitivity and observed position.

## Short answer

The module transforms Greeks from contracts and OI into aggregate exposures. DEX describes an exposure delta standardized, GEX an exposure gamma, Vanna and Charm cross or temporal sensitivities according to the conventions displayed. These are model proxies, not observed book dealers.

## Formula sheet OM-F06 — Exposure aggregation

$$E_{group}=\sum_i Greek_i\times OI_i\times multiplier_i\times normalization_i\times sign_i$$

Standardization and sign depend on metrics. Each result must display its unit. A reproducible sum may remain economically hypothetical if the sign of the holders is not observed.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Contract | Delta | Gamma / USD | OI | Mult. BTC |
|---|---:|---:|---:|---:|
| Call 70k | 0,55 | 0,000030 | 100 | 0,10 |
| Put 70k | −0,45 | 0,000031 | 80 | 0,10 |

Prior to USD standardization and proxy sign, the weighted contractual exposures delta are worth `5,5 BTC-delta` and `−3,6 BTC-delta`. The calculation describes the sensitivity of the public stock under convention, not the identity of its holders.

## In OptionMesh

The module lets the user change ticker, mode, venues, expiry, measurement and, in some views, the sign assumption. The methodology banner and unit are part of the chart.

## Common mistakes

- describe GEX as an observed market-maker position;
- omit the multiplier or unit;
- adding Greeks from different conventions;
- take a total for a forecast.

## What this screen does not establish

A positive or negative bar does not prove support/resistance, inventory, or future movement.

## Check your understanding

1. Which entries use OM-F06? 2. Why is the result a proxy? 3. How much is the delta weighted call?

<details><summary>Reply</summary>

1. Greek, OI, multiplier, standardization and sign. 2. Sign and property are not observed. 3. 5.5 BTC-delta.

</details>

## Key takeaway

- Contract Greeks become aggregates under conventions.
- OI public is not an inventory dealer.
- Unit and assumption accompany the value.

## Sources

Methodology GEX/DEX/Vanna/Charm and courses Options Chapter 15.

## Add to my notes

Write OM-F06 entries in sequence.

---

# Lesson 8.2 — Why does the sign assumption change the whole map?

**Duration:** 14 minutes
**Prerequisites:** Lesson 8.1

## Objectives

- identify the assumed sign convention;
- compare two conventions;
- include gamma flip as a model result;
- refuse labels too assertive.

## Short answer

OI does not say who is long or short. To display a signed exposure, the model applies a convention. If this convention is reversed, the card's sign may reverse without any market observation changing.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Strike | GEX under convention A | GEX under Convention B |
|---:|---:|---:|
| 65 000 | +0.8 M | -0.8 M |
| 70 000 | +1.2 M | -1.2 M |
| 75 000 | -0.5 M | +0.5 M |

Convention A: positive calls, negative puts. Convention B: reverse every sign. The aggregate exposure changes sign, but its zeros, sometimes referred to as gamma flips, stay at the same prices: multiplying the whole function by −1 does not move its roots. Changing only some relative position assumptions can move the roots. The OI, Greeks and spots are identical.

## In OptionMesh

The wording should include `proxy`, `model estimate` or equivalent. The displayed zones are model regions, never confirmed support or resistance levels.

## Common mistakes

- hide the convention in a distant or unrelated control;
- present a gamma flip as a causal price level;
- compare values calculated under different sign conventions;
- treat a widely used convention as an observed fact.

## What this screen does not establish

The chosen sign does not reveal the real sign of the portfolios.

## Check your understanding

1. What changes between A and B? 2. Do the source data change? 3. What does gamma flip represent?

<details><summary>Reply</summary>

1. Sign convention. 2. No. 3. A zero of the proxy under the chosen convention.

</details>

## Key takeaway

- The sign is a structural assumption.
- A reversed card can use the same observations.
- Gamma flip is a proxy result.

## Sources

Proxy methodology and charter GEX.

## Add to my notes

Write a correct legend for Map A.

---

# Lesson 8.3 — How do I compare the venues in Venue Exposure?

**Duration:** 14 minutes

## Objectives

- align units and multipliers;
- distinguish exposure gap and coverage;
- read a partial venue;
- Compare compatible expiries.

## Short answer

Venue Exposure compares proxies produced from each venue's public data. Differences can arise from market coverage, listed contracts, multipliers, snapshot timing or missing data. Standardization makes units comparable; it does not make coverage identical.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Venue A: 100 contracts × 0.10 BTC = 10 BTC OI. Venue B: 20 contracts × 1 BTC = 20 BTC OI. Measured in contracts, Venue A appears larger; after multiplier normalization, Venue B carries more BTC OI. However, the 75k strike is missing from Venue B.

| Venue | OI contracts | OI BTC | Coverage |
|---|---:|---:|---|
| A | 100 | 10 | 65k/70k/75k |
| B | 20 | 20 | 65k/70k; 75k absent |

The total comparison includes `B partial`.

## In OptionMesh

The table or graph displays venues, units, mode, expiry and coverage. An absent venue is not a zero bar.

## Common mistakes

- compare number of contracts;
- forget the strike lists;
- hide the venue in the total;
- assign the difference to participants without proof.

## What this screen does not establish

A more exposed venue in the proxy is not necessarily more risky or directional.

## Check your understanding

1. Which venue has the most OI BTC? 2. Why does B remain partial? 3. Is an absent bar worth zero?

<details><summary>Reply</summary>

1. B. 2. Strike 75k missing. 3. No.

</details>

## Key takeaway

- Normalize before comparing.
- Coverage and magnitude are two distinct axes.
- An absence remains visible.

## Sources

Greek exposure, multipliers and multi-venue normalization.

## Add to my notes

Explain why 20 contracts can exceed 100 contracts.

---

# Lesson 8.4 — How do I read Exposure Table?

**Duration:** 15 minutes

## Objectives

- read a strike × expiry cell;
- reconstruct lines, columns and totals;
- detect an absent value;
- maintain measurement, unit and sign.

## Short answer

Exposure Table places the strikes on one axis and the expiries on the other. Each cell aggregates the selected measurement for this intersection. Totals are reliable only if the cells share convention, unit and coverage.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

GEX proxy in M USD:

| Strike / Expiry | Sep | Oct | Total visible |
|---|---:|---:|---:|
| 65k | +0,4 | +0,2 | +0,6 |
| 70k | +0,8 | — | partial +0.8 |
| 75k | −0,3 | +0,1 | −0,2 |

The total Oct column cannot be presented as complete due to 70k. The missing cell is not zero. The sum of the visible values remains computable but must be named `visible partial`.

## In OptionMesh

The measurement selection changes the unit of all cells. The details must allow to find the source contracts. Positive/negative colours are accompanied by a text sign.

## Common mistakes

- keep the former unit title after changing the metric;
- sum `—` as zero;
- read a color without a sign;
- compare different snapshot cells.

## What this screen does not establish

An extreme cell is neither guaranteed price level nor observed concentration of an actor.

## Check your understanding

1. What visible total for 75k? 2. Why is 70k partial? 3. Can we give a full Oct total?

<details><summary>Reply</summary>

1. -0.2 M. 2. Oct is missing. 3. No.

</details>

## Key takeaway

- A cell has two coordinates and one measurement.
- Totals inherit absences.
- The source detail remains accessible.

## Sources

Exhibit Table and aggregation contracts.

## Add to my notes

Recalculate all visible totals and mark those that are partial.

---

# Lesson 8.5 — What does Delta Flow measure?

**Duration:** 15 minutes

## Objectives

- turn a print into delta notional;
- explain the sign convention;
- aggregate a window;
- distinguish flow calculated and position.

## Short answer

Delta Flow applies the delta of a contract to the economic size of a print, then a sign linked to the apparent side and the convention of the module. It measures a transformation of the selected transactions, not delta net of a public portfolio.

## Formula sheet OM-F07 — Delta notional of a print

$$DN=side_sign\times delta\times size\times multiplier\times spot$$

The exact size and multiplier agreements follow the contract. An unknown side produces an unsigned or unavailable delta according to methodology.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Call delta 0.55; size 2 contracts; multiplier 0.10 BTC; spot 71,250; ASK side therefore sign +: `+7,837.50 USD-delta`. If the side changes to BID under the opposite convention, the result becomes `−7,837.50` without changing the contract.

Five window prints give +7 837.5; -4,200; +2 100; unknown side; +1,000. The total signed exploitable is +6,737.5 and the unknown print remains separate.

## In OptionMesh

The module displays ticker, window, venues, Greek source, convention and freshness. The aggregates allow to return to the prints.

## Common mistakes

- call Delta Flow "net demand";
- force the sign on an unknown side;
- use an delta of another timestamp;
- Confound USD-delta with premium USD.

## What this screen does not establish

Delta Flow does not reveal the hedges, other legs, or post-transaction portfolio delta.

## Check your understanding

1. Calculate OM-F07. 2. What changes when the print is classified as BID? 3. Why does the unknown print remain separate?

<details><summary>Reply</summary>

1. +7 837.50 USD-delta. 2. The sign under the stated convention. 3. The sign cannot be justified from public data alone.

</details>

## Key takeaway

- Delta Flow is calculated from print and Greeks.
- The apparent side conditions the sign.
- It does not represent a net portfolio.

## Sources

Delta Flow and Greeks Conventions OptionMesh.

## Add to my notes

Write each OM-F07 factor with its unit.

---

# Chapter 8 review — Block 1
1. Does OM-F06 use OI? 2. Is an aggregate Greek observed? 3. Why is the sign assumed? 4. Do the data change between conventions A and B? 5. Is gamma flip an observed position? 6. Does GEX prove support or resistance? 7. Should the unit be visible? 8. What does OI represent?

<details><summary>Corrected</summary>

1. Yes. 2. No, it is calculated. 3. The long/short ownership is missing. 4. No. 5. No. 6. No. 7. Yes. 8. A declared stock without an identified owner.

</details>

## Essential note — Sensitivity and Assumptions

## Essential note

GEX, DEX, Vanna and Charm combine contractual sensitivities with OI, multipliers, standardization and sign. Greeks and OI are entries; exposure is calculated. Since the sign of the holder or dealer is not public, any directional card depends on a convention.

Globally reversing every exposure sign reverses the map but preserves its zero crossings. Changing relative contract weights can move gamma flip. A result must therefore display measurement, unit, scope, snapshot and assumption. The terms support, resistance or dealer position are too assertive.

## Common mistakes

- Confound sensitivity and inventory;
- hide the sign;
- add different units;
- turning a zero model into a causal level.

## Review questions

1. Which inputs does OM-F06 use? 2. Why is the result a proxy? 3. What changes the sign? 4. What is a gamma flip? 5. Which statement is forbidden?

# Chapter 8 review — Block 2
1. Should multipliers be normalized? 2. Is an absent venue worth zero? 3. What does an Exhibit Table Cell mean? 4. Do totals inherit absences? 5. What does OM-F07 calculate? 6. Is Delta Flow a net wallet? 8. Are Premium and USD-delta the same unit?

<details><summary>Corrected</summary>

1. Yes. 2. No. 3. An aggregate strike × expiry measurement. 4. Yes. 5. A signed delta. 6. The conventional sign. 7. No. 8. No.

</details>

## Essential note — Exposure Views

## Essential note

Venue Exposure compares proxies by source. Contract counts, underlying units and USD become comparable only after applying multipliers and conversions. Different coverage may explain a different magnitude; that difference must remain visible.

Exposure Table organizes a measurement by strike and expiry. Each cell has a unit, a sign and a snapshot. An absence makes the totals partial. Visible values can be added if they are named as such.

Delta Flow transforms print with delta, size, multiplier, spot and apparent side. The result depends on the quote and Greek chosen. It does not give the participant's net delta.

## Common mistakes

- compare gross contracts;
- hide coverage;
- sum the absences;
- force the sign;
- Confound premium and delta notional.

## Review questions

1. Why normalize? 2. How to treat a partial venue? 3. What does a cell mean? 4. What OM-F07 entries? 5. What doesn't Delta Flow reveal?

# Guided summary — Chapter 8

Describe GEX of +1.2M at 70k, an absent October cell and Delta Flow of +6,737.5. The answer must use "proxy", cite the sign convention and avoid claims about support, dealer inventory or net demand.
