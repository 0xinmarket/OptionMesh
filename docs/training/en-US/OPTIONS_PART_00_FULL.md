# OptionMesh Academy — Chapter 1: Guidance and method

**Course:** Understanding options
**Level:** D0 — Discovery
**Estimated duration:** 35 minutes
**Contents:** 3 lessons, 1 chapter quiz and 1 review sheet
**Content version:** 0.1 — editorial pilot
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

Before talking about volatility, Greeks or models, you have to learn to recognize three different objects:

1. **contract** defining rights and obligations;
2. **data** which describes what the market or venue has published;
3. **model** which transforms certain data into calculated measurement.

This distinction avoids much of the mistakes made at the beginning. An observed price, an implied volatility and a GEX proxy may appear side by side in a terminal, but they do not have the same origin, certainty or limitations.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- define an option in an exact sentence;
- identify the main elements of a contract;
- distinguish an observed, calculated, aggregated or dependent value from an assumption;
- check source, time, unit and scope before interpreting a number;
- read a simple formula with its legend and units;
- explain what a formula can calculate and what it does not prove.

## Prerequisites

None. Technical words are defined at first use.

---

# Lesson 1.1 — What exactly is an option?

**Duration:** about 12 minutes
**Prerequisites:** none

## Objectives

At the end of this lesson, you can:

- define an option without confusing it with its underlying;
- explain the fundamental difference between a call and a put;
- distinguish between the right of the holder and the obligation of the issuer;
- find underlying, strike, expiry and type in a contract.

## Short answer

An option is a **contract** which gives its holder a right to an underlying, subject to conditions set in advance.

- A **call** gives an economic purchasing right.
- A **put** gives an economic right of sale.
- The holder pays a **premium** to obtain this entitlement.
- The issuer — also known as the option seller — receives the premium and bears the corresponding obligation if the conditions of exercise are met.

The option is not the underlying. It is a contract whose value depends in particular on underlying, strike, remaining time and volatility.

## 1. Start with the word "contract"

A contract sets rules before the final outcome is known. In an option, these rules specify as a minimum:

- Reference asset;
- the nature of the right;
- strike price;
- the expiry date or time;
- economic size;
- the method of settlement.

These rules are important because two options that both relate to BTC can be economically different. They may have a different strike, another expiry, another multiplier or another settlement currency.

## 2. The underlying

**underlying** is the reference asset of the contract. It may be a stock, index, future or cryptoasset.

In a BTC option contract, BTC is the underlying. The option holder does not necessarily have BTC. It has a right whose value depends on BTC according to the rules of the contract.

## 3. Call and put

### Call

A call grants the holder an economic purchasing right to the strike. According to the contract, this right may lead to a delivery or payment in cash.

### Put

A put grants the holder an economic selling right to the strike. Again, the exact settlement depends on the contract specifications.

The words "purchase" and "sale" describe the mechanics of law here. They are not a recommendation and do not reveal the opinion of the holder.

## 4. The Strike

The **strike**, or strike price, is the level fixed by the contract to calculate economic right.

A strike from `70 000 USD` does not mean that the market provides a price of USD 70,000. This is a contractual parameter chosen when listing the option series.

## 5. The expiry

**The expiry** determines when the right expires. Only one date can be insufficient: the time and the time zone also count.

OptionMesh uses a time remaining expressed in fractional UTC calendar days. For a crypto option where the venue provides only one date, the terminal uses the documented fallback of `08:00 UTC`. If the venue publishes an explicit time, this time must be kept.

## 6. The premium

The **premium** is the price paid to acquire the option. It can be quoted per unit of underlying, by contract or in a particular currency.

To determine the full economic amount, check:

- the price quoted;
- quantity;
- the multiplier;
- the premium currency.

The premium must not be confused with the strike. Strike belongs to the rules of the contract; the premium is the price at which the option is valued or exchanged.

## 7. The holder and the issuer

| Part | What they receive initially | What they hold afterward |
|---|---|---|
| Option holder | The contract | A conditional right |
| Option writer | The premium | The corresponding obligation |

This legal asymmetry does not give any definite information about the overall intent of the participants. A transaction can modify, close or offset a larger exposure than the visible print.

