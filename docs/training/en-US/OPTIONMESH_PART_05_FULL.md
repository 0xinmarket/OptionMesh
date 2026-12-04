# OptionMesh Academy — Chapter 6: Open interest, activity and Market Tide

**Duration:** 48 minutes
**Prerequisites:** Chapter 4 and Chapter 5
**Dataset:** `oi-btc-two-snapshots-v1` — no live data

# Lesson 6.1 — How do I read OI Explorer?

**Duration:** 12 minutes

## Objectives

- see OI by strike, expiry, type and venue;
- distinguish contracts and standard units;
- calculate an OM-F05;
- describe a concentration without owner.

## Short answer

OI Explorer presents a snapshot of open contracts reported by sources. OI is distributed by strike, expiry, call or put, and venue. It does not reveal the owner, entry price or hedge.

## Formula sheet OM-F05 — Conceptual USD OI notional

$$OI_{USD}=OI_{contracts}\times multiplier\times spot$$

For 610 contracts, multiplier 0.10 BTC and spot 71 250 USD: `4 346 250 USD`. The result varies with the spot and is not a liquidation value.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Expiry | Strike | Type | OI contracts | OI BTC | Coverage |
|---|---:|---|---:|---:|---|
| 25SEP26 | 70 000 | C | 610 | 61 | A+B |
| 25SEP26 | 70 000 | P | 420 | 42 | A+B |
| 30OCT26 | 80 000 | C | — | — | B absent |

It can be said that the first line has more OI reported in this scope. You can't tell who owns it or why.

## In OptionMesh

Filters change the universe. The banner preserves the snapshot, mode, venues and unit. A missing bar remains missing; it is not drawn at zero.

## Common mistakes

- call OI "volume";
- adding contracts with different multipliers;
- turning notional into real bet;
- assign the concentration to dealers.

## What this screen does not establish

A concentration of OI does not constitute support, resistance or expected direction.

## Check your understanding

1. Calculate OI BTC of 610 contracts. 2. Calculate OM-F05. 3. What do we know about the owner?

<details><summary>Reply</summary>

1. 61 BTC. 3. Nothing from OI public alone.

</details>

## Key takeaway

- OI is a point-in-time stock of open contracts.
- The multiplier conditions aggregation.
- Conceptual and property are distinct.

## Sources

OI Explorer and contracts from venue.

## Add to my notes

Describe the first line with scope, unit and limit.

---

# Lesson 6.2 — Volume, trades, OI and change in OI: why are they four different objects?

**Duration:** 12 minutes

## Objectives

- differentiate flow and stock;
- explain a variation in OI;
- refuse volume/open equivalence;
- align periods.

## Short answer

Prints are events. Volume aggregates activity over a period. OI is a snapshot of open contracts. A change in OI compares two snapshots. None of these measures alone reveals how many transactions opened or closed a position.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

OI to 00:00: 1000 contracts. Volume of the day: 100. OI to 24:00: 1 020. Change: +20.

Several sequences of openings, closures and transfers are compatible with these figures. Volume 100 does not involve +100 OI or 100 new buyers.

| Subject matter | Horizon |
|---|---|
| 14 selected prints | Timed events |
| Volume 100 | 24 h period |
| OI 1,020 | Final snapshot |
| variation +20 | difference between snapshots |

## In OptionMesh

Chain and OI Explorer show OI; Live/Interval show the chosen activity. The timestamps and windows shall be aligned before a common sentence.

## Common mistakes

- describe every print as a new position;
- subtract snapshots from different coverage;
- compare a 24-hour volume to an old OI;
- assign the variation to an actor type.

## What this screen does not establish

The net change does not reconstitute the gross opening and closing flow.

## Check your understanding

1. What is the change in OI? 2. Does the volume prove that 100 positions were opened? 3. Why compare snapshots?

<details><summary>Reply</summary>

1. +20. 2. No. 3. A missing venue can create a false variation.

</details>

## Key takeaway

- Prints and volume are flow; OI is a stock.
- Net change and gross activity differ.
- Both snapshots must be comparable.

## Sources

Definitions OI/volume from venues and Options Industry Council.

## Add to my notes

Write a possible sequence compatible with volume 100 and variation +20 and note that it is not observable.

---

# Lesson 6.3 — What does Market Tide bring together?

**Duration:** 12 minutes

## Objectives

- identify screen series;
- separate premium period and OI from snapshot;
- align calls, puts and expiries;
- read a juxtaposition without causality.

## Short answer

Market Tide compares the premium activity selected with the measures of OI. It facilitates visual comparison, but both families can have different horizons and frequencies.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

OI snapshot 00:00 UTC: calls 61 BTC, puts 42 BTC. Window Flow A 00:00–12:00: premium call +18 000 USD, put -7,000. Window B 12:00–24:00: call−4,000, put +11,000. The same OI accompanies two different activity windows.

The correct wording specifies: "signed premium observed during the window" and "OI of snapshot". To say that OI caused the inverse premium the order of evidence.

## In OptionMesh

The ticker, expiry, type, window and time OI must remain visible. The curves and bars have a tabular alternative.

## Common mistakes

- believe that the series are synchronous;
- confused signed premium with total premium;
- mix expiries;
- read visual proximity as a causal relationship.

## What this screen does not establish

