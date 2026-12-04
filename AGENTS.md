# OptionMesh repository guide

## Repository map

- [app/](app/) contains the Python engine, market data and analytics, the local API, and the CLI entry point in [app/agent_cli.py](app/agent_cli.py).
- [frontend-v2/](frontend-v2/) contains the React interface, charts, and Academy renderer.
- [desktop/](desktop/) contains Electron, the local engine lifecycle, the Windows installer, and update handling.
- [packaging/](packaging/) contains the frozen Python engine and Windows build inputs.

## Build and test

Set up the locked Windows build environment using [Build from source](README.md#build-from-source). Run Node commands from the repository root in PowerShell.

| Area | Existing checks |
| --- | --- |
| Python engine | Run `python -m pytest` on the affected modules under `tests/`. For CLI changes, use `python -m pytest tests/test_agent_cli.py`. |
| Frontend | Run `npm.cmd --prefix frontend-v2 run lint`, `npm.cmd --prefix frontend-v2 run typecheck`, and `npm.cmd --prefix frontend-v2 test`. |
| Desktop | Run `npm.cmd --prefix desktop run validate` with the build environment described in the README. |

Follow [Windows build and acceptance](WINDOWS_RELEASE.md) for installer and release work. Publishing a release requires explicit authorization.

## Review invariants

- Preserve financial formulas, units, and source provenance unless the task explicitly changes them. Treat USD, USDT, and USDC at parity under the existing product convention. Preserve the difference between missing values and measured zero.
- Keep source timestamps and coverage intact from ingestion to display. Use the actual age of the observation when reporting freshness.
- Keep chart markers and tooltip values on the same x-coordinate. Show `—` when a series has no value there.
- Use disposable profiles and storage for integration tests. Set `OPTIONMESH_DATA_ROOT`, `OPTIONMESH_CACHE_ROOT`, `OPTIONMESH_CONFIG_ROOT`, and `OPTIONMESH_LOG_ROOT` before importing or launching the engine. Keep personal profiles, Academy notes and progress, and credentials out of fixtures and diagnostics.

## Use the installed terminal

Use the [OptionMesh CLI skill](.agents/skills/optionmesh-cli/SKILL.md) for read-only access to the installed terminal. In Claude Code, ask it to open that file and follow the workflow. The [CLI guide](docs/agent-cli.md) documents setup, commands, and response fields.
