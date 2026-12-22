import type { CourseSlot } from './api'

/** 同じ教室のコマを「月3・月4・木3：39号館302」の形でまとめる。複数の候補・未定は注意書きをつける。 */
export function groupSlots(slots: CourseSlot[]): { slots: string[]; rooms: string; certain: boolean }[] {
  const groups = new Map<string, { slots: string[]; rooms: string; certain: boolean }>()
  for (const s of slots) {
    const key = `${s.rooms}|${s.certain}`
    const g = groups.get(key) ?? { slots: [], rooms: s.rooms, certain: s.certain }
    if (!g.slots.includes(s.slot)) g.slots.push(s.slot)
    groups.set(key, g)
  }
  return [...groups.values()]
}

/** 週のはじめの授業から並べるための番号（月1→1、火3→23）。時限が分からないコースは最後 */
export function slotOrder(slots: CourseSlot[]): number {
  const orders = slots.map(({ slot }) => {
    const day = '月火水木金土日'.indexOf(slot[0])
    return day < 0 ? 999 : day * 20 + (parseInt(slot.slice(1), 10) || 0)
  })
  return Math.min(999, ...orders)
}

/** コース名の下に出す、曜日時限と教室 */
export default function ClassroomLines({ slots }: { slots: CourseSlot[] }) {
  if (slots.length === 0) return null
  return (
    <span className="classroom">
      {groupSlots(slots).map((g) => (
        <span key={`${g.rooms}|${g.certain}`} className="classroom-line">
          <span>{g.slots.join('・')}</span> <b>{g.rooms}</b>
          {!g.certain && g.rooms.includes('または') && <span>（班などで分かれます）</span>}
        </span>
      ))}
    </span>
  )
}
