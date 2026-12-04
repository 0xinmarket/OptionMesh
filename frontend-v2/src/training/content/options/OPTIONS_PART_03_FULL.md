# OptionMesh Academy — Chapter 4: Quotes, liquidity and lifecycle

**Course:** Understanding options
**Level:** D1 — Foundations
**Estimated duration:** 1 hour 15 minutes
**Contents:** 5 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

An option does not have a single price permanently visible. The bid, l'ask, midpoint, mark and last trade answer different questions. Their usefulness also depends on the size, freshness and quality of the quote.

Another source of confusion is that the last spot displayed is not necessarily the settlement price. This chapter therefore links market reading, quality control and end of life of the contract.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- read bid, ask, spread, size and side of notebook;
- distinguish midpoint, mark and last;
- detect an empty, cross, old or incomplete quote;
- decide whether a quote is usable for a given calculation;
- exercise, expire and settle in order;
- identify the official settlement price $S_T$;
- explain the possible gap between spot, index and settlement;
- keep source, timing and scope in any conclusion.

## Prerequisites

- Chapter 2 — specifications, exercise and settlement;
- Chapter 3 — payoff, premium, value and DTE.

---

# Lesson 4.1 — Bid, Ask and spread: what prices are actually available?

**Duration:** about 15 minutes
**Prerequisites:** Chapters 2 and 3
**Formulas:** absolute spread, relative spread and overview of F‑46

## Objectives

At the end of this lesson, you can:

- define bid, ask and associated sizes;
- calculate an absolute and relative spread;
- Distinguish better quote and depth available;
- place a fill in the spread;
- explain why a quote is not a performance guarantee.

## Short answer

The **bid** is the best displayed buying price; the **ask** is the best displayed selling price. Their difference is the **spread**.

These prices are meaningful only with their size, source and timing. A quote may disappear before execution, be insufficient for the quantity studied or represent only one venue.

## 1. Read both sides

| Field | Factual reading |
|---|---|
| Bid | Maximum price currently displayed on the buyer side |
| Bid size | Quantity displayed at this bid |
| Ask | Minimum price currently displayed on the sell side |
| Ask size | Quantity displayed at this ask |

Bid is not the "value" of the option and it is not an immutable promise. These are quotes observed at a given moment.

## Formula Sheet — Absolute and Relative Spread

### Role

Measure the gap between the best ask and the best bid.

### Formulas

$$
\mathrm{Spread}=Ask-Bid
$$

$$
\mathrm{Spread}_{rel}=\frac{Ask-Bid}{Mid}
\qquad
Mid=\frac{Bid+Ask}{2}
$$

### Plain-language reading

The absolute spread subtracts the bid from theask. The relative spread reports this deviation to the midpoint to compare options of different price levels.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $Bid$ | Best buyer price | Currency per unit/contract | Observed |
| $Ask$ | Best seller price | Same unit | Observed |
| $Mid$ | Average bid/ask | Same unit | Calculated |
| $Spread$ | Absolute deviation | Same unit | Calculated |
| $Spread_{rel}$ | Difference from midpoint | Decimal or percentage | Calculated |

### Assumptions

- Bid and Ask positive, comparable, same venue and timestamp coherent;
- $Ask\geq Bid$;
- non-zero midpoint;
- sizes and depth examined separately;
- no cost or market impact included.

### Worked example

With Bid `9,50 USD` and Ask `10,50 USD`:

$$
Spread=10.50-9.50=1.00\ \text{USD}
$$

$$
Mid=10.00\ \text{USD}
\qquad
Spread_{rel}=1/10=10\%
$$

### Intuition

The relative spread facilitates comparison. A spread of `1 USD` is low for an option at `1 000 USD`, but very wide for an option at `2 USD`.

### Limits

The spread does not measure all liquidity. It ignores quantity, depth beyond the best level, update speed and actual execution capability.

## 2. Overview of F‑46 — fill position in spread

When Bid and Ask are valid:

$$
\mathrm{Position}_{fill}=\frac{P_{fill}-Bid}{Ask-Bid}
$$

- close to `0`: fill near the bid;
- near `0,5`: fill near the midpoint;
- close to `1`: fill near the city.

This measure describes a relative location. It does not prove the actual aggressor when timestamps are imperfect or economic intent.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| order book | Bid × size | Ask × size | Spread | Description |
|---|---|---|---:|---|
| A | 9,90 × 50 | 10.10 × 40 | 0,20 | Tight for this size displayed |
| B | 7,00 × 2 | 13.00 × 1 | 6,00 | Large and shallow |
| C | — | 10.00 × 10 | — | Unilateral notebook, spread not computable |

