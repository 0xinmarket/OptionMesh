# OptionMesh Academy — Chapter 13: Microstructure, volume, open interest and flow

**Course:** Understanding options
**Level:** D1 to I2 — Beginner accompanied to intermediate
**Estimated duration:** 1 hour 25 minutes
**Contents:** 5 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

A terminal shows traces of market, not complete history of participants. Quote, order, execution, print, volume and OI answer different questions.

This chapter learns to say exactly what is observed, calculated, inferred or unknown before addressing aggregate exposures.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- Distinguishing order, quote, notebook, execution and print;
- calculate the position of a fill in the spread;
- read an apparent side without inventing an intention;
- distinguish period volume and snapshot of OI;
- explain the limits of multi-leg transactions;
- calculate imbalance, VPIN and CDF rank;
- Identify warmup, calibration and parameter dependence.

## Prerequisites

- Chapter 4 — Rating, liquidity and execution ;
- Basic statistics for the lesson VPIN.

---

# Lesson 13.1 — Order, quote or trade: what does each record?

**Duration:** about 16 minutes
**Prerequisites:** Chapter 4
**Formula:** none

## Objectives

At the end of this lesson, you can:

- distinguish events from the cycle of an order;
- define quote, notebook, execution and print;
- identify what a public flow does not show;
- reconstruct a factual timeline;
- avoid assigning an intention.

## Short answer

An order is an instruction. A quote represents available prices and sizes. A performance brings together compatible interests. A public print is the published recording of this transaction.

A print does not necessarily reveal the prior position, the participant's intent, all legs, whether the trade opened or closed a position, or the orders cancelled around it.

## 1. Objects

| Subject matter | Definition | Still visible in a print? |
|---|---|---|
| Order | instruction with prices, sizes and conditions | No |
| quote | best published bid/ask or depth | only if captured |
| Amendment | change of order | No |
| Cancellation | withdrawal before execution | No |
| Implementation | Matching | Yes, in published form |
| Print | public record of execution | object displayed |

A venue may publish a side field. Otherwise, the side is inferred only from the fill price relative to the bid and ask. These two sources are not equivalent.

## 2. Three levels of certainty

- **observed**: field received from source;
- **calculated or inferred**: result of a documented rule;
- **Unknown**: missing information from flow public.

A professional interface does not turn "unknown" into a silent assumption.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Chronology:

1. bid book `9`, ask `11`;
2. a purchase limit order at `10` is added;
3. it is cancelled without execution;
4. a transaction from `5` contracts prints to `11`;
5. the notebook becomes Bid `9`, Ask `12`.

The public Live Flow mainly shows stage 4 and possibly the quotes around the print. It does not prove that the cancelled order and the print belong to the same participant.

## In OptionMesh

- Live Flow reads `observed public prints`;
- source, contract, timestamp, price and size are observed fields where they exist;
- apparent side and heuristic bias are labelled as calculated;
- complete unexecuted orders are not claimed to be observed;
- RAW and AGG indicate the level of transformation.

## Common mistakes

### "A print tells the whole story"

It is only a published record of execution.

### "Cancellation equals transaction"

A cancellation removes an instruction without necessarily executing anything.

### "Even timestamp means even actor"

Time proximity does not prove identity.

## What this lesson does not establish

A single print does not establish the participant's intent, portfolio, opening or closing status, or future view.

## Check your understanding

### Question 1

What difference between execution and print?

### Question 2

Does a cancellation necessarily appear in Live Flow?

### Question 3

What are the three levels of certainty?

<details><summary>See responses</summary>

1. Execution is the economic event; the print is its published trace.
2. No.
3. Observed, calculated/inferred and unknown.

</details>

## Key takeaway

- the public flow is a partial view;
- observation and inference remain separate;
- Lack of information should not become a story.

## Sources

- Harris, Trading and Exchanges;
- microstructure documentation of venues;
- Data contract OptionMesh Live Flow.

## Add to my notes

Classify five fields of the Live Flow between observed, calculated and unknown.

---

# Lesson 13.2 — Where was the trade executed within the spread?

