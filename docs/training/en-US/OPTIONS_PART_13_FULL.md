# OptionMesh Academy — Chapter 14: Specific features of crypto options

**Course:** Understanding options
**Level:** D1 to I1 — Beginner accompanied to intermediate
**Estimated duration:** 1 hour 30 minutes
**Contents:** 5 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

The crypto options add a 24/7 market, settlements sometimes in underlying, various multipliers and several price references. Two columns with the same name may therefore have different economic units.

This chapter learns to normalize without erasing native provenance.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- calculate fractional DTE on a 365-day calendar;
- distinguish quote, base and settlement currencies;
- read a linear payoff or set to crypto;
- distinguish spot, index, mark, forward and settlement;
- apply a multiplier;
- audit multi-venue comparability;
- explain RAW and AGGREGATED.

## Prerequisites

- Chapters 2 to 5;
- Chapter 10 — Annualisation;
- Chapter 13 — source of data.

---

# Lesson 14.1 — What changes in a market that trades 24/7?

**Duration:** about 17 minutes
**Prerequisites:** Chapters 2, 4 and 10
**Formula:** F‑31 with calendar 365

## Objectives

At the end of this lesson, you can:

- use calendar days;
- calculate DTE from UTC timestamps;
- convert seconds, days and years;
- Distinguish date of expiration and instant of expiration;
- explain the fallback 08:00 UTC.

## Short answer

The crypto trades every day. The remaining time is therefore calculated between two exact timestamps, usually UTC, and then converted on a 365-day basis.

A date without a time is insufficient near expiry. OptionMesh uses 08:00 UTC as a fallback only when the venue provides no time.

## Formula and units

$$
DTE=\frac{t_{expiry}-t_{now}}{86\,400\ seconds}
$$

$$
T=\frac{DTE}{365}
$$

For daily crypto returns, F‑31 uses $N=365$:

$$
\sigma_{ann}=s\sqrt{365}
$$

**Legend:** all timestamps are converted in the same time zone; $DTE$ may be fractional; $T$ is in years.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Expiry: `8 September 2026, 08:00 UTC`.

| Now | Time remaining | DTE | $T$ |
|---|---:|---:|---:|
| Sept 7, 07:00 UTC | 25 hours | 1,0417 | 0,002854 |
| Sept 7, 20:00 UTC | 12 noon | 0,5000 | 0,001370 |
| Sept 8, 07:30 UTC | 30 minutes | 0,0208 | 0,000057 |

Viewing only `1 DTE` would mask a significant difference between the first two lines.

## In OptionMesh

- timestamps and expiries are standardized to UTC;
- DTE exact and rounded value remain distinguished;
- 08:00 UTC is an explicitly marked fallback;
- theta per day uses a calendar convention;
- an expired contract is withdrawn or Tombstoned after full snapshot.

## Common mistakes

### "Saturday and Sunday don't count"

They're counting on a continuous crypto market.

### "The date is enough"

The hour strongly affects short measurements.

### "DTE rounded fits formulas"

The engine uses the exact fractional time.

## What this lesson does not establish

A precise schedule does not guarantee continuous liquidity or stability of volatility during the weekend.

## Check your understanding

### Question 1

How many hours do 20:00 UTC separate from 08:00 UTC the next day?

### Question 2

Which annual database uses OptionMesh?

### Question 3

When is the fallback 08:00 UTC acceptable?

<details><summary>See responses</summary>

1. Twelve.
2. 365 days.
3. When the source does not provide the exact time and the assumption is displayed.

</details>

## Key takeaway

- crypto time is calendar and continuous;
- DTE is fractional;
- UTC and exact time are part of the contract.

## Sources

- specifications of venues;
- UTC conventions and crypto calendar;
- OptionMesh F‑31.

## Add to my notes

Calculate fractional DTE from two UTC timestamps.

---

# Lesson 14.2 — Linear or inverse contract: what currency is each term expressed in?

**Duration:** about 19 minutes
**Prerequisites:** Chapters 2 and 3
**Formulas:** F‑01 and F‑02 with documented conversion

## Objectives

At the end of this lesson, you can:

- distinguish base, quote and settlement currency;
- read a native premium;
- convert a payoff to its settlement currency;
- Distinguishing linear and reverse;
- check venue multiplier and convention.