For a descriptive requirement on `20 contracts`, order book A is not equivalent to a guarantee of 20 contracts at the displayed price: we still have to check the persistence and the rules of execution.

## In OptionMesh

- Chain options and Contract Look-Up display bid/ask when published;
- Live Options Flow can place a fill in a quote close to the timestamp;
- Chain Balance summarizes a quote relationship, not an inventory of intentions;
- RAW keeps venue, native prices and sizes;
- AGGREGATED should document the best multi-venue bid/ask method;
- missing bid or ask should not be replaced by zero.

## Common mistakes

### "The midpoint is executable"

Not necessarily. This is a calculated average.

### "Lift spread means unlimited quantity"

Wrong. Sizes and depth matter.

### "Fill au ask proves a new long position"

Wrong. Opening/closing and wallet remain unknown.

### "Ask without bid gives a spread equal to ask"

Wrong. The spread is not computable if one side is missing.

## What this lesson does not establish

A better quote does not guarantee future execution and does not alone measure the depth, impact or total liquidity of the market.

## Check your understanding

### Question 1

Bid `20`, ask `22`: calculate spread and midpoint.

### Question 2

What's the relative spread?

### Question 3

Does an ask from `12` without a bid make it possible to calculate a reliable midpoint?

### Question 4

Why should we read the size with the price?

<details>
<summary>View explained answers</summary>

1. Spread `2`, midpoint `21`.
2. `2/21 ≈ 9,52 %`.
3. No. The midpoint bid/ask requires both sides.
4. Because the price displayed is only available for a given quantity and may not cover the size studied.

</details>

## Key takeaway

- Bid and Ask are timed quotes, not a single price.
- Absolute and relative spread respond to two different comparisons.
- Size and depth complete the quote.
- An absent side makes the spread uncalculated.
- The position of the fill does not in itself reveal the intention.

## Sources

- Industry Council and CME options, bid/ask;
- market microstructure principles;
- Catalogue F‑46;
- methodology quotes and fills OptionMesh.

## Add to my notes

Compare two notebooks noting prices, sizes, absolute spread, relative spread, source and timestamp.

---

# Lesson 4.2 — Midpoint, mark and last price: what does each describe?

**Duration:** about 15 minutes
**Prerequisites:** Lesson 4.1
**Formula:** midpoint

## Objectives

At the end of this lesson, you can:

- calculate the midpoint;
- define mark and last without confusing them;
- choose the field suitable for a descriptive question;
- check the timestamps of each value;
- explain why three prices can diverge without contradiction.

## Short answer

- **Midpoint**: calculated average of the current bid and theask.
- **Mark**: estimate published by venue according to its methodology.
- **Last**: price of last recorded transaction.

These values may differ because they do not have the same origin or timing. None is automatically "the real price" in all uses.

## Formula sheet — Midpoint

### Role

Give the arithmetic center of a valid bid/ask quote.

### Formula

$$
Mid=\frac{Bid+Ask}{2}
$$

### Plain-language reading

We add bid and ask, then divide by two.

### Legend

| Symbol | Meaning | Unit | Origin |
|---|---|---|---|
| $Bid$ | Best buyer price | Currency per unit/contract | Observed |
| $Ask$ | Best seller price | Same unit | Observed |
| $Mid$ | Arithmetic centre | Same unit | Calculated |

### Assumptions

- two sides present, positive and uncrossed;
- even venue, consistent instrument and timing;
- midpoint not presented as executable price;
- sizes analysed separately.

### Worked example

Bid `240 USD`, ask `260 USD`:

$$
Mid=(240+260)/2=250\ \text{USD}
$$

### Intuition

The midpoint summarizes the center of the spread. Its stability depends entirely on the two input quotes.

### Limits

In a wide spread or one-sided notebook, the midpoint can be little informative or impossible to calculate. It does not guarantee any transactions.

## 1. The mark

The **mark price** is a reference value produced by the venue. Its method may combine an index, forward, IV, bounds, filters or internal rules.

Therefore:

- the venue which publishes it;
- its timestamp;
- its motto;
- the methodology, if available.

A mark of venue remains an observation published by this venue, even if it was calculated with a model.

## 2. Last

**last** is the price of the last trade. It can be old if no recent exchange has taken place. It may also be small or out of the current quote if the notebook has changed since then.