## 8. The eight elements of a contract sheet

| Element | Question |
|---|---|
| Underlying | What asset is the reference? |
| Type | Call or put? |
| Strike | What is strike price? |
| Expiry | When exactly does the right expire? |
| Style | European or American exercise? |
| Multiplier | What economic size is a contract? |
| Settlement | Cash or delivery? In what currency? |
| Source | What official rules define this contract? |

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Take the following educational symbol:

`BTC-25SEP26-70000-C`

Suppose that venue also specifies:

- European style;
- expires on 25 September 2026 at 08:00 UTC;
- `0,10 BTC` multiplier;
- Cash settlement in USD.

### Step 1 — Decoding the symbol

| Fragment | Reading |
|---|---|
| `BTC` | Underlying BTC |
| `25SEP26` | Date of expiration |
| `70000` | 70,000 USD Strike |
| `C` | Call |

### Step 2 — Add missing symbol information

The symbol is not enough to know the style, exact time, multiplier or settlement. This information is derived from the contract specification.

### Step 3 — Restate it in plain English

> This contract is a European call on BTC, of strike 70,000 USD, expiring on 25 September 2026 at 08:00 UTC. A contract represents 0.10 BTC and is settled in cash in USD according to the index provided by the venue.

This sentence describes the contract. It does not predict the future price of BTC.

## In OptionMesh

The first information is mainly found in:

- **Options Chain**: expiry, strike, type, quotes, IV, volume and OI;
- **Options Screener**: contract search and filtering;
- **Contract Look-Up**: detailed context of a contract;
- **Live Options Flow** : prints observed on identified contracts.

Before reading a line, always check the ticker, **venue** (the platform or the source market), RAW/AGGREGATED and update time.

## Common mistakes

### “An option is simply a cheaper substitute for the underlying”

No. An option is a term contract with a payoff and non-linear sensitivities.

### "Strike is a forecast"

No. Strike is a contractual specification.

### "Buying a call means owning the underlying"

No. The holder has a contractual right. Possible delivery depends on style and settlement.

### "A print by call reveals an upward anticipation"

Not necessarily. Opening or closing status, other legs, the ultimate counterparty and the complete portfolio are generally not observable.

## What this lesson does not establish

Being able to read a contract does not determine whether its price is appropriate, whether a transaction is advantageous or how underlying will evolve. These questions would require further data, other models and, for some, would remain uncertain.

## Check your understanding

### Question 1

In `ETH-15DEC26-2500-P`, what are the underlying, the strike and the type?

### Question 2

Which party has the right under the option: the holder or issuer?

### Question 3

Is the symbol of a contract always sufficient to know the multiplier and the settlement currency?

### Question 4

Does a USD 70,000 strike mean that the venue provides for a USD 70,000 expiry spot?

<details>
<summary>View explained answers</summary>

1. underlying is ETH, the strike is 2,500 and `P` is a put. The date is 15 December 2026, subject to checking the exact format from the venue.
2. The holder has the right. The issuer bears the corresponding obligation.
3. No. The specifications published by the venue or the standardized terminal fields should be consulted.
4. No. Strike is a contract parameter, not a forecast.

</details>

## Key takeaway

- An option is a contract, not underlying.
- The call and put define two different rights.
- Strike, expiry, multiplier and settlement are specifications.
- The symbol alone may be incomplete.
- A contract or print does not automatically reveal the intention of the participant.

## Sources

- Options Industry Council, *Options Basics* ;
- CME Group, *Introduction to Options* ;
- Deribit, specifications of inverse options;
- contract agreements and data scheme OptionMesh.

## Add to my notes

In one sentence, reformulate the definition of an option with your own words, then check that your sentence contains the words **contract**, **right**, **underlying** and **expiry**.

---

# Lesson 1.2 — What is observed, calculated, aggregated or assumed?

**Duration:** about 12 minutes
**Prerequisites:** Lesson 1.1

## Objectives

At the end of this lesson, you can:

- classify a value according to its origin;
- distinguish a calculated measure from its assumptions;
- explain the difference between RAW and AGGREGATED;
- check source, time stamp, freshness, unit and scope;
- Distinguish zero, absent and uncalculated.

