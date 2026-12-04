# Understand Options - Chapter 14: Specific features of crypto options

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 14
- Lessons: 5
- Formulas: 7

## Course essentials

### 14.1 - What changes in a market that trades 24/7?

- crypto time is calendar and continuous;
- DTE is fractional;

### 14.2 - Linear or inverse contract: what currency is each term expressed in?

- price and settlement currencies may differ ; the specification of venue premium; conversion and multiplier before comparison.

### 14.3 - Which spot, index or venue forward does the contract use?

- a price is also defined by its role; index, mark, forward and settlement are not interchangeable; each formula documents its reference.

### 14.4 - How does the multiplier convert a contract count?

- native contract and economic size differ; the multiplier is mandatory;
- RAW conserves, AGGREGATED normalise.

### 14.5 - When are two venues really comparable?

- comparability precedes addition; standardization and provenance coexist; exclusions and coverage are part of the result.

## Formula deck

### 14.1

$$
DTE=\frac{t_{expiry}-t_{now}}{86\,400\ seconds}
$$

### 14.1

$$
T=\frac{DTE}{365}
$$

### 14.1

$$
\sigma_{ann}=s\sqrt{365}
$$

### 14.2

$$
Payoff_{quote}=m\max(S_T-K,0)
$$

### 14.2

$$
Payoff_{base}=\frac{Payoff_{quote}}{S_T}
$$

### 14.4

$$
BaseQuantity=ContractCount\times multiplier
$$

### 14.4

$$
TotalPremium=PremiumPrice\times ContractCount\times multiplier
$$

## Common misconceptions

- **14.1 - "Saturday and Sunday don't count":** They're counting on a continuous crypto market.
- **14.1 - "The date is enough":** The hour strongly affects short measurements.
- **14.1 - "DTE rounded fits formulas":** The engine uses the exact fractional time.
- **14.2 - "Premium 0.05 means USD 0.05":** It can be listed as underlying.
- **14.2 - "Inverse means only divide by the current spot":** The exact formula depends on the contract and the time of settlement.
- **14.2 - "Same digital payoff means same value":** Currency and multiplier may differ.
- **14.3 - "Index and spot must be identical":** A different composition and timing create a normal deviation.
- **14.3 - "Mark is an executed price":** It is often used to value and not necessarily tradable.
- **14.3 - "Forward is a forecast":** It is a futures price under conventions, not a simple physical expectation.
- **14.4 - "All contracts are worth one unit":** The contractual size varies.
- **14.4 - "Native numbers can be added":** Not until normalization.
- **14.4 - "Missing Multiplier is worth one":** This fallback would invent an economic size.
- **14.5 - "Same kicker is enough":** Expiry, contract and units may differ.
- **14.5 - "Standardized means identical":** Standardization allows a selected comparison, without removing source differences.
- **14.5 - "An excluded line can be ignored":** Its exclusion affects coverage and must be visible.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **14.1:** crypto time is calendar and continuous;
- **14.2:** price and settlement currencies may differ ; the specification of venue premium; conversion and multiplier before comparison.
- **14.3:** a price is also defined by its role; index, mark, forward and settlement are not interchangeable; each formula documents its reference.
- **14.4:** native contract and economic size differ; the multiplier is mandatory;
- **14.5:** comparability precedes addition; standardization and provenance coexist; exclusions and coverage are part of the result.

### Key distinctions

- **14.1:** DTE is fractional;
- **14.2:** Linear or inverse contract: what currency is each term expressed in?
- **14.3:** Which spot, index or venue forward does the contract use?
- **14.4:** RAW conserves, AGGREGATED normalise.
- **14.5:** When are two venues really comparable?

