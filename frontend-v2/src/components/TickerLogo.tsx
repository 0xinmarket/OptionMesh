import { normalizeTickerSymbol, tickerFallbackFor, tickerIconFor } from '../lib/tickerIcons'

export function TickerLogo({ symbol, size = 17 }: { symbol: string; size?: number; treatment?: 'coin' | 'market' }) {
  const code = normalizeTickerSymbol(symbol)
  const icon = tickerIconFor(code)
  const style = tickerFallbackFor(code)
  return <span className="asset-logo asset-logo-market" data-symbol={code} style={{ width:size, height:size, background:'transparent', color:style.color, fontSize:Math.max(8, Math.round(size * (icon ? .7 : .55))) }} aria-hidden="true">{icon ? <img src={icon.src} alt="" loading="lazy" decoding="async" /> : style.glyph}</span>
}
