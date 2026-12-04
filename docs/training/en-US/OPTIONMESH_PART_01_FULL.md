# OptionMesh Academy — Chapter 2: Shell, context and navigation

**Duration:** 45 minutes
**Level:** Beginner
**Prerequisites:** Chapter 1
**Version:** 1.0 — 1 September 2026

# Lesson 2.1 — What does the shell show before the module?

**Duration:** about 10 minutes
**Prerequisites:** Lesson 1.3

## Objectives

- name the five permanent zones;
- find group, module, service, ticker and clock;
- Distinguish global context and module content.

## Short answer

The shell is the stable frame around each module. The sidebar chooses a screen, the topbar looks for an asset or a contract, the tabs give access to large spaces, the context bar describes the active scope and the status of the feed indicates whether the local service communicates.

A central value must never be separated from this context: the same chart displayed for another ticker, mode or timestamp answers a different question.

## Courses explained

| Region | Function | Useful verification |
|---|---|---|
| Sidebar | Clustered modules | Which module is selected? |
| Topbar | research and context prices | What asset is being sought? |
| Workspace tabs | Shortcuts between families | Which family is active? |
| Context row | ticker, module, mode, source, freshness | What is the actual scope? |
| Feed state | communication with the local service | live, synchronization or unavailable? |

The topbar's BTC/ETH/SOL is a compact spot context. It does not replace the exact and timed spot used by all calculations. `DATA FEED LIVE` indicates that the local channel is working; it does not guarantee that each source or dataset is fresh.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**  
> Dataset `shell-context-v1`, snapshot A at 12:02:00 UTC

| Benchmark | Fixed value |
|---|---|
| Group | TICKERS |
| Module | OPTIONS CHAIN |
| Ticker | BTC |
| Mode | RAW |
| Source | DERIBIT |
| Snapshot | 12:01:42 UTC |
| Local feed | LIVE |

The data is 18 seconds. Local service is available and snapshot is recent. This does not prove that all other pages have a snapshot of 12:01:42.

## In OptionMesh

The active module receives a neutral selected state in the sidebar. The context bar reads from left to right. If a module manages its own source or freshness, the shell indicates it through `SOURCE IN MODULE` or `FRESHNESS IN MODULE`, and you must continue checking in the screen.

## Common mistakes

- read `DATA FEED LIVE` as "all data are up to date";
- use the compact top-bar price as the exact input to a calculation;
- believe that the global ticker forces all specialized modules;
- ignore the clock time zone.

## What this screen does not establish

The shell confirms the state of navigation and communication. It alone does not validate the completeness, quality or methodology of the central dataset.

## Check your understanding

1. Where do we read the active module?
2. Does `DATA FEED LIVE` guarantee every snapshot?
3. What does `SOURCE IN MODULE` mean?

<details><summary>See responses</summary>

1. In sidebar, tabs and context bar.
2. No. It describes global local communication.
3. The detailed source is managed and displayed in the relevant module.

</details>

## Key takeaway

- The shell retains the identity of the work in progress.
- Global feed and freshness of a dataset are distinct.
- A module can manage its context locally.

## Sources

`App.tsx`, `PRODUCT.md` and Carbon Ledger conventions.

## Add to my notes

Write the five shell regions in their reading order.

---

# Lesson 2.2 — Ticker, mode, venues and scope: what must remain visible?

**Duration:** about 12 minutes
**Prerequisites:** Lesson 2.1

## Objectives

- draft a full scope;
- different RAW and AGGREGATED;
- locate a module to the particular scope;
- avoid comparison of different perimeters.

## Short answer

A screen is correctly identified only with its ticker, mode, venues, window and time stamp. `BTC` alone is insufficient. RAW retains observations by source; AGGREGATED standardizes or groups them according to the module methodology.

## Courses explained

**Ticker** names underlying logic. **venue** names the source platform or market. **mode** describes the treatment. The **port** adds the window, expiry, strikes or data type. The observed state shall be fixed by the **timestamp**.

Some modules have a specific scope: Charting uses public OHLCV spot; Delta Flow uses print options with transformation delta; Volatility Index uses a strip options. The overall mode can be displayed without having the same effect on all these modules.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| Background | Exact description |
|---|---|
| A | BTC · RAW · DERIBIT · OPTIONS CHAIN · expiry 25SEP26 · 12:01:42 |
| B | BTC · AGGREGATED · DERIBIT + BYBIT · OPTIONS CHAIN · expiry 25SEP26 · 12:01:42 |
| C | BTC · SPOT OHLCV · CHARTING · interval 1 minute · 12:01:58 |

A and B have the same timestamp and expiry, but not the same universe. C concerns BTC, but its data type and clock are different.

## In OptionMesh

The context row gives the kernel. Internal selectors complete expiry, moneyness, window or venue. A useful capture must include both levels.

## Common mistakes

- compare RAW to AGGREGATED as if only formatting changed;
- o submit a partial venue;
- compare a window in minutes to a snapshot of OI without saying it;
- translate `AGG` into "global truth".

