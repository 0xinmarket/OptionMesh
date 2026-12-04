# OptionMesh Academy — Chapter 5: Understanding observed options flow

**Duration:** 88 minutes
**Level:** starting to intermediate
**Prerequisites:** Chapter 3 and Chapter 4
**Main game:** `flow-btc-session-v1` — 18 fixed prints, associated quotes, four buckets

# Lesson 5.1 — What does one Live Options Flow row prove?

**Duration:** 12 minutes

## Objectives

- separate fields observed, calculated and heuristic;
- describe a public print;
- calculate an OM-F03 premium;
- refuse the inference of intent.

## Short answer

A row shows that a public source published a print with a contract, timestamp, price and size. Quotes, spot, DTE and premium add context. ASK/BID and BULLISH/BEARISH are classifications or heuristics; they do not prove whether a position was opened or closed, the holder's portfolio, or intent.

## Formula sheet OM-F03 — Educational notional premium

$$Premium=price\times size\times multiplier\times conversion$$

The unit depends on the contract. Conversion must be declared. The result is not automatically the actual debit of an account.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Field | Value |
|---|---:|
| Time | 12:00:03 UTC |
| Contract | BTC-25SEP26-70000-C |
| Venue | A |
| Bid/ask | 9,900 / 10,000 USD/BTC |
| Prices | USD 9,980/BTC |
| Economic size | 0.10 BTC |
| Premium | 998 USD |

Valid description: "At 12:00:03 UTC, venue A published a 0.10 BTC print at 9,980 USD/BTC for the indicated call." The phrase "a trader opens a bullish call position" adds an unobserved opening status and intent.

## In OptionMesh

Live Flow displays time, ticker, side, strike, type, contract, DTE, spot, bid/ask, fill, size, premium, volume, OI, quote gauge, leg, bias and source. The columns do not all have the same evidential status.

## Common mistakes

- call a print "order";
- Confound size and number of contracts;
- read the bias badge as a signal;
- forget that quotes and print may have separate timestamps.

## What this screen does not establish

The row does not reveal whether a position was opened or closed, the ultimate counterparty, other legs, hedging, or future direction.

## Check your understanding

1. Calculate the premium. 2. What fields prove the print? 3. Does ASK prove an opinion?

<details><summary>Reply</summary>

1. USD 998. 2. Source, time, contract, price, size. 3. No.

</details>

## Key takeaway

- A print is an observation, not a complete position.
- The premium is calculated and standardized.
- Heuristics remain heuristic.

## Sources

Live Flow, print scheme and classification methodology.

## Add to my notes

Write a factual description of the line in two sentences.

---

# Lesson 5.2 — How do I read ASK, BID, spread and the bid/ask quote?

**Duration:** 14 minutes
**Prerequisites:** Lesson 5.1

## Objectives

- place a print in a quote;
- understand the classification tolerance;
- read the chain bid/ask gauge;
- separate apparent aggression and intent.

## Short answer

ASK or BID describes where the execution price falls relative to the sides of a quote snapshot. This classification depends on the timestamp, quote quality and tolerance. It helps describe the apparent execution; it does not reveal its complete economic meaning.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Fixed quote `100 / 104`:

| Print | Descriptive class | Reservation |
|---:|---|---|
| 100 | BID | near bid |
| 104 | ASK | close ask |
| 102 | MID/UNKNOWN | center of spread |
| 105 | ABOVE ASK | potentially offset |
| 99 | BELOW BID | potentially offset |

The `CHAIN BID / ASK` gauge represents the balance of the quotes retained in the defined chain or scope. At 50 per cent, the text shall remain legible without a parasitic white background and the meaning shall not rest on the colours alone.

## In OptionMesh

The print side, the gauge and the quote timestamp are read together. An absent quote produces an unknown state, never a forced classification.

## Common mistakes

- classify a print using a stale or unsynchronized reference quote;
- describe every print as opening activity;
- interpret a 50% gauge as economic neutrality;
- Confound chain gauge and side of an individual print.

## What this screen does not establish

The position in the spread does not prove the final ownership, the exact initiator role, or the participant's objective.

## Check your understanding

1. Class 102. Why is 105 asking for a reserve? 3. What is the gauge?

<details><summary>Reply</summary>

1. MID/UNKNOWN. 2. It lies outside the frozen quote. 3. The gauge shows the balance within its stated scope, not a global market intent.

</details>

## Key takeaway

