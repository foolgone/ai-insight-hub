import { Component } from 'react'
import { captureException } from '../../lib/sentry'

/**
 * 渲染异常兜底（F-105）：防止单页报错导致整站白屏；T7 起同时上报 Sentry。
 */
export class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false }
  }

  static getDerivedStateFromError() {
    return { hasError: true }
  }

  componentDidUpdate(prevProps) {
    // 路由切换（resetKey 变更）时自动复位错误态，避免单页故障锁死整个工作台（P2-7）
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false })
    }
  }

  componentDidCatch(error, info) {
    captureException(error, { componentStack: info?.componentStack })
  }

  handleReset = () => {
    this.setState({ hasError: false })
  }

  render() {
    if (this.state.hasError) {
      const containerClass = this.props.compact
        ? 'flex min-h-[50vh] flex-col items-center justify-center gap-3 rounded-lg border border-gray-200 bg-white p-8 text-center'
        : 'flex min-h-screen flex-col items-center justify-center gap-3 bg-gray-50 p-6 text-center'
      return (
        <div role="alert" className={containerClass}>
          <h1 className="text-lg font-semibold text-gray-900">页面出错了</h1>
          <p className="text-sm text-gray-500">请重试或刷新页面；若持续出现，请联系管理员。</p>
          <div className="flex items-center gap-2">
            {this.props.compact ? (
              <button
                type="button"
                onClick={this.handleReset}
                className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
              >
                重试当前页
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="rounded-md bg-primary-600 px-4 py-2 text-sm font-medium text-white hover:bg-primary-700"
            >
              刷新页面
            </button>
          </div>
        </div>
      )
    }

    return this.props.children
  }
}
