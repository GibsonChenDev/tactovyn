import {
  ArrowUpRight,
  Minus,
  MousePointer2,
  MoveHorizontal,
  MoveVertical,
  Ruler,
  Slash,
  Square,
  type LucideIcon,
} from 'lucide-react'
import type { ToolId } from '@/features/chart/drawings'
import { ChannelIcon, FibExtensionIcon, FibRetracementIcon } from './toolIcons'

export interface ToolDefinition {
  id: ToolId
  label: string
  shortcut?: string
  icon: LucideIcon | ((props: { size?: number }) => React.JSX.Element)
  hint?: string
}

/** Grouped as shown in the tool rail. Every entry is a working tool. */
export const TOOL_GROUPS: ToolDefinition[][] = [
  [{ id: 'cursor', label: '十字準線／選取', shortcut: 'Esc', icon: MousePointer2 }],
  [
    { id: 'trend', label: '趨勢線', shortcut: 'T', icon: Slash, hint: '點兩下：起點、終點' },
    { id: 'ray', label: '射線', icon: ArrowUpRight, hint: '點兩下：起點、方向' },
    { id: 'hline', label: '水平線', shortcut: 'H', icon: Minus, hint: '點一下' },
    { id: 'hray', label: '水平射線', icon: MoveHorizontal, hint: '點兩下' },
    { id: 'vline', label: '垂直線', shortcut: 'V', icon: MoveVertical, hint: '點一下' },
    { id: 'channel', label: '平行通道', icon: ChannelIcon, hint: '點三下：基準線兩點、通道寬度' },
  ],
  [
    { id: 'rect', label: '矩形', shortcut: 'R', icon: Square, hint: '點兩下：對角兩點' },
    {
      id: 'fibRetracement',
      label: 'Fibonacci 回撤',
      shortcut: 'F',
      icon: FibRetracementIcon,
      hint: '點兩下：波段起點、終點；選取後可在工具列設定比例',
    },
    { id: 'fibExtension', label: 'Fibonacci 擴展', icon: FibExtensionIcon, hint: '點三下：A、B、C' },
    { id: 'measure', label: '測距', shortcut: 'M', icon: Ruler, hint: '點兩下：價差、Pips、K 棒數、時間' },
  ],
]

export const TOOLS: ToolDefinition[] = TOOL_GROUPS.flat()

export const TOOL_BY_SHORTCUT = new Map(
  TOOLS.filter((t) => t.shortcut && t.shortcut.length === 1).map((t) => [t.shortcut!.toLowerCase(), t.id]),
)