- The apparent side and intent are distinct.
- A classification requires a comparable quote.
- The gauge describes its documented scope.

## Sources

Bid/ask methodology and Live Flow visual audit.

## Add to my notes

Explain in one sentence why ASK is not synonymous with upholstery.

---

# Lesson 5.3 — RAW and aggregation: how are source observations preserved?

**Duration:** 12 minutes

## Objectives

- define a cluster key;
- trace a band back to its constituent prints;
- Identify false deduplication;
- keep venues and timestamps.

## Short answer

RAW keeps each print source. A grouped view only gathers comparable observations according to declared keys and window. The group does not become a single transaction and must be able to find its members.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Six prints: A1/A2 venue A and B1/B2 venue B on the same contract; C on another strike; D on the same contract but six minutes later. 30 seconds window: A1+A2+B1 form G1; B2 carries a non-standard multiplier and remains alone; C remains alone; D form G4.

| Group | Members | What remains visible |
|---|---|---|
| G1 | A1, A2, B1 | three hours, two venues, prices, sizes |
| G2 | B2 | reason for non-normalization |
| G3 | C | Separate strike |
| G4 | D | separate window |

## In OptionMesh

AGGREGATED simplifies playback. The source detail must remain accessible. A group ID does not replace print IDs.

## Common mistakes

- merge by ticker only;
- delete suspected duplicates without a venue-provided key;
- presenting the sum as a position;
- lose the temporal order.

## What this screen does not establish

A repeated pattern does not prove that only one actor is at the origin.

## Check your understanding

1. Why is C left alone? 2. Why does D form another group? 3. What should G1 keep?

<details><summary>Reply</summary>

1. Strike different. 2. Out of window. 3. Full filiation.

</details>

## Key takeaway

- A group is a view, not a new transaction.
- Keys and window must be declared.
- The provenance remains accessible.

## Sources

AGGREGATED mode and print identifier scheme.

## Add to my notes

List the minimum keys for a careful grouping.

---

# Lesson 5.4 — How is Interval Flow built?

**Duration:** 12 minutes
**Prerequisites:** Lesson 5.1 to Lesson 5.3

## Objectives

- rebuild a bucket;
- read the signed volume and premium;
- distinguish between interval and total;
- control a volume/OI.

## Short answer

Interval Flow brings together the selected prints by interval, venue, ticker and contract. It summarizes volume, signed premium, ask share/bid and reports to OI. A bucket describes its window; it does not transform the prints into open positions.

## Formula sheet OM-F04 — Volume/OI

$$
R=\frac{Volume_{window}}{OI_{snapshot}}
$$

The numerator and denominator must use compatible economic units. Missing or zero OI makes the ratio unavailable. Even when valid, the ratio measures activity relative to a stock; it does not count position openings.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Bucket 12:00–12:05, same contract:

| Print | Side | Size | Premium |
|---|---|---:|---:|
| P1 | ASK | 0,10 | 998 USD |
| P2 | BID | 0,05 | USD 490 |
| P3 | ASK | 0,15 | USD 1,515 |

Volume = 0.30 BTC. Ask = 0.25 / 0.30 = 83.3%. Bid = 16.7%. Premium signed under the stated convention = `998 − 490 + 1 515 = 2 023 USD`. With OI of 6 BTC, volume/OI = 5%.

## In OptionMesh

The INTERVAL and TOTAL columns must remain separate. An absent OI produces a ratio `—`. The details of the contract allow to return to the print.

## Common mistakes

- adding unknown sides like Ask;
- divide by OI absent or nil;
- compare an incomplete bucket to a closed bucket;
- call signed premium "P&L".

## What this screen does not establish

The bucket does not reveal how many positions have been opened or closed.

## Check your understanding

1. What volume? 2. What ask%? 3. What ratio of volume/OI?

<details><summary>Reply</summary>

1. 0.30 BTC. 2. 83.3% 3. 5%.

</details>

## Key takeaway

- A bucket is a temporal aggregation.
- The signs follow a declared convention.
- A ratio requires a valid denominator.

## Sources

Interval Flow and five-minute bucket method.

## Add to my notes

Recalculate the signed premium by reversing P2 to ASK.

---

# Lesson 5.5 — What does 0DTE Flow really mean?

**Duration:** 14 minutes

## Objectives

- identify expiry actually displayed;
- understand fallback weekend;
- read moneyness, ASC, NPP and volume;
- refuse a false 0DTE scope.

