# OptionMesh Academy — Chapter 2: Contract language and anatomy

**Course:** Understanding options
**Level:** D0 — Discovery
**Estimated duration:** 1 hour 30 minutes
**Contents:** 6 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

An option is not limited to "a call BTC" or "a put ETH". Each contract has a specific identity: underlying, type, strike, expiry, style, multiplier, mode of settlement and rules of venue.

Two almost identical lines can therefore represent different commitments. Conversely, two symbols written differently by two venues can describe economically close contracts.

This chapter learns to read this information before studying value, volatility or Greeks. The aim is not to choose a contract, but to know exactly what object is displayed.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- raise the eight essential specifications of a contract;
- separate contractual identity from changing market data;
- explain the rights of the holder and the obligations of the issuer;
- decode several families of crypto option symbols without inventing missing fields;
- distinguish European, American and Bermudan style;
- differentiating exercise, assignment, expiry and settlement;
- explain the difference between cash settlement and physical delivery;
- keep units, currencies and multipliers in a full description.

## Prerequisites

- Chapter 1 — Guidance and method;
- know how to distinguish contract, observation, calculation and assumption;
- know how to read a legend and check a unit.

---

# Lesson 2.1 — What does an option contract actually contain?

**Duration:** about 14 minutes
**Prerequisites:** Chapter 1
**Formulas:** none

## Objectives

At the end of this lesson, you can:

- identify the eight main specifications of a contract;
- distinguish the identity of the contract from its market state;
- explain the role of multipliers and currencies;
- compare two contracts by modifying only one attribute;
- recognize an incomplete record.

## Short answer

An option contract is defined by stable rules. At a minimum, you must know:

1. underlying;
2. type, call or put;
3. Strike;
4. exact expiry;
5. exercise style;
6. the multiplier;
7. the method and currency of settlement;
8. the venue and its official specifications.

The bid, the last transaction, implied volatility, volume and open interest do not define the contract. It is market data that can change without changing the identity of the contract.

## 1. The underlying

**underlying** is the reference asset of the contract. It may be a stock, index, future or cryptoasset.

In an option BTC, the economic underlying is BTC. However, the sheet may use a composite index of BTC for the calculation of the Settlement. Underlying and settlement index are linked, but they are not necessarily the same field.

## 2. The type: call or put

**call** grants an economic purchasing right. **put** grants an economic right of sale.

The type describes the right provided for in the contract. It does not describe the intention of the participant or the opening or closing of a position.

## 3. The Strike

The **strike** is the contract-defined exercise price. It must be read together with its currency or unit.

Writing only `70 000` is incomplete. Whether this is `70 000 USD`, `70 000 USDT` or another contractual unit.

The strike is neither the current underlying price, the option premium, nor a forecast.

## 4. Accurate expiry

The expiry includes:

- a date;
- one hour;
- a time zone;
- a rule for determining the settlement price.

Two contracts both showing `25 September 2026` may not expire at the same time. A date without an exact time is therefore insufficient for calculations close to expiry.

In OptionMesh, the remaining time is calculated as fractional UTC calendar days. An hour published by the venue is kept. The fallback `08:00 UTC` is used only when the source only provides a date and the convention is documented.

## 5. Exercise style

The style determines **when** the holder may exercise the contractual right:

- European: only at expiry;
- American: during the period allowed until expiration;
- Bermudan: on certain dates.

Style is not the venue where the contract is traded.

## 6. The multiplier

The **multiplier** converts a value per unit of underlying into a contract value.

If a payoff is worth `6,000 USD per BTC`:

- with a multiplier of `0,10 BTC`, a contract represents `600 USD` of payoff;
- with a multiplier of `0,01 BTC`, a contract represents `60 USD` of payoff.

The same number of contracts therefore does not guarantee the same economic size.

## 7. Settlement and currencies

A complete sheet distinguishes several questions:

- In what currency is the premium quoted?
- In what currency is the contract settled?
- Is the settlement monetary or physical?
- Which index determines the final price?
- Is there a conversion specific to a reverse contract?

The words `USD`, `USDC`, `USDT` and `BTC` are not interchangeable. They can play different roles: rating currency, collateral, settlement currency or underlying.

## 8. venue and the version of the rules

**venue** is the organization that defines the contract and publishes its specifications. In particular, it lays down:

- the format of the symbol;
- hours of negotiation and expiry;
- exercise style;
- the settlement index;
- the multiplier;
- rules on rounding and automatic exercise;
- accepted currencies.

A market convention is not universal. Official venue documentation takes priority over symbol conventions or visual resemblance.

## 9. Stable identity and variable market state

| Identity of the contract | Market condition |
|---|---|
| Underlying | Bid and Ask |
| Call or put | Last price |
| Strike | Mark price and mark IV |
| Expiry | Volume |
| Style | Open interest |
| Multiplier | Greeks published or calculated |
| Settlement | Timestamp and freshness |
| Venue | Live, stale or unavailable condition |

A bid amendment does not generate a new contract. A modification of the strike, expiry or multiplier, however, describes another economic instrument.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Let's compare two fictitious sheets:

| Field | Contract A | Contract B |
|---|---|---|
| Underlying | BTC | BTC |
| Type | Call | Call |
| Strike | USD 70,000 | USD 70,000 |
| Expiry | 25 September 2026, 08:00 UTC | 25 September 2026, 08:00 UTC |
| Style | European | European |
| Multiplier | 0.10 BTC | 0.01 BTC |
| Settlement | Cash USD | Cash USD |
| Venue | Venue A | Venue B |

Only one information changes: the multiplier.

Suppose a terminal payoff of `6,000 USD per BTC`:

| Unit calculation | Contract A | Contract B |
|---|---:|---:|
| Payoff per unit | USD 6,000/BTC | USD 6,000/BTC |
| Multiplier | 0.10 BTC | 0.01 BTC |
| Payoff by contract | 600 USD | 60 USD |

Both symbols may seem similar, but `10 contracts A` and `10 contracts B` represent ten times different economic amounts.

## In OptionMesh

| Information | Main location |
|---|---|
| Native instrument | Options Chain, Contract Look-Up, Live Options Flow |
| Underlying | Global Ticker and field underlying |
| Type | Column C/P and Calls/Puts filters |
| Strike | Chain and Look-Up Contract Options |
| Expiry | Expiry and DTE |
| Multiplier | Contract sheet or metadata from venue |
| Source | Source/venue and RAW |
| Settlement | Contractual metadata when available |

Mode **RAW** must retain the symbol and units from the venue. The **AGGREGATED** mode may standardize quantities, but it must not erase the provenance or invent a missing multiplier.

## Common mistakes

### "Two BTC options with the same strike are identical"

Wrong. The experience, style, multiplier, settlement or the venue may differ.

### "A contract always represents a unit of underlying"

Wrong. The size depends on the published multiplier.

### "The symbol contains all the rules"

Wrong. Style, exact time, index and settlement are often found in metadata.

### "The mark IV is part of the identity"

Wrong. It is an observation or model value published at a given moment.

## What this lesson does not establish

A complete sheet does not indicate whether the premium is appropriate, whether the market is liquid or what the future value will be. It correctly identifies the object on which these questions could then be asked.

