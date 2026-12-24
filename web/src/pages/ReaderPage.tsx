import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'

import { describeError, getBook, getChapter, getPlayback } from '../api'
import type { Book, Chapter, Paragraph, Sentence } from '../types'

type PlaybackView = {
  activeId: string | null
  pendingId: string | null
  errors: Record<string, string>
  onPlay: (sentence: Sentence) => void
}

function renderParagraph(
  paragraph: Paragraph,
  playback: PlaybackView,
): ReactNode[] {
  if (paragraph.sentences.length === 0) {
    return [paragraph.text]
  }
  const nodes: ReactNode[] = []
  let cursor = 0
  for (const sentence of paragraph.sentences) {
    if (sentence.startOffset > cursor) {
      nodes.push(
        <Fragment key={`gap-${sentence.ordinal}`}>
          {paragraph.text.slice(cursor, sentence.startOffset)}
        </Fragment>,
      )
    }
    const isReading = playback.activeId === sentence.id
    const isPending = playback.pendingId === sentence.id
    const error = playback.errors[sentence.id]
    nodes.push(
      <Fragment key={sentence.id}>
        <span
          className={`sentence${isReading ? ' is-reading' : ''}${isPending ? ' is-pending' : ''}`}
          data-sentence-id={sentence.id}
          data-reading={isReading ? 'true' : undefined}
          role="button"
          tabIndex={0}
          aria-label={`播放句子：${sentence.text}`}
          onClick={() => playback.onPlay(sentence)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' || event.key === ' ') {
              event.preventDefault()
              playback.onPlay(sentence)
            }
          }}
        >
          {paragraph.text.slice(sentence.startOffset, sentence.endOffset)}
        </span>
        {error ? (
          <span className="sentence-error" role="alert">
            {error}
            <button
              type="button"
              className="sentence-retry"
              onClick={() => playback.onPlay(sentence)}
            >
              重试
            </button>
          </span>
        ) : null}
      </Fragment>,
    )
    cursor = sentence.endOffset
  }
  if (cursor < paragraph.text.length) {
    nodes.push(
      <Fragment key="gap-tail">{paragraph.text.slice(cursor)}</Fragment>,
    )
  }
  return nodes
}

export function ReaderPage() {
  const { bookId } = useParams<{ bookId: string }>()
  const [book, setBook] = useState<Book | null>(null)
  const [chapter, setChapter] = useState<Chapter | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeSentenceId, setActiveSentenceId] = useState<string | null>(null)
  const [pendingSentenceId, setPendingSentenceId] = useState<string | null>(null)
  const [playErrors, setPlayErrors] = useState<Record<string, string>>({})
  const requestRef = useRef(0)
  const abortRef = useRef<AbortController | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)

  useEffect(() => {
    if (!bookId) {
      setError('缺少书籍编号')
      setLoading(false)
      return
    }
    let cancelled = false
    requestRef.current += 1
    abortRef.current?.abort()
    setActiveSentenceId(null)
    setPendingSentenceId(null)
    setPlayErrors({})
    const audio = audioRef.current
    if (audio) {
      audio.pause()
      audio.removeAttribute('src')
      audio.load()
    }
    setLoading(true)
    setError(null)
    Promise.all([getBook(bookId), getChapter(bookId, 0)])
      .then(([nextBook, nextChapter]) => {
        if (cancelled) {
          return
        }
        setBook(nextBook)
        setChapter(nextChapter)
      })
      .catch((caught: unknown) => {
        if (!cancelled) {
          setError(describeError(caught))
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [bookId])

  useEffect(() => {
    return () => {
      requestRef.current += 1
      abortRef.current?.abort()
      audioRef.current?.pause()
    }
  }, [])

  async function playSentence(sentence: Sentence) {
    if (!bookId || !chapter) {
      return
    }
    const requestId = requestRef.current + 1
    requestRef.current = requestId
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const audio = audioRef.current
    if (audio) {
      audio.pause()
      audio.removeAttribute('src')
      audio.load()
      audio.onended = null
      audio.onerror = null
    }
    setActiveSentenceId(sentence.id)
    setPendingSentenceId(sentence.id)
    setPlayErrors((previous) => {
      if (!(sentence.id in previous)) {
        return previous
      }
      const next = { ...previous }
      delete next[sentence.id]
      return next
    })
    try {
      const playback = await getPlayback(
        bookId,
        chapter.ordinal,
        sentence.ordinal,
        controller.signal,
      )
      if (requestId !== requestRef.current) {
        return
      }
      setPendingSentenceId(null)
      if (!audio) {
        return
      }
      audio.src = playback.audioUrl
      audio.onended = () => {
        if (requestId !== requestRef.current) {
          return
        }
        setActiveSentenceId(null)
      }
      audio.onerror = () => {
        if (requestId !== requestRef.current) {
          return
        }
        setActiveSentenceId(null)
        setPlayErrors((previous) => ({
          ...previous,
          [sentence.id]: '朗读播放失败，请重试',
        }))
      }
      try {
        await audio.play()
      } catch (caught) {
        if (requestId !== requestRef.current) {
          return
        }
        setActiveSentenceId(null)
        setPlayErrors((previous) => ({
          ...previous,
          [sentence.id]: describeError(caught),
        }))
      }
    } catch (caught) {
      if (requestId !== requestRef.current) {
        return
      }
      setPendingSentenceId(null)
      setActiveSentenceId(null)
      setPlayErrors((previous) => ({
        ...previous,
        [sentence.id]: describeError(caught),
      }))
    }
  }

  const playback: PlaybackView = {
    activeId: activeSentenceId,
    pendingId: pendingSentenceId,
    errors: playErrors,
    onPlay: (sentence) => {
      void playSentence(sentence)
    },
  }

  return (
    <main className="reader-page">
      <header className="reader-header">
        <Link to="/" className="back-link">
          ← 返回书库
        </Link>
        {book ? <p className="reader-book">{book.title}</p> : null}
      </header>

      {loading ? (
        <p className="reader-loading" role="status">
          正在打开章节…
        </p>
      ) : error ? (
        <div className="reader-error-box">
          <p role="alert">{error}</p>
          <Link to="/" className="back-link">
            ← 返回书库
          </Link>
        </div>
      ) : chapter ? (
        <article className="chapter">
          <h1 className="chapter-title">{chapter.title}</h1>
          {pendingSentenceId ? (
            <p className="reader-status" role="status">
              正在准备朗读…
            </p>
          ) : null}
          <div className="chapter-body">
            {chapter.paragraphs.map((paragraph) => (
              <p key={paragraph.ordinal} className="chapter-paragraph">
                {renderParagraph(paragraph, playback)}
              </p>
            ))}
          </div>
        </article>
      ) : null}
      <audio ref={audioRef} preload="auto" hidden />
    </main>
  )
}
