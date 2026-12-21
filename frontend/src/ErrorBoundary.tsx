import { Component, type ReactNode } from 'react'

import Icon from './Icon'

type Props = { children: ReactNode; resetKey?: string }

// 画面を描く途中の失敗（部品のファイルを読めない・想定外のデータ）で、全体が真っ白になるのを防ぐ。
// 更新の直後に古い画面から新しい画面へ移った時と、圏外で PDF の画面を開いた時に起きやすい
export default class ErrorBoundary extends Component<Props, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidUpdate(prev: Props) {
    // 別の画面へ移ったら、もう一度描いてみる
    if (this.state.failed && prev.resetKey !== this.props.resetKey) this.setState({ failed: false })
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="card load-failed" role="alert">
        <p>この画面を表示できませんでした。</p>
        <p className="muted">通信できないか、アプリが新しくなった直後の可能性があります。登録や課題は消えていません。</p>
        <button className="primary" onClick={() => window.location.reload()}>
          <Icon name="refresh" />
          読み込み直す
        </button>
      </div>
    )
  }
}
