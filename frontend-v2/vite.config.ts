import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'

const sha256 = (value: string | Uint8Array) => createHash('sha256').update(value).digest('hex')

export default defineConfig(({ mode }) => ({
  base: './',
  plugins: [react(), {
    name: 'optionmesh-build-identity',
    apply: 'build',
    writeBundle() {
      const root = import.meta.dirname
      const names = ['index.html', 'package.json', 'package-lock.json', 'vite.config.ts',
        ...fs.readdirSync(path.join(root, 'src'), { recursive: true }).map(String)
          .filter((name) => /\.(tsx?|css|json)$/.test(name) && !/\.(test|spec)\./.test(name))
          .map((name) => `src/${name.replaceAll('\\', '/')}`)].sort()
      const sources = Object.fromEntries(names.filter((name) => fs.statSync(path.join(root, name)).isFile())
        .map((name) => [name, sha256(fs.readFileSync(path.join(root, name)))]))
      // Hash written output, after Vite has rewritten imports and removed virtual chunks.
      const assets = Object.fromEntries(['index.html', ...fs.readdirSync(path.join(root, 'dist/assets'), { recursive: true })
        .map(String).map((name) => `assets/${name.replaceAll('\\', '/')}`)].sort()
        .filter((name) => fs.statSync(path.join(root, 'dist', name)).isFile())
        .map((name) => [name, sha256(fs.readFileSync(path.join(root, 'dist', name)))]))
      fs.writeFileSync(path.join(root, 'dist/build-identity.json'), JSON.stringify({
        version: 1, compiled_at: new Date().toISOString(), source_sha256: sha256(JSON.stringify(sources)), sources, assets,
      }))
    },
  }],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'charts-highcharts', test: /[\\/]node_modules[\\/]highcharts[\\/]/ },
            { name: 'charts-echarts', test: /[\\/]node_modules[\\/](echarts|zrender)[\\/]/ },
            { name: 'charts-three', test: /[\\/]node_modules[\\/]three[\\/]/ },
            { name: 'charts-lightweight', test: /[\\/]node_modules[\\/](lightweight-charts|fancy-canvas)[\\/]/ },
            { name: 'charts-visx', test: /[\\/]node_modules[\\/]@visx[\\/]/ },
          ],
        },
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5174,
    hmr: mode === 'e2e' ? false : undefined,
    fs: { allow: ['..'] },
    proxy: { '/api': { target: process.env.VITE_API_PROXY_TARGET ?? 'http://127.0.0.1:8080', changeOrigin: true, ws: true } },
  },
}))