## Short answer

A payoff may be expressed in USD but settled in BTC, or defined directly under an inverse convention. The native figure only makes sense together with its currency, multiplier and settlement rule.

OptionMesh keeps these fields before normalization.

## 1. Three currencies

- **base currency**: underlying, e.g. BTC;
- **quote currency**: unit of price level, e.g. USD;
- **setting currency**: assets actually credited or debited.

They may coincide or differ.

## 2. Payoff and conversion

For a linear European call:

$$
Payoff_{quote}=m\max(S_T-K,0)
$$

If settlement converts this amount into the underlying at expiry:

$$
Payoff_{base}=\frac{Payoff_{quote}}{S_T}
$$

This educational writing does not replace the exact specification of a reverse contract; the formula of venue remains the authority.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Call $K=50\,000$, $S_T=60\,000$, multiplier $m=1$.

- linear payoff: `10 000 USD`;
- equivalent converted to settlement: `10 000 / 60 000 = 0,1667 BTC`.

If a contract has $m=0.1$, the amounts become `1 000 USD` and `0,01667 BTC`. "A contract" is therefore not enough to know the size.

## In OptionMesh

- `price_currency`, `settlement_currency` and `underlying` are distinct;
- the native payoff follows the venue specification;
- USD and underlying standards remain traceable;
- the multiplier accompanies each price and size;
- no native price is compared without conversion.

## Common mistakes

### "Premium 0.05 means USD 0.05"

It can be listed as underlying.

### "Inverse means only divide by the current spot"

The exact formula depends on the contract and the time of settlement.

### "Same digital payoff means same value"

Currency and multiplier may differ.

## What this lesson does not establish

A theoretical conversion does not guarantee the final settlement rate or collateral fees and mechanisms.

## Check your understanding

### Question 1

What currency defines underlying?

### Question 2

Why do you need to know $S_T$ to convert USD to BTC?

### Question 3

Which field turns a native contract into an economic size?

<details><summary>See responses</summary>

1. The currency base.
2. Because the equivalent amount of BTC depends on the conversion price.
3. The multiplier, together with the payoff convention.

</details>

## Key takeaway

- price and settlement currencies may differ ;
- the specification of venue premium;
- conversion and multiplier before comparison.

## Sources

- Deribit contract specifications and other venues;
- Hull, payoffs;
- OptionMesh F‑01 and F‑02.

## Add to my notes

Create a contract sheet with base, quote, settlement and multiplier.

---

# Lesson 14.3 — Which spot, index or venue forward does the contract use?

**Duration:** about 18 minutes
**Prerequisites:** Chapter 5 and Lesson 4.5
**Formulas:** F‑07, F‑08 and F‑37 depending on the context

## Objectives

At the end of this lesson, you can:

- distinguish spot, index, mark, forward and settlement price;
- choose the reference according to the formula;
- control source and timing;
- explain a legitimate difference between references;
- Avoid a silent mixture.

## Short answer

The spot is a market price, the index is a composite reference, the mark is a valuation value, the forward is a term value and the settlement is the final reference of the contract.

They have different functions. A correct formula with the wrong reference can produce misleading data.

## 1. Role map

| Reference | Main role |
|---|---|
| Spot | market or aggregate |
| Index | robust composite reference |
| Mark | valuation or risk mechanism |
| Forward | level implicit at maturity |
| Settlement | final calculation of the payoff |

The theoretical forward from F‑07 and the quote-implied forward from F‑37 are not necessarily identical when their inputs or quotes differ.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Value | Level | Timestamp | Use |
|---|---:|---|---|
| Spot venue | 60 020 | 12:00:00 | local display |
| Composite index | 60 000 | 12:00:00 | Reference underlying |
| Mark option | 0.052 BTC | 11:59:59 | IV mark if convention chosen |
| Forward extracted | 60 450 | expiration 30 j | strip VI30 |
| Final settlement | unknown before expiry | future | payoff |

Using `60 020` as a future settlement or a mark option as a spot mixes roles.

## In OptionMesh

- each price displays `source`, `role` and timestamp;
- IV specifies the source price used;
- VI30 diagnostics display forward by venue;
- the top ticker does not replace the reference of a module;
- a cache or fallback is explicitly reported.

