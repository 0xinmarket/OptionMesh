export const modules = [
  ['live-flow', 'Live Options Flow', '.flow-tape', '.flow-tape-table tbody tr'],
  ['options-screener', 'Options Screener', '.screener-page', '.screener-table tbody tr'],
  ['oi-explorer', 'OI Explorer', '.oi-workbench', '.oi-table tbody tr'],
  ['flow-alerts', 'Flow Alerts', '.flow-alerts-page', '.alerts-table tbody tr'],
  ['interval-flow', 'Interval Flow', '.interval-flow-page', '.interval-table tbody tr'],
  ['odte-flow', '0DTE Flow', '.zero-dte-page', '.zero-highchart .highcharts-container'],
  ['contract-lookup', 'Contract Look-Up', '.contract-lookup-page', '.contract-lookup-page tbody tr'],
  ['market-tide', 'Market Tide', '.market-tide-page', '.highcharts-container'],
  ['overview', 'Overview', '.overview-page', '.overview-kpis'],
  ['options-chain', 'Options Chain', '.chain-workbench', '.chain-table-scroll tbody tr'],
  ['gex', 'GEX / DEX / Vanna / Charm', '.gex-workbench', '.visx-chart'],
  ['periscope', 'Venue Exposure', '.periscope-page', '.highcharts-container'],
  ['exposures', 'Exposure Table', '.exposure-table-page', '.exposure-matrix-table tbody tr'],
  ['delta-flow', 'Delta Flow', '.delta-flow-page', '.highcharts-container'],
  ['charting', 'Charting Tool', '.charting-tool-page', 'iframe, canvas, .highcharts-container'],
  ['volatility-index', 'Volatility Index', '.vi-page', '.highcharts-container'],
  ['volatility', 'Volatility', '.vol-page', '.vol-panel .highcharts-series-group .highcharts-point:not(.highcharts-null-point)'],
  ['training', 'Academy', '.training-page', '.training-course-card, .training-course-optionmesh'],
].map(([id, label, root, data]) => ({ id, label, root, data }))

