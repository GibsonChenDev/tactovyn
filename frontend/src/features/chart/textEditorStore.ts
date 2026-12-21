import { create } from 'zustand'

/** Which text drawing's words are being edited, if any. */
export const useTextEditor = create<{ editingId: string | null; open: (id: string) => void; close: () => void }>(
  (set) => ({
    editingId: null,
    open: (editingId) => set({ editingId }),
    close: () => set({ editingId: null }),
  }),
)

export const TEXT_MAX_LENGTH = 500
