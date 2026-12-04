import { chromium } from 'playwright'
import fs from 'node:fs'
import path from 'node:path'

const source = process.argv[2]
const output = process.argv[3]

if (!source || !output) {
  throw new Error('Usage: node render-svg-icon.mjs <source.svg> <output.png>')
}

const svg = fs.readFileSync(path.resolve(source), 'utf8')
const dataUrl = `data:image/svg+xml;base64,${Buffer.from(svg, 'utf8').toString('base64')}`
const browser = await chromium.launch({ headless: true })
try {
  const context = await browser.newContext({
    viewport: { width: 1024, height: 1024 },
    deviceScaleFactor: 1
  })
  const page = await context.newPage()
  await page.goto(dataUrl, { waitUntil: 'load' })
  await page.screenshot({ path: path.resolve(output), omitBackground: true })
  await context.close()
} finally {
  await browser.close()
}
