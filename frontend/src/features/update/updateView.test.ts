import { describe, expect, it } from 'vitest'
import type { UpdateStatus } from '@/shared/api/client'
import { describeUpdate, isSettling } from './updateView'

const status = (changes: Partial<UpdateStatus>): UpdateStatus => ({
  state: 'CURRENT',
  current: '1.0.0',
  latest: null,
  progress: null,
  message: null,
  page_url: null,
  just_updated: false,
  ...changes,
})

describe('describeUpdate', () => {
  it('shows the download share only when it is known', () => {
    expect(describeUpdate(status({ state: 'DOWNLOADING', latest: '1.1.0', progress: 0.427 }))).toBe(
      '正在下載 1.1.0 42%，可以繼續使用。',
    )
    expect(describeUpdate(status({ state: 'DOWNLOADING', latest: '1.1.0' }))).toBe('正在下載 1.1.0，可以繼續使用。')
  })

  it('names the version that is waiting', () => {
    expect(describeUpdate(status({ state: 'READY', latest: '1.1.0' }))).toBe('1.1.0 已下載，重新啟動後生效。')
  })

  it('passes on the reason given by the program', () => {
    expect(describeUpdate(status({ state: 'FAILED', message: '無法連線。' }))).toBe('無法連線。')
    expect(describeUpdate(status({ state: 'MANUAL', latest: '1.1.0', message: '請手動安裝。' }))).toBe('請手動安裝。')
  })
})

describe('isSettling', () => {
  it('is true only while a check or a download is under way', () => {
    expect((['IDLE', 'CHECKING', 'DOWNLOADING'] as const).every(isSettling)).toBe(true)
    expect((['OFF', 'CURRENT', 'READY', 'MANUAL', 'FAILED'] as const).some(isSettling)).toBe(false)
  })
})
