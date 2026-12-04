import { describe, expect, it } from 'vitest'
import { MemoryLogger } from '../src/main/logger.js'

describe('MemoryLogger', () => {
  it('redacts secrets in nested details as well as messages', () => {
    const logger = new MemoryLogger(['SECRET'])

    logger.child(['TOKEN']).warn('message SECRET', { nested: { value: 'TOKEN and SECRET' } })

    const child = logger.child(['TOKEN']) as MemoryLogger
    child.warn('message SECRET', { nested: { value: 'TOKEN and SECRET' } })
    expect(JSON.stringify(child.entries)).not.toContain('SECRET')
    expect(JSON.stringify(child.entries)).not.toContain('TOKEN')
  })
})
