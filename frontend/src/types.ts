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
