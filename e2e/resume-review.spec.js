import { expect } from '@playwright/test';
import { loginSession, password, test } from './session-helpers.js';

test('resume review is available below History in the workspace sidebar', async ({ page, request }) => {
  const email = `resume-review-${Date.now()}@example.com`;
  const register = await request.post('/api/auth/register', {
    data: { email, password, full_name: 'Resume Review User' },
  });
  expect(register.status()).toBe(201);
  await loginSession(page.request, email);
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

  const resume = {
    id: 'saved-resume',
    original_filename: 'AveryMorganSeniorBackendPlatformSoftwareEngineeringResumeDecember2026.pdf',
    file_size: 1024,
    parsed_profile_json: {
      resume_review_status: 'basic',
      resume_improvements: ['Connect a listed skill to a project where you used it.'],
    },
  };
  await page.route('**/api/resumes', route => route.fulfill({ json: [resume] }));
  await page.route('**/api/resumes/saved-resume/review', route => route.fulfill({
    status: 202,
    json: { ...resume, parsed_profile_json: { ...resume.parsed_profile_json, resume_review_status: 'processing' } },
  }));
  await page.route('**/api/resumes/saved-resume', route => route.fulfill({
    json: { ...resume, parsed_profile_json: {
      resume_review_status: 'complete',
      resume_improvements: ['Describe the API you built with FastAPI and how you tested it.'],
    } },
  }));
  await page.reload();
  await page.getByRole('button', { name: 'Resume review' }).click();
  await expect(page.locator('#resume-review')).toContainText('Basic suggestions');
  const retry = page.waitForRequest(request => request.url().endsWith('/saved-resume/review'));
  await page.getByRole('button', { name: 'Retry AI review' }).click();
  expect((await retry).method()).toBe('POST');
  await expect(page.locator('#resume-review')).toContainText('Your AI review is in progress');
  await expect(page.locator('#resume-review')).toContainText('Describe the API you built with FastAPI');
  await expect(page.getByRole('button', { name: 'Retry AI review' })).toBeHidden();

  await page.setViewportSize({ width: 320, height: 650 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  await page.getByRole('button', { name: 'Upload another resume' }).click();
  await expect(page.getByRole('button', { name: 'Browse files' })).toBeVisible();
  await page.getByRole('button', { name: 'Use saved resume' }).click();
  await expect(page.getByText(resume.original_filename, { exact: true })).toBeVisible();
});
