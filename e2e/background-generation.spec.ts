import path from 'node:path'

import { expect, test } from './app-fixture'

test.use({
  serverEnv: {
    SONBOOK_STUB_TTS_DELAY_MS: '400',
    SONBOOK_STUB_TTS_FAIL_FIRST: '',
  },
})

const fixture = (name: string) =>
  path.resolve(process.cwd(), 'tests', 'fixtures', name)

const uploadInput = 'input[type="file"]'

test('书库和阅读页显示后台生成状态，可暂停与恢复，暂停时前台仍可播放', async ({
  app,
  page,
}) => {
  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('toc-grouped.epub'))

  await expect(page.getByText(/后台生成中/)).toBeVisible()
  const pause = page.getByRole('button', { name: '暂停生成', exact: true })
  await expect(pause).toBeVisible()
  await pause.click()

  await expect(page.getByText(/后台生成已暂停/)).toBeVisible()
  const resume = page.getByRole('button', { name: '恢复生成', exact: true })
  await expect(resume).toBeVisible()

  const href = await page
    .getByRole('link', { name: '打开《目录分组之书》' })
    .getAttribute('href')
  expect(href).toMatch(/^\/books\/[0-9a-f]+$/)
  const bookId = href!.split('/').pop()!
  const generationUrl = `${app.url}/api/books/${bookId}/generation`
  // A sentence already being synthesized when pause is pressed finishes;
  // once it has, the background queue must stay quiet.
  await page.waitForTimeout(1000)
  const before = (await (await page.request.get(generationUrl)).json()) as {
    generated: number
  }
  await page.waitForTimeout(1200)
  const after = (await (await page.request.get(generationUrl)).json()) as {
    generated: number
  }
  expect(after.generated).toBe(before.generated)

  await page
    .getByRole('link', { name: '打开《目录分组之书》' })
    .click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()
  await expect(page.getByText(/后台生成已暂停/)).toBeVisible()

  await page.getByRole('button', { name: '下一章' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第二章 收尾' }),
  ).toBeVisible()
  await page.getByText('第二章内容。', { exact: true }).click()
  await expect(page.getByText('第二章内容。', { exact: true })).toHaveAttribute(
    'data-reading',
    'true',
  )

  await page.getByRole('button', { name: '恢复生成', exact: true }).click()
  await expect(page.getByText(/后台生成中/)).toBeVisible()
  await expect(page.getByText(/后台生成已完成/)).toBeVisible({
    timeout: 15_000,
  })
  await expect(
    page.getByRole('button', { name: '暂停生成', exact: true }),
  ).toHaveCount(0)
})

test('用户点句播放用 user 优先级，下一块预取用 prefetch 优先级', async ({
  app,
  page,
}) => {
  const playbackRequests: URL[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname.endsWith('/playback')) {
      playbackRequests.push(url)
    }
  })

  await page.goto(app.url)
  await page.locator(uploadInput).setInputFiles(fixture('toc-grouped.epub'))
  await page
    .getByRole('link', { name: '打开《目录分组之书》' })
    .click()
  await expect(
    page.getByRole('heading', { level: 1, name: '第一章 开篇' }),
  ).toBeVisible()

  await page.getByRole('button', { name: '播放', exact: true }).click()
  await expect(
    page.getByText('第一章第一段。', { exact: true }),
  ).toHaveAttribute('data-reading', 'true')

  await expect
    .poll(() =>
      playbackRequests.some(
        (url) =>
          url.searchParams.get('priority') === 'prefetch' &&
          url.searchParams.has('maxMs'),
      ),
    )
    .toBe(true)
  expect(
    playbackRequests.some(
      (url) =>
        url.searchParams.get('priority') === 'user' &&
        url.searchParams.get('from') === '0' &&
        !url.searchParams.has('maxMs'),
    ),
  ).toBe(true)
})
