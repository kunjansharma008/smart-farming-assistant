import { test, expect } from '@playwright/test'

test('local briefing displays five ranked articles, summaries and original links', async ({ page, request }) => {
  await page.goto('/')
  await expect(page.getByText('API connected')).toBeVisible()
  await page.getByRole('button', { name: /Briefings/ }).click()
  await expect(page.getByRole('heading', { name: 'Local briefings' })).toBeVisible()
  await page.getByRole('button', { name: /Agriculture news briefing/ }).click()
  const inbox = page.getByRole('region', { name: 'In-app briefings' })
  await expect(inbox.getByRole('link')).toHaveCount(5)
  for (let i = 0; i < 5; i++) {
    await expect(inbox.getByRole('link').nth(i)).toHaveAttribute('href', 'https://example.in/article/' + (i + 1))
    await expect(inbox.getByText('Test extractive summary ' + (i + 1) + '.')).toBeVisible()
  }
  const response = await request.get('/api/v1/notifications')
  const notices = await response.json()
  expect(notices[0].read_at).toBeTruthy()
  expect(notices[0].articles.map((a: { relevance_score: number }) => a.relevance_score)).toEqual([95, 94, 93, 92, 91])
  await page.reload()
  await page.getByRole('button', { name: /Briefings/ }).click()
  await expect(page.getByRole('button', { name: /Agriculture news briefing/ })).toBeVisible()
})

test('dashboard search and sorting work', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('textbox', { name: 'Search headlines' }).fill('article 3')
  await page.getByRole('button', { name: 'Search' }).click()
  await expect(page.getByRole('link', { name: /Test agriculture article 3/ })).toBeVisible()
  await page.getByLabel('Sort articles').selectOption('latest')
  await expect(page.getByRole('link', { name: /Test agriculture article 3/ })).toBeVisible()
})
