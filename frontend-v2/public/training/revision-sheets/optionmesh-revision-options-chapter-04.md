# Understand Options - Chapter 4: Quotes, liquidity and lifecycle

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 4
- Lessons: 5
- Formulas: 11

## Course essentials

### 4.1 - Bid, Ask and spread: what prices are actually available?

- Bid and Ask are timed quotes, not a single price.
- Absolute and relative spread respond to two different comparisons.

### 4.2 - Midpoint, mark and last price: what does each describe?

- Mid, mark and last have different origins.
- The midpoint requires two valid quotes.

### 4.3 - When does a quote become unusable?

- Quality depends on the calculation envisaged.
- Crossed, unilateral, zero bid and stale are distinct states.

### 4.4 - What happens at exercise and expiry?

- Terminal events have distinct roles. $S_T$ comes from the settlement convention.
- F-01/F-02 apply after determination of $S_T$.

### 4.5 - What is the final settlement price?

- $S_T$ is a contractual definition.
- Spot, index, mark, forward and settlement have different roles.

## Formula deck

### 4.1

$$
\mathrm{Spread}=Ask-Bid
$$

### 4.1

$$
\mathrm{Spread}_{rel}=\frac{Ask-Bid}{Mid}
\qquad
Mid=\frac{Bid+Ask}{2}
$$

### 4.1

$$
Spread=10.50-9.50=1.00\ \text{USD}
$$

### 4.1

$$
Mid=10.00\ \text{USD}
\qquad
Spread_{rel}=1/10=10\%
$$

### 4.1

$$
\mathrm{Position}_{fill}=\frac{P_{fill}-Bid}{Ask-Bid}
$$

### 4.2

$$
Mid=\frac{Bid+Ask}{2}
$$

### 4.2

$$
Mid=(240+260)/2=250\ \text{USD}
$$

### 4.4

$$
C_T=\max(66\,000-70\,000.0)=0
$$

### 4.4

$$
P_T=\max(70\,000-66\,000.0)=4\,000\ \text{USD/BTC}
$$

### 4.5

$$
\mathrm{Spread}=Spot_{observed}-SettlementIndex
$$

### 4.5

$$
S_T=(69\,800+70\,000+70\,200+70\,400)/4=70\,100\ \text{USD}
$$

## Common misconceptions

- **4.1 - "The midpoint is executable":** Not necessarily. This is a calculated average.
- **4.1 - "Lift spread means unlimited quantity":** Wrong. Sizes and depth matter.
- **4.1 - "Fill au ask proves a new long position":** Wrong. Opening/closing and wallet remain unknown.
- **4.2 - "Last is the current price":** False if no recent trade has occurred.
- **4.2 - "Mark and midpoint are always the same":** Wrong. The mark follows a method of venue.
- **4.2 - "Midpoint means execution in the middle":** Wrong. That's an average.
- **4.3 - "Excluded quote means non-existent":** Wrong. It can remain a factual observation with a status.
- **4.3 - "Stale has a universal threshold":** Wrong. The threshold depends on the use and the module.
- **4.3 - "Zero bid and bid absent are identical":** Wrong. One is a published value, the other is an absence.
- **4.4 - "The last quote is the payoff":** Wrong. Payoff awaits settlement price.
- **4.4 - "ATM gives a positive payoff":** At $S_T=K$, F-01 and F-02 are zero.
- **4.4 - "An expired contract may remain active with DTE 0":** The expired state must be explicit; zero does not replace the life cycle.
- **4.5 - "The price displayed at the top of the terminal is the settlement":** False without contractual proof.
- **4.5 - "The mark of the option is $S_T$":** Wrong. These are two different objects.
- **4.5 - "Two venues expiring at the same time have the same index":** Wrong. Baskets and methods may differ.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **4.1:** Bid and Ask are timed quotes, not a single price.
- **4.2:** Mid, mark and last have different origins.
- **4.3:** Quality depends on the calculation envisaged.
- **4.4:** Terminal events have distinct roles. $S_T$ comes from the settlement convention.
- **4.5:** $S_T$ is a contractual definition.

### Key distinctions

- **4.1:** Absolute and relative spread respond to two different comparisons.
- **4.2:** The midpoint requires two valid quotes.
- **4.3:** Crossed, unilateral, zero bid and stale are distinct states.
- **4.4:** F-01/F-02 apply after determination of $S_T$.
- **4.5:** Spot, index, mark, forward and settlement have different roles.

