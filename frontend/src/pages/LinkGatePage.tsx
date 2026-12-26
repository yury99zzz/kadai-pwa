import { Link } from 'react-router-dom'

import { PageHeader } from '../ui'
import CanvasLinkCard from './CanvasLinkCard'

// Canvas と連携するまで出す画面。授業・課題の画面は、連携してから使える
export default function LinkGatePage({ onLinked }: { onLinked: () => void }) {
  return (
    <>
      <PageHeader title="Canvasと連携する" />
      <p className="muted">
        このアプリは、あなたの Canvas の受講コースと課題を使います。連携すると使えるようになります（学科は問いません）。
      </p>
      <CanvasLinkCard onChange={onLinked} />
      <p>
        <Link to="/settings/account">アカウントの設定（登録の削除など）</Link>
      </p>
    </>
  )
}