## Short answer

0DTE refers to options that expire on the current day depending on the time and time of the contract. If no 0DTE observations are available, the module can show a weekly scope near, but this fallback must be labelled. The title is never enough: active expiry and the DTE displayed are authoritative.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

At 12:00 UTC:

| Situation | Expiry available | Correct display |
|---|---:|---|
| A | 16:00 UTC same day | 0DTE · 0.17D |
| B | no same day; next to +2.4D | WEEKLY FALLBACK · 2,40D |
| C | present date, unknown time | UNAVAILABLE SCOPE until valid convention |

ACP combines the signed premium call; NPP does the same for puts. The spot is used to locate moneyness. The series are descriptive and depend on the selected prints.

## In OptionMesh

The banner displays ACTIVE EXPIRY, number of prints, ticker and snapshot time. Expiry filters and moneyness change the scope. An absence produces `NO RETAINED OBSERVATIONS`, not a invented flat curve.

## Common mistakes

- call weekly "0DTE";
- set DTE by date alone;
- read ASC/NPP as net positions;
- interpret an absence as zero global activity.

## What this screen does not establish

ASC/NPP does not reveal the overall position of participants or any future direction.

## Check your understanding

1. What wording for B? 2. Why is C unavailable? 3. What does ASC accumulate?

<details><summary>Reply</summary>

1. WEEKLY FALLBACK 2,40D. 2. Expiry time is missing. 3. Premium call signed selected prints.

</details>

## Key takeaway

- Active expiry prevails over the title.
- A fallback changes the scope and must be named.
- ASC/NPP are print transformations.

## Sources

0DTE Flow, UTC conventions and fallback rules.

## Add to my notes

Explain why a single date is not enough to set 0DTE.

---

# Lesson 5.6 — What does Flow Alerts show?

**Duration:** 12 minutes

## Objectives

- read a warning rule;
- distinguish threshold and recommendation;
- understand repetition and window;
- Identify false descriptive positives.

## Short answer

Flow Alerts applies declared rules to observations: size, premium, repetition, apparent side or freshness. An alert means "conditions are met", not "the market will make X" or "we must act".

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Rule: at least three comparable prints in 60 seconds and total premium ≥ 2000 USD.

| Sequence | Prints | Premium | Result |
|---|---:|---:|---|
| A | 3 in 48 s | 2 120 | alert |
| B | 2 in 40 s | 3 400 | not enough prints |
| C | 4 in 75 s | 2 600 | exceeded window |
| D | 3 in 55 s | 1 850 | insufficient premium |

Sequence A mechanically triggers the rule. The actors, intent, opening or closing status, and any other legs remain unknown.

## In OptionMesh

Each alert must display rule, threshold, window, source and time. Open alert gives access to constitutive observations.

## Common mistakes

- hide the threshold;
- name a bullish signal alert;
- modify the rule after observation without saying it;
- ignore missing data that prevent evaluation.

## What this screen does not establish

An alert does not prove causal, historical performance, or appropriate action.

## Check your understanding

1. Which sequence triggers? 2. Why does B fail? 3. What does the alert mean?

<details><summary>Reply</summary>

1. A. 2. Only two prints. 3. The declared conditions are met.

</details>

## Key takeaway

- An alert is a rule test.
- The thresholds and windows remain visible.
- Triggering and predictive value are different.

## Sources

Flow Alerts and Neutrality Principles.

## Add to my notes

Rewrite rule A without directional adjective.

---

# Lesson 5.7 — How do Live Flow, Interval Flow, 0DTE Flow and Flow Alerts relate?

**Duration:** 12 minutes
**Prerequisites:** Lesson 5.1 to Lesson 5.6

## Objectives

- build a tree of filiation;
- compare windows and filters;
- explain a difference in counting;
- produce a transformational narrative.

## Short answer

Live Flow keeps the prints. Interval Flow groups them by window. 0DTE Flow selects an expiration and a moneyness then builds series. Flow Alerts tests rules. These screens can share observations without displaying the same number or answering the same question.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Print P1 at 12:00:03, expiry of the day, call ATM, ask, premium 998 USD:

- Live: a source line;
- Interval: member of the bucket 12:00–12:05;
- 0DTE: contributes to ASC and volume if the ATM filter is active;
- Alerts: does not trigger anything alone, but can join a sequence.

