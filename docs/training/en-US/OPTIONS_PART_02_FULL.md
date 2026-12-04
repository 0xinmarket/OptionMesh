# OptionMesh Academy — Chapter 3: Payoff, value and moneyness

**Course:** Understanding options
**Level:** D1 — Foundations
**Estimated duration:** 1 hour 40 minutes
**Contents:** 6 lessons, 2 chapter quizzes, 2 review sheets and 1 guided summary
**Content version:** 0.1 — editorial proposal
**Last review:** 1 September 2026
**Editorial owner:** OptionMesh Academy
**Status:** full editorial content proposed for validation — no code

## Why this chapter exists

Three numbers are often confused: the expiry payoff, the option premium and the contractual result after taking this premium into account. They don't answer the same question.

Before expiry, another distinction appears: an option may have an intrinsic value and a time value. The words ITM, ATM and OTM describe the relative position of the strike, but their convention must be specified.

This chapter builds these notions in order. It explains contractual relationships and value measures. It does not transform any calculation into a market decision.

## Chapter objectives

At the end of this chapter, the learner must be able to:

- calculate the terminal payoff of a call and a put;
- keep payoff units vian underlying at the payoff by contract;
- distinguish payoff, premium and simplified result;
- break down a premium into intrinsic value and time value;
- classify a contract ITM, ATM or OTM according to an announced agreement;
- calculate simple moneyness and log-moneyness;
- explain the convergence of the value to the payoff at expiry;
- what these calculations do not predict.

## Prerequisites

- Chapter 1 — contract, data, model and formula;
- Chapter 2 — type, strike, expiry, multiplier and settlement;
- elementary, maximum and logarithm operations explained in the relevant lesson.

---

# Lesson 3.1 — How do I calculate the payoff of a call?

**Duration:** about 16 minutes
**Prerequisites:** Chapter 2
**Formula:** F‑01

## Objectives

At the end of this lesson, you can:

- apply the maximum function to the payoff of a call;
- identify the zero-payoff and positive-payoff regions;
- build a payoff table point by point;
- convert a unit payoff to payoff by contract;
- distinguish payoff terminal, premium and price before expiry.

## Short answer

At expiry, the call payoff is the positive difference between the settlement price and the strike. If this difference is negative, the payoff is zero.

The zero floor comes from the holder's right: the contract does not oblige him to accept a negative gross payoff. The premium paid is not yet deducted.

## 1. The two payoff regions of a call

For a strike $K$:

- if $S_T\leq K$, the payoff is zero;
- If $S_T>K$, the payoff is $S_T-K$.

$S_T$ is the settlement price at expiry, defined by the contract. This is not necessarily the last spot visible in the terminal.

## Formula sheet F‑01 — Payoff of a European call

### Role

Calculate the gross terminal value of the right of call per unit of underlying.

### Formula

$$
C_T=\max(S_T-K,0)
$$

### Plain-language reading

We subtract the strike from the settlement price. The difference is retained if it is positive; Otherwise, we're holding zero.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $C_T$ | Payoff from call | Gross terminal value per unit | Currency per unit of underlying | Calculated by F‑01 |
| $S_T$ | Settlement price | Final price defined by contract index | Currency per unit of underlying | Observed/calculated by the venue |
| $K$ | Strike | Strike price | Same currency as $S_T$ | Contract specifications |
| $T$ | Expiry | Instant assessment | Date and time | Contract specifications |
| $\max(a,b)$ | Maximum | Retains the highest value | $a$ and $b$ | Mathematical operator |

### Assumptions

- call
- linear payoff in the currency indicated;
- $S_T$ and $K$ comparable and expressed in the same unit;
- Premium, fees, financing and other excluded positions;
- calculated per unit before application of the multiplier.

### Worked example

For $K=70\,000$ USD and $S_T=82\,000$ USD:

$$
C_T=\max(82\,000-70\,000,0)=12\,000\ \text{USD/BTC}
$$

With a multiplier of `0,10 BTC`:

$$
12\,000\times0.10=1\,200\ \text{USD per contract}
$$

### Intuition

Under the strike, the function remains horizontal to zero. Above the strike, each additional dollar of $S_T$ adds one dollar of payoff per unit of underlying.

The point where the slope changes is at the strike. This form is nonlinear as a whole, even if each of the two zones is simple.

### Limits

F‑01 does not give the current premium, the result after premium, a probability, or a future price. For a reverse or non-linear contract, the final conversion follows the rules specific to the venue.

## 2. Build the table before drawing

To avoid a sign error:

1. select a value of $S_T$;
2. calculate $S_T-K$;
3. compare the result to zero;
4. keep the maximum;
5. apply the multiplier only afterwards.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Take $K=70\,000$ USD and a multiplier of `0,10 BTC`.

| $S_T$ | $S_T-K$ | Payoff by BTC | Payoff by contract |
|---:|---:|---:|---:|
| USD 50,000 | -USD 20,000 | 0 USD | 0 USD |
| USD 60,000 | -USD 10,000 | 0 USD | 0 USD |
| USD 70,000 | 0 USD | 0 USD | 0 USD |
| USD 80,000 | USD 10,000 | USD 10,000 | USD 1,000 |
| USD 90,000 | USD 20,000 | USD 20,000 | USD 2,000 |

### Text Alternative to the Chart

The curve remains at zero from USD 50,000 to USD 70,000. Starting at USD 70,000, it climbs with a slope of `1 USD of payoff for each 1 USD increase in the underlying`, before the multiplier.

## 3. Unit Payoff and Total Payoff

For $Q$ contracts and a multiplier $M$:

$$
\mathrm{Payoff\ total}=C_T\times M\times Q
$$

This unit relationship does not change the form of payoff. It changes its economic scale.

## In OptionMesh

- Contract Look-Up provides type, strike, expiry and multiplier when available;
- the official settlement price comes from the convention of venue, not from a generic spot;
- Chain options allows you to compare multiple strikes but does not necessarily display the future payoff, since $S_T$ is still unknown;
- demonstrations use a fixed $S_T$;
- an absent multiplier value must remain absent.

## Common mistakes

### Use $K-S_T$

This is the meaning of the payoff of a put, not that of call.

### Keep negative

Maximum with zero board the holder's gross payoff.

### Subtract the premium in F‑01

F‑01 calculates the payoff, not the net result.

### Forget unit or multiplier

`12 000 USD/BTC` and `1 200 USD per contract` are not the same amount.

## What this lesson does not establish

The table does not include $S_T$, does not give the value before the expiration and does not indicate whether a participant holds or issues the contract.

## Check your understanding

### Question 1

Calculate the payoff by BTC for $K=75\,000$ USD and $S_T=70\,000$ USD.

### Question 2

Calculate it for $K=75\,000$ USD and $S_T=81\,000$ USD.

### Question 3

With a multiplier of `0,05 BTC` and 4 contracts, what is the total payoff of question 2?

### Question 4

How would you describe the curve under and above the strike?

<details>
<summary>View explained answers</summary>

