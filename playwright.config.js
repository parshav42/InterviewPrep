import { defineConfig } from '@playwright/test';

const e2ePort = process.env.E2E_PORT || '8010';
const baseURL = `http://127.0.0.1:${e2ePort}`;

export default defineConfig({
  testDir: './e2e',
  timeout: 90_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL,
    browserName: 'chromium',
    launchOptions: {
      args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream']
    },
    permissions: ['camera', 'microphone']
  },
  webServer: {
    command: 'node e2e/start-server.mjs',
    env: { E2E_PORT: e2ePort },
    url: `${baseURL}/health`,
    reuseExistingServer: false,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
    timeout: 90_000
  },
  reporter: [['list']]
});
