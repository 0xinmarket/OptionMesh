# Understand OptionMesh - Chapter 3: Data truth, freshness and quality

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand OptionMesh
- Chapter: 3
- Lessons: 4
- Formulas: 1

## Course essentials

### 3.1 - Observed, calculated, aggregated, interpolated or assumed?

- The status describes the chain of evidence.
- Several statuses may be combined.

### 3.2 - Source, snapshot, timestamp and freshness: what is the difference?

- Timestamp and freshness are different.
- The threshold depends on the type of data.

### 3.3 - Why are zero, dash and unavailable not equivalent?

- Zero is a value; the dash is an absence.
- A reason for unavailability improves diagnosis.

### 3.4 - How do RAW, AGGREGATED, cache and fallback change the reading?

- Any aggregation has keys and parentage.
- Cache and fallback are two different mechanisms.

## Formula deck

### 3.2

$$
\mathrm{age}=t_{read}-t_{data}
$$

## Common misconceptions

- **3.1 - call "data" any number displayed without specifying its status; believing that the aggregate means observed; present an interpolated value as a directly quoted maturity; hide an assumption because the formula is correct.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **3.2 - use the reading time as the source time; apply the same threshold to all datasets; hide the cache behind the live word; consider an hour absent as recent.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **3.3 - add - as zero; hide a venue missing in a total; display a continuous graph through a hole; replace an impossible calculation with the last value without a static/cache badge.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **3.4 - grouping non-comparable multipliers; remove the provenance; use a fallback as the main source without a badge; present a last value as live.:** Rewrite the idea with source, scope, unit and limitation before using it.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **3.1:** The status describes the chain of evidence.
- **3.2:** Timestamp and freshness are different.
- **3.3:** Zero is a value; the dash is an absence.
- **3.4:** Any aggregation has keys and parentage.

### Key distinctions

- **3.1:** Several statuses may be combined.
- **3.2:** The threshold depends on the type of data.
- **3.3:** A reason for unavailability improves diagnosis.
- **3.4:** Cache and fallback are two different mechanisms.