1. $\max(70\,000-75\,000,0)=0$ USD/BTC.
2. $\max(81\,000-75\,000,0)=6\,000$ USD/BTC.
3. $6\,000\times0.05\times4=1\,200$ USD.
4. It is horizontal to zero under the strike, then grows dollar for dollar above, before multiplier.

</details>

## Key takeaway

- F‑01 uses $S_T-K$ and then a maximum with zero.
- The payoff of call is zero at or under the strike.
- It grows linearly above the strike.
- The multiplier and quantity transform the unit payoff into total payoff.
- Payoff, premium and price before expiry remain separate.

## Sources

- Options Industry Council, payoff of calls;
- Hull, *Options, Futures, and Other Derivatives*;
- F‑01 catalogue of training;
- contract agreements OptionMesh.

## Add to my notes

Create a table of five terminal prices for a different strike. Write the unit at each step.

---

# Lesson 3.2 — How do I calculate the payoff of a put?

**Duration:** about 16 minutes
**Prerequisites:** Lesson 3.1
**Formula:** F‑02

## Objectives

At the end of this lesson, you can:

- apply the payoff terminal of put;
- identify the region where payoff is positive and its floor at zero;
- compare payoffs call and put to the same strike;
- retain units and multiplier;
- explain why the terminal curve does not describe the price path.

## Short answer

At expiry, the put payoff is the positive difference between the strike and the settlement price. It is positive below the strike and zero at or above the strike.

The subtraction is therefore reversed from call: $K-S_T$ instead of $S_T-K$.

## Formula sheet F‑02 — Payoff of a European put

### Role

Calculate the gross terminal value of the right of put per unit of underlying.

### Formula

$$
P_T=\max(K-S_T,0)
$$

### Plain-language reading

We subtract the settlement price from the strike. The difference is retained if it is positive; Otherwise, we're holding zero.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $P_T$ | Payoff from put | Gross terminal value per unit | Currency per unit of underlying | Calculated by F‑02 |
| $K$ | Strike | Strike price | Currency per unit | Contract specifications |
| $S_T$ | Settlement price | Final price defined by the contract | Same currency as $K$ | Observed/calculated by the venue |
| $T$ | Expiry | Instant assessment | Date and time | Contract specifications |
| $\max(a,b)$ | Maximum | Retains the highest value | $a$ and $b$ | Mathematical operator |

### Assumptions

- put
- linear payoff in the currency indicated;
- comparable strike and settlement;
- premiums, charges and financing excluded;
- result per unit before multiplier.

### Worked example

For $K=70\,000$ USD and $S_T=58\,000$ USD:

$$
P_T=\max(70\,000-58\,000,0)=12\,000\ \text{USD/BTC}
$$

With a multiplier of `0,10 BTC`, the payoff is worth `1 200 USD per contract`.

### Intuition

Below the strike, each additional dollar decrease in $S_T$ adds one dollar of payoff per unit. At or above the strike, the payoff remains zero.

For an underlying, the theoretical maximum payoff per unit of a put from strike $K$ is $K$ when $S_T=0$. This does not describe the probability or current premium.

### Limits

The formula does not contain the premium and does not describe a put before expiry. The previous terminal assumes a zero price of underlying and a linear payoff.

## 1. Compare call and put to the same strike

| Region | Call | Put |
|---|---|---|
| $S_T<K$ | Payoff zero | Payoff $K-S_T$ |
| $S_T=K$ | Payoff zero | Payoff zero |
| $S_T>K$ | Payoff $S_T-K$ | Payoff zero |

They share a kink at the strike, but their positive-payoff regions lie on opposite sides.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

For $K=70\,000$ USD and a multiplier of `0,10 BTC`:

| $S_T$ | Call by BTC | Put by BTC | Contract Call | Put by contract |
|---:|---:|---:|---:|---:|
| USD 50,000 | 0 USD | USD 20,000 | 0 USD | USD 2,000 |
| USD 60,000 | 0 USD | USD 10,000 | 0 USD | USD 1,000 |
| USD 70,000 | 0 USD | 0 USD | 0 USD | 0 USD |
| USD 80,000 | USD 10,000 | 0 USD | USD 1,000 | 0 USD |
| USD 90,000 | USD 20,000 | 0 USD | USD 2,000 | 0 USD |

### Text Alternative to the Chart

The curve of put goes down to zero when $S_T$ approaches the strike from the left, then remains at zero. The one on call remains zero until the strike, then climbs.

## 2. The path before expiry remains invisible

Two scenarios can share the same $S_T$:

- a stable price throughout the period and then a final movement;
- large variations followed by a return to the same final price.

F‑01 and F‑02 give the same terminal payoff in both cases. They do not describe the path, realized volatility or the option's intermediate values.

## In OptionMesh

- Calls/Puts filters separate contract types;
- Options Chain aligns calls and puts by strike and expiry;
- Contract Look-Up provides the specifications necessary for teaching calculation;
- the terminal price used in a demonstration is not live data;
- linear and reverse contracts shall not be mixed without documented conversion.

## Common mistakes

### Use $S_T-K$

This is the formula of call. put uses $K-S_T$.

### Say the payoff continues under zero above the strike

The maximum with zero prevents a negative gross payoff from the holder.

### Consolidate decrease in underlying and decrease in premium before expiry

Before expiry, several factors influence the premium. F‑02 only describes the terminal.

### Ignore the terminal linked to $S_T\geq0$

In a standard linear payoff, the terminal value of put per unit does not exceed $K$ if underlying does not become negative.

## What this lesson does not establish

The terminal payoff does not measure the current premium, the probability of a final price or the evolution of the value during the life of the contract.

## Check your understanding

### Question 1

Calculate the payoff by ETH for $K=3\,000$ USD and $S_T=3\,400$ USD.

### Question 2

Calculate it for $K=3\,000$ USD and $S_T=2\,350$ USD.

### Question 3

With a multiplier of `0,20 ETH` and 5 contracts, what is the total payoff of question 2?

### Question 4

At the same strike and $S_T=K$, what are the payoffs of call and put?

### Question 5

Do two different price paths end at the same $S_T$ give different terminal payoffs?

<details>
<summary>View explained answers</summary>

1. $\max(3\,000-3\,400,0)=0$ USD/ETH.
2. $\max(3\,000-2\,350,0)=650$ USD/ETH.
3. $650\times0.20\times5=650$ USD.
4. Both are worth zero.
5. No, not for F‑01/F‑02. These formulas depend only on the final price and the strike.

</details>

## Key takeaway

- F‑02 uses $K-S_T$.
- The payoff of put is positive under the strike and zero at or above.
- Calls and puts have opposite positive-payoff regions.
- The multiplier retains its role.
- The payoff terminal does not describe the path of underlying.

## Sources

- Options Industry Council, payoff of puts;
- Hull, terminal payoffs;
- F‑02 catalogue of training;
- OptionMesh of type and multiplier conventions.

## Add to my notes

Compare call and put payoffs in a table for five terminal prices and one strike.

---

# Lesson 3.3 — How do I include the premium in the contract result?

**Duration:** about 18 minutes
**Prerequisites:** Lesson 3.1 and Lesson 3.2
**Formula:** F‑03 with reminder F‑01/F‑02

## Objectives

At the end of this lesson, you can:

