import path from 'node:path'

import type { Page } from '@playwright/test'

import { expect, test } from './app-fixture'

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'
const STUB_AUDIO_SECONDS = 2

async function openBook(
  page: Page,
  app: { url: string },
  fixtureName: string,
  bookTitle: string,
) {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture(fixtureName))
  await page.getByRole('link', { name: `打开《${bookTitle}》` }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
}

function sentence(page: Page, text: string) {
  return page.getByText(text, { exact: true })
}

function audio(page: Page) {
  return page.locator('audio')
}

function currentTime(page: Page) {
  return audio(page).evaluate((element) => (element as HTMLAudioElement).currentTime)
}

function paused(page: Page) {
  return audio(page).evaluate((element) => (element as HTMLAudioElement).paused)
}

test('播放按钮从当前位置连续播放，提前预取下一块，暂停后能继续', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const first = sentence(page, '第一章第一段。')
  const second = sentence(page, '第一章第二段。')
  const play = page.getByRole('button', { name: '播放', exact: true })
  const pause = page.getByRole('button', { name: '暂停', exact: true })
  await expect(play).toBeVisible()

  const prefetch = page.waitForRequest((request) => {
    const url = new URL(request.url())
    return (
      url.pathname.endsWith('/playback') &&
      url.searchParams.get('from') === '1' &&
      url.searchParams.has('maxMs')
    )
  })

  await play.click()
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect(pause).toBeVisible()
  await expect
    .poll(() => currentTime(page))
    .toBeGreaterThan(0.15)
  await prefetch
  expect(await paused(page)).toBe(false)

  await pause.click()
  await expect(play).toBeVisible()
  await expect.poll(() => paused(page)).toBe(true)
  const pausedAt = await currentTime(page)
  await page.waitForTimeout(400)
  const pausedLater = await currentTime(page)
  expect(Math.abs(pausedLater - pausedAt)).toBeLessThan(0.15)
  await expect(first).toHaveAttribute('data-reading', 'true')

  await play.click()
  await expect(pause).toBeVisible()
  await expect.poll(() => paused(page)).toBe(false)
  await expect.poll(() => currentTime(page)).toBeGreaterThan(pausedLater)

  await expect(second).toHaveAttribute('data-reading', 'true', {
    timeout: 8000,
  })
  await expect(first).not.toHaveAttribute('data-reading', 'true')
  await expect
    .poll(() => currentTime(page))
    .toBeLessThan(STUB_AUDIO_SECONDS + 0.5)
})

test('点击句子从该句开始连续播放，不需要再点下一句', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const second = sentence(page, '第一章第二段。')
  const third = sentence(page, '续篇内容。')

  await second.click()
  await expect(second).toHaveAttribute('data-reading', 'true')
  await expect(third).toHaveAttribute('data-reading', 'true', {
    timeout: 8000,
  })
  await expect(second).not.toHaveAttribute('data-reading', 'true')
})

test('请求位置的音频还在准备时显示等待状态，准备好后自动开始播放', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  let delayed = false
  const playbackPattern = '**/api/books/*/chapters/*/playback*'
  await page.route(playbackPattern, async (route) => {
    const url = new URL(route.request().url())
    if (
      !delayed &&
      url.searchParams.get('from') === '0' &&
      !url.searchParams.has('maxMs')
    ) {
      delayed = true
      await new Promise((resolve) => setTimeout(resolve, 900))
    }
    await route.continue()
  })

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('正在准备朗读')
  await expect(page.getByRole('status')).toHaveCount(0, { timeout: 8000 })
  await expect
    .poll(() => currentTime(page))
    .toBeGreaterThan(0.1)
  await expect(sentence(page, '第一章第一段。')).toHaveAttribute(
    'data-reading',
    'true',
  )
})

test('音频加载失败时显示明确错误，重试后可以继续播放', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  let aborted = false
  await page.route('**/api/audio/*', async (route) => {
    if (!aborted) {
      aborted = true
      await route.abort()
      return
    }
    await route.continue()
  })

  const paragraph = page.locator('.chapter-paragraph', {
    hasText: '第一章第一段。',
  })
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(paragraph.getByRole('alert')).toContainText('播放失败')
  const retry = paragraph.getByRole('button', { name: '重试' })
  await expect(retry).toBeVisible()
  await retry.click()
  await expect(paragraph.getByRole('alert')).toHaveCount(0)
  await expect(sentence(page, '第一章第一段。')).toHaveAttribute(
    'data-reading',
    'true',
  )
  await expect
    .poll(() => currentTime(page))
    .toBeGreaterThan(0.1)
})

test('播放中块边界自动衔接，跟读高亮随服务端时间线移动', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const requests: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname.endsWith('/playback')) {
      requests.push(url.search)
    }
  })

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(sentence(page, '第一章第一段。')).toHaveAttribute(
    'data-reading',
    'true',
  )
  await expect
    .poll(() => currentTime(page))
    .toBeGreaterThan(0.2)
  expect(requests[0]).toContain('from=0')
  expect(requests[0]).not.toContain('maxMs')
  await expect
    .poll(() => requests.some((query) => query.includes('from=1')))
    .toBe(true)
  expect(requests.some((query) => query.includes('maxMs'))).toBe(true)

  await expect(sentence(page, '第一章第二段。')).toHaveAttribute(
    'data-reading',
    'true',
    { timeout: 8000 },
  )
  await expect.poll(() => paused(page)).toBe(false)
})

test('章节首句过长时第一块只给前半句，之后仍按整句高亮连续播放', async ({
  app,
  page,
}) => {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('long-sentence.epub'))
  await page.getByRole('link', { name: '打开《长句之书》' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '长句一章' }),
  ).toBeVisible()

  const first = page.locator('.sentence').filter({ hasText: '在很久很久以前，' })
  const second = page.locator('.sentence').filter({ hasText: '下一句很短。' })
  const prefetch = page.waitForRequest((request) => {
    const url = new URL(request.url())
    return (
      url.pathname.endsWith('/playback') &&
      url.searchParams.get('from') === '0' &&
      url.searchParams.get('offsetMs') === '2000' &&
      url.searchParams.has('maxMs')
    )
  })

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(first).toHaveAttribute('data-reading', 'true')
  await prefetch
  await expect(second).toHaveAttribute('data-reading', 'true', {
    timeout: 12000,
  })
  await expect(first).not.toHaveAttribute('data-reading', 'true')
  await expect.poll(() => paused(page)).toBe(false)
})
