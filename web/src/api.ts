import type {
  ApprovalRequest,
  AuditEvent,
  AutoHealMode,
  ChatMessage,
  HealthInfo,
  PipelineSpec,
  ProviderInfo,
  RunRecord,
  TransferManifest,
} from './types'

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => req<HealthInfo>('/api/health'),
  providers: () => req<ProviderInfo[]>('/api/providers'),
  getSettings: () => req<Record<string, unknown>>('/api/settings'),
  updateSettings: (payload: Record<string, unknown>) =>
    req<Record<string, unknown>>('/api/settings', { method: 'PUT', body: JSON.stringify(payload) }),

  listPipelines: () => req<PipelineSpec[]>('/api/pipelines'),
  createPipeline: (payload: {
    prompt: string
    name?: string
    provider: string
    model?: string
    schedule_minutes: number
    auto_heal: AutoHealMode
  }) => req<PipelineSpec>('/api/pipelines', { method: 'POST', body: JSON.stringify(payload) }),
  deletePipeline: (id: string) => req<{ deleted: boolean }>(`/api/pipelines/${id}`, { method: 'DELETE' }),

  runPipeline: (id: string) => req<RunRecord>(`/api/pipelines/${id}/run`, { method: 'POST' }),
  listRuns: (id: string) => req<RunRecord[]>(`/api/pipelines/${id}/runs`),
  simulateDrift: (id: string) =>
    req<{ drift: string; run: RunRecord }>(`/api/pipelines/${id}/simulate-drift`, { method: 'POST' }),
  healPipeline: (id: string) =>
    req<Record<string, unknown>>(`/api/pipelines/${id}/heal`, { method: 'POST' }),

  listMessages: (id: string) => req<ChatMessage[]>(`/api/pipelines/${id}/messages`),
  sendChat: (id: string, message: string) =>
    req<Record<string, unknown>>(`/api/pipelines/${id}/chat`, {
      method: 'POST',
      body: JSON.stringify({ message }),
    }),

  getFiles: (id: string) => req<Record<string, string>>(`/api/pipelines/${id}/files`),
  saveFile: (id: string, filename: string, content: string) =>
    req<{ saved: boolean }>(`/api/pipelines/${id}/files/${filename}`, {
      method: 'PUT',
      body: JSON.stringify({ content }),
    }),

  getTables: (id: string) =>
    req<{ tables: Record<string, { name: string; type: string }[]>; total_rows: number }>(
      `/api/pipelines/${id}/tables`,
    ),
  querySql: (id: string, sql: string) =>
    req<{ columns: string[]; rows: unknown[][]; row_count: number }>(`/api/pipelines/${id}/query`, {
      method: 'POST',
      body: JSON.stringify({ sql }),
    }),

  listTransfers: () => req<TransferManifest[]>('/api/transfers'),
  createTransfer: (payload: {
    producer_pipeline: string
    table_name: string
    consumer_pipelines: string[]
    format: 'parquet' | 'csv'
  }) => req<TransferManifest>('/api/transfers', { method: 'POST', body: JSON.stringify(payload) }),

  listApprovals: () => req<ApprovalRequest[]>('/api/approvals'),
  approve: (id: string) => req<Record<string, unknown>>(`/api/approvals/${id}/approve`, { method: 'POST' }),
  reject: (id: string) => req<ApprovalRequest>(`/api/approvals/${id}/reject`, { method: 'POST' }),

  listAudit: () => req<AuditEvent[]>('/api/audit'),
}