## Short answer

Two numbers displayed in a terminal may also seem accurate while having very different statuses.

- **Observed**: published by a market source.
- **Calculated**: obtained by applying a formula to inputs.
- **Aggregated**: grouped or standardized from several observations.
- **Supposed**: depends on a model or convention assumption.

The same value can be both calculated and **assumption-dependent**. The classification never removes the need to state inputs and conventions.

## 1. Observed data

An observed data is received from an identified source. Examples:

- a published transaction price;
- a bid or ask quote;
- a print size;
- open interest published by a venue;
- a mark IV published by the venue.

"Observed" does not mean "perfect". An observation may be old, erroneous at source, partial or expressed in an unusual unit. It must be accompanied by its provenance and timing.

## 2. A calculated value

A calculated value results from a documented operation. Examples:

- DTE calculated between now and expiry;
- notional premium in USD;
- Greeks Black–Scholes local;
- local IV obtained by inversion;
- realized volatility calculated from returns.

A calculated result shall indicate:

- its inputs;
- its formula;
- its units;
- its assumptions;
- its method of processing missing data.

## 3. An aggregate value

An aggregation combines several comparable observations. It can add, average, select or normalize.

Examples:

- total volume of several prints;
- open interest consolidated after application of multipliers;
- best bid/ask among several venues;
- exposure grouped by strike or expiry.

Aggregation should not remove provenance. In **RAW**, OptionMesh keeps the lines of venue. In **AGGREGATED**, it normalizes or groups according to an explicit methodology.

An aggregation does not transform incompatible data into comparable data. If two contracts do not have the same unit, multiplier or definition, these differences must be treated before combining them.

## 4. An assumption

An assumption completes what the contract does not publish or simplifies the calculation.

Examples in OptionMesh:

- `r = q = 0` when rates and carry are not provided;
- Common Black–Scholes model to compare some Greeks;
- convention call positive / put negative for exposure proxies;
- fallback expiration at 08:00 UTC when venue provides only one date.

An assumption is not an observation. It must be visible and reviewable.

## 5. A measure may fall into several categories

Let's take a proxy GEX:

1. open interest can be observed;
2. gamma can be calculated;
3. the concept can be standardized;
4. the sign may be assumed;
5. the results can be aggregated by strike.

The final result is therefore a **proxy calculated and aggregated under a sign assumption**. To call it only "data" would remove the most important information.

## 6. The five checks before any interpretation

### Source

Who published the observation or produced the calculation?

### Time

When does the value relate to?

### Fresh

How old is the data compared to now?

### Unit

Are these contracts, BTC, USD, percentage, volatility point or day?

### scope

Which venue, what kicker, what expiry, which mode and which window are included?

## 7. Zero, missing and not computable

| Conceptual display | Meaning |
|---|---|
| `0` | A numerical value equal to zero was observed or calculated |
| `—` | Value not available in interface |
| `null` with reason | Data contract indicates that no valid result exists |

These statements are not interchangeable.

Missing open interest does not mean zero open interest. A VI30 that cannot be calculated because no expiries bracket the target does not mean expected volatility of 0%.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Classify eight fields of a fictitious screen:

| Field | Value | Main status | Important clarification |
|---|---:|---|---|
| Print price | USD 9,980 | Observed | AEVO source, time 12:00:03 UTC |
| Bid / Ask | 9,900 / 10,000 USD | Observed | Snapshot time stamp |
| Mark IV | 45,0 % | Observed | Published by the venue |
| DTE | 180.25 days | Calculated | UTC calendar days |
| local IV | 44,7 % | Calculated | Documented model and entry price |
| OI consolidated | 1 250 BTC | Aggregate | Applied multipliers |
| GEX net | +2.4 M USD | Calculated and aggregated | Depends on a sign assumption |
| OI d | `—` | Not available | Do not become zero |

### Step 1 — Identify provenance

The first three values are published by venue. DTE and IV are produced by OptionMesh. OI consolidated combines several observations. GEX uses several calculations and one assumption.

### Step 2 — Check units

