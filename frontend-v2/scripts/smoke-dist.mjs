import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const indexPath = resolve(projectRoot, 'dist', 'index.html')
if (!existsSync(indexPath)) throw new Error('dist/index.html is missing; run the production build first.')

const html = readFileSync(indexPath, 'utf8')
if (!html.includes('id="root"')) throw new Error('The production index does not expose the React root.')

const assets = [...html.matchAll(/(?:src|href)="((?:\.\/|\/)assets\/[^"?#]+)"/g)].map((match) => match[1])
if (!assets.length) throw new Error('The production index does not reference any built assets.')

const missing = assets.filter((asset) => {
  const relativeAsset = asset.startsWith('./') ? asset.slice(2) : asset.slice(1)
  return !existsSync(resolve(projectRoot, 'dist', relativeAsset))
})
if (missing.length) throw new Error(`The production index references missing assets: ${missing.join(', ')}`)

const entryJavaScript = assets.filter((asset) => asset.endsWith('.js'))
const eagerChartBundles = entryJavaScript.filter((asset) => /charts-(?:echarts|highcharts|lightweight|three)/.test(asset))
if (eagerChartBundles.length) {
  throw new Error(`Heavy chart bundles must stay lazy and absent from the entry graph: ${eagerChartBundles.join(', ')}`)
}

const entryJavaScriptBytes = entryJavaScript.reduce((total, asset) => {
  const relativeAsset = asset.startsWith('./') ? asset.slice(2) : asset.slice(1)
  return total + statSync(resolve(projectRoot, 'dist', relativeAsset)).size
}, 0)
const entryJavaScriptBudgetBytes = 450_000
if (entryJavaScriptBytes > entryJavaScriptBudgetBytes) {
  throw new Error(`Entry JavaScript is ${entryJavaScriptBytes} bytes; budget is ${entryJavaScriptBudgetBytes} bytes.`)
}

const distAssetsPath = resolve(projectRoot, 'dist', 'assets')
const echartsBundles = readdirSync(distAssetsPath).filter((asset) => /^charts-echarts-.*\.js$/.test(asset))
if (echartsBundles.length !== 1) {
  throw new Error(`Expected exactly one lazy ECharts bundle; found ${echartsBundles.length}: ${echartsBundles.join(', ')}`)
}

const echartsJavaScriptBytes = statSync(resolve(distAssetsPath, echartsBundles[0])).size
const echartsJavaScriptBudgetBytes = 625_000
if (echartsJavaScriptBytes > echartsJavaScriptBudgetBytes) {
  throw new Error(`Lazy ECharts JavaScript is ${echartsJavaScriptBytes} bytes; budget is ${echartsJavaScriptBudgetBytes} bytes.`)
}

const volatilityModuleBundles = readdirSync(distAssetsPath).filter((asset) => /^VolatilityModule-.*\.js$/.test(asset))
const volatilitySurfaceBundles = readdirSync(distAssetsPath).filter((asset) => /^VolatilitySurface3D-.*\.js$/.test(asset))
if (volatilityModuleBundles.length !== 1 || volatilitySurfaceBundles.length !== 1) {
  throw new Error(
    `Expected separate volatility module and surface bundles; found ` +
    `${volatilityModuleBundles.length} module and ${volatilitySurfaceBundles.length} surface bundles.`,
  )
}

const volatilityModuleSource = readFileSync(resolve(distAssetsPath, volatilityModuleBundles[0]), 'utf8')
const volatilitySurfaceSource = readFileSync(resolve(distAssetsPath, volatilitySurfaceBundles[0]), 'utf8')
if (/\bfrom["']\.\/charts-three-/.test(volatilityModuleSource)) {
  throw new Error('VolatilityModule must not statically import the Three.js bundle.')
}
if (!/\bfrom["']\.\/charts-three-/.test(volatilitySurfaceSource)) {
  throw new Error('The deferred volatility surface bundle must own the Three.js dependency.')
}

const threeBundles = readdirSync(distAssetsPath).filter((asset) => /^charts-three-.*\.js$/.test(asset))
if (threeBundles.length !== 1) {
  throw new Error(`Expected exactly one lazy Three.js bundle; found ${threeBundles.length}: ${threeBundles.join(', ')}`)
}

const threeJavaScriptBytes = statSync(resolve(distAssetsPath, threeBundles[0])).size
const threeJavaScriptBudgetBytes = 590_000
if (threeJavaScriptBytes > threeJavaScriptBudgetBytes) {
  throw new Error(`Lazy Three.js JavaScript is ${threeJavaScriptBytes} bytes; budget is ${threeJavaScriptBudgetBytes} bytes.`)
}

console.log(
  `Production smoke test passed: ${assets.length} entry assets resolved; ` +
  `${entryJavaScriptBytes}/${entryJavaScriptBudgetBytes} entry JavaScript bytes; ` +
  `${echartsJavaScriptBytes}/${echartsJavaScriptBudgetBytes} lazy ECharts bytes; ` +
  `${threeJavaScriptBytes}/${threeJavaScriptBudgetBytes} lazy Three.js bytes.`,
)
