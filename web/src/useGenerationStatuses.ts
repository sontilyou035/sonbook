import { useCallback, useEffect, useMemo, useState } from 'react'

import { describeError, getGeneration, setGenerationPaused } from './api'
import { generationAction } from './generation'
import type { GenerationStatus } from './types'

const POLL_INTERVAL_MS = 500

export type GenerationStatuses = {
  statuses: Record<string, GenerationStatus>
  busy: Record<string, boolean>
  errors: Record<string, string>
  hasGenerating: boolean
  refresh: () => Promise<void>
  toggle: (bookId: string) => Promise<void>
}

export function useGenerationStatuses(
  bookIds: string[],
): GenerationStatuses {
  const key = bookIds.join(',')
  const ids = useMemo(() => (key ? key.split(',') : []), [key])
  const [statuses, setStatuses] = useState<Record<string, GenerationStatus>>({})
  const [busy, setBusy] = useState<Record<string, boolean>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})

  const refresh = useCallback(async () => {
    if (ids.length === 0) {
      setStatuses({})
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
    setStatuses((previous) => {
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
  }, [ids])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const hasGenerating = ids.some((id) => {
    const status = statuses[id]
    return status === undefined || status.status === 'generating'
  })

  useEffect(() => {
    if (!hasGenerating) {
      return
    }
    const timer = window.setInterval(() => {
      void refresh()
    }, POLL_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [hasGenerating, refresh])

  const toggle = useCallback(
    async (bookId: string) => {
      const current = statuses[bookId]
      const action = current ? generationAction(current) : null
      if (!action) {
        return
      }
      setBusy((previous) => ({ ...previous, [bookId]: true }))
      try {
        const updated = await setGenerationPaused(bookId, action === 'pause')
        setStatuses((previous) => ({ ...previous, [bookId]: updated }))
        setErrors((previous) => {
          if (!(bookId in previous)) {
            return previous
          }
          const next = { ...previous }
          delete next[bookId]
          return next
        })
      } catch (caught) {
        setErrors((previous) => ({
          ...previous,
          [bookId]: describeError(caught),
        }))
      } finally {
        setBusy((previous) => ({ ...previous, [bookId]: false }))
      }
    },
    [statuses],
  )

  return { statuses, busy, errors, hasGenerating, refresh, toggle }
}
