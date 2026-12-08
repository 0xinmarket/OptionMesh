# Windows build and acceptance

## Build

1. Use a clean clone of the candidate in a Windows x64 test environment. Install the pinned build dependencies as described in the README. Keep the archived 0.1.2 diagnostic installer outside the output directory.
2. Obtain approval for the final `LICENSE`, professional contact and distribution of the listed components. Verify the inventoried license from the `lightweight-charts-drawing@0.2.1` npm archive and use its recorded reference in the private approval record. The build reads the Git-ignored `docs/distribution/public-distribution-approval.json` with `holder`, `contact`, `licenseSha256`, `noticesSha256` and `componentEvidence` entries for `highcharts`, `futura` and `lightweight-charts-drawing@0.2.1`. The manual GitHub beta ships without the signed update SDK and the build verifies that the application archive contains no runtime Node dependencies. Builds with the signed updater stage the pinned updater with an in-house deferred-value helper. The package checks that the original `lazy-val` dependency is absent from the application archive. Keep the actual evidence in the private qualification workspace.
3. Track `RELEASE_NOTES.md` in the clean candidate commit. Its first line must be `# v<version>`, followed by the English release notes. Tag that commit with the corresponding local tag. Build the Windows beta with `-PublicBeta`.

The approved professional contact may be an email address or a public HTTPS contact page. Use the same contact in `LICENSE` and in the private approval record, and confirm the public address or page before publication. For pseudonymous credit, record the legal rights holder in the private `holder` field and set `publicAttribution` to the alias on the `Public attribution — …` line in `LICENSE`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File desktop/scripts/build-windows-x64.ps1 `
  -PublicBeta -PythonExecutable $buildPython -SkipDependencyInstall
```

The beta reads published pre-releases from `0xinmarket/OptionMesh`. The **Download installer** button opens the direct download for the exact tagged executable. Copy the English changes from `RELEASE_NOTES.md` into the GitHub release body. Attach `OptionMesh-Windows-x64.exe`, its SHA-256 file and `release-manifest.json` under the exact version tag.

## Acceptance on Windows x64

The manual diagnostic workflow builds in an isolated Python environment and runs the fresh installation and application smoke on the Windows runner before it uploads a diagnostic artifact to a private repository. The smoke checks the offline status with a controlled renderer signal. A real network disconnect, migration with the archived installer and the public beta acceptance below are separate checks.

Use three separate snapshots or disposable Windows test profiles. Record the tested version, file hashes, signature status and publisher, UTC times and results. The following checks are required before public distribution.

| Starting point | Test | Evidence |
|---|---|---|
| Clean Windows, network disconnected | Open B from disk and check that OptionMesh opens after installation. Open Academy and a local PDF. Reconnect. | The interface opens directly, both courses start at 0%, the terminal reports live data unavailable, then collection resumes. The packaged engine runs without development Python. |
| Archived 0.1.2 | Use a closed, pre-seeded synthetic profile. Install the diagnostic for the current Windows user to a path with spaces and accents, upgrade to B, verify the existing install path is reused, then uninstall and reinstall B. | One installation registration and valid shortcut targets after each install. The test data survives each NSIS operation. Verify that B can read the legacy data after relaunch. |
| Beta update from A | Collapse the sidebar, open the update arrow and compare B's release notes using a controlled feed. Check the offline and retry states. Select **Download installer** and confirm that the browser downloads the tagged executable while the terminal stays open with its Academy draft. Save and close normally, then manually install B. | The arrow shows the correct version and the browser receives the exact executable from that repository and tag. B runs with the same test data. Record the Windows warning or block on the test system. |
| Installer opened while A is running | Open the downloaded beta installer before closing A. Dismiss the setup message, save the Academy draft and close A normally. Wait for its engine to finish, then open the installer again. | Setup stops before changing installation files while A or its engine is running. The draft stays editable, and the second installation succeeds after shutdown. |

### Legacy profile checks

Run the packaged application check from the qualification checkout with the desktop dependencies installed:

```powershell
node desktop/scripts/smoke-packaged.mjs "<path/to/OptionMesh Terminal.exe>" --legacy-profile
```

The script generates an isolated profile under TEMP. It verifies the sidebar preference, Academy note and progress, a saved Charting Tool drawing, and a synthetic candle over two launches. It removes the renderer's copy of the test drawing before the second launch to verify restoration from Windows preferences. It also reads the candle through the packaged engine's authenticated API. The reported `artifactRoot` contains the synthetic profile.

For the NSIS migration test, use a fresh, disposable Windows snapshot or account. With the app closed, prepare its default profile at `%APPDATA%\OptionMesh Terminal` with the synthetic `config\preferences.json` and a consistent copy of `cache\market_state.sqlite3` from the completed fixture check. Use a SQLite backup if a WAL is still present. Run the lifecycle from the qualification checkout:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File desktop/scripts/smoke-installer.ps1 `
  -Installer "<B.exe>" -UpgradeFrom "<0.1.2.exe>" -CheckIsolatedWindowsProfile -RunApplicationSmoke
```

The script checks the hashes of these two synthetic profile files after each install, upgrade, uninstall and reinstall. It also checks link targets and the installation registration. `-RunApplicationSmoke` then runs the separate legacy readback on installed B with its own synthetic process profile. Keep the NSIS checks and the readback evidence together.

## Publish after approval

1. Verify the candidate commit and its tag. Prepare a GitHub release draft for that exact tag and mark Windows betas as pre-releases so the beta updater can discover them.
2. Attach the exact qualified EXE, SHA-256 checksum file and release manifest before publishing. Verify the source revision, release notes, asset names and hashes while the release is still a draft. Release immutability locks the tag and assets after publication for releases covered by the repository setting.
3. After explicit approval, publish manually. Check the beta in the public update feed and download the installer anonymously. Compare its SHA-256 with the qualified file, then update the README's links to the installer and source tag. The direct installer URL is `https://github.com/0xinmarket/OptionMesh/releases/download/v<version>/OptionMesh-Windows-x64.exe`.
4. Before a stable release, qualify migration from the current beta. The beta channel currently discovers pre-releases only.

If a published release needs to be withdrawn, preserve the local user data and ship a fix with a higher version.
