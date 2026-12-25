import * as Popover from '@radix-ui/react-popover'
import { SlidersHorizontal } from 'lucide-react'
import { IconButton } from '@/shared/ui/IconButton'
import { ToggleChip } from '@/shared/ui/ToggleChip'
import { isGroupShown, MARK_GROUPS, useMarks, type MarkGroup } from './marks'

function GroupToggle({ group, testId }: { group: MarkGroup; testId: string }) {
  const shown = useMarks((s) => isGroupShown(s.choice, group))
  const toggleGroup = useMarks((s) => s.toggleGroup)
  return (
    <ToggleChip
      pressed={shown}
      onPressedChange={() => toggleGroup(group)}
      hint={`顯示或隱藏圖上的 ${group.marks.map(({ label }) => label).join('、')}`}
      data-testid={testId}
    >
      {group.label}
    </ToggleChip>
  )
}

/**
 * On the toolbar: one switch per group of marks, and a menu with every single one. In a
 * narrower window there is room for the menu only, which has the groups' switches as well.
 */
export function MarkToggles() {
  const choice = useMarks((s) => s.choice)
  const toggleMark = useMarks((s) => s.toggleMark)
  return (
    <>
      <div className="hidden shrink-0 items-center gap-1 min-[1400px]:flex">
        {MARK_GROUPS.map((group) => (
          <GroupToggle key={group.id} group={group} testId={`marks-${group.id}`} />
        ))}
      </div>
      <Popover.Root>
        <Popover.Trigger asChild>
          <IconButton label="選擇圖上要顯示的標示" className="h-7 w-auto gap-1.5 px-2 text-xs" data-testid="marks-menu">
            <SlidersHorizontal size={14} />
            <span className="min-[1400px]:hidden">標示</span>
          </IconButton>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content
            align="start"
            sideOffset={6}
            aria-label="圖上顯示的標示"
            data-testid="marks-panel"
            className="z-50 flex gap-2 rounded-lg border border-border-strong bg-surface p-2 shadow-pop"
          >
            {MARK_GROUPS.map((group) => (
              <div key={group.id} role="group" aria-label={group.label} className={`flex flex-col ${group.marks.length > 1 ? 'min-w-[120px]' : 'min-w-[56px]'}`}>
                <GroupToggle group={group} testId={`marks-panel-${group.id}`} />
                {/* A group of one has nothing to choose from: its switch says it all. */}
                {group.marks.length > 1 && (
                  <div className="mt-1 flex flex-col border-t border-border pt-1 pl-3">
                    {group.marks.map(({ id, label }) => (
                      <ToggleChip
                        key={id}
                        pressed={!choice.hidden.includes(id)}
                        disabled={choice.groupsOff.includes(group.id)}
                        onPressedChange={() => toggleMark(id)}
                        data-testid={`mark-${id}`}
                      >
                        {label}
                      </ToggleChip>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </>
  )
}
