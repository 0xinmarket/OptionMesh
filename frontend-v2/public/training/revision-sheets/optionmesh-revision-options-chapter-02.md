# Understand Options - Chapter 2: Contract language and anatomy

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 2
- Lessons: 6
- Formulas: 8

## Course essentials

### 2.1 - What does an option contract actually contain?

- Eight specifications define the economic identity of the contract.
- Prices, IV, volume and OI are variable market conditions.

### 2.2 - Call and put: what right is granted?

- Call and put describe two different rights.
- The holder has the right; the writer bears the obligation.

### 2.3 - How to decode a crypto option symbol?

- A symbol is appropriate to a venue.
- Underlying, date, strike and type are often encoded.

### 2.4 - Who holds the right and who bears the obligation?

- Long means the right holder; short the option issuer.
- An open contract always connects two sides.

### 2.5 - European or American: when is exercise possible?

- The style defines the exercise schedule.
- Exercise, assignment, expiry and settlement are separate steps.

### 2.6 - Cash or physical settlement: what do we receive at expiry?

- The payoff describes a value; the settlement describes the flow or delivery.
- Cash and physics can represent the same economic value with different flow.

## Formula deck

### 2.4

$$
\Pi_{\mathrm{long}}=\mathrm{payoff}-P_0
$$

### 2.4

$$
\Pi_{\mathrm{short}}=P_0-\mathrm{payoff}=-\Pi_{\mathrm{long}}
$$

### 2.4

$$
\Pi_{\mathrm{long}}=6\,000-2\,000=4\,000\ \text{USD/BTC}
$$

### 2.4

$$
4\,000\times0.10=400\ \text{USD}
$$

### 2.6

$$
\mathrm{Flow}_{\mathrm{cash}}=\mathrm{payoff}_{\mathrm{unit}}\times M\times Q
$$

### 2.6

$$
\max(76\,000-70\,000.0)=6\,000\ \text{USD/BTC}
$$

### 2.6

$$
6\,000\times0.10\times3=1\,800\ \text{USD}
$$

### 2.6

$$
600/76\,000\approx0.00789474\ \text{BTC}
$$

## Common misconceptions

- **2.1 - "Two BTC options with the same strike are identical":** Wrong. The experience, style, multiplier, settlement or the venue may differ.
- **2.1 - "A contract always represents a unit of underlying":** Wrong. The size depends on the published multiplier.
- **2.1 - "The symbol contains all the rules":** Wrong. Style, exact time, index and settlement are often found in metadata.
- **2.2 - "Call means up and put means down":** This sentence is too short. Call and put set rights. The intention of a participant requires additional information.
- **2.2 - "Selling a call turns the contract into put":** Wrong. The type remains a call; the participant is on the other side of the contract.
- **2.2 - "The holder cannot lose anything":** The gross payoff is set to zero, but the premium paid can lead to a negative net result.
- **2.3 - "All six-digit dates are in day-month-year format":** Wrong. 260925 at OKX can be found here YYMMDD.
- **2.3 - "USD in the symbol is necessarily the currency of the final payment":** Wrong. The exact role of this token depends on the file of venue.
- **2.3 - "6d1 means 61":** Wrong. In the illustrated convention, it means 6,1.
- **2.4 - "An open contract counts twice in OI":** Wrong. The same contract connects a long and short; OI follows the counting convention from the venue.
- **2.4 - "Buyer of the print means holder until the expiration":** Wrong. The exposure can then be transferred or closed.
- **2.4 - "The side to the Ask proves an opening":** Wrong. The opening/closing character may remain unknown.
- **2.5 - "European means negotiated in Europe":** Wrong. The word describes the exercise schedule.
- **2.5 - "Expire and settlement are always simultaneous":** Wrong. The venue can use a separate sequence.
- **2.5 - "Possible U.S. exercise means pre-emptive exercise always preferable":** Wrong. The legal right to exercise and the economic incentive to do so are two different issues.
- **2.6 - "Cash-settled means the premium is quoted in USD":** Wrong. Premium quote and final settlement are two different roles.
- **2.6 - "A payoff of USD 6,000 is worth USD 6,000 per contract":** False if payoff is expressed per unit of underlying. The multiplier must be applied.
- **2.6 - "The latest trade in underlying is necessarily $S_T$":** Wrong. The venue can use an index or a calculation window.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **2.1:** Eight specifications define the economic identity of the contract.
- **2.2:** Call and put describe two different rights.
- **2.3:** A symbol is appropriate to a venue.
- **2.4:** Long means the right holder; short the option issuer.
- **2.5:** The style defines the exercise schedule.
- **2.6:** The payoff describes a value; the settlement describes the flow or delivery.

### Key distinctions

- **2.1:** Prices, IV, volume and OI are variable market conditions.
- **2.2:** The holder has the right; the writer bears the obligation.
- **2.3:** Underlying, date, strike and type are often encoded.
- **2.4:** An open contract always connects two sides.
- **2.5:** Exercise, assignment, expiry and settlement are separate steps.
- **2.6:** Cash and physics can represent the same economic value with different flow.

