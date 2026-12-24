export type BookStatus = 'importing' | 'ready' | 'failed'

export interface Book {
  id: string
  title: string
  author: string | null
  coverUrl: string | null
  status: BookStatus
  error: string | null
  chapterCount: number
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

export interface Chapter {
  bookId: string
  ordinal: number
  title: string
  paragraphs: Paragraph[]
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