## Check your understanding

### Question 1

Name the eight main specifications of a contract.

### Question 2

Is the bid part of the stable identity of the contract?

### Question 3

Are two BTC calls of the same strike and even expiry, but different multipliers, economically identical?

### Question 4

Why do you have to associate a motto with the strike?

### Question 5

Is an expiry date without an hour still enough?

<details>
<summary>View explained answers</summary>

1. Underlying, type, strike, expiry, style, multiplier, settlement and venue.
2. No. Bid is a variable market data.
3. No. Their value per contract differs from payoff per identical unit.
4. Because the number alone does not define its economic unit.
5. No. Time, time zone and rule of settlement are necessary, especially near expiration.

</details>

## Key takeaway

- Eight specifications define the economic identity of the contract.
- Prices, IV, volume and OI are variable market conditions.
- The multiplier converts units by underlying into units by contract.
- Currency quotations, settlement and underlying may differ.
- The official form of venue always completes the symbol.

## Sources

- Options Industry Council, *Options Basics* ;
- CME Group, teaching material on contract specifications;
- Contract documentation Deribit, OKX, Aevo, Paradex and Gate;
- standard scheme and OptionMesh connectors, verified on 1 September 2026.

## Add to my notes

Choose a contract displayed in OptionMesh and copy its eight specifications. Write `not available` when a field is missing instead of guessing it.

---

# Lesson 2.2 — Call and put: what right is granted?

**Duration:** about 14 minutes
**Prerequisites:** Lesson 2.1
**Formulas:** conceptual overview of F‑01 and F‑02, without detailed calculation

## Objectives

At the end of this lesson, you can:

- describe precisely the right granted by call and by put;
- distinguish between holder and issuer;
- complete the table of rights and obligations;
- separate contract type and meaning of a transaction;
- explain why a call is not automatically an observed upward opinion.

## Short answer

- The holder of a **call** has an economic purchasing right to the strike.
- The holder of a **put** has an economic right to strike.
- The issuer shall bear the corresponding obligation if the exercise or settlement so requires.
- The holder pays the premium; the writer receives it in the simplified contractual representation.

call and put define the nature of the right. They are not sufficient to reveal the overall position, intent or anticipation of a participant.

## 1. A right is not an obligation

The holder paid for an election under the contract. Its gross terminal payoff does not go down below zero: if the fee does not have an economic value to the expiration, it does not add a negative obligation to the holder.

This sentence refers only to gross payoff. The holder may nevertheless have a negative net contractual result because of the premium paid.

The writer is on the other side of the same contract, receives the premium and must honour the holder's right according to the venue's rules.

## 2. call

For a call from strike `K`:

- if the settlement price is higher than `K`, the right has a positive payoff;
- if it is equal to or less than `K`, the holder's gross payoff shall be zero.

This is a verbal overview of F‑01. The full calculation will be considered in Chapter 3.

## 3. put

For a put from strike `K`:

- if the settlement price is less than `K`, the right has a positive payoff;
- if it is equal to or greater than `K`, the holder's gross payoff shall be zero.

This is a verbal overview of F‑02. Again, the premium is not part of the gross payoff.

## 4. The table of four roles

| Contract and party | Right or obligation | Economic situation at expiry |
|---|---|---|
| Holder of call | Economic purchasing right to strike | The right has a value when the settlement exceeds the strike |
| Issuer of call | Related obligation | It provides the settlement due to the holder |
| Holder of put | Economic selling right to strike | The right has value when the settlement is under the strike |
| Issuer of put | Related obligation | It provides the settlement due to the holder |

In a cash contract, "purchase" and "sale" describe the economic equivalent. No assets must necessarily be delivered.

## 5. Type of contract and trade sense

A market line contains several distinct dimensions:

- `C` or `P`: type of option;
- buy or sell: trade sense observed or classified;
- bid or ask: side of the quote;
- opening or closing: possible effect on position, often not observed;
- long or short: contractual exposure after the transaction, not deductible from the only symbol.

A purchase from put remains a transaction on put. A sale of call remains a transaction on a call. The guy doesn't change with the sense of the trade.

## 6. Why the intention remains unknown

A print of call can match:

- the creation of a new position;
- closing an existing exposure;
- a leg of a multi-leg transaction;
- compensation for a risk posed elsewhere;
- the intervention of a market content.

Where such items are not published, OptionMesh should not invent an intention.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Let's complete four sentences for a strike from `70 000 USD`:

| Situation | Exact phrase |
|---|---|
| Holder of a call | Has an economic purchasing right of USD 70,000 |
| Issuer of call | The corresponding obligation applies if the call gives rise to settlement |
| Holder of a put | Has an economic right to sell at USD 70,000 |
| Issuer of put | The corresponding obligation applies if the put gives rise to settlement |

Then suppose a final price of `76 000 USD`: call has a positive gross payoff, put has a zero gross payoff. At `64 000 USD`, the relationship is reversed.

This statement describes the contract at expiry. It says nothing about the current price, the result after premium or the path followed by BTC.

## In OptionMesh

- column **Type** or suffix `C/P` identifies the contract;
- **Calls/Puts** filters select a type, not an opinion;
- the **Side** column of the Live Options Flow describes a transaction or side classification;
- bias badges remain methodological descriptions and do not prove the intention of the participant;
- Contract Look-Up brings together type, strike, expiry and contract context.

## Common mistakes

### "Call means up and put means down"

This sentence is too short. Call and put set rights. The intention of a participant requires additional information.

### "Selling a call turns the contract into put"

Wrong. The type remains a call; the participant is on the other side of the contract.

### "The holder cannot lose anything"

The gross payoff is set to zero, but the premium paid can lead to a negative net result.

### "A purchase at the Ask is necessarily a new position"

Wrong. The trade may close or alter an existing position.

## What this lesson does not establish

The nature of the right does not reveal the full portfolio, the reason for the transaction, the opening/closing character or the net profit after premium.

## Check your understanding

Indicate **true** or **false** and justify.

### Question 1

The holder of a call has an economic purchasing right to the strike.

### Question 2

The holder of a put bears the obligation to sell in all cases.

### Question 3

The letter `C` indicates that a trade has been purchased from the Ask.

### Question 4

The zero gross payoff necessarily means that the net result is zero.

### Question 5

A print of call is enough to prove an upward anticipation.

### Question 6

In cash settlement, the payoff may be paid without delivering the underlying.

<details>
<summary>View explained answers</summary>

1. **True.** This is the contractual nature of call.
2. **False.** The holder has the right; the writer bears the corresponding obligation.
3. **False.** `C` means call. The transaction side is another field.
4. **False.** The initial premium is not included in the gross payoff.
5. **False.** Opening or closing status, other legs and the complete portfolio remain unknown.
6. **True.** The economic amount may be paid in the currency provided for.

</details>

## Key takeaway

- Call and put describe two different rights.
- The holder has the right; the writer bears the obligation.
- Option type, trade side and opening/closing state are three separate pieces of information.
- The gross payoff does not include the premium.
- An isolated print does not reveal a certain intention.

## Sources

- Options Industry Council, *Calls and Puts* ;
- CME Group, presentation of rights and obligations;
- Hull, *Options, Futures, and Other Derivatives*;
- Live Options Flow OptionMesh.