- distinguish payoff, premium and contractual income;
- place the premium and payoff on the same unit basis;
- calculate a long and simplified short result;
- apply quantity and multiplier;
- identify costs and agreements not included in the calculation.

## Short answer

The payoff is flow gross terminal of the charge. The premium is the price paid at departure. The simplified contractual result combines both.

A positive payoff may remain below the premium. It therefore does not guarantee a positive net result. Conversely, a zero payoff leads the holder to a simplified negative result equal to the premium on the same basis.

## 1. Three objects, three questions

| Subject matter | Question |
|---|---|
| Payoff | What is the value of the right at expiry? |
| Premium | What price was paid or observed for the option? |
| Simplified outcome | What difference remains between payoff and comparable premium? |

The price observed in Options Chain today is not necessarily the premium actually paid by a participant before.

## Formula sheet F‑03 — Simplified net contractual result

### Role

Compare payoff and premium on the same time basis and in the same unit.

### Formulas

$$
\Pi_{\mathrm{long}}=\mathrm{payoff}-P
$$

$$
\Pi_{\mathrm{short}}=P-\mathrm{payoff}=-\Pi_{\mathrm{long}}
$$

### Plain-language reading

The holder subtracts the premium comparable to the payoff. The issuer receives the flow opposite in the isolated model.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $\Pi_{\mathrm{long}}$ | Long result | Result of the isolated contract for the holder | Currency per unit or contract | Calculated |
| $\Pi_{\mathrm{short}}$ | Short result | Isolated contract result for the issuer | Same unit | Calculated |
| $\mathrm{payoff}$ | Payoff terminal | F‑01 or F‑02 | Same unit | Calculated |
| $P$ | Comparable premium | Premium placed on date and unit of result | Same unit | Observed and subsequently adjusted |

### Assumptions

- contract isolated and even quantity on both sides;
- premium and payoff expressed in the same currency and on the same date of comparison;
- zero rate in the examples, therefore initial premium unfunded;
- no fees, financing, margin, taxation, default and conversion;
- no other contract or underlying included.

### Note on time

If the $P_0$ premium paid today is compared to a payoff at expiry, its future value can be noted $P_0e^{rT}$ under continuous capitalization. The update will be taught in Chapter 5. The examples present use $r=0$ to isolate mechanics.

### Worked example

For a call:

- payoff: `6 000 USD/BTC`;
- premium: `4 000 USD/BTC`;
- multiplier: `0,10 BTC`;
- quantity: `2 contracts`.

By BTC:

$$
\Pi_{\mathrm{long}}=6\,000-4\,000=2\,000\ \text{USD/BTC}
$$

In total:

$$
2\,000\times0.10\times2=400\ \text{USD}
$$

The simplified short result is `−400 USD`.

### Intuition

The premium moves the payoff curve vertically. It does not change its contractual form. The long result starts below zero of the premium amount when the payoff is zero.

### Limits

F‑03 is not an account P&L. It has no entry price unless one is supplied as an observed input, and it excludes costs, conversions, hedges and other positions.

## 2. Two tables on the same grid

Take $K=70\,000$ USD, call `4 000 USD/BTC` and put `3 000 USD/BTC`.

| $S_T$ | Payoff call | Long result call | Payoff put | Long result put |
|---:|---:|---:|---:|---:|
| 50 000 | 0 | −4 000 | 20 000 | 17 000 |
| 60 000 | 0 | −4 000 | 10 000 | 7 000 |
| 70 000 | 0 | −4 000 | 0 | −3 000 |
| 80 000 | 10 000 | 6 000 | 0 | −3 000 |
| 90 000 | 20 000 | 16 000 | 0 | −3 000 |

All amounts are in `USD per BTC`, before the multiplier and excluding costs.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Add a three-line `0,10 BTC` multiplier:

| Contract | $S_T$ | Result by BTC | Result by contract |
|---|---:|---:|---:|
| Call, premium 4,000 | 60 000 | -USD 4,000 | - USD 400 |
| Call, premium 4,000 | 80 000 | +USD 6,000 | +600 USD |
| Put, premium 3,000 | 60 000 | +$7,000 | +700 USD |

The result sign comes from the comparison between payoff and premium, not from call/put alone.

## 3. Observed premium and entry premium

OptionMesh can display:

- a final exchange premium;
- a current Bid, Ask or Mark;
- the price of a particular print;
- a standard notional premium.

These values are not interchangeable. Calculating the result of an identified transaction requires its entry price, size, multiplier, currency and relevant costs.

## In OptionMesh

- Live Options Flow provides price and size of selected prints;
- Contract Look-Up and Chain Options provide strike, expiry and multiplier;
- premium notional is a normalization calculation, not necessarily the actual debit of an account;
- the current mark does not replace the historical entry price;
- a missing price or multiplier prohibits a reliable total result.

## Common mistakes

### Call payoff profit

Payoff ignores the premium. It must not be named net result.

### Mix premium by contract and payoff via BTC

Units must be aligned before subtraction.

### Use current mark as entry price

The mark describes a current state, not necessarily the participant's transaction.

### Forget Time Base

A premium paid today and a payoff received later are not directly comparable if funding is included.

## What this lesson does not establish

The simplified result does not reconstruct an account, account for other legs or provide a decision. It teaches the mathematical difference between the premium paid and the terminal payoff.

## Check your understanding

### Question 1

Call: payoff `0`, premium `2 500 USD/BTC`. What is the simplified long result?

### Question 2

Call: payoff `7 000`, premium `2 500 USD/BTC`. What's the long result?

### Question 3

What is the short result for question 2?

### Question 4

With an `0,05 BTC` multiplier and 4 contracts, what is the long total result of Question 2?

### Question 5

What information is lacking to transform this simplified result into a complete P&L?

<details>
<summary>View explained answers</summary>

1. `−2 500 USD/BTC`.
2. `7 000 − 2 500 = 4 500 USD/BTC`.
3. `−4 500 USD/BTC` in the symmetrical model.
4. `4 500 × 0,05 × 4 = 900 USD`.
5. Include fees, financing, conversion, taxation, collateral, other legs and observed entry prices.

</details>

## Key takeaway

- Payoff, premium and result are three different objects.
- F‑03 requires the same unit and time base.
- A positive payoff may remain below the premium.
- The current mark is not automatically the entry price.
- The single contract result is not the overall P&L.

## Sources

- Hull, terminal result of options;
- Industry Council, premium and payoff options;
- Catalogue F‑03;
- Price fields, multiplier and notional premium OptionMesh.

## Add to my notes

Take two payoff lines and add a premium. Write payoff, premium, result per unit and result per contract separately.

---

# Chapter 3 review — Block 1: Expiry value
## Question 1 — Call

Calculate F‑01 for $S_T=68\,000$ and $K=72\,000$ USD.

## Question 2 — Put

Calculate F‑02 with the same values.

## Question 3 — Strike

What are the payoffs call and put when $S_T=K$?

## Question 4 — Units

A payoff is `4 000 USD/BTC`, the `0,10 BTC`, and the amount `3`. What is the total amount?

## Question 5 — Premium

If the comparable premium is `2 500 USD/BTC`, what is the long result of the put of Question 2?

