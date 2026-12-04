import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { createHash } from 'node:crypto'
import { validateWindowsCandidate } from '../scripts/stage-windows-candidate.mjs'
import { createRequire } from 'node:module'

test('stages only the three verified diagnostic files and rejects corrupted or unsafe candidates', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'optionmesh-candidate-test-'))
  try {
    const commit = 'a'.repeat(40)
    const installer = 'OptionMesh-Terminal-0.1.2-Windows-x64-DIAGNOSTIC-UNSIGNED.exe'
    const payload = Buffer.from('SYNTHETIC INSTALLER — NEVER EXECUTED')
    const sha256 = createHash('sha256').update(payload).digest('hex')
    const manifest = { version: '0.1.2', tag: null, channel: 'diagnostic', commit, sourceTree: commit, platform: 'windows-x64', workingTreeClean: true, diagnosticUnsigned: true, signed: false, updatesEnabled: false, installer, bytes: payload.length, sha256,
      signing: { status: 'NotSigned', subject: null, thumbprint: null, timestamped: false },
      engine: { executableSha256: sha256, preparedManifestSha256: null },
      cacheSeed: { fileCount: 0, bytes: 0, manifestSha256: sha256 },
      distribution: { fileCount: 1, manifestSha256: sha256 },
      inputs: { frontendPackageLockSha256: sha256, desktopPackageLockSha256: sha256, runtimeRequirementsSha256: sha256, buildRequirementsSha256: sha256, windowsRequirementsLockSha256: sha256 }, builtAtUtc: '2026-11-06T12:00:00Z' }
    const save = (value) => fs.writeFileSync(path.join(root, 'release-manifest.json'), JSON.stringify(value))
    fs.writeFileSync(path.join(root, installer), payload)
    fs.writeFileSync(path.join(root, `${installer}.sha256`), `${sha256} *${installer}\n`)
    fs.writeFileSync(path.join(root, 'private-profile.json'), 'MUST NEVER BE INCLUDED')
    save(manifest)
    assert.deepEqual((await validateWindowsCandidate(root, commit)).files.map((file) => path.basename(file)), [installer, `${installer}.sha256`, 'release-manifest.json'])
    for (const change of [{ activationToken: 'MUST NOT LEAK' }, { updatesEnabled: true }, { signed: true }, { licenseEndpointOrigin: 'https://private.invalid' }, { installer: '../private-profile.json' }, { sha256: '0'.repeat(64) }, { commit: 'b'.repeat(40) }]) {
      save({ ...manifest, ...change })
      await assert.rejects(validateWindowsCandidate(root, commit))
    }
    const betaName = 'OptionMesh-Windows-x64.exe'
    const beta = { ...manifest, channel: 'beta', tag: 'v0.1.2', installer: betaName, diagnosticUnsigned: false, updatesEnabled: true }
    fs.writeFileSync(path.join(root, betaName), payload)
    fs.writeFileSync(path.join(root, `${betaName}.sha256`), `${sha256} *${betaName}\n`)
    save(beta)
    await assert.rejects(validateWindowsCandidate(root, commit))
    assert.deepEqual((await validateWindowsCandidate(root, commit, 'beta')).files.map((file) => path.basename(file)),
      [betaName, `${betaName}.sha256`, 'release-manifest.json'])
    for (const change of [{ tag: 'v0.1.3' }, { updatesEnabled: false }, { diagnosticUnsigned: true }, { signed: true }]) {
      save({ ...beta, ...change })
      await assert.rejects(validateWindowsCandidate(root, commit, 'beta'))
    }
    save(manifest)
    fs.writeFileSync(path.join(root, installer), 'corrupted')
    await assert.rejects(validateWindowsCandidate(root, commit), /size mismatch/)
  } finally { fs.rmSync(root, { recursive: true, force: true }) }
})

test('workflow is manual-only, read-only by default, and uses immutable official actions', () => {
  const require = createRequire(import.meta.url)
  const workflow = require('js-yaml').load(fs.readFileSync(new URL('../../.github/workflows/prepare-windows-candidate.yml', import.meta.url), 'utf8'))
  assert.equal(workflow.on, 'workflow_dispatch')
  assert.deepEqual(workflow.permissions, { contents: 'read' })
  assert.equal(workflow.concurrency['cancel-in-progress'], false)
  for (const step of workflow.jobs.prepare.steps) {
    if (step.uses) assert.match(step.uses, /^actions\/[a-z-]+@[a-f0-9]{40}$/)
    if (step.run) assert.doesNotMatch(step.run, /--publish\s+always|release\s+edit|--draft=false|--clobber/)
  }
  assert.ok(workflow.jobs.prepare.steps.some((step) => step.uses?.includes('upload-artifact') && step.if === 'github.event.repository.private'))
  assert.match(workflow.jobs.prepare.steps[0].run, /RUNNER_TEMP/)
  assert.match(workflow.jobs.prepare.steps[0].run, /GITHUB_ENV/)
  const steps = workflow.jobs.prepare.steps
  const dependencies = steps.find((step) => step.name === 'Install locked build dependencies')
  const build = steps.find((step) => step.name === 'Build locked diagnostic with the existing full pipeline')
  assert.match(dependencies?.run ?? '', /-m venv packaging\/windows\/\.venv-build/)
  assert.match(build?.run ?? '', /\.venv-build\/Scripts\/python\.exe/)
  const verify = steps.findIndex((step) => step.run?.includes('stage-windows-candidate.mjs'))
  const install = steps.findIndex((step) => step.run?.includes('smoke-installer.ps1'))
  const upload = steps.findIndex((step) => step.uses?.includes('upload-artifact'))
  assert.ok(verify >= 0 && verify < install && install < upload)
  assert.match(steps[install].run, /-RunApplicationSmoke/)
})

test('release input hashes use canonical LF independently of the Windows checkout', () => {
  const repo = new URL('../../', import.meta.url)
  const inventory = JSON.parse(fs.readFileSync(new URL('docs/distribution/notices/inventory.json', repo), 'utf8'))
  const attributes = fs.readFileSync(new URL('.gitattributes', repo), 'utf8')
  for (const [name, expected] of Object.entries(inventory.inputs)) {
    assert.ok(attributes.includes(`${name} text eol=lf`))
    const bytes = fs.readFileSync(new URL(name, repo))
    assert.ok(!bytes.includes(Buffer.from('\r\n')))
    assert.equal(createHash('sha256').update(bytes).digest('hex'), expected)
  }
})