## Add to my notes

Write a sentence for each of the four roles in the table without using the words "bullish" or "bearish".

---

# Lesson 2.3 — How to decode a crypto option symbol?

**Duration:** about 16 minutes
**Prerequisites:** Lesson 2.1
**Formulas:** none

## Objectives

At the end of this lesson, you can:

- decode root, date, strike and type in several syntaxes;
- recognise a date `DDMMMYY` or `YYMMDD/AAAAMMJJ`;
- read a coded decimal strike;
- distinguish native symbol and standardized fields;
- refuse to deduce information missing from the symbol.

## Short answer

An option symbol is a compact identifier. It often encodes:

- underlying or the family;
- an expiry date;
- a strike;
- `C` for call or `P` for put.

Order and format vary according to the venue. The symbol does not always contain style, hour, multiplier, index, premium currency or settlement.

## 1. The family `DDMMMYY`

Example:

`BTC-25SEP26-70000-C`

| Fragment | Reading |
|---|---|
| `BTC` | Underlying |
| `25SEP26` | 25 September 2026 |
| `70000` | Strike displayed |
| `C` | Call |

This form appears in particular in the Deribit and Aevo data processed by OptionMesh.

## 2. The family with intermediate currency and digital date

Example:

`BTC-USD-260925-70000-C`

| Fragment | Reading |
|---|---|
| `BTC` | Underlying |
| `USD` | Family or currency encoded in the identifier |
| `260925` | 25 September 2026 in `YYMMDD` |
| `70000` | Strike |
| `C` | Call |

This family corresponds to the form of OKX options identifiers used by the OptionMesh connector.

## 3. Mixed family with currency and month written

Example:

`BTC-USD-25SEP26-70000-C`

It combines a family `BTC-USD` and a date `DDMMMYY`. This form is used in Paradex data standardized by OptionMesh.

## 4. The family with underlying compound and date `AAAAMMJJ`

Example:

`BTC_USDT-20260925-70000-C`

| Fragment | Reading |
|---|---|
| `BTC_USDT` | Native family of underlying/quote |
| `20260925` | 25 September 2026 in `AAAAMMJJ` |
| `70000` | Strike |
| `C` | Call |

This form corresponds to Gate contracts processed by OptionMesh.

## 5. Decimal Strikes

Some symbols replace the decimal separator with `d`.

Example:

`AVAX_USDC-10AUG26-6d1-C`

Here, `6d1` represents a strike of `6,1`, not `61`.

This case shows why a parser should follow the convention of venue. A generic transformation may change the economic value of the contract.

## 6. What the symbol does not say

For each of the above examples, the following elements remain to be verified:

- exact time and expiration zone;
- European, American or other style;
- multiplier;
- premium currency;
- currency and settlement mechanism;
- settlement index;
- active, suspended or expired status;
- version of the specifications.

The symbol is a search key, not the full legal form.

## 7. Native symbol and standardized identity

OptionMesh maintains two levels:

- **native instrument**: channel as published by the venue;
- **standard fields**: underlying, expiry, strike and standard option extracted or provided by metadata.

Standardisation makes it possible to filter several venues. It must not overwrite the native symbol, as it remains necessary for traceability.

If the symbol and metadata contradict each other, the line shall be marked or excluded from the calculation concerned. The most practical value should not be chosen silently.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Decode five identifiers representative of data supported by OptionMesh:

| Venue | Educational symbol | Underlying | Expiry read | Strike | Type |
|---|---|---|---|---:|---|
| Deribit | `BTC-25SEP26-70000-C` | BTC | 25/09/2026 | 70 000 | Call |
| OKX | `BTC-USD-260925-70000-C` | BTC | 25/09/2026 | 70 000 | Call |
| Aevo | `ETH-25SEP26-2500-P` | ETH | 25/09/2026 | 2 500 | Put |
| Paradex | `BTC-USD-25SEP26-70000-C` | BTC | 25/09/2026 | 70 000 | Call |
| Gate | `BTC_USDT-20260925-70000-C` | BTC | 25/09/2026 | 70 000 | Call |

The four BTC symbols converge to the same four standardized fields. However, they do not prove that the contracts have the same multiplier, settlement or expiry time.

> **Important:** these formats are verified examples from OptionMesh connectors and test sets dated September 1, 2026. A venue may change its naming convention. Live metadata and official venue documentation remain the operational sources.

## Six-step decoding method

1. identify the venue;
2. keep the native symbol intact;
3. Identify the suffix `C` or `P`;
4. identify the strike and its decimal separator;
5. determine the specific date format of the venue;
6. complete the sheet from official metadata.

## In OptionMesh

- the global search accepts the ticker, contract or name of a module;
- Chain options displays the native symbol with expiry, strike and standard type;
- Contract Look-Up allows you to check the detailed context;
- Live Options Flow retains the print contract;
- RAW is a priority to audit a parsing divergence;
- a field not found must remain unavailable instead of being arbitrarily rebuilt.

## Common mistakes

### "All six-digit dates are in day-month-year format"

Wrong. `260925` at OKX can be found here `YYMMDD`.

### "USD in the symbol is necessarily the currency of the final payment"

Wrong. The exact role of this token depends on the file of venue.

### "6d1 means 61"

Wrong. In the illustrated convention, it means `6,1`.

### "Two identical standardized symbols guarantee two identical contracts"

Wrong. Multiplier, style, settlement and time may still differ.

## What this lesson does not establish

Decoding the symbol does not make it possible to know the liquidity, premium, open interest, the quality of the quote or the full economic comparability between venues.

## Check your understanding

### Question 1

Decode `ETH-15DEC26-2500-P`.

### Question 2

Decode `BTC-USD-260925-80000-C`.

### Question 3

What does `6d1` represent in `AVAX_USDC-10AUG26-6d1-C`?

### Question 4

Name four pieces of information that these symbols do not guarantee.

### Question 5

Why does OptionMesh retain the native symbol after normalization?

<details>
<summary>View explained answers</summary>

1. Put ETH, expiry of 15 December 2026, strike 2,500 in the currency defined by the venue.
2. Call BTC of the BTC-USD family, expiry of 25 September 2026 in `YYMMDD`, strike 80,000.
3. A decimal strike of `6,1` in the illustrated convention.
4. For example: style, time, multiplier, premium currency, settlement and index.
5. To maintain provenance, search the exact instrument and audit any divergence of extraction.

</details>

## Key takeaway

- A symbol is appropriate to a venue.
- Underlying, date, strike and type are often encoded.
- The date format must be identified before reading.
- Decimal strikes may use a particular convention.
- The native symbol and standard fields must remain traceable together.

## Sources

- documentation of instruments Deribit, OKX, Aevo, Paradex and Gate;
- `deribit`, `okx`, `aevo`, `paradex`, and `gate` d OptionMesh;
- parsing and contract tests OptionMesh, verified on 1 September 2026.

## Add to my notes

Copy two different symbols from venues. Decode only the fields explicitly present, then separately list the metadata still needed.

---

# Chapter 2 review — Block 1: Read a contract
This quiz doesn't block access to the suite. It checks the accuracy of the vocabulary and the preservation of the units.

