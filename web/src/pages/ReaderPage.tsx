import {
  Fragment,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import {
  describeError,
  getBook,
  getChapter,
  getChapterAnimation,
  getProgress,
  listChapters,
  saveChapterView,
} from '../api'
import { useAutoFollow } from '../autoFollow'
import {
  generationAction,
  generationButtonLabel,
  generationLabel,
} from '../generation'
import { useChapterPlayback } from '../playback'
import {
  applyFontSize,
  applyTheme,
  PLAYBACK_RATES,
  readFontSize,
  readPlaybackRate,
  readTheme,
  saveFontSize,
  savePlaybackRate,
  saveTheme,
  type FontSize,
  type PlaybackRate,
  type Theme,
} from '../preferences'
import type {
  Book,
  BookProgress,
  Chapter,
  ChapterSummary,
  Paragraph,
  Sentence,
} from '../types'
import { useGenerationStatuses } from '../useGenerationStatuses'

type PlaybackView = {
  activeId: string | null
  pendingId: string | null
  resumeOrdinal: number | null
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
    const isResume = playback.resumeOrdinal === sentence.ordinal
    const error = playback.errors[sentence.id]
    nodes.push(
      <Fragment key={sentence.id}>
        <span
          className={`sentence${isReading ? ' is-reading' : ''}${isPending ? ' is-pending' : ''}${isResume ? ' is-resume' : ''}`}
          data-sentence-id={sentence.id}
          data-reading={isReading ? 'true' : undefined}
          data-resume={isResume ? 'true' : undefined}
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
  const [progress, setProgress] = useState<BookProgress | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [tocOpen, setTocOpen] = useState(false)
  const [animationOpen, setAnimationOpen] = useState(false)
  const [animationHtml, setAnimationHtml] = useState<string | null>(null)
  const [animationLoading, setAnimationLoading] = useState(false)
  const [animationError, setAnimationError] = useState<string | null>(null)
  const [animationFullscreen, setAnimationFullscreen] = useState(false)
  const animationRequestRef = useRef(0)
  const animationCloseRef = useRef<HTMLButtonElement>(null)
  const animationDialogRef = useRef<HTMLElement>(null)
  const [fontSize, setFontSize] = useState<FontSize>(() => readFontSize())
  const [theme, setTheme] = useState<Theme>(() => readTheme())
  const [playbackRate, setPlaybackRate] = useState<PlaybackRate>(() =>
    readPlaybackRate(),
  )
  const generationState = useGenerationStatuses(bookId ? [bookId] : [])
  const generation = bookId
    ? (generationState.statuses[bookId] ?? null)
    : null
  const generationBusy = bookId
    ? generationState.busy[bookId] === true
    : false
  const generationError = bookId
    ? (generationState.errors[bookId] ?? null)
    : null
  const resumeCursor =
    progress !== null &&
    progress.chapterOrdinal === ordinal &&
    progress.sentenceOrdinal !== null &&
    progress.offsetMs !== null
      ? {
          sentenceOrdinal: progress.sentenceOrdinal,
          offsetMs: progress.offsetMs,
        }
      : null
  const [continueChapter, setContinueChapter] = useState<number | null>(null)
  const continueFromRef = useRef<number | null>(null)
  const player = useChapterPlayback(bookId, ordinal, chapter, resumeCursor, {
    playbackRate,
    continuePlaying: continueChapter === ordinal,
    onChapterEnd: (nextOrdinal) => {
      setTocOpen(false)
      continueFromRef.current = ordinal
      setContinueChapter(nextOrdinal)
      if (bookId) {
        navigate(`/books/${bookId}/chapters/${nextOrdinal}`)
      }
    },
    onContinuePlayingStarted: () => {
      continueFromRef.current = null
      setContinueChapter(null)
    },
  })
  const autoFollow = useAutoFollow(
    player.activeSentenceId,
    `${bookId ?? ''}:${ordinal}`,
  )

  useEffect(() => {
    applyTheme(theme)
    saveTheme(theme)
  }, [theme])

  useEffect(() => {
    applyFontSize(fontSize)
    saveFontSize(fontSize)
  }, [fontSize])

  function toggleGeneration() {
    if (bookId) {
      void generationState.toggle(bookId)
    }
  }

  useEffect(() => {
    savePlaybackRate(playbackRate)
  }, [playbackRate])

  useEffect(() => {
    if (continueChapter === null) {
      return
    }
    if (
      ordinal !== continueChapter &&
      ordinal !== continueFromRef.current
    ) {
      continueFromRef.current = null
      setContinueChapter(null)
    }
  }, [continueChapter, ordinal])

  useEffect(() => {
    if (!bookId || !chapter || chapter.ordinal !== ordinal) {
      return
    }
    void saveChapterView(bookId, ordinal).catch(() => {
      // The viewing hint only affects background order; reading still works.
    })
  }, [bookId, ordinal, chapter])

  useEffect(() => {
    if (!tocOpen) {
      return
    }
    document
      .getElementById('chapter-toc')
      ?.scrollIntoView({ block: 'start' })
  }, [tocOpen])

  useEffect(() => {
    if (!animationOpen) {
      return
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !document.fullscreenElement) {
        closeAnimation()
      }
    }
    const previousOverflow = document.body.style.overflow
    window.addEventListener('keydown', handleKeyDown)
    document.body.style.overflow = 'hidden'
    animationCloseRef.current?.focus()
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = previousOverflow
    }
  }, [animationOpen])

  useEffect(() => {
    const syncFullscreen = () => {
      setAnimationFullscreen(
        document.fullscreenElement === animationDialogRef.current,
      )
    }
    document.addEventListener('fullscreenchange', syncFullscreen)
    return () => {
      document.removeEventListener('fullscreenchange', syncFullscreen)
    }
  }, [])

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
    setLoading(true)
    setError(null)
    Promise.all([
      getBook(bookId),
      listChapters(bookId),
      getChapter(bookId, ordinal),
      getProgress(bookId),
    ])
      .then(([nextBook, nextChapters, nextChapter, nextProgress]) => {
        if (cancelled) {
          return
        }
        setBook(nextBook)
        setChapters(nextChapters)
        setChapter(nextChapter)
        setProgress(nextProgress)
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

  const resumeOrdinal =
    resumeCursor !== null &&
    player.activeSentenceId === null &&
    player.position !== null &&
    player.position.sentenceOrdinal === resumeCursor.sentenceOrdinal &&
    player.position.offsetMs === resumeCursor.offsetMs
      ? resumeCursor.sentenceOrdinal
      : null

  useEffect(() => {
    if (resumeOrdinal === null) {
      return
    }
    const target = document.querySelector<HTMLElement>(
      '.sentence[data-resume="true"]',
    )
    target?.scrollIntoView({ block: 'center' })
  }, [resumeOrdinal, chapter])

  function openChapter(nextOrdinal: number) {
    if (!bookId) {
      return
    }
    prepareChapterNavigation()
    navigate(`/books/${bookId}/chapters/${nextOrdinal}`)
  }

  function prepareChapterNavigation() {
    setTocOpen(false)
    continueFromRef.current = null
    setContinueChapter(null)
  }

  async function openAnimation() {
    if (!bookId) {
      return
    }
    const requestId = animationRequestRef.current + 1
    animationRequestRef.current = requestId
    setAnimationOpen(true)
    setAnimationLoading(true)
    setAnimationError(null)
    setAnimationHtml(null)
    try {
      const html = await getChapterAnimation(bookId, ordinal)
      if (requestId !== animationRequestRef.current) {
        return
      }
      if (html === null) {
        setAnimationError('这一章还没有动画。')
      } else {
        setAnimationHtml(html)
      }
    } catch (caught: unknown) {
      if (requestId === animationRequestRef.current) {
        setAnimationError(describeError(caught))
      }
    } finally {
      if (requestId === animationRequestRef.current) {
        setAnimationLoading(false)
      }
    }
  }

  function closeAnimation() {
    animationRequestRef.current += 1
    if (document.fullscreenElement) {
      void document.exitFullscreen()
    }
    setAnimationOpen(false)
    setAnimationLoading(false)
    setAnimationHtml(null)
    setAnimationError(null)
    setAnimationFullscreen(false)
  }

  async function toggleAnimationFullscreen() {
    const dialog = animationDialogRef.current
    if (!dialog) {
      return
    }
    try {
      if (document.fullscreenElement === dialog) {
        await document.exitFullscreen()
      } else {
        await dialog.requestFullscreen()
      }
    } catch {
      // Some browsers disallow fullscreen; the animation still plays inline.
    }
  }

  const chapterCount = chapters?.length ?? 0
  const chapterSentenceCount =
    chapter?.paragraphs.reduce(
      (total, paragraph) => total + paragraph.sentences.length,
      0,
    ) ?? 0
  const currentSentenceOrdinal = player.position?.sentenceOrdinal ?? 0
  const previousOrdinal = ordinal > 0 ? ordinal - 1 : null
  const nextOrdinal = ordinal + 1 < chapterCount ? ordinal + 1 : null
  const nextChapterTitle =
    nextOrdinal !== null
      ? (chapters?.find((summary) => summary.ordinal === nextOrdinal)?.title ??
        null)
      : null
  const generationButtonAction = generation
    ? generationAction(generation)
    : null

  const playback: PlaybackView = {
    activeId: player.activeSentenceId,
    pendingId: player.pending ? player.activeSentenceId : null,
    resumeOrdinal,
    errors: player.errors,
    onPlay: (sentence) => {
      player.playSentence(sentence)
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
          {chapter && chapterCount > 0 ? (
            <p className="reader-progress" data-testid="reader-progress">
              第 {ordinal + 1} / {chapterCount} 章
              {chapterSentenceCount > 0 ? (
                <>
                  {' '}
                  · 第{' '}
                  {Math.min(
                    currentSentenceOrdinal + 1,
                    chapterSentenceCount,
                  )}{' '}
                  / {chapterSentenceCount} 句
                </>
              ) : null}
            </p>
          ) : null}
        </div>
        {generation ? (
          <div className="reader-generation">
            <span
              className={`generation-text generation-${generation.status}`}
            >
              {generationLabel(generation)}
            </span>
            {generation.failed > 0 && generation.lastError ? (
              <span className="generation-error">
                · {generation.lastError}
              </span>
            ) : null}
            {generationButtonAction !== null ? (
              <button
                type="button"
                className="toolbar-button generation-toggle"
                disabled={generationBusy}
                onClick={() => void toggleGeneration()}
              >
                {generationButtonLabel(generationButtonAction)}
              </button>
            ) : null}
          </div>
        ) : null}
        {generationError ? (
          <p className="generation-error">{generationError}</p>
        ) : null}
      </header>

      {chapter ? (
        <aside className="reader-dock" aria-label="阅读工具栏">
          <div className="dock-group">
            <button
              type="button"
              className="dock-button dock-play"
              onClick={player.togglePlay}
              aria-label={player.isPlaying ? '暂停' : '播放'}
            >
              {player.isPlaying ? '暂停' : '播放'}
            </button>
          </div>
          <div className="dock-group">
            <button
              type="button"
              className="dock-button"
              onClick={() => setTocOpen((open) => !open)}
              aria-expanded={tocOpen}
              aria-controls="chapter-toc"
            >
              目录
            </button>
            <button
              type="button"
              className="dock-button dock-animation"
              onClick={() => void openAnimation()}
            >
              动画
            </button>
            {previousOrdinal !== null ? (
              <button
                type="button"
                className="dock-button"
                onClick={() => openChapter(previousOrdinal)}
              >
                上一章
              </button>
            ) : null}
            {nextOrdinal !== null ? (
              <button
                type="button"
                className="dock-button"
                onClick={() => openChapter(nextOrdinal)}
              >
                下一章
              </button>
            ) : null}
          </div>
          <div className="dock-group dock-settings">
            <label className="dock-setting">
              <span>字号</span>
              <select
                aria-label="字号"
                value={fontSize}
                onChange={(event) =>
                  setFontSize(event.target.value as FontSize)
                }
              >
                <option value="small">小</option>
                <option value="medium">标准</option>
                <option value="large">大</option>
              </select>
            </label>
            <label className="dock-setting">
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
            <label className="dock-setting">
              <span>语速</span>
              <select
                aria-label="语速"
                value={playbackRate}
                onChange={(event) =>
                  setPlaybackRate(Number(event.target.value) as PlaybackRate)
                }
              >
                {PLAYBACK_RATES.map((rate) => (
                  <option key={rate} value={String(rate)}>
                    {rate}×
                  </option>
                ))}
              </select>
            </label>
          </div>
        </aside>
      ) : null}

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
                    onClick={prepareChapterNavigation}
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
          {resumeOrdinal !== null ? (
            <p className="reader-resume-hint">
              已定位到上次听到的位置，点击播放继续。
            </p>
          ) : null}
          {player.pending ? (
            <p className="reader-status" role="status">
              正在准备朗读…
            </p>
          ) : null}
          <div className="chapter-body">
            {renderChapterBody(chapter, playback)}
          </div>
          {nextOrdinal !== null ? (
            <nav className="chapter-next" aria-label="下一章">
              <Link
                to={`/books/${bookId}/chapters/${nextOrdinal}`}
                className="chapter-next-link"
                onClick={prepareChapterNavigation}
              >
                <span className="chapter-next-label">下一章</span>
                <span className="chapter-next-title">
                  {nextChapterTitle ?? '继续阅读'}
                </span>
              </Link>
            </nav>
          ) : null}
        </article>
      ) : null}
      <audio
        ref={player.audioRef}
        preload="auto"
        hidden
        onTimeUpdate={player.handleTimeUpdate}
        onEnded={player.handleEnded}
        onError={player.handleAudioError}
        onPlaying={player.handlePlaying}
      />
      {autoFollow.paused && player.activeSentenceId ? (
        <button
          type="button"
          className="auto-follow-return"
          onClick={autoFollow.resume}
        >
          回到朗读处
        </button>
      ) : null}
      {animationOpen ? (
        <div
          className="animation-overlay"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              closeAnimation()
            }
          }}
        >
          <section
            className="animation-dialog"
            role="dialog"
            aria-modal="true"
            aria-label="章节动画"
            ref={animationDialogRef}
          >
            <header className="animation-dialog-header">
              <div>
                <p className="eyebrow">章节动画</p>
                <h2>{chapter?.title ?? '动画'}</h2>
              </div>
              <div className="animation-dialog-actions">
                <button
                  type="button"
                  className="animation-fullscreen"
                  onClick={() => void toggleAnimationFullscreen()}
                >
                  {animationFullscreen ? '退出全屏' : '全屏'}
                </button>
                <button
                  type="button"
                  ref={animationCloseRef}
                  className="animation-close"
                  onClick={closeAnimation}
                  aria-label="关闭动画"
                >
                  ×
                </button>
              </div>
            </header>
            <div className="animation-dialog-body">
              {animationLoading ? (
                <p className="animation-state" role="status">
                  正在打开动画…
                </p>
              ) : animationError ? (
                <div className="animation-state" role="status">
                  <p>{animationError}</p>
                  <p className="animation-state-hint">
                    目前只有部分章节已有动画；可以先用《05 胰岛素阻抗》体验示例。
                  </p>
                </div>
              ) : animationHtml ? (
                <iframe
                  title={`${chapter?.title ?? '章节'} · 动画`}
                  className="animation-frame"
                  sandbox="allow-scripts"
                  srcDoc={animationHtml}
                />
              ) : null}
            </div>
          </section>
        </div>
      ) : null}
    </main>
  )
}
