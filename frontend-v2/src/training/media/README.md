# OptionMesh training media

## Terminal captures

The files in `screenshots/` are real captures of the local OptionMesh terminal. They were captured on 1 September 2026 with the terminal in `AGGREGATED` mode and `BTC` selected. Numbered annotations are rendered by the training interface, so the underlying captures remain reusable and unmodified.

The set covers the 17 instructional terminal surfaces: Overview, Options Chain, GEX, Options Screener, Live Flow, Flow Alerts, Interval Flow, 0DTE Flow, OI Explorer, Contract Look-Up, Market Tide, Periscope, Exposures, Delta Flow, Charting, Volatility Index and Volatility.

These captures document interface structure only. Values shown are time-bound observations and must not be treated as current market data or trading signals.

## Options illustrations

The Options course does not use generated bitmap artwork. Its fifteen figure families are deterministic web components in `OptionsEducationFigure.tsx`: HTML provides all instructional typography, while SVG is restricted to exact chart geometry, axes, curves and meshes. This keeps labels sharp at every supported scale and makes the explanations selectable and accessible.

Every figure is explicitly labelled as theoretical, educational and not live market data. The underlying geometry contains no recommendation, signal or synthetic observation presented as fact.
