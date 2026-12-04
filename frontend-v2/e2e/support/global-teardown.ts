import type { FullConfig } from '@playwright/test'

export default async function globalTeardown(_config: FullConfig) {
  const port = Number(process.env.OPTIONMESH_E2E_PORT ?? 5175)
  let response: Response
  try {
    response = await fetch(`http://127.0.0.1:${port}/__e2e__/shutdown`, { method: 'POST' })
  } catch (error) {
    throw new Error(`E2E Vite server shutdown request failed: ${error instanceof Error ? error.message : String(error)}`)
  }
  if (!response.ok) {
    const body = await response.text().catch(() => '')
    throw new Error(`E2E Vite server rejected shutdown with HTTP ${response.status}${body ? `: ${body}` : ''}`)
  }
}
