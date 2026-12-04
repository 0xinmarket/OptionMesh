import { describe, expect, test } from 'vitest'
import { revisionSheetAsset, revisionSheetStem } from './revisionSheets'

describe('training revision-sheet assets', () => {
  test('builds stable course-specific filenames', () => {
    expect(revisionSheetStem('optionmesh', '00')).toBe('optionmesh-revision-optionmesh-chapter-01')
    expect(revisionSheetStem('options', '14')).toBe('optionmesh-revision-options-chapter-15')
  })

  test('exposes browser-safe PDF and Markdown downloads', () => {
    expect(revisionSheetAsset('options', '06', 'pdf')).toEqual({
      filename: 'optionmesh-revision-options-chapter-07.pdf',
      href: '/training/revision-sheets/optionmesh-revision-options-chapter-07.pdf',
      format: 'pdf',
    })
    expect(revisionSheetAsset('options', '06', 'md').href).toMatch(/\.md$/)
  })
})
