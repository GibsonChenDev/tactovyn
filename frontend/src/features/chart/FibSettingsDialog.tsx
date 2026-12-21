import * as Dialog from '@radix-ui/react-dialog'
import { Button } from '@/shared/ui/Button'
import { ToggleChip } from '@/shared/ui/ToggleChip'
import { FIB_RETRACEMENT_CHOICES } from './drawingMath'
import { DEFAULT_FIB_STYLE, useFibSettings } from './fibSettings'

const isDefault = (levels: number[], extendRight: boolean) =>
  extendRight === DEFAULT_FIB_STYLE.extendRight && levels.join() === DEFAULT_FIB_STYLE.levels.join()

/** Which retracement ratios to draw and how far the lines run. Changes apply at once. */
export function FibSettingsForm() {
  const levels = useFibSettings((s) => s.levels)
  const extendRight = useFibSettings((s) => s.extendRight)
  const { toggleLevel, setExtendRight, reset } = useFibSettings.getState()

  return (
    <div className="flex flex-col gap-4" data-testid="fib-settings">
      <div>
        <p className="text-[13px] text-text">回撤比例</p>
        <p className="mt-0.5 text-xs text-faint">0 在波段終點，1 在起點；大於 1 與負數在波段之外，常用來找目標。至少保留一個。</p>
        <div className="mt-2 grid grid-cols-[repeat(auto-fill,minmax(76px,1fr))] gap-1">
          {FIB_RETRACEMENT_CHOICES.map((level) => (
            <ToggleChip
              key={level}
              pressed={levels.includes(level)}
              onPressedChange={() => toggleLevel(level)}
              data-testid={`fib-level-${level}`}
            >
              <span className="tabular">{level}</span>
            </ToggleChip>
          ))}
        </div>
      </div>
      <div>
        <ToggleChip pressed={extendRight} onPressedChange={setExtendRight} data-testid="fib-extend-right">
          線條延伸到圖表右緣
        </ToggleChip>
        <p className="mt-0.5 pl-2 text-xs text-faint">關閉時，線條只畫在兩個端點之間。Fibonacci 擴展也套用這個設定。</p>
      </div>
      <div>
        <Button size="sm" variant="ghost" disabled={isDefault(levels, extendRight)} onClick={reset} data-testid="fib-reset">
          恢復預設
        </Button>
      </div>
    </div>
  )
}

/** Opened from the toolbar of a selected Fibonacci drawing, or by double-clicking one. */
export function FibSettingsDialog() {
  const open = useFibSettings((s) => s.dialogOpen)
  const setOpen = useFibSettings((s) => s.setDialogOpen)
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/30" />
        <Dialog.Content
          className="fixed top-1/2 left-1/2 z-50 w-[min(460px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border-strong bg-surface p-5 shadow-pop"
          data-testid="fib-settings-dialog"
        >
          <Dialog.Title className="text-[15px] font-semibold text-text">Fibonacci 設定</Dialog.Title>
          <Dialog.Description className="mt-1 text-xs text-muted">
            套用到所有 Fibonacci 畫線，只影響顯示，存在這台電腦。
          </Dialog.Description>
          <div className="mt-4">
            <FibSettingsForm />
          </div>
          <div className="mt-5 flex justify-end">
            <Dialog.Close asChild>
              <Button variant="primary">完成</Button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
