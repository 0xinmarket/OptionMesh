import { copyFile, mkdir, writeFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const scriptDirectory = dirname(fileURLToPath(import.meta.url))
const projectRoot = resolve(scriptDirectory, '..', '..')
const sourceDirectory = resolve(projectRoot, 'docs', 'training', 'en-US')
const targetDirectory = resolve(projectRoot, 'frontend-v2', 'src', 'training', 'content')

const courses = {
  optionmesh: [0, 1, 2, 3, 4, 5, 6, 7, 8, 10].map((index) => `OPTIONMESH_PART_${String(index).padStart(2, '0')}_FULL.md`),
  options: Array.from({ length: 15 }, (_, index) => `OPTIONS_PART_${String(index).padStart(2, '0')}_FULL.md`),
}

await mkdir(targetDirectory, { recursive: true })

const manifest = []
for (const [courseId, filenames] of Object.entries(courses)) {
  const courseDirectory = resolve(targetDirectory, courseId)
  await mkdir(courseDirectory, { recursive: true })
  for (const filename of filenames) {
    await copyFile(resolve(sourceDirectory, filename), resolve(courseDirectory, filename))
    manifest.push({ courseId, filename })
  }
}

await writeFile(
  resolve(targetDirectory, 'manifest.json'),
    `${JSON.stringify({ generatedFrom: 'docs/training/en-US', locale: 'en-US', files: manifest }, null, 2)}\n`,
  'utf8',
)

console.log(`Synchronized ${manifest.length} English training content files from docs/training/en-US.`)
