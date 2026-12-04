# OptionMesh Academy — Chapter 4: Find, read and verify a contract

**Duration:** 65 minutes
**Level:** starting to intermediate
**Prerequisites:** Chapter 3
**Main game:** `contracts-btc-2026-v1` — 24 contracts BTC, three expiries, two venues, no live data

# Lesson 4.1 — How do I use Options Screener without treating it as a ranking?

**Duration:** 12 minutes

## Objectives

- define the universe of a filter;
- read a result without turning it into a recommendation;
- distinguish filtering from market quality;
- check units before sorting.

## Short answer

Screener options reduces a catalog according to declared criteria. It meets "what contracts meet these conditions? "What contract should be chosen?" A filtered result may remain old, weakly liquid, partial or economically different from another result.

## Courses explained

Filters include ticker, venue, expiry, DTE, strike, type, IV, volume and OI. Sorting reorders the retained rows; it does not change the universe. Before numeric sorting, check the unit and field coverage.

A screener at `volume ≥ 10` does not measure full liquidity: spread, depth, hour and the venue remain necessary. An `IV ≥ 60 %` filter says nothing about an expected direction.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Initial universe: 24 contracts. Filter BTC + expiry 25SEP26: 8. Add `type=call`: 4. Add `volume ≥ 10 BTC normalized`: 2.

| Contract | Venue | Volume | OI | IV | Spread |
|---|---|---:|---:|---:|---:|
| BTC-25SEP26-70000-C | A | 14.2 BTC | 61.0 BTC | 62 % | 4,1 % |
| BTC-25SEP26-80000-C | B | 18.0 BTC | — | 68 % | 11,8 % |

The second contract comes first by volume, but its OI is absent and its spread wider. The screener does not allow any global ranking "best/worst".

## In OptionMesh

The header must preserve the mode, venues, snapshot and result count. Opening a row reveals detailed context; it does not select the contract for an action.

## Common mistakes

- label a sort order as "opportunities";
- compare gross volume and standard volume;
- forget that an absent field can exclude a line;
- take an arbitrary threshold for a market rule.

## What this screen does not establish

The Screener recommends no strike, no expiry and no sense of position.

## Check your understanding

1. What question does the Screener solve?
2. Does the largest volume mean the most liquid contract?
3. Why does the second result require a reservation?

<details><summary>Reply</summary>

1. Which contracts meet the criteria? 2. No. 3. OI absent and wide spread.

</details>

## Key takeaway

- Filtering is not recommended.
- Sorting does not change the boundaries of the fields.
- Universe, units, snapshots and exclusions must remain visible.

## Sources

Screener options, string schema and neutrality charter.

## Add to my notes

Write a descriptive sentence for each of the two results without using "good", "bad" or "opportunity".

---

# Lesson 4.2 — How do I read the Options Chain matrix?

**Duration:** 14 minutes
**Prerequisites:** Lesson 4.1 and databases call/put

## Objectives

- read expiry and central strike;
- distinguish call and put columns;
- locate ATM;
- name source and unit of a cell.

## Short answer

Options Chain organizes an expiry around a column of strikes. Calls are shown on one side and puts on the other. Each row brings together two different contracts that share the same strike and expiry. The ATM row is a structural benchmark close to spot, not a recommendation.

## Courses explained

The vertical navigator chooses expiry. The matrix presents Bid, Ask, Mark, IV, Volume, OI and, according to the diagram, Greeks. The central strike is a contractual property. The colours call/put code the type; the Flow gradient locates ATM.

A cell must read with its full header. `62` under IV means 62 %, while `62` under OI can mean 62 contracts or units standardized according to mode. The enlarged columns scroll horizontally instead of reducing the text.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Expiry 25SEP26, spot 71,250 USD, snapshot 12:01:42 UTC.

| Call bid/ask | Call IV | Strike | Put IV | Put bid/ask |
|---:|---:|---:|---:|---:|
| 9 900 / 10 100 | 62 % | 70 000 | 64 % | 8 550 / 8 750 |
| 5 200 / 5 450 | 66 % | 75 000 | 67 % | 11 800 / 12 100 |

70,000 is the closest line to the spot in this table and receives the ATM. The call and put remain two separate instruments.

## In OptionMesh

Check ticker, mode, venues, expiration active and spot. The bar status summarizes scope, number of lines and snapshot. A detailed click must keep the exact contract, not just the strike.

## Common mistakes

- read a line as a single contract;
- confuse strike and spot;
- consider ATM as "best";
- compare two IV without checking price type and source.

## What this screen does not establish

The Chain does not reveal who holds the OI, the intention behind the quotes nor a guaranteed execution price.

## Check your understanding

1. How many contracts contain a complete bilateral line?
2. Why is 70,000 located ATM?
3. Does the Flow gradient have a bullish meaning?

<details><summary>Reply</summary>

1. Two, one call and one put. 2. This is the closest strike to the spot in the example. 3. No, it's a structural landmark.