**Duration:** about 16 minutes
**Prerequisites:** Lesson 4.1 and Lesson 13.1
**Formula:** F‑46

## Objectives

At the end of this lesson, you can:

- calculate a position in the spread;
- read `0 %`, `50 %` and `100 %`;
- Distinguish gross value and limited display;
- treat zero or cross spread;
- limit the interpretation of the apparent side.

## Short answer

The position of a fill normalizes its price between the contemporary bid and theask. `0 %` corresponds to the bid, `100 %` at l'ask and `50 %` in the middle.

It remains unavailable if the spread is not valid. An execution close to l'ask does not prove an opening or an upturn.

## Academic formula F‑46 — Position of a fill in the spread

**Role:** place a price executed between bid and ask.

$$
Position=100\times
\frac{Price_{fill}-Bid}{Ask-Bid}
$$

**Plain-language reading:** distance from fill to bid divided by spread width, expressed over 100.

**Legend:**

- $Price_{fill}$: public price of the transaction;
- $Bid,Ask$: timestamped reference quote;
- result: percentage of position in spread;
- condition: $Ask>Bid$ and valid quotes.

**Assumptions:** bid/ask sufficiently contemporary of the fill, same contract and same units.

## Worked example

With Bid `10`, Ask `12` and Fill `11,5`:

$$
Position=100\times\frac{11.5-10}{12-10}=75\%
$$