The last answer is "how much was the last transaction recorded?", not "how much is available now?".

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| UTC time | Bid | Ask | Mid | Mark | Last | Event |
|---|---:|---:|---:|---:|---:|---|
| 12:00:00 | 240 | 260 | 250 | 252 | 248 | Initial status |
| 12:00:05 | 250 | 270 | 260 | 261 | 248 | quote moves, no trade |
| 12:00:08 | 250 | 270 | 260 | 261 | 269 | New trade near theask |
| 12:00:15 | 245 | 255 | 250 | 253 | 269 | quote returns, last unchanged |

At 12:00:15, last `269` represents neither the bid nor the current midpoint.

## 3. Choose by question

| Description | Main field | Monitoring required |
|---|---|---|
| What quote is displayed now? | Bid/ask | Freshness and size |
| What is the centre of this quote? | Midpoint | Two valid sides |
| What reference publishes the venue? | Mark | Methodology and source |
| What price did the last trade have? | Last | Timestamp and size |
| What price did this precise print pay for? | Print price | Identifier and venue |

## In OptionMesh

- Contract Look-Up must display the fields with their exact name;
- Live Options Flow uses the print price, distinct from the mark;
- a mark IV from venue remains linked to the mark/method of this venue;
- The timings of quotes and trades must not be merged;
- A stale value remains visible as factual history but receives a warning.

## Common mistakes

### "Last is the current price"

False if no recent trade has occurred.

### "Mark and midpoint are always the same"

Wrong. The mark follows a method of venue.

### "Midpoint means execution in the middle"

Wrong. That's an average.

### "The most recent number visually has the most recent timestamp"

Not necessarily. Each field must keep its time stamp.

## What this lesson does not establish

The choice of a descriptive field does not guarantee its quality, execution or relevance to all models. Source, age and method must be associated.

## Check your understanding

### Question 1

Bid `80`, ask `100`: what is the midpoint?

### Question 2

Which field answers "price of the last trade"?

### Question 3

Which field answers "reference calculated and published by the venue"?

### Question 4

The last is two hours ago, but the notebook has ten seconds. Which one better describes the current quote?

### Question 5

Does a midpoint require a size identical to the Bid and theask?

<details>
<summary>View explained answers</summary>

1. `90`.
2. Last or price of the marked print.
3. The mark.
4. The recent bid/ask describes the current quote; Last is the history of the last trade.
5. No, but different sizes must be displayed and influence liquidity reading.

</details>

## Key takeaway

- Mid, mark and last have different origins.
- The midpoint requires two valid quotes.
- The mark is a value observation calculated by the venue.
- Last can be old.
- Each field retains its own timestamp.

## Sources

- CME and Options Industry Council, quotes and last;
- venues mark price documentation;
- market scheme OptionMesh.

## Add to my notes

Create four sentences starting with "This field answers..." for bid/ask, midpoint, mark and last.

---

# Lesson 4.3 — When does a quote become unusable?

**Duration:** about 15 minutes
**Prerequisites:** Lesson 4.1
**Formulas:** relative spread; announcement of F‑09/F‑10

## Objectives

At the end of this lesson, you can:

- detect a zero bid, missing ask, crossed quote and stale data;
- Distinguishing unavailable, invalid and unusable for precise calculation;
- explain partial coverage;
- apply a control grid before midpoint or IV;
- retain a rejected observation in the factual audit.

## Short answer

A quote is not simply good or bad. It may be:

- valid to describe a raw field;
- insufficient to calculate a midpoint;
- Unusable to reverse an IV;
- old but relevant as historical;
- Incoherent and need to reject with reason.

The verdict must always specify **usable for what**.

## 1. The main statements

| State | Example | Minimum consequence |
|---|---|---|
| Side absent | bid `—`, ask `10` | No midpoint/spread |
| Zero bid | bid `0`, ask `10` | Potentially illiquid wing; Method rule required |
| Cross-quote | bid `12`, ask `10` | BBO inconsistent for standard calculations |
| Negative quote | ask `−1` | Invalid |
| Stale | age 20 min for a fast flow | Warning or exclusion according to use |
| Zero size | present price, size 0 | No quantity actually displayed |
| Partial coverage | a venue responds out of three | Incomplete scope to report |

## 2. Cross-quote

A quote is crossed when $Bid>Ask$. This may be:

- unaligned timestamps;
- incorrect multi-venue aggregation;
- a source error;
- a very short window during an update.