## Question 6 — Short side

What is the corresponding simplified short result?

## Question 7 — Time base

Why might an initial premium need to be compounded before it is compared with an expiry payoff?

## Question 8 — Conclusion impossible

What can't be learned from a terminal payoff array?

<details>
<summary>View full answer</summary>

1. $\max(68\,000-72\,000,0)=0$ USD/BTC.
2. $\max(72\,000-68\,000,0)=4\,000$ USD/BTC.
3. Both are worth zero.
4. `4 000 × 0,10 × 3 = 1 200 USD`.
5. `4 000 − 2 500 = 1 500 USD/BTC`.
6. `−1 500 USD/BTC`, excluding costs and other positions.
7. To place the initial payment and the future payoff on the same comparison date when the time value of the money is taken into account.
8. For example: the price path, the premium before expiry, the probability of the final price, the intention or the overall portfolio.

</details>

## Control criterion

The chapter is understood if the learner can:

- obtain at least 6 correct answers out of 8;
- calculate F‑01 and F‑02 without reversing the signs;
- keep multiplier and unit;
- Distinguish payoff and profit after premium;
- quote at least three limits of the calculation.

---

## Essential note — Payoff, premium and result

**Reading time:** 3-4 minutes
**Scope:** Lessons 3.1–3.4

## The objective in one sentence

Calculate the payoffs call/put and distinguish them from a premium and a simplified contractual result.

## Essential concepts

1. The payoff of call is positive above the strike.
2. The payoff of put is positive under the strike.
3. The holder's two gross payoffs are set to zero.
4. $S_T$ is the contract settlement price, not necessarily the last spot.
5. The premium is the price of the option; it is not part of F‑01/F‑02.
6. F‑03 subtracts a premium comparable to the payoff.
7. Multiplier and quantity convert a unit amount into a total amount.
8. The result of the isolated contract is not the full P&L of a participant.

## Terms to know

| Term | Short definition |
|---|---|
| Payoff | Gross terminal value of duty |
| Premium | Price paid or observed for option |
| Simplified outcome | Payoff minus comparable premium |
| Settlement price | Final value defined by the venue |
| Multiplier | Size of underlying per contract |

## The formulae to be used

$$
C_T=\max(S_T-K,0)
\qquad
P_T=\max(K-S_T,0)
$$

$$
\Pi_{\mathrm{long}}=\mathrm{payoff}-P
$$

| Symbol | Meaning | Unit |
|---|---|---|
| $S_T$ | Settlement price | Currency vian underlying |
| $K$ | Strike | Same currency |
| $P$ | Comparable premium | Same basis as payoff |

**Assumptions:** European linear payoff at expiry; premium and payoff aligned; excluding costs.

## The mini example

Put with $K=72\,000$, $S_T=68\,000$ and premium `2 500 USD/BTC`: payoff `4 000`, simplified long result `1 500 USD/BTC`.

## In OptionMesh

- **Modules:** Chain Options, Contract Look-Up and Live Options Flow;
- **Fields:** strike, expiry, multiplier, print price and notional premium;
- **Category:** observed contracts and prints, calculated payoff/result;
- **To be verified:** Price source, unit, quantity, currency and settlement.

## Three common mistakes

1. Reverse F‑01 and F‑02 → call uses $S_T-K$, put $K-S_T$.
2. Call payoff profit → First subtract a comparable premium.
3. Mix by BTC and contract → apply multiplier and quantity.

## What this chapter does not establish

It does not provide for $S_T$, does not value the option before expiry and does not reconstitute a participant's portfolio.

## Quick review

1. What does F‑01 calculate?
2. What does F‑02 calculate?
3. Why don't payoffs get negative?
4. What should be aligned before F‑03?
5. Where can I find the specifications in OptionMesh?

<details>
<summary>View answers</summary>

1. The gross payoff from a call at expiry.
2. The gross payoff from a put at expiry.
3. The holder has a right; the maximum with zero reflects this raw floor.
4. Comparison date, currency, unit, quantity and multiplier.
5. Mainly in Options Chain and Contract Look-Up, from venue.

</details>

## Chapter sources

- Industry Council and Hull options;
- catalogue F‑01 at F‑03;
- contract agreements OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Lesson 3.4 — How do I separate intrinsic value from time value?

**Duration:** about 17 minutes
**Prerequisites:** Chapter 3
**Formula:** F‑04 with F‑01/F‑02 as intrinsic references

## Objectives

At the end of this lesson, you can:

- define intrinsic value and time value;
- decompose an observed premium;
- treat separately call and put;
- explain why "time value" does not mean "time effect alone";
- recognize a decomposition that requires additional control.

## Short answer

Before expiry, a premium can be broken down by:

- **Intrinsic value**: immediate payoff reference calculated with the current spot;
- **time value**, or extrinsic value: difference between premium and reference.

The time value reflects all that is not contained in the intrinsic: time remaining, volatility, rates, carry, possible price distribution, liquidity and model agreements.

## 1. Intrinsic from call and put

From the current spot $S_0$:

$$
I_C=\max(S_0-K,0)
$$

$$
I_P=\max(K-S_0,0)
$$

These relationships resemble payoffs F‑01/F‑02, but use the current spot rather than the future settlement price.

For a European option, intrinsic value defined this way is a market reference; it is not an immediately exercisable payoff when the contract permits exercise only at expiry.

## Formula sheet F‑04 — Intrinsic value and time value

### Role

Decompose a premium into an intrinsic reference and a residual component.

### Formulas

$$
V=I+E
$$

$$
E=V-I
$$

### Plain-language reading

The $V$ premium is written as the sum of the intrinsic value $I$ and the time value $E$. The time value is therefore the less intrinsic premium.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $V$ | Premium or value | Price of the option at the observed moment | Currency per unit or contract | Observed or model value |
| $I$ | Intrinsic | Reference calculated with $S_0$ and $K$ | Same unit as $V$ | Calculated |
| $E$ | Time/extrinsic value | Residue $V-I$ | Same unit | Calculated |
| $S_0$ | Current Spot | Price of underlying at the chosen timestamp | Currency per unit | Observed, with source |
| $K$ | Strike | Strike price | Same currency as $S_0$ | Contract specifications |

### Assumptions

- premium, spot and strike timed or aligned consistently;
- the same currency and unit;
- intrinsically defined in relation to the spot, unless otherwise announced;
- multiplier applied identically to the three components;
- valid and non-crossed quotes in an example market.

### Worked example

Call with:

- $S_0=105$ USD;
- $K=100$ USD;
- premium $V=12$ USD.

The intrinsic value is:

$$
I_C=\max(105-100,0)=5\ \text{USD}
$$

The time value is:

$$
E=12-5=7\ \text{USD}
$$

### Intuition

Intrinsic responds to a static comparison between spot and strike. The time value represents the premium supplement beyond this reference.

The name "time value" does not mean that time is its only cause. A change in volatility, rate, forward or liquidity may change $E$ without changing the schedule.

### Limits

