# Understand Options - Chapter 3: Payoff, value and moneyness

**OptionMesh Academy revision sheet.** Printable theory-only notes for review, not a trading strategy or recommendation.

- Course: Understand Options
- Chapter: 3
- Lessons: 6
- Formulas: 25

## Course essentials

### 3.1 - How do I calculate the payoff of a call?

- F-01 uses $S_T-K$ and then a maximum with zero.
- The payoff of call is zero at or under the strike.

### 3.2 - How do I calculate the payoff of a put?

- F-02 uses $K-S_T$.
- The payoff of put is positive under the strike and zero at or above.

### 3.3 - How do I include the premium in the contract result?

- Payoff, premium and result are three different objects.
- F-03 requires the same unit and time base.

### 3.4 - How do I separate intrinsic value from time value?

- F-04 breaks down premium, intrinsic and time value.
- Intrinsic spot uses $S_0$, not $S_T$.

### 3.5 - ITM, ATM or OTM: relative to what?

- Moneyness and type must be read together.
- ITM does not mean positive result after premium.

### 3.6 - What happens to value when expiry approaches?

- DTE measures a time remaining fractional.
- The values F-15/F-16 converge to F-01/F-02 at expiry.

## Formula deck

### 3.1

$$
C_T=\max(S_T-K,0)
$$

### 3.1

$$
C_T=\max(82\,000-70\,000,0)=12\,000\ \text{USD/BTC}
$$

### 3.1

$$
12\,000\times0.10=1\,200\ \text{USD per contract}
$$

### 3.1

$$
\mathrm{Payoff\ total}=C_T\times M\times Q
$$

### 3.2

$$
P_T=\max(K-S_T,0)
$$

### 3.2

$$
P_T=\max(70\,000-58\,000,0)=12\,000\ \text{USD/BTC}
$$

### 3.3

$$
\Pi_{\mathrm{long}}=\mathrm{payoff}-P
$$

### 3.3

$$
\Pi_{\mathrm{short}}=P-\mathrm{payoff}=-\Pi_{\mathrm{long}}
$$

### 3.3

$$
\Pi_{\mathrm{long}}=6\,000-4\,000=2\,000\ \text{USD/BTC}
$$

### 3.3

$$
2\,000\times0.10\times2=400\ \text{USD}
$$

### 3.4

$$
I_C=\max(S_0-K,0)
$$

### 3.4

$$
I_P=\max(K-S_0,0)
$$

### 3.4

$$
V=I+E
$$

### 3.4

$$
E=V-I
$$

### 3.4

$$
I_C=\max(105-100,0)=5\ \text{USD}
$$

### 3.4

$$
E=12-5=7\ \text{USD}
$$

### 3.4

$$
I_P=\max(100-92,0)=8\ \text{USD}
$$

### 3.4

$$
E=11-8=3\ \text{USD}
$$

### 3.5

$$
m=\frac{S_0}{K}
$$

### 3.5

$$
k=\ln\left(\frac{K}{F_{0,T}}\right)
$$

### 3.5

$$
m=105/100=1.05
$$

### 3.5

$$
k=\ln(100/108)\approx-0.07696
$$

### 3.6

$$
\tau=\frac{\mathrm{seconds\ remaining}}{365\times24\times60\times60}
$$

### 3.6

$$
\lim_{\tau\to0^+}C(S,K,\tau)=\max(S-K,0)
$$

### 3.6

$$
\lim_{\tau\to0^+}P(S,K,\tau)=\max(K-S,0)
$$

## Common misconceptions

- **3.1 - Use $K-S_T$:** This is the meaning of the payoff of a put, not that of call.
- **3.1 - Keep negative:** Maximum with zero board the holder's gross payoff.
- **3.1 - Subtract the premium in F-01:** F-01 calculates the payoff, not the net result.
- **3.2 - Use $S_T-K$:** This is the formula of call. put uses $K-S_T$.
- **3.2 - Say the payoff continues under zero above the strike:** The maximum with zero prevents a negative gross payoff from the holder.
- **3.2 - Consolidate decrease in underlying and decrease in premium before expiry:** Before expiry, several factors influence the premium. F-02 only describes the terminal.
- **3.3 - Call payoff profit:** Payoff ignores the premium. It must not be named net result.
- **3.3 - Mix premium by contract and payoff via BTC:** Units must be aligned before subtraction.
- **3.3 - Use current mark as entry price:** The mark describes a current state, not necessarily the participant's transaction.
- **3.4 - Call the intrinsic "final payoff":** Before expiry, $S_0$ is not $S_T$. The intrinsic spot is a current reference.
- **3.4 - Say the time value only depends on time:** It also depends on volatility, rates, carry and the market.
- **3.4 - Mix the mark of one hour and the spot of another:** Decomposition requires temporally consistent inputs.
- **3.5 - "ITM means profitable":** Wrong. The label ignores the premium paid.
- **3.5 - "ATM always means exactly $K=S_0$":** Wrong. Strikes are discrete, and the reference may be the forward.
- **3.5 - "$k<0$ automatically means call ascender":** Wrong. The sign only indicates that the strike is under the forward.
- **3.6 - "Time is falling, so the premium must always fall":** Wrong. Other entries may change.
- **3.6 - "DTE is enough":** Wrong near expiry. Day fractions count.
- **3.6 - "The last spot before expiry is the settlement":** False if the venue uses an index or window.

## Structured revision notes

Use these prompts to rebuild the chapter in your own words.

- Definitions to retain:
- Formulas to rebuild:
- Questions to revisit:
- Chapter summary:

## One-page revision summary

### Essential ideas

- **3.1:** F-01 uses $S_T-K$ and then a maximum with zero.
- **3.2:** F-02 uses $K-S_T$.
- **3.3:** Payoff, premium and result are three different objects.
- **3.4:** F-04 breaks down premium, intrinsic and time value.
- **3.5:** Moneyness and type must be read together.
- **3.6:** DTE measures a time remaining fractional.

### Key distinctions

- **3.1:** The payoff of call is zero at or under the strike.
- **3.2:** The payoff of put is positive under the strike and zero at or above.
- **3.3:** F-03 requires the same unit and time base.
- **3.4:** Intrinsic spot uses $S_0$, not $S_T$.
- **3.5:** ITM does not mean positive result after premium.
- **3.6:** The values F-15/F-16 converge to F-01/F-02 at expiry.

