import path from 'node:path'

import type { Page } from '@playwright/test'

import { expect, test } from './app-fixture'

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'

type Progress = {
  chapterOrdinal: number | null
  chapterTitle: string | null
  sentenceOrdinal: number | null
  offsetMs: number | null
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
  return page.locator('.sentence').filter({ hasText: text })
}

function audio(page: Page) {
  return page.locator('audio')
}

function paused(page: Page) {
  return audio(page).evaluate((element) => (element as HTMLAudioElement).paused)
}

async function readProgress(
  page: Page,
  app: { url: string },
  bookId: string,
): Promise<Progress> {
  const response = await page.request.get(`${app.url}/api/books/${bookId}/progress`)
  expect(response.ok()).toBe(true)
  return (await response.json()) as Progress
}

async function waitForProgress(
  page: Page,
  app: { url: string },
  bookId: string,
  expected: (progress: Progress) => boolean,
): Promise<Progress> {
  let latest: Progress | null = null
  await expect
    .poll(async () => {
      latest = await readProgress(page, app, bookId)
      return expected(latest)
    })
    .toBe(true)
  return latest as Progress
}

test('播放中自动保存进度，刷新后停在该句且不自动播放，点播放从保存的句内位置续听', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  const bookId = new URL(page.url()).pathname.split('/')[2]
  const second = sentence(page, '第一章第二段。')
  const play = page.getByRole('button', { name: '播放', exact: true })
  const pause = page.getByRole('button', { name: '暂停', exact: true })

  await play.click()
  await expect(second).toHaveAttribute('data-reading', 'true', { timeout: 8000 })
  await page.waitForTimeout(600)
  await pause.click()
  await expect(play).toBeVisible()

  const saved = await waitForProgress(
    page,
    app,
    bookId,
    (progress) =>
      progress.chapterOrdinal === 0 &&
      progress.sentenceOrdinal === 1 &&
      (progress.offsetMs ?? 0) > 0 &&
      (progress.offsetMs ?? 0) < 2000,
  )
  expect(saved.offsetMs).toBeGreaterThan(0)

  const playbackRequests: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.endsWith('/playback')) {
      playbackRequests.push(request.url())
    }
  })
  const progressResponse = page.waitForResponse((response) => {
    const url = new URL(response.url())
    return (
      url.pathname.endsWith('/progress') &&
      response.request().method() === 'GET'
    )
  })
  await page.reload()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  await expect(play).toBeVisible()
  await expect(second).toHaveAttribute('data-resume', 'true')
  await expect(second).toBeVisible()
  expect(await paused(page)).toBe(true)
  await page.waitForTimeout(600)
  expect(playbackRequests).toEqual([])
  const loaded = (await (await progressResponse).json()) as Progress
  expect(loaded.chapterOrdinal).toBe(0)
  expect(loaded.sentenceOrdinal).toBe(1)
  expect(loaded.offsetMs).toBeGreaterThan(0)

  const resumed = page.waitForResponse((response) => {
    const url = new URL(response.url())
    return (
      url.pathname.endsWith('/playback') &&
      url.searchParams.get('from') === '1' &&
      url.searchParams.get('offsetMs') === String(loaded.offsetMs)
    )
  })
  await play.click()
  expect((await resumed).status()).toBe(200)
  await expect(second).toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() => paused(page))
    .toBe(false)
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.1)
})

test('重新打开书回到保存的章节，书库显示进度且不自动播放', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'first-book.epub', '测试之书')
  const bookId = new URL(page.url()).pathname.split('/')[2]
  await page.getByRole('button', { name: '下一章' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 继续' }),
  ).toBeVisible()

  const target = sentence(page, '这是第二章的内容。')
  const play = page.getByRole('button', { name: '播放', exact: true })
  const pause = page.getByRole('button', { name: '暂停', exact: true })
  await target.click()
  await expect(target).toHaveAttribute('data-reading', 'true')
  await page.waitForTimeout(600)
  await pause.click()
  await expect(play).toBeVisible()
  const saved = await waitForProgress(
    page,
    app,
    bookId,
    (progress) =>
      progress.chapterOrdinal === 1 &&
      progress.sentenceOrdinal === 0 &&
      (progress.offsetMs ?? 0) > 0,
  )

  await page.getByRole('link', { name: '← 返回书库' }).click()
  await expect(page.getByRole('heading', { name: 'Sonbook' })).toBeVisible()
  const card = page.getByRole('link', { name: '打开《测试之书》' })
  await expect(card).toContainText('第二章 继续')
  await expect(card).toContainText('第 1 句')

  const playbackRequests: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.endsWith('/playback')) {
      playbackRequests.push(request.url())
    }
  })
  await card.click()
  await expect(page).toHaveURL(
    new RegExp(`/books/${bookId}/chapters/1$`),
  )
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 继续' }),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: '播放', exact: true })).toBeVisible()
  await expect(target).toHaveAttribute('data-resume', 'true')
  await expect(target).toBeVisible()
  expect(await paused(page)).toBe(true)
  await page.waitForTimeout(600)
  expect(playbackRequests).toEqual([])

  const resumed = page.waitForResponse((response) => {
    const url = new URL(response.url())
    return (
      url.pathname.endsWith('/chapters/1/playback') &&
      url.searchParams.get('from') === '0' &&
      url.searchParams.get('offsetMs') === String(saved.offsetMs)
    )
  })
  await page.getByRole('button', { name: '播放', exact: true }).click()
  expect((await resumed).status()).toBe(200)
  await expect(target).toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() => paused(page))
    .toBe(false)
})

test('重新打开长章节时把保存的句子滚动到可见位置', async ({ app, page }) => {
  await openBook(page, app, 'first-book.epub', '测试之书')
  const bookId = new URL(page.url()).pathname.split('/')[2]
  const target = sentence(page, '填充段落 20：这是用来验证纵向滚动的文字。')
  const play = page.getByRole('button', { name: '播放', exact: true })
  const pause = page.getByRole('button', { name: '暂停', exact: true })
  await target.click()
  await expect(target).toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() => paused(page))
    .toBe(false)
  await expect
    .poll(() =>
      audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime),
    )
    .toBeGreaterThan(0.1)
  await pause.click()
  await expect(play).toBeVisible()
  const saved = await waitForProgress(
    page,
    app,
    bookId,
    (progress) =>
      progress.chapterOrdinal === 0 &&
      progress.sentenceOrdinal !== null &&
      progress.sentenceOrdinal > 5,
  )

  await page.reload()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开始' }),
  ).toBeVisible()
  const resumeTarget = page
    .locator('.sentence[data-resume="true"]')
    .filter({ hasText: '填充段落 20：这是用来验证纵向滚动的文字。' })
  await expect(resumeTarget).toHaveAttribute(
    'data-sentence-id',
    new RegExp(`:${saved.chapterOrdinal}:${saved.sentenceOrdinal}$`),
  )
  await expect(resumeTarget).toBeVisible()
  const viewport = page.viewportSize()
  expect(viewport).not.toBeNull()
  const box = await resumeTarget.boundingBox()
  expect(box).not.toBeNull()
  expect(box!.y).toBeGreaterThanOrEqual(0)
  expect(box!.y + box!.height).toBeLessThanOrEqual(viewport!.height)
  expect(await paused(page)).toBe(true)
})
