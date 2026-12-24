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
