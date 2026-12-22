import { describe, expect, it } from 'vitest'

import type { CourseSlot } from './api'
import { groupSlots, slotOrder } from './ClassroomLines'

const s = (slot: string, rooms: string, certain = true): CourseSlot => ({ slot, rooms, certain })

it('週のはじめの授業から並べ、時限が分からないコースは最後にする', () => {
  expect(slotOrder([s('金3', 'A'), s('火4', 'A'), s('火3', 'A')])).toBe(slotOrder([s('火3', 'A')]))
  expect(slotOrder([s('月2', 'A')])).toBeLessThan(slotOrder([s('火1', 'A')]))
  expect(slotOrder([s('日7', 'A')])).toBeLessThan(slotOrder([]))
})

describe('groupSlots', () => {
  it('同じ教室のコマをまとめる', () => {
    expect(groupSlots([s('月3', '39号館302'), s('月4', '39号館302'), s('木3', '39号館302')])).toEqual([
      { slots: ['月3', '月4', '木3'], rooms: '39号館302', certain: true },
    ])
  })

  it('回ごとに教室が違えば別の行にする（出てきた順）', () => {
    const g = groupSlots([s('火1', '39号館308'), s('火2', '39号館308'), s('金3', '39号館408'), s('金4', '39号館408')])
    expect(g.map((x) => [x.slots.join('・'), x.rooms])).toEqual([
      ['火1・火2', '39号館308'],
      ['金3・金4', '39号館408'],
    ])
  })

  it('複数の候補は certain=false のまま', () => {
    const g = groupSlots([s('水3', '53号館101 または 53号館102', false), s('水4', '53号館101 または 53号館102', false)])
    expect(g).toEqual([{ slots: ['水3', '水4'], rooms: '53号館101 または 53号館102', certain: false }])
  })

  it('同じコマが重なっても 1 つにする', () => {
    expect(groupSlots([s('月3', 'A'), s('月3', 'A')])[0].slots).toEqual(['月3'])
  })

  it('空なら空', () => {
    expect(groupSlots([])).toEqual([])
  })
})
