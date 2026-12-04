---
name: optionmesh-cli
description: Read local market data and engine diagnostics from the installed OptionMesh Windows terminal with its read-only CLI. Use for checking source coverage, trade flow, option quotes, or the Volatility Index.
---

# Read data from OptionMesh

1. **Find the installed client.** Follow [Start in a new PowerShell](../../../docs/agent-cli.md#start-in-a-new-powershell). Resolve the target of `OptionMesh Terminal.lnk` in the current user's Start menu and locate `resources\engine\optionmesh.exe` beside the terminal executable. Use the signed-in Windows account. Set `OPTIONMESH_CLI_PROFILE` in this shell only for a profile explicitly selected for the task. Ask which profile to use if more than one can serve the request.
2. **Discover and check.** Run `& $cli capabilities` for valid commands, filters, and limits. It works with the terminal closed. For a market read, run `& $cli status` and `& $cli sources` against the running terminal. Inspect the reported engine capabilities and venue availability.
3. **Read the requested scope.** Use the smallest page that answers the request. Match the requested underlying, mode, venues, and time window. Venue selection requires `RAW`. Live Option Flow returns `RAW` trades. Reuse an opaque cursor only when the response reports another page, with the original filters.

For example, read up to five BTC chain rows from Deribit.

```powershell
$chain = & $cli option-chain --symbol BTC --mode RAW --venue deribit --limit 5 | ConvertFrom-Json
$exitCode = $LASTEXITCODE
```

Check the exit code and `ok` before using `data`. Report the returned scope, observation timestamps, freshness, and coverage. A successful response may be retained, incomplete, or empty. Preserve four distinct cases in the result: an omitted field, JSON null, a measured zero, and an empty collection. Use the [CLI guide](../../../docs/agent-cli.md#interpret-the-result) for command-specific quality fields and exit codes.

On exit code `3`, tell the user to open OptionMesh Terminal under the intended profile and wait for startup. On exit code `4`, confirm the Windows account and selected profile. If the account and profile are correct, tell the user that relaunching the terminal renews local authorization. Retry the original read once after the prerequisite is restored, then report any remaining failure.

Use the local CLI's read-only commands. Keep credentials and profile discovery records out of the conversation and outputs.
