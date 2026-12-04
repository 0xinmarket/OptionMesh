import fs from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const frontendRoot = path.resolve(scriptDir, '..')
const repoRoot = path.resolve(frontendRoot, '..')
const publicRoot = path.join(frontendRoot, 'public', 'training', 'revision-sheets')
const pdfOutputRoot = path.join(repoRoot, 'output', 'pdf', 'training-revision-sheets')
const expectedCount = 25

function expectedStem(sheet) {
  return `optionmesh-revision-${sheet.courseId}-chapter-${String(sheet.chapterNumber).padStart(2, '0')}`
}

async function exists(filePath) {
  try {
    await fs.access(filePath)
    return true
  } catch {
    return false
  }
}

async function assertPdf(filePath) {
  const file = await fs.open(filePath, 'r')
  try {
    const buffer = Buffer.alloc(5)
    await file.read(buffer, 0, 5, 0)
    if (buffer.toString('utf8') !== '%PDF-') throw new Error(`${filePath} is not a PDF file`)
  } finally {
    await file.close()
  }
  const stats = await fs.stat(filePath)
  if (stats.size < 25_000) throw new Error(`${filePath} is unexpectedly small`)
}

async function main() {
  const manifestPath = path.join(publicRoot, 'manifest.json')
  if (!await exists(manifestPath)) throw new Error('Revision sheet manifest is missing. Run npm run training:revision:build.')
  const manifest = JSON.parse(await fs.readFile(manifestPath, 'utf8'))
  if (!Array.isArray(manifest.sheets)) throw new Error('Revision sheet manifest has no sheets array')
  if (manifest.sheets.length !== expectedCount) throw new Error(`Expected ${expectedCount} revision sheets, found ${manifest.sheets.length}`)

  const seen = new Set()
  for (const sheet of manifest.sheets) {
    const stem = expectedStem(sheet)
    if (sheet.stem !== stem) throw new Error(`Unexpected stem for ${sheet.courseId} part ${sheet.partId}: ${sheet.stem}`)
    if (seen.has(stem)) throw new Error(`Duplicate revision sheet stem: ${stem}`)
    seen.add(stem)
    if (sheet.pdfUrl !== `/training/revision-sheets/${stem}.pdf`) throw new Error(`Unexpected PDF URL for ${stem}`)
    if (sheet.markdownUrl !== `/training/revision-sheets/${stem}.md`) throw new Error(`Unexpected Markdown URL for ${stem}`)

    const mdPath = path.join(publicRoot, `${stem}.md`)
    const publicPdfPath = path.join(publicRoot, `${stem}.pdf`)
    const outputPdfPath = path.join(pdfOutputRoot, `${stem}.pdf`)
    const markdown = await fs.readFile(mdPath, 'utf8')
    const chapterNumber = Number(sheet.partId) + 1
    if (sheet.chapterNumber !== chapterNumber) throw new Error(`${stem} has an unexpected chapter number`)
    const expectedPageCount = sheet.formulaCount > 0 ? 5 : 4
    if (sheet.pageCount !== expectedPageCount) throw new Error(`${stem} must use the validated ${expectedPageCount}-page template`)
    if (sheet.sheetStyle !== 'academic') throw new Error(`${stem} must use the academic template`)
    if (!['list', 'grid'].includes(sheet.formulaLayout)) throw new Error(`${stem} has an invalid formula layout`)
    if (sheet.templateVersion !== 3) throw new Error(`${stem} has an unexpected template version`)
    if (!markdown.startsWith(`# ${sheet.courseTitle} - Chapter ${chapterNumber}:`)) throw new Error(`${mdPath} has an unexpected title`)
    if (!/theory-only/i.test(markdown)) throw new Error(`${mdPath} is missing the theory-only disclosure`)
    for (const heading of ['## Course essentials', '## Formula deck', '## Common misconceptions', '## Structured revision notes', '## One-page revision summary']) {
      if (!markdown.includes(heading)) throw new Error(`${mdPath} is missing ${heading}`)
    }
    if (/## Quick self-check/i.test(markdown)) throw new Error(`${mdPath} still contains the removed self-check section`)
    await assertPdf(publicPdfPath)
    await assertPdf(outputPdfPath)
  }

  console.log(`Validated ${manifest.sheets.length} training revision sheets`)
}

await main()
