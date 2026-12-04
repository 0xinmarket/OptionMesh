import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = { children: ReactNode; resetKey: string; onRetry?: () => void }
type State = { error: Error | null }

export class ModuleErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('OptionMesh module failed', error.stack ?? error.message, info.componentStack)
  }

  componentDidUpdate(previous: Props) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null })
  }

  private retry = () => {
    this.setState({ error: null })
    this.props.onRetry?.()
  }

  render() {
    if (!this.state.error) return this.props.children
    return <main className="module-failure" role="alert">
      <div><h1>Module unavailable</h1><p>This module stopped unexpectedly. The rest of the terminal remains available.</p><button type="button" onClick={this.retry}>Retry module</button></div>
    </main>
  }
}