## Question 1 — Identity

Among bid, strike, mark IV, expiry and volume, which fields belong to the identity of the contract?

## Question 2 — Full form

List the eight essential specifications.

## Question 3 — Multiplier

A payoff is worth `4,000 USD per BTC`. How much is it worth per contract with a `0.05 BTC` multiplier?

## Question 4 — Law

What is the right to a put of a call?

## Question 5 — OKX symbol

Decode `ETH-USD-261218-3000-P` with the date format.

## Question 6 — Information missing

Does the previous symbol suffice to know the style and the rules?

## Question 7 — Standardization

Why should both the native symbol and the standard fields be kept?

## Question 8 — Conclusion impossible

What can one conclude, and not conclude, from a print on a call?

<details>
<summary>View full answer</summary>

1. Strike and expire. Bid, mark IV and volume are market states.
2. Underlying, type, strike, expiry, style, multiplier, settlement and venue.
3. `4 000 × 0,05 = 200 USD per contract`.
4. put grants an economic right of sale; call an economic purchasing right.
5. Put ETH, family ETH-USD, expiry of 18 December 2026 in `YYMMDD`, strike 3,000.
6. No. The metadata and rules in venue should be consulted.
7. Standard fields are used to compare and filter; the native symbol retains the exact origin and identifier.
8. It can be concluded that a transaction involved a contract of type call. The intention, opening/closing and the overall portfolio cannot be deduced with certainty.

</details>

## Control criterion

The chapter is understood if the learner can:

- obtain at least 6 correct answers out of 8;
- complete a contract sheet without inventing the missing fields;
- explain the difference between type and side of a transaction;
- decode at least two symbol formats;
- correctly apply a simple multiplier.

---

## Essential note — Read and identify a contract

**Reading time:** 3-4 minutes
**Scope:** Lessons 2.1–2.4

## The objective in one sentence

Undoubtedly identify an option from its file, then separate its stable identity from its market data variables.

## Essential concepts

1. An option has eight essential specifications: underlying, type, strike, expiry, style, multiplier, settlement and venue.
2. A call grants an economic right to buy; a put grants an economic right to sell.
3. The holder has the right; the writer bears the corresponding obligation.
4. Bid, ask, last, IV, volume and OI change without creating a new contract.
5. The multiplier determines the economic size of a contract.
6. The symbol often encodes underlying, date, strike and type, but rarely all the rules.
7. The format of the symbol and date depends on the venue.
8. OptionMesh retains the native symbol and extracts traceable standardized fields.

## Terms to know

| Term | Short definition |
|---|---|
| Underlying | Reference assets of the contract |
| Strike | Strike price with a defined currency |
| Expiry | End date and time of entitlement |
| Style | Schedule of authorised exercise times |
| Multiplier | Economic size by contract |
| Settlement | Rules determining what is paid or delivered |
| Native Symbol | Identifier published by the venue |
| Standard field | Value extracted in a common format |

## The unit relationship to be retained

**Contract amount = amount per unit × multiplier**

All quantities must keep their units. This relationship does not replace specifications specific to inverse contracts or specific settlements.

## The mini example

A payoff of `4,000 USD per BTC` with a `0.05 BTC` multiplier gives:

`4,000 USD/BTC × 0.05 BTC = 200 USD per contract`.

## In OptionMesh

- **Modules:** Chain Options, Contract Look-Up and Live Options Flow;
- **Fields:** instrument, underlying, expiry, strike, option type and multiplier;
- **Category:** Contract specifications provided or extracted from the venue;
- **Convention:** native symbol retained, values standardized separately;
- **To be verified:** venue, currency, time, multiplier, settlement and mode RAW/AGGREGATED.

## Three common mistakes

1. Confound strike and premium → the strike is contractual ; the premium is a market price.
2. Compare contract numbers without multiplier → first convert to economic size.
3. Deduce a complete sheet of the symbol → consult the official metadata.

## What this chapter does not establish

It does not assess the premium, measure liquidity or determine a participant's intention. It identifies the contract being studied.

## Quick review

1. What are the eight essential specifications?
2. What is the difference between call/put and buy/sell?
3. Why is the multiplier indispensable?
4. What does `260925` mean in the OKX example?
5. Why keep the native symbol?

<details>
<summary>View answers</summary>

1. Underlying, type, strike, expiry, style, multiplier, settlement and venue.
2. Call/put describes the right; buy/sell describes the side of a transaction.
3. It turns a value per unit into a value per contract.
4. 25 September 2026 in `YYMMDD`.
5. To preserve provenance, accurate identification and auditability.

</details>

## Chapter sources

- Options Industry Council and CME Group;
- contractual documentation of supported venues;
- diagram, connectors and tests OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Lesson 2.4 — Who holds the right and who bears the obligation?

**Duration:** about 14 minutes
**Prerequisites:** Lesson 2.2
**Formulas:** overview of F‑03 — symmetry of simplified contractual result

## Objectives

At the end of this lesson, you can:

- differentiate holder, issuer, length and shorts in the contractual sense;
- monitor the premium and obligation of the transaction to the settlement;
- explain the symmetry of a contract between its two parties;
- distinguish the creation, transfer and closing of a position;
- say exactly what a print and open interest do not reveal.

## Short answer

The **holder**, or long party, pays a premium to own the right under the option. The **writer**, or short party, receives the premium and bears the corresponding obligation.

In a simplified representation without fees or default, one party's final contractual cash flow is the opposite of the other's. This symmetry does not mean that the two participants hold opposite portfolios: each may have other positions that are not visible in the print.

## 1. Holder and issuer

| English term | Common term in English | Contractual role |
|---|---|---|
| Holder | Holder, long option | Owns the right |
| Issuer | Writer, short option | Scope of obligation |

Here, **long** and **short** describe both sides of the option itself. They do not necessarily describe the overall exposure at underlying.

For example, a holder of put may also own underlying. The isolated print does not show this relationship.

## 2. Initial payment of the premium

In the basic contractual representation:

- the holder pays the premium;
- The issuer receives the premium;
- the right and obligation then exist until they are extinguished, exercised, transferred or settled.

The economic amount of the premium requires quantity, multiplier and currency. A premium displayed `2 000` without a unit or size is not enough.

## 3. Creation and transfer are not the same

When a new contract is created, a long part and a short part appear simultaneously. In this case, the amount may increase according to the accounting rules from the venue.

But a secondary trade can also:

- transfer a position from one holder to another;
- close the position of a part;
- close both sides;
- belong to a multi-leg transaction.

The same price and trade side can therefore have different effects on final positions.

## 4. open interest does not give the owner

**Open interest**, counts contracts opened as defined from the venue. It must not be doubled to count separately a long and a short: an open contract already connects both sides.

OI

- the identity of the holder;
- the identity of the issuer;
- the entry price of each party;
- associated hedges;
- the portfolio held on another venue.

## 5. Overview of F‑03 — simplified contract result

### Role

Show the symmetry between the long and short parts when both results are placed on the same time basis.

### Formulas

$$
\Pi_{\mathrm{long}}=\mathrm{payoff}-P_0
$$

