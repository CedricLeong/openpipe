import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  ArrowRightLeft,
  Bot,
  CheckCircle2,
  Code2,
  Database,
  FileText,
  Play,
  Plus,
  RefreshCw,
  Send,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from 'lucide-react'
import { api } from './api'
import type {
  ApprovalRequest,
  AuditEvent,
  AutoHealMode,
  ChatMessage,
  HealthInfo,
  PipelineSpec,
  PipelineStatus,
  ProviderInfo,
  RunRecord,
  TransferManifest,
} from './types'

type SidebarView = 'pipeline' | 'transfers' | 'approvals' | 'audit' | 'settings'
type PipelineTab = 'chat' | 'code' | 'runs' | 'duckdb'

function StatusDot({ status }: { status: PipelineStatus }) {
  const styles: Record<PipelineStatus, string> = {
    healthy: 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.6)]',
    failed: 'bg-rose-500 shadow-[0_0_8px_rgba(244,63,94,0.6)]',
    running: 'bg-amber-400 animate-pulse',
    healing: 'bg-violet-400 animate-pulse',
    degraded: 'bg-amber-500',
    idle: 'bg-zinc-500',
  }
  return <span className={`inline-block h-2.5 w-2.5 rounded-full ${styles[status] || 'bg-zinc-500'}`} />
}

