import { describe, expect, it } from 'vitest'
import { classicAnswer } from './classic'
import type { SessionItem } from './types'
const item = (kind: string): SessionItem => ({ position:0,question_number:1,item:{id:'7',item_body:'Q',interaction_type:{slug:'choice'},interaction_data:{},properties:{classic_type:kind}} })
describe('Classic answer API formats',()=>{
  it('uses numeric choice IDs and arrays',()=>{
    expect(classicAnswer(item('multiple_choice_question'),'11')).toBe(11)
    expect(classicAnswer(item('true_false_question'),'10')).toBe(10)
    expect(classicAnswer(item('multiple_answers_question'),['10','11'])).toEqual([10,11])
  })
  it('uses variable maps and preserves numeric input strings',()=>{
    const response=[{id:'x',value:'11'},{id:'y',value:null}]
    expect(classicAnswer(item('fill_in_multiple_blanks_question'),response)).toEqual({x:'11'})
    expect(classicAnswer(item('multiple_dropdowns_question'),response)).toEqual({x:11})
    expect(classicAnswer(item('numerical_question'),'87.50')).toBe('87.50')
  })
})