$$
\Pi_{\mathrm{short}}=P_0-\mathrm{payoff}=-\Pi_{\mathrm{long}}
$$

### Plain-language reading

The simplified result of the holder is the payoff received less the premium paid. The issuer's premium is the premium received less the payoff paid.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $\Pi_{\mathrm{long}}$ | Long result | Contractual income of the holder | Currency per unit or contract | Calculated |
| $\Pi_{\mathrm{short}}$ | Short result | Contractual income of the issuer | Same unit | Calculated |
| $\mathrm{payoff}$ | Payoff terminal | Flow due to the expiry option | Same unit | Calculated using F‑01 or F‑02 |
| $P_0$ | Premium | Premium paid or received on the same basis | Same unit | Observed and adjusted if necessary |

### Assumptions

- the same quantity, multiplier, currency and date of comparison for both sides;
- no fees, margin, financing, taxation and default;
- Uncapitalised premium in the example, which amounts to taking a zero rate for this simple comparison;
- no other portfolio items included.

### Worked example

Suppose, by BTC:

- payoff terminal: `6 000 USD`;
- initial premium: `2 000 USD`;
- multiplier: `0,10 BTC`.

Result by BTC:

$$
\Pi_{\mathrm{long}}=6\,000-2\,000=4\,000\ \text{USD/BTC}
$$

Result by contract:

$$
4\,000\times0.10=400\ \text{USD}
$$

In this simplified model, the issuer obtains `−400 USD` on the same contract.

### Intuition

The contract transfers an amount between its two parties. Adding the premium moves the result of each in the opposite direction. However, the other positions of each participant may produce independent results.

### Limits

F‑03 does not measure the total result of an account. It ignores fees, financing, collateral, possible advance exercise, currency conversion and other positions. Chapter 3 will study payoff, premium and net income more specifically.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Follow a fictitious contract:

| Moment | Holder | Issuer | What the public procurement means |
|---|---|---|---|
| Initial transaction | Paying USD 200 per contract | Receives 200 USD | Price, size, time and sometimes side |
| Contract life | May transfer or retain its right | May redeem or retain its obligation | New prints, quotes and aggregated OI |
| Expiry, payoff 600 USD | Receives USD 600 | Pays USD 600 | Price and rules of venue |
| Simplified outcome | +400 USD | - USD 400 | Educational calculation, not portfolio observation |

Although the initial transaction is visible, OptionMesh does not necessarily know the other positions of both parties or their overall result.

## In OptionMesh

- Live Options Flow displays prints, not full portfolio identity;
- an ASK/BID classification describes the position of the fill relative to a quote, according to the methodology;
- OI Explorer displays a stock of open contracts, not a sum of long or short convictions;
- Delta Flow measures selected prints according to a convention, not delta total participants;
- F‑03 is an educational calculation and is not an observed account P&L.

## Common mistakes

### "An open contract counts twice in OI"

Wrong. The same contract connects a long and short; OI follows the counting convention from the venue.

### "Buyer of the print means holder until the expiration"

Wrong. The exposure can then be transferred or closed.

### "The side to the Ask proves an opening"

Wrong. The opening/closing character may remain unknown.

### "The short result is always the total loss of the participant"

Wrong. F‑03 only isolates the simplified contract.

## What this lesson does not establish

It does not allow the owners of OI to be identified, to reconstitute their portfolios or to calculate their overall result. It only explains the roles and flow of the isolated contract.

## Check your understanding

### Question 1

Who owns the right: the long part or the short part?

### Question 2

Does an open interest of 1,000 mean 1,000 long plus 1,000 shorts, or 2,000 contracts?

### Question 3

Does a public print necessarily reveal whether the transaction opens or closes a position?

### Question 4

With a payoff of 500 USD and a premium of 120 USD on the same basis, what are the long and short simplified results?

<details>
<summary>View explained answers</summary>

1. The long part, called holder.
2. No. An open contract already combines both sides. OI is 1,000 under the stated convention.
3. No. This information must be explicitly published to be known.
4. Long: `500 − 120 = 380 USD`. Short: `120 − 500 = −380 USD`, before fresh and other effects.

</details>

## Key takeaway

- Long means the right holder; short the option issuer.
- An open contract always connects two sides.
- OI reveals neither owner nor entry price.
- A print does not prove opening or closing.
- F‑03 describes a simplified contractual symmetry, not a complete portfolio.

## Sources

- Industry Council options, rights and obligations of parties;
- OCC, principles of exercise and assignment;
- Hull, contractual result of an option;
- methodology OI and Live Options Flow OptionMesh.

## Add to my notes

Describe the cycle of a contract in four sentences: payment of the premium, possession of the right, possible settlement and termination.

---

# Lesson 2.5 — European or American: when is exercise possible?

**Duration:** about 15 minutes
**Prerequisites:** Lesson 2.4
**Formulas:** Conceptual reminder of F‑01/F‑02 at expiry; no optimal-exercise formula

## Objectives

At the end of this lesson, you can:

- define European, American and Bermudan styles;
- distinguish exercise, assignment, expiry and settlement;
- read a schedule of rights;
- explain the role of cut-offs and automatic exercise;
- avoid applying an assumed style to an unverified contract.

## Short answer

- A **European option** may be exercised only at its stated expiry.
- An American ** option** may be exercised during the period allowed until expiry.
- A **Bermudan option** can be exercised only on specified dates.

These names describe a rights calendar. They do not describe the nationality of underlying or the country from the venue.

## 1. Period and expiry

**Exercise** is the use of the contractual right by the holder according to the applicable rules.

**Expiration** is the moment from which the right no longer exists. It can be followed by a calculation and settlement according to the timetable from the venue.

An option can expire without positive payoff. In this case, it expires without flow positive terminal for the holder, subject to the exact rules from the venue.

## 2. Assignment

**Assignment** relates to the short part: it is required to honour the obligation corresponding to the exercise or settlement mechanism.

In a centralized system or cash-settled, the user may not see an individual assignment similar to that of some traditional physical options. The term remains useful in understanding the asymmetry between law and obligation.

## 3. European style

The holder may only exercise at the planned expiry. Before this moment, the contract can usually be transferred if there is a market, but it cannot be exercised in American style.

Many crypto options listed on centralized venues are European-style. This observation does not justify assuming that every crypto option is European-style.

## 4. American style

The right may be exercised for a specified period before expiry. The rules may specify:

- the first authorised day;
- one hour per day;
- a notification procedure;
- treatment of unworked days;
- the consequences on delivery or settlement.

Knowing that the anticipated exercise is possible does not make it possible to decide whether it is economically relevant. This issue depends on the time value, rates, distributions and rules of the contract.

## 5. Bermudian style

The holder may exercise on a list of specified dates. This style lies between the single European exercise date and the continuous American exercise window.

It is less common in standardized crypto options visible in OptionMesh, but it clarifies that the calendar may contain multiple dates without allowing a permanent exercise.

## 6. Automatic exercise and instructions

A venue may apply automatic exercise or settlement when the option finishes in the money according to its index and threshold. It may also impose:

- a minimum threshold;
- one hour of cut-off;
- an instruction to the contrary;
- a rounding rule;
- a procedure in case of index not available.

