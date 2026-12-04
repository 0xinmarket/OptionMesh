import { describe, expect, test } from 'vitest'
import intervalSource from './IntervalFlowModule.tsx?raw'
import chainSource from './OptionsChainModule.tsx?raw'

describe('interval flow and option chain state contracts', () => {
  test('Interval Flow exposes coverage and missing-cell explanations from retained metadata', () => {
    expect(intervalSource).toContain("body: coverageSentence(snapshot, 'venues')")
    expect(intervalSource).toContain('intervalMissingCellExplanation(snapshot, label)')
    expect(intervalSource).toContain("missing(snapshot, 'DTE')")
    expect(intervalSource).toContain("missing(snapshot, 'total volume / open interest')")
    expect(intervalSource).toContain('intervalShouldShowStateNote({ loading, error, state, retainedRows: allRows.length })')
  })

  test('Options Chain uses state-specific recovery instead of binary empty copy', () => {
    expect(chainSource).toContain('useTerminalResource(chainDescriptor, { enabled: Boolean(sessionId) })')
    expect(chainSource).toContain('optionChainQuotesResource(mode, sessionId ?? \'missing-session\'')
    expect(chainSource).toContain('optionChainSnapshotMatchesScope(chainResource.value, requestedSymbol, mode, selectedRawVenues)')
    expect(chainSource).toContain('optionChainSnapshotMatchesScope(snapshot, requestedSymbol, mode, selectedRawVenues)')
    expect(chainSource).toContain('optionChainRecovery(activeSnapshot, loading, requestedSymbol, error)')
    expect(chainSource).toContain('onClick={retryChain}')
    expect(chainSource).toContain('chainResource.refresh()')
    expect(chainSource).toContain('missingCellExplanation(snapshot, field)')
    expect(chainSource).toContain('aria-label={explanation}')
    expect(chainSource).not.toContain('No public option chain is available for this underlying.')
    expect(chainSource).not.toContain('No public option chain is available</h1>')
    expect(chainSource).not.toContain('api.chain(')
  })
})
