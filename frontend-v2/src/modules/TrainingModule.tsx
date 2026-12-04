import { useUiState } from '../lib/uiSession'
import { useEffect, useMemo, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import rehypeRaw from 'rehype-raw'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'
import '../training/training.css'
import {
  allTrainingLessons,
  courseForLesson,
  formatCourseDuration,
  normalizeTrainingSearch,
  trainingCourses,
  trainingLessonById,
  type TrainingCourse,
  type TrainingCourseId,
  type TrainingLesson,
} from '../training/content'
import { useTrainingState } from '../training/storage'
import { TrainingLessonVisual } from '../training/TrainingLessonVisual'
import { revisionSheetAsset } from '../training/revisionSheets'
import { useModalOverlay } from '../lib/useModalOverlay'

type TrainingView = 'hub' | 'program' | 'lesson'
type ProgramFilter = 'all' | 'not-started' | 'in-progress' | 'completed' | 'notes'

function ArrowIcon({ direction = 'left' }: { direction?: 'left' | 'right' }) {
  return <svg className={`training-arrow-icon is-${direction}`} viewBox="0 0 16 16" aria-hidden="true"><path d="M13 8H3M7 4 3 8l4 4" /></svg>
}

function CloseIcon() {
  return <svg className="training-close-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8m0-8-8 8" /></svg>
}

function DownloadIcon() {
  return <svg className="training-download-icon" viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2v8m-3-3 3 3 3-3M3 13h10" /></svg>
}

type TrainingModuleProps = {
  initialLessonId?: string | null
  onReturnToModule?: (() => void) | null
  returnLabel?: string | null
}

function progressForCourse(course: TrainingCourse, progress: Record<string, string>) {
  const completed = course.lessons.filter((lesson) => progress[lesson.id] === 'completed').length
  return { completed, percent: Math.round((completed / course.lessons.length) * 100) }
}

function statusLabel(value: string | undefined) {
  if (value === 'completed') return 'Completed'
  if (value === 'in-progress') return 'In progress'
  return 'Not started'
}

function lessonNumber(lesson: TrainingLesson) {
  const lessonCourse = trainingCourses[courseForLesson(lesson.id)]
  const part = lessonCourse.parts.find((candidate) => candidate.id === lesson.partId)
  const index = part?.lessons.findIndex((candidate) => candidate.id === lesson.id) ?? -1
  return `${Number(lesson.partId) + 1}.${Math.max(index, 0) + 1}`
}

function CourseBand({ course, progress, onStart, onProgram }: {
  course: TrainingCourse
  progress: Record<string, string>
  onStart: () => void
  onProgram: () => void
}) {
  const state = progressForCourse(course, progress)
  return <article className={`training-course-band training-course-${course.id}`}>
    <div className="training-course-identity">
      <h2>{course.title}</h2>
      <p>{course.description}</p>
    </div>
    <dl className="training-course-facts">
      <div><dt>LESSONS</dt><dd>{course.lessons.length}</dd></div>
      <div><dt>DURATION</dt><dd>{formatCourseDuration(course.durationMinutes)}</dd></div>
      <div><dt>LEVEL</dt><dd>{course.level}</dd></div>
    </dl>
    <div className="training-course-progress">
      <div><span>PROGRESS</span><b>{state.completed} / {course.lessons.length}</b></div>
      <div className="training-progress-track" role="progressbar" aria-label={`${course.title} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={state.percent}>
        <span style={{ width: `${state.percent}%` }} />
      </div>
    </div>
    <div className="training-course-actions">
      <button type="button" className="training-primary-action" onClick={onStart}>{state.completed ? 'Resume' : course.primaryAction}</button>
      <button type="button" onClick={onProgram}>View syllabus</button>
    </div>
  </article>
}

function LessonMarkdown({ lesson }: { lesson: TrainingLesson }) {
  return <Markdown
    remarkPlugins={[remarkGfm, remarkMath]}
    rehypePlugins={[rehypeRaw, [rehypeKatex, { output: 'htmlAndMathml', strict: 'error', throwOnError: false }]]}
    components={{
      a({ node: _node, href, children, ...props }) {
        const external = Boolean(href?.startsWith('http'))
        return <a href={href} target={external ? '_blank' : undefined} rel={external ? 'noreferrer' : undefined} {...props}>{children}</a>
      },
      blockquote({ node: _node, children, ...props }) {
        return <blockquote className="training-demo-banner" {...props}>{children}</blockquote>
      },
      table({ node: _node, ...props }) {
        return <div className="training-table-scroll"><table {...props} /></div>
      },
      details({ node: _node, children, ...props }) {
        return <details className="training-correction" {...props}>{children}</details>
      },
      summary({ node: _node, children, ...props }) {
        return <summary {...props}>{children}</summary>
      },
    }}
  >{lesson.markdown}</Markdown>
}

function RevisionSheetLinks({ courseId, partId, compact = false }: {
  courseId: TrainingCourseId
  partId: string
  compact?: boolean
}) {
  const pdf = revisionSheetAsset(courseId, partId, 'pdf')
  const markdown = revisionSheetAsset(courseId, partId, 'md')
  const chapterNumber = Number(partId) + 1
  return <div className={`training-revision-links${compact ? ' is-compact' : ''}`}>
    <a href={pdf.href} download={pdf.filename} aria-label={`Download Chapter ${chapterNumber} revision sheet as PDF`}><DownloadIcon />PDF</a>
    <a href={markdown.href} download={markdown.filename} aria-label={`Download Chapter ${chapterNumber} revision sheet as Markdown`}><DownloadIcon />MD</a>
  </div>
}

export function TrainingModule({ initialLessonId, onReturnToModule, returnLabel }: TrainingModuleProps) {
  const { state, openLesson, toggleCompleted, saveNote, saveStatus, retrySave } = useTrainingState()
  const [courseId, setCourseId] = useUiState<TrainingCourseId>('courseId', () => initialLessonId ? courseForLesson(initialLessonId) : 'optionmesh')
  const [view, setView] = useUiState<TrainingView>('view', () => initialLessonId ? 'lesson' : 'hub')
  const [activeLessonId, setActiveLessonId] = useUiState<string | null>('activeLessonId', () => trainingLessonById(initialLessonId)?.id ?? null)
  const [query, setQuery] = useUiState('query', '')
  const [filter, setFilter] = useUiState<ProgramFilter>('filter', 'all')
  const [notesOpen, setNotesOpen] = useState(false)
  const readingRef = useRef<HTMLElement>(null)
  const notesRef = useRef<HTMLElement>(null)
  const closeNotesRef = useRef<HTMLButtonElement>(null)
  const notesToggleRef = useRef<HTMLButtonElement>(null)
  const [notesOverlay, setNotesOverlay] = useState(() => window.matchMedia('(max-width: 1280px)').matches)
  useEffect(() => {
    const query = window.matchMedia('(max-width: 1280px)')
    const update = () => setNotesOverlay(query.matches)
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])
  useModalOverlay({ active: notesOverlay && notesOpen && view === 'lesson', rootRef: notesRef, initialFocusRef: closeNotesRef,
    onDismiss: () => setNotesOpen(false), restoreFocusTo: notesToggleRef.current })

  const course = trainingCourses[courseId]
  const activeLesson = trainingLessonById(activeLessonId)
  const activeIndex = activeLesson ? course.lessons.findIndex((lesson) => lesson.id === activeLesson.id) : -1
  const previousLesson = activeIndex > 0 ? course.lessons[activeIndex - 1] : null
  const nextLesson = activeIndex >= 0 ? course.lessons[activeIndex + 1] ?? null : null

  useEffect(() => {
    const target = trainingLessonById(initialLessonId)
    if (!target) return
    setCourseId(courseForLesson(target.id))
    setActiveLessonId(target.id)
    setView('lesson')
  }, [initialLessonId])

  useEffect(() => {
    if (!activeLessonId || view !== 'lesson') return
    openLesson(activeLessonId)
    readingRef.current?.scrollTo({ top: 0, behavior: 'auto' })
  }, [activeLessonId, openLesson, view])

  const matchingLessons = useMemo(() => {
    const normalized = normalizeTrainingSearch(query)
    if (!normalized) return []
    return allTrainingLessons.filter((lesson) => lesson.searchText.includes(normalized)).slice(0, 12)
  }, [query])

  const programLessons = useMemo(() => course.lessons.filter((lesson) => {
    const progress = state.progress[lesson.id]
    if (filter === 'not-started') return !progress
    if (filter === 'in-progress') return progress === 'in-progress'
    if (filter === 'completed') return progress === 'completed'
    if (filter === 'notes') return Boolean(state.notes[lesson.id]?.trim())
    return true
  }), [course.lessons, filter, state.notes, state.progress])

  function showLesson(lessonId: string) {
    const lesson = trainingLessonById(lessonId)
    if (!lesson) return
    setCourseId(courseForLesson(lesson.id))
    setActiveLessonId(lesson.id)
    setView('lesson')
    setQuery('')
    setNotesOpen(false)
  }

  function showProgram(nextCourseId: TrainingCourseId) {
    setCourseId(nextCourseId)
    setView('program')
    setFilter('all')
    setQuery('')
  }

  function startCourse(nextCourseId: TrainingCourseId) {
    const nextCourse = trainingCourses[nextCourseId]
    const unfinished = nextCourse.lessons.find((lesson) => state.progress[lesson.id] !== 'completed') ?? nextCourse.lessons[0]
    showLesson(unfinished.id)
  }

  const totalCompleted = allTrainingLessons.filter((lesson) => state.progress[lesson.id] === 'completed').length
  const lastLesson = trainingLessonById(state.lastLessonId)

  if (view === 'hub') return <main className="training-page training-hub-page">
    <header className="training-page-header">
      <div><h1>Academy</h1><p>Two optional learning paths to understand the terminal and options—without trading strategies.</p></div>
      <div className="training-total-progress"><span>LOCAL PROGRESS</span><b>{totalCompleted} / {allTrainingLessons.length} LESSONS</b></div>
    </header>

    {lastLesson && <button type="button" className="training-resume-line" onClick={() => showLesson(lastLesson.id)}>
      <span>RESUME LAST LESSON</span><b>{lessonNumber(lastLesson)} · {lastLesson.title}</b><em>Continue</em>
    </button>}

    <section className="training-course-register" aria-label="Academy courses">
      <CourseBand course={trainingCourses.optionmesh} progress={state.progress} onStart={() => startCourse('optionmesh')} onProgram={() => showProgram('optionmesh')} />
      <CourseBand course={trainingCourses.options} progress={state.progress} onStart={() => startCourse('options')} onProgram={() => showProgram('options')} />
    </section>

    <section className="training-quick-find">
      <label htmlFor="training-search"><span>QUICK REFERENCE</span><input id="training-search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search IV, DTE, GEX, a screen or a formula" /></label>
      {query && <div className="training-search-results" role="listbox" aria-label="Training search results">
        {matchingLessons.length ? matchingLessons.map((lesson) => <button type="button" role="option" aria-selected="false" key={lesson.id} onClick={() => showLesson(lesson.id)}><span>{lessonNumber(lesson)}</span><b>{lesson.title}</b><em>{courseForLesson(lesson.id) === 'optionmesh' ? 'OptionMesh' : 'Options'} · {lesson.durationMinutes} min</em></button>) : <p>No lesson matches this search.</p>}
      </div>}
    </section>
  </main>

  if (view === 'program') {
    const courseProgress = progressForCourse(course, state.progress)
    return <main className="training-page training-program-page">
      <header className="training-page-header training-program-header">
        <div><button type="button" className="training-back" onClick={() => setView('hub')}><ArrowIcon />Both courses</button><h1>{course.title}</h1><p>{course.description}</p></div>
        <div className="training-total-progress"><span>{course.level.toUpperCase()}</span><b>{course.lessons.length} LESSONS · {formatCourseDuration(course.durationMinutes)}</b><em>{courseProgress.completed} completed</em></div>
      </header>
      <nav className="training-program-filters" aria-label="Filter syllabus">
        {([
          ['all', 'All'], ['not-started', 'Not started'], ['in-progress', 'In progress'], ['completed', 'Completed'], ['notes', 'With notes'],
        ] as Array<[ProgramFilter, string]>).map(([id, label]) => <button type="button" key={id} className={filter === id ? 'is-active' : ''} onClick={() => setFilter(id)}>{label}</button>)}
      </nav>
      <div className="training-program-register">
        {course.parts.map((part) => {
          const visible = part.lessons.filter((lesson) => programLessons.includes(lesson))
          if (!visible.length) return null
          return <section key={part.id}>
            <header><span>{Number(part.id) + 1}</span><h2>{part.title}</h2><b>{part.lessons.length} lessons</b></header>
            <div>{visible.map((lesson) => <button type="button" key={lesson.id} onClick={() => showLesson(lesson.id)}><span className={`training-status-dot is-${state.progress[lesson.id] ?? 'not-started'}`} aria-hidden="true" /><b>{lessonNumber(lesson)}</b><strong>{lesson.title}</strong><em>{lesson.durationMinutes} min</em><span>{statusLabel(state.progress[lesson.id])}</span></button>)}
              <div className="training-program-revision"><div><span>CHAPTER {Number(part.id) + 1} REVISION</span><p>Academic revision booklet · printable PDF or editable Markdown</p></div><RevisionSheetLinks courseId={course.id} partId={part.id} compact /></div>
            </div>
          </section>
        })}
        {!programLessons.length && <p className="training-empty-state">No lesson matches this filter.</p>}
      </div>
    </main>
  }

  if (!activeLesson) return <main className="training-page"><p className="training-empty-state">This lesson could not be found. Return to the syllabus to continue.</p><button type="button" onClick={() => setView('hub')}>Back to training</button></main>

  const progress = progressForCourse(course, state.progress)
  const completed = state.progress[activeLesson.id] === 'completed'
  const activePart = course.parts.find((part) => part.id === activeLesson.partId)
  const isPartFinalLesson = activePart?.lessons.at(-1)?.id === activeLesson.id
  return <main className="training-reader-page">
    <header className="training-reader-bar">
      <div className="training-reader-crumbs"><button type="button" onClick={() => setView('hub')}>Academy</button><span>/</span><button type="button" onClick={() => showProgram(course.id)}>{course.title}</button><span>/</span><b>{lessonNumber(activeLesson)}</b></div>
      <div className="training-reader-progress"><span>{progress.completed}/{course.lessons.length}</span><div className="training-progress-track" role="progressbar" aria-label="Course progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress.percent}><span style={{ width: `${progress.percent}%` }} /></div></div>
      <div className="training-reader-actions">
        <button type="button" disabled={!previousLesson} onClick={() => previousLesson && showLesson(previousLesson.id)}>Previous</button>
        <button type="button" className={completed ? 'is-completed' : ''} onClick={() => toggleCompleted(activeLesson.id)}>{completed ? 'Lesson completed' : 'Mark as completed'}</button>
        <button type="button" disabled={!nextLesson} onClick={() => nextLesson && showLesson(nextLesson.id)}>Next</button>
        <button ref={notesToggleRef} type="button" className="training-notes-toggle" aria-expanded={notesOpen} aria-controls="training-notes" onClick={() => setNotesOpen((value) => !value)}>My notes</button>
        {saveStatus === 'error' && <button type="button" className="training-save-error" onClick={retrySave}>Not saved · Retry</button>}
      </div>
    </header>

    <div className="training-reader-layout">
      <nav className="training-syllabus" data-ui-scroll-key={`syllabus-${courseId}`} aria-label={`${course.title} syllabus`}>
        <button type="button" className="training-syllabus-course" onClick={() => showProgram(course.id)}><span>SYLLABUS</span><b>{course.title}</b></button>
        {course.parts.map((part) => <details key={part.id} open={part.id === activeLesson.partId}>
          <summary><span>{Number(part.id) + 1}</span><b>{part.title}</b></summary>
          <div>{part.lessons.map((lesson) => <button type="button" key={lesson.id} className={lesson.id === activeLesson.id ? 'is-active' : ''} aria-current={lesson.id === activeLesson.id ? 'page' : undefined} onClick={() => showLesson(lesson.id)}><span className={`training-status-dot is-${state.progress[lesson.id] ?? 'not-started'}`} /><b>{lessonNumber(lesson)}</b><em>{lesson.durationMinutes}m</em></button>)}</div>
        </details>)}
      </nav>

      <article ref={readingRef} className="training-reading-pane" data-ui-scroll-key={`reading-${activeLessonId}`}>
        {onReturnToModule && <button type="button" className="training-context-return" onClick={onReturnToModule}><ArrowIcon />Back to {returnLabel ?? 'the module'}</button>}
        <header className="training-lesson-header">
          <h1>{activeLesson.title}</h1>
          <p>Chapter {Number(activeLesson.partId) + 1} · {activeLesson.partTitle}</p>
          <dl><div><dt>DURATION</dt><dd>{activeLesson.durationMinutes} min</dd></div><div><dt>LESSON</dt><dd>{lessonNumber(activeLesson)}</dd></div>{activeLesson.formulaRefs && <div><dt>FORMULAS</dt><dd>{activeLesson.formulaRefs}</dd></div>}<div><dt>STATUS</dt><dd>{statusLabel(state.progress[activeLesson.id])}</dd></div></dl>
        </header>
        <TrainingLessonVisual lesson={activeLesson} />
        <section className="training-markdown"><LessonMarkdown lesson={activeLesson} /></section>
        {isPartFinalLesson && activePart && <section className="training-revision-panel" aria-labelledby="training-revision-title">
          <div><span>END OF CHAPTER {Number(activePart.id) + 1}</span><h2 id="training-revision-title">Chapter revision sheet</h2><p>Review the course essentials, relevant formulas, common misconceptions, structured notes and one-page summary. The A4 PDF is ready to print; the Markdown file stays editable.</p></div>
          <RevisionSheetLinks courseId={course.id} partId={activePart.id} />
        </section>}
        <footer className="training-lesson-footer"><button type="button" disabled={!previousLesson} onClick={() => previousLesson && showLesson(previousLesson.id)}><ArrowIcon />{previousLesson?.title ?? 'Start of course'}</button><button type="button" disabled={!nextLesson} onClick={() => nextLesson && showLesson(nextLesson.id)}>{nextLesson?.title ?? 'End of course'}<ArrowIcon direction="right" /></button></footer>
      </article>

      <aside ref={notesRef} id="training-notes" className={`training-notes-pane${notesOpen ? ' is-open' : ''}`} aria-label="My notes"
        inert={notesOverlay && !notesOpen} aria-hidden={notesOverlay && !notesOpen ? true : undefined}
        role={notesOverlay && notesOpen ? 'dialog' : undefined} aria-modal={notesOverlay && notesOpen ? true : undefined}>
        <header><div><span>MY NOTES</span><b>{lessonNumber(activeLesson)}</b></div><button ref={closeNotesRef} type="button" onClick={() => setNotesOpen(false)} aria-label="Close notes"><CloseIcon /></button></header>
        <p>Your notes stay on this device. They do not create a signal or recommendation.</p>
        <textarea value={state.notes[activeLesson.id] ?? ''} onChange={(event) => saveNote(activeLesson.id, event.target.value)} placeholder="Write a definition, question or point to review…" aria-label={`Notes for Lesson ${lessonNumber(activeLesson)}`} />
        <span className="training-note-state" role="status" aria-live="polite">{saveStatus === 'saving' ? 'SAVING…' : saveStatus === 'saved' ? 'SAVED ON THIS DEVICE' : saveStatus === 'error' ? 'NOT SAVED · DRAFT KEPT IN THIS SESSION' : 'NOTES ARE SAVED AUTOMATICALLY ON THIS DEVICE'}</span>
        {saveStatus === 'error' && <button type="button" className="training-note-retry" onClick={retrySave}>Retry saving</button>}
        <dl><div><dt>CHAPTER</dt><dd>{Number(activeLesson.partId) + 1}</dd></div><div><dt>LESSON</dt><dd>{lessonNumber(activeLesson)}</dd></div><div><dt>POSITION</dt><dd>{activeIndex + 1} / {course.lessons.length}</dd></div></dl>
      </aside>
    </div>
  </main>
}
