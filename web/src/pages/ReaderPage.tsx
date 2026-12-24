import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { describeError, getBook, getChapter, getPlayback, listChapters } from '../api'
import {
  applyFontSize,
  applyTheme,
  readFontSize,
  readTheme,
  saveFontSize,
  saveTheme,
  type FontSize,
  type Theme,
} from '../preferences'
import type {
  Book,
  Chapter,
  ChapterSummary,
  Paragraph,
  Sentence,
} from '../types'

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

function renderChapterBody(
  chapter: Chapter,
  playback: PlaybackView,
): ReactNode[] {
  const paragraphs = new Map(
    chapter.paragraphs.map((paragraph) => [paragraph.ordinal, paragraph]),
  )
  const blocks =
    chapter.blocks.length > 0
      ? chapter.blocks
      : chapter.paragraphs.map((paragraph) => ({
          type: 'paragraph' as const,
          paragraphOrdinal: paragraph.ordinal,
        }))
  return blocks.map((block, index) => {
    if (block.type === 'image') {
      return (
        <figure key={`image-${index}-${block.src}`} className="chapter-figure">
          <img src={block.src} alt={block.alt} loading="lazy" />
        </figure>
      )
    }
    const paragraph = paragraphs.get(block.paragraphOrdinal)
    if (!paragraph) {
      return null
    }
    return (
      <p key={`paragraph-${paragraph.ordinal}`} className="chapter-paragraph">
        {renderParagraph(paragraph, playback)}
      </p>
    )
  })
}

export function ReaderPage() {
  const { bookId, ordinal: ordinalParam } = useParams<{
    bookId: string
    ordinal: string
  }>()
  const navigate = useNavigate()
  const parsedOrdinal = ordinalParam === undefined ? 0 : Number(ordinalParam)
  const ordinalIsValid = Number.isInteger(parsedOrdinal) && parsedOrdinal >= 0
  const ordinal = ordinalIsValid ? parsedOrdinal : 0

  const [book, setBook] = useState<Book | null>(null)
  const [chapters, setChapters] = useState<ChapterSummary[] | null>(null)
  const [chapter, setChapter] = useState<Chapter | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [activeSentenceId, setActiveSentenceId] = useState<string | null>(null)
  const [pendingSentenceId, setPendingSentenceId] = useState<string | null>(null)
  const [playErrors, setPlayErrors] = useState<Record<string, string>>({})
  const requestRef = useRef(0)
  const abortRef = useRef<AbortController | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [tocOpen, setTocOpen] = useState(false)
  const [fontSize, setFontSize] = useState<FontSize>(() => readFontSize())
  const [theme, setTheme] = useState<Theme>(() => readTheme())

  useEffect(() => {
    applyTheme(theme)
    saveTheme(theme)
  }, [theme])

  useEffect(() => {
    applyFontSize(fontSize)
    saveFontSize(fontSize)
  }, [fontSize])

  useEffect(() => {
    if (!bookId) {
      setError('缺少书籍编号')
      setLoading(false)
      return
    }
    if (!ordinalIsValid) {
      setError('找不到这一章')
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
    Promise.all([getBook(bookId), listChapters(bookId), getChapter(bookId, ordinal)])
      .then(([nextBook, nextChapters, nextChapter]) => {
        if (cancelled) {
          return
        }
        setBook(nextBook)
        setChapters(nextChapters)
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
  }, [bookId, ordinal, ordinalIsValid])

  function openChapter(nextOrdinal: number) {
    if (!bookId) {
      return
    }
    setTocOpen(false)
    navigate(`/books/${bookId}/chapters/${nextOrdinal}`)
  }

  const chapterCount = chapters?.length ?? 0
  const previousOrdinal = ordinal > 0 ? ordinal - 1 : null
  const nextOrdinal = ordinal + 1 < chapterCount ? ordinal + 1 : null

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
        <div className="reader-header-top">
          <Link to="/" className="back-link">
            ← 返回书库
          </Link>
          {book ? <p className="reader-book">{book.title}</p> : null}
        </div>
        <div className="reader-toolbar">
          <button
            type="button"
            className="toolbar-button"
            onClick={() => setTocOpen((open) => !open)}
            aria-expanded={tocOpen}
            aria-controls="chapter-toc"
          >
            目录
          </button>
          {previousOrdinal !== null ? (
            <button
              type="button"
              className="toolbar-button"
              onClick={() => openChapter(previousOrdinal)}
            >
              上一章
            </button>
          ) : null}
          {nextOrdinal !== null ? (
            <button
              type="button"
              className="toolbar-button"
              onClick={() => openChapter(nextOrdinal)}
            >
              下一章
            </button>
          ) : null}
          <label className="preference-control">
            <span>字号</span>
            <select
              aria-label="字号"
              value={fontSize}
              onChange={(event) => setFontSize(event.target.value as FontSize)}
            >
              <option value="small">小</option>
              <option value="medium">标准</option>
              <option value="large">大</option>
            </select>
          </label>
          <label className="preference-control">
            <span>主题</span>
            <select
              aria-label="主题"
              value={theme}
              onChange={(event) => setTheme(event.target.value as Theme)}
            >
              <option value="light">浅色</option>
              <option value="dark">深色</option>
            </select>
          </label>
        </div>
      </header>

      {tocOpen ? (
        <nav id="chapter-toc" className="toc-panel" aria-label="目录">
          <h2 className="toc-heading">目录</h2>
          {chapters ? (
            <ol className="toc-list">
              {chapters.map((summary) => (
                <li key={summary.ordinal}>
                  <Link
                    to={`/books/${bookId}/chapters/${summary.ordinal}`}
                    className="toc-link"
                    aria-current={summary.ordinal === ordinal ? 'page' : undefined}
                    onClick={() => setTocOpen(false)}
                  >
                    {summary.title}
                  </Link>
                </li>
              ))}
            </ol>
          ) : null}
        </nav>
      ) : null}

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
            {renderChapterBody(chapter, playback)}
          </div>
        </article>
      ) : null}
      <audio ref={audioRef} preload="auto" hidden />
    </main>
  )
}
