import { Eye, EyeOff, Redo2, Trash2, Undo2, XCircle } from 'lucide-react'
import { Fragment, useState } from 'react'
import { useDrawings } from '@/features/chart/drawings'
import { ConfirmDialog } from '@/shared/ui/ConfirmDialog'
import { IconButton } from '@/shared/ui/IconButton'
import { TOOL_GROUPS } from './tools'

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

  return (
    <nav
      aria-label="繪圖工具"
      data-drawing-count={count}
      className="flex w-11 shrink-0 flex-col items-center gap-0.5 overflow-y-auto border-r border-border bg-surface py-1.5"
    >
      {TOOL_GROUPS.map((group, index) => (
        <Fragment key={group[0]?.id}>
          {index > 0 ? <div className="my-1 h-px w-6 shrink-0 bg-border" /> : null}
          {group.map((tool) => (
            <IconButton
              key={tool.id}
              label={tool.hint ? `${tool.label}（${tool.hint}）` : tool.label}
              shortcut={tool.shortcut}
              tooltipSide="right"
              pressed={activeTool === tool.id}
              onClick={() => setTool(tool.id)}
              data-testid={`tool-${tool.id}`}
            >
              <tool.icon size={18} />
            </IconButton>
          ))}
        </Fragment>
      ))}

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