OptionMesh should retain the `bbo_crossed` diagnosis, or an equivalent status, and avoid silently using a supposedly executable midpoint.

## 3. Zero bid and missing value

A bid equal to zero is a different observation of an absent bid:

- `0`: the source publishes a zero price or an equivalent documented convention;
- `—`/null: no exploitable value available.

Some index methodologies use zero bids to stop a wing after a defined number of occurrences. This specific rule should not become a universal rule for all modules.

## 4. Freshness depends on the intended use

A 30-second-old quote can be too old to rank a quick print, while remaining acceptable in a historical daily report.

The freshness therefore requires:

- a source or reception timestamp;
- current age;
- a threshold defined by the module;
- intended use of the calculation.

## 5. Price points — overview

The F‑09/F‑10 will later verify that a premium complies with no-arbitrage limits under given assumptions. Here, it is sufficient to note that a positive price is not automatically consistent.

An apparent violation must trigger a check of:

- style;
- spot/forward and timestamps;
- rate/carry;
- currency and multiplier;
- quality of bid/ask.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| quote | Bid | Ask | Age | Verdict for midpoint | Verdict for archive |
|---|---:|---:|---:|---|---|
| A | 9 | 11 | 2 s | Usable | Keep |
| B | — | 11 | 2 s | Not computable | Keep theask |
| C | 12 | 11 | 1 s | Reject: Cross | Keep with diagnosis |
| D | 0 | 4 | 3 s | Specific method | Keep zero bid |
| E | 9 | 11 | 25 min | Stale for real time | Keep as a history |
| F | 9 | 11 | 2 s | Usable, but coverage is 1/3 | Keep with partial scope |

The rejection of a calculation does not mean deletion of the source observation.

## In OptionMesh

- Live, stale, partial, unavailable and failed states must remain distinct;
- `bbo_crossed` is a diagnosis, not an arbitrarily corrected value;
- a module d-IV may reject a quote that the Live Flow retains as an observation;
- RAW shows the source required for the audit;
- AGGREGATED displays the venues included and missing;
- null never becomes zero.

## Common mistakes

### "Excluded quote means non-existent"

Wrong. It can remain a factual observation with a status.

### "Stale has a universal threshold"

Wrong. The threshold depends on the use and the module.

### "Zero bid and bid absent are identical"

Wrong. One is a published value, the other is an absence.

### "Aggregating multiple venues automatically corrects inconsistencies"

Wrong. The timestamps, units and contracts must first be aligned.

## What this lesson does not establish

A quality grid does not measure every aspect of liquidity and does not guarantee that a valid quote is executable for a given size.

## Check your understanding

### Question 1

Bid `15`, ask `14`: what diagnosis?

### Question 2

Bid absent, ask `8`: can the midpoint be calculated?

### Question 3

Why can a quote be rejected for IV calculations but retained in history?

### Question 4

What is the difference between stable and unavailable?

### Question 5

Should coverage of 1 venue out of 3 be displayed as complete?

<details>
<summary>View explained answers</summary>

1. Cross quote, because bid is higher than ask.
2. No. Two valid sides are needed.
3. It remains a published fact, but does not satisfy the entries required by the calculation.
4. Stale means available but old value; Unavailable means not available/exploitable.
5. No. The partial scope shall be visible.

</details>

## Key takeaway

- Quality depends on the calculation envisaged.
- Crossed, unilateral, zero bid and stale are distinct states.
- A rejected observation remains auditable.
- RAW preserves provenance; AGGREGATED announces its coverage.
- No value and zero never replace.

## Sources

- quality principles of market data;
- methodologies of variance indices for zero bid;
- catalogue F‑09/F‑10;
- states and diagnoses OptionMesh.

## Add to my notes

Check six quotes for each: status, authorized use, reason for possible exclusion and source.

---

# Chapter 4 review — Block 1: Read a Market of Options
## Question 1 — Spread

Bid `40`, ask `50`: calculate spread, midpoint and relative spread.

## Question 2 — Prices

What is the difference between mark and last?

## Question 3 — Unilateral quote

What can be kept when an Ask exists without a Bid?

## Question 4 — Crossing

Why should not Bid `21` and Ask `20` silently produce a midpoint?

## Question 5 — Fresh

Is a stale quote identical to an absent quote?

## Question 6 — Size

Why doesn't the best Ask guarantee this price for 100 contracts?

## Question 7 — Fill

What does F‑46 describe and what does it not prove?

## Question 8 — scope

