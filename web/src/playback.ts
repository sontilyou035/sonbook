import { useEffect, useMemo, useRef, useState, type RefObject } from 'react'

import { describeError, getPlayback, saveProgress } from './api'
import type {
  Chapter,
  Playback,
  PlaybackCursor,
  PlaybackTimelineEntry,
  Sentence,
} from './types'

const PREFETCH_MAX_MS = 60000

type PrefetchedBlock = {
  playback: Playback
  url: string
}

type PrefetchEntry = {
  cursor: PlaybackCursor
  controller: AbortController
  promise: Promise<PrefetchedBlock | null>
  url: string | null
}

type PlaybackContext = {
  bookId: string | undefined
  chapterOrdinal: number
}

export type ChapterPlayback = {
  audioRef: RefObject<HTMLAudioElement | null>
  activeSentenceId: string | null
  position: PlaybackCursor | null
  pending: boolean
  isPlaying: boolean
  errors: Record<string, string>
  canSkipPrevious: boolean
  canSkipNext: boolean
  playSentence: (sentence: Sentence) => void
  skipTo: (sentenceOrdinal: number) => void
  skipPrevious: () => void
  skipNext: () => void
  togglePlay: () => void
  handleTimeUpdate: () => void
  handleEnded: () => void
  handleAudioError: () => void
  handlePlaying: () => void
}

