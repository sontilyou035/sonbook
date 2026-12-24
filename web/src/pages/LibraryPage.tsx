import {
  useCallback,
  useEffect,
  useId,
  useState,
  type ChangeEvent,
} from 'react'
import { Link } from 'react-router-dom'

import {
  describeError,
  getGeneration,
  listBooks,
  setGenerationPaused,
  uploadBook,
} from '../api'
import {
  generationAction,
  generationButtonLabel,
  generationLabel,
} from '../generation'
import type { Book, BookProgress, GenerationStatus } from '../types'

function statusLabel(book: Book): string {
  if (book.status === 'ready') {
    return '可读'
  }
  if (book.status === 'failed') {
    return '导入失败'
  }
  return '准备中…'
}

function progressLabel(progress: BookProgress): string {
  if (progress.chapterOrdinal === null || progress.sentenceOrdinal === null) {
    return '尚未开始听'
  }
  const chapter =
    progress.chapterTitle ?? `第 ${progress.chapterOrdinal + 1} 章`
  return `上次听到：${chapter} · 第 ${progress.sentenceOrdinal + 1} 句`
}

function BookCover({ book }: { book: Book }) {
  if (book.coverUrl) {
    return (
      <img
        className="book-cover"
        src={book.coverUrl}
        alt={`《${book.title}》的封面`}
      />
    )
  }
  return (
    <div
      className="book-cover book-cover-empty"
      role="img"
      aria-label={`《${book.title}》暂无封面`}
    >
      暂无封面
    </div>
  )
}