`45,0 %` in the interface represents annualized volatility in percentage points. `1 250 BTC` represents units of underlying after standardization. `+2,4 M USD` depends on the exact definition of proxy.

### Step 3 — Write an exact sentence

> The terminal displays a mark IV of 45.0% published by the venue and a local IV of 44.7% calculated with the OptionMesh model. The difference must be examined using the source price, forward, time and conventions; it does not immediately prove that either value is wrong.

## In OptionMesh

| Item to check | Where to find it |
|---|---|
| Mode | Selector RAW / AGGREGATED |
| Ticker | Global context and module ribbon |
| Source or venue | Header, Source column or diagnostics |
| Timestamp | Snapshot, Updated or time of line |
| State | Live, Stale, Partial, Unavailable or Failed |
| Methodology | Module Help and Related Documentation |

In all training courses, an educational banner should recall whether the demonstration uses synthetic, anonymised or frozen data.

## Common mistakes

### "It's displayed, so it's observed"

Wrong. An interface also displays calculations, aggregations and proxies.

### "A precise number is a reliable number"

Wrong. Display accuracy does not replace input quality.

### "An absent value is zero"

Wrong. This substitution invents information.

### "AGGREGATED is always better than RAW"

Wrong. AGGREGATED simplifies reading; RAW retains the source necessary for the audit.

## What this lesson does not establish

Classification of a value is not sufficient to determine whether it is useful in a given situation. It provides a reading discipline: origin, method, unit, scope and boundaries.

## Check your understanding

### Question 1

Is a mark IV published by a venue observed or calculated by OptionMesh?

### Question 2

Is a multi-venue OI total, after applying contract multipliers, RAW or aggregated?

### Question 3

Why can't a GEX proxy be presented as the real inventory of dealers?

### Question 4

What does `—` mean in a column on OI?

### Question 5

List the five checks to be performed before interpreting a number.

<details>
<summary>View explained answers</summary>

1. It is a source observation. The venue may itself use a template, but OptionMesh retains this mark IV as a published value.
2. It is aggregated. The RAW lines and their multipliers must remain traceable.
3. OI public does not reveal the owner long/short. The net sign therefore depends on a conventional assumption.
4. The value is not available or usable in this context. That doesn't mean zero.
5. Source, time, freshness, unit and scope.

</details>

## Key takeaway

- Observed, calculated, aggregated and assumed describe different origins.
- A calculated measure may depend on assumptions.
- RAW retains provenance; AGGREGATED facilitates standardized reading.
- Source, time, freshness, unit and scope must accompany the number.
- Zero and missing value are never equivalent.

## Sources

- quantitative audit OptionMesh;
- VI30 methodology OptionMesh;
- public documentation of the venues used;
- principles of traceability of terminal data.

## Add to my notes

Choose three visible values from an OptionMesh screen. For each, write: origin, unit, timestamp, scope and possible assumption.

---

# Lesson 1.3 — How can I progress without being blocked by the mathematics?

**Duration:** about 11 minutes
**Prerequisites:** Lessons 1.1–1.2

## Objectives

At the end of this lesson, you can:

- use the three reading levels of the curriculum;
- read a formula in a stable order;
- explain each symbol and its unit;
- apply the payoff formula from call to a simple example;
- Distinguish payoff at expiry, price before expiry and net result.

## Short answer

Understanding a formula does not mean starting with its demonstration.

The course uses three depths:

1. **Understand**: what the concept measures and why it exists;
2. **Apply**: the real formula, its legend, its units and an example;
3. **Demonstrate**: academic derivation and its validity conditions.

The second level belongs to the main course. The third is available on request.

## 1. Understanding Level

An intuitive explanation answers four questions:

- What object are we studying?
- What do we measure?
- Which inputs are required?
- What confusion should be avoided?

For the payoff of call:

> At expiry, the call right has economic value only if the final underlying price exceeds the strike.

This sentence conveys the idea before introducing the symbols.

## 2. The "Apply" level

The academic formula is displayed. All its symbols are defined. A numerical example shows how to get the result.

This level allows you to check a unit and understand how inputs influence the output.

## 3. Demonstrate Level

