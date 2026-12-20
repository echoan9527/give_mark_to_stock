import type {
  BreadthResponse,
  LatestResponse,
  PositionItem,
  PositionPayload,
  ScanRun,
  ScanTriggerPayload
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/+$/, '') || ''

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {})
    },
    ...init
  })
  if (!response.ok) {
    let detail = `请求失败：${response.status}`
    try {
      const body = await response.json()
      if (body && typeof body.detail === 'string') {
        detail = body.detail
      }
    } catch {
      // keep status message
    }
    throw new Error(detail)
  }
  return response.json() as Promise<T>
}

export function fetchLatest() {
  return request<LatestResponse>('/api/v1/runs/latest')
}

export function fetchDates() {
  return request<{ dates: string[] }>('/api/v1/runs/dates')
}

export function fetchRuns(executionDate: string) {
  return request<{ runs: ScanRun[] }>(`/api/v1/runs?execution_date=${encodeURIComponent(executionDate)}`)
}

export function fetchRun(runId: string) {
  return request<ScanRun>(`/api/v1/runs/${encodeURIComponent(runId)}`)
}

export function deleteRun(runId: string) {
  return request<{ deleted: boolean; run_id: string }>(`/api/v1/runs/${encodeURIComponent(runId)}`, {
    method: 'DELETE'
  })
}

export function fetchMarketBreadth(days = 60) {
  return request<BreadthResponse>(`/api/v1/market/breadth?days=${days}`)
}

export function exportRunUrl(runId: string, kind: 'buy' | 'sell') {
  return `${API_BASE}/api/v1/runs/${encodeURIComponent(runId)}/export?kind=${kind}`
}

export function fetchActiveScan() {
  return request<{ active: ScanRun | null }>('/api/v1/scans/active')
}

export function triggerScan(payload: ScanTriggerPayload = {}) {
  return request<{ run_id: string; status: string }>('/api/v1/scans/trigger', {
    method: 'POST',
    body: JSON.stringify(payload)
  })
}

export function fetchPositions(status: 'open' | 'closed' | 'all' = 'open') {
  return request<{ positions: PositionItem[] }>(`/api/v1/positions?status=${status}`)
}

export function createPosition(payload: PositionPayload) {
  return request<PositionItem>('/api/v1/positions', {
    method: 'POST',
    body: JSON.stringify(payload)
  })
}

export function updatePosition(id: number, payload: Partial<PositionPayload>) {
  return request<PositionItem>(`/api/v1/positions/${id}`, {
    method: 'PUT',
    body: JSON.stringify(payload)
  })
}

export function deletePosition(id: number) {
  return request<{ deleted: boolean; id: number }>(`/api/v1/positions/${id}`, {
    method: 'DELETE'
  })
}