For a European option, a negative spot-based extrinsic value is not automatically impossible: discounting, dividends or carry, and the absence of immediate exercise can produce this case, especially for some deep-ITM puts. A stale or inconsistent quote may also create a negative residual. The no-arbitrage bounds taught in Chapter 5 must be checked before drawing a conclusion.

## 2. The chosen agreement must be announced

The intrinsic is often calculated with the spot. For some analyses, forward serves as an economic reference. Both conventions do not always read the same when rates and carry are non-zero.

In this lesson, `intrinsic` explicitly means the above spot formula.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Three fictitious calls share $S_0=105$ USD and $K=100$ USD. Their intrinsic spot is therefore still worth `5 USD`.

| DTE | Premium | Intrinsic | Time value |
|---:|---:|---:|---:|
| 90 days | USD 12.00 | USD 5.00 | USD 7.00 |
| 30 days | USD 8.00 | USD 5.00 | USD 3.00 |
| 1 day | USD 5.20 | USD 5.00 | USD 0.20 |

The table isolates an educational relationship. It does not claim that actual premiums follow exactly that path.

### Case put

For a put with $S_0=92$, $K=100$ and a premium of `11 USD`:

$$
I_P=\max(100-92,0)=8\ \text{USD}
$$

$$
E=11-8=3\ \text{USD}
$$

## In OptionMesh

- Chain options and Contract Look-Up provide spot/index, strike, mark and DTE;
- the source and timing of the spot must accompany the decomposition;
- mark of venue and print price must not be mixed silently;
- native unit and multiplier determine whether the decomposition is per unit or contract;
- an absent premium or spot prevents the calculation from producing zero.

## Common mistakes

### Call the intrinsic "final payoff"

Before expiry, $S_0$ is not $S_T$. The intrinsic spot is a current reference.

### Say the time value only depends on time

It also depends on volatility, rates, carry and the market.

### Mix the mark of one hour and the spot of another

Decomposition requires temporally consistent inputs.

### Declare any negative time value impossible

First, you have to check style, carry, discount, quotes and appropriate limits.

## What this lesson does not establish

F‑04 does not predict how $E$ will evolve tomorrow and does not identify the isolated contribution of each factor. It breaks down a value at a given moment.

## Check your understanding

### Question 1

Call: $S_0=120$, $K=110$, premium `16 USD`. Calculate $I$ and $E$.

### Question 2

Put: $S_0=85$, $K=100$, premium `19 USD`. Calculate $I$ and $E$.

### Question 3

Call OTM: $S_0=95$, $K=100$, premium `4 USD`. What part is intrinsic?

### Question 4

Is a time value calculated at `−0,50 USD` sufficient to prove an error?

### Question 5

Why do we have to align the timestamps of the spot and the premium?

<details>
<summary>View explained answers</summary>

1. $I=10$ and $E=16-10=6$ USD.
2. $I=15$ and $E=19-15=4$ USD.
3. Intrinsic is zero; `4 USD` are extrinsic under this Convention.
4. No. Style, rates and carry, quote quality and no-arbitrage bounds must first be checked.
5. To avoid subtracting values describing two different market states.

</details>

## Key takeaway

- F‑04 breaks down premium, intrinsic and time value.
- Intrinsic spot uses $S_0$, not $S_T$.
- The time value is a residue, not the isolated effect of the calendar.
- The timestamps, units and conventions must be aligned.
- An apparent anomaly requires a diagnosis prior to conclusion.

## Sources

- Hull, intrinsic value and time value;
- Industry Council options, premium components;
- Catalogue F‑04;
- fields mark, spot and DTE OptionMesh.

## Add to my notes

Decompose a call and a put explicitly noting the spot convention, timestamps and units.

---

# Lesson 3.5 — ITM, ATM or OTM: relative to what?

**Duration:** about 17 minutes
**Prerequisites:** Lesson 3.4
**Formula:** F‑05

## Objectives

At the end of this lesson, you can:

- classify calls and puts ITM, ATM or OTM
- announce whether the reference is the spot, forward or delta;
- calculate simple moneyness and log-moneyness;
- read the sign for $k=\ln(K/F_{0,T})$;
- understand why "ATM" is not always the closest strike to the spot.

## Short answer

**moneyness** describes the relative position of the strike relative to a reference.

With the spot:

- call ITM if $S_0>K$, OTM if $S_0<K$;
- put ITM if $S_0<K$, OTM if $S_0>K$;
- ATM when strike and reference are close according to a rule announced.

To compare expiries, forward $F_{0,T}$ and log-moneyness $k=\ln(K/F_{0,T})$.

## 1. ITM does not mean positive net result

**In the money** means that the reference intrinsic is positive. The premium paid does not fit into this label.

A call can therefore be ITM with a simplified negative result if its payoff remains below the premium. ITM is neither a measure of profitability nor a probability.

## 2. ATM is a proximity convention

In a discrete chain, the strike exactly equal to the spot may not exist. The rule can choose:

- the strike closest to the spot;
- the closest strike to the forward;
- an interpolated point;
- an option whose delta is close to a given convention.

The label ATM should therefore cite its method.

## Formula sheet F‑05 — Simple moneyness and log-moneyness

### Role

Normalize the distance between reference price and strike.

### Formulas

$$
m=\frac{S_0}{K}
$$

$$
k=\ln\left(\frac{K}{F_{0,T}}\right)
$$

### Plain-language reading

$m$ divides the spot by the strike. $k$ takes the natural logarithm of the strike divided by the forward of the same expiration.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $m$ | Moneyness simple | Spot/strike ratio | Dimensionless | Calculated |
| $k$ | Log-moneyness forward | Logarithmic distance strike/forward | Dimensionless | Calculated |
| $S_0$ | Current Spot | Current reference price | Currency per unit | Observed |
| $K$ | Strike | Strike price | Same currency | Contract specifications |
| $F_{0,T}$ | Forward | Forward price of expiry $T$ | Same currency | Observed or calculated |
| $\ln$ | Natural logarithm | Function transforming a positive relationship | Dimensionless | Mathematical operator |

### Assumptions

- $S_0$, $K$ and $F_{0,T}$
- the same currency, underlying and expiry for comparative prices;
- forward estimated using a documented method;
- announced classification agreement;
- no threshold ATM assumed universal.

### Worked example

With $S_0=105$, $K=100$ and $F_{0,T}=108$ USD:

$$
m=105/100=1.05
$$

$$
k=\ln(100/108)\approx-0.07696
$$

The strike is under the spot and under the forward. call is ITM according to the spot convention; put is OTM according to the same convention.

### Intuition

Ratios make assets or dates with different price levels comparable. The logarithm has a useful property: $k=0$ exactly when $K=F_{0,T}$.

- $k<0$ : strike under the forward ;
- $k=0$: strike equal to forward;
- $k>0$: strike above the forward.

### Limits

$m$ and $k$ do not give premium, probability or delta. The same absolute value of $k$ does not impose a symmetry of volatility or price.

## 3. File call and put with the spot

| Relationship | Call | Put |
|---|---|---|
| $K<S_0$ | ITM | OTM |
| $K\approx S_0$ | ATM depending on threshold | ATM depending on threshold |
| $K>S_0$ | OTM | ITM |

