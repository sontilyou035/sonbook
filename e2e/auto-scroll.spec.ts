import path from 'node:path'

import type { Page } from '@playwright/test'

import { expect, test } from './app-fixture'

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'

async function openAutoScrollBook(page: Page, app: { url: string }) {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('auto-scroll.epub'))
  await page.getByRole('link', { name: '打开《自动滚动之书》' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '滚动一章' }),
  ).toBeVisible()
  await expect(page.locator('.sentence')).toHaveCount(7)
}

function sentenceAt(page: Page, index: number) {
  return page.locator('.sentence').nth(index)
}

function scrollY(page: Page) {
  return page.evaluate(() => window.scrollY)
}

function reading(page: Page, index: number) {
  return expect(sentenceAt(page, index)).toHaveAttribute(
    'data-reading',
    'true',
  )
}

async function waitForScrollToSettle(page: Page): Promise<number> {
  let previous = await scrollY(page)
  for (let attempt = 0; attempt < 20; attempt += 1) {
    await page.waitForTimeout(100)
    const current = await scrollY(page)
    if (current === previous) {
      return current
    }
    previous = current
  }
  return previous
}

async function expectComfortablyVisible(page: Page, index: number) {
  await expect
    .poll(async () => {
      const box = await sentenceAt(page, index).boundingBox()
      if (!box) {
        return false
      }
      const viewportHeight = await page.evaluate(() => window.innerHeight)
      return (
        box.y >= 0 &&
        box.y < viewportHeight * 0.7 &&
        box.y + box.height <= viewportHeight
      )
    })
    .toBe(true)
}

test('当前句离开阅读区时页面自动滚动，仍可见时不做多余跳动', async ({
  app,
  page,
}) => {
  await openAutoScrollBook(page, app)
  expect(await scrollY(page)).toBe(0)

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await reading(page, 0)
  expect(await scrollY(page)).toBe(0)

  await reading(page, 1)
  await expect.poll(() => scrollY(page)).toBeGreaterThan(0)
  await expectComfortablyVisible(page, 1)
  const afterAutoScroll = await waitForScrollToSettle(page)

  await reading(page, 2)
  await page.waitForTimeout(150)
  expect(await scrollY(page)).toBe(afterAutoScroll)
})

test('手动滚动暂停自动跟随并显示回到朗读处，点击后回到当前句并恢复跟随', async ({
  app,
  page,
}) => {
  await openAutoScrollBook(page, app)
  await page.getByRole('button', { name: '播放', exact: true }).click()
  await reading(page, 0)
  await reading(page, 1)
  await expect.poll(() => scrollY(page)).toBeGreaterThan(0)
  await waitForScrollToSettle(page)

  await page.mouse.move(640, 360)
  await page.mouse.wheel(0, -5000)
  const returnButton = page.getByRole('button', { name: '回到朗读处' })
  await expect(returnButton).toBeVisible()
  await expect.poll(() => scrollY(page)).toBeLessThan(50)
  await page.waitForTimeout(300)
  const manualPosition = await scrollY(page)

  await reading(page, 2)
  await reading(page, 3)
  expect(await scrollY(page)).toBe(manualPosition)

  await returnButton.click()
  await expect(returnButton).toHaveCount(0)
  await expectComfortablyVisible(page, 3)
  const returnedScroll = await waitForScrollToSettle(page)

  await reading(page, 4)
  await reading(page, 5)
  await expect.poll(() => scrollY(page)).toBeGreaterThan(returnedScroll)
})
