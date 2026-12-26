import { expect, test, uploadAndOpenBook as uploadAndOpen } from './app-fixture'

test('阅读页目录可以选择章节，上一章/下一章遵守首末章边界', async ({
  app,
  page,
}) => {
  await uploadAndOpen(page, app, 'toc-grouped.epub', '目录分组之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: '上一章' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '下一章' })).toBeVisible()

  await page.getByRole('button', { name: '目录' }).click()
  const toc = page.getByRole('navigation', { name: '目录' })
  await expect(toc.getByRole('link', { name: '第二章 收尾' })).toBeVisible()
  await toc.getByRole('link', { name: '第二章 收尾' }).click()

  await expect(page).toHaveURL(/\/books\/[0-9a-f]+\/chapters\/1$/)
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 收尾' }),
  ).toBeVisible()
  await expect(page.getByRole('button', { name: '下一章' })).toHaveCount(0)

  await page.getByRole('button', { name: '上一章' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
})

test('阅读控制贴近正文栏的右侧工具栏，章尾可以直接进入下一章', async ({
  app,
  page,
}) => {
  await uploadAndOpen(page, app, 'toc-grouped.epub', '目录分组之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()

  const dock = page.getByRole('complementary', { name: '阅读工具栏' })
  await expect(dock).toBeVisible()
  await expect(
    dock.getByRole('button', { name: '播放', exact: true }),
  ).toBeVisible()
  await expect(
    dock.getByRole('button', { name: '上一句', exact: true }),
  ).toHaveCount(0)
  await expect(
    dock.getByRole('button', { name: '下一句', exact: true }),
  ).toHaveCount(0)
  await expect(
    dock.getByRole('button', { name: '目录', exact: true }),
  ).toBeVisible()
  await expect(
    dock.getByRole('button', { name: '下一章', exact: true }),
  ).toBeVisible()
  await expect(dock.getByLabel('字号')).toBeVisible()
  await expect(dock.getByLabel('主题')).toBeVisible()
  await expect(dock.getByLabel('语速')).toBeVisible()

  const bodyBox = await page.locator('.chapter-body').boundingBox()
  const dockBox = await dock.boundingBox()
  expect(bodyBox).not.toBeNull()
  expect(dockBox).not.toBeNull()
  expect(dockBox!.x).toBeGreaterThan(bodyBox!.x + bodyBox!.width)
  expect(dockBox!.x - (bodyBox!.x + bodyBox!.width)).toBeLessThan(40)

  const bottomNext = page.locator('.chapter-next-link')
  await expect(bottomNext).toContainText('下一章')
  await bottomNext.click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 收尾' }),
  ).toBeVisible()
})

test('正文插图显示，脚注文字保留且脚注链接不跳转', async ({ app, page }) => {
  await uploadAndOpen(page, app, 'illustrated.epub', '图文之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '图文一章' }),
  ).toBeVisible()

  for (const alt of ['示意图一', '示意图二']) {
    const image = page.getByRole('img', { name: alt })
    await expect(image).toBeVisible()
    await expect
      .poll(async () =>
        image.evaluate((element) => (element as HTMLImageElement).naturalWidth),
      )
      .toBeGreaterThan(0)
  }

  const footnoteMarker = page
    .locator('.sentence')
    .filter({ hasText: '带脚注的句子' })
  await expect(footnoteMarker).toContainText('[1]')
  await expect(
    page.locator('.sentence').filter({ hasText: '这是脚注的说明文字。' }),
  ).toBeVisible()
  await expect(page.locator('.chapter-body a')).toHaveCount(0)

  const beforeClick = page.url()
  await footnoteMarker.click()
  await expect(page).toHaveURL(beforeClick)
  await expect(
    page.locator('.sentence').filter({ hasText: '这是脚注的说明文字。' }),
  ).toBeVisible()
})

test('阅读页显示当前章节与句子进度，播放和跳章后更新', async ({
  app,
  page,
}) => {
  await uploadAndOpen(page, app, 'toc-grouped.epub', '目录分组之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  const progress = page.getByTestId('reader-progress')
  await expect(progress).toHaveText('第 1 / 2 章 · 第 1 / 4 句')

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(
    page.locator('.sentence').filter({ hasText: '第一章第二段。' }),
  ).toHaveAttribute('data-reading', 'true', { timeout: 8000 })
  await expect(progress).toHaveText('第 1 / 2 章 · 第 2 / 4 句')

  await page.getByRole('button', { name: '下一章' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 收尾' }),
  ).toBeVisible()
  await expect(progress).toHaveText('第 2 / 2 章 · 第 1 / 1 句')
})

test('字号和明暗主题可调，刷新后仍保持', async ({ app, page }) => {
  await uploadAndOpen(page, app, 'toc-grouped.epub', '目录分组之书')
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()

  const body = page.locator('.chapter-body')
  const fontSizeSelect = page.getByLabel('字号')
  const themeSelect = page.getByLabel('主题')
  await expect(fontSizeSelect).toHaveValue('medium')
  await expect(themeSelect).toHaveValue('light')
  const initialSize = await body.evaluate(
    (element) => getComputedStyle(element).fontSize,
  )
  const initialBackground = await page.evaluate(
    () => getComputedStyle(document.body).backgroundColor,
  )

  await fontSizeSelect.selectOption('large')
  await expect
    .poll(async () =>
      body.evaluate((element) => getComputedStyle(element).fontSize),
    )
    .not.toBe(initialSize)
  await themeSelect.selectOption('dark')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect
    .poll(() =>
      page.evaluate(() => getComputedStyle(document.body).backgroundColor),
    )
    .not.toBe(initialBackground)
  const largeSize = await body.evaluate(
    (element) => getComputedStyle(element).fontSize,
  )

  await page.reload()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  await expect(page.getByLabel('字号')).toHaveValue('large')
  await expect(page.getByLabel('主题')).toHaveValue('dark')
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect
    .poll(async () =>
      page
        .locator('.chapter-body')
        .evaluate((element) => getComputedStyle(element).fontSize),
    )
    .toBe(largeSize)
})