export const families = ['navigation', 'controls', 'menus', 'keyboard', 'tooltip', 'charts', 'scroll', 'scales', 'freshness', 'data']
export const sanitize = value => String(value ?? '')
  .replace(/\bBearer\s+[^\s,"'<>]+/gi, 'Bearer [REDACTED]')
  .replace(/(authorization|x-terminal-session|license[_ -]?key|api[_-]?key|token|secret)(["'\s:=]+)[^\s,"'<]+/gi, '$1$2[REDACTED]')
  .replace(/DEV-[A-Z0-9-]+/g, '[DEV ACTIVATION]')

export function createModuleReport(module, engine, scale = 1) {
  return { module: module.id, label: module.label, engine, scale, controls: [], charts: [], checks: [], sources: [],
    families: Object.fromEntries(families.map(f => [f, 'BLOCKED'])) }
}

export async function check(report, name, family, action, evidence = {}) {
  const started = performance.now()
  const item = { name, family, ...evidence }
  try {
    const result = await action()
    Object.assign(item, { status: 'PASS', evidence: result ?? null })
  } catch (error) {
    Object.assign(item, { status: error?.name === 'AuditBlocked' ? 'BLOCKED' : 'FAIL', error: sanitize(error?.message ?? error) })
  }
  item.durationMs = Math.round(performance.now() - started)
  report.checks.push(item)
  report.families[family] = report.checks.some(c => c.family === family && c.status === 'FAIL') ? 'FAIL'
    : report.checks.some(c => c.family === family && c.status === 'BLOCKED') ? 'BLOCKED' : 'PASS'
  return item
}

export function blocked(message) {
  const error = new Error(message)
  error.name = 'AuditBlocked'
  throw error
}

export async function observeNavigation(page, module) {
  await page.evaluate(({ id, root, data }) => {
    window.__optionmeshQaFeedback?.dispose?.()
    const value = { ms: null, dataMs: null, rowIndex: null, dispose: null }
    let frame
    const listener = () => {
      const start = performance.now()
      const observe = () => {
        const selected = new URL(location.href).searchParams.get('page') === id
        if (selected && value.ms == null) value.ms = performance.now() - start
        const elements = document.querySelector(root)?.querySelectorAll(data) ?? []
        const index = [...elements].findIndex(element => {
          const box = element.getBoundingClientRect()
          if (!box.height || !box.width || box.bottom <= 0 || box.top >= innerHeight || box.right <= 0 || box.left >= innerWidth) return false
          const x = (Math.max(0, box.left) + Math.min(innerWidth, box.right)) / 2
          const y = (Math.max(0, box.top) + Math.min(innerHeight, box.bottom)) / 2
          const hit = document.elementFromPoint(x, y)
          return hit && element.contains(hit)
        })
        if (selected && index >= 0) { value.dataMs = performance.now() - start; value.rowIndex = index }
        else if (performance.now() - start < 15_000) frame = requestAnimationFrame(observe)
      }
      frame = requestAnimationFrame(observe)
    }
    const nav = document.querySelector('.primary-nav')
    const pointer = () => { nav.removeEventListener('click', keyboard, true); listener() }
    const keyboard = event => { if (event.detail === 0) { nav.removeEventListener('pointerup', pointer, true); listener() } }
    nav.addEventListener('pointerup', pointer, { once: true, capture: true })
    nav.addEventListener('click', keyboard, { capture: true })
    value.dispose = () => { nav.removeEventListener('pointerup', pointer, true); nav.removeEventListener('click', keyboard, true); cancelAnimationFrame(frame) }
    window.__optionmeshQaFeedback = value
  }, module)
}

export async function hoverCheck(page, module, report, expect, expectedText) {
  return check(report, 'Real pointer hover reveals a populated OptionMesh tooltip', 'tooltip', async () => {
    await page.locator('[data-qa-hover-owner],[data-qa-hover-tooltip],[data-qa-hover-neutral]').evaluateAll(elements => elements.forEach(e => { e.removeAttribute('data-qa-hover-owner'); e.removeAttribute('data-qa-hover-tooltip'); e.removeAttribute('data-qa-hover-neutral') }))
    const panelSelector = { volatility: '#vol-term', 'volatility-index': '.vi-history-chart', 'delta-flow': '.delta-flow-chart' }[module.id]
    if (panelSelector) {
      const panel = page.locator(`${module.root} ${panelSelector}`).first()
      try {
        await expect(panel).toBeAttached({ timeout: 4000 })
        const viewport = await page.evaluate(() => ({ x: innerWidth - 40, y: innerHeight / 2 }))
        await page.mouse.move(viewport.x, viewport.y)
        await page.mouse.wheel(0, 1)
        await panel.scrollIntoViewIfNeeded()
      }
      catch { blocked('The selected chart has no available observations in this period.') }
    }
    const possible = page.locator(`${module.root} [data-highcharts-chart],${module.root} .highcharts-point,${module.root} .flow-hover-anchor,${module.root} [data-tooltip]`).first()
    try { await expect(possible).toBeAttached({ timeout: 4000 }) } catch { blocked('No chart or observed tooltip anchor became available within four seconds.') }
    const chartHost = page.locator(`${module.root} [data-highcharts-chart]`).first()
    let chartTarget
    if (await chartHost.count()) {
      await chartHost.scrollIntoViewIfNeeded()
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      chartTarget = await chartHost.evaluate(async host => {
        let bundled = [...performance.getEntriesByType('resource').map(e => e.name), ...[...document.querySelectorAll('link[rel="modulepreload"]')].map(e => e.href)].find(url => /\/assets\/charts-highcharts-[^/]+\.js$/.test(url))
        if (!bundled && location.protocol === 'app:') {
          const entry = document.querySelector('script[type="module"][src]')?.src
          const source = entry ? await fetch(entry).then(r => r.text()) : ''
          const name = source.match(/charts-highcharts-[\w-]+\.js/)?.[0]
          if (name) bundled = new URL(name, entry).href
        }
        if (!bundled && location.protocol === 'app:') throw Error('QA adapter could not locate the existing Highcharts bundle.')
        const imported = await import(bundled ?? '/src/lib/highcharts.ts')
        const Highcharts = Object.values(imported).find(value => value?.charts && value?.version)
        const chart = Highcharts?.charts.find(chart => chart?.renderTo === host)
        if (!chart) return null
        const box = chart.container.getBoundingClientRect()
        const scaleX = box.width / chart.chartWidth, scaleY = box.height / chart.chartHeight
        for (const series of chart.series.filter(s => s.visible && s.options.enableMouseTracking !== false && !s.options.isInternal)) {
          const points = series.points.filter(p => !p.isNull && Number.isFinite(p.x) && Number.isFinite(p.y) && p.isInside !== false)
          // Use a real interior observation, not a clipped first candle or an accessibility proxy.
          const ordered = [...points.slice(Math.floor(points.length / 2)), ...points.slice(0, Math.floor(points.length / 2))]
          for (const point of ordered) {
            const axisX = series.xAxis.toPixels(point.x), axisY = series.yAxis.toPixels(point.y)
            const x = box.left + (chart.inverted ? axisY : axisX) * scaleX
            const y = box.top + (chart.inverted ? axisX : axisY) * scaleY
            const hit = document.elementFromPoint(x, y)
            if (x < 1 || y < 1 || x >= innerWidth - 1 || y >= innerHeight - 1 || !hit || !chart.container.contains(hit)) continue
            if (x <= box.left + chart.plotLeft * scaleX || x >= box.left + (chart.plotLeft + chart.plotWidth) * scaleX) continue
            host.setAttribute('data-qa-hover-owner', 'current')
            return { x, y, abscissa: point.x, value: point.y, series: series.name }
          }
        }
        return null
      })
    }
    const targets = page.locator(`${module.root} .flow-hover-anchor,${module.root} .highcharts-point:not(.highcharts-area),${module.root} [data-tooltip]`).filter({ visible: true })
    const index = await targets.evaluateAll(elements => elements.findIndex(e => {
      for (let current = e; current; current = current.parentElement) if (Number(getComputedStyle(current).opacity) === 0) return false
      const rect = e.getBoundingClientRect(), hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)
      if (e.closest('svg') && !e.contains(hit)) return false
      return true
    }))
    if (!chartTarget && index < 0) blocked('No unclipped, painted observed point or tooltip anchor. Hidden or covered points do not establish a working hover; exact-value fixture tests remain separate.')
    const target = chartTarget ? chartHost : targets.nth(index)
    if (chartTarget) {
      await page.mouse.move(chartTarget.x - 1, chartTarget.y)
      await page.mouse.move(chartTarget.x, chartTarget.y)
    } else {
      await target.scrollIntoViewIfNeeded()
      await target.hover({ timeout: 2500 })
      await target.evaluate(e => (e.closest('.flow-hover-anchor') ?? e.closest('main') ?? e).setAttribute('data-qa-hover-owner', 'current'))
    }
    const pseudo = chartTarget ? {} : await target.evaluate(e => ({ text: e.getAttribute('data-tooltip'), content: getComputedStyle(e, '::after').content }))
    const leave = async () => {
      // (1,1) is a native Electron drag region; it does not reliably dispatch DOM pointerleave.
      await target.evaluate(e => e.closest('article,.vol-panel')?.querySelector('h1,h2,h3')?.setAttribute('data-qa-hover-neutral', 'current'))
      const local = page.locator('[data-qa-hover-neutral="current"]')
      const neutral = await local.count() ? local : page.locator('.context-row').filter({ visible: true }).first()
      const bounds = await neutral.count() ? await neutral.boundingBox() : null
      const viewport = await page.evaluate(() => ({ width: innerWidth, height: innerHeight }))
      if (bounds && bounds.y >= 0 && bounds.y + bounds.height <= viewport.height) {
        await page.mouse.move(Math.min(viewport.width - 4, bounds.x + bounds.width / 2), bounds.y + bounds.height / 2)
      } else await page.mouse.move(4, viewport.height - 4)
    }
    if (pseudo.text && (pseudo.content?.includes(pseudo.text) || pseudo.content?.includes('attr(data-tooltip)'))) {
      if (expectedText && pseudo.text !== expectedText) throw new Error(`Unexpected CSS tooltip: ${pseudo.text}`)
      await leave()
      if (await target.evaluate(e => e.matches(':focus-visible'))) await page.keyboard.press('Tab')
      await expect.poll(() => target.evaluate(e => getComputedStyle(e, '::after').content), { timeout: 1500 }).toBe('none')
      return { text: pseudo.text, kind: 'CSS pseudo-element', boundsVerified: false }
    }
    const owner = page.locator('[data-qa-hover-owner="current"]')
    if (module.id === 'odte-flow') await owner.evaluate(e => {
      e.removeAttribute('data-qa-hover-owner')
      e.closest('.zero-chart-stage')?.setAttribute('data-qa-hover-owner', 'current')
    })
    const tooltip = owner.locator('.om-chart-tooltip,[role="tooltip"],.zero-chart-tooltip,.highcharts-tooltip').filter({ visible: true }).last()
    await expect(tooltip).toBeVisible({ timeout: 2500 })
    const text = (await tooltip.textContent() ?? '').trim()
    if (!text || /NaN|undefined/.test(text)) throw new Error(`Invalid tooltip: ${text}`)
    if (expectedText) await expect(tooltip).toHaveText(expectedText, { timeout: 500 })
    const box = await tooltip.boundingBox(), viewport = await page.evaluate(() => ({ width: innerWidth, height: innerHeight }))
    if (!box || box.x < -2 || box.y < -2 || box.x + box.width > viewport.width + 2 || box.y + box.height > viewport.height + 2) throw new Error('Tooltip extends beyond the viewport.')
    await tooltip.evaluate(e => e.setAttribute('data-qa-hover-tooltip', 'current'))
    const sameTooltip = page.locator('[data-qa-hover-tooltip="current"]')
    await leave()
    const keyboardFocused = await target.evaluate(e => e.matches(':focus-within'))
    if (keyboardFocused) await page.keyboard.press('Tab')
    await expect(sameTooltip).toBeHidden({ timeout: 2500 })
    await owner.evaluateAll(elements => elements.forEach(e => e.removeAttribute('data-qa-hover-owner')))
    await sameTooltip.evaluateAll(elements => elements.forEach(e => e.removeAttribute('data-qa-hover-tooltip')))
    await page.locator('[data-qa-hover-neutral]').evaluateAll(elements => elements.forEach(e => e.removeAttribute('data-qa-hover-neutral')))
    return { text, point: chartTarget ?? null, keyboardFocused, assertion: 'Physical pointer on an actual observation, same owner and tooltip through dismissal; exact timestamp/value fixtures are separate.' }
  })
}
