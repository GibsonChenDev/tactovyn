import * as Popover from '@radix-ui/react-popover'
import { Check, Lock, LockOpen, Pencil, Settings2, Trash2 } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/shared/lib/cn'
import { IconButton } from '@/shared/ui/IconButton'
import { Tooltip } from '@/shared/ui/Tooltip'
import { useDrawings, type Drawing, type DrawingStyle, type LineDash } from './drawings'
import { useDrawingPrefs } from './drawingPrefs'
import {
  DASH_LABEL,
  DEFAULT_TEXT_SIZE,
  DRAWING_COLORS,
  DRAWING_WIDTHS,
  LINE_DASHES,
  TEXT_SIZES,
  dashPattern,
  styleControls,
} from './drawingStyle'
import { useFibSettings } from './fibSettings'
import { OVERLAY } from './overlays/names'
import { useTextEditor } from './textEditorStore'

const FIB_OVERLAYS: ReadonlySet<string> = new Set([OVERLAY.fibRetracement, OVERLAY.fibExtension])

/** Change a drawing's style, and remember it for the next drawing of that kind. */
function setStyle(drawing: Drawing, patch: DrawingStyle) {
  useDrawings.getState().update(drawing.id, { style: patch })
  useDrawingPrefs.getState().rememberStyle(drawing.overlay, patch)
}

