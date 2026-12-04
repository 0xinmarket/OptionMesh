import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import path from 'node:path'
import { promisify } from 'node:util'

const exec = promisify(execFile)

export async function verifyAgentReads(cli, profile, secret, { stopped = false } = {}) {
  const env = { ...process.env, OPTIONMESH_CLI_PROFILE: profile }
  delete env.OPTIONMESH_DESKTOP_SECRET
  // The PowerShell process sees only the exe path, never a launch capability.
  const powershell = path.join(process.env.SystemRoot, 'System32/WindowsPowerShell/v1.0/powershell.exe')
  const run = async (args, { code = 0, shell = false, text = false } = {}) => {
    const options = { env, encoding: 'utf8', windowsHide: true, timeout: 75000, maxBuffer: 8 * 1024 ** 2 }
    let result, status = 0
    try {
      const shellEnv = { ...env, APPDATA: path.dirname(profile), OPTIONMESH_TEST_CLI: cli }
      delete shellEnv.OPTIONMESH_CLI_PROFILE
      result = shell
        ? await exec(powershell, ['-NoProfile', '-NonInteractive', '-Command',
          '& $env:OPTIONMESH_TEST_CLI status; exit $LASTEXITCODE'], { ...options, env: shellEnv })
        : await exec(cli, args, options)
    } catch (error) {
      if (typeof error.code !== 'number' || error.killed) throw error
      status = error.code
      result = error
    }
    assert.ok(!(result.stdout + result.stderr).includes(secret), 'A launch secret appeared in CLI output')
    assert.equal(status, code, args.join(' ') + ' ' + result.stdout.slice(0, 300))
    assert.equal(result.stderr, '')
    if (text) return result.stdout
    const response = JSON.parse(result.stdout)
    assert.equal(response.schema_version, 1)
    assert.equal(response.ok, code === 0)
    if (response.ok) assert.equal(response.error, null)
    else assert.equal(response.data, null)
    return response
  }
  if (stopped) {
    assert.equal((await run(['status'], { code: 3 })).error.code, 'engine_unavailable')
    console.log('CLI verified the stopped-engine error for the disposable profile.')
    return
  }
  assert.match(await run(['--help'], { text: true }), /capabilities/)
  assert.match(await run(['live-flow', '--help'], { text: true }), /--cursor/)
  const caps = (await run(['capabilities'])).data
  assert.ok(caps.commands['option-chain'].parameters['--symbol'].required)
  assert.ok(caps.data_states.includes('SYNCHRONIZING'))
  const status = (await run(['status'], { shell: true })).data
  assert.ok(Number.isInteger(status.api_revision))
  assert.ok(!('session_id' in status))
  const sources = (await run(['sources'])).data
  assert.ok(sources.venues.some(v => v.exchange === 'deribit' && 'age_seconds' in v))
  const catalog = (await run(['catalog', '--limit', '10'])).data
  const retained = catalog.instruments.find(row => row.instrument === 'AGENTFIXTURE-30DEC30-100-C')
  assert.ok(retained, 'The frozen engine did not return the retained test instrument')
  assert.equal(retained.underlying_price, 0)
  assert.equal(retained.settlement_currency, null)
  assert.ok(catalog.coverage.AGENTFIXTURE.includes('deribit'))
  const flow = (await run(['live-flow', '--symbol', 'BTC', '--venue', 'deribit', '--limit', '50'])).data
  assert.ok(Array.isArray(flow.trades))
  assert.ok('next_cursor' in flow && 'freshness' in flow && 'meta' in flow)
  for (const [mode, venues] of [['AGGREGATED', []], ['RAW', ['--venue', 'deribit']]]) {
    const chain = (await run(['option-chain', '--symbol', 'BTC', '--mode', mode, ...venues, '--limit', '2'])).data
    assert.ok(Array.isArray(chain.records) && chain.page.returned_rows <= 2)
    assert.ok('meta' in chain)
    const vi = (await run(['volatility-index', '--symbol', 'BTC', '--mode', mode, ...venues])).data
    assert.equal(vi.mode, mode)
    assert.ok('vi30' in vi.current && 'data_age_seconds' in vi)
    if (mode === 'RAW') assert.deepEqual(vi.selected_venues, ['deribit'])
  }
  assert.equal((await run(['option-chain', '--symbol', 'BTC', '--venue', 'deribit'], { code: 2 })).error.http_status, null)
  assert.equal((await run(['live-flow', '--cursor', 'invalid'], { code: 2 })).error.http_status, 400)
  console.log(JSON.stringify({ cli: 'passed', apiRevision: status.api_revision, serviceState: status.service_state,
    venues: sources.venues.length, catalogState: catalog.state, retainedZero: true, retainedNull: true,
    flowRows: flow.trades.length, flowFreshness: flow.freshness, scopes: ['RAW', 'AGGREGATED'] }))
}