The academic section explains the origin of the result: proof, replication, differential calculation, assumptions or numerical method.

It is optional because it may require additional prerequisites. It is not deleted: the aim is to allow the learner to return later and deepen.

## 4. A stable order to read any formula

When you encounter an equation, always follow this order:

1. read the name of the formula;
2. identify what it calculates;
3. read each symbol;
4. check units;
5. read the assumptions;
6. replace the symbols with the values of the example;
7. control the unit of the result;
8. read the limits.

## Formula sheet F‑01 — Payoff of a European call

### Role

Calculate the payoff of a call at expiry, before accounting for the premium and other costs.

### Formula

$$
C_T=\max(S_T-K,0)
$$

### Plain-language reading

At expiry, the strike is subtracted from the final underlying price. A positive result is the payoff per unit; a negative result is floored at zero.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $C_T$ | Call payoff | Value of the right at expiry | Currency per unit of underlying | Calculated by F‑01 |
| $S_T$ | Final price | Price of underlying | USD in the example | Contract settlement index |
| $K$ | Strike | Strike price defined by the contract | USD | Contract specifications |
| $T$ | Expiry | Instant at which payoff is evaluated | Contract date/time | Contract specifications |
| $\max(a,b)$ | Maximum | Retains the highest of both values | Same unit as $a$ and $b$ | Mathematical operator |

### Example assumptions

- call
- Linear payoff in USD;
- a properly defined settlement price $S_T$;
- no bonuses, fees and funding included at this stage;
- result first expressed per unit of underlying;
- multiplier applied separately.

## Example resolved

Let's take it:

- Strike $K=70\,000$ USD;
- Final price $S_T=76\,000$ USD;
- multiplier `0,10 BTC`.

### Step 1 — Subtract Strike

$$
S_T-K=76\,000-70\,000=6\,000\ \text{USD}
$$

### Step 2 — Apply maximum

$$
C_T=\max(6\,000,\,0)=6\,000\ \text{USD per BTC}
$$

### Step 3 — Apply the multiplier

$$
6\,000\times0.10=600\ \text{USD per contract}
$$

The educational payoff of the contract is therefore `600 USD` before the premium and any costs.

### Intuition

Under the strike, an increase of $S_T$ does not change the payoff: it remains zero. Above the strike, each additional dollar of $S_T$ adds one dollar of payoff per unit of underlying. The angular point to the strike comes from the maximum with zero.

This relationship only describes the terminal value of the right. It does not describe the change in the price of the option before expiry.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $K=70\,000$ USD and a multiplier of `0,10 BTC`:

| $S_T$ | $S_T-K$ | Payoff by BTC | Payoff by contract |
|---:|---:|---:|---:|
| USD 60,000 | -USD 10,000 | 0 USD | 0 USD |
| USD 70,000 | 0 USD | 0 USD | 0 USD |
| USD 76,000 | USD 6,000 | USD 6,000 | 600 USD |
| USD 80,000 | USD 10,000 | USD 10,000 | USD 1,000 |

The maximum prevents the payoff of the holder of a call from being negative. This does not mean that its total net result cannot be negative: the premium paid is not yet included.

## Moving from sentence to formula

Phrase:

> "call gives expiry the positive difference between the final price and the strike, if not zero."

Translation:

- "difference" becomes $S_T-K$;
- "positive" and "otherwise zero" become $\max(\cdot,0)$;
- "at expiry" becomes $T$.

Outcome:

$$
C_T=\max(S_T-K,0)
$$

## In OptionMesh

OptionMesh provides the necessary fields to recognize the contract:

- underlying;
- type call/put;
- Strike;
- expiry and DTE;
- multiplier if available;
- price or reference index.

The training uses a frozen demonstration. It does not replace the official documentation of each venue.

In this lesson, F‑01 is an educational calculation produced from the strike, settlement price and multiplier. This is neither a price published by venue, nor a live value displayed as such. The convention followed is that of the catalogue F‑01, version 1.0 of the curriculum.

## Common mistakes

### Forget the multiplier

`6,000 USD per BTC` is not necessarily `6,000 USD per contract`.

### Subtract the premium from F‑01

