import { describe, expect, test } from 'vitest'
import { allTrainingLessons, normalizeTrainingSearch, trainingCourses } from './content'
import { revisionSheetAsset, revisionSheetLinks } from './revisionSheets'
import { terminalTrainingLessons } from './terminalLessons'

describe('training content registry', () => {
  test('retains meaningful delta and vanna unit captions', () => {
    const content = trainingCourses.options.lessons.map((lesson) => lesson.markdown).join('\n')
    expect(content).toContain('exact revalued delta at a spot price of `110`')
    expect(content).toContain('change in delta for a `+1.00` change in volatility')
    expect(content).not.toContain('not the exact `110`1')
    expect(content).not.toContain('change in `+1,00`1')
  })
  test('does not deliver the removed VPIN Radar module or its assets', () => {
    expect(terminalTrainingLessons).not.toHaveProperty('vpin-radar')
    expect(trainingCourses.optionmesh.parts.some((part) => part.id === '09')).toBe(false)
    expect(trainingCourses.optionmesh.lessons.map((lesson) => lesson.markdown).join('\n')).not.toMatch(/VPIN|vpin-radar/)
    expect(trainingCourses.options.lessons.map((lesson) => lesson.markdown).join('\n')).not.toMatch(/VPIN Radar|vpin-radar/)
    expect(Object.keys(import.meta.glob('./media/screenshots/*.png'))).not.toContain('./media/screenshots/optionmesh-vpin-radar.png')
    const manifests = import.meta.glob('../../public/training/revision-sheets/manifest.json', { eager: true, query: '?raw', import: 'default' })
    expect(Object.keys(manifests)).toHaveLength(1)
    expect(Object.values(manifests).join('')).not.toMatch(/VPIN|optionmesh-revision-optionmesh-chapter-10/)
  })

  test('normalizes accents and typographic punctuation for beginner-friendly search', () => {
    expect(normalizeTrainingSearch('Black–Scholes and volatility')).toBe(normalizeTrainingSearch('Black-Scholes and volatility'))
  })

  test('loads the two complete validated curricula', () => {
    expect(trainingCourses.optionmesh.lessons).toHaveLength(42)
    expect(trainingCourses.optionmesh.durationMinutes).toBe(519)
    expect(trainingCourses.options.lessons).toHaveLength(80)
    expect(trainingCourses.options.durationMinutes).toBe(1378)
    expect(new Set(allTrainingLessons.map((lesson) => lesson.id)).size).toBe(122)
  })

  test('uses school-style learner numbering without exposing legacy chapter zero codes', () => {
    for (const course of Object.values(trainingCourses)) {
      course.parts.forEach((part) => {
        part.lessons.forEach((lesson) => {
          expect(lesson.chapterId).toBe(String(Number(part.id) + 1))
          expect(lesson.id).toContain(`-${part.id}.`)
          expect(lesson.prerequisites).not.toMatch(/\b(?:OM|OPT)-\d{2}(?:\.\d{2})?\b/)
          expect(lesson.markdown).not.toMatch(/\b(?:OM|OPT)-\d{2}(?:\.\d{2})?\b/)
        })
      })
    }
  })

  test('keeps the opening prerequisites progressive in both courses', () => {
    for (const course of Object.values(trainingCourses)) {
      expect(course.parts[0].lessons.slice(0, 3).map((lesson) => lesson.prerequisites)).toEqual([
        'none',
        'Lesson 1.1',
        'Lessons 1.1–1.2',
      ])
    }
  })

  test('maps every terminal market module to an OptionMesh lesson', () => {
    expect(Object.keys(terminalTrainingLessons)).toHaveLength(17)
    for (const lessonId of Object.values(terminalTrainingLessons)) {
      expect(trainingCourses.optionmesh.lessons.some((lesson) => lesson.id === lessonId)).toBe(true)
    }
  })

  test('builds stable revision sheet URLs for every course part', () => {
    for (const course of Object.values(trainingCourses)) {
      for (const part of course.parts) {
        const sheet = revisionSheetLinks(course.id, part.id)
        const stem = `optionmesh-revision-${course.id}-chapter-${String(Number(part.id) + 1).padStart(2, '0')}`
        expect(sheet.stem).toBe(stem)
        expect(sheet.pdfUrl).toBe(`/training/revision-sheets/${stem}.pdf`)
        expect(sheet.markdownUrl).toBe(`/training/revision-sheets/${stem}.md`)
        expect(revisionSheetAsset(course.id, part.id, 'pdf')).toEqual({ href: sheet.pdfUrl, filename: sheet.pdfName, format: 'pdf' })
        expect(revisionSheetAsset(course.id, part.id, 'md')).toEqual({ href: sheet.markdownUrl, filename: sheet.markdownName, format: 'md' })
      }
    }
  })

  test('keeps the full reading contract and frozen-demo disclosure in every lesson', () => {
    for (const lesson of allTrainingLessons) {
      for (const section of [
        '## Objectives',
        '## Short answer',
        '## Guided demonstration',
        '## In OptionMesh',
        '## Common mistakes',
        '## Check your understanding',
        '## Key takeaway',
        '## Sources',
        '## Add to my notes',
      ]) expect(lesson.markdown).toContain(section)
      expect(lesson.markdown).toMatch(/^## What .+(?:conclude|prove|establish)/mi)
      expect(lesson.markdown).toContain('DEMO — FROZEN EDUCATIONAL DATA — NO LIVE DATA')
    }
  })
})