</details>

## Key takeaway

- Expiry, strike and side identify the cell.
- ATM identifies a local reference point; it is not a recommendation.
- Each number depends on its header, unit and source.

## Sources

Chain options, Ledger Carbon design and contract schemes.

## Add to my notes

Describe the first line by separately naming call and put.

---

# Lesson 4.3 — Bid, ask, mark, midpoint and last price: what does each mean?

**Duration:** 13 minutes

## Objectives

- define five current prices;
- calculate the OM-F02 midpoint;
- explain a last price excluding spread;
- choose a precise wording for each price.

## Short answer

Bid and Ask form a quote. Midpoint is their average when valid. The mark is a reference published or constructed by the venue. The last price comes from a previous print. These values may differ without contradiction.

## Formula sheet OM-F02 — Midpoint

$$M=(Bid+Ask)/2$$

For `9 900 / 10 100`, the midpoint is `10 000 USD/BTC`. The unit remains that of the quote. The formula is invalid if one side is missing, the quote is crossed, or the two sides do not refer to the same contract at the same moment.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Time | Subject matter | Value |
|---|---|---:|
| 11:58:04 | last print | 10 420 |
| 12:01:42 | bid | 9 900 |
| 12:01:42 | Ask | 10 100 |
| 12:01:42 | midpoint | 10 000 |
| 12:01:42 | mark venue | 10 030 |

The last price is above the current quote because it was recorded more than three minutes earlier. It is not necessarily "false"; it describes a different moment.

## In OptionMesh

Headers and details must distinguish LAST, BID, ASK, MID and MARK. An IV must keep the reverse price: mark IV, mid IV or trade IV.

## Common mistakes

- call mark "real price";
- use last as a current quote;
- calculate a midpoint on an invalid quote;
- assume that theask is a guaranteed price for any size.

## What this screen does not establish

None of these prices guarantees future performance or discloses the reasons for the contract.

## Check your understanding

1. Calculate the midpoint.
2. Why is last out of spread?
3. What IV name if it reverses the mark?

<details><summary>Reply</summary>

1. 10,000. 2. The timestamps differ. 3. Mark IV.

</details>

## Key takeaway

- Several prices coexist because they serve different roles.
- The hour always accompanies the price.
- The name of IV keeps its source price.

## Sources

quote schemes OptionMesh and venue.

## Add to my notes

Write five definitions of one line, one by price type.

---

# Lesson 4.4 — How do I read Contract Look-Up?

**Duration:** 14 minutes

## Objectives

- complete a contract symbol;
- check multiplier, settlement and expiration time;
- link quotes, OI and print;
- produce a full contractual sentence.

## Short answer

Contract Look-Up brings together the identity and context of a specific instrument. The symbol often gives underlying, date, strike and type; the sheet adds style, time, multiplier, settlement, venue, related quotes and observations.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Field | Value |
|---|---|
| Symbol | BTC-25SEP26-70000-C |
| Style | European |
| Expiry | 25 September 2026, 08:00 UTC |
| Multiplier | 0.10 BTC |
| Settlement | USD cash according to venue index |
| Venue | A |
| Bid/ask | 9 900 / 10 100 USD/BTC |
| OI | 610 contracts = 61 BTC |
| Last print | 11:58:04 UTC, 10 420 USD/BTC, 0.20 BTC |

Full sentence: "European BTC call with a USD 70,000 strike, expiring on 25 September 2026 at 08:00 UTC, with a 0.10 BTC multiplier and cash settlement in USD according to Venue A's index."

The symbol alone does not prove the style, the hour or the multiplier.

## In OptionMesh

The CONTRACT search and Chain/Flow actions open this module with the targeted instrument. Details should be displayed on underlying if the symbol is ambiguous or standardized.

## Common mistakes

- deduce the ticker multiplier;
- read a date without time or time zone;
- confuse OI with contracts and OI;
- associate the last print with the current owner of OI.

## What this screen does not establish

The sheet describes the contract and related public data. It does not constitute an individual position.

## Check your understanding

1. What essential information is missing from the symbol?
2. How many BTC represent 610 contracts?
3. Does the last print reveal the OI of its participant?

<details><summary>Reply</summary>

1. Style, time, multiplier, rules and rules of venue. 2. 61 BTC. 3. No.

</details>

## Key takeaway

- The symbol is an index, not the whole specification.
- Multiplier and settlement are economic.
- quotes, OI and prints keep their timestamps and units.

## Sources

Contract Look-Up and contractual documentation from venues.

## Add to my notes

Copy the contractual sentence without consulting the table.

---

# Lesson 4.5 — How do I check consistency across Screener, Chain and Look-Up?

**Duration:** 12 minutes
**Prerequisites:** Lesson 4.1 to Lesson 4.4

## Objectives

- apply a divergence checklist;
- distinguish expected difference and anomaly;
- align contract, mode, time and unit;
- draft a reproducible diagnosis.

## Short answer

