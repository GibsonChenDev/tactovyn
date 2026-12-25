import { describe, expect, it } from 'vitest'
import { ALL_MARKS, anyMarkShown, isGroupShown, isMarkShown, MARK_GROUPS, parseChoice, withGroupToggled, withMarkToggled } from './marks'

const [swings, breaks, blocks] = MARK_GROUPS as [(typeof MARK_GROUPS)[0], (typeof MARK_GROUPS)[0], (typeof MARK_GROUPS)[0]]

describe('which marks the charts show', () => {
  it('shows everything until something is switched off, and names without a switch always', () => {
    for (const group of MARK_GROUPS) for (const { id } of group.marks) expect(isMarkShown(ALL_MARKS, id)).toBe(true)
    expect(isMarkShown({ groupsOff: ['swings', 'breaks'], hidden: [] }, 'SOMETHING_NEW')).toBe(true)
  })

  it('brings a group back as it was', () => {
    const some = withMarkToggled(withMarkToggled(ALL_MARKS, 'HL'), 'BOS')
    const off = withGroupToggled(some, swings)
    expect(swings.marks.some(({ id }) => isMarkShown(off, id))).toBe(false)
    expect(isMarkShown(off, 'CHOCH')).toBe(true)
    expect(isMarkShown(off, 'BOS')).toBe(false)
    expect(withGroupToggled(off, swings)).toEqual(some)
  })

  it('counts a group as hidden once its last mark is, and then brings all of it back', () => {
    let choice = ALL_MARKS
    for (const { id } of breaks.marks) choice = withMarkToggled(choice, id)
    expect(isGroupShown(choice, breaks)).toBe(false)
    expect(anyMarkShown(choice)).toBe(true)
    expect(withGroupToggled(choice, breaks)).toEqual(ALL_MARKS)
    const only = withGroupToggled(choice, swings)
    expect([swings, breaks, blocks].map((group) => isGroupShown(only, group))).toEqual([false, false, true])
    expect(anyMarkShown(withGroupToggled(only, blocks))).toBe(false)
  })

  it('reads what was saved, and ignores what it does not know', () => {
    const choice = { groupsOff: ['breaks' as const], hidden: ['HH' as const, 'IDM' as const] }
    expect(parseChoice(JSON.stringify(choice))).toEqual(choice)
    expect(parseChoice('{"groupsOff":["gone"],"hidden":["LL","gone",3]}')).toEqual({ groupsOff: [], hidden: ['LL'] })
    for (const broken of [null, 'null', '{', '{"hidden":"HH"}']) expect(parseChoice(broken)).toEqual(ALL_MARKS)
  })
})
