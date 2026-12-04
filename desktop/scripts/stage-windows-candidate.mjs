import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'

export async function validateWindowsCandidate(directory, expectedCommit, channel = 'diagnostic') {
  if (!/^[a-f0-9]{40}$/.test(expectedCommit)) throw new Error('Expected an immutable source commit')
  if (channel !== 'diagnostic' && channel !== 'beta') throw new Error('Unsupported candidate channel')
  const isBeta = channel === 'beta'
  const root = fs.realpathSync(directory)
  const manifestPath = path.join(root, 'release-manifest.json')
  if (fs.lstatSync(manifestPath).isSymbolicLink() || fs.statSync(manifestPath).size > 64_000) throw new Error('Invalid manifest file')
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'))
  const keys = (value, allowed) => value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).every((key) => allowed.includes(key))
  const sha = (value) => typeof value === 'string' && /^[a-f0-9]{64}$/i.test(value)
  const count = (value) => Number.isSafeInteger(value) && value >= 0
  if (!keys(manifest, ['version', 'tag', 'channel', 'commit', 'sourceTree', 'workingTreeClean', 'platform', 'diagnosticUnsigned', 'updatesEnabled', 'signed', 'signing', 'installer', 'bytes', 'sha256', 'cacheSeed', 'engine', 'distribution', 'inputs', 'builtAtUtc']) ||
      manifest.tag !== (isBeta ? `v${manifest.version}` : null) || manifest.channel !== channel ||
      !/^[a-f0-9]{40}$/.test(manifest.sourceTree) || !Number.isFinite(Date.parse(manifest.builtAtUtc)) ||
      !keys(manifest.signing, ['status', 'subject', 'thumbprint', 'timestamped']) || manifest.signing.status !== 'NotSigned' || manifest.signing.subject !== null || manifest.signing.thumbprint !== null || manifest.signing.timestamped !== false ||
      !keys(manifest.engine, ['executableSha256', 'preparedManifestSha256']) || !sha(manifest.engine.executableSha256) || !(manifest.engine.preparedManifestSha256 === null || sha(manifest.engine.preparedManifestSha256)) ||
      !keys(manifest.cacheSeed, ['fileCount', 'bytes', 'manifestSha256']) || !count(manifest.cacheSeed.fileCount) || !count(manifest.cacheSeed.bytes) || manifest.cacheSeed.bytes > 150 * 1024 ** 2 || !sha(manifest.cacheSeed.manifestSha256) ||
      !keys(manifest.distribution, ['fileCount', 'manifestSha256']) || !count(manifest.distribution.fileCount) || !sha(manifest.distribution.manifestSha256) ||
      !keys(manifest.inputs, ['frontendPackageLockSha256', 'desktopPackageLockSha256', 'runtimeRequirementsSha256', 'buildRequirementsSha256', 'windowsRequirementsLockSha256']) || Object.keys(manifest.inputs).length !== 5 || !Object.values(manifest.inputs).every(sha)) {
    throw new Error('Unexpected or sensitive manifest fields')
  }
  if (!/^\d+\.\d+\.\d+(?:-[\w.-]+)?$/.test(manifest.version) || manifest.commit !== expectedCommit ||
      manifest.platform !== 'windows-x64' || manifest.workingTreeClean !== true || manifest.diagnosticUnsigned !== !isBeta ||
      manifest.signed !== false || manifest.updatesEnabled !== isBeta || manifest.cacheSeed.fileCount !== 0 || manifest.cacheSeed.bytes !== 0 ||
      !/^[a-f0-9]{64}$/i.test(manifest.sha256) ||
      (isBeta && (!/^\d+\.\d+\.\d+$/.test(manifest.version) || manifest.engine.preparedManifestSha256 !== null))) {
    throw new Error('Candidate does not match the requested release channel')
  }
  const expectedInstaller = isBeta ? 'OptionMesh-Windows-x64.exe' : `OptionMesh-Terminal-${manifest.version}-Windows-x64-DIAGNOSTIC-UNSIGNED.exe`
  if (manifest.installer !== expectedInstaller) throw new Error('Unexpected installer filename')
  const files = [manifest.installer, `${manifest.installer}.sha256`, 'release-manifest.json'].map((name) => path.join(root, name))
  for (const file of files) {
    if (fs.lstatSync(file).isSymbolicLink() || !fs.statSync(file).isFile() || fs.realpathSync(file) !== file) throw new Error('Candidate file escapes its output directory')
  }
  if (fs.statSync(files[0]).size !== manifest.bytes || manifest.bytes <= 0 || manifest.bytes >= 2 * 1024 ** 3) throw new Error('Installer size mismatch')
  const hash = createHash('sha256')
  for await (const chunk of fs.createReadStream(files[0])) hash.update(chunk)
  if (hash.digest('hex') !== manifest.sha256.toLowerCase()) throw new Error('Installer checksum mismatch')
  if (fs.readFileSync(files[1], 'utf8').trim().toLowerCase() !== `${manifest.sha256} *${manifest.installer}`.toLowerCase()) throw new Error('Checksum sidecar mismatch')
  return { manifest, files }
}

async function main() {
  const [directory, commit, channel] = process.argv.slice(2)
  const { files } = await validateWindowsCandidate(directory, commit, channel)
  console.log(JSON.stringify({ verified: true, commit, files: files.map((file) => path.basename(file)) }))
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await main()
