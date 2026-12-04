import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const distRoot = path.resolve(projectRoot, 'dist')

if (distRoot !== path.join(projectRoot, 'dist')) {
  throw new Error(`Refusing to clean unexpected dist path: ${distRoot}`)
}

fs.rmSync(distRoot, { recursive: true, force: true })
