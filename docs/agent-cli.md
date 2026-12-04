# OptionMesh for local agents

Install **OptionMesh-Windows-x64.exe**, then open **OptionMesh Terminal**. The Windows application and its command-line reader share one installation and the same running engine. The client uses the signed-in Windows account. No development Python, API token, additional package, or PATH change is needed.

## Start in a new PowerShell

Resolve the installed application from its Start menu shortcut. This also works when the installer uses a custom directory.

```powershell
$programs = [Environment]::GetFolderPath('Programs')
$link = Join-Path $programs 'OptionMesh Terminal.lnk'
$desktopExe = (New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath
$cli = Join-Path (Split-Path -Parent $desktopExe) 'resources\engine\optionmesh.exe'

& $cli --help
& $cli capabilities
& $cli status
```

For a portable test of an unpacked build, set `$cli` to its `resources\engine\optionmesh.exe`. The client checks the discovery record in the terminal's profile under `%APPDATA%`. It recognizes both the product directory `OptionMesh Terminal` and the package directory `optionmesh-desktop`. If both have discovery records, select the intended profile explicitly. If that terminal was started with a dedicated `--user-data-dir`, set the process environment variable `OPTIONMESH_CLI_PROFILE` to the same **profile directory** in this shell. Help and capabilities work with the terminal closed.

## Market reads

```powershell
& $cli sources
& $cli catalog --limit 20 --offset 0
& $cli live-flow --help
& $cli live-flow --symbol BTC --venue deribit --days 1 --limit 50
& $cli option-chain --symbol ETH --mode RAW --venue deribit --limit 10
& $cli option-chain --symbol BTC --mode AGGREGATED --limit 10
& $cli volatility-index --symbol BTC --target-days 30 --mode AGGREGATED
```

`capabilities` describes the client interface, with parameter types, defaults, required flags, choices and numeric bounds. `status.data.capabilities` lists the features the connected engine actually reports. Use `sources.data.venues` to find venue identifiers and check `enabled`, `state` and connector capabilities before selecting a venue.

Live Flow reads observed RAW prints. Continue using the same filters and the opaque cursor only when the engine reports another page.

```powershell
$flow = & $cli live-flow --symbol BTC --limit 50 | ConvertFrom-Json
if ($LASTEXITCODE -eq 0 -and $flow.data.has_more -and $flow.data.next_cursor) {
    & $cli live-flow --symbol BTC --limit 50 --cursor $flow.data.next_cursor
}
```

Option Chain and Volatility Index default to AGGREGATED. With RAW, repeat `--venue` to select multiple venues. The index reads the engine's recorded history with a one-day display window. For catalog and chain, `data.page.next_offset` continues a page within the current engine snapshot. The engine can publish a new snapshot between calls. Output paging limits the number of rows printed. The client reads a bounded snapshot from the engine before selecting those rows.

## Interpret the result

Every command except text help writes one JSON object to stdout. The envelope contains `schema_version` (currently `1`), `ok`, `command`, `request`, `data` and `error`. Read `ok` and the process exit code first. On error, `data` is null and `error` contains a stable `code`, an English `message` and a nullable `http_status`. Unknown input may leave `command` null. Engine data fields may grow with the API revision.

| Command | Fields to inspect |
| --- | --- |
| status | `service_state`, `transport_state`, `venue_states`, `last_tape_observation_at`, `observation_age_seconds` |
| sources | Per-venue `enabled`, `state`, `last_success_at`, `age_seconds`, `capabilities` |
| catalog | `instruments`, `coverage`, `venues`, `failures`, `state`, `updated_at` |
| live-flow | `trades`, `scope`, `meta`, `trade_sources` when supplied, `freshness`, `last_event_at`, `feed_age_seconds`, `window.complete` |
| option-chain | `records` as named fields, engine `scope`, `meta` and timestamps, requested `mode` in the envelope |
| volatility-index | `current`, `quality`, `selected_venues`, `meta.index_coverage`, `by_venue`, `data_age_seconds`, `updating` |

A successful read may return stale, partial, synchronizing or unavailable data. Preserve JSON null, an absent field, a measured zero, and an empty collection as separate cases. A cold read can return an empty trade page with unknown totals. Trade age and feed age have separate meanings. Check the per-view coverage and timestamps before treating a value as current. An unavailable catalog can also arrive as an engine HTTP error. The client never manufactures prices or prints.

| Exit | Agent action |
| --- | --- |
| 0 | Read the snapshot and its quality fields. |
| 2 | Correct the command or filters. See command help. HTTP 400 or 422 means the engine rejected the query. |
| 3 | Open the terminal for this profile, wait for the engine, then retry. |
| 4 | Verify the profile and Windows account. Restart the terminal to renew local authorization. |
| 5 | Inspect `http_status`. Retry a transient engine error after a delay. |
| 6 | Check the engine/client version and the response size. The client accepts JSON objects up to 64 MiB. |
| 7 | Retry the timed-out read after synchronization. |

## Local access

The engine publishes a per-launch, read-only key protected with Windows current-user DPAPI. The client signs a fixed GET target, connects directly to IPv4 loopback, and checks the engine's response proof. The engine accepts this authority only for the documented public market routes. The desktop launch secret stays with Electron and its engine. Keep the profile under the account's normal private directory. Installation, upgrade and removal manage the CLI inside the application directory.

## From source and Windows verification

From the checkout root, `python -m app.agent_cli capabilities` runs the same client with Python 3.12. To read markets it needs the running Windows engine from this revision. The standard desktop build freezes `optionmesh.exe` and `optionmesh-engine.exe` into one shared runtime and packages both with NSIS. The [Windows build procedure](../WINDOWS_RELEASE.md) describes the build toolchain.

To verify a built package from the checkout, pass the extracted engine from that same package:

```powershell
node desktop/scripts/smoke-engine.mjs "C:\path\to\win-unpacked\resources\engine\optionmesh-engine.exe" --cli
```

The smoke test creates a fresh disposable profile, loads one synthetic retained catalog row, directs upstream proxy traffic to a closed local port, and invokes the frozen reader against the actual engine. It checks both market scopes, null and zero, an invalid cursor, and a stopped engine. A separate packaged GUI smoke checks that the renderer and CLI read the same isolated engine. The local protocol design follows the real-backend and discoverability principles in the [CLI-Anything harness](https://github.com/HKUDS/CLI-Anything/blob/main/cli-anything-plugin/HARNESS.md).
