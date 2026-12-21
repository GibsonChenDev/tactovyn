import * as Dialog from '@radix-ui/react-dialog'
import { useState } from 'react'
import { Button } from '@/shared/ui/Button'
import { useDrawings, type Drawing } from './drawings'
import { TEXT_MAX_LENGTH, useTextEditor } from './textEditorStore'

/**
 * Edits a text drawing's words: opened right after one is placed, by double-clicking it, or from
 * its toolbar. A text left empty is removed, as on TradingView.
 */
export function TextEditorDialog() {
  const editingId = useTextEditor((s) => s.editingId)
  const close = useTextEditor((s) => s.close)
  const drawing = useDrawings((s) => s.drawings.find((d) => d.id === editingId))
  // Keyed by drawing so each opening starts from that drawing's words.
  return <TextEditorBody key={drawing?.id ?? 'none'} drawing={drawing} close={close} />
}

function TextEditorBody({ drawing, close }: { drawing: Drawing | undefined; close: () => void }) {
  const [value, setValue] = useState(drawing?.text ?? '')

  const finish = (save: boolean) => {
    const store = useDrawings.getState()
    if (drawing) {
      const text = (save ? value : (drawing.text ?? '')).trim()
      if (!text) store.remove(drawing.id)
      else if (save) store.update(drawing.id, { text: value.trimEnd() })
    }
    close()
  }

  return (
    <Dialog.Root open={!!drawing} onOpenChange={(open) => !open && finish(false)}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/30" />
        <Dialog.Content
          className="fixed top-1/2 left-1/2 z-50 w-[min(420px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border-strong bg-surface p-5 shadow-pop"
          data-testid="text-editor"
        >
          <Dialog.Title className="text-[15px] font-semibold text-text">文字</Dialog.Title>
          <Dialog.Description className="mt-1 text-xs text-muted">
            Enter 換行，{navigator.platform.includes('Mac') ? '⌘' : 'Ctrl'}+Enter 完成。留空會刪除這個文字。
          </Dialog.Description>
          <textarea
            autoFocus
            value={value}
            maxLength={TEXT_MAX_LENGTH}
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                event.preventDefault()
                finish(true)
              }
            }}
            rows={4}
            className="mt-3 w-full resize-y rounded-md border border-border bg-bg px-2.5 py-2 text-[13px] text-text outline-none focus:border-accent"
            data-testid="text-editor-input"
          />
          <div className="mt-4 flex justify-end gap-2">
            <Button onClick={() => finish(false)}>取消</Button>
            <Button variant="primary" onClick={() => finish(true)} data-testid="text-editor-save">
              完成
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