Market Tide does not prove any conviction, opening of position, or causality between OI and prints.

## Check your understanding

1. Which OI accompanies both windows? 2. Do Premiums have the same horizon? 3. Which sentence should quote the snapshot?

<details><summary>Reply</summary>

1. 61 BTC calls, 42 BTC puts. 2. No, two half days. 3. Any comparison with OI.

</details>

## Key takeaway

- Market Tide juxtaposes objects of different times.
- The snapshot OI should be named.
- A graphic proximity does not prove a cause.

## Sources

Market Tide and window contracts.

## Add to my notes

Write a description of window B without using "feeling".

---

# Lesson 6.4 — What can Market Tide not tell us?

**Duration:** 12 minutes

## Objectives

- distinguish simultaneousity and causality;
- list the main unknowns;
- propose several compatible explanations;
- conclude with a limit.

## Short answer

A joint increase in observed premium and ΔOI does not prove a new directional conviction. Opening or closing status, other legs, account ownership, hedges and, sometimes, exact snapshot alignment remain unknown.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Image: premium call ask-side raised between 10:00 and 11:00; OI call greater than the next snapshot.

Three compatible explanations:

1. some transactions have opened calls;
2. participants closed shorts while others opened elsewhere;
3. the change from OI comes in part from contracts or venues not visible in the print subset.

We don't choose a story without additional data.

## In OptionMesh

Use the grid: scope, source, time, status, unit, boundaries. If the snapshots are not comparable, stop the sentence before causality.

## Common mistakes

- choose the most intuitive story;
- forget that a print may contain multiple legs;
- treat ask-side as net portfolio purchase;
- present an assumption as a conclusion.

## What this screen does not establish

It does not establish who initiated the activity, predict future direction, or provide a strategy.

## Check your understanding

1. Why do three stories remain possible? 2. What opening data is missing? 3. How to complete the synthesis?

<details><summary>Reply</summary>

1. Public data are under-determined. 2. The opening/closing status per transaction. 3. By limits and unknowns.

</details>

## Key takeaway

- Several mechanisms produce the same image.
- A plausible story is not evidence.
- The limit is part of the synthesis.

## Sources

Market Tide methodology and causal charter.

## Add to my notes

Write two incompatible explanations but compatible with the image.

---

# Chapter 6 review — Block 1
1. Is OI a flow? 2. What does OM-F05 calculate? 3. What quantity do 610 contracts with a 0.10 multiplier represent? 4. Is the result a liquidation value? 5. Does a volume of 100 imply a +100 change in OI? 6. What does a change in OI compare? 7. Must two snapshots have the same coverage? 8. Does OI reveal the owner?

<details><summary>Corrected</summary>

1. No. 2. A USD notional. 3. 61 BTC. 4. No. 5. No. 6. Two stocks. 7. Yes. 8. No.

</details>

## Essential note — Read open interest

## Essential note

open interest is a stock published by snapshot. OI Explore distributes it by ticker, expiry, strike, type and venue. Contracts must be standardized by their multiplier before economic aggregation. The notional `OI × multiplier × spot` gives a scale in USD; it varies with the spot and does not represent any premium, margin or liquidation value.

Prints are events; volume sums activity over a period; OI snapshots open contracts; the change in OI compares two snapshots. Volume and net change do not count gross openings or closings. Snapshots must share the contract, unit, venue, publication time and coverage.

## Common mistakes

- Confound volume and OI;
- add different multipliers;
- assign OI to dealers;
- take notional for committed capital;
- Compare incompatible snapshots.

## Review questions

1. Define OI. 2. What does OM-F05 do? 3. Volume/variation difference? 4. Why align snapshots? 5. What does OI not reveal?

# Chapter 6 review — Block 2
1. Market Tide juxtaposes what items? 2. Do they still have the same horizon? 3. Is Premium signed P&L? 4. Does a joint increase prove conviction? 5. Cit two unknowns. 6. Does a graphic proximity prove a cause? 7. Should we quote expiry? 8. How to conclude a synthesis?

<details><summary>Corrected</summary>

1. Premium activity and OI. 2. No. 3. No. 4. No. 5. Opening/closing, other legs, ownership and hedging. 6. No. 7. Yes. 8. State the limits.

</details>

## Essential note — Activity and Market Tide

## Essential note

Market Tide brings the premium business together and OI. The first object belongs to a print window; second to a snapshot. The screen helps to compare, but does not erase this temporal difference.

A common visual variation has several compatible explanations. Transactions may open, close or offset positions; other legs or venues may be missing; OI can be published after the window. Without this information, a directional narrative remains an assumption.

The correct reading is called ticker, expiry, venues, flow, OI, unit and status of series. It describes simultaneousity or divergence and then stops before causality.

## Common mistakes

- treat series as synchronous;
- Choose the most attractive story;
- ignore multi-leg structures and hedges;
- turn the ask side into a net position.

## Review questions

1. What horizons should be named? 2. What does signed premium mean? 3. Why several stories? 4. What evidence is missing? 5. What final sentence respects the scope?

# Guided summary — Chapter 6

Explain volume 100, OI from 1000 to 1,020 and premium ask-side high. The compliant response describes three objects, their windows and variation +20, and then refuses to deduce 100 openings or directional conviction.
