# Understand Options - Chapter 13: Microstructure, volume, open interest and flow

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 13
- Lessons: 5
- Formulas: 6

## Course essentials

### 13.1 - Order, quote or trade: what does each record?

- the public flow is a partial view; observation and inference remain separate;
- Lack of information should not become a story.

### 13.2 - Where was the trade executed within the spread?

- F-46 is a bid-ask standard; quote and fill must be synchronized; position in spread and intention are two different objects.

### 13.3 - How do I read a side or side classification?

- apparent side, badge and intention are not synonymous; any inference displays its rule; a factual sentence keeps unknowns.

### 13.4 - Volume and open interest: why don't they tell the same thing?

- volume measures activity; OI measures a stock; net change does not reveal gross movements; scope and timestamp condition any comparison.

### 13.5 - How does VPIN summarize order-flow imbalance?

- VPIN average of absolute imbalances;
- CDF places this level in a history; parameters, warmup and empirical limits always accompany the value.

## Formula deck

### 13.2

$$
Position=100\times
\frac{Price_{fill}-Bid}{Ask-Bid}
$$

### 13.2

$$
Position=100\times\frac{11.5-10}{12-10}=75\%
$$

### 13.5

$$
I_\tau=\frac{|V^B_\tau-V^S_\tau|}{V_\tau}
$$

### 13.5

$$
VPIN=\frac{1}{n}\sum_{\tau=1}^{n}I_\tau
$$

### 13.5

$$
CDF(v)=\frac1m\sum_{j=1}^{m}
\mathbf1(VPIN_j\le v)
$$

### 13.5

$$
VPIN=(0.40+0.10+0.60+0+0.30)/5=0.28
$$

## Common misconceptions

- **13.1 - "A print tells the whole story":** It is only a published record of execution.
- **13.1 - "Cancellation equals transaction":** A cancellation removes an instruction without necessarily executing anything.
- **13.1 - "Even timestamp means even actor":** Time proximity does not prove identity.
- **13.2 - "100% means certain purchase":** This means only fill at the reference level.
- **13.2 - "A zero spread gives 50%":** Division is impossible; the result must be unavailable.
- **13.2 - "A value without spread is necessarily false":** It may result from an asynchronous quote, a rapid market move or invalid data that require diagnosis.
- **13.3 - "ASK means open long position":** The print does not reveal the previous state of the portfolio.
- **13.3 - "Put sold always means bullish":** This reading ignores closure, combination, coverage and assignment.
- **13.3 - "A badge summarizes the intention":** It summarizes only one rule from limited fields.
- **13.4 - "Volume 100 involves OI +100":** Opening and closing transactions can offset one another.
- **13.4 - "OI high means net purchase":** Each open contract has two sides; meaning and owners are not revealed.
- **13.4 - "Two snapshots are always comparable":** A change from venue, universe or time can create a false movement.
- **13.5 - "VPIN 0.8 means 80% probability of decline":** VPIN is neither directional nor a probability of decline.
- **13.5 - "DFC 90 means VPIN 0,90":** The CDF is a historical rank, not the gross level.
- **13.5 - "Incomplete Warmup is Zero":** The metric is unavailable up to the required number of buckets.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **13.1:** the public flow is a partial view; observation and inference remain separate;
- **13.2:** F-46 is a bid-ask standard; quote and fill must be synchronized; position in spread and intention are two different objects.
- **13.3:** apparent side, badge and intention are not synonymous; any inference displays its rule; a factual sentence keeps unknowns.
- **13.4:** volume measures activity; OI measures a stock; net change does not reveal gross movements; scope and timestamp condition any comparison.
- **13.5:** VPIN average of absolute imbalances;

### Key distinctions

- **13.1:** Lack of information should not become a story.
- **13.2:** Where was the trade executed within the spread?
- **13.3:** How do I read a side or side classification?
- **13.4:** Volume and open interest: why don't they tell the same thing?
- **13.5:** CDF places this level in a history; parameters, warmup and empirical limits always accompany the value.

