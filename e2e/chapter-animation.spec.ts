import fs from 'node:fs'
import path from 'node:path'

import { expect, test, uploadAndOpenBook } from './app-fixture'

test('右侧栏动画打开章节 HTML，脚本可在沙箱中运行', async ({
  app,
  page,
}) => {
  await uploadAndOpenBook(page, app, 'first-book.epub', '测试之书')
  const bookId = new URL(page.url()).pathname.split('/')[2]
  const animationDir = path.join(app.dataDir, 'animations', bookId)
  fs.mkdirSync(animationDir, { recursive: true })
  fs.writeFileSync(
    path.join(animationDir, '0.html'),
    `<!doctype html>
<html lang="zh-CN">
<body>
  <div id="probe">动画已加载</div>
  <script>document.getElementById('probe').dataset.ran = 'yes'</script>
</body>
</html>`,
  )

  await page.getByRole('button', { name: '动画', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '章节动画' })
  await expect(dialog).toBeVisible()
  const frame = dialog.frameLocator('iframe')
  await expect(frame.locator('#probe')).toHaveText('动画已加载')
  await expect(frame.locator('#probe')).toHaveAttribute('data-ran', 'yes')

  await page.getByRole('button', { name: '关闭动画', exact: true }).click()
  await expect(dialog).toHaveCount(0)
})
