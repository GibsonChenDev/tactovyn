import * as Popover from '@radix-ui/react-popover'
import { Check, ChevronRight, Eye, EyeOff, Lock, LockOpen, Magnet, PenLine, Redo2, Trash2, Undo2, XCircle } from 'lucide-react'
import { Fragment, useEffect, useState } from 'react'
import { useDrawings, type ToolId } from '@/features/chart/drawings'
import { useDrawingPrefs, type MagnetMode } from '@/features/chart/drawingPrefs'
import { cn } from '@/shared/lib/cn'
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog'
import { IconButton } from '@/shared/ui/IconButton'
import { TOOL_SECTIONS, type ToolDefinition, type ToolGroup } from './tools'

const isMac = typeof navigator !== 'undefined' && /Mac/.test(navigator.platform)
const MOD = isMac ? '⌘' : 'Ctrl'

export function ToolRail() {
  const activeTool = useDrawings((s) => s.activeTool)
  const setTool = useDrawings((s) => s.setTool)
  const selectedId = useDrawings((s) => s.selectedId)
  const count = useDrawings((s) => s.drawings.length)
  const canUndo = useDrawings((s) => s.past.length > 0)
  const canRedo = useDrawings((s) => s.future.length > 0)
  const hidden = useDrawings((s) => s.hidden)
  const { undo, redo, remove, clear, toggleHidden } = useDrawings.getState()
  const [confirmClear, setConfirmClear] = useState(false)
  const stayInDrawMode = useDrawingPrefs((s) => s.stayInDrawMode)
  const lockAll = useDrawingPrefs((s) => s.lockAll)
  const { toggleStayInDrawMode, toggleLockAll } = useDrawingPrefs.getState()

  // A tool picked by its shortcut becomes the one its group shows, as one picked from the list.
  useEffect(
    () =>
      useDrawings.subscribe((next, previous) => {
        if (next.activeTool === previous.activeTool) return
        const group = TOOL_SECTIONS.flat().find((g) => g.tools.some((t) => t.id === next.activeTool))
        if (group && group.tools.length > 1) useDrawingPrefs.getState().setGroupTool(group.key, next.activeTool)
      }),
    [],
  )

  return (
    <nav
      aria-label="繪圖工具"
      data-drawing-count={count}
      className="flex w-11 shrink-0 flex-col items-center gap-0.5 overflow-y-auto border-r border-border bg-surface py-1.5"
    >
      {TOOL_SECTIONS.map((section, index) => (
        <Fragment key={section[0]?.key}>
          {index > 0 ? <div className="my-1 h-px w-6 shrink-0 bg-border" /> : null}
          {section.map((group) => (
            <ToolGroupButton key={group.key} group={group} activeTool={activeTool} onPick={setTool} />
          ))}
        </Fragment>
      ))}

      <div className="my-1 h-px w-6 shrink-0 bg-border" />
      <MagnetButton />
      <IconButton
        label={stayInDrawMode ? '連續畫線：開（畫完不回到游標）' : '連續畫線：關（畫完回到游標）'}
        tooltipSide="right"
        pressed={stayInDrawMode}
        onClick={toggleStayInDrawMode}
        data-testid="stay-in-draw-mode"
      >
        <PenLine size={18} />
      </IconButton>
      <IconButton
        label={lockAll ? '解除鎖定全部畫線' : '鎖定全部畫線（不能拖動）'}
        tooltipSide="right"
        pressed={lockAll}
        onClick={toggleLockAll}
        data-testid="lock-all-drawings"
      >
        {lockAll ? <Lock size={18} /> : <LockOpen size={18} />}
      </IconButton>

      <div className="my-1 h-px w-6 shrink-0 bg-border" />
      <IconButton label="復原" shortcut={`${MOD}+Z`} tooltipSide="right" disabled={!canUndo} onClick={undo} data-testid="undo">
        <Undo2 size={18} />
      </IconButton>
      <IconButton
        label="重做"
        shortcut={`${MOD}+Shift+Z`}
        tooltipSide="right"
        disabled={!canRedo}
        onClick={redo}
        data-testid="redo"
      >
        <Redo2 size={18} />
      </IconButton>
      <IconButton
        label={hidden ? '顯示手動畫線' : '隱藏手動畫線'}
        tooltipSide="right"
        pressed={hidden}
        disabled={count === 0}
        onClick={toggleHidden}
        data-testid="toggle-drawings"
      >
        {hidden ? <EyeOff size={18} /> : <Eye size={18} />}
      </IconButton>
      <IconButton
        label="刪除選取的圖形"
        shortcut="Del"
        tooltipSide="right"
        disabled={!selectedId}
        onClick={() => selectedId && remove(selectedId)}
        data-testid="delete-selected"
      >
        <Trash2 size={18} />
      </IconButton>
      <IconButton
        label="清除全部手動畫線"
        tooltipSide="right"
        disabled={count === 0}
        onClick={() => setConfirmClear(true)}
        data-testid="clear-drawings"
      >
        <XCircle size={18} />
      </IconButton>

      <ConfirmDialog
        open={confirmClear}
        onOpenChange={setConfirmClear}
        title="清除全部手動畫線？"
        description={`將移除兩張圖上的 ${count} 個圖形。清除後仍可用「復原」還原。`}
        confirmLabel="清除"
        onConfirm={clear}
      />
    </nav>
  )
}

