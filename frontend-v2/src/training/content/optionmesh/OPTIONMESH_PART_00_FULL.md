# OptionMesh Academy — Chapter 1: Orientation and reading contract

**Course:** Understand OptionMesh
**Duration:** 30 minutes
**Level:** Beginner
**Prerequisites:** none
**Content version:** 1.0 — 1 September 2026

This chapter explains what OptionMesh does, what it does not do and how to approach any screen. It can be followed without knowing the options.

# Lesson 1.1 — What is OptionMesh for?

**Duration:** about 8 minutes
**Prerequisites:** none

## Objectives

At the end of this lesson, you can:

- define OptionMesh in two sentences;
- distinguish market information, calculation and interpretation;
- quote what the terminal cannot observe;
- explain why precision and prediction are two different notions.

## Short answer

OptionMesh is a local terminal for reading and analyzing public data related to crypto options. It gathers market observations, documents their source and produces calculations to better understand contracts, flow, open interest, volatility and sensitivities.

The terminal does not place orders. It does not know participants' full portfolios, directly observe dealer inventory or predict the market. A precise measurement remains a measurement; it does not become a certainty about the future.

## 1. Three layers not to be confused

| Floor | Example | Status |
|---|---|---|
| Information received | price and size of a public print | observed |
| Documented transformation | notional premium or DTE | calculated |
| Added interpretation | "the participant is bullish" | interpretation not observed |

OptionMesh works mainly with the first two layers. When the tool displays a heuristic or proxy, its status must remain visible.

## 2. The four families of screens

- **Options Flow**: public print, contract search, open interest and views derived from flow.
- **Tickers**: overview, options chain and aggregate sensitivities.
- **Periscope**: comparison of exposures calculated by venue, strike or expiry.
- **Tools**: spot chart, volatility, volatility index.

These groups organize the work. They do not create four identical sources. Each module retains its own scope and availability conditions.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**  
> Dataset: `orientation-v1`

Classify the following items.

| Element | Fixed value | Correct category |
|---|---:|---|
| price of a BTC print | USD 9,980/BTC | observed |
| print size | 0.10 BTC | observed |
| notional premium | 998 USD | calculated |
| local IV | 62 % | calculated under model |
| aggregate GEX | +1.8 M USD | calculated proxy |
| "support at 70,000" | added sentence | Unproven interpretation |
| intention of the participant | unknown | Not observed |
| future price of BTC | unknown | not observed |

The premium of USD 998 can be reproduced from the price and size in the chosen educational setting. The intention cannot be reconstructed in the same way.

## In OptionMesh

The active group appears in the sidebar. The active module, the ticker, the mode, the source scope and the freshness appear in the terminal or in the module. Before you read a number, locate these elements.

## Common mistakes

### "The terminal aggregates a lot of data, so it sees everything"

No. It collects accessible data within its scope. Private positions, external coverage and intent are generally unknown.

### "A precise calculation is a precise forecast"

No. The accuracy describes the calculation; the validity of a forecast would require another question, further evidence and empirical validation.

### "A green color indicates an action"

The colours describe a type, a sign or a state. They are not a prompt to buy or sell.

## What this lesson does not establish

It does not say what data is useful for a decision, does not rank modules by performance and does not teach any strategy. It only sets the contract of truth of the product.

## Check your understanding

1. Is a notional premium observed directly or calculated?
2. Does OptionMesh know the full portfolio of a participant?
3. Is an aggregate GEX an observed dealer inventory?
4. What are the navigation groups for?

<details><summary>See explained responses</summary>

1. It is calculated from observed fields and documented conventions.
2. No. Public data generally do not reveal the full portfolio.
3. No. It is a calculated proxy, depending in particular on a sign assumption.
4. They organize screens by function. They do not guarantee an identical data scope.

</details>

## Key takeaway

- OptionMesh is a local reading and analysis terminal.
- An observation, calculation and interpretation do not have the same status.
- The terminal does not observe complete intent, private positions, or the future.
- A metric is neither a signal nor a recommendation.

## Sources

- `PRODUCT.md` and module register OptionMesh;
- editorial charter of the Academy;
- contracts and internal methodologies audited.

## Add to my notes

Write in two sentences what OptionMesh does, then a third sentence starting with "OptionMesh does not allow...".

---

# Lesson 1.2 — How to choose between the two courses?

**Duration:** about 10 minutes
**Prerequisites:** Lesson 1.1

## Objectives

At the end of this lesson, you can:

- distinguish tool training and training in the field;
- choose a course without hidden prerequisites;
- use the bridges between the two courses;
- Take a lesson freely.

## Short answer

"Understanding OptionMesh" answers the question: **where to look and what does this screen show?** "Understanding options" answers the question: **what does the financial or mathematical notion mean? **

Both courses are separate, optional and linked. You can learn the tool first, the theory first, or open a specific lesson from a screen. No progress is required to use the terminal.

## 1. Two different questions

