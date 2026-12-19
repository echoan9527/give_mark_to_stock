import type { LatestResponse, ScanRun } from './types'

async function request<T>(path: string): Promise<T> {
  const response = await fetch(path)
  if (!response.ok) {
    throw new Error(`请求失败：${response.status}`)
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
