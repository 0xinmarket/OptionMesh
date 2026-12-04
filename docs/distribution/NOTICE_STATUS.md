# Third-party notice status — Windows beta preparation

**PREPARED_REQUIRES_DISTRIBUTION_REVIEW — not legal approval.**

## Charting Tool notice

The production Charting Tool uses `lightweight-charts-drawing@0.2.1`, pinned in
the npm lockfile. Its published archive contains `package/LICENSE` (MIT,
copyright 2026 deepentropy). The inventory copy has the same SHA-256:
`5cde65930fec689a2ee5cbebdbadfb15a1692e302205e2bd7ac043a61a19f8d1`.
[Published package](https://registry.npmjs.org/lightweight-charts-drawing/-/lightweight-charts-drawing-0.2.1.tgz).

Charting Tool retains the OptionMesh v1 saved layout and the terminal's drawing
appearance. Browser checks cover five tools, restored identifiers and anchors,
pointer placement, movement, deletion and undo. An isolated Electron check
rendered the same drawings as the previous build and restored their saved
identifiers and anchors across two launches.

## Scope and retained confirmations

The existing inventory covers installed frontend production dependencies and
the Python runtime closure, including their collected notices. Electron and
Chromium notices are copied unchanged from the installed Electron 44.9.3 runtime; additional
native runtime attribution completeness still requires final package review.
This inventory is not an exhaustive native-binary legal clearance.

Certifi 2026.10.19 notices are correlated to the installed package. Highcharts
13.1.1 is pinned to include the upstream security fixes. Its packaged license
text has the same SHA-256 as the text already in the notice inventory. Firefox
checks passed for exact VI and 0DTE hover, Venue Exposure and Volatility.
The diagnostic installers remain archived for migration testing.
[Highcharts 13.1.1 release notes](https://changelog.highcharts.com/highcharts/).

Highcharts commercial embedding and Futura font redistribution were confirmed
by the product owner on 6 October 2026. Existing venue-rights confirmations are
retained separately. These statements are not independent legal validation and
do not supply missing license text. No private proof of entitlement is included.

The public Windows candidate starts without activation. Beta installation and
migration acceptance remain outstanding. The earlier component confirmations must be
reviewed for the precise scope of publication of a standalone source repository
and distribution of the new installer.

## Windows updater dependencies

The installed `electron-updater@6.8.12` production dependency closure is now
included in the inventory. Existing package versions were retained; npm
deduplicated shared dependencies. Automatic updates remain disabled in the
diagnostic build; no client release has been approved.

`lazy-val@1.0.5` declares MIT but its installed archive contains no complete
license text. Its published gitHead `b69ad4119f1b19bdab13c61ee2fcc88d46b89071`
also contains no LICENSE/COPYING/NOTICE. [Published source revision](https://github.com/develar/lazy-val/tree/b69ad4119f1b19bdab13c61ee2fcc88d46b89071).
The original package metadata remains in the source inventory. Builds that
ship the signed update SDK still require the exact versioned text and review.
The manual GitHub beta is built in a separate application directory and the
build checks that its archive ships no runtime Node dependencies. This keeps
`electron-updater` and `lazy-val` out of the beta application.
