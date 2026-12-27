import type {
  Book,
  BookProgress,
  Chapter,
  ChapterSummary,
  ChapterView,
  GenerationStatus,
  Playback,
} from './types'

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function describeError(error: unknown): string {
  if (error instanceof Error && error.message) {
    return error.message
  }
  return '发生了未知错误'
}

async function fail(response: Response): Promise<never> {
  let detail = `请求失败（${response.status}）`
  try {
    const body: unknown = await response.json()
    if (
      body !== null &&
      typeof body === 'object' &&
      'detail' in body &&
      typeof body.detail === 'string'
    ) {
      detail = body.detail
    }
  } catch {
    // The response did not contain a JSON error body.
  }
  throw new ApiError(detail, response.status)
}

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: { Accept: 'application/json' },
    ...init,
  })
  if (!response.ok) {
    return fail(response)
  }
  return (await response.json()) as T
}

export async function listBooks(): Promise<Book[]> {
  const data = await getJson<{ books: Book[] }>('/api/books')
  return data.books
}

export async function getBook(bookId: string): Promise<Book> {
  return getJson<Book>(`/api/books/${encodeURIComponent(bookId)}`)
}

export async function getProgress(bookId: string): Promise<BookProgress> {
  return getJson<BookProgress>(
    `/api/books/${encodeURIComponent(bookId)}/progress`,
  )
}

export async function saveChapterView(
  bookId: string,
  chapterOrdinal: number,
): Promise<ChapterView> {
  return getJson<ChapterView>(
    `/api/books/${encodeURIComponent(bookId)}/view`,
    {
      method: 'PUT',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ chapterOrdinal }),
    },
  )
}

export async function saveProgress(
  bookId: string,
  progress: {
    chapterOrdinal: number
    sentenceOrdinal: number
    offsetMs: number
  },
  options: { keepalive?: boolean } = {},
): Promise<BookProgress> {
  return getJson<BookProgress>(
    `/api/books/${encodeURIComponent(bookId)}/progress`,
    {
      method: 'PUT',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(progress),
      keepalive: options.keepalive,
    },
  )
}

export async function getChapter(
  bookId: string,
  ordinal: number,
): Promise<Chapter> {
  return getJson<Chapter>(
    `/api/books/${encodeURIComponent(bookId)}/chapters/${ordinal}`,
  )
}

export async function getChapterAnimation(
  bookId: string,
  ordinal: number,
): Promise<string | null> {
  const response = await fetch(
    `/api/books/${encodeURIComponent(bookId)}/chapters/${ordinal}/animation`,
    {
      headers: { Accept: 'text/html' },
      cache: 'no-store',
    },
  )
  if (response.status === 404) {
    return null
  }
  if (!response.ok) {
    return fail(response)
  }
  return response.text()
}

export async function getPlayback(
  bookId: string,
  chapterOrdinal: number,
  sentenceOrdinal: number,
  options: {
    signal?: AbortSignal
    maxMs?: number
    offsetMs?: number
    priority?: 'user' | 'prefetch' | 'background'
  } = {},
): Promise<Playback> {
  const query = new URLSearchParams({ from: String(sentenceOrdinal) })
  if (options.maxMs !== undefined) {
    query.set('maxMs', String(options.maxMs))
  }
  if (options.offsetMs) {
    query.set('offsetMs', String(options.offsetMs))
  }
  if (options.priority) {
    query.set('priority', options.priority)
  }
  return getJson<Playback>(
    `/api/books/${encodeURIComponent(bookId)}/chapters/${chapterOrdinal}/playback?${query.toString()}`,
    { cache: 'no-store', signal: options.signal },
  )
}

export async function getGeneration(bookId: string): Promise<GenerationStatus> {
  return getJson<GenerationStatus>(
    `/api/books/${encodeURIComponent(bookId)}/generation`,
  )
}

export async function setGenerationPaused(
  bookId: string,
  paused: boolean,
): Promise<GenerationStatus> {
  return getJson<GenerationStatus>(
    `/api/books/${encodeURIComponent(bookId)}/generation/${paused ? 'pause' : 'resume'}`,
    { method: 'POST' },
  )
}

export async function listChapters(bookId: string): Promise<ChapterSummary[]> {
  const data = await getJson<{ chapters: ChapterSummary[] }>(
    `/api/books/${encodeURIComponent(bookId)}/chapters`,
  )
  return data.chapters
}

export async function uploadBook(
  file: File,
): Promise<{ book: Book; duplicate: boolean }> {
  const form = new FormData()
  form.append('file', file)
  const response = await fetch('/api/books', { method: 'POST', body: form })
  if (!response.ok) {
    return fail(response)
  }
  const book = (await response.json()) as Book
  return { book, duplicate: response.status === 200 }
}