The fill is three-quarters of the way from the bid to theask.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Fill | Gross position | Reading |
|---:|---:|---|
| 9,5 | −25 % | under the reference bid |
| 10 | 0 % | to bid |
| 11 | 50 % | midpoint |
| 12 | 100 % | at l`ask |
| 12.5 | 125% | above the reference ask |

The graphical display can limit the gauge to `[0,100]`, but the raw field and the non-spread status must remain accessible.

## In OptionMesh

- `Flow Fill Meter` displays the calculated position;
- the tooltip distinguishes observed fill and reference quote;
- zero, negative or absent spread produces `null`;
- value outside spread is reported before visual bounding;
- the gauge has no recommendation.

## Common mistakes

### "100% means certain purchase"

This means only fill at the reference level.

### "A zero spread gives 50%"

Division is impossible; the result must be unavailable.

### "A value without spread is necessarily false"

It may result from an asynchronous quote, a rapid market move or invalid data that require diagnosis.

## What this lesson does not establish

The position does not reveal opening/closing, portfolio, future direction, or certain aggressiveness without additional context.

## Check your understanding

### Question 1

What is the result for a midpoint fill?

### Question 2

What if Ask equals Bid?

### Question 3

Why should we keep the gross value off spread?

<details><summary>See responses</summary>

1. `50 %`.
2. Return `null` with an `invalid_spread` status.
3. To diagnose asynchronism or anomaly instead of masking it.

</details>

## Key takeaway

- F‑46 is a bid-ask standard;
- quote and fill must be synchronized;
- position in spread and intention are two different objects.

## Sources

- market microstructure;
- Lee–Ready and classification limits;
- OptionMesh F‑46.

## Add to my notes

Calculate the positions of three fills with the same spread.

---

# Lesson 13.3 — How do I read a side or side classification?

**Duration:** about 16 minutes
**Prerequisites:** Lesson 13.2
**Formula:** documented heuristic logic

## Objectives

At the end of this lesson, you can:

- distinguish published and inferred sides;
- read ASK/BID badges;
- include bias derived from the option type;
- processing multi-leg and missing information;
- draft an acceptable factual sentence.

## Short answer

ASK or BID can come from the venue or from a heuristic based on the position of the fill. A bullish/bearish badge then often combines the type of option and the apparent side.

This classification describes a reading rule. It does not demonstrate the participant's net position, openness or intention.

## 1. Source from side

Possible order of trust:

1. field explicitly published by the venue;
2. inference from a timestamped fill and quote;
3. if the quote is missing, invalid or too far away.

The terminal must display which of these three situations applies.

## 2. Example of heuristic matrix

| Type | Apparent side | Possible descriptive badge |
|---|---|---|
| Call | ASK | bullish |
| Call | BID | bearish |
| Put | ASK | bearish |
| Put | BID | bullish |

The matrix implicitly assumes an isolated transaction. A participant may close a position, hedge another risk or execute one leg of a combination.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Print: call, fill at l'ask, size `20`.

- observed: call or put type, price, size and possibly the quote;
- Calculation: position `100 %`;
- heuristic: ASK apparent side, bullish badge;
- unknown: opening or closing status, prior position, other legs and intent.

Acceptable phrase: "call has been printed at the reference level and receives the bullish heuristic badge. "

Excessive Phrase: "An actor opens an upside and anticipates an increase. "

## In OptionMesh

- ASK/BID displays its provenance `source` or `inferred`;
- the bias badge is explicitly heuristic;
- identified legs prevent a misleading isolated reading;
- missing essential information produces `unknown`;
- The bias filters are not called signals.

## Common mistakes

### "ASK means open long position"

The print does not reveal the previous state of the portfolio.

### "Put sold always means bullish"

This reading ignores closure, combination, coverage and assignment.

### "A badge summarizes the intention"

It summarizes only one rule from limited fields.

## What this lesson does not establish

Classification does not allow a belief, identity, clear position or future movement to be attributed.

## Check your understanding

### Question 1

What difference separates published side and inferred side?

### Question 2

What badge gives the matrix to a put printed at l-ask?

### Question 3

Why does a multi-leg limit this reading?

<details><summary>See responses</summary>

1. The first comes from a source field; the second of a local rule.
2. Bearish according to the matrix, without conclusion of intent.
3. The economic meaning depends on all legs.

</details>

## Key takeaway

- apparent side, badge and intention are not synonymous;
- any inference displays its rule;
- a factual sentence keeps unknowns.

## Sources

- Lee–Ready, Trade Classification;
- microstructure literature;
- presentation rules OptionMesh Live Flow.

## Add to my notes

Rewrite an excessive interpretation into a strictly factual sentence.

---

# Chapter 13 review — Block 1
1. What difference between order and print?
2. What information does a participant have?
3. Write F‑46.
4. What does a position of `50 %` mean?
5. What to do with a zero or cross spread?
6. What difference separates published and inferred?
7. What does a bullish badge mean in this chapter?
8. Why is an isolated leg ambiguous?

<details><summary>See corrected</summary>

1. An order is an instruction; a print is a published execution.
2. Prior position, opening or closing status, intent and other legs.
3. $100(Price_{fill}-Bid)/(Ask-Bid)$.
4. The fill is at the midpoint of the retained quote.
5. Return unavailable.
6. Origin: source against calculation rule.
7. The result of a type/side heuristic, not a forecast.
8. Its role depends on the complete combination.

</details>

---

## Essential note — Order, quote, print and apparent side

**Reading time:** 3 minutes
**scope:** Lesson 13.1 to Lesson 13.3

## Essentials

An order is an instruction; a quote publishes prices and sizes; a matching performance of interests; A print is the public record of this execution. The Live Flow shows public prints, not the entire cycle of orders, cancellations, positions and motivations.

The position in the spread is $100(Price_{fill}-Bid)/(Ask-Bid)$. Zero corresponds to the bid, 50 to the midpoint and 100 to the ask. The calculation requires $Ask>Bid$, the same contract and sufficiently close timestamps. The non-spread values may be limited for the gauge, but their gross value remains visible for diagnosis.

ASK/BID can be published by the source or inferred from the fill. A bullish/bearish badge then combines type and apparent side according to a matrix. This badge is a descriptive heuristic. It does not reveal opening/closing, net position, intention, or future.

OptionMesh distinguishes `observed`, `calculated/inferred` and `unknown`. Missing data does not become zero or certainty. For a multi-leg trade, reading one contract in isolation may contradict the economic meaning of the complete combination.

## Mini glossary

- **order**: instruction not necessarily executed;
- **quote**: published prices and available sizes;
- **print** : published transaction ;
- ** apparent side**: source or inferred side;
- **Heuristic**: useful rule but not evidence of intent.

The timestamp of the reference quote must accompany that of the print: without controlled temporal proximity, even a properly programmed classification can become misleading.

## Five review questions

1. What record does Live Flow show primarily?
2. What condition makes F‑46 computable?
3. What does `100 %` mean strictly?
4. How should an inferred side be labelled?
5. What level of certainty has an assumed intention?

## Short answers

1. Public prints observed.
2. An ask strictly superior to the bid, with comparable quote.
3. Fill at the selected task level.
4. As calculated/inferred with its rule.
5. Unknown since the print alone.

## Sources

- Harris, Trading and Exchanges;
- Lee–Ready;
- OptionMesh F‑46.

---

# Lesson 13.4 — Volume and open interest: why don't they tell the same thing?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 13.1
**Formula:** preparation of F‑41

## Objectives

At the end of this lesson, you can:

- separate flow from period and stock at a moment;
- explain why volume and variation of OI differ;
- compare two snapshots of the same scope;
- identify unknown opening/closure;
- recognize a multi-leg transaction.

## Short answer

Volume sums contracts traded over a period. Open interest is a stock of open contracts at a snapshot. A transaction may open, close or transfer positions; its volume therefore does not directly reveal the change in OI.

Two snapshots are comparable only if their contracts, venues, hours and coverage rules match.

## 1. Four conceptual cases

| Buyer | Seller | Conceptual effect on OI |
|---|---|---|
| Open | Open | increase |
| farm | farm | decrease |
| Open | farm | unchanged |
| farm | Open | unchanged |

The public flow generally does not identify these states with certainty.

## 2. Multi-leg

Several nearby prints may belong to a single combination. Reading each leg separately can reverse or exaggerate the economic meaning. The relationship between legs is sometimes published, sometimes only estimated and sometimes unknown.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Ten trades total `100` contracts. Snapshot OI morning: `1 000`. Snapshot evening: `1 030`.

- Volume: `100`;
- net change in OI: `+30`;
- raw openings: unknown;
- raw closing count: unknown;
- owners and entry prices: unknown.

If the venue B is missing in the evening while it was included in the morning, the aggregate variation is not comparable. OptionMesh limits the calculation to venues present at both snapshots or displays partial coverage.

## In OptionMesh

- OI Explorer displays snapshot, venue, contract and timestamp;
- Market Tide only compares compatible perimeters;
- the venues common to both snapshots are identified;
- volume and variation of OI have separate columns;
- F‑41 will later convert OI into a concept without claiming to know its owner.

## Common mistakes

### "Volume 100 involves OI +100"

Opening and closing transactions can offset one another.

### "OI high means net purchase"

Each open contract has two sides; meaning and owners are not revealed.

### "Two snapshots are always comparable"

A change from venue, universe or time can create a false movement.

## What this lesson does not establish

Public volume and OI do not reveal ownership, net economic meaning, entry prices or future intent.

## Check your understanding

### Question 1

Is the volume an flow or a stock?

### Question 2

Why can `100` of volume give `+30` of OI?

### Question 3

What safeguards require a comparison of snapshots?

<details><summary>See responses</summary>

1. A flow over a period.
2. Some transactions close or transfer existing contracts.
3. A comparable scope of contracts, venues and time.

</details>

## Key takeaway

- volume measures activity; OI measures a stock;
- net change does not reveal gross movements;
- scope and timestamp condition any comparison.

## Sources

- OCC, definition of open interest;
- specifications of venues crypto;
- Data contract OptionMesh OI Explorer.

## Add to my notes

Write four open/close cases and their conceptual effect on OI.

---

# Lesson 13.5 — How does VPIN summarize order-flow imbalance?

**Duration:** about 19 minutes
**Prerequisites:** Lesson 13.1 to Lesson 13.4 and basic statistics
**Formulas:** F‑47, F‑48 and F‑49

## Objectives

At the end of this lesson, you can:

- build volume clock buckets;
- calculate their imbalance;
- calculate VPIN on a window;
- calculate an empirical CDF rank;
- explain warmup, calibration and empirical debate.

## Short answer

VPIN average the absolute imbalance buy/sell of buckets containing a comparable volume. The CDF then places the present value in a calibration history.

The metric depends on trade classification, bucket size, the rolling window and the available history. "Toxic" indicates neither future direction nor a certain event.

## Academic formula F‑47 — Volume-bucket imbalance

$$
I_\tau=\frac{|V^B_\tau-V^S_\tau|}{V_\tau}
$$

**Reading:** absolute value of the difference buy/sell divided by the total volume of the bucket.

**Legend:** $V^B_\tau,V^S_\tau$ are the volumes classified buy and sell; $V_\tau=V^B_\tau+V^S_\tau>0$; $I_\tau\in[0.1]$.

## Academic formula F‑48 — VPIN

$$
VPIN=\frac{1}{n}\sum_{\tau=1}^{n}I_\tau
$$

**Reading:** average of the imbalances of $n$ last closed buckets.

## Academic Formula F‑49 — Empirical CDF Rank

$$
CDF(v)=\frac1m\sum_{j=1}^{m}
\mathbf1(VPIN_j\le v)
$$

**Reading:** proportion of calibration observations less than or equal to the current value $v$.

**Common assumptions:** stable classification, comparable buckets, complete window and sufficient history.

## Worked example

Five buckets, each with a total volume of `100`:

| Bucket | Buy | Sell | $I_\tau$ |
|---:|---:|---:|---:|
| 1 | 70 | 30 | 0,40 |
| 2 | 55 | 45 | 0,10 |
| 3 | 80 | 20 | 0,60 |
| 4 | 50 | 50 | 0,00 |
| 5 | 65 | 35 | 0,30 |

$$
VPIN=(0.40+0.10+0.60+0+0.30)/5=0.28
$$

History `[0,10 ; 0,15 ; 0,20 ; 0,25 ; 0,30]`: Four out of five values are $\le0.28$, therefore CDF `0,80`.

With another history `[0,25 ; 0,30 ; 0,35 ; 0,40 ; 0,45]`, the same VPIN has a CDF of `0,20`. The rank depends on the calibration.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Pipeline : Trades classified → fill by volume → closed buckets → $I_\tau$ → $n$ buckets → VPIN → $m$ VPIN → CDF.

Before `n` buckets, VPIN is in warmup. Before `m` sufficient observations, the CDF is not validated. The colour zones shall only appear after these two checks.

## In OptionMesh

VPIN is studied here as an academic concept using frozen educational data. OptionMesh does not provide a VPIN measurement module.

## Common mistakes

### "VPIN 0.8 means 80% probability of decline"

VPIN is neither directional nor a probability of decline.

### "DFC 90 means VPIN 0,90"

The CDF is a historical rank, not the gross level.

### "Incomplete Warmup is Zero"

The metric is unavailable up to the required number of buckets.

## What this lesson does not establish

VPIN does not predict a certain direction, crash or horizon. Its empirical interpretation is debated and depends on its parameters.

## Check your understanding

### Question 1

What does $I_\tau$ measure?

### Question 2

Why do the buckets use a volume clock?

### Question 3

What does the CDF depend on?

<details><summary>See responses</summary>

1. The absolute standardized buy/sell imbalance of the bucket.
2. To compare similar volume quantities rather than fixed durations.
3. History of calibration and the rule of inequality.

</details>

## Key takeaway

- VPIN average of absolute imbalances;
- CDF places this level in a history;
- parameters, warmup and empirical limits always accompany the value.

## Sources

- Easley, López de Prado and O'Hara;
- Andersen and Bondarenko, empirical debate;
- OptionMesh F‑47 F‑49.

## Add to my notes

Repeat the five buckets and calculate the CDF with the two historical ones.

---

# Chapter 13 review — Block 2
1. What is the difference between volume and OI?
2. Why do variations in OI and volume differ?
3. Which scope requires a snapshot comparison?
4. Write F‑47.
5. Write F‑48.
6. What does F‑49 measure?
7. What does Warmup mean?
8. Is VPIN a directional probability?

<details><summary>See corrected</summary>

1. Period Flow against Instant Stock.
2. Openings, closures and transfers are compensated.
3. Same venues, contracts, comparable rules and hours.
4. $|V^B-V^S|/V$.
5. Average of $I_\tau$ on $n$ buckets.
6. The empirical ranking of the present value in a calibration.
7. The required window or history is not yet complete.
8. No.

</details>

---

## Essential note — Volume, OI, multi-leg structures and VPIN

**Reading time:** 3 minutes
**scope:** Lesson 13.4 and Lesson 13.5

## Essentials

Volume sums contracts traded over a period. Open interest is a point-in-time stock of open contracts. A trade can open two positions, close two positions or transfer risk; `100` of volume therefore does not imply `+100` of OI. Public data do not always reveal opening or closing status, ownership or entry price.

Comparing two snapshots requires the same universe. If a venue is missing, OptionMesh limits the calculation to common venues or displays partial coverage. The legs of a combination must be read together when they are identifiable.

VPIN uses a volume clock. For each bucket, $I_\tau=|V^B_\tau-V^S_\tau|/V_\tau$. VPIN The empirical CDF has the proportion of old values below or equal to the current level. The same VPIN can therefore have a different rank according to history.

The metric depends on buy/sell classification, bucket size, window and calibration. Before enough buckets are filled, the state is `warmup`, not zero. "Toxicity" here refers to flow imbalance under a methodology; it does not provide a direction or crash probability. The literature debates its empirical power.

## Mini glossary

- **volume**: cumulative activity;
- **OI**: contracts open at an instant;
- **bucket volume**: slice containing a target volume;
- **VPIN**: absolute average;
- **CDF**: empirical ranking in a history.

Bucket, window and calibration parameters must be archived with each series so that a configuration change does not resemble a market change.

## Five review questions

1. Is OI an flow or a stock?
2. Why is a multi-leg ambiguous line by line?
3. In what range is $I_\tau$?
4. What does a CDF depend on?
5. What can we conclude from a high VPIN?

## Short answers

1. Stock.
2. The economic meaning depends on the complete combination.
3. Between zero and one.
4. History and its parameters.
5. Nothing certain.

## Sources

- OCC and venues crypto;
- VPIN and reviews;
- OptionMesh F‑47 F‑49.

---

# Guided summary — Chapter 13

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

A print call appears in the 'ask', volume `10`, on a contract whose OI is later changed from `200` to `205`. Correct reading: observed public transaction, position in calculated spread, heuristic badge, period volume `10`, subsequent net change from OI `+5` on comparable scope. The exact opening and intent remain unknown.

### Question 1

What difference between order and print?

### Question 2

What does F‑46 measure?

### Question 3

Why doesn't ASK prove a long opening?

### Question 4

What is distinguished in a factual sentence?

### Question 5

Why do volume and OI differ?

### Question 6

Why only compare compatible snapshots?

### Question 7

What does $I_\tau$ measure?

### Question 8

What does VPIN measure?

### Question 9

What does the CDF measure?

### Question 10

What conclusion is still prohibited?

<details><summary>See summary responses</summary>

1. Instruction against published transaction.
2. Standard position of fill in spread.
3. Closing status, hedging purpose, combination structure and prior position are unknown.
4. Observed, calculated/inferred and unknown.
5. One measure is cumulative activity; the other is a net stock.
6. To avoid assigning a change of scope to the contract.
7. The absolute imbalance of a bucket.
8. Average of these imbalances.
9. Historical rank according to a calibration.
10. An intention, a clear position or a certain future direction.

</details>

---

# Final validation grid — Chapter 13

The game is acquired if the learner knows:

- [ ] distinguish order, quoting, execution and print;
- [ ] calculate F‑46;
- [ ] separate side source and side inferred;
- [ ] qualify a badge as heuristic;
- [ ] distinguish volume and OI;
- [ ] check the scope of the snapshots;
- [ ] explain multi-leg ambiguity;
- [ ] calculate F‑47 at F‑49;
- [ ] identify warmup and calibration;
- [ ] refuse any intention or automatic forecast.

## Conclusion

The microstructure requires precise vocabulary. OptionMesh can calculate and organize public traces, but it must preserve unknowns. This discipline makes the flow more useful precisely because it prevents it from being told more than it contains.