The same strike therefore receives an opposite label depending on the type, except around ATM.

## 4. Why forward moves ATM

If $S_0=105$ and $F_{0,T}=108$, the `105` strike is ATM spot but is available under ATM forward. The `110` strike is closer to the forward than the spot.

Rate, carry and expiry can therefore move the relevant reference.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

With $S_0=105$ and $F_{0,T}=108$ USD:

| Strike | $m=S_0/K$ | $k=\ln(K/F)$ | Call spot | Put spot | Position vs forward |
|---:|---:|---:|---|---|---|
| 90 | 1,1667 | −0,1823 | ITM | OTM | Under the forward |
| 100 | 1,0500 | −0,0770 | ITM | OTM | Under the forward |
| 105 | 1,0000 | −0,0282 | ATM spot | ATM spot | Under the forward |
| 110 | 0,9545 | +0,0183 | OTM | ITM | Over the Forward |

The closest strike to the forward is `110`, while the exact strike equals the spot is `105`.

## 5. Convention delta — overview

Some surfaces use delta to identify comparable options, such as `25-delta`. However, delta depends on a model, IV, time, forward and sign conventions.

A 50-delta option is therefore not a universal definition of ATM. Deltas will be studied in Chapter 8.

## In OptionMesh

- Chain options allows you to rank the strikes around the spot;
- Volatility and surfaces must announce their axis: strike, moneyness or delta;
- the reference ATM selection uses the documented module method, not a simple implicit label;
- For some views, OptionMesh selects the near-horizon expiry and then minimizes a log-moneyness distance;
- an absent or unreliable forward must trigger a visible fallback, not a silent substitution.

## Common mistakes

### "ITM means profitable"

Wrong. The label ignores the premium paid.

### "ATM always means exactly $K=S_0$"

Wrong. Strikes are discrete, and the reference may be the forward.

### "$k<0$ automatically means call ascender"

Wrong. The sign only indicates that the strike is under the forward.

### Delta and moneyness are identical

Wrong. The delta is a model sensitivity.

## What this lesson does not establish

Moneyness does not provide the probability of exercise, the option value or a certain directional interpretation. It organizes strikes relative to a chosen reference.

## Check your understanding

With $S_0=2\,500$ USD, classify the six contracts according to the spot agreement.

### Question 1

Call $K=2\,300$.

### Question 2

Put $K=2\,300$.

### Question 3

Call $K=2\,500$.

### Question 4

Put $K=2\,500$.

### Question 5

Call $K=2\,700$.

### Question 6

Put $K=2\,700$.

### Question 7

If the forward is worth `2 650 USD`, what strike between 2,500 and 2,700 is closest to ATM forward?

<details>
<summary>View explained answers</summary>

1. Call ITM.
2. Put OTM.
3. Call ATM spot.
4. Put ATM spot.
5. Call OTM.
6. Put ITM.
7. `2 700` is 50 USD of the forward, compared to 150 USD for `2 500`.

</details>

## Key takeaway

- Moneyness and type must be read together.
- ITM does not mean positive result after premium.
- ATM requires reference and proximity rule.
- $m$ uses the spot; $k$ uses the forward here.
- The axes of a surface must be explicitly named.

## Sources

- Hull, moneyness and forward moneyness;
- Gatheral, volatility-surface conventions;
- Catalogue F‑05;
- methodology ATM and volatility axes OptionMesh.

## Add to my notes

For a chain of three strikes, write two rankings: ATM spot and then close to the forward. Explain any difference.

---

# Lesson 3.6 — What happens to value when expiry approaches?

**Duration:** about 16 minutes
**Prerequisites:** Lesson 3.4
**Formulas:** convergence of F‑15/F‑16 toward F‑01/F‑02

## Objectives

At the end of this lesson, you can:

- explain the convergence of the value towards the payoff;
- separate calendar time and DTE;
- read an experience "all things equal";
- explain why a real premium can increase as time decreases;
- separate mathematical convergence and market path.

## Short answer

At the moment of settlement, the value of the option joins its contractual payoff. Before this moment, it still depends on time, volatility, spot/forward, rates and conventions.

A demonstration can reduce time while holding the other inputs constant. Real markets do not preserve this isolation: spot and IV may change at the same time.

## 1. Time remaining and DTE

**DTE** measures the remaining time until expiry. In OptionMesh, it is expressed in fractional UTC calendar days.

An option that expires within 12 hours has `0,5 DTE`, not an entire day. Near expiry, time and time zone become decisive.

For academic formulae, the remaining time is often noted $\tau$ and expressed in fraction of year:

$$
\tau=\frac{\mathrm{seconds\ remaining}}{365\times24\times60\times60}
$$

This agreement uses 365 calendar days. Another basis must be announced.

## Formula sheet — Terminal convergence of F‑15/F‑16

### Role

Link the value before expiry to the payoffs F‑01/F‑02 when the remaining time goes to zero.

### Formulas

$$
\lim_{\tau\to0^+}C(S,K,\tau)=\max(S-K,0)
$$

$$
\lim_{\tau\to0^+}P(S,K,\tau)=\max(K-S,0)
$$

### Plain-language reading

When the remaining time disappears, the value of call converges towards its inherently terminal, and that of put towards its own.

### Legend

| Symbol | Name | Meaning | Unit | Origin |
|---|---|---|---|---|
| $C(S,K,\tau)$ | Value of call | Price before expiry | Currency per unit | Market or model F‑15 |
| $P(S,K,\tau)$ | Value of put | Price before expiry | Same unit | Market or model F‑16 |
| $S$ | Price of underlying | Price at the moment | Currency per unit | Observed or scenario |
| $K$ | Strike | Strike price | Same currency | Contract |
| $\tau$ | Time remaining | Year to year fraction | Year | Calculated |
| $\lim$ | Limit | Approximate value when $\tau$ tends to zero | — | Mathematical operator |

### Assumptions

- European contract and continuous payoff to the point under consideration;
- prices and agreements consistent with the Expiry approach;
- absence of default or breach of settlement;
- in the digital demonstration: BSM, $r=q=0$, constant volatility and fixed spot;
- Theoretical limit distinct from an observed market path.

### Worked example

For a call with $S=105$, $K=100$, volatility of `40 %`, $r=q=0$, the educational BSM value changes if only DTE decreases:

| DTE | Value of call | Intrinsic | Value above intrinsic |
|---:|---:|---:|---:|
| 90 days | USD 10,8513 | USD 5.0000 | USD 5.8513 |
| 30 days | USD 7,6041 | USD 5.0000 | USD 2,6041 |
| 7 days | USD 5,5903 | USD 5.0000 | 0.5903 USD |
| 1 day | USD 5,072 | USD 5.0000 | US$ 0.0072 |
| Expiry | USD 5.0000 | USD 5.0000 | USD 0.0000 |

### Intuition

At expiry, no time remains for another terminal price to develop. Time value disappears and the contract is determined by the official settlement value.

### Limits

The decline in the table is not a law of real trajectory. If the spot, IV, rates or forward change, the premium may increase, decrease or remain close to its previous level as time passes.

## 2. "All things equal" is an experience

