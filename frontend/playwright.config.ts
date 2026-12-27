import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.spec.ts',
  use: { baseURL: 'http://127.0.0.1:15173', channel: 'chrome', headless: true },
  reporter: 'list',
  workers: 1
})
