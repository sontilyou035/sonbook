import { useCallback, useEffect, useRef, useState } from 'react'

const READING_TOP = 0.2
const READING_BOTTOM = 0.8
const COMFORT_TOP = 0.35
const SCROLL_GUARD_MS = 160

const SCROLL_KEYS = new Set([
  'ArrowUp',
  'ArrowDown',
  'PageUp',
  'PageDown',
  'Home',
  'End',
  ' ',
])

function sentenceElement(sentenceId: string): HTMLElement | null {
  for (const element of document.querySelectorAll<HTMLElement>('.sentence')) {
    if (element.dataset.sentenceId === sentenceId) {
      return element
    }
  }
  return null
}

function isInReadingArea(element: HTMLElement): boolean {
  const rect = element.getBoundingClientRect()
  const viewportHeight = window.innerHeight
  return (
    rect.bottom > viewportHeight * READING_TOP &&
    rect.top < viewportHeight * READING_BOTTOM
  )
}

function scrollToComfortablePosition(element: HTMLElement) {
  const rect = element.getBoundingClientRect()
  const viewportHeight = window.innerHeight
  const maxTop = Math.max(
    0,
    document.documentElement.scrollHeight - viewportHeight,
  )
  const target = Math.min(
    Math.max(0, window.scrollY + rect.top - viewportHeight * COMFORT_TOP),
    maxTop,
  )
  if (Math.abs(window.scrollY - target) < 1) {
    return
  }
  window.scrollTo({ top: target, behavior: 'smooth' })
}

export function useAutoFollow(
  activeSentenceId: string | null,
  chapterKey: string,
) {
  const [paused, setPaused] = useState(false)
  const pausedRef = useRef(false)
  const activeIdRef = useRef(activeSentenceId)
  const autoScrollingRef = useRef(false)
  const guardTimerRef = useRef<number | null>(null)

  activeIdRef.current = activeSentenceId

  const markAutoScroll = useCallback(() => {
    autoScrollingRef.current = true
    if (guardTimerRef.current !== null) {
      window.clearTimeout(guardTimerRef.current)
    }
    guardTimerRef.current = window.setTimeout(() => {
      autoScrollingRef.current = false
      guardTimerRef.current = null
    }, SCROLL_GUARD_MS)
  }, [])

  const cancelAutoScroll = useCallback(() => {
    if (!autoScrollingRef.current) {
      return
    }
    autoScrollingRef.current = false
    if (guardTimerRef.current !== null) {
      window.clearTimeout(guardTimerRef.current)
      guardTimerRef.current = null
    }
    window.scrollTo({ top: window.scrollY, behavior: 'auto' })
  }, [])

  useEffect(() => {
    return () => {
      if (guardTimerRef.current !== null) {
        window.clearTimeout(guardTimerRef.current)
      }
    }
  }, [])

  const pause = useCallback(() => {
    if (pausedRef.current || activeIdRef.current === null) {
      return
    }
    pausedRef.current = true
    setPaused(true)
  }, [])

  const follow = useCallback(
    (sentenceId: string, force: boolean) => {
      const element = sentenceElement(sentenceId)
      if (!element) {
        return
      }
      if (!force && isInReadingArea(element)) {
        return
      }
      markAutoScroll()
      scrollToComfortablePosition(element)
    },
    [markAutoScroll],
  )

  useEffect(() => {
    if (activeSentenceId === null) {
      pausedRef.current = false
      setPaused(false)
      return
    }
    if (pausedRef.current) {
      return
    }
    follow(activeSentenceId, false)
  }, [activeSentenceId, follow])

  useEffect(() => {
    pausedRef.current = false
    setPaused(false)
    autoScrollingRef.current = false
    if (guardTimerRef.current !== null) {
      window.clearTimeout(guardTimerRef.current)
      guardTimerRef.current = null
    }
  }, [chapterKey])

  useEffect(() => {
    function handleScroll() {
      if (autoScrollingRef.current) {
        markAutoScroll()
        return
      }
      pause()
    }
    function handleWheel() {
      cancelAutoScroll()
      pause()
    }
    function handleTouchMove() {
      cancelAutoScroll()
      pause()
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || !SCROLL_KEYS.has(event.key)) {
        return
      }
      const target = event.target
      if (
        target instanceof Element &&
        target.closest('input, textarea, select, button, [contenteditable="true"]')
      ) {
        return
      }
      cancelAutoScroll()
      pause()
    }

    window.addEventListener('scroll', handleScroll, { passive: true })
    window.addEventListener('wheel', handleWheel, { passive: true })
    window.addEventListener('touchmove', handleTouchMove, { passive: true })
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('scroll', handleScroll)
      window.removeEventListener('wheel', handleWheel)
      window.removeEventListener('touchmove', handleTouchMove)
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [cancelAutoScroll, markAutoScroll, pause])

  const resume = useCallback(() => {
    pausedRef.current = false
    setPaused(false)
    const sentenceId = activeIdRef.current
    if (sentenceId !== null) {
      follow(sentenceId, true)
    }
  }, [follow])

  return { paused, resume }
}
