import { describe, expect, it } from 'vitest'

import packageJsonRaw from '../../package.json?raw'
import firefoxConfigSource from '../../playwright.firefox.config.ts?raw'

describe('Playwright Firefox gate configuration', () => {
  it('uses a local Firefox-only project with local output and web server paths', () => {
    expect(firefoxConfigSource).toContain("devices['Desktop Firefox']")
    expect(firefoxConfigSource).toContain("browserName: 'firefox'")
    expect(firefoxConfigSource).toContain('process.env.OPTIONMESH_FRONTEND_ROOT ?? process.cwd()')
    expect(firefoxConfigSource).toContain("packageJson.name !== 'optionmesh-terminal'")
    expect(firefoxConfigSource).toContain("testDir: resolve(frontendRoot, 'e2e')")
    expect(firefoxConfigSource).toContain("outputDir: resolve(frontendRoot, 'test-results/firefox')")
    expect(firefoxConfigSource).toContain("outputFolder: resolve(frontendRoot, 'playwright-report/firefox')")
    expect(firefoxConfigSource).toContain("command: 'npm run dev:e2e'")
    expect(firefoxConfigSource).toContain('cwd: frontendRoot')
    expect(firefoxConfigSource).toContain('http://127.0.0.1:${e2ePort}')
    expect(firefoxConfigSource).not.toContain('import.meta')
    expect(firefoxConfigSource).not.toMatch(/\bchromium\b|Desktop Chrome|chrome-win64/i)
  })

  it('does not reference content-studio, user Documents paths, or remote servers', () => {
    expect(firefoxConfigSource).not.toMatch(/content-studio|Documents[\\/]|OPTIONS CRYPTO[\\/]content-studio/i)
    expect(firefoxConfigSource).not.toMatch(/https?:\/\/(?!127\.0\.0\.1)/i)
  })

  it('exposes explicit npm scripts for the reproducible Firefox E2E gate', () => {
    const pkg = JSON.parse(packageJsonRaw) as { scripts: Record<string, string> }
    expect(pkg.scripts['test:e2e']).toBe('playwright test --config playwright.firefox.config.ts')
    expect(pkg.scripts['test:e2e:firefox']).toBe('playwright test --config playwright.firefox.config.ts')
    expect(pkg.scripts['test:e2e:install']).toBe('playwright install firefox')
    expect(pkg.scripts['test:e2e:install:firefox']).toBe('playwright install firefox')
    expect(pkg.scripts.lint).toContain('playwright.firefox.config.ts')
    expect(pkg.scripts['test:e2e']).not.toMatch(/chromium|chrome/i)
    expect(pkg.scripts['test:e2e:install']).not.toMatch(/chromium|chrome/i)
  })
})
