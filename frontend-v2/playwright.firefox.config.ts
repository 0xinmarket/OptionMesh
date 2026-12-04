import { defineConfig, devices } from '@playwright/test'
import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const frontendRoot = resolve(process.env.OPTIONMESH_FRONTEND_ROOT ?? process.cwd())
if (process.env.CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY) {
  // The outer Codex sandbox already isolates the test; Firefox's nested sandbox cannot spawn its tab process here.
  process.env.MOZ_DISABLE_CONTENT_SANDBOX = '1'
}
const packageJsonPath = resolve(frontendRoot, 'package.json')
if (!existsSync(packageJsonPath)) {
  throw new Error(`OptionMesh frontend package.json not found at ${packageJsonPath}. Run Playwright from frontend-v2 or set OPTIONMESH_FRONTEND_ROOT.`)
}
const packageJson = JSON.parse(readFileSync(packageJsonPath, 'utf8')) as { name?: string }
if (packageJson.name !== 'optionmesh-terminal') {
  throw new Error(`Refusing to run OptionMesh Firefox E2E config from ${frontendRoot}: package name is ${packageJson.name ?? 'unknown'}.`)
}

const e2ePort = Number(process.env.OPTIONMESH_E2E_PORT ?? 5175)
const baseURL = `http://127.0.0.1:${e2ePort}`

export default defineConfig({
  testDir: resolve(frontendRoot, 'e2e'),
  testMatch: '**/*.e2e.ts',
  globalTeardown: resolve(frontendRoot, 'e2e/support/global-teardown.ts'),
  outputDir: resolve(frontendRoot, 'test-results/firefox'),
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  timeout: 30_000,
  expect: {
    timeout: 8_000,
  },
  reporter: process.env.CI
    ? [['dot'], ['html', { open: 'never', outputFolder: resolve(frontendRoot, 'playwright-report/firefox') }]]
    : [['list'], ['html', { open: 'never', outputFolder: resolve(frontendRoot, 'playwright-report/firefox') }]],
  use: {
    baseURL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'off',
  },
  projects: [
    {
      name: 'firefox',
      use: {
        ...devices['Desktop Firefox'],
        browserName: 'firefox',
      },
    },
  ],
  webServer: {
    command: 'npm run dev:e2e',
    cwd: frontendRoot,
    url: baseURL,
    reuseExistingServer: false,
    timeout: 120_000,
    stdout: 'ignore',
    stderr: 'pipe',
  },
})