export type ChapterPlaybackOptions = {
  playbackRate?: number
  continuePlaying?: boolean
  onChapterEnd?: (nextChapterOrdinal: number) => void
  onContinuePlayingStarted?: () => void
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

function revoke(url: string | null) {
  if (url) {
    URL.revokeObjectURL(url)
  }
}

function timelineIndexAt(
  timeline: PlaybackTimelineEntry[],
  timeMs: number,
): number {
  if (timeline.length === 0) {
    return -1
  }
  let index = 0
  for (let position = 0; position < timeline.length; position += 1) {
    if (timeMs >= timeline[position].startMs) {
      index = position
    } else {
      break
    }
  }
  return index
}

function positionAtTime(
  playback: Playback,
  startOffsetMs: number,
  timeMs: number,
): PlaybackCursor | null {
  const timeline = playback.timeline
  if (timeline.length === 0) {
    return null
  }
  const index = timelineIndexAt(timeline, timeMs)

  let base = startOffsetMs
  let previousOrdinal: number | null = null
  let previousEndBase = startOffsetMs
  for (let position = 0; position <= index; position += 1) {
    const entry = timeline[position]
    if (position === 0) {
      base = startOffsetMs
    } else if (entry.sentenceOrdinal === previousOrdinal) {
      base = previousEndBase
    } else {
      base = 0
    }
    previousOrdinal = entry.sentenceOrdinal
    previousEndBase = base + (entry.endMs - entry.startMs)
  }

  const entry = timeline[index]
  const length = Math.max(1, entry.endMs - entry.startMs)
  const within = Math.min(
    Math.max(0, timeMs - entry.startMs),
    Math.max(0, length - 1),
  )
  return {
    sentenceOrdinal: entry.sentenceOrdinal,
    offsetMs: base + within,
  }
}

export function useChapterPlayback(
  bookId: string | undefined,
  chapterOrdinal: number,
  chapter: Chapter | null,
  resumeAt: PlaybackCursor | null = null,
  options: ChapterPlaybackOptions = {},
): ChapterPlayback {
  const {
    playbackRate = 1,
    continuePlaying = false,
    onChapterEnd,
    onContinuePlayingStarted,
  } = options
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [activeSentenceId, setActiveSentenceId] = useState<string | null>(null)
  const [activeOrdinal, setActiveOrdinalState] = useState<number | null>(null)
  const [position, setPosition] = useState<PlaybackCursor | null>(null)
  const [pending, setPending] = useState(false)
  const [isPlaying, setIsPlaying] = useState(false)
  const [errors, setErrors] = useState<Record<string, string>>({})

  const contextRef = useRef<PlaybackContext>({ bookId, chapterOrdinal })
  contextRef.current = { bookId, chapterOrdinal }
  const chapterOrdinalRef = useRef(chapterOrdinal)
  chapterOrdinalRef.current = chapterOrdinal
  const playbackRateRef = useRef(playbackRate)
  playbackRateRef.current = playbackRate
  const onChapterEndRef = useRef(onChapterEnd)
  onChapterEndRef.current = onChapterEnd
  const onContinuePlayingStartedRef = useRef(onContinuePlayingStarted)
  onContinuePlayingStartedRef.current = onContinuePlayingStarted

  const sentenceIds = useMemo(() => {
    const map = new Map<number, string>()
    if (chapter) {
      for (const paragraph of chapter.paragraphs) {
        for (const sentence of paragraph.sentences) {
          map.set(sentence.ordinal, sentence.id)
        }
      }
    }
    return map
  }, [chapter])
  const sentenceIdsRef = useRef(sentenceIds)
  sentenceIdsRef.current = sentenceIds
  const sentenceOrdinals = useMemo(() => {
    const ordinals: number[] = []
    if (chapter) {
      for (const paragraph of chapter.paragraphs) {
        for (const sentence of paragraph.sentences) {
          ordinals.push(sentence.ordinal)
        }
      }
    }
    return ordinals.sort((left, right) => left - right)
  }, [chapter])
  const sentenceOrdinalsRef = useRef(sentenceOrdinals)
  sentenceOrdinalsRef.current = sentenceOrdinals

  const sessionRef = useRef(0)
  const activeOrdinalRef = useRef<number | null>(null)
  const positionOrdinalRef = useRef(0)
  const positionOffsetRef = useRef(0)
  const publishedPositionRef = useRef<PlaybackCursor | null>(null)
  const lastPublishedAtRef = useRef(0)
  const lastSavedAtRef = useRef(0)
  const pendingSaveRef = useRef<{
    bookId: string
    chapterOrdinal: number
    cursor: PlaybackCursor
  } | null>(null)
  const savingRef = useRef(false)
  const resumeKeyRef = useRef<string | null>(null)
  const pendingRef = useRef(false)
  const playingRef = useRef(false)
  const currentBlockRef = useRef<Playback | null>(null)
  const currentBlockStartOffsetRef = useRef(0)
  const currentBlobUrlRef = useRef<string | null>(null)
  const requestControllerRef = useRef<AbortController | null>(null)
  const prefetchRef = useRef<PrefetchEntry | null>(null)
  const autoPlayConsumedRef = useRef<string | null>(null)

  function sentenceIdFor(ordinal: number): string {
    const found = sentenceIdsRef.current.get(ordinal)
    if (found) {
      return found
    }
    return `${contextRef.current.bookId ?? ''}:${chapterOrdinalRef.current}:${ordinal}`
  }

  function setActiveOrdinal(ordinal: number | null) {
    activeOrdinalRef.current = ordinal
    setActiveOrdinalState(ordinal)
    if (ordinal !== null) {
      positionOrdinalRef.current = ordinal
      setActiveSentenceId(sentenceIdFor(ordinal))
    } else {
      setActiveSentenceId(null)
    }
  }

  function setPendingState(value: boolean) {
    pendingRef.current = value
    setPending(value)
  }

  function setPlayingIntent(value: boolean) {
    playingRef.current = value
    setIsPlaying(value)
  }

  function setSentenceError(sentenceId: string, message: string) {
    setErrors((previous) => ({ ...previous, [sentenceId]: message }))
  }

  function clearSentenceError(sentenceId: string) {
    setErrors((previous) => {
      if (!(sentenceId in previous)) {
        return previous
      }
      const next = { ...previous }
      delete next[sentenceId]
      return next
    })
  }

  function releasePrefetch() {
    const entry = prefetchRef.current
    prefetchRef.current = null
    if (entry) {
      entry.controller.abort()
      revoke(entry.url)
      entry.url = null
    }
  }

  function releaseCurrentBlob() {
    revoke(currentBlobUrlRef.current)
    currentBlobUrlRef.current = null
  }

  function clearAudioElement(audio: HTMLAudioElement | null) {
    if (!audio) {
      return
    }
    audio.pause()
    audio.removeAttribute('src')
    audio.load()
  }

  function enqueueProgressSave(
    targetBookId: string,
    targetChapterOrdinal: number,
    cursor: PlaybackCursor,
  ) {
    pendingSaveRef.current = {
      bookId: targetBookId,
      chapterOrdinal: targetChapterOrdinal,
      cursor,
    }
    if (savingRef.current) {
      return
    }
    savingRef.current = true
    void (async () => {
      while (pendingSaveRef.current) {
        const next = pendingSaveRef.current
        pendingSaveRef.current = null
        try {
          await saveProgress(next.bookId, {
            chapterOrdinal: next.chapterOrdinal,
            sentenceOrdinal: next.cursor.sentenceOrdinal,
            offsetMs: next.cursor.offsetMs,
          })
        } catch {
          // Losing a position update must never interrupt playback.
        }
      }
      savingRef.current = false
    })()
  }

  function publishPosition(cursor: PlaybackCursor, force: boolean) {
    positionOrdinalRef.current = cursor.sentenceOrdinal
    positionOffsetRef.current = cursor.offsetMs
    const published = publishedPositionRef.current
    const now = Date.now()
    const shouldPublish =
      force ||
      published === null ||
      published.sentenceOrdinal !== cursor.sentenceOrdinal ||
      now - lastPublishedAtRef.current >= 1000
    if (!shouldPublish) {
      return now
    }
    publishedPositionRef.current = cursor
    lastPublishedAtRef.current = now
    setPosition((previous) =>
      previous !== null &&
      previous.sentenceOrdinal === cursor.sentenceOrdinal &&
      previous.offsetMs === cursor.offsetMs
        ? previous
        : cursor,
    )
    return now
  }

  function reportProgress(force = false) {
    const audio = audioRef.current
    const current = currentBlockRef.current
    if (!audio || !current) {
      return
    }
    const cursor = positionAtTime(
      current,
      currentBlockStartOffsetRef.current,
      Math.round(audio.currentTime * 1000),
    )
    if (!cursor) {
      return
    }
    const now = publishPosition(cursor, force)
    if (!force && now - lastSavedAtRef.current < 1000) {
      return
    }
    lastSavedAtRef.current = now
    const context = contextRef.current
    if (context.bookId) {
      enqueueProgressSave(context.bookId, context.chapterOrdinal, cursor)
    }
  }

  useEffect(() => {
    sessionRef.current += 1
    requestControllerRef.current?.abort()
    requestControllerRef.current = null
    releasePrefetch()
    currentBlockRef.current = null
    clearAudioElement(audioRef.current)
    releaseCurrentBlob()
    activeOrdinalRef.current = null
    autoPlayConsumedRef.current = null
    positionOrdinalRef.current = 0
    positionOffsetRef.current = 0
    currentBlockStartOffsetRef.current = 0
    publishedPositionRef.current = null
    lastPublishedAtRef.current = 0
    lastSavedAtRef.current = 0
    resumeKeyRef.current = null
    pendingRef.current = false
    playingRef.current = false
    setActiveSentenceId(null)
    setActiveOrdinalState(null)
    setPosition(null)
    setPending(false)
    setIsPlaying(false)
    setErrors({})
    return () => {
      const audio = audioRef.current
      const current = currentBlockRef.current
      if (bookId && audio && current) {
        const cursor = positionAtTime(
          current,
          currentBlockStartOffsetRef.current,
          Math.round(audio.currentTime * 1000),
        )
        if (cursor) {
          enqueueProgressSave(bookId, chapterOrdinal, cursor)
        }
      }
      sessionRef.current += 1
      requestControllerRef.current?.abort()
      releasePrefetch()
      currentBlockRef.current = null
      audioRef.current?.pause()
      releaseCurrentBlob()
    }
    // Reset playback whenever the chapter route changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bookId, chapterOrdinal])

  useEffect(() => {
    const audio = audioRef.current
    if (!audio) {
      return
    }
    audio.playbackRate = playbackRate
    audio.defaultPlaybackRate = playbackRate
  }, [playbackRate])

  useEffect(() => {
    if (!continuePlaying || !bookId) {
      return
    }
    if (!chapter || chapter.ordinal !== chapterOrdinal) {
      return
    }
    const key = `${bookId}:${chapterOrdinal}`
    if (autoPlayConsumedRef.current === key) {
      return
    }
    const firstOrdinal = sentenceOrdinalsRef.current[0]
    if (firstOrdinal === undefined) {
      return
    }
    autoPlayConsumedRef.current = key
    void startFromOrdinal(firstOrdinal)
    onContinuePlayingStartedRef.current?.()
    // Starting the next chapter is triggered once per continue-playing request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [continuePlaying, chapter, chapterOrdinal, bookId])

  useEffect(() => {
    if (!resumeAt) {
      return
    }
    const key = `${bookId ?? ''}:${chapterOrdinal}:${resumeAt.sentenceOrdinal}:${resumeAt.offsetMs}`
    if (resumeKeyRef.current === key) {
      return
    }
    if (playingRef.current || pendingRef.current || currentBlockRef.current) {
      return
    }
    resumeKeyRef.current = key
    positionOrdinalRef.current = resumeAt.sentenceOrdinal
    positionOffsetRef.current = resumeAt.offsetMs
    const cursor = {
      sentenceOrdinal: resumeAt.sentenceOrdinal,
      offsetMs: resumeAt.offsetMs,
    }
    publishedPositionRef.current = cursor
    setPosition(cursor)
  }, [
    bookId,
    chapterOrdinal,
    resumeAt?.sentenceOrdinal,
    resumeAt?.offsetMs,
  ])

  useEffect(() => {
    function saveBeforePageLeaves() {
      const audio = audioRef.current
      const current = currentBlockRef.current
      const context = contextRef.current
      if (!audio || !current || !context.bookId) {
        return
      }
      const cursor = positionAtTime(
        current,
        currentBlockStartOffsetRef.current,
        Math.round(audio.currentTime * 1000),
      )
      if (!cursor) {
        return
      }
      void saveProgress(
        context.bookId,
        {
          chapterOrdinal: context.chapterOrdinal,
          sentenceOrdinal: cursor.sentenceOrdinal,
          offsetMs: cursor.offsetMs,
        },
        { keepalive: true },
      ).catch(() => {
        // The page is going away; there is nowhere to report a failed save.
      })
    }

    function handleVisibilityChange() {
      if (document.visibilityState === 'hidden') {
        saveBeforePageLeaves()
      }
    }

    window.addEventListener('pagehide', saveBeforePageLeaves)
    document.addEventListener('visibilitychange', handleVisibilityChange)
    return () => {
      window.removeEventListener('pagehide', saveBeforePageLeaves)
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [])

  function beginSession(): number {
    sessionRef.current += 1
    requestControllerRef.current?.abort()
    requestControllerRef.current = null
    releasePrefetch()
    currentBlockRef.current = null
    clearAudioElement(audioRef.current)
    releaseCurrentBlob()
    return sessionRef.current
  }

  function schedulePrefetch(playback: Playback, session: number) {
    releasePrefetch()
    const cursor = playback.next
    if (!cursor || playback.chapterEnd) {
      return
    }
    const controller = new AbortController()
    const context = contextRef.current
    const entry: PrefetchEntry = {
      cursor,
      controller,
      promise: Promise.resolve(null),
      url: null,
    }
    entry.promise = (async (): Promise<PrefetchedBlock | null> => {
      try {
        const next = await getPlayback(
          context.bookId ?? '',
          playback.chapterOrdinal,
          cursor.sentenceOrdinal,
          {
            signal: controller.signal,
            maxMs: PREFETCH_MAX_MS,
            offsetMs: cursor.offsetMs,
            priority: 'prefetch',
          },
        )
        if (controller.signal.aborted) {
          return null
        }
        const response = await fetch(next.audioUrl, { signal: controller.signal })
        if (!response.ok) {
          throw new Error(`加载下一段朗读失败（${response.status}）`)
        }
        const blob = await response.blob()
        if (controller.signal.aborted) {
          return null
        }
        const url = URL.createObjectURL(blob)
        if (controller.signal.aborted) {
          revoke(url)
          return null
        }
        entry.url = url
        return { playback: next, url }
      } catch (caught) {
        if (controller.signal.aborted || isAbortError(caught)) {
          return null
        }
        return null
      }
    })()
    prefetchRef.current = entry
    if (session !== sessionRef.current) {
      releasePrefetch()
    }
  }

  async function takePrefetch(
    cursor: PlaybackCursor,
    session: number,
  ): Promise<PrefetchedBlock | null> {
    const entry = prefetchRef.current
    if (!entry) {
      return null
    }
    if (
      entry.cursor.sentenceOrdinal !== cursor.sentenceOrdinal ||
      entry.cursor.offsetMs !== cursor.offsetMs
    ) {
      return null
    }
    const block = await entry.promise
    if (prefetchRef.current === entry) {
      prefetchRef.current = null
    }
    if (session !== sessionRef.current) {
      if (block) {
        revoke(block.url)
      }
      return null
    }
    if (!block) {
      return null
    }
    entry.url = null
    return block
  }

  async function playBlock(
    playback: Playback,
    session: number,
    blobUrl?: string,
    startOffsetMs = 0,
  ): Promise<void> {
    const audio = audioRef.current
    if (!audio || session !== sessionRef.current) {
      revoke(blobUrl ?? null)
      return
    }
    const previousBlob = currentBlobUrlRef.current
    currentBlockRef.current = playback
    currentBlockStartOffsetRef.current = startOffsetMs
    currentBlobUrlRef.current = blobUrl ?? null
    for (const entry of playback.timeline) {
      clearSentenceError(sentenceIdFor(entry.sentenceOrdinal))
    }
    const firstOrdinal =
      playback.timeline[0]?.sentenceOrdinal ?? activeOrdinalRef.current
    if (firstOrdinal !== null && firstOrdinal !== undefined) {
      setActiveOrdinal(firstOrdinal)
    }
    setPendingState(true)
    try {
      audio.src = blobUrl ?? playback.audioUrl
      audio.load()
      audio.playbackRate = playbackRateRef.current
      audio.defaultPlaybackRate = playbackRateRef.current
      revoke(previousBlob)
      await audio.play()
      if (session !== sessionRef.current) {
        audio.pause()
        return
      }
      setPendingState(false)
      setPlayingIntent(true)
      reportProgress(true)
      schedulePrefetch(playback, session)
    } catch (caught) {
      if (session !== sessionRef.current || isAbortError(caught)) {
        return
      }
      setPendingState(false)
      setPlayingIntent(false)
      currentBlockRef.current = null
      if (firstOrdinal !== null && firstOrdinal !== undefined) {
        setSentenceError(
          sentenceIdFor(firstOrdinal),
          `朗读播放失败：${describeError(caught)}`,
        )
      }
      setActiveOrdinal(null)
    }
  }

  async function startFromOrdinal(ordinal: number, offsetMs = 0) {
    const context = contextRef.current
    if (!context.bookId) {
      return
    }
    const session = beginSession()
    const targetId = sentenceIdFor(ordinal)
    clearSentenceError(targetId)
    setActiveOrdinal(ordinal)
    positionOffsetRef.current = offsetMs
    setPendingState(true)
    setPlayingIntent(true)
    const controller = new AbortController()
    requestControllerRef.current = controller
    try {
      const playback = await getPlayback(
        context.bookId,
        context.chapterOrdinal,
        ordinal,
        { signal: controller.signal, offsetMs, priority: 'user' },
      )
      if (session !== sessionRef.current) {
        return
      }
      await playBlock(playback, session, undefined, offsetMs)
    } catch (caught) {
      if (session !== sessionRef.current || isAbortError(caught)) {
        return
      }
      setPendingState(false)
      setPlayingIntent(false)
      setSentenceError(targetId, describeError(caught))
      setActiveOrdinal(null)
    }
  }

  async function advanceToNext(current: Playback, session: number) {
    const cursor = current.next
    if (!cursor) {
      return
    }
    setActiveOrdinal(cursor.sentenceOrdinal)
    positionOffsetRef.current = cursor.offsetMs
    setPendingState(true)
    setPlayingIntent(true)

    const prefetched = await takePrefetch(cursor, session)
    if (session !== sessionRef.current) {
      if (prefetched) {
        revoke(prefetched.url)
      }
      return
    }
    if (prefetched) {
      await playBlock(
        prefetched.playback,
        session,
        prefetched.url,
        cursor.offsetMs,
      )
      return
    }

    const context = contextRef.current
    if (!context.bookId) {
      return
    }
    const controller = new AbortController()
    requestControllerRef.current = controller
    try {
      const next = await getPlayback(
        context.bookId,
        current.chapterOrdinal,
        cursor.sentenceOrdinal,
        {
          signal: controller.signal,
          maxMs: PREFETCH_MAX_MS,
          offsetMs: cursor.offsetMs,
          priority: 'user',
        },
      )
      if (session !== sessionRef.current) {
        return
      }
      await playBlock(next, session, undefined, cursor.offsetMs)
      return
    } catch (caught) {
      if (session !== sessionRef.current || isAbortError(caught)) {
        return
      }
    }

    try {
      const small = await getPlayback(
        context.bookId,
        current.chapterOrdinal,
        cursor.sentenceOrdinal,
        {
          signal: controller.signal,
          offsetMs: cursor.offsetMs,
          priority: 'user',
        },
      )
      if (session !== sessionRef.current) {
        return
      }
      await playBlock(small, session, undefined, cursor.offsetMs)
    } catch (caught) {
      if (session !== sessionRef.current || isAbortError(caught)) {
        return
      }
      setPendingState(false)
      setPlayingIntent(false)
      currentBlockRef.current = null
      setSentenceError(
        sentenceIdFor(cursor.sentenceOrdinal),
        describeError(caught),
      )
      setActiveOrdinal(null)
    }
  }

  function pausePlayback() {
    const audio = audioRef.current
    if (pendingRef.current) {
      sessionRef.current += 1
      requestControllerRef.current?.abort()
      requestControllerRef.current = null
      releasePrefetch()
      currentBlockRef.current = null
      clearAudioElement(audio)
      releaseCurrentBlob()
      setPendingState(false)
      setPlayingIntent(false)
      setActiveOrdinal(null)
      return
    }
    if (audio && currentBlockRef.current) {
      reportProgress(true)
      audio.pause()
    }
    setPendingState(false)
    setPlayingIntent(false)
  }

  function resumePlayback() {
    const audio = audioRef.current
    const current = currentBlockRef.current
    if (audio && current && audio.getAttribute('src')) {
      setPlayingIntent(true)
      void audio
        .play()
        .then(() => {
          if (currentBlockRef.current !== current) {
            return
          }
          setPendingState(false)
          setPlayingIntent(true)
        })
        .catch((caught: unknown) => {
          if (currentBlockRef.current !== current || isAbortError(caught)) {
            return
          }
          setPendingState(false)
          setPlayingIntent(false)
          const ordinal =
            activeOrdinalRef.current ?? current.timeline[0]?.sentenceOrdinal
          if (ordinal !== null && ordinal !== undefined) {
            setSentenceError(
              sentenceIdFor(ordinal),
              `朗读播放失败：${describeError(caught)}`,
            )
          }
          setActiveOrdinal(null)
        })
      return
    }
    void startFromOrdinal(
      positionOrdinalRef.current,
      positionOffsetRef.current,
    )
  }

  function togglePlay() {
    if (playingRef.current) {
      pausePlayback()
    } else {
      resumePlayback()
    }
  }

  function skipTo(ordinal: number) {
    if (!sentenceIdsRef.current.has(ordinal)) {
      return
    }
    void startFromOrdinal(ordinal)
  }

  function skipPrevious() {
    const current = activeOrdinalRef.current
    if (current === null) {
      return
    }
    const ordinals = sentenceOrdinalsRef.current
    const index = ordinals.indexOf(current)
    if (index <= 0) {
      return
    }
    skipTo(ordinals[index - 1])
  }

  function skipNext() {
    const current = activeOrdinalRef.current
    if (current === null) {
      return
    }
    const ordinals = sentenceOrdinalsRef.current
    const index = ordinals.indexOf(current)
    if (index === -1 || index >= ordinals.length - 1) {
      return
    }
    skipTo(ordinals[index + 1])
  }

  function handleTimeUpdate() {
    const audio = audioRef.current
    const current = currentBlockRef.current
    if (!audio || !current) {
      return
  }
  const timeMs = Math.round(audio.currentTime * 1000)
  const chosenIndex = timelineIndexAt(current.timeline, timeMs)
  const chosen = chosenIndex >= 0 ? current.timeline[chosenIndex] : undefined
  if (chosen) {
      const ordinalChanged = activeOrdinalRef.current !== chosen.sentenceOrdinal
      setActiveOrdinal(chosen.sentenceOrdinal)
      reportProgress(ordinalChanged)
    }
  }

  function handlePlaying() {
    setPendingState(false)
    setPlayingIntent(true)
  }

  function handleEnded() {
    const current = currentBlockRef.current
    if (!current) {
      return
    }
    const session = sessionRef.current
    if (current.chapterEnd || !current.next) {
      reportProgress(true)
      setPlayingIntent(false)
      setPendingState(false)
      currentBlockRef.current = null
      setActiveOrdinal(null)
      positionOrdinalRef.current = 0
      positionOffsetRef.current = 0
      publishedPositionRef.current = null
      setPosition(null)
      if (current.chapterEnd && current.nextChapterOrdinal !== null) {
        onChapterEndRef.current?.(current.nextChapterOrdinal)
      }
      return
    }
    void advanceToNext(current, session)
  }

  function handleAudioError() {
    const current = currentBlockRef.current
    if (!current) {
      return
    }
    const ordinal =
      activeOrdinalRef.current ?? current.timeline[0]?.sentenceOrdinal
    setPendingState(false)
    setPlayingIntent(false)
    currentBlockRef.current = null
    if (ordinal !== null && ordinal !== undefined) {
      setSentenceError(sentenceIdFor(ordinal), '朗读播放失败，请重试')
    }
    setActiveOrdinal(null)
  }

  const activeIndex =
    activeOrdinal === null ? -1 : sentenceOrdinals.indexOf(activeOrdinal)
  const canSkipPrevious = activeIndex > 0
  const canSkipNext =
    activeIndex >= 0 && activeIndex < sentenceOrdinals.length - 1

  return {
    audioRef,
    activeSentenceId,
    position,
    pending,
    isPlaying,
    errors,
    canSkipPrevious,
    canSkipNext,
    playSentence: (sentence: Sentence) => {
      void startFromOrdinal(sentence.ordinal)
    },
    skipTo,
    skipPrevious,
    skipNext,
    togglePlay,
    handleTimeUpdate,
    handleEnded,
    handleAudioError,
    handlePlaying,
  }
}
