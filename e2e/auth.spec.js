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
  await expect(page.getByRole('button', { name: 'Send code', exact: true })).toBeVisible();
});

test('signup verifies by code, recovers from network failure, and opens the dashboard', async ({ page }) => {
  const email = `verify-${Date.now()}@example.com`;
  const proof = 'a'.repeat(43);
  const timing = { expires_in: 300, resend_in: 60 };
  await page.clock.install();
  await page.setViewportSize({ width: 360, height: 740 });
  await page.route('**/api/auth/register', async route => {
    const response = await route.fetch();
    expect(response.status()).toBe(201);
    return route.fulfill({ response, json: { message: 'Check your email.', email_verification_token: proof, verification: timing } });
  });
  let resent = false;
  let attempts = 0;
  await page.route('**/api/auth/resend-verification', route => {
    expect(route.request().postDataJSON()).toEqual({ email });
    resent = true;
    return route.fulfill({ status: 202, json: { message: 'If verification is available for this address, you’ll receive a new code.', verification: timing } });
  });
  await page.route('**/api/auth/verify-email-code', async route => {
    expect(route.request().postDataJSON()).toEqual({ email, code: resent ? '045678' : '012345', verification_token: proof });
    attempts += 1;
    if (attempts === 1) return route.abort();
    if (!resent) return route.fulfill({ status: 400, json: { detail: { code: 'invalid_email_code', message: 'Invalid code or account details.' } } });
    const response = await route.fetch({ url: new URL('/api/auth/login', route.request().url()).href, postData: { email, password } });
    expect(response.status()).toBe(200);
    return route.fulfill({ response, json: { status: 'verified', session: await response.json() } });
  });

  await page.goto('/#dashboard');
  await expect(page.getByRole('heading', { name: 'Welcome back', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Create an account' }).click();
  await page.getByLabel('Full name').fill('Browser Test Candidate');
  await page.getByLabel('Email').fill(email);
  await page.getByLabel('Password').fill(password);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('heading', { name: 'Verify your email' })).toBeVisible();
  await expect(page).toHaveURL(/#email-verification$/);
  await expect(page.getByLabel('Password', { exact: true })).toHaveCount(0);
  const boxes = page.getByRole('group', { name: 'Verification code' }).getByRole('textbox');
  await expect(boxes).toHaveCount(6);
  await expect(boxes.first()).toBeFocused();
  await expect(page.getByRole('button', { name: /^Resend in/ })).toBeDisabled();
  await boxes.first().press('0');
  await expect(boxes.nth(1)).toBeFocused();
  await page.keyboard.press('Backspace');
  await expect(boxes.first()).toBeFocused();
  await expect(boxes.first()).toHaveValue('');
  const pasteCode = code => boxes.first().evaluate((element, digits) => {
    const clipboardData = new DataTransfer();
    clipboardData.setData('text/plain', digits);
    element.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles: true, cancelable: true }));
  }, code);
  await pasteCode('012 345');
  await expect(boxes.last()).toHaveValue('5');
  const verify = page.getByRole('button', { name: 'Verify email', exact: true });
  await verify.click();
  await expect(page.getByRole('alert')).toContainText('Unable to reach the server');
  await verify.click();
  await expect(page.getByRole('alert')).toContainText('Invalid code');
  await page.clock.fastForward(301000);
  await expect(page.getByText('This code has expired.')).toBeVisible();
  await expect(verify).toBeDisabled();
  await page.getByRole('button', { name: 'Resend code' }).click();
  await expect(page.getByRole('status')).toContainText('receive a new code');
  await expect(boxes.first()).toHaveValue('');
  await pasteCode('045678');
  await verify.click();
  await expect(page.getByRole('heading', { name: 'Welcome back, Browser' })).toBeVisible();
  await expect(page).not.toHaveURL(/#email-verification$/);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Welcome back, Browser' })).toBeVisible();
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