## What this screen does not establish

A well-written scope does not guarantee comprehensive market coverage. It only makes the coverage declared verifiable.

## Check your understanding

1. What elements separate A from B?
2. Why isn't it directly comparable to the Chain?
3. Does AGGREGATED add any missing observations?

<details><summary>See responses</summary>

1. The mode and number of venues.
2. C uses spot OHLCV candles and a one-minute interval.
3. No. It transforms the available data without inventing the missing data.

</details>

## Key takeaway

- Ticker, mode, venue, range and time travel together.
- The same ticker does not mean the same dataset.
- AGGREGATED transforms data; it does not magically complete coverage.

## Sources

Page register, `urlState.ts` and module methodologies.

## Add to my notes

Write the full context of B in one sentence.

---

# Lesson 2.3 — How to use navigation, tabs and global search?

**Duration:** about 11 minutes
**Prerequisites:** Lesson 2.1

## Objectives

- choose between sidebar, tab and search;
- distinguish module result, underlying and contract;
- use keyboard navigation;
- check the context after opening.

## Short answer

Sidebar is used to browse the 17 modules, tabs open frequent spaces and global search finds a module, underlying or a contract. `Ctrl/Cmd+K` places focus on research; arrows run through the results and Enter opens the choice.

## Courses explained

A **MODULE** result opens a screen. A result **UNDERLYING** opens the context of underlying. A result **CONTRACT** opens Contract Look-Up with the selected instrument. The difference appears in the detail of the result; it avoids treating `BTC` and `BTC-25SEP26-70000-C` as two equivalent searches.

Modules are preloaded to fly or focus to reduce wait. The preload does not display a hidden data and does not change the context until the user activates the result.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

Research `BTC`:

| Result | Type | Destination |
|---|---|---|
| BTC | UNDERLYING | Contract Look-Up catalogue BTC |
| BTC Market Overview | Module | Overview |
| BTC-25SEP26-70000-C | CONTRACT | contract details |

Three paths lead to a detail: sidebar → Contract Look-Up ; search for the contract; Options Chain → detail action. The latter naturally retains the expiry of departure, but the three must display the same contract once their snapshots are aligned.

## In OptionMesh

The search displays `role="combobox"`, an open state and an active result to remain usable on the keyboard. Escape closes the list. After opening, read the context bar: successful browsing is not a freshness validation.

## Common mistakes

- select the first result without reading its type;
- believe that an overview changed the page;
- type a module name and wait for a contract;
- forget to reread the ticker after a contract result.

## What this screen does not establish

The search finds what exists in the local catalogue available. The absence of a result does not prove the economic absence of the contract on all the venues.

## Check your understanding

1. What shortcut targets the search?
2. What type opens a specific instrument?
3. Does preloading change the active module?

<details><summary>See responses</summary>

1. `Ctrl/Cmd+K`.
2. CONTRACT.
3. No. It prepares the code or resources without turning on the page.

</details>

## Key takeaway

- The details of the result indicate its nature.
- Navigation remains fully usable on the keyboard.
- An incomplete catalogue produces an incomplete search, not a market zero.

## Sources

Global search and module register in `App.tsx`.

## Add to my notes

Describe the shortest path to a contract you know the symbol of.

---

# Lesson 2.4 — How do I share and restore a workspace state?

**Duration:** about 12 minutes
**Prerequisites:** Lesson 2.2 and Lesson 2.3

## Objectives

- decode a URL OptionMesh;
- distinguish navigational status and snapshot;
- name unshared filters;
- use back and forth without losing context.

## Short answer

The URL currently preserves three stable elements: `page`, `mode` and `ticker`. It provides a shareable starting point, but it does not freeze the data or every internal filter. When the URL is opened, the module loads its current state; you must therefore check the timestamp, venues and local selections.

## Courses explained

Example:

`?page=live-flow&mode=AGGREGATED&ticker=ETH`

- `page=live-flow` opens Live Options Flow;
- `mode=AGGREGATED` selects the aggregate treatment;
- `ticker=ETH` keeps the global underlying.

An invalid value is normalized to a safe state. The ticker accepts a limited set of characters and a controlled length. Browser history records significant page changes; context updates that do not have to create a step can replace the current entry.

## Guided demonstration

> **DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA**

| URL | Reading | Failure to reproduce screen |
|---|---|---|
| `?page=options-chain&mode=RAW&ticker=BTC` | Chain BTC RAW | expiry, columns, venues, snapshot |
| `?page=unknown&mode=paper&ticker=BTC<script>` | invalid parameters | normalization to safe values |

A URL shares the question, not the historical answer. A reproducible demonstration requires a frozen, versioned dataset.

## In OptionMesh

Copying the address is enough to transmit the page, mode and ticker. To report an anomaly, add a capture containing context, time, internal filters and service status.

## Common mistakes

- believe that a URL freezes the market;
- assume that all selectors are serialized;
- remove parameters when reporting a bug;
- Confound the overall mode with the internal processing of Charting.