export default function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [providers, setProviders] = useState<ProviderInfo[]>([])
  const [pipelines, setPipelines] = useState<PipelineSpec[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [view, setView] = useState<SidebarView>('pipeline')
  const [tab, setTab] = useState<PipelineTab>('chat')

  // Active pipeline state
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [files, setFiles] = useState<Record<string, string>>({})
  const [activeFile, setActiveFile] = useState<string>('extract_load.py')
  const [fileDraft, setFileDraft] = useState<string>('')
  const [tables, setTables] = useState<Record<string, { name: string; type: string }[]>>({})
  const [sqlInput, setSqlInput] = useState<string>('SELECT * FROM analytics.daily_revenue LIMIT 25;')
  const [sqlResult, setSqlResult] = useState<{ columns: string[]; rows: unknown[][]; row_count: number } | null>(null)
  const [sqlError, setSqlError] = useState<string | null>(null)

  // Workspace views
  const [transfers, setTransfers] = useState<TransferManifest[]>([])
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([])
  const [audit, setAudit] = useState<AuditEvent[]>([])
  const [settings, setSettings] = useState<Record<string, unknown>>({})

  // UI state
  const [chatInput, setChatInput] = useState('')
  const [busyAction, setBusyAction] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [showCreateModal, setShowCreateModal] = useState(false)

  // Create modal form
  const [newName, setNewName] = useState('')
  const [newPrompt, setNewPrompt] = useState('')
  const [newProvider, setNewProvider] = useState('auto')
  const [newSchedule, setNewSchedule] = useState(0)
  const [newAutoHeal, setNewAutoHeal] = useState<AutoHealMode>('auto')

  const notify = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast((curr) => (curr === msg ? null : curr)), 3600)
  }

  const refreshGlobal = useCallback(async () => {
    try {
      const [h, provs, pipes, apprs, trs] = await Promise.all([
        api.health(),
        api.providers(),
        api.listPipelines(),
        api.listApprovals(),
        api.listTransfers(),
      ])
      setHealth(h)
      setProviders(provs)
      setPipelines(pipes)
      setApprovals(apprs)
      setTransfers(trs)
      if (!selectedId && pipes.length > 0) {
        setSelectedId(pipes[0].id)
      }
    } catch (err) {
      console.error(err)
    }
  }, [selectedId])

  const refreshPipelineDetail = useCallback(async (id: string) => {
    try {
      const [msgs, rns, fls, tbls] = await Promise.all([
        api.listMessages(id),
        api.listRuns(id),
        api.getFiles(id),
        api.getTables(id),
      ])
      setMessages(msgs)
      setRuns(rns)
      setFiles(fls)
      setFileDraft((prev) => (fls[activeFile] !== undefined ? fls[activeFile] : prev))
      setTables(tbls.tables)
      const tableNames = Object.keys(tbls.tables)
      if (tableNames.length > 0) {
        const analyticsTable = tableNames.find((t) => t.startsWith('analytics.')) || tableNames[0]
        setSqlInput(`SELECT * FROM ${analyticsTable} LIMIT 25;`)
      }
    } catch (err) {
      console.error(err)
    }
  }, [activeFile])

  useEffect(() => {
    refreshGlobal()
  }, [refreshGlobal])

  useEffect(() => {
    if (selectedId && view === 'pipeline') {
      refreshPipelineDetail(selectedId)
    }
  }, [selectedId, view, refreshPipelineDetail])

  useEffect(() => {
    if (view === 'audit') {
      api.listAudit().then(setAudit).catch(console.error)
    } else if (view === 'settings') {
      api.getSettings().then(setSettings).catch(console.error)
    } else if (view === 'transfers') {
      api.listTransfers().then(setTransfers).catch(console.error)
    } else if (view === 'approvals') {
      api.listApprovals().then(setApprovals).catch(console.error)
    }
  }, [view])

  const selectedPipeline = pipelines.find((p) => p.id === selectedId) || null
  const pendingApprovalsCount = approvals.filter((a) => a.status === 'pending').length

  const handleCreatePipeline = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newPrompt.trim()) return
    setBusyAction('Creating pipeline...')
    try {
      const created = await api.createPipeline({
        name: newName.trim() || undefined,
        prompt: newPrompt.trim(),
        provider: newProvider,
        schedule_minutes: Number(newSchedule) || 0,
        auto_heal: newAutoHeal,
      })
      setShowCreateModal(false)
      setNewName('')
      setNewPrompt('')
      await refreshGlobal()
      setSelectedId(created.id)
      setView('pipeline')
      setTab('chat')
      notify(`Created pipeline "${created.name}"`)
    } catch (err) {
      notify(`Error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleRun = async () => {
    if (!selectedId) return
    setBusyAction('Running dlt + DuckDB pipeline...')
    try {
      const run = await api.runPipeline(selectedId)
      await Promise.all([refreshGlobal(), refreshPipelineDetail(selectedId)])
      notify(run.status === 'success' ? `Run succeeded (${run.rows_loaded} rows)` : `Run failed: ${run.error_summary}`)
    } catch (err) {
      notify(`Run error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleSimulateDrift = async () => {
    if (!selectedId) return
    setBusyAction('Simulating upstream schema drift...')
    try {
      const res = await api.simulateDrift(selectedId)
      await Promise.all([refreshGlobal(), refreshPipelineDetail(selectedId)])
      notify(`Drift injected: ${res.drift}`)
    } catch (err) {
      notify(`Error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleHeal = async () => {
    if (!selectedId) return
    setBusyAction('AI Maintainer diagnosing & healing...')
    try {
      const res = await api.healPipeline(selectedId)
      await Promise.all([refreshGlobal(), refreshPipelineDetail(selectedId)])
      if (res.status === 'healed') {
        notify('AI Self-Healing succeeded and verified!')
      } else if (res.status === 'pending_approval') {
        notify('Fix queued in Approvals tab (governance policy)')
      } else {
        notify(String(res.message || `Heal status: ${res.status}`))
      }
    } catch (err) {
      notify(`Heal error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleDeletePipeline = async () => {
    if (!selectedPipeline) return
    if (!confirm(`Delete pipeline "${selectedPipeline.name}" and its local workspace?`)) return
    await api.deletePipeline(selectedPipeline.id)
    setSelectedId(null)
    await refreshGlobal()
    notify(`Deleted "${selectedPipeline.name}"`)
  }

  const handleSendChat = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedId || !chatInput.trim()) return
    const text = chatInput.trim()
    setChatInput('')
    setBusyAction('Agent thinking...')
    try {
      await api.sendChat(selectedId, text)
      await Promise.all([refreshGlobal(), refreshPipelineDetail(selectedId)])
    } catch (err) {
      notify(`Chat error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleSaveFile = async () => {
    if (!selectedId) return
    setBusyAction(`Saving ${activeFile}...`)
    try {
      await api.saveFile(selectedId, activeFile, fileDraft)
      await refreshPipelineDetail(selectedId)
      notify(`Saved ${activeFile}`)
    } catch (err) {
      notify(`Save error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleQuerySql = async (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!selectedId || !sqlInput.trim()) return
    setSqlError(null)
    try {
      const res = await api.querySql(selectedId, sqlInput)
      setSqlResult(res)
    } catch (err) {
      setSqlError((err as Error).message)
      setSqlResult(null)
    }
  }

  const handlePublishTransfer = async (tableName: string) => {
    if (!selectedId) return
    setBusyAction(`Exporting ${tableName} to Shared/Transfers...`)
    try {
      const tr = await api.createTransfer({
        producer_pipeline: selectedId,
        table_name: tableName,
        consumer_pipelines: [],
        format: 'parquet',
      })
      await refreshGlobal()
      notify(`Published ${tr.filename} (SHA-256 verified)`)
    } catch (err) {
      notify(`Transfer error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleApprovalAction = async (id: string, approve: boolean) => {
    setBusyAction(approve ? 'Applying approved patch & verifying...' : 'Rejecting...')
    try {
      if (approve) {
        await api.approve(id)
        notify('Patch approved, applied, and verified!')
      } else {
        await api.reject(id)
        notify('Approval request rejected')
      }
      await refreshGlobal()
      if (selectedId) await refreshPipelineDetail(selectedId)
    } catch (err) {
      notify(`Error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusyAction('Saving settings...')
    try {
      const updated = await api.updateSettings(settings)
      setSettings(updated)
      await refreshGlobal()
      notify('Workspace settings saved')
    } catch (err) {
      notify(`Error: ${(err as Error).message}`)
    } finally {
      setBusyAction(null)
    }
  }

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-zinc-950 text-zinc-100">
      {/* Left Sidebar */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-zinc-800 bg-zinc-900/60">
        <div className="flex items-center justify-between border-b border-zinc-800 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
              <Database className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight">OpenPipe</div>
              <div className="text-[11px] text-zinc-400">Local-First AI Pipelines</div>
            </div>
          </div>
          <button
            onClick={() => setShowCreateModal(true)}
            className="flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 transition cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5" /> New
          </button>
        </div>

        {/* Persistent Pipeline Agents */}
        <div className="flex-1 overflow-y-auto px-2.5 py-3">
          <div className="mb-2 px-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
            Pipeline Agents ({pipelines.length})
          </div>
          {pipelines.length === 0 ? (
            <div className="rounded-lg border border-dashed border-zinc-800 p-4 text-center text-xs text-zinc-500">
              No pipelines yet. Click <strong>New</strong> to have an AI agent build one.
            </div>
          ) : (
            <div className="space-y-1">
              {pipelines.map((p) => {
                const active = view === 'pipeline' && selectedId === p.id
                return (
                  <button
                    key={p.id}
                    onClick={() => {
                      setSelectedId(p.id)
                      setView('pipeline')
                    }}
                    className={`w-full rounded-lg px-3 py-2.5 text-left transition cursor-pointer ${
                      active
                        ? 'bg-zinc-800 text-zinc-100 ring-1 ring-zinc-700'
                        : 'text-zinc-300 hover:bg-zinc-800/50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium">{p.name}</span>
                      <StatusDot status={p.status} />
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[11px] text-zinc-400">
                      <span className="truncate font-mono">{p.provider}</span>
                      <span>{p.row_count} rows</span>
                    </div>
                  </button>
                )
              })}
            </div>
          )}

          {/* Workspace Governance & Shared Artifacts */}
          <div className="mt-6 mb-2 px-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
            Workspace
          </div>
          <nav className="space-y-1">
            <button
              onClick={() => setView('transfers')}
              className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm transition cursor-pointer ${
                view === 'transfers' ? 'bg-zinc-800 text-white' : 'text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200'
              }`}
            >
              <span className="flex items-center gap-2.5">
                <ArrowRightLeft className="h-4 w-4" /> Shared Transfers
              </span>
              <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[11px] text-zinc-300">{transfers.length}</span>
            </button>
            <button
              onClick={() => setView('approvals')}
              className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm transition cursor-pointer ${
                view === 'approvals' ? 'bg-zinc-800 text-white' : 'text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200'
              }`}
            >
              <span className="flex items-center gap-2.5">
                <ShieldAlert className="h-4 w-4" /> Approvals
              </span>
              {pendingApprovalsCount > 0 && (
                <span className="rounded-full bg-amber-500/20 px-2 py-0.5 text-[11px] font-semibold text-amber-300">
                  {pendingApprovalsCount}
                </span>
              )}
            </button>
            <button
              onClick={() => setView('audit')}
              className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition cursor-pointer ${
                view === 'audit' ? 'bg-zinc-800 text-white' : 'text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200'
              }`}
            >
              <FileText className="h-4 w-4" /> Audit Log
            </button>
            <button
              onClick={() => setView('settings')}
              className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition cursor-pointer ${
                view === 'settings' ? 'bg-zinc-800 text-white' : 'text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200'
              }`}
            >
              <Settings className="h-4 w-4" /> Models & Settings
            </button>
          </nav>
        </div>

        {/* Workspace Path Footer */}
        <div className="border-t border-zinc-800 px-4 py-2.5 text-[11px] text-zinc-500">
          <div className="truncate font-mono" title={health?.workspace}>
            {health?.workspace || '~/OpenPipe'}
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <main className="relative flex flex-1 flex-col overflow-hidden">
        {/* Toast / Busy Banner */}
        {(busyAction || toast) && (
          <div className="absolute right-5 bottom-5 z-40 flex items-center gap-2 rounded-lg border border-zinc-700 bg-zinc-900/95 px-4 py-2.5 text-xs text-zinc-100 shadow-xl backdrop-blur">
            {busyAction ? <RefreshCw className="h-3.5 w-3.5 animate-spin text-emerald-400" /> : <Sparkles className="h-3.5 w-3.5 text-emerald-400" />}
            <span>{busyAction || toast}</span>
          </div>
        )}

        {/* PIPELINE VIEW */}
        {view === 'pipeline' && selectedPipeline && (
          <>
            {/* Header */}
            <header className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 bg-zinc-900/40 px-6 py-4">
              <div>
                <div className="flex items-center gap-2.5">
                  <StatusDot status={selectedPipeline.status} />
                  <h1 className="text-lg font-semibold">{selectedPipeline.name}</h1>
                  <span className="rounded-md bg-zinc-800 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
                    {selectedPipeline.provider}
                  </span>
                  <span className="rounded-md bg-zinc-800/80 px-2 py-0.5 text-[11px] text-zinc-400">
                    heal: {selectedPipeline.auto_heal}
                  </span>
                </div>
                <p className="mt-1 text-xs text-zinc-400">{selectedPipeline.description}</p>
              </div>

              <div className="flex items-center gap-2">
                <button
                  onClick={handleRun}
                  disabled={!!busyAction}
                  className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50 cursor-pointer"
                >
                  <Play className="h-3.5 w-3.5" /> Run Now
                </button>
                <button
                  onClick={handleSimulateDrift}
                  disabled={!!busyAction}
                  title="Inject an upstream schema rename to test AI self-healing"
                  className="flex items-center gap-1.5 rounded-md border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-zinc-700 disabled:opacity-50 cursor-pointer"
                >
                  <AlertTriangle className="h-3.5 w-3.5" /> Simulate Drift
                </button>
                <button
                  onClick={handleHeal}
                  disabled={!!busyAction}
                  className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition disabled:opacity-50 cursor-pointer ${
                    selectedPipeline.status === 'failed'
                      ? 'bg-violet-600 text-white hover:bg-violet-500 ring-2 ring-violet-400/40'
                      : 'border border-zinc-700 bg-zinc-800 text-zinc-200 hover:bg-zinc-700'
                  }`}
                >
                  <Wrench className="h-3.5 w-3.5" /> AI Auto-Heal
                </button>
                <button
                  onClick={handleDeletePipeline}
                  className="rounded-md p-1.5 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400 cursor-pointer"
                  title="Delete pipeline"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </header>

            {/* Tabs */}
            <div className="flex items-center gap-1 border-b border-zinc-800 px-6 pt-2">
              {(
                [
                  ['chat', 'Agent Chat', Bot],
                  ['code', 'Code & Memory', Code2],
                  ['runs', `Runs (${runs.length})`, Activity],
                  ['duckdb', `DuckDB (${Object.keys(tables).length})`, Database],
                ] as const
              ).map(([key, label, Icon]) => (
                <button
                  key={key}
                  onClick={() => setTab(key)}
                  className={`flex items-center gap-1.5 border-b-2 px-3.5 py-2.5 text-xs font-medium transition cursor-pointer ${
                    tab === key
                      ? 'border-emerald-400 text-emerald-300'
                      : 'border-transparent text-zinc-400 hover:text-zinc-200'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" /> {label}
                </button>
              ))}
            </div>

            {/* Tab Content */}
            <div className="flex-1 overflow-y-auto p-6">
              {tab === 'chat' && (
                <div className="mx-auto flex h-full max-w-3xl flex-col">
                  <div className="flex-1 space-y-3 overflow-y-auto pb-4">
                    {messages.map((m) => (
                      <div
                        key={m.id}
                        className={`rounded-xl px-4 py-3 text-sm leading-relaxed ${
                          m.role === 'user'
                            ? 'ml-12 bg-emerald-600/20 text-emerald-50 ring-1 ring-emerald-500/30'
                            : m.role === 'system'
                              ? 'bg-zinc-900 text-xs text-zinc-400 border border-zinc-800 font-mono'
                              : 'mr-12 bg-zinc-900 text-zinc-200 ring-1 ring-zinc-800'
                        }`}
                      >
                        <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                          {m.role === 'assistant' ? selectedPipeline.owner_agent : m.role}
                        </div>
                        <div className="whitespace-pre-wrap">{m.content}</div>
                        {typeof m.metadata?.diff === 'string' && m.metadata.diff && (
                          <pre className="mt-2 overflow-x-auto rounded-lg bg-zinc-950 p-3 text-[11px] text-emerald-300 border border-zinc-800">
                            {m.metadata.diff}
                          </pre>
                        )}
                      </div>
                    ))}
                  </div>
                  <form onSubmit={handleSendChat} className="mt-3 flex gap-2">
                    <input
                      value={chatInput}
                      onChange={(e) => setChatInput(e.target.value)}
                      placeholder='Ask the AI maintainer (e.g. "run pipeline", "heal", "add a 7-day rolling metric")...'
                      className="flex-1 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2.5 text-sm text-zinc-100 placeholder-zinc-500 focus:border-emerald-500 focus:outline-none"
                    />
                    <button
                      type="submit"
                      disabled={!!busyAction}
                      className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50 cursor-pointer"
                    >
                      <Send className="h-4 w-4" /> Send
                    </button>
                  </form>
                </div>
              )}

              {tab === 'code' && (
                <div className="flex h-full flex-col gap-3">
                  <div className="flex items-center justify-between">
                    <div className="flex gap-1.5">
                      {['extract_load.py', 'transform.sql', 'memory.md', 'pipeline.yaml'].map((fname) => (
                        <button
                          key={fname}
                          onClick={() => {
                            setActiveFile(fname)
                            setFileDraft(files[fname] || '')
                          }}
                          className={`rounded-md px-3 py-1.5 font-mono text-xs transition cursor-pointer ${
                            activeFile === fname
                              ? 'bg-zinc-800 text-emerald-300 ring-1 ring-zinc-700'
                              : 'text-zinc-400 hover:bg-zinc-900'
                          }`}
                        >
                          {fname}
                        </button>
                      ))}
                    </div>
                    <button
                      onClick={handleSaveFile}
                      disabled={!!busyAction}
                      className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 cursor-pointer"
                    >
                      Save {activeFile}
                    </button>
                  </div>
                  <textarea
                    value={fileDraft}
                    onChange={(e) => setFileDraft(e.target.value)}
                    spellCheck={false}
                    className="flex-1 w-full rounded-xl border border-zinc-800 bg-zinc-900 p-4 font-mono text-xs leading-relaxed text-zinc-200 focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              )}

              {tab === 'runs' && (
                <div className="space-y-3">
                  {runs.length === 0 ? (
                    <div className="text-sm text-zinc-500">No runs yet. Click Run Now above.</div>
                  ) : (
                    runs.map((r) => (
                      <div key={r.id} className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2.5">
                            <span
                              className={`rounded px-2 py-0.5 text-[11px] font-semibold uppercase ${
                                r.status === 'success'
                                  ? 'bg-emerald-500/15 text-emerald-300'
                                  : r.status === 'failed'
                                    ? 'bg-rose-500/15 text-rose-300'
                                    : 'bg-amber-500/15 text-amber-300'
                              }`}
                            >
                              {r.status}
                            </span>
                            <span className="font-mono text-xs text-zinc-300">{r.id}</span>
                            <span className="text-xs text-zinc-500">trigger: {r.trigger}</span>
                          </div>
                          <div className="text-xs text-zinc-400">
                            {r.rows_loaded} rows · {r.duration_ms}ms · {r.started_at.slice(0, 19).replace('T', ' ')}Z
                          </div>
                        </div>
                        {r.error_summary && (
                          <div className="mt-2 rounded-lg bg-rose-950/50 p-2.5 font-mono text-xs text-rose-300 border border-rose-900/60">
                            {r.error_summary}
                          </div>
                        )}
                        {(r.stdout || r.stderr) && (
                          <pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-zinc-950 p-3 text-[11px] text-zinc-400 border border-zinc-800">
                            {[r.stdout, r.stderr].filter(Boolean).join('\n\n')}
                          </pre>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}

              {tab === 'duckdb' && (
                <div className="grid h-full grid-cols-1 gap-5 lg:grid-cols-3">
                  {/* Tables list */}
                  <div className="space-y-3 overflow-y-auto">
                    <div className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                      DuckDB Tables
                    </div>
                    {Object.keys(tables).length === 0 ? (
                      <div className="text-xs text-zinc-500">Run the pipeline to materialize DuckDB tables.</div>
                    ) : (
                      Object.entries(tables).map(([tname, cols]) => (
                        <div key={tname} className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-3">
                          <div className="flex items-center justify-between gap-2">
                            <button
                              onClick={() => setSqlInput(`SELECT * FROM ${tname} LIMIT 25;`)}
                              className="truncate font-mono text-xs font-semibold text-emerald-300 hover:underline cursor-pointer"
                            >
                              {tname}
                            </button>
                            <button
                              onClick={() => handlePublishTransfer(tname)}
                              className="rounded bg-zinc-800 px-2 py-1 text-[10px] font-medium text-zinc-200 hover:bg-zinc-700 cursor-pointer"
                              title="Publish Parquet snapshot to Shared/Transfers with SHA-256 manifest"
                            >
                              Publish Transfer
                            </button>
                          </div>
                          <div className="mt-2 space-y-1">
                            {cols.map((c) => (
                              <div key={c.name} className="flex justify-between font-mono text-[11px] text-zinc-400">
                                <span>{c.name}</span>
                                <span className="text-zinc-500">{c.type}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      ))
                    )}
                  </div>

                  {/* SQL Query Console */}
                  <div className="flex flex-col gap-3 lg:col-span-2">
                    <form onSubmit={handleQuerySql} className="flex flex-col gap-2">
                      <textarea
                        rows={4}
                        value={sqlInput}
                        onChange={(e) => setSqlInput(e.target.value)}
                        className="w-full rounded-xl border border-zinc-800 bg-zinc-900 p-3 font-mono text-xs text-zinc-100 focus:border-emerald-500 focus:outline-none"
                      />
                      <div className="flex justify-end">
                        <button
                          type="submit"
                          className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 cursor-pointer"
                        >
                          <Play className="h-3.5 w-3.5" /> Run SQL
                        </button>
                      </div>
                    </form>

                    {sqlError && (
                      <div className="rounded-lg border border-rose-900 bg-rose-950/50 p-3 font-mono text-xs text-rose-300">
                        {sqlError}
                      </div>
                    )}

                    {sqlResult && (
                      <div className="flex-1 overflow-auto rounded-xl border border-zinc-800 bg-zinc-900">
                        <table className="w-full text-left text-xs">
                          <thead className="border-b border-zinc-800 bg-zinc-950/60 font-mono text-zinc-400">
                            <tr>
                              {sqlResult.columns.map((c) => (
                                <th key={c} className="px-3 py-2 font-medium">
                                  {c}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-zinc-800/70 font-mono">
                            {sqlResult.rows.map((row, idx) => (
                              <tr key={idx} className="hover:bg-zinc-800/40">
                                {row.map((val, cidx) => (
                                  <td key={cidx} className="px-3 py-2 text-zinc-200">
                                    {val === null ? <span className="text-zinc-600">NULL</span> : String(val)}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </>
        )}

        {/* EMPTY STATE */}
        {view === 'pipeline' && !selectedPipeline && (
          <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
            <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
              <Database className="h-7 w-7" />
            </div>
            <h2 className="text-xl font-semibold">Welcome to OpenPipe</h2>
            <p className="mt-2 max-w-md text-sm text-zinc-400">
              Create persistent AI-maintained data pipelines backed by Python, dlt, and DuckDB. Each pipeline has its own workspace, memory, and self-healing maintainer.
            </p>
            <button
              onClick={() => setShowCreateModal(true)}
              className="mt-6 flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-emerald-500 cursor-pointer"
            >
              <Plus className="h-4 w-4" /> Create Your First Pipeline
            </button>
          </div>
        )}

        {/* SHARED TRANSFERS VIEW */}
        {view === 'transfers' && (
          <div className="flex-1 overflow-y-auto p-6">
            <h1 className="text-lg font-semibold">Auditable Shared Transfers</h1>
            <p className="mt-1 text-xs text-zinc-400">
              Cross-pipeline Parquet/CSV data handoffs stored in <code className="text-zinc-300">Shared/Transfers/</code> with SHA-256 verification manifests.
            </p>
            <div className="mt-5 space-y-3">
              {transfers.length === 0 ? (
                <div className="rounded-xl border border-dashed border-zinc-800 p-8 text-center text-sm text-zinc-500">
                  No transfers published yet. Open any pipeline&apos;s <strong>DuckDB</strong> tab and click <strong>Publish Transfer</strong>.
                </div>
              ) : (
                transfers.map((t) => (
                  <div key={t.id} className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <ShieldCheck className={`h-4 w-4 ${t.verified ? 'text-emerald-400' : 'text-rose-400'}`} />
                        <span className="font-mono text-sm font-medium text-zinc-100">{t.filename}</span>
                      </div>
                      <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                        {t.verified ? 'SHA-256 Verified' : 'Checksum Mismatch'}
                      </span>
                    </div>
                    <div className="mt-2 grid grid-cols-2 gap-2 text-xs text-zinc-400 sm:grid-cols-4">
                      <div>Producer: <span className="font-mono text-zinc-200">{t.producer_pipeline}</span></div>
                      <div>Table: <span className="font-mono text-zinc-200">{t.table_name}</span></div>
                      <div>Rows: <span className="text-zinc-200">{t.row_count}</span></div>
                      <div>Size: <span className="text-zinc-200">{(t.size_bytes / 1024).toFixed(1)} KB</span></div>
                    </div>
                    <div className="mt-2 truncate font-mono text-[11px] text-zinc-500">sha256: {t.sha256}</div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* APPROVALS VIEW */}
        {view === 'approvals' && (
          <div className="flex-1 overflow-y-auto p-6">
            <h1 className="text-lg font-semibold">Governance Approvals</h1>
            <p className="mt-1 text-xs text-zinc-400">
              Review and approve AI-proposed self-healing patches when <code className="text-zinc-300">require_approval</code> policy is enabled.
            </p>
            <div className="mt-5 space-y-3">
              {approvals.length === 0 ? (
                <div className="rounded-xl border border-dashed border-zinc-800 p-8 text-center text-sm text-zinc-500">
                  No approval requests yet.
                </div>
              ) : (
                approvals.map((a) => (
                  <div key={a.id} className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <div>
                        <span className="font-mono text-xs text-emerald-300">{a.pipeline_id}</span>
                        <h3 className="text-sm font-medium text-zinc-100">{a.summary}</h3>
                      </div>
                      <span className="rounded bg-zinc-800 px-2 py-0.5 text-xs uppercase text-zinc-300">{a.status}</span>
                    </div>
                    {a.diff_preview && (
                      <pre className="mt-3 max-h-52 overflow-auto rounded-lg bg-zinc-950 p-3 text-[11px] text-emerald-300 border border-zinc-800">
                        {a.diff_preview}
                      </pre>
                    )}
                    {a.status === 'pending' && (
                      <div className="mt-3 flex gap-2">
                        <button
                          onClick={() => handleApprovalAction(a.id, true)}
                          className="flex items-center gap-1.5 rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 cursor-pointer"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" /> Approve & Apply
                        </button>
                        <button
                          onClick={() => handleApprovalAction(a.id, false)}
                          className="rounded-md bg-zinc-800 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-zinc-700 cursor-pointer"
                        >
                          Reject
                        </button>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* AUDIT LOG VIEW */}
        {view === 'audit' && (
          <div className="flex-1 overflow-y-auto p-6">
            <h1 className="text-lg font-semibold">Audit Trail</h1>
            <p className="mt-1 text-xs text-zinc-400">Append-only governance log stored in <code>audit.jsonl</code>.</p>
            <div className="mt-4 overflow-hidden rounded-xl border border-zinc-800">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-zinc-800 bg-zinc-900 text-zinc-400">
                  <tr>
                    <th className="px-3 py-2">Timestamp</th>
                    <th className="px-3 py-2">Actor</th>
                    <th className="px-3 py-2">Action</th>
                    <th className="px-3 py-2">Pipeline</th>
                    <th className="px-3 py-2">Outcome</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-800/70 font-mono">
                  {audit.map((ev, i) => (
                    <tr key={i} className="hover:bg-zinc-900/50">
                      <td className="px-3 py-2 text-zinc-500">{ev.timestamp.slice(0, 19).replace('T', ' ')}</td>
                      <td className="px-3 py-2 text-zinc-300">{ev.actor}</td>
                      <td className="px-3 py-2 text-emerald-300">{ev.action}</td>
                      <td className="px-3 py-2 text-zinc-400">{ev.pipeline_id || '—'}</td>
                      <td className="px-3 py-2 text-zinc-300">{ev.outcome}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* SETTINGS VIEW */}
        {view === 'settings' && (
          <div className="flex-1 overflow-y-auto p-6">
            <div className="mx-auto max-w-2xl">
              <h1 className="text-lg font-semibold">Models, CLI Adapters & Governance</h1>
              <p className="mt-1 text-xs text-zinc-400">
                Bring your own API keys, connect local Ollama, or use local Claude Code / Codex CLIs.
              </p>

              {/* Detected Providers */}
              <div className="mt-5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                {providers.map((p) => (
                  <div key={p.id} className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium">{p.label}</span>
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                          p.available ? 'bg-emerald-500/15 text-emerald-300' : 'bg-zinc-800 text-zinc-500'
                        }`}
                      >
                        {p.available ? 'Ready' : 'Not Configured'}
                      </span>
                    </div>
                    <div className="mt-1 text-[11px] text-zinc-400">{p.note}</div>
                  </div>
                ))}
              </div>

              <form onSubmit={handleSaveSettings} className="mt-6 space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
                <div>
                  <label className="block text-xs font-medium text-zinc-300">Anthropic API Key</label>
                  <input
                    type="password"
                    value={String(settings.anthropic_api_key || '')}
                    onChange={(e) => setSettings({ ...settings, anthropic_api_key: e.target.value })}
                    placeholder="sk-ant-..."
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-zinc-300">OpenAI API Key</label>
                  <input
                    type="password"
                    value={String(settings.openai_api_key || '')}
                    onChange={(e) => setSettings({ ...settings, openai_api_key: e.target.value })}
                    placeholder="sk-..."
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-zinc-300">Google Gemini API Key</label>
                  <input
                    type="password"
                    value={String(settings.gemini_api_key || '')}
                    onChange={(e) => setSettings({ ...settings, gemini_api_key: e.target.value })}
                    placeholder="AIza..."
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-zinc-300">Ollama Base URL</label>
                  <input
                    type="text"
                    value={String(settings.ollama_base_url || 'http://localhost:11434')}
                    onChange={(e) => setSettings({ ...settings, ollama_base_url: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100"
                  />
                </div>
                <label className="flex items-center gap-2.5 text-xs text-zinc-300">
                  <input
                    type="checkbox"
                    checked={Boolean(settings.auto_heal_requires_approval)}
                    onChange={(e) => setSettings({ ...settings, auto_heal_requires_approval: e.target.checked })}
                    className="rounded border-zinc-700 bg-zinc-950"
                  />
                  Require human approval before applying any AI self-healing code patch
                </label>
                <button
                  type="submit"
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 cursor-pointer"
                >
                  Save Settings
                </button>
              </form>
            </div>
          </div>
        )}
      </main>

      {/* CREATE PIPELINE MODAL */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg rounded-2xl border border-zinc-800 bg-zinc-900 p-6 shadow-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold">New AI-Maintained Pipeline</h2>
              <button onClick={() => setShowCreateModal(false)} className="text-zinc-500 hover:text-zinc-200 cursor-pointer">
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCreatePipeline} className="mt-4 space-y-4">
              <div>
                <label className="block text-xs font-medium text-zinc-300">Pipeline Name (optional)</label>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="e.g. Stripe Daily Revenue"
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300">What should this pipeline do?</label>
                <textarea
                  required
                  rows={3}
                  value={newPrompt}
                  onChange={(e) => setNewPrompt(e.target.value)}
                  placeholder="Ingest orders into DuckDB via dlt and compute daily revenue by region and channel summary..."
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-zinc-300">AI Provider / CLI</label>
                  <select
                    value={newProvider}
                    onChange={(e) => setNewProvider(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
                  >
                    {providers.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.label} {p.available ? '' : '(unconfigured)'}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-zinc-300">Self-Healing Policy</label>
                  <select
                    value={newAutoHeal}
                    onChange={(e) => setNewAutoHeal(e.target.value as AutoHealMode)}
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
                  >
                    <option value="auto">Auto-Heal & Verify</option>
                    <option value="require_approval">Require Human Approval</option>
                    <option value="disabled">Disabled</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-300">Schedule Interval (minutes, 0 = manual)</label>
                <input
                  type="number"
                  min={0}
                  value={newSchedule}
                  onChange={(e) => setNewSchedule(Number(e.target.value))}
                  className="mt-1 w-32 rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="rounded-lg border border-zinc-700 px-3.5 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800 cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!!busyAction}
                  className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50 cursor-pointer"
                >
                  Create Pipeline
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
