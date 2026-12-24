import { useEffect, useState } from 'react'
import { Navigate, Route, Routes, useParams } from 'react-router-dom'

import { getProgress } from './api'
import { LibraryPage } from './pages/LibraryPage'
import { ReaderPage } from './pages/ReaderPage'

function BookEntryRedirect() {
  const { bookId } = useParams<{ bookId: string }>()
  const [target, setTarget] = useState<string | null>(null)

  useEffect(() => {
    if (!bookId) {
      return
    }
    let cancelled = false
    getProgress(bookId)
      .then((progress) => {
        if (cancelled) {
          return
        }
        const chapterOrdinal =
          progress.chapterOrdinal !== null && progress.chapterTitle !== null
            ? progress.chapterOrdinal
            : 0
        setTarget(`/books/${bookId}/chapters/${chapterOrdinal}`)
      })
      .catch(() => {
        if (!cancelled) {
          setTarget(`/books/${bookId}/chapters/0`)
        }
      })
    return () => {
      cancelled = true
    }
  }, [bookId])

  if (target === null) {
    return (
      <main className="library-page">
        <p role="status">正在打开这本书…</p>
      </main>
    )
  }
  return <Navigate to={target} replace />
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<LibraryPage />} />
      <Route path="/books/:bookId" element={<BookEntryRedirect />} />
      <Route path="/books/:bookId/chapters/:ordinal" element={<ReaderPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
