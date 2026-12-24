import { Fragment, useEffect, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'

import { describeError, getBook, getChapter } from '../api'
import type { Book, Chapter, Paragraph } from '../types'

function renderParagraph(paragraph: Paragraph): ReactNode[] {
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
    nodes.push(
      <span
        key={sentence.id}
        className="sentence"
        data-sentence-id={sentence.id}
      >
        {paragraph.text.slice(sentence.startOffset, sentence.endOffset)}
      </span>,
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

  useEffect(() => {
    if (!bookId) {
      setError('缺少书籍编号')
      setLoading(false)
      return
    }
    let cancelled = false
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
          <div className="chapter-body">
            {chapter.paragraphs.map((paragraph) => (
              <p key={paragraph.ordinal} className="chapter-paragraph">
                {renderParagraph(paragraph)}
              </p>
            ))}
          </div>
        </article>
      ) : null}
    </main>
  )
}