## What this screen does not establish

Two people opening the same URL at different times do not necessarily view the same snapshot.

## Check your understanding

1. What parameters are kept?
2. Is an expiry currently guaranteed by the global URL?
3. Why is a frozen game necessary for a demo?

<details><summary>See responses</summary>

1. Page, mode and kicker.
2. No. It's an internal state of the module.
3. Because the market and snapshots evolve after sharing.

</details>

## Key takeaway

- The URL shares a point of entry, not a snapshot.
- Internal filters must be documented separately.
- A reproducible report keeps URL, capture, time and context.

## Sources

`urlState.ts`, deep-link tests and diagnostic conventions.

## Add to my notes

Decode a URL in three lines, then list two missing internal states.

---

# Chapter 2 review — Block 1
1. Does the global feed guarantee the freshness of each module?
2. Where can the detailed scope be displayed?
3. Do RAW and AGGREGATED still have the same universe?
4. Name five elements of a complete scope.
5. Does the topbar price replace the spot of a calculation?
6. What does `FRESHNESS IN MODULE` mean?
7. Are two BTC pages automatically comparable?
8. Is declared coverage necessarily exhaustive?

<details><summary>Corrected</summary>

1. No. 2. Shell and module. 3. No. 4. Ticker, mode, venues, scope and time. 5. No. 6. The detailed time is provided on the screen. 7. No. 8. No.

</details>

## Essential note — The permanent framework

## Essential note

The OptionMesh shell keeps the markers while the central content changes. Sidebar identifies the group and module. The topbar provides global search and compact context spot prices. Workspace tabs accelerate access to large families. The context row brings together ticker, module, mode, source, reach and freshness. The feed state describes communication with the local service.

These regions should not be treated as a single proof. `DATA FEED LIVE` means that the local data channel is operating globally; a specific venue or dataset may still be stale, partial or unavailable. Similarly, the compact top-bar price does not replace the timestamped spot used in an option chain, exposure calculation or demonstration.

A complete scope contains at least the ticker, mode, venues, window or expiry, and timestamp. RAW retains source provenance. AGGREGATED normalizes or consolidates the available observations. It does not create global coverage and does not turn missing data into zero. Some modules have a distinct scope: Charting displays spot OHLCV data, and Volatility Index reads a strip of options.

The practical rule is simple: after each screen change, reread the context. A comparison is valid only if it is known precisely which elements are common and which differ.

## Common mistakes

- confuse global feed with local freshness;
- o submit mode or the venue;
- compare two different horizons;
- consider AGGREGATED to be exhaustive.

## Review questions

1. What are the five permanent regions?
2. What does global feed guarantee?
3. What does RAW keep?
4. What does AGGREGATED transform?
5. Why isn't the kicker enough?

# Chapter 2 review — Block 2
1. What kind of result opens up a specific contract?
2. What is `Ctrl/Cmd+K` doing?
3. Does preloading activate a page?
4. What parameters does the URL keep?
5. Does the URL freeze the data?
6. Is an expiration necessarily shared?
7. What should be attached to a bug report?
8. Does the absence in research prove the absence in all the venues?

<details><summary>Corrected</summary>

1. CONTRACT. 2. It targets global research. 3. No. 4. Page, mode, ticker. 5. No. 6. No. 7. URL, capture, time, filters and service status. 8. No.

</details>

## Essential note — Navigation and Context Continuity

## Essential note

OptionMesh proposes three complementary paths. The sidebar runs through the 17 modules per group. Tabs open the most frequent spaces. Global search finds modules, underlyings and contracts. The type displayed in each result is essential: MODULE opens a page, UNDERLYING opens an active context and CONTRACT opens a specific instrument.

The search is designed for keyboard. `Ctrl/Cmd+K` places the focus; arrows move the active result; Entrance opens; Escape closes. Overflight or focus can preload a module, but does not change the active screen.

The URL keeps `page`, `mode` and `ticker`. It's enough to share a question of work, not to reproduce a historical state. The expiry, columns, some venues, or other filters may remain internal to the module. The data are reloaded when opened and may have changed.

A demonstration or reproducible report therefore adds a frozen snapshot or, at minimum, a capture containing the time, scope, filters and service status. An invalid URL is normalized to a safe state; it must never inject an arbitrary ticker.

## Common mistakes

- ignore the type of result;
- believe that a URL is a market record;
- forget internal filters;
- conclude that a contract does not exist in the local catalogue.

## Review questions

1. When to use sidebar?
2. What difference between UNDERLYING and CONTRACT?
3. What parameters can be shared?
4. Why should the hour accompany the link?
5. What does a frozen educational dataset preserve beyond a URL?

# Guided summary — Chapter 2

Decorate `?page=live-flow&mode=AGGREGATED&ticker=ETH`, then list four necessary information before comparing this screen to OI Explorer. Expected response: Live Flow, AGGREGATED mode, ETH; check venues, window, timestamps, definition of units and snapshot of OI.
