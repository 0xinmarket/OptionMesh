import type { OptionMeshDesktopApi } from '../shared/contracts.js'

declare global {
  interface Window {
    optionmesh?: OptionMeshDesktopApi
  }
}

export {}
