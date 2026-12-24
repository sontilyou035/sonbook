import path from 'node:path'

import { expect, test } from './app-fixture'

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'

test('上传 EPUB 后，书库显示封面和书名，并能打开章节纵向阅读', async ({
  app,
  page,
}) => {
  await page.route('**/api/books', async (route) => {
    if (route.request().method() === 'POST') {
      await new Promise((resolve) => setTimeout(resolve, 500))
    }
    await route.continue()
  })

  await page.goto(app.url)
  await expect(page.getByRole('heading', { name: 'Sonbook' })).toBeVisible()
  await expect(page.getByText('书库还空着')).toBeVisible()

  await page.locator(uploadInput).setInputFiles(fixture('first-book.epub'))
  await expect(page.getByText(/正在导入/)).toBeVisible()

  const firstBook = page.getByRole('link', { name: '打开《测试之书》' })
  await expect(firstBook).toBeVisible()
  const firstCover = page.getByRole('img', { name: '《测试之书》的封面' })
  await expect(firstCover).toBeVisible()
  await expect
    .poll(async () =>
      firstCover.evaluate((image) => (image as HTMLImageElement).naturalWidth),
    )
    .toBeGreaterThan(0)

  await page.locator(uploadInput).setInputFiles(fixture('second-book.epub'))
  await expect(page.getByRole('link', { name: '打开《另一本书》' })).toBeVisible()
  await expect(page.getByRole('link', { name: '打开《测试之书》' })).toBeVisible()

  await firstBook.click()
  await expect(page).toHaveURL(/\/books\/[0-9a-f]+\/chapters\/0$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开始' }),
  ).toBeVisible()
  await expect(page.getByText('这是第一句。', { exact: true })).toBeVisible()
  await expect(
    page.getByText('这是第二章的内容。', { exact: true }),
  ).toHaveCount(0)

  const canScroll = await page.evaluate(
    () => document.documentElement.scrollHeight > window.innerHeight,
  )
  expect(canScroll).toBe(true)
  const lastParagraph = page.getByText(
    '填充段落 30：这是用来验证纵向滚动的文字。',
    { exact: true },
  )
  await lastParagraph.scrollIntoViewIfNeeded()
  await expect(lastParagraph).toBeVisible()

  await page.reload()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开始' }),
  ).toBeVisible()
  await expect(page.getByText('这是第一句。', { exact: true })).toBeVisible()
})

test('重复上传同一本 EPUB 不新增书库条目', async ({ app, page }) => {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('first-book.epub'))
  const firstBook = page.getByRole('link', { name: '打开《测试之书》' })
  await expect(firstBook).toBeVisible()

  await page.locator(uploadInput).setInputFiles(fixture('first-book.epub'))
  await expect(page.getByText(/已经在书库中/)).toBeVisible()
  await expect(page.getByRole('link', { name: '打开《测试之书》' })).toHaveCount(1)
  await expect(
    page.getByRole('heading', { level: 3, name: '测试之书' }),
  ).toHaveCount(1)
})

test('不支持、损坏或解析失败的 EPUB 显示明确错误且书库不被破坏', async ({
  app,
  page,
}) => {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('first-book.epub'))
  const goodBook = page.getByRole('link', { name: '打开《测试之书》' })
  await expect(goodBook).toBeVisible()

  await page.locator(uploadInput).setInputFiles(fixture('notes.txt'))
  await expect(page.getByRole('alert')).toContainText('只支持 EPUB')
  await expect(goodBook).toBeVisible()

  await page.locator(uploadInput).setInputFiles(fixture('damaged.epub'))
  await expect(page.getByRole('alert')).toContainText('损坏')
  await expect(goodBook).toBeVisible()

  await page.locator(uploadInput).setInputFiles(fixture('malformed-chapter.epub'))
  await expect(page.getByText('导入失败')).toBeVisible()
  await expect(page.getByText(/无法解析/)).toBeVisible()
  await expect(page.getByText('损坏的章节')).toBeVisible()
  await expect(goodBook).toBeVisible()
  await goodBook.click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开始' }),
  ).toBeVisible()
})
