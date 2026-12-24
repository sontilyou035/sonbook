import path from 'node:path'

import type { Page } from '@playwright/test'

import { expect, test } from './app-fixture'

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'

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

function paused(page: Page) {
  return audio(page).evaluate((element) => (element as HTMLAudioElement).paused)
}

function currentTime(page: Page) {
  return audio(page).evaluate(
    (element) => (element as HTMLAudioElement).currentTime,
  )
}

function playbackRate(page: Page) {
  return audio(page).evaluate(
    (element) => (element as HTMLAudioElement).playbackRate,
  )
}

async function watchReadingTime(page: Page, text: string) {
  await page.evaluate((target) => {
    const audio = document.querySelector('audio')
    if (!audio) {
      throw new Error('没有找到音频元素')
    }
    const store = window as Window & { __sonbookReadingTime?: number }
    const check = () => {
      const reading = Array.from(document.querySelectorAll('.sentence')).find(
        (element) =>
          element.textContent === target &&
          element.getAttribute('data-reading') === 'true',
      )
      if (reading) {
        store.__sonbookReadingTime = audio.currentTime
      }
    }
    new MutationObserver(check).observe(document.body, {
      attributes: true,
      subtree: true,
      attributeFilter: ['data-reading'],
    })
    check()
  }, text)
}

function readingTime(page: Page) {
  return page.evaluate(
    () =>
      (window as Window & { __sonbookReadingTime?: number })
        .__sonbookReadingTime ?? 0,
  )
}

test('上一句/下一句把播放移动到相邻句子并保持跟读高亮', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const first = sentence(page, '第一章第一段。')
  const second = sentence(page, '第一章第二段。')
  const heading = sentence(page, '第一章节外小节')
  const third = sentence(page, '续篇内容。')
  const previous = page.getByRole('button', { name: '上一句', exact: true })
  const next = page.getByRole('button', { name: '下一句', exact: true })

  await expect(
    page.getByRole('button', { name: '播放', exact: true }),
  ).toBeVisible()
  await expect(previous).toBeDisabled()
  await expect(next).toBeDisabled()

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect(previous).toBeDisabled()
  await expect(next).toBeEnabled()

  await next.click()
  await expect(second).toHaveAttribute('data-reading', 'true')
  await expect(first).not.toHaveAttribute('data-reading', 'true')
  await expect(previous).toBeEnabled()
  await expect(next).toBeEnabled()
  await expect.poll(() => paused(page)).toBe(false)
  await expect.poll(() => currentTime(page)).toBeGreaterThan(0.05)

  await previous.click()
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect(second).not.toHaveAttribute('data-reading', 'true')
  await expect(previous).toBeDisabled()

  await next.click()
  await expect(second).toHaveAttribute('data-reading', 'true')
  await next.click()
  await expect(heading).toHaveAttribute('data-reading', 'true')
  await expect(second).not.toHaveAttribute('data-reading', 'true')
  await expect(next).toBeEnabled()
  await next.click()
  await expect(third).toHaveAttribute('data-reading', 'true')
  await expect(heading).not.toHaveAttribute('data-reading', 'true')
  await expect(next).toBeDisabled()
  await expect.poll(() => paused(page)).toBe(false)
})

test('语速可调，播放中改变语速时跟读高亮仍准确', async ({ app, page }) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const first = sentence(page, '第一章第一段。')
  const second = sentence(page, '第一章第二段。')
  const heading = sentence(page, '第一章节外小节')
  const speed = page.getByLabel('语速')
  await expect(speed).toHaveValue('1')
  await expect(speed.locator('option')).toHaveCount(6)
  await expect(speed.locator('option').first()).toHaveAttribute(
    'value',
    '0.75',
  )
  await expect(speed.locator('option').last()).toHaveAttribute('value', '2')

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect.poll(() => playbackRate(page)).toBe(1)
  await expect(second).toHaveAttribute('data-reading', 'true', {
    timeout: 8000,
  })

  await watchReadingTime(page, '第一章节外小节')
  await speed.selectOption('2')
  await expect.poll(() => playbackRate(page)).toBe(2)

  await expect(heading).toHaveAttribute('data-reading', 'true', {
    timeout: 5000,
  })
  // This sentence starts at 2000 ms in its playback block's timeline. The
  // highlight follows media time even though the page plays at double speed.
  expect(await readingTime(page)).toBeGreaterThanOrEqual(1.9)
  expect(await readingTime(page)).toBeLessThan(3.2)
  await expect(first).not.toHaveAttribute('data-reading', 'true')
  await expect.poll(() => paused(page)).toBe(false)
})

test('语速选择刷新后保留并应用到播放', async ({ app, page }) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const first = sentence(page, '第一章第一段。')

  await page.getByLabel('语速').selectOption('1.5')
  await expect.poll(() => playbackRate(page)).toBe(1.5)

  await page.reload()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  await expect(page.getByLabel('语速')).toHaveValue('1.5')
  await expect.poll(() => playbackRate(page)).toBe(1.5)

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(first).toHaveAttribute('data-reading', 'true')
  await expect.poll(() => playbackRate(page)).toBe(1.5)
})

test('章节播完自动进入下一章继续播放，最后一章播完停止', async ({
  app,
  page,
}) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const first = sentence(page, '第一章第一段。')
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(first).toHaveAttribute('data-reading', 'true')

  await expect(page).toHaveURL(/\/chapters\/1$/, { timeout: 20000 })
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 收尾' }),
  ).toBeVisible()
  const last = sentence(page, '第二章内容。')
  await expect(last).toHaveAttribute('data-reading', 'true', { timeout: 5000 })
  await expect(
    page.getByRole('button', { name: '暂停', exact: true }),
  ).toBeVisible()
  await expect.poll(() => paused(page)).toBe(false)

  await expect(
    page.getByRole('button', { name: '播放', exact: true }),
  ).toBeVisible({ timeout: 8000 })
  await expect.poll(() => paused(page)).toBe(true)
  await expect(last).not.toHaveAttribute('data-reading', 'true')
  await expect(page).toHaveURL(/\/chapters\/1$/)
})

test('手动暂停不会触发自动进入下一章', async ({ app, page }) => {
  await openBook(page, app, 'toc-grouped.epub', '目录分组之书')
  const last = sentence(page, '续篇内容。')
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(last).toHaveAttribute('data-reading', 'true', {
    timeout: 12000,
  })

  await page.getByRole('button', { name: '暂停', exact: true }).click()
  await expect(
    page.getByRole('button', { name: '播放', exact: true }),
  ).toBeVisible()
  await expect.poll(() => paused(page)).toBe(true)

  await page.waitForTimeout(2500)
  await expect(page).toHaveURL(/\/chapters\/0$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  await expect(
    page.getByRole('button', { name: '播放', exact: true }),
  ).toBeVisible()
  await expect.poll(() => paused(page)).toBe(true)
  await expect(last).toHaveAttribute('data-reading', 'true')
})