## Common mistakes

### "Index and spot must be identical"

A different composition and timing create a normal deviation.

### "Mark is an executed price"

It is often used to value and not necessarily tradable.

### "Forward is a forecast"

It is a futures price under conventions, not a simple physical expectation.

## What this lesson does not establish

The gap between two references does not prove any error, executable arbitration, or future direction.

## Check your understanding

### Question 1

What reference calculates the final payoff?

### Question 2

What reference uses F‑37?

### Question 3

Why are source and timestamp indispensable?

<details><summary>See responses</summary>

1. The settlement price defined by the contract.
2. Comparable call-put prices to extract a forward.
3. To check the role, freshness and consistency of the data.

</details>

## Key takeaway

- a price is also defined by its role;
- index, mark, forward and settlement are not interchangeable;
- each formula documents its reference.

## Sources

- venues index methodologies;
- Settlement specifications;
- OptionMesh F‑07, F‑08 and F‑37.

## Add to my notes

Match each reference to a use and source.

---

# Chapter 14 review — Block 1
1. Why should DTE be fractional?
2. Which annual base is suitable for daily crypto?
3. What three currencies should be distinguished?
4. Why is a native price without a currency incomplete?
5. What difference between index and mark?
6. What's the use of the price?
7. Are Forward and Forecast synonymous?
8. Why is timing part of the price?

<details><summary>See corrected</summary>

1. The exact time is important, especially near expiry.
2. 365 days.
3. Base, quoting and settlement.
4. Its economic value and conversion are unknown.
5. The index refers to underlying; the mark is valued according to a method.
6. Calculate the final settlement.
7. No.
8. References evolve and must be synchronized.

</details>

---

## Essential note — Time, currency and price references

**Reading time:** 3 minutes
**scope:** Lesson 14.1 to Lesson 14.3

## Essentials

The crypto market works 24/7. DTE is calculated between two UTC timestamps and remains fractional; $T=DTE/365$. A date without an hour is insufficient. OptionMesh uses 08:00 UTC only as a visible fallback when the venue does not provide the moment.

A contract has a currency base, a currency quote and a currency settlement. Payoff can be expressed in USD but set to BTC. The native formula and multiplier from the venue are therefore essential. An indicative conversion never replaces the contractual specification.

Spot, index, mark, forward and settlement have different roles. The spot describes a current market; index aggregates a reference; Mark values; the forward is about an expiration; the settlement calculates the final payoff. Each keeps source and timing.

OptionMesh separates native fields from normalisations. A data displayed in the upper banner is not automatically the reference used by each module. Fallback, cache and assumption are visible.

## Mini glossary

- **fractional DTE**: exact days remaining before expiry;
- **Settlement**: assets and prices used in the settlement;
- **inverse contract**: payoff or quotation defined under an underlying-denominated convention;
- **index** : composite reference ;
- **mark** : methodological valuation price.

Before any calculation, a reference sheet must therefore answer four questions: what moment, what currency, what role of price and what contractual rule? If there is a shortage, the result must be of explicit quality.

## Five review questions

1. Why use UTC?
2. What's the difference between quoting and settling currency?
3. What role does the multiplier play?
4. What is the price for the final payoff?
5. Does a forward predict the spot?

## Short answers

1. For a common time reference.
2. One quote the price, the other rules the contract.
3. It sets the economic size of a contract.
4. The settlement defined by the venue.
5. No.

## Sources

- venues specifications;
- crypto conventions 24/7;
- OptionMesh F‑01, F‑02, F‑07, F‑31, and F‑37.

---

# Lesson 14.4 — How does the multiplier convert a contract count?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 2.1 and Lesson 14.2
**Formula:** preparation of F‑41

## Objectives

At the end of this lesson, you can calculate a size in underlying units, a notional premium and notional OI; distinguish native contract counts from economic size; and detect a missing multiplier.

## Short answer

The number of contracts must be multiplied by the contractual size. Ten `0,1 BTC` multiplier contracts represent `1 BTC`, while ten `1 BTC` multiplier contracts represent `10`.

## Formulas and Legend

$$
BaseQuantity=ContractCount\times multiplier
$$

$$
TotalPremium=PremiumPrice\times ContractCount\times multiplier
$$

