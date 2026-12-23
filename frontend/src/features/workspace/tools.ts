import {
  ArrowUpRight,
  Brush,
  Minus,
  MousePointer2,
  MoveHorizontal,
  MoveUpRight,
  MoveVertical,
  Ruler,
  Slash,
  Square,
  Type,
  type LucideIcon,
} from 'lucide-react'
import type { ToolId } from '@/features/chart/drawings'
import { ChannelIcon, FibExtensionIcon, FibRetracementIcon, LongPositionIcon, PathIcon, ShortPositionIcon } from './toolIcons'

export interface ToolDefinition {
  id: ToolId
  label: string
  shortcut?: string
  icon: LucideIcon | ((props: { size?: number }) => React.JSX.Element)
  hint?: string
}

/**
 * One button in the tool rail. A group of several tools shows the one picked last and opens a
 * list of the rest, as on TradingView, so the rail fits on small screens.
 */
export interface ToolGroup {
  key: string
  label: string
  tools: ToolDefinition[]
}

const POSITION_HINT = '點一下放進場價，再拖動停損、停利與右緣'

/** Sections of the rail, separated by a rule. Every entry is a working tool. */
export const TOOL_SECTIONS: ToolGroup[][] = [
  [{ key: 'cursor', label: '游標', tools: [{ id: 'cursor', label: '十字準線／選取', shortcut: 'Esc', icon: MousePointer2 }] }],
  [
    {
      key: 'lines',
      label: '線條',
      tools: [
        { id: 'trend', label: '趨勢線', shortcut: 'T', icon: Slash, hint: '點兩下：起點、終點' },
        { id: 'ray', label: '射線', icon: ArrowUpRight, hint: '點兩下：起點、方向' },
        { id: 'hline', label: '水平線', shortcut: 'H', icon: Minus, hint: '點一下' },
        { id: 'hray', label: '水平射線', icon: MoveHorizontal, hint: '點兩下' },
        { id: 'vline', label: '垂直線', shortcut: 'V', icon: MoveVertical, hint: '點一下' },
        { id: 'channel', label: '平行通道', icon: ChannelIcon, hint: '點三下：基準線兩點、通道寬度' },
        { id: 'arrow', label: '箭頭', shortcut: 'A', icon: MoveUpRight, hint: '點兩下：起點、箭頭' },
      ],
    },
    {
      key: 'path',
      label: '連續線',
      tools: [{ id: 'path', label: '連續線', shortcut: 'P', icon: PathIcon, hint: '點一下接一段，雙擊完成' }],
    },
    {
      key: 'brush',
      label: '筆刷',
      tools: [{ id: 'brush', label: '筆刷', shortcut: 'B', icon: Brush, hint: '按住滑鼠拖曳' }],
    },
    {
      key: 'fib',
      label: 'Fibonacci',
      tools: [
        { id: 'fibRetracement', label: 'Fibonacci 回撤', shortcut: 'F', icon: FibRetracementIcon, hint: '點兩下：波段起點、終點' },
        { id: 'fibExtension', label: 'Fibonacci 擴展', icon: FibExtensionIcon, hint: '點三下：A、B、C' },
      ],
    },
    {
      key: 'rect',
      label: '矩形',
      tools: [{ id: 'rect', label: '矩形', shortcut: 'R', icon: Square, hint: '點兩下：對角兩點' }],
    },
    {
      key: 'measure',
      label: '部位與測距',
      tools: [
        { id: 'longPosition', label: '多單部位', shortcut: 'L', icon: LongPositionIcon, hint: POSITION_HINT },
        { id: 'shortPosition', label: '空單部位', shortcut: 'S', icon: ShortPositionIcon, hint: POSITION_HINT },
        { id: 'measure', label: '測距', shortcut: 'M', icon: Ruler, hint: '點兩下：價差、Pips、K 棒數、時間' },
      ],
    },
    {
      key: 'text',
      label: '文字',
      tools: [{ id: 'text', label: '文字', shortcut: 'X', icon: Type, hint: '點一下，再輸入文字；雙擊可再編輯' }],
    },
  ],
]

export const TOOLS: ToolDefinition[] = TOOL_SECTIONS.flat().flatMap((group) => group.tools)

export const TOOL_BY_SHORTCUT = new Map(
  TOOLS.filter((t) => t.shortcut && t.shortcut.length === 1).map((t) => [t.shortcut!.toLowerCase(), t.id]),
)
