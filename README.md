<p align="center">
  <a href="https://www.optionmesh.io/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="branding/logos/svg/optionmesh-signature-white.svg">
      <img src="branding/logos/svg/optionmesh-signature-flux.svg" width="345" alt="OptionMesh">
    </picture>
  </a>
</p>

<p align="center"><strong>A read-only desktop terminal for crypto options analysis.</strong></p>

Compare public quotes and trades across **12 configured market data venues**. OptionMesh needs no trading keys and cannot place orders or open positions.

[![BTC Options Chain with the October 23 expiry selected and the $81,250 strike highlighted between calls and puts.](docs/readme/screens/10-options-chain-viewport.png)](docs/readme/screens/10-options-chain-viewport.png)

*BTC Options Chain, October 22, 2026. The $81,250 strike is highlighted. AGG combines observations from contributing venues. This snapshot is marked DELAYED and LIMITED DATA.*

> **How does AGG add up open interest?** In a synthetic test, 2 Bybit contracts at 1 BTC each and 100 OKX contracts at 0.01 BTC each give **2 BTC + 1 BTC = 3 BTC of open interest**. The different contract sizes explain why the engine converts the quantities first. [Check the calculation](tests/test_aggregation.py)

**Unsigned Windows x64 beta.** [Download OptionMesh 0.1.7](https://github.com/0xinmarket/OptionMesh/releases/download/v0.1.7/OptionMesh-Windows-x64.exe). Windows may warn or block installation depending on your settings. OptionMesh is free for personal use. Professional or commercial use requires prior written permission. [License](LICENSE)

<p align="center">
  <a href="https://www.optionmesh.io/"><img src="docs/readme/website.svg" alt="Visit the OptionMesh website" height="38"></a>
  <a href="#windows-installation"><img src="docs/readme/windows-beta.svg" alt="Windows x64 beta status and installation" height="38"></a>
  <a href="https://buymeacoffee.com/optionmesh"><img src="docs/readme/buy-me-a-coffee.svg" alt="Support OptionMesh on Buy Me a Coffee" height="38"></a>
</p>

<p align="center"><a href="#raw-vs-aggregated">RAW vs. aggregated</a> · <a href="#follow-a-btc-put-from-quote-to-trade">Follow a BTC put</a> · <a href="#market-data-and-coverage">Data sources</a> · <a href="#academy">Academy</a> · <a href="#panel-gallery">Panel gallery</a> · <a href="#command-line-for-agents">CLI</a> · <a href="#build-from-source">Build</a> · <a href="#support-and-license">Support</a></p>

## RAW vs. aggregated

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/readme/raw-vs-aggregated.png">
    <img src="docs/readme/raw-vs-aggregated.gif" width="900" alt="Eight illustrative RAW streams enter the OptionMesh emblem from the left and merge into one AGGREGATED stream on the right.">
  </picture>
</p>

*The eight streams illustrate aggregation. In the terminal, the contributors to each field come from the 12 configured venues and depend on the contract and observation time.* [View the original on the OptionMesh website](https://www.optionmesh.io/data-coverage/#aggregation-title)

| Mode | Question it answers | What to read |
| --- | --- | --- |
| **RAW · By venue** | What did this venue report? | Inspect its contract, available fields, units and timestamp. Select a venue in Options Chain to follow its quotes. |
| **AGG · Across venues** | What do the available sources show together? | Read a combined row for compatible contracts. Check which venues contributed to the field and how fresh their observations are. Missing values stay missing. |

## Follow a BTC put from quote to trade

### Find the aggregated quote in the chain

In the opening screenshot, find the highlighted **$81,250 strike** under the **October 23, 2026** expiry and read its **put** side. The aggregated bid is **$300**, the ask **$305**, and implied volatility is **30.3%**. To find a reported trade for these terms, match the underlying, expiry, strike and option type on the tape. [Open the chain at full size](docs/readme/screens/10-options-chain-viewport.png)

### Find the RAW Bybit trade on the tape

[![Live Options Flow with a Bybit BTC put at the $81,250 strike on the third row, timestamped 23:13:11.](docs/readme/screens/01-live-flow-viewport.png)](docs/readme/screens/01-live-flow-viewport.png)

*Live Options Flow, October 22, 2026. The third row is the Bybit instrument `BTC-23OCT26-81250-P-USDT`. At 23:13:11 local time the tape shows a $255 fill, size 0.15 and a $38.25 premium.*

### Read the trade and the outstanding interest

Stay on that Bybit row. The **size** of 0.15 belongs to the individual trade. The **OI** column shows 11.21, the outstanding interest reported for the contract. The row alone cannot establish whether the trade opened or closed a position. Its fill price and the aggregated quote above also have different timestamps and venue scopes. [How to read a trade](docs/training/en-US/OPTIONMESH_PART_04_FULL.md#lesson-51--what-does-one-live-options-flow-row-prove) · [Explore open interest](#oi-explorer)

### Read a model alongside its inputs

Implied volatility (IV) is the volatility a pricing model needs to match an option price. **Volatility** lets you hold expiry fixed and compare implied volatility across strikes, or hold moneyness comparable and look across expiries. **GEX / DEX / Vanna / Charm** uses open interest and contract sensitivities to estimate exposure. For net gamma, the model assigns a positive sign to calls and a negative sign to puts. Public open interest does not identify the holder of either side. An exposure chart therefore cannot tell you a particular dealer’s position or give you a buy or sell instruction. [See Volatility](#volatility) · [See modeled exposure](#gex--dex--vanna--charm)

<details>
<summary><strong>Work through the 30-day smile</strong></summary>

For the 30-day expiry in the Academy’s frozen teaching dataset, the 25-delta put has **69%** implied volatility, the at-the-money option **62%**, and the 25-delta call **60%**. The put exceeds the call by **9 volatility points**. For a different question, take just the at-the-money reading across the 7-, 30- and 90-day expiries. Those values are **64%, 62% and 60%**. [Read the worked example](docs/training/en-US/OPTIONMESH_PART_08_FULL.md#lesson-91--how-do-i-read-the-volatility-module)

</details>

## Market data and coverage

The desktop engine reads public venue feeds. It keeps the source and observation time with the records, normalizes prices and quantities where the required inputs are available, and supplies the panels on your computer. Coverage depends on the underlying, contract, field and time. A venue may report a quote for a contract without reporting its open interest.

**Configured venues** · Binance, Bullish, Bybit, CoinCall, Delta Global, Delta India, Deribit, Derive, Gate, OKX, Paradex and Thalex.

Delta India and Delta Global are separate sources. Aevo can appear in older records and screenshots. It is an archive source outside the twelve configured for collection. [Source configuration](app/core/config.py) · [Connector registry](app/data/connectors/__init__.py)

### How the combined chain is calculated

The engine matches contracts by underlying, expiry, strike and option type, keeping different pricing or settlement conventions separate where necessary. For each compatible group it takes the highest eligible bid and lowest eligible ask in USD. Each field has its own contributor list. A venue can supply a bid while leaving open interest unknown. [Aggregation implementation](app/data/aggregator.py)

### Reading the status of a result

| What the terminal shows | How to read it |
| --- | --- |
| **LIVE** or **DELAYED** | Read the market timestamp. Where the standard age thresholds apply, an observation is live through 120 seconds and delayed after that. |
| **LAST AVAILABLE DATA** | A retained observation keeps its original timestamp. Where those thresholds apply, this label appears beyond 600 seconds. |
| **LIMITED DATA** or **LIMITED COVERAGE** | Only some inputs or venues contributed. A dash marks an unknown field. A measured zero is displayed as a value. |
| **NO DATA** or **NOT AVAILABLE** | The selection has no observations, or the source does not support it. Changing the venue, instrument or expiry may give a different result. |

**Working offline.** You can read the bundled Academy lessons and consult market observations already retained on this computer. New observations require an internet connection. Gaps in the recorded history remain visible. [Coverage on the website](https://www.optionmesh.io/data-coverage/) · [Freshness and historical limits](docs/desktop/windows-pilot/CLIENT_GUIDE_EN.md#freshness-coverage-and-known-limits)

## Academy

The Academy is built into the desktop terminal. Choose **Understand OptionMesh** to learn what a screen measures, or **Understand Options** to study the contracts and models behind it. Select **Understand this screen** on any of the 17 market panels to open the corresponding lesson. The Academy sidebar entry opens both courses. Search the lessons by topic or formula, take notes and resume where you left off. Notes and progress stay on your computer. Each chapter has a printable PDF revision sheet and an editable Markdown version.

[![OptionMesh Academy home with two course cards, local lesson progress, a resume control and a search field.](docs/readme/academy.png)](docs/readme/academy.png)

*The Academy home on October 22, 2026. The two course cards lead to the terminal guide and the options course. The progress counter and resume control show where you left off on this computer.*

| Course | In this snapshot | Start reading |
| --- | --- | --- |
| **Understand OptionMesh** | 42 lessons in 10 chapters on navigating the terminal, tracing observations and interpreting its models. | [Orientation](docs/training/en-US/OPTIONMESH_PART_00_FULL.md) · [Reading a chain](docs/training/en-US/OPTIONMESH_PART_03_FULL.md#lesson-42--how-do-i-read-the-options-chain-matrix) · [Exposure assumptions](docs/training/en-US/OPTIONMESH_PART_07_FULL.md) |
| **Understand Options** | 80 lessons in 15 chapters, from contract terms and payoff diagrams to valuation models, volatility and Greeks. | [Contract anatomy](docs/training/en-US/OPTIONS_PART_01_FULL.md) · [Payoff and moneyness](docs/training/en-US/OPTIONS_PART_02_FULL.md) · [Implied volatility](docs/training/en-US/OPTIONS_PART_06_FULL.md) |

Try the chapter on finding and checking a contract. You can read its lesson in the repository or keep the revision sheet beside the terminal. [Chapter PDF](frontend-v2/public/training/revision-sheets/optionmesh-revision-optionmesh-chapter-04.pdf) · [Markdown revision sheet](frontend-v2/public/training/revision-sheets/optionmesh-revision-optionmesh-chapter-04.md) · [Academy website](https://www.optionmesh.io/academy/)

## Panel gallery

The 17 screens below follow the groups in the desktop sidebar. These are historical desktop captures from October 22, 2026. The interactive examples on the website use illustrative data. A label such as **LIVE** describes the observation when the screen was captured. Select any image to inspect its original resolution, or follow its lesson to read the same explanation that opens in the terminal.

| Sidebar group | Jump to a panel |
| --- | --- |
| [Options Flow](#options-flow) | [Live Options Flow](#live-options-flow) · [Options Screener](#options-screener) · [OI Explorer](#oi-explorer) · [Flow Alerts](#flow-alerts) · [Interval Flow](#interval-flow) · [0DTE Flow](#0dte-flow) · [Contract Look-Up](#contract-look-up) · [Market Tide](#market-tide) |
| [Tickers](#tickers) | [Overview](#overview) · [Options Chain](#options-chain) · [GEX / DEX / Vanna / Charm](#gex--dex--vanna--charm) |
| [Periscope](#periscope) | [Venue Exposure](#venue-exposure) · [Exposure Table](#exposure-table) · [Delta Flow](#delta-flow) |
| [Tools](#tools) | [Charting Tool](#charting-tool) · [Volatility Index](#volatility-index) · [Volatility](#volatility) |

### Options Flow

Follow a trade from its individual print into contract, time-window and market-wide views.

#### Live Options Flow

[![Trade tape with time, venue, contract, fill size and premium for BTC and ETH options.](docs/readme/screens/01-live-flow-viewport.png)](docs/readme/screens/01-live-flow-viewport.png)

Each row is a reported trade. Read the fill price against its bid and ask, then use size and premium to see how much changed hands. [Academy lesson 5.1](docs/training/en-US/OPTIONMESH_PART_04_FULL.md#lesson-51--what-does-one-live-options-flow-row-prove)

#### Options Screener

[![DOGE option contracts listed with expiry, strike, mark IV, volume and open interest.](docs/readme/screens/02-options-screener-viewport.png)](docs/readme/screens/02-options-screener-viewport.png)

The DOGE results put calls and puts in the same list. Scan volume for trading activity and open interest for outstanding contracts. A dash means the field is missing. [Academy lesson 4.1](docs/training/en-US/OPTIONMESH_PART_03_FULL.md#lesson-41--how-do-i-use-options-screener-without-treating-it-as-a-ranking)

#### OI Explorer

[![Contract OI table with separate columns for open interest, its change and trading volume.](docs/readme/screens/03-oi-explorer-viewport.png)](docs/readme/screens/03-oi-explorer-viewport.png)

Contract OI shows how many contracts remain open and how that count changed between observations. The volume column shows how many contracts traded during the reporting period. [Academy lesson 6.1](docs/training/en-US/OPTIONMESH_PART_05_FULL.md#lesson-61--how-do-i-read-oi-explorer)

#### Flow Alerts

[![Time-stamped alerts with venue, strike, expiry and details of the underlying trade.](docs/readme/screens/04-flow-alerts-viewport.png)](docs/readme/screens/04-flow-alerts-viewport.png)

Start with the alert time and contract, then inspect the reported size and quote. A pattern in the tape is a reason to examine the trade more closely. [Academy lesson 5.6](docs/training/en-US/OPTIONMESH_PART_04_FULL.md#lesson-56--what-does-flow-alerts-show)

#### Interval Flow

[![Five-minute UTC windows with contract, venue, interval volume and net premium.](docs/readme/screens/05-interval-flow-viewport.png)](docs/readme/screens/05-interval-flow-viewport.png)

Read down a single time window to see which contracts traded during those five minutes. The net premium and bid-side or ask-side activity summarize the prints in each row. [Academy lesson 5.4](docs/training/en-US/OPTIONMESH_PART_04_FULL.md#lesson-54--how-is-interval-flow-built)

#### 0DTE Flow

[![BTC flow charts for options expiring today and options with up to seven days remaining.](docs/readme/screens/06-odte-flow-viewport.png)](docs/readme/screens/06-odte-flow-viewport.png)

The two charts use different expiry windows. Compare calls and puts within the same window and check the history status before interpreting a quiet stretch. [Academy lesson 5.5](docs/training/en-US/OPTIONMESH_PART_04_FULL.md#lesson-55--what-does-0dte-flow-really-mean)

#### Contract Look-Up

[![Selected BTC put with venue quotes, a contract history area and a chart of broader BTC activity.](docs/readme/screens/07-contract-lookup-viewport.png)](docs/readme/screens/07-contract-lookup-viewport.png)

The selected put has a quote snapshot but no price history displayed. The broader BTC activity chart still has observations, so check which instrument each chart describes. [Academy lesson 4.4](docs/training/en-US/OPTIONMESH_PART_03_FULL.md#lesson-44--how-do-i-read-contract-look-up)

#### Market Tide

[![Spot and call and put premium series next to an open-interest profile by strike.](docs/readme/screens/08-market-tide-viewport.png)](docs/readme/screens/08-market-tide-viewport.png)

Read the left chart across time to follow premium and spot. Read the right chart by strike to see where open interest is concentrated. [Academy lesson 6.3](docs/training/en-US/OPTIONMESH_PART_05_FULL.md#lesson-63--what-does-market-tide-bring-together)

[Back to the gallery index](#panel-gallery)

### Tickers

Choose an underlying to inspect its market structure, compare quotes or examine modeled exposure.

#### Overview

[![BTC Market Overview in the Structure tab with an open-interest chart and an expiry table.](docs/readme/screens/09-overview-viewport.png)](docs/readme/screens/09-overview-viewport.png)

The Structure tab breaks the BTC market down by expiry. Use the table beneath the chart to identify which maturities account for the open interest you see. [Academy lesson 7.1](docs/training/en-US/OPTIONMESH_PART_06_FULL.md#lesson-71--how-do-i-read-market-overview)

#### Options Chain

[![Calls on the left and puts on the right of a central strike column in the Options Chain.](docs/readme/screens/10-options-chain-viewport.png)](docs/readme/screens/10-options-chain-viewport.png)

Choose an expiry and read across a single strike. The call and put on that row share a strike and expiry. The source selector and the view’s own freshness label tell you which observations you are comparing. [Academy lesson 4.2](docs/training/en-US/OPTIONMESH_PART_03_FULL.md#lesson-42--how-do-i-read-the-options-chain-matrix)

#### GEX / DEX / Vanna / Charm

[![BTC price trace across horizontal gamma zones beside modeled exposure figures.](docs/readme/screens/11-gex-viewport.png)](docs/readme/screens/11-gex-viewport.png)

The horizontal bands mark price levels where the model estimates gamma exposure. Check the position assumption before interpreting the sign. The tape and an exposure model answer different questions. [Academy lesson 8.1](docs/training/en-US/OPTIONMESH_PART_07_FULL.md#lesson-81--what-do-gex-dex-vanna-and-charm-show)

[Back to the gallery index](#panel-gallery)

### Periscope

Look at exposure by venue, strike and expiry, then compare it with the delta carried by recent trades.

#### Venue Exposure

[![Price candles beside a signed gamma profile with bars on either side of zero.](docs/readme/screens/12-periscope-viewport.png)](docs/readme/screens/12-periscope-viewport.png)

Read the profile against the price axis to locate positive and negative modeled gamma. Select a venue or expiry to see which contracts contribute to the profile. [Academy lesson 8.3](docs/training/en-US/OPTIONMESH_PART_07_FULL.md#lesson-83--how-do-i-compare-the-venues-in-venue-exposure)

#### Exposure Table

[![Net Gamma Heat Map with strike rows, expiry columns and cells shaded by sign.](docs/readme/screens/13-exposures-viewport.png)](docs/readme/screens/13-exposures-viewport.png)

Follow one strike across expiries or one expiry down the strikes. Each colored cell represents estimated net gamma for that pair. A dash leaves the estimate unknown. [Academy lesson 8.4](docs/training/en-US/OPTIONMESH_PART_07_FULL.md#lesson-84--how-do-i-read-exposure-table)

#### Delta Flow

[![BTC spot line over red and green bars of signed delta flow in five-minute buckets.](docs/readme/screens/14-delta-flow-viewport.png)](docs/readme/screens/14-delta-flow-viewport.png)

The line tracks spot. The bars summarize the signed delta notional of reported trades in each bucket. Read their scales separately when you compare the two. [Academy lesson 8.5](docs/training/en-US/OPTIONMESH_PART_07_FULL.md#lesson-85--what-does-delta-flow-measure)

[Back to the gallery index](#panel-gallery)

### Tools

Use price charts and volatility views to study the same market across time and maturities.

#### Charting Tool

[![Five-minute BTC candlesticks with a price overlay, volume bars and drawing tools.](docs/readme/screens/15-charting-viewport.png)](docs/readme/screens/15-charting-viewport.png)

Each candle covers five minutes in this view. The bars below show volume, giving you time and price context for a trade you found in the flow panels. [Academy lesson 7.2](docs/training/en-US/OPTIONMESH_PART_06_FULL.md#lesson-72--how-do-i-use-charting-tool-as-time-context)

#### Volatility Index

[![Thirty-day volatility index with its recorded series and information on coverage and contributors.](docs/readme/screens/16-volatility-index-viewport.png)](docs/readme/screens/16-volatility-index-viewport.png)

The index summarizes implied volatility at a target maturity of 30 days. Look at the timestamp and contributing venues before comparing this reading with another observation. [Academy lesson 9.3](docs/training/en-US/OPTIONMESH_PART_08_FULL.md#lesson-93--how-does-optionmesh-construct-the-volatility-index)

#### Volatility

[![BTC implied-volatility matrix by strike and expiry alongside a term-structure curve.](docs/readme/screens/17-volatility-viewport.png)](docs/readme/screens/17-volatility-viewport.png)

Read one expiry down the matrix to see how implied volatility varies by strike. The term-structure curve gives a second view of how volatility varies with time to expiry. [Academy lesson 9.1](docs/training/en-US/OPTIONMESH_PART_08_FULL.md#lesson-91--how-do-i-read-the-volatility-module)

[Back to the gallery index](#panel-gallery)

## Windows installation

The Windows x64 beta is unsigned and free for personal use. It opens without an OptionMesh account or activation key. Get the installer and its SHA-256 checksum from the [v0.1.7 GitHub release](https://github.com/0xinmarket/OptionMesh/releases/tag/v0.1.7).

1. Find **`OptionMesh-Windows-x64.exe`** and the SHA-256 checksum for that version. Compare the file’s hash with the published checksum. Windows may show a warning or block an unsigned installer, depending on your settings.
2. Run the installer for your Windows account. The terminal opens when installation finishes.
3. For an update, use the arrow at the bottom of the sidebar to read the release notes. Choose **Download installer**, save your work, close OptionMesh and run the downloaded file.

Preferences, retained market history, Academy notes and lesson progress belong to the local Windows profile. The [Windows guide](docs/desktop/windows-pilot/CLIENT_GUIDE_EN.md) covers installation, backup and recovery.

## Command line for agents

The Windows beta includes a read-only CLI that uses the same local engine as the desktop app. In PowerShell, find the installed CLI from the **OptionMesh Terminal** Start menu shortcut.

```powershell
$programs = [Environment]::GetFolderPath('Programs')
$link = Join-Path $programs 'OptionMesh Terminal.lnk'
$desktopExe = (New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath
$cli = Join-Path (Split-Path -Parent $desktopExe) 'resources\engine\optionmesh.exe'

& $cli capabilities
& $cli status
```

`capabilities` lists the available commands and filters as JSON, even when the terminal is closed. Open OptionMesh Terminal before running `status` or requesting market data. Check the exit code and the JSON `ok` field. For market reads, check observation timestamps and coverage before using the result.

[CLI guide](docs/agent-cli.md) · [OptionMesh CLI skill](.agents/skills/optionmesh-cli/SKILL.md)

## Build from source

Use the [v0.1.7 source tag](https://github.com/0xinmarket/OptionMesh/tree/v0.1.7) for the exact revision used to build the published installer. Use the current default branch for development.

To build the desktop snapshot, start at the root of a clean Windows x64 clone with Windows PowerShell 5.1, Node.js 24 and CPython 3.12.14 x64. Use a portable Python build with working TLS certificate verification. Set the first line to the path of that interpreter.

```powershell
$Python312 = "C:\path\to\Python312\python.exe"
& $Python312 -m venv packaging/windows/.venv-build
$buildPython = (Resolve-Path packaging/windows/.venv-build/Scripts/python.exe).Path
& $buildPython -m pip install -c requirements-windows.lock -r requirements-build.txt -r requirements-dev.txt
npm.cmd ci --prefix frontend-v2
npm.cmd ci --prefix desktop
powershell -NoProfile -ExecutionPolicy Bypass -File desktop/scripts/build-windows-x64.ps1 -DiagnosticUnsigned -PythonExecutable $buildPython -SkipDependencyInstall
```

The build produces an unsigned diagnostic installer, manifest and checksum under `desktop/artifacts/releases/<version>`. Use isolated data directories for Python tests. The [Windows release procedure](WINDOWS_RELEASE.md) covers beta packaging and acceptance.

### Trace a result through the source

| If you want to understand… | Start here |
| --- | --- |
| How a public quote enters the terminal and becomes a cross-venue row | [Venue connectors](app/data/connectors/) · [Cross-venue aggregation](app/data/aggregator.py) |
| How the terminal computes exposures and the volatility index | [Exposure calculations](app/services/gex.py) · [Volatility index](app/services/volatility_index.py) |
| How a result reaches the desktop | [Local engine API](app/api.py) · [Screen modules](frontend-v2/src/modules/) · [Electron entry point](desktop/src/main/main.ts) |
| How the desktop connects a panel to its Academy lesson | [Panel-to-lesson mapping](frontend-v2/src/training/terminalLessons.ts) |
| How the Windows diagnostic is packaged and checked | [Windows build script](desktop/scripts/build-windows-x64.ps1) · [Diagnostic build workflow](.github/workflows/prepare-windows-candidate.yml) |

## Support and license

**Report a bug or suggest an improvement.** Use the [GitHub issue forms](https://github.com/0xinmarket/OptionMesh/issues/new/choose). Keep private notes and full profile data on your computer. For security concerns, use [GitHub's private vulnerability form](https://github.com/0xinmarket/OptionMesh/security/advisories/new).

**Contribute.** Open a pull request from a working branch and check the test results before a maintainer merges it. See [Contributing](CONTRIBUTING.md) and the [security policy](SECURITY.md).

**Use, modify and share.** The source code is public. You may use OptionMesh and its source free of charge for personal purposes, including research on your own investments. You may modify the code and share derivative versions free of charge under the same license. Credit OptionMesh, preserve the existing rights notices and prominently label the work “unofficial version”. [License](LICENSE) · [Third-party notices](docs/distribution/notices/)

**Professional or commercial use.** This includes internal use within an organization and requires prior written permission. For licensing, [contact OptionMesh](https://www.optionmesh.io/support/#contact).

**Support development.** If the terminal or Academy helps with your research, you can support the work behind it. [Buy Me a Coffee](https://buymeacoffee.com/optionmesh)

[Website](https://www.optionmesh.io/) · [Product tour](https://www.optionmesh.io/product/) · [YouTube](https://www.youtube.com/@OPTIONMESH/shorts) · [X](https://x.com/OptionMesh) · [Instagram](https://www.instagram.com/optionmesh/) · [TikTok](https://www.tiktok.com/@optionmesh.io)

**OptionMesh · 0xinmarket**