Holding $S$, $\sigma$, $r$ and $q$ constant isolates the time effect within a model. It does not mean that these inputs remain constant in the market.

We must therefore separate:

- **time sensitivity**: model comparison between two values of $\tau$;
- ** observed change**: real change in premium between two timestamps.

The difference between the two can come from all other inputs and from the microstructure.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Let's go to call from strike `100 USD` with a spot from `105 USD`.

### Scenario A — Fixed inputs

The DTE, the spot and IV remain fixed. The value of the table converges to `5 USD`.

### Scenario B — Increasing spot in observations

The DTE decreases but the spot changes from `105` to `115 USD`. The intrinsic increase may exceed the isolated effect of time.

### Scenario C — IV increasing in observations

The DTE decreases but the IV increases strongly. The premium may rise according to the model and the quotes observed.

These scenarios explain possible mechanisms. They don't predict any trajectory.

## 3. In exact expiry

After determination of $S_T$:

- the terminal time value is zero in the simple decomposition;
- the payoff is calculated using F‑01 or F‑02;
- the multiplier and quantity determine the flow;
- the Settlement follows the rules of venue.

A quote posted just before the expiration is not yet the official rule if the final index has not been determined.

## In OptionMesh

- expiration must contain a UTC date and time;
- DTE remains fractional and should not be rounded silently;
- an expired contract does not receive a positive artificial DTE;
- the fallback `08:00 UTC` is used only when the venue provides only one date and the convention is documented;
- Contract Look-Up and Chain Options must distinguish between current spot and settlement price.

## Common mistakes

### "Time is falling, so the premium must always fall"

Wrong. Other entries may change.

### "DTE is enough"

Wrong near expiry. Day fractions count.

### "The last spot before expiry is the settlement"

False if the venue uses an index or window.

### "BSM convergence proves future market path"

Wrong. This is a model result under assumptions.

## What this lesson does not establish

It does not foresee tomorrow's premium and does not guarantee a monotonous decline. It explains the terminal limit and the difference between controlled experience and actual observation.

## Check your understanding

### Question 1

If spot and IV remain fixed in the experiment, to what does a call converge with $S=105$ and $K=100$?

### Question 2

The DTE decreases but the spot increases sharply. Should the premium necessarily be reduced?

### Question 3

DTE decreases and IV increases. What definite conclusion can be drawn on the total variation in the premium?

### Question 4

Why is `0,5 DTE` different from DTE rounded to 1?

### Question 5

When does the terminal time value become null in simple decomposition?

<details>
<summary>View explained answers</summary>

1. To $\max(105-100,0)=5$ USD per unit.
2. No. The effect of the spot may exceed the isolated effect of time.
3. No clear direction without quantifying the sensitivities and variations of all inputs.
4. It represents 12 hours remaining; Rounded would change the time used in the formulas.
5. At expiration, when the settlement price determines the payoff.

</details>

## Key takeaway

- DTE measures a time remaining fractional.
- The values F‑15/F‑16 converge to F‑01/F‑02 at expiry.
- "All else equal" isolates one input in a model.
- The real market changes several entries simultaneously.
- A mathematical limit is not a trajectory forecast.

## Sources

- Black and Scholes (1973), Merton (1973);
- Hull, convergence at expiry;
- catalogue F‑15/F‑16 and F‑01/F‑02;
- convention DTE UTC OptionMesh.

## Add to my notes

Write two separate sentences: one on the effect of fixed input time, one on the real evolution of an observed premium.

---

# Chapter 3 review — Block 2: Value before expiry
## Question 1 — Intrinsic call

With $S_0=110$, $K=100$ and a premium of `14 USD`, calculate intrinsic and time value.

## Question 2 — Intrinsic put

With $S_0=90$, $K=100$ and a premium of `13 USD`, do the same decomposition.

## Question 3 — Moneyness call

With $S_0=100$ and $K=110$, is call ITM or OTM depending on the spot?

## Question 4 — Moneyness put

Is put of the same strike ITM or OTM?

## Question 5 — Log-moneyness

What is the sign of $k=\ln(K/F)$ when $K<F$?

## Question 6 — ATM

Why can ATM forward differ from ATM spot?

## Question 7 — Convergence

To which value does a put converge when $S=85$, $K=100$ and $\tau\to0$?

## Question 8 — Trajectory

Why is the decline in DTE not enough to predict the variation in a real premium?

<details>
<summary>View full answer</summary>

1. Intrinsic `10 USD`, time value `4 USD`.
2. Intrinsic `10 USD`, time value `3 USD`.
3. OTM, as the strike is above the spot.
4. ITM under the same convention.
5. Negative, because $K/F<1$ and logarithm of a number between 0 and 1 is negative.
6. The forward may differ from the spot due to time, rates and carry.
7. $\max(100-85,0)=15$ USD per unit.
8. Spot, IV, rate, forward, quotes and liquidity may also change.

</details>

## Control criterion

The chapter is understood if the learner can:

- obtain at least 6 correct answers out of 8;
- decompose a premium with aligned entries;
- classify call and put according to an announced agreement;
- read the log moneyness sign;
- explain convergence without making a forecast.

---

## Essential note — Intrinsic value, moneyness and expiry

**Reading time:** 3-4 minutes
**Scope:** Lessons 3.5–3.8

## The objective in one sentence

Decompose a current premium, situate the strike relative to the spot/forward and explain the convergence towards the payoff.

## Essential concepts

1. call put $\max(K-S_0,0)$.
2. F‑04 writes the premium as intrinsic plus time value.
3. Time is a residue influenced by several factors.
4. ITM, ATM and OTM require the type of contract and an announced reference.
5. ITM does not mean positive result after premium.
6. The simple moneyness compares spot and strike.
7. Log moneyness compares here strike and forward.
8. DTE is fractional and calculated in UTC time.
9. At expiry, the value converges to payoff.

## Terms to know

| Term | Short definition |
|---|---|
| Intrinsic | Payoff reference calculated with the current spot |
| Time value | Less intrinsic premium |
| ITM | Intrinsic positive according to the Convention |
| ATM | Strike close to the announced reference |
| OTM | Intrinsic zero and strike across the reference |
| Forward | Reference price of the same expiry |
| DTE | Time remaining in fractional UTC calendar days |

## The formulae to be used

$$
V=I+E
$$

$$
m=\frac{S_0}{K}
\qquad
k=\ln\left(\frac{K}{F_{0,T}}\right)
$$

$$
\lim_{\tau\to0^+}C=\max(S-K,0)
\qquad
\lim_{\tau\to0^+}P=\max(K-S,0)
$$

| Symbol | Meaning | Unit |
|---|---|---|
| $V$ | Premium | Currency per unit/contract |
| $I$ | Intrinsic | Same unit |
| $E$ | Time value | Same unit |
| $m,k$ | Measures of moneyness | Dimensionless |
| $\tau$ | Time remaining | Year fraction |

## The mini example

Call with $S_0=105$, $K=100$, premium `12 USD`: intrinsic `5`, time value `7`, $m=1.05$. With a forward from `108`, $k\approx-0.07696$.

## In OptionMesh