The word "automatic" does not exempt reading of documentation. The definition of "in the currency" and the reference price may differ from the spot displayed in another module.

## 7. Time of expiry and time of settlement

Three moments can be distinct:

1. end of trading;
2. expiry of the right;
3. calculation or payment of settlement.

A screen that only displays a date can hide this sequence. Therefore, an explicit UTC date and time must always be used.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Suppose an option expires `25 September 2026 at 08:00 UTC`.

| Requested time | European | American | Bermudan, with exercise dates on 10 and 25 September |
|---|---|---|---|
| 5 September, 12:00 UTC | Unauthorised year | Potentially authorised | Not allowed |
| 10 September, 08:00 UTC | Unauthorised year | Potentially authorised | Authorized by the rules |
| 20 September, 15:00 UTC | Unauthorised year | Potentially authorised | Not allowed |
| 25 September, 08:00 UTC | Authorized/ruled | Authorized/ruled | Authorized/ruled |
| After expiry | Right off | Right off | Right off |

"Potentially authorized" means that style allows it. Cut-offs and procedures from the venue remain applicable.

## In OptionMesh

- Chain options displays expiry and DTE;
- Contract Look-Up must link the contract to its style and specifications;
- DTE uses a UTC date/time, not an implicit local date;
- if only a date is provided, the documented fallback must be identifiable;
- the terminal must not present an option as European without a contractual source.

## Common mistakes

### "European means negotiated in Europe"

Wrong. The word describes the exercise schedule.

### "Expire and settlement are always simultaneous"

Wrong. The venue can use a separate sequence.

### "Possible U.S. exercise means pre-emptive exercise always preferable"

Wrong. The legal right to exercise and the economic incentive to do so are two different issues.

### "All crypto options are European"

Wrong. Check each specification.

## What this lesson does not establish

It does not teach an optimal exercise rule and never recommend exercising or retaining an option. It only identifies the times when the law can be used legally.

## Check your understanding

### Question 1

Can a European option expiring on Friday be exercised on Wednesday?

### Question 2

Can an American option still be exercised after its expiry?

### Question 3

Does a Bermudan necessarily allow exercise every day?

### Question 4

Is the style enough to know the time limit and the settlement index?

<details>
<summary>View explained answers</summary>

1. No, not under European-style exercise; exercise occurs only at the stated expiry.
2. No. After expiry, the right is extinguished.
3. No. Only on schedule.
4. No. These details come from venue metadata.

</details>

## Key takeaway

- The style defines the exercise schedule.
- Exercise, assignment, expiry and settlement are separate steps.
- An exercise opportunity is not a recommendation.
- Date, time, time zone and cut-off are essential.
- The specifications of venue take precedence over assumptions.

## Sources

- Industry Council options, exercise styles;
- OCC, exercise and assignment;
- CME Group, expiry and settlement;
- Contract documentation of supported venues crypto.

## Add to my notes

Draw a time line with end of negotiation, expiry and settlement. Add the authorized exercise moments for each style.

---

# Lesson 2.6 — Cash or physical settlement: what do we receive at expiry?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 2.4
**Formulas:** F‑01/F‑02 converted by quantity, multiplier and currency

## Objectives

At the end of this lesson, you can:

- distinguish cash settlement and physical delivery;
- identify the price or index used in the settlement;
- track payoff units through to final settlement;
- compare a linear contract and a simple reverse conversion;
- explain why the same economic payoff can produce different flow.

## Short answer

Payoff indicates the economic value of the right. The ** method of settlement** indicates what is actually paid or delivered.

- In settlement **cash**, a monetary amount is paid in the expected currency.
- In settlement **physical**, the underlying and the payment of the strike are exchanged according to the multiplier.
- In an **inverse contract**, an amount expressed in USD can be converted to underlying units under a documented convention.

Payoff, multiplier, quantity and currency must always remain visible.

## 1. The settlement price

The terminal price $S_T$ is not necessarily the last trade visible on the screen. It can come from:

- a composite index;
- a calculated average on a window;
- a final mark;
- a replacement procedure in case of incident.

The source and time of $S_T$ therefore belong to the settlement method.

## 2. Cash settlement

The venue calculates the amount due and pays it in the settlement currency. No physical transfer of the underlying is necessary.

For a call linear set in USD, the holder's flow depends on the payoff per unit, multiplier and quantity.

## 3. Physical delivery

For a physically delivered call, exercise leads, in the simple representation, to:

- receive the expected amount of underlying;
- pay the strike multiplied by that amount.

For a put, the economic senses are reversed: the holder delivers the underlying and receives the amount corresponding to the strike, according to the rules of the contract.

Such delivery may require the availability of assets or liquidity. The margin and assignment procedures belong to the specifications from the venue.

## 4. Unitary relationship of the cash settlement

### Role

Transform a payoff per unit from underlying into a total amount in the settlement currency of a linear contract.

### Formula

$$
\mathrm{Flow}_{\mathrm{cash}}=\mathrm{payoff}_{\mathrm{unit}}\times M\times Q
$$

### Plain-language reading

The payoff per unit is multiplied by the multiplier of a contract and then by the number of contracts.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $\mathrm{Flow}_{\mathrm{cash}}$ | Flow cash | Total terminal amount | Settlement currency | Calculated |
| $\mathrm{payoff}_{\mathrm{unit}}$ | Unit Payoff | F‑01 for call or F‑02 for put | Currency per unit of underlying | Calculated |
| $M$ | Multiplier | Size of underlying represented by a contract | Unit underlying/contract | Contract specifications |
| $Q$ | Quantity | Number of contracts concerned | Contracts | Educational observation or scenario |

### Assumptions

- Linear contract and cash-settled;
- multiplier and positive quantity in the example;
- the same currency for strike, final price and payoff;
- no fee, premium, financing or rounding of venue;
- valid settlement price already determined.

### Worked example

For a call with:

- $K=70\,000$ USD;
- $S_T=76\,000$ USD;
- $M=0.10$ BTC by contract;
- $Q=3$ contracts.

The unit payoff F‑01 is:

$$
\max(76\,000-70\,000.0)=6\,000\ \text{USD/BTC}
$$

flow total cash is:

$$
6\,000\times0.10\times3=1\,800\ \text{USD}
$$

### Intuition

Payoff answers "how much per unit?". The multiplier answers "how many units per contract?". The quantity corresponds to "how many contracts?".

### Limits

This relationship is not universal for reverse or quantum contracts. Their conversion depends on the rules of venue. The initial premium is not subtracted here.

## 5. Same economic value, flow different

Let's take a single contract with an economic payoff from `600 USD`.

### Case A — Cash USD

The holder receives `600 USD` according to the rules of settlement.

### Case B — Physical delivery

With a multiplier of `0,10 BTC` and a strike of `70 000 USD`:

- the holder pays `70 000 × 0,10 = 7 000 USD`;
- it receives `0,10 BTC`;
- at a settlement price of `76 000 USD`, these `0,10 BTC` are worth `7 600 USD`;
- the economic difference is `600 USD`.

### Case C — Educational conversion to BTC

If a hypothetical convention converts the USD amount at the settlement price:

$$
600/76\,000\approx0.00789474\ \text{BTC}
$$

