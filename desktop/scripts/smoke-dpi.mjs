import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const desktopRoot = path.resolve(import.meta.dirname, '..')
const artifactRoot = path.resolve(desktopRoot, 'artifacts', 'dpi-smoke', new Date().toISOString().replace(/[:.]/g, '-'))
const scales = [1, 1.25, 1.5]

fs.mkdirSync(artifactRoot, { recursive: true })

for (const scale of scales) {
  await new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [path.join(desktopRoot, 'scripts', 'smoke-electron.mjs')], {
      cwd: desktopRoot,
      env: {
        ...process.env,
        OPTIONMESH_SMOKE_SCALE_FACTOR: String(scale),
        OPTIONMESH_SMOKE_ARTIFACTS: path.join(artifactRoot, `scale-${String(scale).replace('.', '-')}`),
        OPTIONMESH_SMOKE_USER_DATA: path.join(
          os.tmpdir(),
          'optionmesh-dpi-smoke',
          path.basename(artifactRoot),
          `scale-${String(scale).replace('.', '-')}`
        )
      },
      stdio: 'inherit',
      windowsHide: true
    })
    child.once('error', reject)
    child.once('exit', (code) => {
      if (code === 0) resolve()
      else reject(new Error(`Electron DPI smoke failed at ${scale * 100}% with exit code ${code}`))
    })
  })
}

console.log(JSON.stringify({ ok: true, scales, artifactRoot }))
