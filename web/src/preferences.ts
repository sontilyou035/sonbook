export type Theme = 'light' | 'dark'
export type FontSize = 'small' | 'medium' | 'large'
export const PLAYBACK_RATES = [0.75, 1, 1.25, 1.5, 1.75, 2] as const
export type PlaybackRate = (typeof PLAYBACK_RATES)[number]

const THEME_KEY = 'sonbook.reading.theme'
const FONT_SIZE_KEY = 'sonbook.reading.fontSize'
const PLAYBACK_RATE_KEY = 'sonbook.reading.playbackRate'

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // Reading preferences still work for this page when storage is unavailable.
  }
}

export function readTheme(): Theme {
  return readStorage(THEME_KEY) === 'dark' ? 'dark' : 'light'
}

export function saveTheme(theme: Theme): void {
  writeStorage(THEME_KEY, theme)
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme
}

export function readFontSize(): FontSize {
  const stored = readStorage(FONT_SIZE_KEY)
  if (stored === 'small' || stored === 'large') {
    return stored
  }
  return 'medium'
}

export function saveFontSize(size: FontSize): void {
  writeStorage(FONT_SIZE_KEY, size)
}

export function applyFontSize(size: FontSize): void {
  document.documentElement.dataset.fontSize = size
}

function isPlaybackRate(value: number): value is PlaybackRate {
  return (PLAYBACK_RATES as readonly number[]).includes(value)
}

export function readPlaybackRate(): PlaybackRate {
  const stored = readStorage(PLAYBACK_RATE_KEY)
  if (stored !== null) {
    const parsed = Number(stored)
    if (isPlaybackRate(parsed)) {
      return parsed
    }
  }
  return 1
}

export function savePlaybackRate(rate: PlaybackRate): void {
  writeStorage(PLAYBACK_RATE_KEY, String(rate))
}