- **Modules:** Chain Options, Contract Look-Up and Volatility;
- ** Fields:** spot/index, mark, strike, expiry, DTE and methodological forward;
- **Categories:** observed inputs, calculated decompositions/moneyness;
- **To be checked:** timestamps, source, axis, unit, mode and fallback.

## Three common mistakes

1. Current intrinsic confounding and final payoff → $S_0$ is not $S_T$.
2. Call ITM "profitable" → the premium is missing from the label.
3. Schedule a premium drop with the only DTE → other entries vary.

## What this chapter does not establish

It does not predict any spot, IV, or future premium. It does not convert ATM or ITM into probability or signal.

## Quick review

1. How do we calculate the time value?
2. What is the difference between ATM spot and ATM forward?
3. What does $k=0$ mean?
4. To what does the value converge with expiry?
5. Why should DTE be fractional?

<details>
<summary>View answers</summary>

1. Less intrinsic premium according to the chosen agreement.
2. One refers to the spot, the other to the forward of the expiry.
3. Strike equal to forward in the definition F‑05.
4. To payoff F‑01 for call and F‑02 for put.
5. Because a fraction of a day changes the remaining time used in formulas.

</details>

## Chapter sources

- Hull, Black–Scholes–Merton and Gatheral;
- Catalogue F‑04, F‑05, F‑15 and F‑16;
- methodologies DTE, ATM and volatility OptionMesh;
- version 0.1 verified on September 1, 2026.

---

# Guided summary of Chapter 3

This synthesis follows a call and a put similar strike from an observation before expiry to settlement. The data are fictitious and are neither a forecast nor a decision.

## Educational dossier

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Field | Call | Put |
|---|---:|---:|
| Underlying | BTC | BTC |
| Strike | USD 70,000 | USD 70,000 |
| Current Spot $S_0$ | USD 68,000 | USD 68,000 |
| Forward 30 days | USD 69,000 | USD 69,000 |
| DTE | 30 days | 30 days |
| Educational grant | USD 4,000/BTC | USD 6,000/BTC |
| Multiplier | 0.10 BTC | 0.10 BTC |
| Quantity | 2 contracts | 2 contracts |
| Final educational price $S_T$ | USD 60,000 | USD 60,000 |

Premiums and payoffs are compared with $r=0$ in this exercise.

## Step 1 — Decompose current premiums

### Call

$$
I_C=\max(68\,000-70\,000,0)=0
$$

$$
E_C=4\,000-0=4\,000\ \text{USD/BTC}
$$

### Put

$$
I_P=\max(70\,000-68\,000,0)=2\,000\ \text{USD/BTC}
$$

$$
E_P=6\,000-2\,000=4\,000\ \text{USD/BTC}
$$

The time values here are identical, but this example does not lay down any general law.

## Step 2 — Name moneyness

Moneyness simple common :

$$
m=68\,000/70\,000\approx0.97143
$$

According to the spot, call is OTM and put ITM.

Log-moneyness forward:

$$
k=\ln(70\,000/69\,000)\approx0.01439
$$

The strike is slightly above the forward. This sentence describes a relative position; it does not indicate any future direction.

## Step 3 — Calculate terminal payoffs

With $S_T=60\,000$ USD:

$$
C_T=\max(60\,000-70\,000,0)=0
$$

$$
P_T=\max(70\,000-60\,000,0)=10\,000\ \text{USD/BTC}
$$

## Step 4 — Integrating Premiums

By BTC:

$$
\Pi_{\mathrm{call,long}}=0-4\,000=-4\,000\ \text{USD/BTC}
$$

$$
\Pi_{\mathrm{put,long}}=10\,000-6\,000=4\,000\ \text{USD/BTC}
$$

For two contracts from `0,10 BTC`:

- call: `−4 000 × 0,10 × 2 = −800 USD`;
- put: `+4 000 × 0,10 × 2 = +800 USD`.

These two values are isolated, out-of-pocket, out-of-pocket, and other positions.

## Step 5 — Explain convergence

Before expiry, the premiums contained a time value of `4 000 USD/BTC`. At settlement, the remaining time is zero and the terminal values are determined by F‑01/F‑02.

The final result does not prove that the premiums followed a monotonous trajectory for 30 days. The spot, IV and quotes have been able to change in many ways.

## Step 6 — Formulating the limits

The data do not reveal:

- the path from BTC between $S_0$ and $S_T$;
- IV or intermediate quotes;
- the actual entry prices of a participant;
- costs, conversions or financing;
- other legs and hedges;
- the probability assigned to $S_T$ at the outset.

## Final part check

### Question 1

What is the difference between $S_0$ and $S_T$?

### Question 2

Why is call worth zero?

### Question 3

What is the current time value of put?

### Question 4

Is call ITM or OTM depending on the spot?

### Question 5

What does the positive sign of $k$ mean in this example?

### Question 6

What is the terminal payoff of put per contract?

### Question 7

What is its long, simplified result for two contracts?

### Question 8

Why is this result not an account P&L?

### Question 9

Does the disappearance of the time value require a steady reduction in the premium?

### Question 10

What directional conclusion can be drawn with certainty from the initial moneyness?

<details>
<summary>View explained answer</summary>

1. $S_0$ is the spot at the moment; $S_T$ is the settlement price at expiry.
2. Because $68 000-70 000$ is negative and the maximum with zero is zero.
3. `6 000 − 2 000 = 4 000 USD/BTC`.
4. OTM depending on the spot, because $S_0<K$.
5. The strike is above the forward since $K/F>1$.
6. `10 000 USD/BTC × 0,10 BTC = 1 000 USD per contract`.
7. `+800 USD` under fiscal year assumptions.
8. It ignores fees, financing, conversions, collateral and other positions.
9. No. Market entry changes simultaneously.
10. None. Moneyness describes a current relationship, not a future price.

</details>

## Chapter 3 Validation Criteria

The game is controlled if the learner can:

- obtain at least 8 correct answers out of 10;
- calculate F‑01 at F‑05 with their units;
- distinguish spot, settlement, payoff, premium and result;
- announce the moneyness convention;
- describe convergence without promising a trajectory;
- refuse a calculation when source, unit or multiplier is missing.

## Transition to Chapter 4

Chapter 3 explains how a value is built. Chapter 4 will explain which market price is actually **observed**: bid, Ask, Midpoint, Mark, Last, Liquidity, Expiry and Settlement Index.

---

# Chapter 3 Editorial Validation Grid

Before validation, check:

1. **Formulas** — F‑01 to F‑05 include roles, plain-language readings, legends, units, assumptions, examples, intuition and limitations;
2. **Calculations** — all examples are recalculated independently;
3. **Temporality** — $S_0$, $S_T$, $T$, $\tau$, and DTE are not confused;
4. **Units** — by underlying, by contract and total remain distinct;
5. **Convention** — moneyness spot, forward or delta is still announced;
6. **Model** — BSM experience is separated from market observations;
7. **Accessibility** — each graphic relationship has a table or description;
8. **Neutrality** — no strategy, signal or recommendation is introduced;
9. **OptionMesh** link — fields, missing states and fallbacks remain traceable;
10. **Progress** — the reader can approach quotes and liquidity without hidden prerequisites.