F‑01 calculates the gross payoff at expiry. The contract net result will be discussed later with F‑03.

### Use the current spot instead of $S_T$

The formula evaluates the payoff at expiry. Before expiry, the option also has time value and depends on other factors.

### Read the formula as a forecast

The formula turns a given final price into payoff. It does not predict this final price.

## What this lesson does not establish

F‑01 does not provide:

- the current price of the option;
- the probability of reaching a level;
- future volatility;
- net profit after premium;
- a decision to be taken.

## Check your understanding

### Question 1

For $K=2\,500$ USD and $S_T=2\,300$ USD, what is the payoff per unit of call?

### Question 2

For $K=2\,500$ USD, $S_T=2\,800$ USD and a multiplier of `0.20 ETH`, what is the payoff per contract?

### Question 3

In $C_T$, what does the $T$ index mean?

### Question 4

Does the formula F‑01 include the premium paid?

### Question 5

What level of reading can be consulted to see the diversion or academic origin of a formula?

<details>
<summary>View explained answers</summary>

1. $\max(2\,300-2\,500,\,0)=0$ USD.
2. The payoff via ETH is $2\,800-2\,500=300$ USD. By contract: $300\times0.20=60$ USD.
3. It means that the value is valued at the expiration of the contract.
4. No. F‑01 calculates the gross payoff. The premium is introduced into a different formula.
5. Level 3, "Academic Demonstration".

</details>

## Key takeaway

- A formula reads by role, symbols, units, assumptions, example and limits.
- The intuitive level precedes the calculation; the bypass remains accessible afterwards.
- $C_T=\max(S_T-K,0)$ describes the payoff of a call at expiry.
- The multiplier transforms a result per unit into a result per contract.
- A payoff formula does not predict the future price.

## Sources

- Options Industry Council, *Options Basics* ;
- Hull, *Options, Futures, and Other Derivatives*;
- F‑01 to F‑50 of the training;
- editorial charter of the OptionMesh Academy.

## Add to my notes

Choose a formula from this lesson and write, without symbol, the exact phrase it represents. Then add the unit of each quantity.

---

# Final review — Chapter 1
This quiz checks the understanding of the game. It does not block access to the suite.

## Question 1 — Definition

Which is the most accurate definition?

- A. An option is a forecast of the future price.
- B. An option is a contract that grants a right under defined conditions.
- C. An option is always a cheaper fraction of underlying.

## Question 2 — Contract

What elements should be checked in addition to the symbol when not encoded? Name four.

## Question 3 — Origin

Classify the following values: price of a print, DTE, OI, net sign of a proxy GEX.

## Question 4 — No value

Why should `—` in a column of open interest not be replaced by zero?

## Question 5 — Formula

Calculate $C_T$ for $S_T=84\,000$ USD and $K=80\,000$ USD.

## Question 6 — Multiplier

If the previous result is expressed by BTC and the multiplier is worth `0,05 BTC`, what is the payoff by contract?

## Question 7 — Limit

Does the formula F‑01 make it possible to calculate the current price of an option with 90 days before expiry? Explain.

## Question 8 — Reading discipline

List the five checks to be performed before interpreting a value in OptionMesh.

<details>
<summary>View full answer</summary>

1. **B.** Contract and law are the essential elements. The other answers add false statements.
2. For example: style, exact time of expiration, multiplier, mode of settlement, currency and rules of venue.
3. Price of the print: observed. DTE: calculated. OI consolidated: aggregated. Net sign of proxy GEX: assumed in a construction then calculated and aggregated.
4. Because the absence of observation is not a zero observation. Replace the value would invent a data.
5. $C_T=\max(84\,000-80\,000,\,0)=4\,000$ USD by BTC.
6. $4\,000\times0.05=200$ USD per contract.
7. No. F‑01 describes the payoff at expiry. Before expiry, the price also depends on time, volatility, rates and other conventions.
8. Source, time, freshness, unit and scope.

</details>

## Control criterion

The chapter is understood if the learner can:

- correctly answer at least 6 out of 8 questions;
- explain verbally the difference between contract, data and model;
- read F‑01 without forgetting the unit or multiplier;
- refuse to turn an absent value into zero.