How to present an aggregation when two out of three venues are unavailable?

<details>
<summary>View full answer</summary>

1. Spread `10`, midpoint `45`, relative spread `10/45 ≈ 22,22 %`.
2. Mark is a reference to calculated venue; Last is the price of the last trade.
3. As an observation, with bid and midpoint unavailable.
4. The quote is crossed and indicates misalignment or inconsistency.
5. No. Stale is available but old; missing does not provide any value.
6. The displayed size and depth can be less than 100.
7. It places a fill in the spread; it does not prove the aggressor or the overall intent.
8. As partial coverage, with the venue included and the two missing names.

</details>

## Control criterion

The chapter is understood if the learner can:

- obtain at least 6 correct answers out of 8;
- name the right field according to the question;
- calculate spread and midpoint with their units;
- refuse a calculation when its entries are invalid;
- keep the source of a rejected observation.

---

## Essential note — Quotes, prices and quality

**Reading time:** 3-4 minutes
**Scope:** Lessons 4.1–4.4

## The objective in one sentence

Choose the right price field and check that a quote is fairly complete, fresh and consistent for the intended use.

## Essential concepts

1. Bid and Ask are the best prices displayed with sizes.
2. The absolute spread is $Ask-Bid$; the relative reports it to the midpoint.
3. The midpoint is calculated and not guaranteed at execution.
4. The mark is published by venue according to its method.
5. Last is the last trade and can be old.
6. A cross-quote has $Bid>Ask$.
7. Zero bid, absence and stale are three different states.
8. A quote may be factual but not usable for a particular calculation.
9. Partial coverage and provenance must remain visible.

## Terms to know

| Term | Short definition |
|---|---|
| Bid/ask | Best buyer/seller price displayed |
| Spread | Difference between Ask and Bid |
| Midpoint | Average bid/ask |
| Mark | Reference calculated and published by the venue |
| Last | Price of last transaction |
| Stale | Available but too old for use |
| Crossing | Bid higher than Ask |

## The formulae to be used

$$
Spread=Ask-Bid
\qquad
Mid=\frac{Bid+Ask}{2}
$$

$$
Spread_{rel}=\frac{Ask-Bid}{Mid}
$$

## The mini example

Bid `40`, ask `50`: spread `10`, midpoint `45`, relative spread `22,22 %`.

## In OptionMesh

- **Modules:** Chain, Contract Look-Up and Live Flow;
- **Fields:** bid, ask, mark, last, size, source and timestamp;
- **States:** live, stale, partial, unavailable, failed and bbo crossed;
- **To be checked:** venue, freshness, size, coverage and fashion.

## Three common mistakes

1. Call midpoint executable price → it's an average.
2. Turn null to zero → keep absence.
3. Remove a rejected quote → keep it with its reason for exclusion.

## What this chapter does not establish

It does not guarantee execution, does not measure the entire depth and does not reveal the intention of a print.

## Quick review

1. What does the relative spread calculate?
2. What is the difference between mark and midpoint?
3. When is a quote crossed?
4. Why does the stale threshold depend on the intended use?
5. What should partial aggregation show?

<details>
<summary>View answers</summary>

1. Bid/ask deviation reported at midpoint.
2. The midpoint is an average; the mark follows a method of venue.
3. When the bid is higher than theask.
4. An acceptable age for a report may be too long to rank a fast trade.
5. Included venues, missing and partial status.

</details>

## Chapter sources

- Options Industry Council, CME and microstructure;
- venues methodologies;
- OptionMesh conventions;
- version 0.1 verified on September 1, 2026.

---

# Lesson 4.4 — What happens at exercise and expiry?

**Duration:** about 15 minutes
**Prerequisites:** Chapter 2 and Chapter 3
**Formulas:** F‑01/F‑02 applied to the settlement price

## Objectives

At the end of this lesson, you can:

- putting end-of-life events in order;
- distinguish between the end of trading, expiry, exercise and settlement;
- calculate the payoff once $S_T$ official;
- correct treatment of ITM, ATM and OTM to the Settlement;
- recognize an expired contract without inventing an DTE.

## Short answer

The terminal cycle follows venue rules: end of trading, index determination, expiry or exercise according to style, payoff calculation and settlement.

A European option receives its terminal payoff from the official settlement price $S_T$. A generic spot observed just before expiry is not sufficient.

## 1. Separate events