The multiplier carries units of underlying per contract, or follows a specific documented convention. F‑41 will then add the spot for USD normalization from OI.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Venue | Contracts | Multiplier | Standardized size |
|---|---:|---:|---:|
| A | 10 | 1 BTC | 10 BTC |
| B | 100 | 0.1 BTC | 10 BTC |
| C | 1 000 | 0.01 BTC | 10 BTC |

Native columns are very different, but the economic size is the same. Adding `10+100+1 000` contracts would not make sense.

## In OptionMesh

- the native number remains visible in RAW;
- multiplier, unit and provenance accompany the contract;
- AGGREGATED employs a standard advertised unit;
- a line without multiplier is excluded from the aggregate;
- rounding does not affect the source calculation.

## Common mistakes

### "All contracts are worth one unit"

The contractual size varies.

### "Native numbers can be added"

Not until normalization.

### "Missing Multiplier is worth one"

This fallback would invent an economic size.

## What this lesson does not establish

A standardized size does not reveal any sense, ownership or net risk to the portfolio.

## Check your understanding

### Question 1

What are 25 `0,2` multiplier contracts?

### Question 2

Why keep the native number?

### Question 3

What to do without multiplier?

<details><summary>See responses</summary>

1. `5` underlying.
2. For provenance and audit.
3. Exclude standardization and report missing data.

</details>

## Key takeaway

- native contract and economic size differ;
- the multiplier is mandatory;
- RAW conserves, AGGREGATED normalise.

## Sources

- contractual specifications of venues;
- OptionMesh, preparation F‑41.

## Add to my notes

Normalize three numbers of contracts with three multipliers.

---

# Lesson 14.5 — When are two venues really comparable?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 14.2 to Lesson 14.4
**Formulas:** controls around F‑20 at F‑28 and F‑41

## Objectives

At the end of this lesson, you can: align contract, expiry, strike, currency, multiplier, source, timing and Greek convention; justify each exclusion of an aggregate.

## Short answer

Two lines are comparable only if they represent the same economic object or if explicit standardisation makes them comparable. A numerically correct sum can remain conceptually false.

## Aggregation checklist

1. even underlying and product type;
2. Same style, expiry and strike or bucket advertised;
3. the same currency or money conversion;
4. known multipliers;
5. timestamps in tolerance;
6. same scale models and conventions for Greeks;
7. same data status: observed, calculated or interpolated;
8. venue coverage is disclosed.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Line | State | Decision |
|---|---|---|
| A: BTC call, expiry E, K 60k, delta per unit, recent quote | comparable | keep after applying multiplier |
| B: same contract, price in BTC, converted | comparable after conversion | Keep |
| C : different expiry | different object | other bucket |
| D: same contract but stale quote or unknown multiplier | Not comparable | exclude with a stated reason |

AGGREGATED must not erase differences between venues A and B or between models. RAW details remain available.

## In OptionMesh

- RAW exposes native fields and provenance;
- AGGREGATED displays bucket rules and standardization;
- exclusions are counted and explained;
- venue models are not presented as identical;
- URL keeps ticker, mode and filters to share scope.

## Common mistakes

### "Same kicker is enough"

Expiry, contract and units may differ.

### "Standardized means identical"

Standardization allows a selected comparison, without removing source differences.

### "An excluded line can be ignored"

Its exclusion affects coverage and must be visible.

## What this lesson does not establish

A comparable aggregation does not reveal net positions, does not guarantee execution and does not unify all the risks of venue.

## Check your understanding

### Question 1

Name four fields to align.

### Question 2

Why keep RAW after AGGREGATED?

### Question 3

What does partial coverage mean?

<details><summary>See responses</summary>

1. For example expiry, strike, currency, multiplier, timestamp and Greek convention.
2. To audit provenance and transformation.
3. Only part of the predicted universe contributed to the result.

</details>

## Key takeaway

- comparability precedes addition;
- standardization and provenance coexist;
- exclusions and coverage are part of the result.

## Sources

- venues specifications;
- quantitative conventions OptionMesh;
- F‑20 at F‑28 and F‑41.

## Add to my notes

Apply the checklist to four fictitious lines.

---

