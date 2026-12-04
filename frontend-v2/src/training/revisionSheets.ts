import type { TrainingCourseId } from './content'

export type RevisionSheetLinks = {
  stem: string
  pdfUrl: string
  markdownUrl: string
  pdfName: string
  markdownName: string
}

export function revisionSheetStem(courseId: TrainingCourseId, partId: string) {
  const chapterNumber = String(Number(partId) + 1).padStart(2, '0')
  return `optionmesh-revision-${courseId}-chapter-${chapterNumber}`
}

export function revisionSheetLinks(courseId: TrainingCourseId, partId: string): RevisionSheetLinks {
  const stem = revisionSheetStem(courseId, partId)
  return {
    stem,
    pdfUrl: `/training/revision-sheets/${stem}.pdf`,
    markdownUrl: `/training/revision-sheets/${stem}.md`,
    pdfName: `${stem}.pdf`,
    markdownName: `${stem}.md`,
  }
}

export function revisionSheetAsset(courseId: TrainingCourseId, partId: string, format: 'pdf' | 'md') {
  const links = revisionSheetLinks(courseId, partId)
  return format === 'pdf'
    ? { href: links.pdfUrl, filename: links.pdfName, format }
    : { href: links.markdownUrl, filename: links.markdownName, format }
}