| Event | Role |
|---|---|
| End of negotiations | Last time orders can be accepted according to the venue |
| Expiry | Extinction of contractual law |
| Year | Implementation of the law according to the rules |
| Assignment | Implementation of the short-side obligation |
| Determination of $S_T$ | Calculation of the index or settlement price |
| Settlement | Final payment or delivery |

These moments may coincide or be separated. The form for venue should specify this.

## 2. ITM, ATM and OTM at expiry

For a call:

- $S_T>K$: positive payoff;
- $S_T=K$: zero payoff;
- $S_T<K$: zero payoff.

For a put, the payoff is positive when $S_T<K$.

A venue may apply an automatic exercise threshold or rounding. The theoretical formula and the operational flow must therefore be linked to the published rule.

## 3. Expiration and DTE

Before expiry, DTE is positive and fractional. At the exact moment, it tends to zero. After expiry, the contract receives an `expired` statement.

OptionMesh must not produce a positive DTE to keep a contract in an active view. An expired contract may remain in history, but it must be Tombstoned or separated from the active series according to the module.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Two European contracts share $K=70\,000$ USD and expire at `08:00 UTC`.

| Time | Event |
|---|---|
| 07:59:30 | Latest rates observed; they are not yet $S_T$ |
| 08:00:00 | Expiration according to form |
| 08:00–08:05 | educational window of index calculation |
| 08:05:10 | $S_T=66\,000$ USD published |
| 08:06:00 | Payoffs calculated and settlement launched |

Payoffs by BTC:

$$
C_T=\max(66\,000-70\,000.0)=0
$$

$$
P_T=\max(70\,000-66\,000.0)=4\,000\ \text{USD/BTC}
$$

With a multiplier of `0,10 BTC`, put produces `400 USD per contract` before premium and cost.

## In OptionMesh

- expiration keeps date, time and time zone;
- DTE is calculated in UTC and remains fractional;
- The expired state must not be masked by a fallback;
- active channels do not silently retain expired contracts after a full snapshot;
- Contract Look-Up can keep the historical record and settlement;
- $S_T$ should cite its official source.

## Common mistakes

### "The last quote is the payoff"

Wrong. Payoff awaits settlement price.

### "ATM gives a positive payoff"

At $S_T=K$, F‑01 and F‑02 are zero.

### "An expired contract may remain active with DTE 0"

The expired state must be explicit; zero does not replace the life cycle.

### Exercise and settlement are always simultaneous

The venue can separate the steps.

## What this lesson does not establish

The teaching chronology does not replace the exact schedules and procedures of each venue. It does not teach any decision to exercise.

## Check your understanding

### Question 1

Place in order: settlement, end of negotiation, determination of $S_T$, expiry.

### Question 2

Call $K=2\,500$, $S_T=2\,700$: payoff via ETH ?

### Question 3

Put the same strike and $S_T$: payoff?

### Question 4

What should OptionMesh display after expiry?

<details>
<summary>View explained answers</summary>

1. The exact order depends from the venue, but typically end of negotiation, expiry/window of determination, publication of $S_T$, then settlement.
2. `200 USD/ETH`.
3. `0 USD/ETH`.
4. An expired state and the appropriate historical data, without DTE invented active.

</details>

## Key takeaway

- Terminal events have distinct roles.
- $S_T$ comes from the settlement convention.
- F‑01/F‑02 apply after determination of $S_T$.
- ATM terminal gives a zero gross payoff.
- An expired contract must be explicitly identified.

## Sources

- OCC and CME, exercise/expiry;
- venues settlement specifications;
- F‑01/F‑02;
- life cycle of contracts OptionMesh.

## Add to my notes

Build a UTC end-of-life time line by quoting the source of each hour.

---

# Lesson 4.5 — What is the final settlement price?

**Duration:** about 15 minutes
**Prerequisites:** Lesson 4.4
**Formulas:** F‑01/F‑02 with $S_T$ defined by the index

## Objectives

At the end of this lesson, you can:

- distinguish spot, index, mark, forward and settlement price;
- read an index calculation window;
- choose the right $S_T$ for the payoff;
- describe a baseline deviation without assigning a certain cause;
- refuse the use of a generic spot as an official settlement.

## Short answer

The settlement price is defined by the contract. It can be a composite index or average on a window, and differ from the last trade in underlying.

For F‑01/F‑02, $S_T$ must be this official price. Using another spot changes the calculated payoff.

## 1. Five prices, five roles