| Need | Recommended training |
|---|---|
| find an expiry in Options Chain | Understand OptionMesh |
| understand what an expiration is | Understanding options |
| know why VI30 is unavailable | Understand OptionMesh |
| understanding model-free variance | Understanding options |
| study mathematical construction and academic debate | both, in this order or reverse order |

One gateway gives access to the other course without losing the current lesson.

## 2. Three rhythms

- **Express discovery, 35 minutes**: essential landmarks before first exploration.
- **Complete course, 8h 39m**: 17 modules, their data, calculations and limitations.
- **Understand this screen**: a direct lesson of 8 to 15 minutes, opened from the active module.

These rhythms reuse the same content. One concept does not have three competing definitions.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Fictitious profile | Question | Starting point | Possible continuation |
|---|---|---|---|
| Lina, new user | "Where is the source? " | express discovery | Lesson 3.2 |
| Samir, beginner options | "Why call and put?" | Options Understand Options, Lesson 1.1 | Lesson 4.2 for the Chain |
| Noor, analyst | " How does the sign change GEX?" | Lesson 8.2 | Options Understand Options, Lesson 15.4 |

All three profiles can access the terminal immediately. Progress is to be resumed, not allowed.

## In OptionMesh

The Training module opens two options: **Understand OptionMesh** and **Understand options**. A lesson related to the current screen must keep a clear return to this screen. The theoretical links open in the Options training and allow to return to the same location.

## Common mistakes

### "You have to finish the theory before you open the tool"

No. The tool path defines the minimum vocabulary and proposes targeted gateways.

### "The express course replaces the full course"

No. It provides safety and navigational benchmarks. It does not cover the detailed methodology of the 17 modules.

### "A failed quiz must block the next lesson"

No. The correction explains the error and the user can continue or try again.

## What this lesson does not establish

The choice of a route does not measure the professional level of the user and does not constitute certification.

## Check your understanding

1. What training explains where to find the skew?
2. What training explains what the skew is?
3. Does the express route duplicate the texts?
4. Can a lesson be opened from a module without following the complete order?

<details><summary>See explained responses</summary>

1. "Understanding OptionMesh".
2. "Understanding Options."
3. No. It assembles identified sections of existing lessons.
4. Yes. It is the role of "Understanding this screen".

</details>

## Key takeaway

- One course teaches the product; the other teaches the field.
- Three entrance doors use a single editorial source.
- Gateways are targeted and reversible.
- Training, progression and quizzes remain optional.

## Sources

- Comparative research on Microsoft Learn, Trailhead, HubSpot Academy, Esri and MathWorks;
- editorial charter OptionMesh.

## Add to my notes

Note the first question you want to answer. Classify it as "tool", "options" or "both".

---

# Lesson 1.3 — What method should I use on any screen?

**Duration:** about 12 minutes
**Prerequisites:** Lessons 1.1–1.2

## Objectives

At the end of this lesson, you can:

- apply the six-point reading grid;
- refuse to interpret a private context value;
- draft an auditable descriptive sentence;
- identify the most important missing information.

## Short answer

Before interpreting a value, check: **scope, source, time, status, unit and limits**. This grid applies to a quote, print, IV, GEX, an index or an index.

If something is missing, the right answer is not to imagine. The absence must be named and the conclusion reduced.

## 1. The six-question grid

| Item | Question |
|---|---|
| scope | Which ticker, which venue, which mode, which window? |
| Source | Who published the initial observation? |
| Time | When were the data and their inputs updated? |
| Status | Is it observed, calculated, aggregated, interpolated or assumed? |
| Unit | USD, BTC, contract, percentage, day or rank? |
| Limits | What is missing and that value does not prove? |

The order is deliberate. A correct unit does not rescue a value for the wrong ticker; a fresh value does not rescue an undeclared assumption.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**  
> Dataset: `orientation-v1`

The screen displays only:

> GEX: `+1,8 M`

This sentence is unusable. Add context:

| Item | Fixed information |
|---|---|
| scope | BTC, AGGREGATED, two public venues, expiry 30 days |
| Source | OI and venues A and B |
| Time | snapshot 12:00 UTC, reading 12:02 UTC |
| Status | Proxy calculated under the sign call positive / put negative |
| Unit | USD from gamma notional according to OM-F06 convention |
| Limits | venue B partial coverage; unknown dealer inventory |

Auditable phrase:

> At 12:02 UTC, OptionMesh calculates an aggregate BTC GEX proxy of +1.8 M USD for the selected expiry, using a 12:00 UTC snapshot from two venues, one of which has partial coverage. The result depends on the displayed sign convention and does not represent observed dealer inventory.

The sentence is longer because it carries both the evidence and its limitations. It does not, however, make a claim about future market behaviour.

## In OptionMesh

The scope and freshness are in the context bar or in the module. The source may appear at the level of snapshot, line or detail. Status and unit must be indicated near the field or in the accessible methodology.

## Common mistakes

### Start with the color

