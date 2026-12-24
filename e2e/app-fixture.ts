import { spawn, type ChildProcess } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'

import { test as base, expect, type Page } from '@playwright/test'

const REPO_ROOT = process.cwd()
const LAUNCHER = path.join(REPO_ROOT, 'Sonbook.command')
export const uploadInput = 'input[type="file"]'

export function fixturePath(name: string): string {
  return path.resolve(REPO_ROOT, 'tests', 'fixtures', name)
}

export async function uploadAndOpenBook(
  page: Page,
  app: { url: string },
  fixtureName: string,
  bookTitle: string,
): Promise<void> {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixturePath(fixtureName))
  await page.getByRole('link', { name: `打开《${bookTitle}》` }).click()
}

export function sentenceByText(page: Page, text: string) {
  return page.getByText(text, { exact: true })
}

export function sentenceContaining(page: Page, text: string) {
  return page.locator('.sentence').filter({ hasText: text })
}

export function audioElement(page: Page) {
  return page.locator('audio')
}

export function audioCurrentTime(page: Page): Promise<number> {
  return audioElement(page).evaluate(
    (element) => (element as HTMLAudioElement).currentTime,
  )
}

export function isAudioPaused(page: Page): Promise<boolean> {
  return audioElement(page).evaluate(
    (element) => (element as HTMLAudioElement).paused,
  )
}

export function audioPlaybackRate(page: Page): Promise<number> {
  return audioElement(page).evaluate(
    (element) => (element as HTMLAudioElement).playbackRate,
  )
}

export function stubSynthesizedTexts(dataDir: string): string[] {
  const logPath = path.join(dataDir, 'stub-tts-calls.jsonl')
  if (!fs.existsSync(logPath)) {
    return []
  }
  return fs
    .readFileSync(logPath, 'utf8')
    .split('\n')
    .filter(Boolean)
    .map((line) => JSON.parse(line) as { event: string; text?: string })
    .filter((event) => event.event === 'synthesize' && event.text)
    .map((event) => event.text as string)
}

type AppServer = {
  url: string
  dataDir: string
}

type AppOptions = {
  serverEnv: Record<string, string>
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer()
    server.on('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const address = server.address()
      if (address && typeof address === 'object') {
        const { port } = address
        server.close(() => resolve(port))
      } else {
        server.close()
        reject(new Error('Could not determine a free port'))
      }
    })
  })
}

async function waitForHealth(
  url: string,
  child: ChildProcess,
  logs: () => string,
  failure: () => Error | null,
): Promise<void> {
  const deadline = Date.now() + 30_000
  while (Date.now() < deadline) {
    const spawnFailure = failure()
    if (spawnFailure) {
      throw new Error(`Could not start Sonbook:\n${spawnFailure.message}\n${logs()}`)
    }
    if (child.exitCode !== null) {
      throw new Error(`Sonbook exited before becoming healthy:\n${logs()}`)
    }
    try {
      const response = await fetch(`${url}/api/health`)
      if (response.ok) {
        return
      }
    } catch {
      // The server is still starting.
    }
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`Sonbook did not become healthy in time:\n${logs()}`)
}

async function stopProcess(child: ChildProcess): Promise<void> {
  if (child.exitCode !== null) {
    return
  }
  await new Promise<void>((resolve) => {
    const timer = setTimeout(() => {
      child.kill('SIGKILL')
      resolve()
    }, 5_000)
    child.once('exit', () => {
      clearTimeout(timer)
      resolve()
    })
    child.kill('SIGTERM')
  })
}

export const test = base.extend<AppOptions & { app: AppServer }>({
  serverEnv: [{}, { option: true }],
  app: async ({ serverEnv }, use) => {
    const port = await freePort()
    const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sonbook-e2e-'))
    const child = spawn(LAUNCHER, [], {
      cwd: REPO_ROOT,
      env: {
        ...process.env,
        SONBOOK_DATA_DIR: dataDir,
        SONBOOK_HOST: '127.0.0.1',
        SONBOOK_PORT: String(port),
        SONBOOK_TTS_PROVIDER: 'stub',
        SONBOOK_STUB_TTS_DURATION_MS: '2000',
        SONBOOK_STUB_TTS_FAIL_FIRST: '然后离开了。',
        PYTHONUNBUFFERED: '1',
        ...serverEnv,
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    })

    let output = ''
    let spawnFailure: Error | null = null
    child.once('error', (error) => {
      spawnFailure = error
    })
    child.stdout?.on('data', (chunk: Buffer) => {
      output += chunk.toString()
    })
    child.stderr?.on('data', (chunk: Buffer) => {
      output += chunk.toString()
    })

    const url = `http://127.0.0.1:${port}`
    try {
      await waitForHealth(url, child, () => output, () => spawnFailure)
    } catch (error) {
      child.kill('SIGKILL')
      throw error
    }

    try {
      await use({ url, dataDir })
    } finally {
      await stopProcess(child)
      fs.rmSync(dataDir, { recursive: true, force: true })
    }
  },
})

export { expect }