| Prices | Main role |
|---|---|
| Spot | Current price of a source or market |
| Index | Reference constructed from defined sources |
| Mark | Value published by a venue for option or underlying |
| Forward | Reference d-expiry incorporating time/carry |
| Settlement price | Official value used for the expired contract |

They can be close without being interchangeable.

## 2. Calculation window

A method can average several observations to reduce the influence of an isolated point. It shall specify:

- sources included;
- the length of the window;
- frequency of observations;
- processing of outliers or missing values;
- rounding policy;
- the emergency procedure.

## 3. Descriptive baseline deviation

You can write:

$$
\mathrm{Spread}=Spot_{observed}-SettlementIndex
$$

This difference describes two values and two timestamps. It does not prove manipulation, error or future convergence without further analysis.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

call has $K=70\,000$ USD. The average teaching method is four observations:

| Instant | Index BTC/USD |
|---|---:|
| 08:00 | 69 800 |
| 08:01 | 70 000 |
| 08:02 | 70 200 |
| 08:03 | 70 400 |

$$
S_T=(69\,800+70\,000+70\,200+70\,400)/4=70\,100\ \text{USD}
$$

The last trade from another source is `70 700 USD` at 08:03.

| Input used | Payoff call by BTC |
|---|---:|
| Official index 70 100 | 100 USD |
| Last Trade 70 700 | USD 700 |

Only the official index is $S_T$ of the teaching contract. The second calculation illustrates the error produced by a bad source.

## 4. Emergency source

If an index component is missing, the venue may provide a backup hierarchy. OptionMesh must display when the settlement or metric uses:

- the main source;
- an alternative source;
- a cache;
- a static value;
- no valid results.

A silent fallback turns a convention into an invisible fact.

## In OptionMesh

- the global ticker indicates a context spot, not automatically $S_T$;
- Contract Look-Up must return to the index specification;
- historical modules retain the source and timing of the settlement;
- an educational calculation explicitly calls the index used;
- cache, stall or fallback are reported;
- several venues do not necessarily share the same $S_T$.

## Common mistakes

### "The price displayed at the top of the terminal is the settlement"

False without contractual proof.

### "The mark of the option is $S_T$"

Wrong. These are two different objects.

### "Two venues expiring at the same time have the same index"

Wrong. Baskets and methods may differ.

### "An average always equals the last observation"

Wrong. It depends on the whole window.

## What this lesson does not establish

A gap between spot and index does not reveal its cause and does not predict their evolution. The official method remains the authority for the settlement.

## Check your understanding

### Question 1

What price should be used in F‑01/F‑02 at expiry?

### Question 2

Average of 98, 100, 102: which $S_T$?

### Question 3

With $K=99$, what is the corresponding payoff call?

### Question 4

Why must an index fallback be disclosed?

<details>
<summary>View explained answers</summary>

1. The official settlement price defined by the contract.
2. `100`.
3. `max(100−99,0)=1` per unit.
4. To make it visible that the main source or method was not used.

</details>

## Key takeaway

- $S_T$ is a contractual definition.
- Spot, index, mark, forward and settlement have different roles.
- A window requires sources, frequency and treatment of absences.
- A bad source changes the payoff.
- Any fallback must be explicit.

## Sources

- CME and venues crypto settlement methodologies;
- index documentation;
- F‑01/F‑02;
- rules of origin and fallback OptionMesh.

## Add to my notes

Choose a specification and note its basket, window, frequency, rounding policy, fallback and publication time.

---

# Chapter 4 review — Block 2: Expiry and Settlement
## Question 1 — Cycle

What difference exists between expiry and settlement?

## Question 2 — Call

With $K=50$, $S_T=58$, calculate the payoff call.

## Question 3 — Put

With the same values, calculate the payoff put.

## Question 4 — ATM

What are the payoffs when $S_T=K$?

## Question 5 — Index

Why doesn't the last spot automatically replace $S_T$?

## Question 6 — Average

Calculate the average of 49, 50, 51 and 54.

## Question 7 — Expired State

How to process an expired contract in an active chain?

## Question 8 — Fallback

What information should accompany a rescue source?

<details>
<summary>View full answer</summary>

1. Expiration extinguishes the right; the settlement pays or delivers the flow according to the procedure.
2. `8` per unit.
3. `0`.
4. Zero for call and put.
5. The contract defines an index or official method.
6. `(49+50+51+54)/4=51`.
7. Mark it as expired and remove or tombstone it in the active view according to the method, without erasing history.
8. Source used, reason, timing, freshness and impact on status.

</details>

## Control criterion

