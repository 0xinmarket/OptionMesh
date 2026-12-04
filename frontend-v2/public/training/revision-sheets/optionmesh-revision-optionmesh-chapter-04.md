# Understand OptionMesh - Chapter 4: Find, read and verify a contract

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand OptionMesh
- Chapter: 4
- Lessons: 5
- Formulas: 1

## Course essentials

### 4.1 - How do I use Options Screener without treating it as a ranking?

- Filtering is not recommended.
- Sorting does not change the boundaries of the fields.

### 4.2 - How do I read the Options Chain matrix?

- Expiry, strike and side identify the cell.
- ATM identifies a local reference point; it is not a recommendation.

### 4.3 - Bid, ask, mark, midpoint and last price: what does each mean?

- Several prices coexist because they serve different roles.
- The hour always accompanies the price.

### 4.4 - How do I read Contract Look-Up?

- The symbol is an index, not the whole specification.
- Multiplier and settlement are economic. quotes, OI and prints keep their timestamps and units.

### 4.5 - How do I check consistency across Screener, Chain and Look-Up?

- Definition, unit and time before comparison.
- A difference explained is not an anomaly.

## Formula deck

### 4.3

$$
M=(Bid+Ask)/2
$$

## Common misconceptions

- **4.1 - label a sort order as "opportunities"; compare gross volume and standard volume; forget that an absent field can exclude a line; take an arbitrary threshold for a market rule.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **4.2 - read a line as a single contract; confuse strike and spot; consider ATM as "best"; compare two IV without checking price type and source.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **4.3 - call mark "real price"; use last as a current quote; calculate a midpoint on an invalid quote; assume that theask is a guaranteed price for any size.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **4.4 - deduce the ticker multiplier; read a date without time or time zone; confuse OI with contracts and OI; associate the last print with the current owner of OI.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **4.5 - compare similar but not identical wordings; ignore rounding; report a bug without timestamp;:** Rewrite the idea with source, scope, unit and limitation before using it.
- **4.5 - Mentally "correct" a real anomaly.:** Rewrite the idea with source, scope, unit and limitation before using it.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **4.1:** Filtering is not recommended.
- **4.2:** Expiry, strike and side identify the cell.
- **4.3:** Several prices coexist because they serve different roles.
- **4.4:** The symbol is an index, not the whole specification.
- **4.5:** Definition, unit and time before comparison.

### Key distinctions

- **4.1:** Sorting does not change the boundaries of the fields.
- **4.2:** ATM identifies a local reference point; it is not a recommendation.
- **4.3:** The hour always accompanies the price.
- **4.4:** Multiplier and settlement are economic. quotes, OI and prints keep their timestamps and units.
- **4.5:** A difference explained is not an anomaly.