P2 on expiration +30D appears in Live and Interval, not in 0DTE. P3 without quote appears in Live with unknown side, enters the Interval volume if the rule allows, but not in an alert requiring ASK/BID.

## In OptionMesh

The navigation actions between views must keep the ticker. The user then checks window, expiry, moneyness and rules.

## Common mistakes

- wait for the same total everywhere;
- assign a difference to a bug before reading the filters;
- call derived views "new data";
- build causality from simultaneousity.

## What this screen does not establish

filiation proves a software transformation, not a market causality.

## Check your understanding

1. Why is P2 missing in 0DTE? 2. Where does P1 become a bucket? 3. What does Alerts test?

<details><summary>Reply</summary>

1. Expiry +30D. 2. Interval Flow. 3. A stated rule.

</details>

## Key takeaway

- The four views sometimes share the same sources.
- The windows and filters explain the counts.
- Technical classification and market interpretation are distinct.

## Sources

Modules of flow and processing contracts.

## Add to my notes

Draw the P1 tree to the four modules.

---

# Chapter 5 review — Block 1
1. Is a print a complete order?
2. What does OM-F03 calculate?
3. Does ASK prove an opening?
4. How to rank a midpoint print?
5. Does a 50% gauge prove economic neutrality?
6. Does an aggregate group become a transaction?
7. What information should remain accessible under a group?
8. Does an absent quote allow for forced classification?

<details><summary>Corrected</summary>

1. No. 2. The notional premium. 3. No. 4. MID/UNKNOWN. 5. No. 6. No. 7. The source prints. 8. No.

</details>

## Essential note — The public print

## Essential note

A Live Flow row shows that a source published a print with a timestamp, contract, price and size. Quotes, spot, DTE, premium and OI add context but can come from other snapshots or calculations. The notional premium follows price × size × multiplier × conversion; it does not necessarily represent an account debit.

ASK and BID locate the print relative to a comparable quote. MID/UNKNOWN describes the centre of the spread or an ambiguous classification. A price shown without its spread requires caution about timestamp and quote comparability. The chain gauge describes the balance within its stated scope, not a collective opinion.

RAW keeps the prints. AGGREGATED groups them under explicit keys and windows. Each group keeps its members, venues and hours. Repetition does not mean a single actor.

## Common mistakes

- Confound print, order and position;
- read ASK as an upward opening;
- forget the quote and its time;
- lose filiation under an aggregate;
- Treat a badge as a signal.

## Review questions

1. What fields prove a print?
2. Which entries use OM-F03?
3. What does ASK mean?
4. Why does a group remain a view?
5. What information remains unknown?

# Chapter 5 review — Block 2
1. What does Interval Flow summarize?
2. What ask% for 0.25 out of 0.30?
3. Does a volume/OI accept OI absent?
4. What expiry is true in 0DTE?
5. How to name a fallback +2.4D?
6. What does an alert mean?
7. Why do the totals of the four modules differ?
8. Does filiation prove causality?

<details><summary>Corrected</summary>

1. Bucket prints. 2. 83.3 per cent. 3. No. 4. Active expiry displayed. 5. WEEKLY FALLBACK 2,40D. 6. A rule is satisfied. 7. Filters and windows differ. 8. No.

</details>

## Essential note — Views derived from flow

## Essential note

Interval Flow closes buckets from selected prints. It calculates volume, signed premium, share ask/bid and ratios. An incomplete bucket is not silently compared to a closed bucket. A volume/OI requires a valid OI and does not reveal openings.

0DTE Flow selects a real expiry based on date, time and time. If no observations even day exist, a fallback weekly can be shown with its explicit DTE. ASC and NPP combine signed premiums; they are not net positions.

Flow Alerts tests a rule. Threshold, window, number of prints, source and time must remain visible. The trigger does not measure any performance and does not recommend anything.

Live, Interval, 0DTE and Alerts can drift from the same prints while displaying different numbers. The correct explanation follows filiation, windows and filters.

## Common mistakes

- Confound bucket and position;
- show weekly as 0DTE;
- take ASC/NPP for an inventory;
- treat an alert as a signal;
- expect identical totals.

## Review questions

1. How does a bucket close?
2. Why does missing OI ban the ratio?
3. What defines 0DTE?
4. What does an alert prove?
5. How to explain a difference between views?

# Guided summary — Chapter 5

Follow P1 from its Live line to the bucket, the 0DTE series and a possible alert. The correction must cite the filters and conclude: the same observation can feed several calculations, without providing more information on intent.