The chapter is understood if the learner can get 6/8, order the terminal cycle, choose the right $S_T$, calculate the payoffs and explain the fallbacks.

---

## Essential note — Expiry and settlement price

**Reading time:** 3-4 minutes
**Scope:** Lessons 4.5–4.8

## The objective in one sentence

Link the end of the contract to the official price that determines its payoff.

## Essential concepts

1. End of trading, expiry, index and settlement may be separate.
2. $S_T$ is the settlement price defined by the contract.
3. The last or last spot is not automatically $S_T$.
4. F‑01/F‑02 apply to the official settlement.
5. ATM terminal gives a zero payoff.
6. DTE is fractional before expiry; After that, the state expires.
7. An index window specifies sources, frequency, filters and rounding.
8. A fallback must be visible and traceable.

## Terms to know

| Term | Short definition |
|---|---|
| Expiry | Extinction of law |
| Settlement price | Official Payoff Award |
| Index | Reference constructed using a method |
| Window | Observation interval used |
| Fallback | Emergency source or method |
| Expired | Status of a contract reached expiry |

## The formulae to be used

$$
C_T=\max(S_T-K,0)
\qquad
P_T=\max(K-S_T,0)
$$

## The mini example

Average index `70 100`, strike `70 000`: payoff call `100 USD` per unit. A last at `70 700` does not change the settlement if the contract does not use it.

## In OptionMesh

- **Modules:** Contract Look-Up, Chain and History;
- ** Fields:** expiry, DTE, state, settlement source and timing;
- **To be verified:** venue, UTC time, index, fallback and currency.

## Three common mistakes

1. Use the global ticker as $S_T$ → see the official sheet.
2. Keep an expired in the active chain → mark the life cycle.
3. Hide a fallback → show source and status.

## What this chapter does not establish

It does not predict the final index before its publication and does not attribute a cause to the spot/index spread.

## Quick review

1. What does $S_T$ represent?
2. When is F‑01/F‑02?
3. Why is ATM terminal worth zero?
4. What happens to DTE after expiry?
5. What should a fallback reveal?

<details>
<summary>View answers</summary>

1. The official settlement price.
2. Once $S_T$ is determined at expiry.
3. The difference between strike and settlement is zero.
4. The contract shall expire; no DTE active is invented.
5. Source, reason, timing, freshness and scope.

</details>

## Chapter sources

- OCC, EMC and venues documentation;
- index methodologies;
- rules OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Guided summary of Chapter 4

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

A call from strike `100 USD` displays at 07:59 UTC: bid `8`, Ask `12`, Mark `10,5`, Last `13` 20 minutes old. The average official index published after 08:00 is worth `106 USD`.

1. Spread: `4 USD`; midpoint: `10 USD`; Relative spread: `40 %`.
2. Last is historical and static for instant reading.
3. The mark is a reference to venue, distinct from the midpoint.
4. At expiry, $S_T=106$, so payoff call is worth `6 USD` per unit.
5. None of the bid/ask/mark/last option prices replace the underlying index.

## Final part check

### Question 1

What's the midpoint?
### Question 2

Which field indicates that data are stale?
### Question 3

Is Mark a trade?
### Question 4

What price enters F‑01?
### Question 5

What's the payoff?
### Question 6

Was the midpoint guaranteed for execution?
### Question 7

What is missing to judge depth?
### Question 8

Why keep the last stale?
### Question 9

What happens to the contract after payment?
### Question 10

What conclusion of intention is impossible?

<details>
<summary>View explained answer</summary>

1. `10 USD`.
2. Last, 20 minutes old.
3. No, it's a calculated/published reference.
4. Official index `106 USD`.
5. `6 USD` per unit.
6. No.
7. Sizes and levels beyond the best price.
8. There remains a historical fact with timestamp.
9. It passes to the expired state and remains available according to historical policy.
10. One cannot deduct an intention on the sole side or type of trade.

</details>

## Chapter 4 Validation Criteria

The part is controlled with at least 8/10 and a correct explanation of bid/ask, quality, terminal cycle and choice of $S_T$.

## Transition to Chapter 5

Chapter 5 introduces discounting, forwards, carry, put-call parity, no-arbitrage bounds and static no-arbitrage relationships to explain the constraints linking these prices.

---

# Chapter 4 Editorial Validation Grid

Check: five lessons, two sheets, exact calculations, separate quality states, visible timestamps, text alternatives, no strategy and correspondence with OptionMesh fields.
