export function ResourceWaitNotice({ waiting }: { waiting: boolean }) {
  return waiting ? <p role="status" className="resource-wait-notice">This selection is taking longer than expected. Available data remains visible; you can change sources or continue to another module while the update completes.</p> : null
}
