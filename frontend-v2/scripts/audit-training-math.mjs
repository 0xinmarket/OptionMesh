import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import katex from 'katex'
import { unified } from 'unified'
import remarkMath from 'remark-math'
import remarkParse from 'remark-parse'

const contentRoot = path.resolve('src/training/content')
const markdownFiles = []

function collectMarkdownFiles(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const target = path.join(directory, entry.name)
    if (entry.isDirectory()) collectMarkdownFiles(target)
    else if (entry.isFile() && entry.name.endsWith('.md')) markdownFiles.push(target)
  }
}

function extractMath(source, file) {
  const expressions = []
  const tree = unified().use(remarkParse).use(remarkMath).parse(source)

  function visit(node) {
    if (node.type === 'math' || node.type === 'inlineMath') {
      expressions.push({
        file,
        line: node.position?.start.line ?? 1,
        display: node.type === 'math',
        value: node.value.trim(),
      })
    }
    if (Array.isArray(node.children)) {
      for (const child of node.children) visit(child)
    }
  }
  visit(tree)
  return expressions
}

if (!fs.existsSync(contentRoot)) {
  console.error(`Training content directory not found: ${contentRoot}`)
  process.exit(1)
}

collectMarkdownFiles(contentRoot)
markdownFiles.sort()

const expressions = markdownFiles.flatMap((file) => extractMath(fs.readFileSync(file, 'utf8'), file))
const errors = []
const warnings = []

for (const expression of expressions) {
  const label = `${path.relative(process.cwd(), expression.file)}:${expression.line}`
  if (expression.error) {
    errors.push(`${label}: ${expression.error}`)
    continue
  }
  if (!expression.value) {
    errors.push(`${label}: empty math expression`)
    continue
  }

  try {
    katex.renderToString(expression.value, {
      displayMode: expression.display,
      output: 'htmlAndMathml',
      strict: 'error',
      throwOnError: true,
      trust: false,
    })
  } catch (error) {
    errors.push(`${label}: ${error instanceof Error ? error.message : String(error)} :: ${expression.value}`)
  }

  if (/\\(?:dfrac|tfrac)\b/.test(expression.value)) warnings.push(`${label}: use \\frac for consistent course notation :: ${expression.value}`)
  if (/\\frac(?:12|1n)\b/.test(expression.value)) warnings.push(`${label}: use explicit numerator and denominator braces :: ${expression.value}`)
  // Keep flagging decimal commas in English prose while accepting the
  // canonical second argument in max(value,0). Thousands separators should
  // use LaTeX thin spaces (for example 70\,000).
  if (/(?<!\\)\d+,(?!0(?:\)|\]))(?!\d{3}(?:\D|$))\d+/.test(expression.value)) {
    warnings.push(`${label}: decimal comma remains in the English mathematical notation :: ${expression.value}`)
  }
  if (/\\(?:text|mathrm)\{[^}]*(?:par|unitaire|facteurs|secondes|Exposition|Flux)[^}]*\}/i.test(expression.value)) {
    warnings.push(`${label}: untranslated wording remains inside math :: ${expression.value}`)
  }
  if (expression.display && expression.value.length > 110 && !/\\begin\{(?:aligned|gathered|cases|array)\}/.test(expression.value)) {
    warnings.push(`${label}: long display formula needs an explicit multiline layout :: ${expression.value}`)
  }
}

const inlineCount = expressions.filter((expression) => !expression.display).length
const displayCount = expressions.filter((expression) => expression.display).length

console.log(`Training math audit: ${markdownFiles.length} files, ${expressions.length} expressions (${displayCount} display, ${inlineCount} inline).`)
if (warnings.length) {
  console.log(`Warnings requiring review: ${warnings.length}`)
  for (const warning of warnings) console.log(`- ${warning}`)
}
if (errors.length) {
  console.error(`Math rendering errors: ${errors.length}`)
  for (const error of errors) console.error(`- ${error}`)
  process.exit(1)
}

if (warnings.length) process.exit(1)

console.log('All training expressions render successfully with strict KaTeX parsing and MathML output.')
