import adaIcon from '../assets/tickers/ada.svg?url'
import avaxIcon from '../assets/tickers/avax.svg?url'
import bnbIcon from '../assets/tickers/bnb.svg?url'
import btcIcon from '../assets/tickers/btc.svg?url'
import ccIcon from '../assets/tickers/cc.svg?url'
import dogeIcon from '../assets/tickers/doge.svg?url'
import ethIcon from '../assets/tickers/eth.svg?url'
import hypeIcon from '../assets/tickers/hype.svg?url'
import ltcIcon from '../assets/tickers/ltc.svg?url'
import mntIcon from '../assets/tickers/mnt.svg?url'
import solIcon from '../assets/tickers/sol.svg?url'
import suiIcon from '../assets/tickers/sui.svg?url'
import trxIcon from '../assets/tickers/trx.svg?url'
import xautIcon from '../assets/tickers/xaut.svg?url'
import xrpIcon from '../assets/tickers/xrp.svg?url'
import zecIcon from '../assets/tickers/zec.svg?url'

export type TickerIconAsset = {
  symbol: string
  src: string
  label: string
}

const aliases: Record<string, string> = {
  XBT: 'BTC',
  WBTC: 'BTC',
  WETH: 'ETH',
  POL: 'MATIC',
}

const icons: Record<string, Omit<TickerIconAsset, 'symbol'>> = {
  ADA: { src: adaIcon, label: 'Cardano official mark' },
  AVAX: { src: avaxIcon, label: 'Avalanche official mark' },
  BNB: { src: bnbIcon, label: 'BNB Chain official mark' },
  BTC: { src: btcIcon, label: 'Bitcoin official mark' },
  CC: { src: ccIcon, label: 'Canton Network official mark' },
  DOGE: { src: dogeIcon, label: 'Dogecoin official mark' },
  ETH: { src: ethIcon, label: 'Ethereum official mark' },
  HYPE: { src: hypeIcon, label: 'Hyperliquid official mark' },
  LTC: { src: ltcIcon, label: 'Litecoin official mark' },
  MNT: { src: mntIcon, label: 'Mantle official mark' },
  SOL: { src: solIcon, label: 'Solana official mark' },
  SUI: { src: suiIcon, label: 'Sui official mark' },
  TRX: { src: trxIcon, label: 'TRON official mark' },
  XAUT: { src: xautIcon, label: 'Tether Gold official mark' },
  XRP: { src: xrpIcon, label: 'XRP Ledger Foundation mark' },
  ZEC: { src: zecIcon, label: 'Zcash official mark' },
}

export const bundledTickerIconSymbols = Object.freeze(Object.keys(icons).sort())

export const tickerFallbackStyles: Record<string, { background: string; color: string; glyph: string }> = {
  ADA: { background: '#2a6fed', color: '#fff', glyph: 'A' },
  AVAX: { background: '#e84142', color: '#fff', glyph: 'A' },
  BCH: { background: '#78be44', color: '#fff', glyph: 'B' },
  BNB: { background: '#f3ba2f', color: '#151515', glyph: 'B' },
  BTC: { background: '#f7931a', color: '#fff', glyph: '₿' },
  CC: { background: '#030206', color: '#f3ff97', glyph: 'C' },
  DOGE: { background: '#c2a633', color: '#17130b', glyph: 'Ð' },
  ETH: { background: '#627eea', color: '#fff', glyph: 'Ξ' },
  HYPE: { background: '#122121', color: '#a7ffcf', glyph: 'H' },
  LTC: { background: '#345d9d', color: '#fff', glyph: 'Ł' },
  MNT: { background: '#06110d', color: '#fff', glyph: 'M' },
  SOL: { background: '#101014', color: '#71f3c5', glyph: 'S' },
  SUI: { background: '#4fa9ee', color: '#fff', glyph: 'S' },
  XAUT: { background: '#c4a54a', color: '#17130b', glyph: 'X' },
  ZEC: { background: '#d2a23a', color: '#17130b', glyph: 'Z' },
  LINK: { background: '#2a5ada', color: '#fff', glyph: 'L' },
  DOT: { background: '#e6007a', color: '#fff', glyph: 'D' },
  TRX: { background: '#e7282e', color: '#fff', glyph: 'T' },
  MATIC: { background: '#8247e5', color: '#fff', glyph: 'M' },
  ATOM: { background: '#2e3148', color: '#fff', glyph: 'A' },
  APT: { background: '#111', color: '#fff', glyph: 'A' },
  OP: { background: '#ff0420', color: '#fff', glyph: 'O' },
  ARB: { background: '#2d374c', color: '#7ca7ff', glyph: 'A' },
  NEAR: { background: '#0b0b0c', color: '#fff', glyph: 'N' },
  FIL: { background: '#0594f0', color: '#fff', glyph: 'F' },
  TON: { background: '#0098ea', color: '#fff', glyph: 'T' },
  WIF: { background: '#6d513c', color: '#fff', glyph: 'W' },
  PEPE: { background: '#6fb047', color: '#111', glyph: 'P' },
  SHIB: { background: '#f58d22', color: '#fff', glyph: 'S' },
}

export function normalizeTickerSymbol(symbol: string) {
  const normalized = symbol.toUpperCase().replace(/^(1000|1M)/, '')
  return aliases[normalized] ?? normalized
}

export function tickerIconFor(symbol: string): TickerIconAsset | null {
  const code = normalizeTickerSymbol(symbol)
  const icon = icons[code]
  return icon ? { ...icon, symbol: code } : null
}

export function tickerFallbackFor(symbol: string) {
  const code = normalizeTickerSymbol(symbol)
  return tickerFallbackStyles[code] ?? { background: '#1d5068', color: '#d7f5ff', glyph: code.slice(0, 2) }
}