function Picker(props: { label: string; testId: string; trigger: ReactNode; children: ReactNode }) {
  return (
    <Popover.Root>
      <Tooltip label={props.label} side="bottom">
        <Popover.Trigger asChild>
          <button
            type="button"
            aria-label={props.label}
            data-testid={props.testId}
            className="inline-flex h-8 min-w-8 shrink-0 items-center justify-center gap-1 rounded-md px-1.5 text-muted transition-colors hover:bg-hover hover:text-text"
          >
            {props.trigger}
          </button>
        </Popover.Trigger>
      </Tooltip>
      <Popover.Portal>
        <Popover.Content
          side="bottom"
          sideOffset={6}
          className="z-50 rounded-lg border border-border-strong bg-surface p-2 shadow-pop"
        >
          {props.children}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

function LineSample({ width, dash }: { width: number; dash: LineDash }) {
  const pattern = dash && dash !== 'solid' ? dashPattern(dash, width).join(' ') : undefined
  return (
    <svg width="40" height="10" aria-hidden="true">
      <line x1="2" y1="5" x2="38" y2="5" stroke="currentColor" strokeWidth={width} strokeDasharray={pattern} />
    </svg>
  )
}

function OptionRow(props: { selected: boolean; onSelect: () => void; children: ReactNode; testId: string }) {
  return (
    <Popover.Close asChild>
      <button
        type="button"
        onClick={props.onSelect}
        data-testid={props.testId}
        aria-pressed={props.selected}
        className={cn(
          'flex h-8 w-full items-center gap-2 rounded-md px-2 text-xs text-text hover:bg-hover',
          props.selected && 'bg-accent-soft',
        )}
      >
        <span className="w-3.5">{props.selected ? <Check size={14} /> : null}</span>
        {props.children}
      </button>
    </Popover.Close>
  )
}

/** Floats over the chart while a drawing is selected, as on TradingView. */
export function DrawingToolbar({ drawing }: { drawing: Drawing }) {
  const lockAll = useDrawingPrefs((s) => s.lockAll)
  const controls = styleControls(drawing.overlay)
  const style = drawing.style ?? {}
  const locked = drawing.locked === true
  const width = style.width ?? 1
  const fontSize = style.fontSize ?? DEFAULT_TEXT_SIZE

  return (
    <div
      role="toolbar"
      aria-label="畫線工具列"
      data-testid="drawing-toolbar"
      data-overlay={drawing.overlay}
      className="absolute top-2 left-1/2 z-10 flex -translate-x-1/2 items-center gap-0.5 rounded-md border border-border-strong bg-surface p-0.5 shadow-pop"
    >
      {controls.color ? (
        <Picker
          label="顏色"
          testId="drawing-color"
          trigger={
            <span
              className="size-4 rounded-sm border border-border-strong"
              style={{ background: style.color ?? 'var(--accent)' }}
            />
          }
        >
          <div className="grid grid-cols-5 gap-1.5" data-testid="drawing-colors">
            {DRAWING_COLORS.map((color) => (
              <Popover.Close asChild key={color}>
                <button
                  type="button"
                  aria-label={color}
                  aria-pressed={style.color === color}
                  onClick={() => setStyle(drawing, { color })}
                  data-testid={`drawing-color-${color.slice(1)}`}
                  className={cn(
                    'size-6 rounded-md border border-border-strong',
                    style.color === color && 'ring-2 ring-accent ring-offset-1 ring-offset-surface',
                  )}
                  style={{ background: color }}
                />
              </Popover.Close>
            ))}
          </div>
          <Popover.Close asChild>
            <button
              type="button"
              onClick={() => setStyle(drawing, { color: undefined })}
              data-testid="drawing-color-default"
              className="mt-2 flex h-7 w-full items-center gap-2 rounded-md px-1.5 text-xs text-muted hover:bg-hover hover:text-text"
            >
              <span className="size-4 rounded-sm border border-border-strong" style={{ background: 'var(--accent)' }} />
              預設顏色
            </button>
          </Popover.Close>
        </Picker>
      ) : null}

      {controls.line ? (
        <>
          <Picker label="粗細" testId="drawing-width" trigger={<span className="text-xs tabular">{width}px</span>}>
            <div className="flex w-32 flex-col">
              {DRAWING_WIDTHS.map((w) => (
                <OptionRow key={w} selected={width === w} onSelect={() => setStyle(drawing, { width: w })} testId={`drawing-width-${w}`}>
                  <LineSample width={w} dash="solid" />
                  <span className="tabular">{w}px</span>
                </OptionRow>
              ))}
            </div>
          </Picker>
          <Picker label="線型" testId="drawing-dash" trigger={<LineSample width={1.5} dash={style.dash ?? 'solid'} />}>
            <div className="flex w-32 flex-col">
              {LINE_DASHES.map((dash) => (
                <OptionRow
                  key={dash}
                  selected={(style.dash ?? 'solid') === dash}
                  onSelect={() => setStyle(drawing, { dash })}
                  testId={`drawing-dash-${dash}`}
                >
                  <LineSample width={1.5} dash={dash} />
                  {DASH_LABEL[dash]}
                </OptionRow>
              ))}
            </div>
          </Picker>
        </>
      ) : null}

      {controls.text ? (
        <>
          <Picker label="字級" testId="drawing-font-size" trigger={<span className="text-xs tabular">{fontSize}</span>}>
            <div className="flex w-24 flex-col">
              {TEXT_SIZES.map((size) => (
                <OptionRow
                  key={size}
                  selected={fontSize === size}
                  onSelect={() => setStyle(drawing, { fontSize: size })}
                  testId={`drawing-font-size-${size}`}
                >
                  <span className="tabular">{size}</span>
                </OptionRow>
              ))}
            </div>
          </Picker>
          <IconButton
            label="編輯文字"
            tooltipSide="bottom"
            onClick={() => useTextEditor.getState().open(drawing.id)}
            data-testid="drawing-edit-text"
          >
            <Pencil size={16} />
          </IconButton>
        </>
      ) : null}

      {FIB_OVERLAYS.has(drawing.overlay) ? (
        <IconButton
          label="Fibonacci 設定"
          tooltipSide="bottom"
          onClick={() => useFibSettings.getState().setDialogOpen(true)}
          data-testid="fib-open-settings"
        >
          <Settings2 size={16} />
        </IconButton>
      ) : null}

      <IconButton
        label={lockAll ? '全部畫線已鎖定（在左側工具列解除）' : locked ? '解除鎖定' : '鎖定（不能拖動）'}
        tooltipSide="bottom"
        pressed={locked || lockAll}
        disabled={lockAll}
        onClick={() => useDrawings.getState().update(drawing.id, { locked: !locked })}
        data-testid="drawing-lock"
      >
        {locked || lockAll ? <Lock size={16} /> : <LockOpen size={16} />}
      </IconButton>
      <IconButton
        label="刪除"
        shortcut="Del"
        tooltipSide="bottom"
        onClick={() => useDrawings.getState().remove(drawing.id)}
        data-testid="drawing-delete"
      >
        <Trash2 size={16} />
      </IconButton>
    </div>
  )
}
