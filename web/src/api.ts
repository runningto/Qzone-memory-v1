//
// file       : api.ts
// Author     : zhizi
// Date       : 2026-09-15 01:15:00
// LastEditors: zhizi
// LastEditTime: 2026-11-25 16:01:12
// Description: Qzone Memory 浏览与归档管理 API 客户端
//
// Copyright (c) 2026 by ZHIZI, All Rights Reserved.
//

export interface MediaItem {
  id: string
  media_type: string
  original_url: string
  download_status: string
  mime_type: string | null
  size_bytes: number | null
  sha256: string | null
  local_url: string | null
}

export interface CommentItem {
  id: string
  author_uin: string | null
  author_name: string | null
  body: string
  published_at: number | null
  media: MediaItem[]
  replies: CommentItem[]
}

export interface PostSummary {
  id: string
  remote_id: string
  author_uin: string | null
  author_name: string | null
  body: string
  published_at: number | null
  device_name: string | null
  location_name: string | null
  media: MediaItem[]
}

export interface PostDetail extends PostSummary {
  repost_remote_id: string | null
  longitude: number | null
  latitude: number | null
  comments: CommentItem[]
}

export interface PostPage {
  items: PostSummary[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export interface SearchHit {
  content_item_id: string
  entity_type: string
  entity_id: string
  snippet: string
  rank: number
}

export interface AccountItem {
  id: string
  uin: string
  nickname: string | null
  authorization_status: string
  session_ready: boolean
  remembered: boolean
  session_message: string
  post_count: number
  media_count: number
  source_count: number
  last_updated_at: number
}

export interface ImportRun {
  id: string
  target_uin: string
  source_format: string
  input_filename: string
  status: string
  total_count: number
  imported_count: number
  failed_count: number
  error_summary: string | null
  created_at: number
  finished_at: number | null
}

export interface CollectionRun {
  id: string
  target_uin: string
  mode: 'full' | 'incremental'
  status: string
  page_size: number
  total_count: number
  imported_count: number
  failed_count: number
  error_summary: string | null
  created_at: number
  finished_at: number | null
}

const apiBase = import.meta.env.VITE_API_BASE_URL ?? '/api/v1'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  /** 发送 JSON 请求并将服务端错误转换为用户可读异常。 */
  const response = await fetch(`${apiBase}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => ({})) as { detail?: unknown }
    throw new Error(typeof payload.detail === 'string' ? payload.detail : `请求参数无效或请求失败（${response.status}）`)
  }
  return response.json() as Promise<T>
}

export function fetchPosts(
  page: number,
  pageSize = 20,
  filters: { publishedFrom?: number; publishedTo?: number } = {},
): Promise<PostPage> {
  /** 获取指定时间线页面。 */
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) })
  if (filters.publishedFrom !== undefined) params.set('published_from', String(filters.publishedFrom))
  if (filters.publishedTo !== undefined) params.set('published_to', String(filters.publishedTo))
  return request<PostPage>(`/posts?${params.toString()}`)
}

export function fetchPost(id: string): Promise<PostDetail> {
  /** 获取一条说说详情。 */
  return request<PostDetail>(`/posts/${encodeURIComponent(id)}`)
}

export function searchPosts(query: string, limit = 30, mode: 'keyword' | 'semantic' | 'hybrid' = 'keyword', filters: { published_from?: number; published_to?: number } = {}): Promise<SearchResult> {
  /** 执行 SQLite 关键词搜索。 */
  return request<SearchResult>('/search', {
    method: 'POST',
    body: JSON.stringify({ query, limit, mode, ...filters }),
  })
}

export function downloadMedia(id: string): Promise<MediaItem> {
  /** 请求服务端显式下载媒体。 */
  return request<MediaItem>(`/media/${encodeURIComponent(id)}/download`, { method: 'POST' })
}

export function fetchAccounts(): Promise<{ items: AccountItem[] }> {
  /** 获取账号及本地事实概览。 */
  return request<{ items: AccountItem[] }>('/accounts')
}

export function establishAccountSession(payload: {
  uin: string
  nickname?: string
  cookie_header: string
  remember?: boolean
}): Promise<{ account: AccountItem; g_tk_ready: boolean; message: string }> {
  /** 建立仅保存在服务进程内的 QQ 空间 Cookie 会话。 */
  return request('/accounts/session', { method: 'POST', body: JSON.stringify(payload) })
}

export function fetchImportRuns(): Promise<{ items: ImportRun[] }> {
  /** 获取最近备份导入运行。 */
  return request<{ items: ImportRun[] }>('/imports')
}

export async function importBackup(
  file: File,
  targetUin: string,
  nickname?: string,
): Promise<{ run_id: string; status: string; total_count: number; imported_count: number; failed_count: number }> {
  /** 将用户显式选择的备份文件发送给导入 API。 */
  return request('/imports?'+new URLSearchParams({
    target_uin: targetUin,
    filename: file.name,
    ...(nickname ? { nickname } : {}),
  }).toString(), { method: 'POST', body: await file.arrayBuffer(), headers: { 'Content-Type': 'application/json' } })
}

export function fetchCollectionRuns(): Promise<{ items: CollectionRun[] }> {
  /** 获取最近在线采集运行。 */
  return request<{ items: CollectionRun[] }>('/collections')
}

export function collectPosts(payload: {
  target_uin: string
  nickname?: string
  login_uin: string
  mode: 'full' | 'incremental'
  page_size: number
  comment_page_size: number
  run_id?: string
}): Promise<{ run_id: string; status: string; pages_completed: number; imported_count: number; failed_count: number }> {
  /** 执行一次显式在线采集。 */
  return request('/collections', { method: 'POST', body: JSON.stringify(payload) })
}

export interface BrowserLoginRun {
  id: string
  status: 'opening' | 'waiting' | 'completed' | 'cancelled' | 'expired' | 'failed'
  uin: string | null
  message: string
}

export function startBrowserLogin(remember: boolean, nickname?: string): Promise<BrowserLoginRun> {
  /** 请求后端打开本机腾讯官方登录窗口，不发送密码。 */
  return request('/accounts/browser-login', { method: 'POST', body: JSON.stringify({ remember, nickname }) })
}

export function fetchBrowserLogin(id: string): Promise<BrowserLoginRun> {
  /** 读取不含凭据的登录状态。 */
  return request(`/accounts/browser-login/${encodeURIComponent(id)}`)
}

export function cancelBrowserLogin(id: string): Promise<BrowserLoginRun> {
  /** 显式取消登录窗口等待。 */
  return request(`/accounts/browser-login/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function logoutAccount(uin: string): Promise<{ message: string }> {
  /** 退出会话并删除已保存的钥匙串项，保留归档数据。 */
  return request(`/accounts/${encodeURIComponent(uin)}/session`, { method: 'DELETE' })
}

export interface SearchResult {
  query: string
  hits: SearchHit[]
  requested_mode: string
  actual_mode: string
  degraded_reason: string | null
}

export interface IndexStatus {
  documents: number
  indexed: number
  jobs: Record<string, number>
}

export function fetchIndexStatus(): Promise<IndexStatus> {
  /** 获取当前模型索引的持久进度。 */
  return request('/memory/status')
}

export function rebuildIndex(): Promise<{ job_id: string; status: string }> {
  /** 创建持久重建任务，由后台 worker 执行。 */
  return request('/memory/reindex', { method: 'POST' })
}

export interface PublicSettings {
  chat_model: string
  chat_configured: boolean
  chat_remote: boolean
  embedding_model: string
  embedding_remote: boolean
  privacy_notice: string
}

export interface MemoryAnswer {
  run_id: string
  answer: string
  uncertain: boolean
  model: string
  remote: boolean
  retrieval_mode: string
  degraded_reason: string | null
  citations: { number: number; content_item_id: string; published_at: number | null; snippet: string }[]
}

export function fetchPublicSettings(): Promise<PublicSettings> {
  /** 读取不包含任何密钥的模型能力说明。 */
  return request('/settings/public')
}

export function askMemory(payload: {
  question: string
  limit?: number
  account_id?: string
  published_from?: number
  published_to?: number
}): Promise<MemoryAnswer> {
  /** 对用户选择的归档范围提问并取得可核查引用。 */
  return request('/ai/ask', { method: 'POST', body: JSON.stringify(payload) })
}

export interface CompanionThread {
  id: string
  title: string
  created_at: number
  updated_at: number
}

export interface CompanionMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  created_at: number
  citations: MemoryAnswer['citations']
  tools: { query: string; count: number; mode: string; published_from?: number; published_to?: number }[]
  degraded: boolean
  remembered: boolean
}

export interface CompanionNote { id: string; text: string; created_at: number }
export interface CompanionDetail { thread: CompanionThread; messages: CompanionMessage[]; has_more: boolean }

export function fetchCompanionThreads(before?: string): Promise<{ items: CompanionThread[]; has_more: boolean }> {
  /** 获取可继续的本机对话。 */
  return request(`/ai/companion/threads${before ? `?before=${encodeURIComponent(before)}` : ''}`)
}

export function createCompanionThread(): Promise<CompanionThread> {
  /** 为第一轮消息创建独立会话上下文。 */
  return request('/ai/companion/threads', { method: 'POST' })
}

export function fetchCompanionThread(id: string, before?: number): Promise<CompanionDetail> {
  /** 读取近期对话或按消息游标向前翻页。 */
  return request(`/ai/companion/threads/${encodeURIComponent(id)}${before ? `?before=${before}` : ''}`)
}

export function deleteCompanionThread(id: string): Promise<{ deleted: boolean }> {
  /** 删除对话及其上下文，空间归档不受影响。 */
  return request(`/ai/companion/threads/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function sendCompanionMessage(id: string, text: string, requestId: string): Promise<{ user: CompanionMessage; assistant: CompanionMessage }> {
  /** 发送幂等对话轮次，失败可用同一请求 ID 重试。 */
  return request(`/ai/companion/threads/${encodeURIComponent(id)}/messages`, { method: 'POST', body: JSON.stringify({ text, request_id: requestId }) })
}

export function fetchCompanionNotes(): Promise<{ items: CompanionNote[] }> {
  /** 查看用户主动保存的跨会话线索。 */
  return request('/ai/companion/notes')
}

export function saveCompanionNote(text: string): Promise<CompanionNote> {
  /** 保存用户明确提交的个人线索。 */
  return request('/ai/companion/notes', { method: 'POST', body: JSON.stringify({ text }) })
}

export function deleteCompanionNote(id: string): Promise<{ deleted: boolean }> {
  /** 移除跨会话线索，聊天原文由会话入口独立管理。 */
  return request(`/ai/companion/notes/${encodeURIComponent(id)}`, { method: 'DELETE' })
}


export interface BackupJob {
  id: string
  target_uin: string
  login_uin: string
  mode: 'full' | 'incremental'
  status: string
  phase: string
  collection_run_id: string | null
  pages_completed: number
  posts_saved: number
  media_total: number
  media_ready: number
  media_failed: number
  media_pending: number
  media_errors?: Record<string, number>
  error_code: string | null
  retry_at: number
  worker_active: boolean
  report: { pipeline_incomplete?: boolean; collection_status?: string; export_available?: boolean; gaps?: Record<string, number>; export_only?: boolean; posts_count?: number; media_ready?: number; media_missing?: number; source_completeness?: string }
}

export function fetchBackups(): Promise<{ items: BackupJob[] }> {
  /** 获取持久归档与媒体进度。 */
  return request('/backups')
}

export function startBackup(payload: { target_uin: string; login_uin: string; mode: 'full' | 'incremental'; page_size: number }): Promise<BackupJob> {
  /** 创建后台归档任务，API 不等待采集完成。 */
  return request('/backups', { method: 'POST', body: JSON.stringify(payload) })
}

export function controlBackup(id: string, action: 'pause' | 'resume' | 'retry' | 'cancel' | 'export'): Promise<BackupJob> {
  /** 在安全检查点控制持久任务，已归档的资产始终保留。 */
  return request(`/backups/${encodeURIComponent(id)}/${action}`, { method: 'POST' })
}

export function exportSavedBackup(targetUin: string): Promise<BackupJob> {
  /** 为本地已有资产创建离线导出任务，不要求 QQ 会话。 */
  return request('/backups/export', { method: 'POST', body: JSON.stringify({ target_uin: targetUin }) })
}

export function backupArtifactUrl(identifier: string): string {
  /** 使用固定 API 路径下载已确认成品，不传递本机文件路径。 */
  return `${apiBase}/backups/${encodeURIComponent(identifier)}/artifact`
}