export function LibraryPage() {
  const inputId = useId()
  const [books, setBooks] = useState<Book[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploading, setUploading] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [generation, setGeneration] = useState<
    Record<string, GenerationStatus>
  >({})
  const [generationBusy, setGenerationBusy] = useState<
    Record<string, boolean>
  >({})

  const refreshBooks = useCallback(async (silent = false) => {
    try {
      setBooks(await listBooks())
      setLoadError(null)
    } catch (error) {
      if (!silent) {
        setLoadError(describeError(error))
      }
    }
  }, [])

  useEffect(() => {
    void refreshBooks()
  }, [refreshBooks])

  const hasImporting = books?.some((book) => book.status === 'importing') ?? false
  const readyBookIds = (books ?? [])
    .filter((book) => book.status === 'ready')
    .map((book) => book.id)
  const readyBookKey = readyBookIds.join(',')

  useEffect(() => {
    if (!hasImporting) {
      return
    }
    const timer = window.setInterval(() => {
      void refreshBooks(true)
    }, 400)
    return () => window.clearInterval(timer)
  }, [hasImporting, refreshBooks])

  const refreshGeneration = useCallback(async (ids: string[]) => {
    if (ids.length === 0) {
      setGeneration({})
      return
    }
    const loaded = await Promise.all(
      ids.map(async (id) => {
        try {
          return [id, await getGeneration(id)] as const
        } catch {
          return null
        }
      }),
    )
    setGeneration((previous) => {
      const next: Record<string, GenerationStatus> = {}
      for (const id of ids) {
        if (previous[id]) {
          next[id] = previous[id]
        }
      }
      for (const item of loaded) {
        if (item) {
          next[item[0]] = item[1]
        }
      }
      return next
    })
  }, [])

  useEffect(() => {
    void refreshGeneration(readyBookKey ? readyBookKey.split(',') : [])
  }, [readyBookKey, refreshGeneration])

  const hasGeneratingBook = readyBookIds.some((id) => {
    const status = generation[id]
    return status === undefined || status.status === 'generating'
  })

  useEffect(() => {
    if (!hasGeneratingBook) {
      return
    }
    const timer = window.setInterval(() => {
      void refreshGeneration(readyBookKey ? readyBookKey.split(',') : [])
    }, 500)
    return () => window.clearInterval(timer)
  }, [hasGeneratingBook, readyBookKey, refreshGeneration])

  const toggleGeneration = useCallback(
    async (bookId: string) => {
      const current = generation[bookId]
      const action = current ? generationAction(current) : null
      if (!action) {
        return
      }
      setGenerationBusy((previous) => ({ ...previous, [bookId]: true }))
      try {
        const updated = await setGenerationPaused(
          bookId,
          action === 'pause',
        )
        setGeneration((previous) => ({ ...previous, [bookId]: updated }))
      } catch (error) {
        setLoadError(describeError(error))
      } finally {
        setGenerationBusy((previous) => ({ ...previous, [bookId]: false }))
      }
    },
    [generation],
  )

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const file = input.files?.[0]
    input.value = ''
    if (!file) {
      return
    }
    setUploadError(null)
    setNotice(null)
    setUploading(file.name)
    try {
      const result = await uploadBook(file)
      if (result.duplicate) {
        setNotice(`《${result.book.title}》已经在书库中了。`)
      }
      await refreshBooks(true)
    } catch (error) {
      setUploadError(describeError(error))
      await refreshBooks(true)
    } finally {
      setUploading(null)
    }
  }

  return (
    <main className="library-page">
      <header className="library-header">
        <div>
          <p className="eyebrow">本地听书</p>
          <h1>Sonbook</h1>
          <p className="tagline">只属于你的 EPUB 听书器，书里的文字留在这台 Mac 上。</p>
        </div>
        <div className="upload-area">
          <input
            id={inputId}
            className="visually-hidden"
            type="file"
            accept=".epub,application/epub+zip"
            onChange={handleUpload}
            disabled={uploading !== null}
          />
          <label
            htmlFor={inputId}
            className={`upload-button${uploading ? ' is-busy' : ''}`}
            aria-disabled={uploading ? 'true' : undefined}
          >
            {uploading ? '正在上传…' : '上传 EPUB'}
          </label>
          {uploading ? (
            <p className="uploading-status" role="status">
              正在导入 {uploading}…
            </p>
          ) : null}
        </div>
      </header>

      <div className="messages">
        {uploadError ? (
          <p className="alert" role="alert">
            {uploadError}
          </p>
        ) : null}
        {notice ? (
          <p className="notice" role="status">
            {notice}
          </p>
        ) : null}
        {loadError ? (
          <p className="alert" role="alert">
            {loadError}
          </p>
        ) : null}
      </div>

      <section aria-labelledby="library-title">
        <h2 id="library-title" className="section-title">
          我的书库
        </h2>
        {books === null ? (
          loadError === null ? (
            <p className="empty-library" role="status">
              正在打开书库…
            </p>
          ) : null
        ) : books.length === 0 ? (
          <p className="empty-library">
            书库还空着，先上传一本 EPUB 开始阅读。
          </p>
        ) : (
          <ul className="book-grid">
            {books.map((book) => {
              const status = generation[book.id]
              const action = status ? generationAction(status) : null
              return (
                <li key={book.id}>
                  {book.status === 'ready' ? (
                    <div className="book-card-shell">
                      <Link
                        to={`/books/${book.id}`}
                        className="book-card book-card-link"
                        aria-label={`打开《${book.title}》`}
                      >
                        <BookCardContent book={book} generation={status} />
                      </Link>
                      {action !== null ? (
                        <button
                          type="button"
                          className="generation-toggle"
                          disabled={generationBusy[book.id] === true}
                          onClick={() => void toggleGeneration(book.id)}
                        >
                          {generationButtonLabel(action)}
                        </button>
                      ) : null}
                    </div>
                  ) : (
                    <div className="book-card book-card-static">
                      <BookCardContent book={book} />
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </section>
    </main>
  )
}

function BookCardContent({
  book,
  generation,
}: {
  book: Book
  generation?: GenerationStatus
}) {
  return (
    <>
      <div className="book-cover-frame">
        <BookCover book={book} />
      </div>
      <div className="book-info">
        <h3 className="book-title">{book.title}</h3>
        {book.author ? <p className="book-author">{book.author}</p> : null}
        <div className="book-meta-row">
          <span className={`book-status book-status-${book.status}`}>
            {statusLabel(book)}
          </span>
          {book.status === 'ready' && book.chapterCount > 0 ? (
            <span className="book-chapters">共 {book.chapterCount} 章</span>
          ) : null}
        </div>
        {book.status === 'failed' && book.error ? (
          <p className="book-error">{book.error}</p>
        ) : null}
        {book.status === 'ready' ? (
          <p className="book-progress">{progressLabel(book.progress)}</p>
        ) : null}
        {book.status === 'ready' && generation ? (
          <p className={`book-generation book-generation-${generation.status}`}>
            {generationLabel(generation)}
            {generation.failed > 0 && generation.lastError ? (
              <span className="generation-error">
                {' '}
                · {generation.lastError}
              </span>
            ) : null}
          </p>
        ) : null}
      </div>
    </>
  )
}
