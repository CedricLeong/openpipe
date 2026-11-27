export type PipelineStatus = 'idle' | 'running' | 'healthy' | 'degraded' | 'failed' | 'healing'
export type AutoHealMode = 'auto' | 'require_approval' | 'disabled'

export interface PipelineSpec {
  id: string
  name: string
  description: string
  owner_agent: string
  provider: string
  model: string
  schedule_minutes: number
  auto_heal: AutoHealMode
  source_type: string
  destination: string
  status: PipelineStatus
  created_at: string
  updated_at: string
  last_run_at: string | null
  last_error: string | null
  row_count: number
  tables: string[]
}

export interface RunRecord {
  id: string
  pipeline_id: string
  trigger: string
  status: 'running' | 'success' | 'failed'
  started_at: string
  finished_at: string | null
  duration_ms: number
  rows_loaded: number
  tables_snapshot: Record<string, { name: string; type: string }[]>
  stdout: string
  stderr: string
  error_summary: string | null
}

export interface ChatMessage {
  id: string
  pipeline_id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  created_at: string
  metadata: Record<string, unknown>
}

export interface TransferManifest {
  id: string
  filename: string
  producer_pipeline: string
  consumer_pipelines: string[]
  table_name: string
  row_count: number
  size_bytes: number
  sha256: string
  schema_columns: { name: string; type: string }[]
  created_at: string
  verified: boolean
}

export interface ApprovalRequest {
  id: string
  pipeline_id: string
  action_type: string
  summary: string
  diff_preview: string
  status: 'pending' | 'approved' | 'rejected'
  created_at: string
  resolved_at: string | null
}

export interface AuditEvent {
  timestamp: string
  actor: string
  pipeline_id: string | null
  action: string
  outcome: string
  details: Record<string, unknown>
}

export interface ProviderInfo {
  id: string
  label: string
  kind: 'api' | 'local' | 'cli' | 'builtin'
  available: boolean
  default_model: string
  note: string
}

export interface HealthInfo {
  status: string
  version: string
  workspace: string
  pipelines_count: number
  pending_approvals: number
}