# Chapter 14 review — Block 2
1. What formula converts contracts into basic quantity?
2. Why can ten contracts differ between venues?
3. What if the multiplier is missing?
4. Name four comparability conditions.
5. Do RAW and AGGREGATED answer the same question?
6. Does a conversion erase the native currency?
7. Why count exclusions?
8. Does normalized mean identical?

<details><summary>See corrected</summary>

1. Contracts × multiplier.
2. Contract sizes differ.
3. Exclude standardization and report.
4. Contract, expiry, strike, currency, multiplier, time or convention.
5. No: provenance against consolidated view.
6. No.
7. To measure actual coverage.
8. No.

</details>

---

## Essential note — Multipliers and multi-venue comparability

**Reading time:** 3 minutes
**scope:** Lesson 14.4 and Lesson 14.5

## Essentials

Contract count is a native unit, not a universal economic size. Underlying amount equals contracts × multiplier. Premium, OI and Greeks must then be converted according to their own units. A missing multiplier must never default to one.

Multi-venue aggregation requires the same underlying, product, style, expiry, strike or bucket, currency, multiplier, timestamp tolerance and comparable Greek conventions. Every conversion must be documented explicitly. Observed, calculated and interpolated data retain their status.

RAW retains the native contract, the venue and all fields of provenance. AGGREGATED applies a rule declared to a common unit. This standardization does not address model differences, nor the risk of venue, nor the quality of quotes.

Excluded lines are counted with pattern. Partial coverage is property of the result, not a secondary note. The user must be able to return from the aggregate to the contributing lines.

## Mini glossary

- **multiplier**: economic size per contract;
- **native contracts**: number in the venue convention;
- **normalization**: conversion to a common unit;
- **RAW**: data and fine provenance;
- **AGGREGATED**: consolidation according to a rule.

A reproducible aggregation also retains the conversion rate, its timing, the Greek Convention version and the exact list of contributing lines. Two exports with the same total are not equivalent if their coverage or method differs.

Collateral remains a separate dimension: a USD-normalized value does not erase the currency actually posted, its own price risk or each venue’s margin rules.

## Five review questions

1. Why is a number of contracts insufficient?
2. What to do without multiplier?
3. Name four axes of comparability.
4. Why keep RAW?
5. What should partial coverage show?

## Short answers

1. The size per contract may vary.
2. Do not normalize silently.
3. Contract, time, strike, currency, multiplier, model or source.
4. To audit the aggregate.
5. The venues/lines present, absent and excluded.

## Sources

- contract specifications;
- OptionMesh RAW/AGG;
- preparation F‑41.

---

# Guided summary — Chapter 14

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Before adding two lines, OptionMesh UTC line, expiry, strike, currency, multiplier, price reference and Greek convention. It then retains native values and displays the aggregate unit. A non-comparable line remains visible as excluded.

### Question 1

Why is calendar 365 used?

### Question 2

Why can DTE be fractional?

### Question 3

What currencies are distinguished?

### Question 4

Why should an inverse specification be read directly?

### Question 5

What roles have index and mark?

### Question 6

Why isn't forwards the spot?

### Question 7

What does the multiplier transform?

### Question 8

Why is RAW still necessary?

### Question 9

What does partial coverage mean?

### Question 10

What conclusion does standardization not allow?

<details><summary>See summary responses</summary>

1. The crypto works 24/7.
2. The exact time affects the remaining time.
3. Base, quoting and settlement.
4. Its formula depends on the contract of venue.
5. Composite reference and methodological valuation.
6. It is about maturity and integrity carry/conventions.
7. The native number in economic size.
8. To keep the provenance.
9. Only part of the universe contributes.
10. Whether the venues, models or risks have become identical.

</details>

---

# Final validation grid — Chapter 14

The game is acquired if the learner knows:

- [ ] calculate DTE and $T$;
- [ ] distinguish base, quote and settlement;
- [ ] read a payoff conversion;
- [ ] distinguish spot, index, mark, forward and settlement;
- [ ] apply a multiplier;
- [ ] normalize a size;
- [ ] use the multi-venue checklist;
- [ ] explain RAW and AGGREGATED;
- [ ] measure partial coverage;
- [ ] maintain the limits of comparability.

## Conclusion

The crypto particularity is not only volatility: it is also the clock, settlement, units and diversity of venues. Standardization becomes reliable when it remains reversible and never erases the provenance.
