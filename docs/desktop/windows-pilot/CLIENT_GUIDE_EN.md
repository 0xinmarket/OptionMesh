# OptionMesh — Windows x64 client guide

Guide for the Windows beta. OptionMesh starts without activation. The beta is
unsigned and Windows may show a security warning or block installation.

## Installation and first launch

This package targets Windows x64. Reference testing used a 32 GB PC: this is not
a demonstrated minimum, a 16 GB certification or an all-day stability claim.
Internet is required for new market data. The engine is bundled; no personal
installation of Python, Node.js or an external browser is required.

1. Download **OptionMesh-Windows-x64.exe** from the OptionMesh website.
2. If you want to verify the file, compare its SHA-256 with the checksum provided for that version.
3. If OptionMesh is open, save your work and close it normally. Open the downloaded installer.
4. The installer installs OptionMesh for your Windows account and opens the terminal.
   You can also use the desktop or Start menu shortcut. Academy and available local data work offline.

Read the terms under **About & License**. The license and third-party notices
are also staged for `resources/distribution` in the installation directory.

## Preferences and Academy

A new Windows profile starts at **0%**, without notes or completed lessons.
Existing profiles retain progress: updating is not creating a profile. Local
data belongs to that Windows user. No multiple OptionMesh accounts or cloud
synchronization is promised.

## Updates, uninstall and reinstall

Use the arrow at the bottom of the navigation to see the available beta version.
Review the changes and select **Download installer**. Save any Academy draft and
wait for confirmation before closing OptionMesh and running the installer.

1. Record the version and retain the old installer and manifest.
2. Close normally and wait for engine exit before copying data. Do not copy
   an open SQLite database without its associated files.
3. Make a coherent profile backup outside the installation directory. It is
   private: do not send it to support. If location or consistency is unclear,
   request the procedure before restoration.
4. Install the verified package as the same Windows user, launch and check
   preferences, notes and progress.

To uninstall, close normally, wait for exit, then use **Windows Settings → Apps →
OptionMesh Terminal**. Application files and shortcuts are removed, not the
profile. Reinstalling does not reset existing Academy progress. Do not delete
the profile to repair missing history.

## Troubleshooting and non-destructive rollback

If live data is unavailable, check your connection. The app reports local engine
failures separately and offers a retry. If Windows shows a warning, verify the official
download source and compare the file checksum with the release page.

Restart normally once after interruption and retain the exact error if it
persists. Do not delete data. Preserve current state before rollback; never
arbitrarily downgrade against possibly migrated storage. Test restoration on a
copy and restore only compatible affected files. Never overwrite observations
collected since backup with an entire old cache.

## Freshness, coverage and known limits

- Select module, underlying, RAW/AGGREGATED and sources. Fast reading does not
  prove freshness: check the market timestamp and diagnostics.
- Existing age thresholds remain: `LIVE` up to 120 seconds, `DELAYED` afterwards
  and `LAST AVAILABLE` beyond 600 seconds where applicable. Retained results
  keep their actual observation timestamp.
- After fifteen seconds of external waiting, an explanation and navigation must
  remain available. Report indefinite unexplained waits.
- Freshness, historical coverage and field completeness differ. Missing is not
  zero; partial totals remain identified.
- Multivenue observations are the default history. Selected Delta or OKX history
  remains single-venue. Real gaps are not artificially filled.
- Vol-of-Vol requires 20 consecutive observations, Regime 60, annual Rank and
  percentile 252 compatible distinct daily sessions. Cross-sectional percentiles
  are not annual historical percentiles.
- The last isolated cold-start VI check observed fresh data after **48.6 s**:
  one observation, not a timing guarantee or SLA.
- Risk-neutral probability is not a forecast; position-assumption exposures are
  not observed dealer positions.
- The 25Δ skew distinguishes exact selection, interpolation and approximation;
  its details expose the actual deltas used. Different historical methods are
  not silently joined.
- Conversions follow the product convention USD = USDT = USDC = 1, which is
  not an economic peg guarantee. BTC/ETH premiums still require a verifiable
  underlying conversion.
- VPIN is not delivered. Clearing the cache does not create missing history.

## Support template — redact before sending

Use the channel supplied with the product. No public recipient is invented here.

- Version and manifest identifier:
- Windows, RAM, application zoom and Windows scaling:
- Module, panel, underlying, expiry, RAW/AGGREGATED and sources:
- Incident time, timezone and displayed market timestamp:
- Minimal steps, expected/observed result and exact message:
- Frequency, first load or return with usable cache:
- Redacted screenshot / short relevant log excerpt, if needed:

Rotating logs are under the profile's `logs` folder. Check attachments yourself
even when automatic redaction exists. **Never send** keys, activation files,
passwords, authentication headers, personal notes, a full profile or full cache.
Do not delete data before diagnosis.

## Delivery notes and status

The reference includes scoped cold-start VI freshness and embedded AEVO seed
cleanup corrections. VI/0DTE hover checks preserved exact abscissas; missing
values remain `—`. Historical evidence does not globally qualify the next package.

Release of the signed version requires Windows acceptance, notice review and
approval to publish.