A color can represent a sign, an option type or a state. Start with wording and unit.

### Compare two values without aligning scope

BTC RAW on a venue and BTC AGGREGATED on two venues are not two measures of the same set.

### Transforming an absence into zero

An unavailable value does not describe an economic absence. It describes a data or calculation limit.

## What this lesson does not establish

The grid improves the quality of a description. It does not guarantee that the underlying methodology is suitable for every question, and it does not transform correlation into causality.

## Check your understanding

1. What are the six points of the grid?
2. Can a fresh value be based on an assumption?
3. Why is `+1,8 M` insufficient?
4. What should be written when the source is unknown?

<details><summary>See explained responses</summary>

1. scope, source, time, status, unit and limits.
2. Yes. The freshness concerns time, not the status of proof.
3. The ticker, mode, source, time, status, unit and limits are missing.
4. Note "unknown source" and do not assign the value to a venue imagined.

</details>

## Key takeaway

- Always read scope, source, time, status, unit and boundaries.
- Missing information reduces the permitted conclusion.
- The full context allows an auditable sentence.
- The correct method described before interpreting.

## Sources

- rules of truth and origin OptionMesh;
- editorial charter, quality and neutrality sections.

## Add to my notes

Copy a value from the frozen game and write your own sentence in six points.

---

# Chapter 1 review — Block 1
1. Is OptionMesh an execution terminal?
   A. Yes — B. No
2. Is the price of a public print observed or calculated?
3. Is the notional premium necessarily published directly?
4. What curriculum explains the mathematical definition of IV?
5. What curriculum explains where to find IV in the terminal?
6. List the six points on the reading grid.
7. Does precise data prove a future direction?
8. Does a failed quiz block the terminal?

<details><summary>See quiz correction</summary>

1. B. The terminal is read only to the markets.
2. Observed, subject to its source and timing.
3. No. It is usually calculated on the basis of price, size, multiplier and, if necessary, conversion.
4. "Understanding Options."
5. "Understanding OptionMesh".
6. scope, source, time, status, unit and limits.
7. No. Calculation accuracy and predictive capacity are different.
8. No. The progression is optional and not blocking.

</details>

## Essential note — The promise and method OptionMesh

## Objective of the chapter

Know how to define the terminal and apply a stable method before reading a value.

## Essential note

OptionMesh is a local terminal for reading and analyzing public data on crypto options and their market context. It collects observations, normalizes them when requested by the chosen mode and calculates documented measurements. It does not execute orders and provides no strategy, signal or recommendation.

Three statuses must remain separate. An **observation** comes from an identifiable source: quote, print, volume or open interest. A **calculation** transforms inputs according to a formula and conventions: DTE, midpoint, notional premium, local IV or exposure. An **interpretation** adds a narrative that is not necessarily observable: participant intent, position opening, dealer inventory or future movement. Proxies and heuristics belong to the calculated or assumed level; their names must never make them look like real positions.

The terminal consists of four groups: Options Flow, Tickers, Periscope and Tools. This organization facilitates navigation but does not impose an identical source or window on all modules. The context must therefore be reread after each screen change.

The universal method has six questions: what is the **scope**; what is the **source**; what is the **timestamp**; what is the **status** of the value; what is its **unit**; what are its **limits**? A conclusion is limited by the weakest element of this chain. An unknown source must not be invented. Missing data does not become zero. A fresh value may still depend on an assumption.

Both courses answer different questions. "Understanding OptionMesh" explains the product, its screens and transformations. "Understanding Options" teaches the field, contracts and models. They are separate, connected and always optional. The express route, the complete route and contextual help use the same editorial source.

## Errors to avoid

- believe that public aggregation gives access to private portfolios;
- take a color or badge for a suggested action;
- compare values without aligning ticker, mode, venue, window and time;
- confuse numerical accuracy with predictive evidence;
- mentally complete an absent source or unit.

## What the measures do not prove

They do not automatically reveal intent, whether a position was opened or closed, other legs, external hedges, a dealer's actual inventory or the future price.

## Related screens

Shell global, context bar, hub Training and all 17 modules.

## Review questions

1. Set OptionMesh in two sentences.
2. Give an observed example, a calculated example and an unproven interpretation.
3. Recite the grid in six points.
4. Why should RAW and AGGREGATED remain visible?
5. What is the difference between the two courses?

## Main sources

`PRODUCT.md`, navigation register, editorial charter and methodologies OptionMesh versioned.

# Guided summary — Chapter 1

From the fixed value "local IV 62%", write:

1. what it takes to use it;
2. its status;
3. an authorized conclusion;
4. two prohibited conclusions;
5. the training to be opened to understand its calculation.

**Expected correction:** at least the contract, the inverted price, the model, the inputs, the timestamp and the display convention are required. Local IV is calculated under a model. It may be said to reproduce the stated source price within that model. It does not establish a certain direction or future realized volatility. The detailed theory appears in "Understand Options".
