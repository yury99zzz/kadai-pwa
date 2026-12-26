import { PageHeader } from '../ui'
import CanvasLinkCard from './CanvasLinkCard'

// 設定「Canvas連携」。小テストの設定は QuizSettingsPage に分けた
export default function CanvasSettingsPage({ onChange }: { onChange: () => void }) {
  return (
    <>
      <PageHeader title="Canvas連携" back={{ to: '/menu', label: 'メニュー' }} />
      <CanvasLinkCard onChange={onChange} />
    </>
  )
}
