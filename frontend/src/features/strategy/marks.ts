/**
 * Which of a structure strategy's marks the charts show. View only: hiding a mark changes
 * neither what the strategy found nor the list under the charts.
 *
 * A new kind of mark needs one entry in `MARK_GROUPS`; it is then shown until switched off.
 */
import { create } from 'zustand'
import { useWorkspace } from '@/features/workspace/workspaceStore'
import { readPref, savePref } from '@/shared/lib/prefs'

export type MarkId = 'HH' | 'HL' | 'LH' | 'LL' | 'BOS' | 'INVALID_BOS' | 'LIQ_SWEEP' | 'IDM' | 'CHOCH' | 'NEW_TREND' | 'OB'
export type MarkGroupId = 'swings' | 'breaks' | 'blocks'

export interface MarkGroup {
  id: MarkGroupId
  /** On the toolbar. */
  label: string
  marks: { id: MarkId; label: string }[]
}

export const MARK_GROUPS: MarkGroup[] = [
  {
    id: 'swings',
    label: 'HH／LL',
    marks: [
      { id: 'HH', label: 'HH' },
      { id: 'HL', label: 'HL' },
      { id: 'LH', label: 'LH' },
      { id: 'LL', label: 'LL' },
    ],
  },
  {
    id: 'breaks',
    label: 'BOS／CHoCH',
    marks: [
      { id: 'BOS', label: 'BOS' },
      { id: 'INVALID_BOS', label: 'INVALID BOS' },
      { id: 'LIQ_SWEEP', label: 'Liq Sweep' },
      { id: 'IDM', label: 'IDM' },
      { id: 'CHOCH', label: 'CHoCH' },
      { id: 'NEW_TREND', label: 'NEW TREND' },
    ],
  },
  { id: 'blocks', label: 'OB', marks: [{ id: 'OB', label: 'OB' }] },
]

/** Only what is switched off is kept. */
export interface MarkChoice {
  /** Groups hidden as a whole. Their marks keep their own switches for when they return. */
  groupsOff: MarkGroupId[]
  hidden: MarkId[]
}

export const ALL_MARKS: MarkChoice = { groupsOff: [], hidden: [] }

/** `mark` is a name the strategy gave; one that has no switch is always shown. */
export function isMarkShown(choice: MarkChoice, mark: unknown): boolean {
  const group = MARK_GROUPS.find(({ marks }) => marks.some(({ id }) => id === mark))
  return !group || (!choice.groupsOff.includes(group.id) && !choice.hidden.includes(mark as MarkId))
}

/** Whether anything of the group is on the charts. */
export const isGroupShown = (choice: MarkChoice, group: MarkGroup): boolean => group.marks.some(({ id }) => isMarkShown(choice, id))

export const anyMarkShown = (choice: MarkChoice): boolean => MARK_GROUPS.some((group) => isGroupShown(choice, group))

/** Hides the group, or brings it back as it was; all of it when every mark had been switched off. */
export function withGroupToggled(choice: MarkChoice, group: MarkGroup): MarkChoice {
  if (isGroupShown(choice, group)) return { ...choice, groupsOff: [...choice.groupsOff, group.id] }
  const ids = group.marks.map(({ id }) => id)
  return {
    groupsOff: choice.groupsOff.filter((id) => id !== group.id),
    hidden: ids.every((id) => choice.hidden.includes(id)) ? choice.hidden.filter((id) => !ids.includes(id)) : choice.hidden,
  }
}

export function withMarkToggled(choice: MarkChoice, mark: MarkId): MarkChoice {
  const hidden = choice.hidden.includes(mark) ? choice.hidden.filter((id) => id !== mark) : [...choice.hidden, mark]
  return { ...choice, hidden }
}

const KEY = 'tactovyn.marks'

/** Whatever was saved, as far as it still means something. */
export function parseChoice(saved: string | null): MarkChoice {
  try {
    const parsed = JSON.parse(saved ?? '{}') as Partial<Record<keyof MarkChoice, unknown>> | null
    const known = <T extends string>(value: unknown, all: T[]): T[] => (Array.isArray(value) ? all.filter((id) => value.includes(id)) : [])
    return {
      groupsOff: known(parsed?.groupsOff, MARK_GROUPS.map((group) => group.id)),
      hidden: known(parsed?.hidden, MARK_GROUPS.flatMap((group) => group.marks.map(({ id }) => id))),
    }
  } catch {
    return ALL_MARKS
  }
}

/** Until these switches existed there was one for all of the structure: off then stays off. */
function savedChoice(): MarkChoice {
  const saved = readPref(KEY)
  if (saved === null && !useWorkspace.getState().structure) return { groupsOff: MARK_GROUPS.map((group) => group.id), hidden: [] }
  return parseChoice(saved)
}

interface MarksState {
  choice: MarkChoice
  toggleGroup: (group: MarkGroup) => void
  toggleMark: (mark: MarkId) => void
}

export const useMarks = create<MarksState>((set, get) => {
  const change = (choice: MarkChoice) => {
    savePref(KEY, JSON.stringify(choice))
    set({ choice })
  }
  return {
    choice: savedChoice(),
    toggleGroup: (group) => change(withGroupToggled(get().choice, group)),
    toggleMark: (mark) => change(withMarkToggled(get().choice, mark)),
  }
})
