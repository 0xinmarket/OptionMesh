import { afterEach, describe, expect, it, vi } from 'vitest'
import { copyText } from './clipboard'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('copyText', () => {
  it('uses the clipboard API when available', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    await expect(copyText('BTC')).resolves.toBe(true)
    expect(writeText).toHaveBeenCalledWith('BTC')
  })

  it('falls back to an explicit selection after rejection', async () => {
    const area = { value: '', readOnly: false, style: { position: '', opacity: '' }, select: vi.fn(), remove: vi.fn() }
    const command = vi.fn().mockReturnValue(false)
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockRejectedValue(new Error('denied')) } })
    vi.stubGlobal('document', { createElement: vi.fn().mockReturnValue(area), body: { appendChild: vi.fn() }, execCommand: command })
    await expect(copyText('BTC')).resolves.toBe(false)
    expect(command).toHaveBeenCalledWith('copy')
    expect(area.remove).toHaveBeenCalled()
  })
})
