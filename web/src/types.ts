export type BookStatus = 'importing' | 'ready' | 'failed'

export type GenerationState = 'generating' | 'paused' | 'completed'

export interface GenerationStatus {
  bookId: string
  status: GenerationState
  paused: boolean
  total: number
  generated: number
  failed: number
  pending: number
  lastError: string | null
}

export interface BookProgress {
  bookId: string
  chapterOrdinal: number | null
  chapterTitle: string | null
  sentenceOrdinal: number | null
  offsetMs: number | null
  updatedAt: string | null
}

export interface ChapterView {
  bookId: string
  chapterOrdinal: number
  updatedAt: string
}

export interface Book {
  id: string
  title: string
  author: string | null
  coverUrl: string | null
  status: BookStatus
  error: string | null
  chapterCount: number
  progress: BookProgress
}

export interface Sentence {
  id: string
  ordinal: number
  text: string
  startOffset: number
  endOffset: number
}

export interface Paragraph {
  ordinal: number
  text: string
  sentences: Sentence[]
}

export interface ParagraphBlock {
  type: 'paragraph'
  paragraphOrdinal: number
}

export interface ImageBlock {
  type: 'image'
  src: string
  alt: string
  mediaType: string
}

export type ChapterBlock = ParagraphBlock | ImageBlock

export interface ChapterSummary {
  ordinal: number
  title: string
  paragraphCount: number
  sentenceCount: number
}

export interface Chapter {
  bookId: string
  ordinal: number
  title: string
  paragraphs: Paragraph[]
  blocks: ChapterBlock[]
}

export interface PlaybackTimelineEntry {
  sentenceOrdinal: number
  startMs: number
  endMs: number
}

export interface PlaybackCursor {
  sentenceOrdinal: number
  offsetMs: number
}

export interface Playback {
  bookId: string
  chapterOrdinal: number
  sentenceId: string
  audioUrl: string
  mediaType: string
  durationMs: number
  timeline: PlaybackTimelineEntry[]
  next: PlaybackCursor | null
  chapterEnd: boolean
  nextChapterOrdinal: number | null
}
