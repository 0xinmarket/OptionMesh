# Understand OptionMesh - Chapter 8: Greeks and exposure proxies

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand OptionMesh
- Chapter: 8
- Lessons: 5
- Formulas: 2

## Course essentials

### 8.1 - What do GEX, DEX, Vanna and Charm show?

- Contract Greeks become aggregates under conventions.
- OI public is not an inventory dealer.

### 8.2 - Why does the sign assumption change the whole map?

- The sign is a structural assumption.
- A reversed card can use the same observations.

### 8.3 - How do I compare the venues in Venue Exposure?

- Normalize before comparing.
- Coverage and magnitude are two distinct axes.

### 8.4 - How do I read Exposure Table?

- A cell has two coordinates and one measurement.
- Totals inherit absences.

### 8.5 - What does Delta Flow measure?

- Delta Flow is calculated from print and Greeks.
- The apparent side conditions the sign.

## Formula deck

### 8.1

$$
E_{group}=\sum_i Greek_i\times OI_i\times multiplier_i\times normalization_i\times sign_i
$$

### 8.5

$$
DN=side_sign\times delta\times size\times multiplier\times spot
$$

## Common misconceptions

- **8.1 - describe GEX as an observed market-maker position; omit the multiplier or unit; adding Greeks from different conventions; take a total for a forecast.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **8.2 - hide the convention in a distant or unrelated control; present a gamma flip as a causal price level; compare values calculated under different sign conventions; treat a widely used convention as an observed fact.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **8.3 - compare number of contracts; forget the strike lists; hide the venue in the total; assign the difference to participants without proof.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **8.4 - keep the former unit title after changing the metric; sum - as zero; read a color without a sign; compare different snapshot cells.:** Rewrite the idea with source, scope, unit and limitation before using it.
- **8.5 - call Delta Flow "net demand"; force the sign on an unknown side; use an delta of another timestamp;:** Rewrite the idea with source, scope, unit and limitation before using it.
- **8.5 - Confound USD-delta with premium USD.:** Rewrite the idea with source, scope, unit and limitation before using it.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **8.1:** Contract Greeks become aggregates under conventions.
- **8.2:** The sign is a structural assumption.
- **8.3:** Normalize before comparing.
- **8.4:** A cell has two coordinates and one measurement.
- **8.5:** Delta Flow is calculated from print and Greeks.

### Key distinctions

- **8.1:** OI public is not an inventory dealer.
- **8.2:** A reversed card can use the same observations.
- **8.3:** Coverage and magnitude are two distinct axes.
- **8.4:** Totals inherit absences.
- **8.5:** The apparent side conditions the sign.

