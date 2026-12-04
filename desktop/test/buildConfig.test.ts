import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

describe('desktop build configuration', () => {
  it('emits runtime entrypoints at the paths Electron loads', () => {
    const packageJson = JSON.parse(fs.readFileSync(path.join(process.cwd(), 'package.json'), 'utf8')) as {
      main: string
      author: { name: string; url: string }
      scripts: Record<string, string>
      build: {
        directories: { output: string }
        extraResources: Array<{ from: string; to: string }>
        win: {
          target: Array<{ target: string; arch: string[] }>
          icon: string
          executableName: string
          requestedExecutionLevel: string
        }
        nsis: Record<string, unknown>
        publish: unknown
      }
    }
    const buildConfig = JSON.parse(fs.readFileSync(path.join(process.cwd(), 'tsconfig.build.json'), 'utf8')) as {
      compilerOptions: { rootDir: string; outDir: string }
      include: string[]
      exclude: string[]
    }

    expect(packageJson.main).toBe('dist/main/main.js')
    expect(packageJson.scripts.lint).toBe('eslint "src/**/*.{ts,cts}" "test/**/*.ts"')
    expect(packageJson.scripts.build).toBe('tsc -p tsconfig.build.json')
    expect(packageJson.scripts.prebuild).toBe('node scripts/clean-dist.mjs')
    expect(packageJson.scripts.prestart).toBe('npm run icons && npm run build')
    expect(packageJson.scripts['presmoke:electron']).toBe('npm run icons && npm run build')
    expect(packageJson.scripts['presmoke:dpi']).toBe('npm run icons && npm run build')
    expect(packageJson.scripts.icons).toContain('generate-icons.ps1')
    expect(buildConfig.compilerOptions.rootDir).toBe('src')
    expect(buildConfig.compilerOptions.outDir).toBe('dist')
    expect(buildConfig.include).toEqual(['src/**/*.ts', 'src/**/*.cts'])
    expect(buildConfig.exclude).toContain('test/**/*.ts')

    expect(packageJson.build.win.target).toEqual([{ target: 'nsis', arch: ['x64'] }])
    expect(packageJson.build.win.icon).toBe('build/icons/optionmesh-desktop-flux-white.ico')
    expect(packageJson.build.win.executableName).toBe('OptionMesh Terminal')
    expect(packageJson.build.win.requestedExecutionLevel).toBe('asInvoker')
    expect(packageJson.author).toEqual({ name: 'OptionMesh', url: 'https://www.optionmesh.io' })
    expect(packageJson.build.nsis).toMatchObject({
      oneClick: false,
      perMachine: false,
      createDesktopShortcut: true,
      createStartMenuShortcut: true,
      shortcutName: 'OptionMesh Terminal',
      deleteAppDataOnUninstall: false
    })
    expect(packageJson.build.publish).toBeNull()
    const outputRoot = path.resolve(process.cwd(), 'artifacts', 'releases') + path.sep
    expect(path.resolve(process.cwd(), packageJson.build.directories.output).startsWith(outputRoot)).toBe(true)
    const windowsBuild = fs.readFileSync(path.join(process.cwd(), 'scripts/build-windows-x64.ps1'), 'utf8')
    expect(windowsBuild).toContain('.build.directories.output')
    expect(windowsBuild).toContain("-Root (Join-Path $desktopRoot 'artifacts\\releases') -Target $releaseRoot")
    expect(packageJson.build.extraResources.map((entry) => entry.from)).toEqual([
      '../docs/agent-cli.md',
      'build/staging/frontend',
      'build/staging/engine',
      'build/desktop-config.json',
      'build/staging/updates',
      'build/staging/cache-seed',
      'build/staging/distribution',
      'build/icons/optionmesh-desktop-flux-white.png'
    ])
    expect(packageJson.build.extraResources.find((entry) => entry.from === 'build/staging/distribution')?.to).toBe('distribution')
    expect(windowsBuild).toContain('prepare-distribution.py')
    expect(windowsBuild).toContain('--require-approved')
    expect(windowsBuild).toContain('distribution-manifest.json')
    expect(windowsBuild).toContain('distribution = [ordered]@{')
  })

  it('smokes the packaged entrypoint through package.json and a temporary user-data-dir', () => {
    const smokeSource = fs.readFileSync(path.join(process.cwd(), 'scripts/smoke-electron.mjs'), 'utf8')

    expect(smokeSource).toContain('`--user-data-dir=${userDataRoot}`')
    expect(smokeSource).toContain('OPTIONMESH_SMOKE_SCALE_FACTOR')
    expect(smokeSource).toContain('`--force-device-scale-factor=${scaleFactor}`')
    expect(smokeSource).toContain("path.join(desktopRoot, 'node_modules', 'electron', 'dist')")
    expect(smokeSource).toContain("locator('.terminal-app').waitFor(")
    expect(smokeSource).not.toContain('ACTIVATE TERMINAL')
    expect(smokeSource).toContain('await closeOpenApps()')
  })
})
