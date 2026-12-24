import fs from 'node:fs'
import path from 'node:path'

import type { Page } from '@playwright/test'

import { expect, test } from './app-fixture'

test.use({ serverEnv: { SONBOOK_BACKGROUND_GENERATION: 'off' } })

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'
const STUB_TTS_LOG = 'stub-tts-calls.jsonl'
const STUB_AUDIO_SECONDS = 2

async function openFirstBook(page: Page, app: { url: string }) {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('first-book.epub'))
  await page.getByRole('link', { name: '打开《测试之书》' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开始' }),
  ).toBeVisible()
}

async function openBook(
  page: Page,
  app: { url: string },
  fixtureName: string,
  bookTitle: string,
) {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture(fixtureName))
  await page.getByRole('link', { name: `打开《${bookTitle}》` }).click()
}

function sentence(page: Page, text: string) {
  return page.getByText(text, { exact: true })
}

function audio(page: Page) {
  return page.locator('audio')
}

function playbackResponse(page: Page, ordinal: number) {
  return page.waitForResponse((response) => {
    const url = new URL(response.url())
    return (
      url.pathname.endsWith('/playback') &&
      url.searchParams.get('from') === String(ordinal)
    )
  })
}

function stubSynthCount(dataDir: string, text: string): number {
  const logPath = path.join(dataDir, STUB_TTS_LOG)
  if (!fs.existsSync(logPath)) {
    return 0
  }
  return fs
    .readFileSync(logPath, 'utf8')
    .split('\n')
    .filter(Boolean)
    .map((line) => JSON.parse(line) as { event: string; text?: string })
    .filter((event) => event.event === 'synthesize' && event.text === text)
    .length
}

test('点击句子由本地合成播放，跟读高亮随点击切换', async ({ app, page }) => {
  await openFirstBook(page, app)
  const first = sentence(page, '这是第一句。')
  const second = sentence(page, '这是第二句！')
  const audioElement = audio(page)
  await expect(audioElement).toHaveCount(1)

  const [firstResponse] = await Promise.all([
    playbackResponse(page, 0),
    first.click(),
  ])
  expect(firstResponse.status()).toBe(200)
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect(second).not.toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() => audioElement.evaluate((element) => (element as HTMLAudioElement).duration))
    .toBeCloseTo(STUB_AUDIO_SECONDS, 1)
  await expect
    .poll(() =>
      audioElement.evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.2)
  const firstSrc = await audioElement.evaluate(
    (element) => (element as HTMLAudioElement).src,
  )
  expect(firstSrc).toContain('/api/audio/')

  const [secondResponse] = await Promise.all([
    playbackResponse(page, 1),
    second.click(),
  ])
  expect(secondResponse.status()).toBe(200)
  await expect(second).toHaveAttribute('data-reading', 'true')
  await expect(first).not.toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() =>
      audioElement.evaluate((element) => (element as HTMLAudioElement).src),
    )
    .not.toBe(firstSrc)
  await expect
    .poll(() =>
      audioElement.evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeLessThan(1)
  await expect
    .poll(() =>
      audioElement.evaluate((element) => (element as HTMLAudioElement).paused),
    )
    .toBe(false)
})

test('重复播放同一句使用缓存，不重新合成', async ({ app, page }) => {
  await openFirstBook(page, app)
  const first = sentence(page, '这是第一句。')

  await Promise.all([playbackResponse(page, 0), first.click()])
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.1)
  expect(stubSynthCount(app.dataDir, '这是第一句。')).toBe(1)

  await Promise.all([playbackResponse(page, 0), first.click()])
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.1)
  expect(stubSynthCount(app.dataDir, '这是第一句。')).toBe(1)
})

test('合成失败时针对该句显示错误，重试后可播放', async ({ app, page }) => {
  await openFirstBook(page, app)
  const target = sentence(page, '然后离开了。')
  const paragraph = page.locator('.chapter-paragraph', {
    hasText: '然后离开了。',
  })

  const [failedResponse] = await Promise.all([
    playbackResponse(page, 3),
    target.click(),
  ])
  expect(failedResponse.status()).toBe(500)
  await expect(paragraph.getByRole('alert')).toContainText('朗读失败')
  await expect(paragraph.getByRole('alert')).toContainText('stub 合成失败')
  await expect(target).not.toHaveAttribute('data-reading', 'true')

  const retry = paragraph.getByRole('button', { name: '重试' })
  await expect(retry).toBeVisible()
  const [retriedResponse] = await Promise.all([
    playbackResponse(page, 3),
    retry.click(),
  ])
  expect(retriedResponse.status()).toBe(200)
  await expect(paragraph.getByRole('alert')).toHaveCount(0)
  await expect(target).toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.1)
  expect(stubSynthCount(app.dataDir, '然后离开了。')).toBe(2)
})

test('合并后的目录阅读页里，点句播放针对当前章节', async ({ app, page }) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()

  await page.getByRole('button', { name: '目录' }).click()
  const toc = page.getByRole('navigation', { name: '目录' })
  await toc.getByRole('link', { name: '第二章 收尾' }).click()
  await expect(page).toHaveURL(/\/chapters\/1$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 收尾' }),
  ).toBeVisible()

  const [playback] = await Promise.all([
    page.waitForResponse((response) => {
      const url = new URL(response.url())
      return (
        url.pathname.endsWith('/chapters/1/playback') &&
        url.searchParams.get('from') === '0'
      )
    }),
    sentence(page, '第二章内容。').click(),
  ])
  expect(playback.status()).toBe(200)
  const body = (await playback.json()) as {
    chapterOrdinal: number
    sentenceId: string
  }
  expect(body.chapterOrdinal).toBe(1)
  expect(body.sentenceId.endsWith(':1:0')).toBe(true)
  await expect(sentence(page, '第二章内容。')).toHaveAttribute(
    'data-reading',
    'true',
  )
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.2)

  await page.getByRole('button', { name: '目录' }).click()
  await expect(toc.getByRole('link', { name: '第二章 收尾' })).toHaveAttribute(
    'aria-current',
    'page',
  )
})

test('带插图的阅读页里，点句播放不破坏插图', async ({ app, page }) => {
  await openBook(page, app, 'illustrated.epub', '图文之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '图文一章' }),
  ).toBeVisible()
  const image = page.getByRole('img', { name: '示意图一' })
  await expect(image).toBeVisible()
  await expect
    .poll(() =>
      image.evaluate((element) => (element as HTMLImageElement).naturalWidth),
    )
    .toBeGreaterThan(0)

  const [playback] = await Promise.all([
    playbackResponse(page, 0),
    sentence(page, '段落文字。').click(),
  ])
  expect(playback.status()).toBe(200)
  await expect(sentence(page, '段落文字。')).toHaveAttribute(
    'data-reading',
    'true',
  )
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.2)
  await expect(page).toHaveURL(/\/chapters\/0$/)
  await expect(image).toBeVisible()
  await expect
    .poll(() =>
      image.evaluate((element) => (element as HTMLImageElement).naturalWidth),
    )
    .toBeGreaterThan(0)
})
