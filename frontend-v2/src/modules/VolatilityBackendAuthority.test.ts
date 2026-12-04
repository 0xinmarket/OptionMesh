import { describe, expect, test } from 'vitest'
import apiSource from '../lib/api.ts?raw'
import volatilitySource from './VolatilityModule.tsx?raw'

describe('volatility backend quantitative authority', () => {
  test('open interest keeps the horizontal bilateral bars without a bubble chart', () => {
    const panel = volatilitySource.split('<Panel title={`Volatility by Open Interest')[1]?.split('</Panel>')[0]
    expect(panel).toContain('<StrikeDistributionChart rows={rows} spot={spot} variant="oi" />')
    expect(panel).not.toContain('<Chart ')
    expect(volatilitySource).not.toContain('const oiSeries')
    expect(volatilitySource).toContain("yAxis: { type: 'category', data: labels")
    expect(volatilitySource).toContain("{ name: 'Call OI · underlying units', type: 'bar'")
    expect(volatilitySource).toContain("{ name: 'Put OI · underlying units', type: 'bar'")
  })

  test('types expose backend volatility quant payload and persisted VRP fields', () => {
    const skew = volatilitySource.split('<Panel title={`25Δ Put/Call Skew')[1]?.split('</Panel>')[0]
    expect(skew).toContain('<Chart inverted')
    expect(skew?.match(/type: 'bar'/g)).toHaveLength(2)
    expect(skew).not.toContain("name: 'Matched pair'")
    for (const title of ['IV Percentile by Expiry', 'Volatility Kurtosis', 'Volatility Skewness']) {
      const panel = volatilitySource.split(`<Panel title={\`${title}`)[1]?.split('</Panel>')[0]
      expect(panel).not.toContain('<Chart inverted')
      expect(panel).toContain('markers: true, lineWidth: 2')
    }
    expect(apiSource).toContain('export type VolatilityQuantPayload = {')
    expect(apiSource).toContain('term_structure: VolatilityTermPoint[]')
    expect(apiSource).toContain('skew_by_expiry?:')
    expect(apiSource).toContain('call_iv?: number | null')
    expect(apiSource).toContain('put_iv?: number | null')
    expect(apiSource).toContain("variance_risk_premium_unit?: 'decimal_variance' | string")
    expect(apiSource).toContain('iv_distribution_moments: VolatilityMomentPoint[]')
    expect(apiSource).toContain('forward_variance?: Array<{ near_expiry?: string; far_expiry?: string; near_dte?: number | null; far_dte?: number | null; dte: number | null; value: number | null; unit?: string; reason?: string | null }>')
    expect(apiSource).toContain("forward_variance_unit?: 'decimal_variance_annualized' | string")
    expect(apiSource).toContain('crash_probability?: CrashProbabilityMetric')
    expect(apiSource).toContain('variance_risk_premium?: number | null')
    expect(apiSource).toContain('volatility_quant?: VolatilityQuantPayload')
  })

  test('module consumes backend term, moments and VRP without divergent formulas', () => {
    expect(volatilitySource).toContain('snapshot.volatility_quant?.term_structure')
    expect(volatilitySource).toContain('snapshot.volatility_quant?.iv_distribution_moments')
    expect(volatilitySource).toContain('callIv: volatilityIvPercent(row.call_iv)')
    expect(volatilitySource).toContain('putIv: volatilityIvPercent(row.put_iv)')
    expect(volatilitySource).toContain('Call IV / Put IV')
    expect(volatilitySource).toContain("name: 'Call IV'")
    expect(volatilitySource).toContain("name: 'Put IV'")
    expect(volatilitySource).toContain("volatilitySeriesPoints(snapshot, 'variance_risk_premium')")
    expect(volatilitySource).toContain('finite(analytics.variance_risk_premium)')
    expect(volatilitySource).toContain("const vrpUnit = snapshot.volatility_quant?.variance_risk_premium_unit === 'decimal_variance' ? 'decimal variance'")
    expect(volatilitySource).toContain('BACKEND MODEL · {vrpUnit}')
    expect(volatilitySource).toContain('VRP · ${vrpUnit.toUpperCase()}')
    expect(volatilitySource).not.toContain('implied ** 2 - realized ** 2')
    expect(volatilitySource).not.toContain('ATM IV² less realized volatility²')
    expect(volatilitySource).not.toContain('pp²')
    expect(volatilitySource).toContain('Backend decimal variance')
    expect(volatilitySource).toContain('snapshot.volatility_quant?.forward_variance')
    expect(volatilitySource).toContain('decimal variance units')
    expect(volatilitySource).not.toContain('term.slice(1).map((item, index)')
    expect(volatilitySource).not.toContain('Math.max(0, ((item.iv / 100)')
    expect(volatilitySource).toContain('finite(crashMetric?.probability)')
    expect(volatilitySource).toContain('CURRENT RISK-NEUTRAL')
    expect(volatilitySource).toContain('crashMetric?.quote_curves')
    expect(volatilitySource).not.toContain('backend methodology not provided')
  })
})
