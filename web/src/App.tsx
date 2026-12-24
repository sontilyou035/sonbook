import { Navigate, Route, Routes, useParams } from 'react-router-dom'

import { LibraryPage } from './pages/LibraryPage'
import { ReaderPage } from './pages/ReaderPage'

function FirstChapterRedirect() {
  const { bookId } = useParams<{ bookId: string }>()
  return <Navigate to={`/books/${bookId}/chapters/0`} replace />
}

export function App() {
  return (
    <Routes>
      <Route path="/" element={<LibraryPage />} />
      <Route path="/books/:bookId" element={<FirstChapterRedirect />} />
      <Route path="/books/:bookId/chapters/:ordinal" element={<ReaderPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