const MAGNET_OPTIONS: { mode: MagnetMode; label: string; hint: string }[] = [
  { mode: 'off', label: '關閉', hint: '點在哪裡就畫在哪裡' },
  { mode: 'weak', label: '弱磁吸', hint: '靠近 K 棒的開高低收時吸附' },
  { mode: 'strong', label: '強磁吸', hint: '一律吸附到最近的開高低收' },
]

/** Snaps drawing points to a bar's open, high, low or close, as TradingView's magnet. */
function MagnetButton() {
  const magnet = useDrawingPrefs((s) => s.magnet)
  const setMagnet = useDrawingPrefs((s) => s.setMagnet)
  const current = MAGNET_OPTIONS.find((o) => o.mode === magnet) ?? MAGNET_OPTIONS[0]!
  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <IconButton
          label={`磁吸：${current.label}`}
          tooltipSide="right"
          pressed={magnet !== 'off'}
          data-testid="magnet"
          data-mode={magnet}
        >
          <Magnet size={18} />
        </IconButton>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          side="right"
          align="start"
          sideOffset={6}
          className="z-50 w-56 rounded-lg border border-border-strong bg-surface p-1 shadow-pop"
          data-testid="magnet-menu"
        >
          {MAGNET_OPTIONS.map((option) => (
            <Popover.Close asChild key={option.mode}>
              <button
                type="button"
                onClick={() => setMagnet(option.mode)}
                aria-pressed={magnet === option.mode}
                data-testid={`magnet-${option.mode}`}
                className={cn(
                  'flex w-full items-start gap-2 rounded-md px-2 py-1.5 text-left hover:bg-hover',
                  magnet === option.mode && 'bg-accent-soft',
                )}
              >
                <span className="mt-0.5 w-3.5 shrink-0 text-accent">{magnet === option.mode ? <Check size={14} /> : null}</span>
                <span>
                  <span className="block text-[13px] text-text">{option.label}</span>
                  <span className="block text-xs text-muted">{option.hint}</span>
                </span>
              </button>
            </Popover.Close>
          ))}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

const toolLabel = (tool: ToolDefinition) => (tool.hint ? `${tool.label}（${tool.hint}）` : tool.label)

/**
 * A rail button for a group of tools: it arms the tool shown, and its arrow lists the others.
 * A group of one is a plain button.
 */
function ToolGroupButton(props: { group: ToolGroup; activeTool: ToolId; onPick: (tool: ToolId) => void }) {
  const { group, activeTool, onPick } = props
  const remembered = useDrawingPrefs((s) => s.groupTool[group.key])
  const active = group.tools.find((t) => t.id === activeTool)
  const shown = active ?? group.tools.find((t) => t.id === remembered) ?? group.tools[0]!
  const many = group.tools.length > 1
  return (
    <div className={cn('relative flex shrink-0 items-center', many && 'pr-0')}>
      <IconButton
        label={toolLabel(shown)}
        shortcut={shown.shortcut}
        tooltipSide="right"
        pressed={!!active}
        onClick={() => onPick(shown.id)}
        data-testid={`tool-${shown.id}`}
      >
        <shown.icon size={18} />
      </IconButton>
      {many ? (
        <Popover.Root>
          <Popover.Trigger asChild>
            <button
              type="button"
              aria-label={`更多${group.label}工具`}
              data-testid={`tool-more-${group.key}`}
              className="absolute -right-1.5 bottom-0 flex h-3.5 w-3 items-center justify-center rounded-sm text-faint hover:bg-hover hover:text-text"
            >
              <ChevronRight size={10} strokeWidth={3} />
            </button>
          </Popover.Trigger>
          <Popover.Portal>
            <Popover.Content
              side="right"
              align="start"
              sideOffset={10}
              className="z-50 w-60 rounded-lg border border-border-strong bg-surface p-1 shadow-pop"
              data-testid={`tool-menu-${group.key}`}
            >
              <p className="px-2 pt-1 pb-1.5 text-[11px] text-faint">{group.label}</p>
              {group.tools.map((tool) => (
                <Popover.Close asChild key={tool.id}>
                  <button
                    type="button"
                    onClick={() => {
                      useDrawingPrefs.getState().setGroupTool(group.key, tool.id)
                      onPick(tool.id)
                    }}
                    aria-pressed={activeTool === tool.id}
                    data-testid={`tool-pick-${tool.id}`}
                    className={cn(
                      'flex h-8 w-full items-center gap-2.5 rounded-md px-2 text-left text-[13px] text-text hover:bg-hover',
                      activeTool === tool.id && 'bg-accent-soft text-accent',
                    )}
                  >
                    <tool.icon size={16} />
                    <span className="flex-1">{tool.label}</span>
                    {tool.shortcut ? (
                      <kbd className="rounded-sm border border-border-strong px-1 font-sans text-[11px] text-muted">
                        {tool.shortcut}
                      </kbd>
                    ) : null}
                  </button>
                </Popover.Close>
              ))}
            </Popover.Content>
          </Popover.Portal>
        </Popover.Root>
      ) : null}
    </div>
  )
}