This third calculation illustrates a conversion. It should not be applied to venue without checking its official reverse formula.

## 6. Currency not to be confused

| Role | Question |
|---|---|
| Strike currency | In which unit is $K$ expressed? |
| Premium currency | In which unit is the option price quoted? |
| Settlement currency | What asset is paid at expiry? |
| Underlying | Which asset determines economic right? |
| Collateral | Which asset guarantees the obligation? |

The same asset can perform several roles, but this coincidence must be verified and not assumed.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Compare three fictitious contracts sharing the same call, the same strike, the same final price and a multiplier of `0,10 BTC`:

| Contract | What is received or delivered | Final economic value of the example |
|---|---|---:|
| Cash USD | 600 USD | 600 USD |
| Physical | Receive 0.10 BTC and pay USD 7,000 | USD 600 to the settlement of USD 76,000 |
| Educational reverse | Receives approximately 0.00789474 BTC | 600 USD at the same conversion price |

The central column changes, even if the economic reference value is the same.

## In OptionMesh

- the native symbol is insufficient to determine the settlement;
- contract metadata must provide quote currency, settlement currency and multiplier where applicable;
- RAW retains native units;
- AGGREGATED can provide USD normalization, but conversion and timing must be traceable;
- Contract Look-Up is the natural point to display index, settlement and specification of venue;
- an absent currency or multiplier must remain unavailable.

## Common mistakes

### "Cash-settled means the premium is quoted in USD"

Wrong. Premium quote and final settlement are two different roles.

### "A payoff of USD 6,000 is worth USD 6,000 per contract"

False if payoff is expressed per unit of underlying. The multiplier must be applied.

### "The latest trade in underlying is necessarily $S_T$"

Wrong. The venue can use an index or a calculation window.

### "Any inverse conversion consists of dividing by the spot"

Wrong. The formal contract form must be applied.

## What this lesson does not establish

It does not provide the exact rules for venue without its documentation, does not calculate net profit after premium and does not teach collateral management. These themes will be discussed in sections 2 and 13.

## Check your understanding

### Question 1

With a unit payoff of `300 USD/ETH`, a multiplier of `0.20 ETH` and `5 contracts`, what is the total cash flow?

### Question 2

For a call physical strike `2 500 USD` and multiplier `0,20 ETH`, how much does the strike pay to the strike and how much does ETH receive?

### Question 3

Is the last visible spot enough to set the settlement price?

### Question 4

Why should USD normalization keep its conversion rate or price?

### Question 5

Does flow cash include the initial premium?

<details>
<summary>View explained answers</summary>

1. `300 × 0,20 × 5 = 300 USD`.
2. It pays `2 500 × 0,20 = 500 USD` and receives `0,20 ETH`, under simplified assumptions.
3. No. The index and method from the venue define $S_T$.
4. To make the unit, time and method of the standardized amount auditable.
5. No. It calculates the flow gross terminal.

</details>

## Key takeaway

- The payoff describes a value; the settlement describes the flow or delivery.
- Cash and physics can represent the same economic value with different flow.
- Quantity and multiplier transform the unit payoff into a total amount.
- Premium, strike, settlement, underlying and collateral may use different currencies.
- Any reverse conversion requires the official formula of venue.

## Sources

- Industry Council options, options settlement;
- CME Group and OCC, exercise, delivery and cash settlement;
- contract specifications of venues crypto;
- Standardisation and unit conventions OptionMesh.

## Add to my notes

Take a contract and trace the chain of units: payoff per unit → multiplier → quantity → settlement currency. Note each source.

---

# Chapter 2 review — Block 2: Rights, Obligations and Settlements
## Question 1 — Parties

Who has the right and who has the obligation?

## Question 2 — Open interest

What three information does a public OI not reveal?

## Question 3 — Symmetry

With a payoff from `900 USD` and a premium from `250 USD` on the same basis, calculate the long and short simplified results.

## Question 4 — Style

What is the difference between European, American and Bermudan exercise styles?

## Question 5 — Schedule

Why should expiry and settlement appear as potentially distinct moments?

## Question 6 — Flow cash

A payoff is `1 200 USD/BTC`, the `0,10 BTC`, and the amount `4`. Calculate flow.

## Question 7 — Delivery

In a physically delivered call, what are the two main flow of the holder on exercise?

## Question 8 — Conclusion impossible

Why can't the settlement currency be deduced with certainty from the symbol alone?

<details>
<summary>View full answer</summary>

1. The holder, or long option, has the right. The issuer, or short option, carries the obligation.
2. For example: owner, opening or closing status, entry price, hedges or positions on other venues.
3. Long: `900 − 250 = 650 USD`. Short: `250 − 900 = −650 USD`, excluding fresh and other headings.
4. European: at expiry; American: during the permitted window; Bermudan: on certain dates.
5. The end of trading, expiry of the right, index calculation and payment may follow separate schedules.
6. `1 200 × 0,10 × 4 = 480 USD`.
7. It pays the strike multiplied by the underlying quantity and receives that quantity of the underlying.
8. The token may designate a family or a listing currency. Only specifications define its contractual role.

</details>

## Control criterion

The chapter is understood if the learner can:

- obtain at least 6 correct answers out of 8;
- describe both sides of the contract without extrapolating to the portfolio;
- place exercise, expiration and settlement on a time line;
- calculate an flow cash with its units;
- explain the difference between economic value and assets actually delivered.

---

## Essential note — Rights, exercise and settlement

**Reading time:** 3-4 minutes
**Scope:** Lessons 2.5–2.8

## The objective in one sentence

Follow the right and obligation to pay the premium until expiry, then identify the flow actually paid.

## Essential concepts

1. The long part holds the right; the short part bears the obligation.
2. An open contract connects these two sides, but OI does not reveal their owners.
3. A print does not prove that a position is being opened or closed.
4. F‑03 shows a simplified contractual symmetry between payoff and premium.
5. European style permits exercise only at expiry; American style during the permitted window; Bermudan style on scheduled dates.
6. Exercise, assignment, expiry and settlement are distinct concepts.
7. A cash settlement pays an amount; a physical delivery exchanges underlying and payment of the strike.
8. The settlement price can be a different index from the last visible spot.
9. Linear, reverse and quantum contracts require their own conversion rules.

## Terms to know

| Term | Short definition |
|---|---|
| Holder | Party having the right |
| Issuer | Party carrying the obligation |
| Year | Use of the law according to the contract |
| Assignment | Implementation of the short party obligation |
| Expiry | Instant where the right is extinguished |
| Settlement | Monetary Flow or Final Delivery |
| Cash-settled | Set by an amount in a currency |
| Physical | Set by exchange of underlying and strike |

## The formulae to be used

$$
\Pi_{\mathrm{long}}=\mathrm{payoff}-P_0
\qquad
\Pi_{\mathrm{short}}=-\Pi_{\mathrm{long}}
$$

$$
\mathrm{Flow}_{\mathrm{cash}}=\mathrm{payoff}_{\mathrm{unit}}\times M\times Q
$$

| Symbol | Meaning | Unit |
|---|---|---|
| $P_0$ | Premium on the same time basis | Currency per unit or contract |
| $M$ | Multiplier | Underlying by contract |
| $Q$ | Quantity | Contracts |

