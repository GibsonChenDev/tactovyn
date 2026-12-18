import { Pause, Play, StepForward, TriangleAlert } from 'lucide-react'
import type { Timeframe } from '@/features/chart/timeframes'
import { stateLabel } from '@/features/sessions/labels'
import type { BacktestSession } from '@/shared/api/client'
import { cn } from '@/shared/lib/cn'
import { formatDateTime } from '@/shared/lib/time'
import { controlClass } from '@/shared/ui/controlClass'
import { IconButton } from '@/shared/ui/IconButton'
import { Tooltip } from '@/shared/ui/Tooltip'
import { paceText, progress, SPEEDS, stepUnits, type Speed } from './replayModel'
import type { Replay } from './useReplay'

interface ReplayControlsProps {
  session: BacktestSession
  replay: Replay
}

/** Play, pause, step, step size and speed, with the replay position always in view. */
export function ReplayControls({ session, replay }: ReplayControlsProps) {
  const config = session.config
  const units = stepUnits(config.anchor_timeframe as Timeframe, config.confirm_timeframe as Timeframe)
  const done = progress(session.cursor_utc_ms, config.start_utc_ms, config.end_exclusive_utc_ms)
  const status = replay.playing ? '播放中' : stateLabel(session.state)
  const compact = cn(controlClass, 'tabular h-7 w-auto px-1.5 text-xs')

  return (
    <div className="flex shrink-0 items-center gap-1" data-testid="replay-controls" data-playing={replay.playing}>
      {replay.playing ? (
        <IconButton label="暫停" shortcut="Space" onClick={replay.pause} className="size-7 bg-accent-soft text-accent" data-testid="replay-pause">
          <Pause size={15} />
        </IconButton>
      ) : (
        <IconButton label="播放" shortcut="Space" onClick={replay.play} disabled={!replay.canAdvance} className="size-7" data-testid="replay-play">
          <Play size={15} />
        </IconButton>
      )}
      <IconButton
        label={`前進一根 ${replay.unit} K 線`}
        shortcut="→"
        onClick={replay.step}
        disabled={!replay.canAdvance || replay.playing || replay.busy}
        className="size-7"
        data-testid="replay-step"
      >
        <StepForward size={15} />
      </IconButton>
      <Tooltip label="每一步前進的長度。無論選哪一種，中間的每一筆報價都會照順序處理。">
        <select
          aria-label="每一步前進的 K 線週期"
          className={compact}
          value={replay.unit}
          onChange={(e) => replay.setUnit(e.target.value as Timeframe)}
          data-testid="replay-unit"
        >
          {units.map((unit) => (
            <option key={unit} value={unit}>
              每步 {unit}
            </option>
          ))}
        </select>
      </Tooltip>
      <Tooltip label={`播放速度：${paceText(replay.speed, replay.unit)}`}>
        <select
          aria-label="播放速度"
          className={compact}
          value={replay.speed}
          onChange={(e) => replay.setSpeed(Number(e.target.value) as Speed)}
          data-testid="replay-speed"
        >
          {SPEEDS.map((speed) => (
            <option key={speed} value={speed}>
              {speed}x
            </option>
          ))}
        </select>
      </Tooltip>
      <div className="tabular ml-2 flex shrink-0 items-center gap-2 text-xs whitespace-nowrap" data-testid="replay-position">
        <span className="hidden text-faint xl:inline">回放位置</span>
        <span className="font-medium text-text" data-testid="replay-cursor">
          {formatDateTime(session.cursor_utc_ms)}
        </span>
        <span
          className={cn('rounded-sm px-1.5 py-0.5 text-[11px]', replay.playing ? 'bg-accent-soft text-accent' : 'bg-elevated text-muted')}
          data-testid="replay-state"
        >
          {status}
        </span>
        <span className="hidden text-faint lg:inline" data-testid="replay-progress">
          {Math.floor(done * 100)}%
        </span>
      </div>
      {replay.error ? (
        <span role="alert" className="ml-1 flex min-w-0 items-center gap-1 truncate text-xs text-warning" data-testid="replay-error" title={replay.error}>
          <TriangleAlert size={13} className="shrink-0" />
          <span className="truncate">{replay.error}</span>
        </span>
      ) : null}
    </div>
  )
}
