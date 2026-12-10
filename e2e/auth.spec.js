import { expect } from '@playwright/test';
import { password, test } from './session-helpers.js';

test('mobile sign-in keeps guest access and account recovery visible', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeInViewport();
  await expect(page.getByRole('button', { name: 'Continue as guest' })).toBeInViewport();
  await expect(page.getByRole('button', { name: 'Privacy & analytics' })).toBeInViewport();
  await page.getByRole('button', { name: 'Forgot password?' }).click();
  await expect(page.getByRole('button', { name: 'Send reset link' })).toBeVisible();
  await page.getByRole('button', { name: 'Back to sign in' }).click();
  await page.getByRole('button', { name: 'Resend verification' }).click();
  await expect(page.getByRole('button', { name: 'Send verification email' })).toBeVisible();
});

test('candidate registration, cookie login, session restore and logout', async ({ page }) => {
  const email = `browser-auth-${Date.now()}@example.com`;
  await page.addInitScript(() => localStorage.setItem('interviewai_access_token', 'unusable-old-session'));
  await page.goto('/');
  await page.getByRole('button', { name: 'Create an account' }).click();
  await page.getByLabel('Full name').fill('Browser Test Candidate');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('status')).toContainText('If this address can be registered');
  expect((await page.context().cookies()).some(cookie => cookie.name.includes('interviewai_session'))).toBe(false);
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Welcome back, Browser' })).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem('interviewai_access_token'))).toBeNull();
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Welcome back, Browser' })).toBeVisible();
  await page.getByRole('button', { name: 'Settings', exact: true }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Welcome back', exact: true })).toBeVisible();
  expect((await page.context().cookies()).some(cookie => cookie.name.includes('interviewai_session'))).toBe(false);
});

test('email action links are cleared from the address and submit tokens as JSON', async ({ page }) => {
  const token = 'a'.repeat(43);
  await page.route('**/api/auth/verify-email', async route => {
    expect(route.request().postDataJSON()).toEqual({ token, password });
    expect(new URL(route.request().url()).search).toBe('');
    await route.fulfill({ json: { status: 'verified' } });
  });
  await page.goto('/#verify-email=' + token);
  await expect(page.getByRole('heading', { name: 'Verify your email' })).toBeVisible();
  expect(new URL(page.url()).hash).toBe('');
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Verify email', exact: true }).click();
  await expect(page.getByRole('status')).toHaveText('Email verified. You can sign in now.');

  await page.route('**/api/auth/reset-password', async route => {
    expect(route.request().postDataJSON()).toEqual({ token, password });
    expect(new URL(route.request().url()).search).toBe('');
    await route.fulfill({ json: { status: 'password_reset' } });
  });
  await page.goto('/#reset-password=' + token);
  await expect(page.getByRole('heading', { name: 'Choose a new password' })).toBeVisible();
  expect(new URL(page.url()).hash).toBe('');
  await page.getByLabel('Password', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Reset password', exact: true }).click();
  await expect(page.getByRole('status')).toHaveText('Password reset. Sign in with your new password.');
});
