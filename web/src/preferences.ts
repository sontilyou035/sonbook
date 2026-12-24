export type Theme = 'light' | 'dark'
export type FontSize = 'small' | 'medium' | 'large'

const THEME_KEY = 'sonbook.reading.theme'
const FONT_SIZE_KEY = 'sonbook.reading.fontSize'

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
