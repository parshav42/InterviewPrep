import { expect, test as base } from '@playwright/test';

export const test = base.extend({
  page: async ({ page }, use) => {
    // Local browser flows should work without remote fonts.
    await page.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, route => route.abort());
    await use(page);
  },
});

export const password = 'correct horse battery';

export async function loginSession(api, email) {
  const login = await api.post('/api/auth/login', { data: { email, password } });
  expect(login.status()).toBe(200);
  return {
    Cookie: login.headers()['set-cookie'].split(';')[0],
    'X-CSRF-Token': (await login.json()).csrf_token,
  };
}
