export type TrainingCourseId = 'optionmesh' | 'options'

export type TrainingLesson = {
  id: string
  title: string
  durationMinutes: number
  prerequisites: string
  formulaRefs: string
  partId: string
  partTitle: string
  chapterId: string
  chapterTitle: string
  markdown: string
  searchText: string
}

export type TrainingPart = {
  id: string
  title: string
  lessons: TrainingLesson[]
}

export type TrainingCourse = {
  id: TrainingCourseId
  title: string
  description: string
  durationMinutes: number
  level: string
  primaryAction: string
  parts: TrainingPart[]
  lessons: TrainingLesson[]
}

const optionMeshSources = import.meta.glob('./content/optionmesh/*.md', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const optionsSources = import.meta.glob('./content/options/*.md', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

function lineValue(markdown: string, label: string) {
  const match = markdown.match(new RegExp(`^\\*\\*${label}\\s*:\\*\\*\\s*(.+)$`, 'mi'))
  return match?.[1]?.replace(/\s{2,}$/, '').trim() ?? ''
}

export function normalizeTrainingSearch(markdown: string) {
  return markdown
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[\u2010-\u2015\u2212]/g, '-')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\$+/g, ' ')
    .replace(/[#*`>|_[\](){},.;:!?=+\\/-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .toLocaleLowerCase('en')
}

function cleanLessonMarkdown(markdown: string) {
  return markdown
    .replace(/^# Lesson \d+\.\d+ — .+\r?\n+/, '')
    .replace(/^\*\*(?:Duration|Prerequisites|Formula|Formulas|Content version|Durée|Prérequis|Formule|Formules|Version de contenu)\s*:\*\*.*(?:\r?\n|$)/gim, '')
    .replace(/^\s+/, '')
    .trim()
}

function parsePart(filename: string, sourceValue: string): TrainingPart {
  const source = sourceValue.replace(/\r\n/g, '\n')
  const fallbackId = filename.match(/PART_(\d{2})/)?.[1] ?? '00'
  const partHeading = source.match(/^# (?:(?:Final Course|Cours final)\s+—\s+[^:]+|OptionMesh Academy\s+—\s+Chapter\s+\d+)\s*:\s*(.+)$/mi)
  const partId = fallbackId
  const partTitle = partHeading?.[1]?.trim() ?? `Chapter ${Number(fallbackId) + 1}`
  const lessonPattern = /^# Lesson (\d+)\.(\d+) — (.+)$/gm
  const matches = [...source.matchAll(lessonPattern)]
  const lessons = matches.map((match, index): TrainingLesson => {
    const start = match.index ?? 0
    const nextLesson = matches[index + 1]?.index ?? source.length
    const candidate = source.slice(start, nextLesson)
    const trailing = candidate.search(/^# (?:Chapter \d+ review|Final review|Chapter quiz|Quiz du chapitre|REV-|Guided summary|Guided synthesis|Synthèse guidée|Validation grid|Grille de validation|Final capstone|Capstone final|Final assessment|Évaluation finale)/mi)
    const lessonSource = trailing > 0 ? candidate.slice(0, trailing) : candidate
    const duration = Number((lineValue(lessonSource, 'Duration') || lineValue(lessonSource, 'Durée')).match(/\d+/)?.[0] ?? 0)
    const markdown = cleanLessonMarkdown(lessonSource)
    const internalPrefix = filename.includes('OPTIONMESH_') ? 'OM' : 'OPT'
    const internalId = `${internalPrefix}-${partId}.${String(index + 1).padStart(2, '0')}`
    return {
      id: internalId,
      title: match[3].trim(),
      durationMinutes: duration,
      prerequisites: lineValue(lessonSource, 'Prerequisites') || lineValue(lessonSource, 'Prérequis') || 'None',
      formulaRefs: lineValue(lessonSource, 'Formula') || lineValue(lessonSource, 'Formulas') || lineValue(lessonSource, 'Formule') || lineValue(lessonSource, 'Formules'),
      partId,
      partTitle,
      chapterId: String(Number(partId) + 1),
      chapterTitle: partTitle,
      markdown,
      searchText: normalizeTrainingSearch(`Lesson ${match[1]}.${match[2]} ${match[3]} Chapter ${Number(partId) + 1} ${partTitle} ${markdown}`),
    }
  })
  return { id: partId, title: partTitle, lessons }
}

function partNumber(value: string) {
  return Number(value.match(/\d+/)?.[0] ?? 0)
}

function buildCourse(
  id: TrainingCourseId,
  sources: Record<string, string>,
  metadata: Omit<TrainingCourse, 'id' | 'parts' | 'lessons' | 'durationMinutes'>,
): TrainingCourse {
  const parts = Object.entries(sources)
    .map(([filename, source]) => parsePart(filename, source))
    .sort((a, b) => partNumber(a.id) - partNumber(b.id))
  const lessons = parts.flatMap((part) => part.lessons)
  return {
    ...metadata,
    id,
    parts,
    lessons,
    durationMinutes: lessons.reduce((sum, lesson) => sum + lesson.durationMinutes, 0),
  }
}

export const trainingCourses: Record<TrainingCourseId, TrainingCourse> = {
  optionmesh: buildCourse('optionmesh', optionMeshSources, {
    title: 'Understand OptionMesh',
    description: 'Learn to read all 17 modules, their data, calculations and limitations.',
    level: 'Beginner to intermediate',
    primaryAction: 'Quick start',
  }),
  options: buildCourse('options', optionsSources, {
    title: 'Understand Options',
    description: 'Understand contracts, pricing, volatility, Greeks and valuation models.',
    level: 'Beginner to academic',
    primaryAction: 'Foundations',
  }),
}

export const allTrainingLessons = Object.values(trainingCourses).flatMap((course) => course.lessons)

export function trainingLessonById(id: string | null | undefined) {
  return id ? allTrainingLessons.find((lesson) => lesson.id === id) ?? null : null
}

export function courseForLesson(lessonId: string): TrainingCourseId {
  return lessonId.startsWith('OM-') ? 'optionmesh' : 'options'
}

export function formatCourseDuration(minutes: number) {
  const hours = Math.floor(minutes / 60)
  const remaining = minutes % 60
  return `${hours}h ${String(remaining).padStart(2, '0')}m`
}
