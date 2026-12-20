export type RunStatus = 'running' | 'succeeded' | 'failed' | 'skipped'

export interface ScanRun {
  run_id: string
  execution_date: string
  target_date: string
  signal_date: string | null
  benchmark_date: string | null
  started_at: string
  finished_at: string | null
  status: RunStatus
  error: string | null
  log_path: string | null
  report_dir: string | null
  pool_count: number | null
  active_count: number | null
  signal_day_count: number | null
  progress_done?: number | null
  progress_total?: number | null
  progress_valid?: number | null
  progress_skipped?: number | null
  progress_message?: string | null
  source: string | null
  market_state: Record<string, unknown> | null
  regime_controls: Record<string, unknown> | null
  params: Record<string, unknown> | null
  buy_signals?: Record<string, unknown>[]
  sell_checks?: Record<string, unknown>[]
  position_snapshots?: Record<string, unknown>[]
}

export interface LatestResponse {
  result: ScanRun | null
  recent_run: ScanRun | null
  server_date?: string
  is_today_execution?: boolean
  stale_notice?: string | null
}

export interface PositionItem {
  id: number
  symbol: string
  name: string
  buy_date: string
  buy_price: number
  shares: number
  signal_regime: string
  note: string
  status: 'open' | 'closed'
  created_at: string
  updated_at: string
  latest_close?: number | null
  latest_trade_date?: string | null
  cost_value?: number
  market_value?: number | null
  unrealized_pnl?: number | null
  unrealized_pnl_rate?: number | null
}

export interface BreadthPoint {
  date: string
  ma20_ratio: number
  ma60_ratio: number
  stock_count: number
  bench_close: number | null
  regime: '强' | '中' | '弱'
}

export interface BreadthResponse {
  days: number
  thresholds: {
    strong_ma20: number
    neutral_ma20: number
    strong_ma60: number
    neutral_ma60: number
  }
  series: BreadthPoint[]
}

export interface PositionPayload {
  symbol: string
  name: string
  buy_date: string
  buy_price: number
  shares: number
  signal_regime: string
  note: string
  status?: 'open' | 'closed'
}

export interface ScanTriggerPayload {
  target_date?: string | null
  check_calendar?: boolean
  force?: boolean
}

export interface AuthUser {
  id: number
  username: string
  display_name: string
}

export interface AuthStateResponse {
  authenticated: boolean
  user: AuthUser | null
}
