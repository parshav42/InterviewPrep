import { test, expect } from '@playwright/test';

const apiBase = process.env.E2E_API_BASE || 'http://127.0.0.1:8002/api';

test('resume review is available below History in the workspace sidebar', async ({ page, request }) => {
  const email = `resume-review-${Date.now()}@example.com`;
  const register = await request.post(`${apiBase}/auth/register`, {
    data: { email, password: 'correct horse battery', full_name: 'Resume Review User' },
  });
  expect(register.status()).toBe(201);
  const { access_token: accessToken } = await register.json();

  await page.addInitScript(token => localStorage.setItem('interviewai_access_token', token), accessToken);
  await page.goto('/');
  await expect(page.locator('.navigation')).toBeVisible();

  await expect(page.locator('.navigation .nav-link span')).toHaveText([
    'Overview',
    'Practice',
    'History',
    'Resume review',
    'Settings',
  ]);
  await page.getByRole('button', { name: 'Resume review' }).click();
  await expect(page.getByRole('heading', { name: 'Resume review', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Add a resume to get started' })).toBeVisible();
  await expect(page.locator('.navigation [data-view="resume-review"]')).toHaveAttribute('aria-current', 'page');
});