---

# Chapter 1 review — Contract, data and formula

**Reading time:** 3-4 minutes
**Scope:** Chapter 1 — Guidance and method

## The objective in one sentence

Know how to recognize an option contract, qualify the origin of a value and read a first formula with its units and limits.

## Essential concepts

1. An option is a contract that grants a conditional right to its holder.
2. A call grants an economic right to buy; a put grants an economic right to sell.
3. Underlying, strike, expiry, style, multiplier and settlement define the contract.
4. A value can be observed, calculated, aggregated or dependent on an assumption.
5. A calculated value must preserve its inputs, formula, units and limitations.
6. RAW retains provenance; AGGREGATED collects or normalizes comparable observations.
7. Zero means zero. A missing value means that the information is not available or computable.
8. A formula reads through its role, its symbols, its units, its assumptions, its example and its limits.

## Terms to know

| Term | Short definition |
|---|---|
| Underlying | Assets used as reference to the contract |
| Call | Option giving an economic purchasing right |
| Put | Option giving an economic right to sell |
| Strike | Strike price defined by the contract |
| Expiry | Date and time at which the right expires |
| Premium | Option price |
| Multiplier | Economic size represented by contract |
| Observed | Published by an identified source |
| Calculated | Produced by a formula from inputs |
| Aggregate | Grouped or standardized from multiple values |
| Assumption | Convention or simplification not directly observed |

## The formula to be used

$$
C_T=\max(S_T-K,0)
$$

| Symbol | Meaning | Unit |
|---|---|---|
| $C_T$ | Call payoff at expiry | Currency per unit |
| $S_T$ | underlying | Same motto as the strike |
| $K$ | Strike | Currency |
| $T$ | Expiry | Contract date/time |

**Reading:** the call payoff at expiry is the positive difference between the final price and the strike, otherwise zero.

**Assumptions:** gross payoff at expiry, before premium and costs, with the multiplier applied separately.

## The mini example

With $S_T=76\,000$ USD, $K=70\,000$ USD and a multiplier of `0,10 BTC`:

$$
\max(76\,000-70\,000,\,0)\times0.10=600\ \text{USD per contract}
$$

## In OptionMesh

- **Modules:** Chain Options, Contract Look-Up and Live Options Flow;
- ** Fields:** instrument, strike, type, expiry, DTE, source and mode;
- **Categories:** observed quote/print, calculated DTE, aggregated multi-venue OI, assumption-based GEX proxy;
- **To be checked:** source, time, freshness, unit and scope.

## Three common mistakes

1. Confound the option with underlying → option is a separate contract.
2. Read a calculated result as an observation → check the methodology.
3. Confound value absent and zero → never invent a data.

## What this chapter does not establish

It does not make it possible to predict the future price, determine the intention of a participant or evaluate an option before expiry with the only formula F‑01.

## Quick review

1. What is an option for its holder?
2. What is the difference between strike and premium?
3. What does F‑01 calculate?
4. Why is GEX a proxy rather than an observed position?
5. What checks accompany any OptionMesh value?

<details>
<summary>View answers</summary>

1. A conditional right defined by the contract.
2. Strike is an exercise parameter; the premium is the price of the option.
3. The gross payoff from a call at expiry.
4. Because public OI does not reveal ownership or position direction, and the sign depends on an assumption.
5. Source, time, freshness, unit and scope.

</details>

## Chapter sources

- Options Industry Council, *Options Basics* ;
- CME Group, *Introduction to Options* ;
- Hull, *Options, Futures, and Other Derivatives*;
- quantitative audit OptionMesh, version of 9 August 2026;
- editorial charter and catalogue F‑01 at F‑50.

---

# Editorial validation grid

This pilot part should validate five choices before drafting Chapters 2 to 15:

1. **Ton** — professional, accessible and non-infantile;
2. ** Depth** — definition, intuition, formula, example and limit;
3. **Rhythm** — short sections despite comprehensive content;
4. **Evaluation** — Frequently asked questions with correction explained;
5. **Revision sheet** — useful condensed without replacing the course.

The changes decided after this validation will be applied to the template before the remaining 77 lessons are written.