Before concluding a bug, align: standard symbol, ticker, expiry, venue, mode, timestamp, unit, multiplier and field definition. If everything is identical and incompatible values persist, document the anomaly.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Apparent divergence | Cause |
|---|---|
| Screener volume 14.2; Chain volume 142 | BTC standard versus 0.10 contracts BTC |
| Chain OI 610; Look-Up OI 600 | snapshots 12:01:42 and 11:45:00 |
| Screener IV 62; Look-Up IV 63 | mark IV vs mid IV |
| Chain strike 70,000; Look-Up 7,000 | same declared unit, same contract | actual anomaly |

The first three differences are explained. The fourth is incompatible after alignment and should be reported with the URL, snapshots and symbol.

## In OptionMesh

Use visible metadata and source detail. A capture without headers or contextrow makes the diagnosis weaker.

## Common mistakes

- compare similar but not identical wordings;
- ignore rounding;
- report a bug without timestamp;
- Mentally "correct" a real anomaly.

## What this screen does not establish

An explained discrepancy does not prove that all the module data are correct; it resolves only the comparison studied.

## Check your understanding

1. Why do 14,2 and 142 match?
2. What difference explains 610 versus 600?
3. What line should be reported?

<details><summary>Reply</summary>

1. Multiplier 0.10 BTC. 2. Snapshots 3. Strike 7,000 against 70,000.

</details>

## Key takeaway

- Definition, unit and time before comparison.
- A difference explained is not an anomaly.
- A reproducible bug keeps all metadata.

## Sources

API contracts, module diagrams and diagnostic procedure OptionMesh.

## Add to my notes

Write the complete consistency checklist.

---

# Chapter 4 review — Block 1
1. Does a Screener recommend a contract?
2. How many contracts in a complete Chain line?
3. Is ATM a signal?
4. Calculate the midpoint of 9 900/10 100.
5. Why can last be off spread?
6. Should an IV name its source price?
7. Does a sorting change the filtered universe?
8. Does the spread guarantee a price for any size?

<details><summary>Corrected</summary>

1. No. 2. Two. 3. No. 4. 10,000. 5. A different timestamp. 6. Yes. 7. No. 8. No.

</details>

## Essential note — Discover and read a contract

## Essential note

Options Screener narrows a universe according to stated criteria. It does not rank contracts by overall quality or make recommendations. Each result preserves the mode, venues, snapshot and units. Volume, OI, IV and spread describe different dimensions.

Options Chain organizes an expiration around a column of strikes. Each complete line contains a separate call and put. The ATM field locates the strike near the spot; the Flow gradient is structural and not directional. Each cell reads with its side, head, unit and source.

Bid and Ask form the quote. Midpoint is their average under conditions of validity. The mark is a reference to venue. Last is a previous print. Several prices may therefore coexist. An IV always keeps its source price.

## Common mistakes

- take a filter for a recommendation;
- read a Chain line as a single instrument;
- confuse strike and spot;
- treat last or mark as guaranteed performance;
- o issue the timestamp.

## Review questions

1. What question does a Screener ask?
2. How do I identify a Chain cell?
3. What does ATM mean?
4. When is OM-F02 valid?
5. Why can last and Ask diverge?

# Chapter 4 review — Block 2
1. Does the symbol still contain the multiplier?
2. Why does expiration count?
3. 610 contracts at 0.10 BTC represent how much?
4. Does OI reveal an owner?
5. Which fields align between screens?
6. 14.2 Can BTC and 142 contracts match?
7. Are Mark IV and mid IV necessarily equal?
8. What to do with an anomaly?

<details><summary>Corrected</summary>

1. No. 2. It sets the remaining time. 3. 61 BTC. 4. No. 5. Contract, mode, venue, time, unit, multiplier and definition. 6. Yes. 7. No. 8. URL, captures, context, timestamps and steps.

</details>

## Essential note — Check a contract sheet

## Essential note

Contract Look-Up completes the symbol with style, time of expiration, multiplier, settlement and venue. It then links quotes, IV, OI and prints without merging them. Each block keeps its timing and unit.

To control three screens, align the standard symbol, the ticker, the expiry, the venue, the mode, the snapshot, the unit, the multiplier and the field definition. Differences in unit, hour, rounding or source price explain many apparent differences. A persistent incompatibility becomes a documented anomaly, not a mentally corrected value.

## Common mistakes

- deducing the complete rules of the symbol;
- compare contracts and units from underlying;
- Confound mark IV and mid IV;
- report without context;
- associate public print and owner of OI.

## Review questions

1. What is often missing from the symbol?
2. Why is multiplier essential?
3. How do I check a discrepancy between OI?
4. When to talk about anomaly?
5. What doesn't the card reveal?

# Guided summary — Chapter 4

On the frozen game, produce a sheet in four paragraphs: contract identity, current quote, last print, limits. The correction should cite the timing offset, the 0.10 multiplier BTC and the lack of information on the participant's portfolio.