**Assumptions:** isolated contract, aligned units, no fees and funding in mini-calculations.

## The mini example

Payoff `1 200 USD/BTC`, multiplier `0,10 BTC`, quantity `4`:

`1 200 × 0,10 × 4 = 480 USD` from flow gross cash.

## In OptionMesh

- **Modules:** Live Options Flow, OI Explorer, Chain Options and Contract Look-Up;
- **Fields:** side, OI, expiry, DTE, multiplier, quote currency and settlement currency;
- **Categories:** print/OI observed, flow and calculated standards;
- **Convention:** RAW retains native units; AGGREGATED documents its conversions;
- **To be verified:** venue, timestamp, style, index, currency and settlement.

## Three common mistakes

1. Read OI as an inventory of long positions → the owner and meaning remain unknown.
2. Confounding possibility of exercise and interest to exercise → this chapter teaches law, not a decision.
3. Apply a linear formula to an inverse contract → consult the official convention.

## What this chapter does not establish

It does not reconstitute a participant's portfolio, does not recommend any exercise, and does not replace venue specifications for actual settlement.

## Quick review

1. What does each party get at the start?
2. What is the symmetry of F‑03?
3. When can a European be exercised?
4. What is the difference between cash and physics?
5. What fields do you need to know to calculate a total flow cash?

<details>
<summary>View answers</summary>

1. The holder receives the contractual right and pays the premium; the writer receives the premium and bears the obligation.
2. The flow of the isolated contract for one side is the opposite of that of the other, under the assumptions given.
3. To the expected expiry.
4. Cash pays an amount; physical exchanges the underlying and the payment of the strike.
5. Unit payoff, multiplier, quantity and settlement currency.

</details>

## Chapter sources

- Options Industry Council, OCC and CME Group;
- Hull, mechanics of contract result;
- specifications of venues and OptionMesh conventions;
- version 0.1 verified on September 1, 2026.

---

# Guided summary of Chapter 2

This synthesis links the two chapters. It does not request any market decision.

## Educational dossier

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

OptionMesh receives the following form:

| Field | Educational value |
|---|---|
| Venue | P |
| Native Symbol | `BTC-USD-25SEP26-70000-C` (paradex format) |
| Standardized Underlying | BTC |
| Type | Call |
| Strike | USD 70,000 |
| Expiry | 25 September 2026, 08:00 UTC |
| Style | European |
| Multiplier | 0.10 BTC |
| Premium currency | USD in the example |
| Settlement | Cash USD on an index BTC/USD documented |
| Educational quantity | 3 contracts |
| Educational grant | USD 2,000 per BTC |
| Educational Settlement price | USD 76,000 |

## Step 1 — Identifying the Contract

The symbol reads BTC, date, strike and type. Metadata brings the hour, style, multiplier, premium currency, settlement mode and index.

The full sentence is:

> This is a European BTC call with a USD 70,000 strike, expiring on 25 September 2026 at 08:00 UTC. Each contract represents 0.10 BTC. The educational example settles in USD using the venue's stated BTC/USD index.

## Step 2 — Name Roles

The holder has the right to purchase economically. The issuer bears the corresponding obligation. The cash settlement means that the economic exercise does not necessarily lead to the delivery of BTC.

## Step 3 — Respecting Style

The contract is European. Its payoff is evaluated at the stated expiry; this sheet does not permit early American-style exercise.

## Step 4 — Calculate the educational payoff

By BTC:

$$
\max(76\,000-70\,000.0)=6\,000\ \text{USD/BTC}
$$

For three contracts from `0,10 BTC`:

$$
6\,000\times0.10\times3=1\,800\ \text{USD}
$$

The flow gross terminal is therefore worth `1 800 USD`, set in the given currency. If a venue actually uses another currency, its conversion rule should be explicitly added.

## Step 5 — Separate Payoff and Simplified Result

The total educational premium is:

$$
2\,000\times0.10\times3=600\ \text{USD}
$$

Under the simplified assumption of F‑03:

$$
\Pi_{\mathrm{long}}=1\,800-600=1\,200\ \text{USD}
$$

$$
\Pi_{\mathrm{short}}=-1\,200\ \text{USD}
$$

These amounts are not P&Ls. They exclude costs, financing, collateral, conversion and other positions.

## Step 6—State limits

This sheet does not allow you to know:

- the identity of the parties;
- the opening or closing character of a print;
- their other positions;
- their observed entry price if the educational premium does not come from the trade;
- the quality or liquidity of the market;
- the future price before it is observed in the Settlement.

## Final part check

### Question 1

Which fields come from the symbol and which fields require metadata?

### Question 2

Why should the native symbol be retained after normalization?

### Question 3

What right does the holder have?

### Question 4

Does the European style allow for an exercise ten days before expiry?

### Question 5

What is the contract payoff in the example?

### Question 6

What is flow gross terminal for three contracts?

### Question 7

What difference exists between premium currency and settlement currency?

### Question 8

Is the result F‑03 the overall result of the participant?

### Question 9

What does OI reveal about contract owners?

### Question 10

Make an impossible conclusion from an isolated print.

<details>
<summary>View explained answer</summary>

1. The symbol gives here underlying, USD family, date, strike and type. Time, style, multiplier, premium, settlement and index come from metadata.
2. It retains accurate identification, provenance and audit capacity.
3. An economic purchasing right to the strike.
4. No, not in the European definition presented.
5. `6 000 USD/BTC × 0,10 BTC = 600 USD`.
6. `600 × 3 = 1 800 USD`.
7. The first indicates the unit of quote or payment of the premium; the second asset paid to the final settlement.
8. No. It isolates the contract under simplified assumptions.
9. There is no certainty as to their identity, overall economic sense or entry price.
10. For example, "this participant necessarily anticipates an increase." The print isn't enough to prove it.

</details>

## Chapter 2 Validation Criteria

The game is controlled if the learner can:

- obtain at least 8 correct answers out of 10;
- describe a contract in one full sentence;
- preserve units through to final settlement;
- distinguish symbol, metadata and market data;
- explain right, obligation, style and settlement without inventing intent;
- cite at least three limits on what the terminal can reveal.

## Transition to Chapter 3

Chapter 2 answers the question: ** which contract is displayed and what rules define it? **

Chapter 3 will answer another question: **how do you distinguish payoff, premium, result, intrinsic value, time value and moneyness? **

The passage is logical: the object and its units must be identified before calculating its value.

---

# Chapter 2 Editorial Validation Grid

Before validation, check:

1. **Lisibility** — the eight specifications are understood without hidden vocabulary;
2. **Precision** — rights, obligations, styles and settlements are not so simplified as to become false;
3. **Traceability** — native symbol, standardized fields and metadata remain distinct;
4. **Units** — each example keeps multiplier, quantity and currency;
5. **Pedagogy** — each lesson contains demonstration, limitations, questions and correction;
6. **Neutrality** — no content proposes a strategy, signal or market decision;
7. **Coherence OptionMesh** — the formats and fields correspond to the schema and the connectors checked;
8. **Progress** — Chapter 3 can begin without hidden contractual prerequisites.
