<!--
file       : PersistentArchive.vue
Author     : zhizi
Date       : 2026-11-18 16:57:44
LastEditors: zhizi
LastEditTime: 2026-11-25 16:01:12
Description: 持久归档创建、进度与安全控制界面

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
-->
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { controlBackup, fetchBackups, startBackup, exportSavedBackup, backupArtifactUrl, type AccountItem, type BackupJob } from '../api'

const props = defineProps<{ accounts: AccountItem[] }>()
const emit = defineEmits<{ 'login-required': [uin: string] }>()
const connected = computed(() => props.accounts.filter(account => account.session_ready))
const login = ref('')
const target = ref('')
const exportTarget = ref('')
const mode = ref<'full' | 'incremental'>('full')
const jobs = ref<BackupJob[]>([])
const busy = ref(false)
const error = ref('')
const message = ref('')
let disposed = false
let timer: ReturnType<typeof setTimeout> | undefined

watch(() => props.accounts, (accounts) => {
  /** 本地导出可选择未登录但已有档案的账号。 */
  if (!accounts.some(account => account.uin === exportTarget.value)) exportTarget.value = accounts[0]?.uin ?? ''
  if (!login.value) login.value = accounts.find(account => account.session_ready)?.uin ?? accounts[0]?.uin ?? ''
  if (!target.value) target.value = login.value
}, { immediate: true })

watch(connected, (accounts) => {
  /** 会话列表变化后选择有效身份，保留用户填写的授权目标。 */
  if (!props.accounts.some(account => account.uin === login.value)) login.value = accounts[0]?.uin ?? props.accounts[0]?.uin ?? ''
  if (!target.value) target.value = login.value
}, { immediate: true })

function statusLabel(status: string): string {
  /** 翻译用户能控制和理解的归档状态。 */
  return ({ pending: '等待后台处理', running: '正在归档', paused: '已暂停', waiting_login: '请重新登录后继续', partial: '归档仍有缺口，需查看摘要', failed: '归档失败，可重试', cancelled: '已取消', completed: '备份完成' } as Record<string, string>)[status] ?? status
}

function phaseLabel(phase: string): string {
  /** 将持久阶段翻译为具体工作。 */
  return ({ collecting: '保存说说与评论', media: '保存图片与视频', ready_for_export: '等待生成离线备份', exporting: '正在生成并校验离线备份', exported: '离线备份已生成' } as Record<string, string>)[phase] ?? phase
}

function errorLabel(job: BackupJob): string {
  /** 用固定错误码给出可操作提示，不回显内部路径或来源内容。 */
  const labels: Record<string, string> = {
    export_validation_failed: '本地数据或备份校验失败，请重新导出；如仍失败请检查归档日志。',
    export_storage_failed: '备份文件写入失败，请检查磁盘空间和数据目录权限后重试。',
    export_failed: '本地导出失败，请重试并检查归档日志。',
    archive_failed: '采集或媒体归档中断，请重试未完成项；已有本地数据会保留。',
  }
  return labels[job.error_code ?? ''] ?? ''
}

function mediaErrorLabels(job: BackupJob): string {
  /** 显示持久失败分类及数量，待重试也保留其原因，不暴露签名 URL。 */
  const labels: Record<string, string> = { media_source_unavailable: '来源中未找到对应媒体', media_network_failed: '下载网络失败', media_content_type_invalid: '来源未返回对应媒体类型', media_size_exceeded: '文件超过大小限制', media_length_invalid: '文件为空或截断', media_signature_invalid: '文件内容校验失败', media_download_failed: '下载失败' }
  return Object.entries(job.media_errors ?? {}).map(([code, count]) => `${labels[code] ?? (code.startsWith('media_http_') ? `媒体服务器 HTTP ${code.slice(11)}` : '媒体处理失败')} ${count} 项`).join('；')
}

function gapLabels(job: BackupJob): string {
  /** 仅显示已记录的缺口数量，未知完整性不能被隐藏。 */
  const labels: Record<string, string> = { comment_relationships_repaired: '历史评论关系异常，原关系已记入报告', posts_unverified: '内容完整性未验证', comments_unknown: '评论完整性未知', replies_unknown: '回复完整性未知', replies_incomplete: '回复存在缺失', images_incomplete: '图片数量不足', not_refreshed: '旧互动本次未刷新' }
  return Object.entries(job.report.gaps ?? {}).filter(([, count]) => count > 0).map(([key, count]) => `${labels[key] ?? key} ${count} 条`).join('；')
}

async function refresh(): Promise<void> {
  /** 顺序轮询持久进度，失败后继续刷新且不依赖页面始终打开。 */
  try {
    const result = await fetchBackups()
    if (!disposed) jobs.value = result.items
  } catch (cause) {
    if (!disposed) error.value = cause instanceof Error ? cause.message : '归档进度暂不可用'
  } finally {
    if (!disposed) timer = setTimeout(refresh, 2000)
  }
}

async function create(): Promise<void> {
  /** 主入口默认全量归档；缺少会话时保存任务并引导登录续传。 */
  if (busy.value) return
  busy.value = true
  error.value = message.value = ''
  try {
    const job = await startBackup({ target_uin: target.value.trim(), login_uin: login.value, mode: mode.value, page_size: 20 })
    if (!disposed) {
      jobs.value = [job, ...jobs.value.filter(item => item.id !== job.id)]
      message.value = job.status === 'waiting_login' ? '全量归档已保存，请登录后继续下载说说、评论与媒体。' : '归档已排队，将核对说说与评论、下载媒体，再生成 ZIP。中断或会话失效会保留进度。'
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '创建归档失败'
  } finally {
    busy.value = false
  }
}

async function exportLocal(): Promise<void> {
  /** 导出既有本地事实，服务端后台打包且无需重新登录。 */
  if (busy.value || !exportTarget.value) return
  busy.value = true
  error.value = message.value = ''
  try {
    const job = await exportSavedBackup(exportTarget.value)
    if (!disposed) {
      jobs.value = [job, ...jobs.value.filter(item => item.id !== job.id)]
      message.value = '本地导出已排队，完成后可下载 ZIP，解压后打开 index.html。'
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '本地导出失败'
  } finally {
    busy.value = false
  }
}

async function control(job: BackupJob, action: 'pause' | 'resume' | 'retry' | 'cancel' | 'export'): Promise<void> {
  /** 提交控制请求，界面保留最后已确认的持久进度。 */
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const updated = await controlBackup(job.id, action)
    if (!disposed) jobs.value = jobs.value.map(item => item.id === updated.id ? updated : item)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '归档控制失败'
  } finally {
    busy.value = false
  }
}

onMounted(refresh)
onUnmounted(() => {
  /** 页面卸载仅停止轮询，不取消后台归档。 */
  disposed = true
  clearTimeout(timer)
})
</script>

<template>
  <div class="persistent-archive">
    <p v-if="error" class="field-help" role="alert">{{ error }}</p>
    <p v-if="message" class="field-help" role="status">{{ message }}</p>
    <div class="management-grid">
      <form class="form-sheet" @submit.prevent="create">
        <div class="sheet-label">一键全量归档并导出</div>
        <p class="field-help">从 QQ 空间核对全部说说、评论与回复，下载图片、视频及评论媒体，逐项校验后生成可离线查看的 ZIP。</p>
        <label>登录 QQ 号<input v-model="login" list="archive-login-accounts" inputmode="numeric" pattern="[0-9]{1,32}" required /></label>
        <datalist id="archive-login-accounts"><option v-for="account in props.accounts" :key="account.uin" :value="account.uin">{{ account.nickname || account.uin }}</option></datalist>
        <p v-if="!connected.some(account => account.uin === login)" class="field-help">请先登录 QQ；也可以先保存归档任务，登录后会自动继续。<button type="button" class="text-button" @click="emit('login-required', login)">前往登录</button></p>
        <label>已获授权的目标 QQ 号<input v-model="target" inputmode="numeric" pattern="[0-9]{1,32}" required /></label>
        <details class="archive-advanced"><summary>高级选项：增量更新</summary><label>归档范围<select v-model="mode"><option value="full">全量：重新核对说说、评论并下载媒体</option><option value="incremental">增量：新说说与待下载媒体，不刷新旧互动</option></select></label></details>
        <p class="field-help">完成后自动生成离线备份包；缺失、权限限制和未知完整性会在结果中保留。请只归档本人或明确授权的内容。</p>
        <button class="primary-action" :disabled="busy || !login">{{ busy ? '提交中…' : mode === 'full' ? '一键全量归档并导出' : '开始增量归档' }}</button>
      </form>
      <div class="run-sheet">
        <div class="sheet-label">后台归档进度</div>
        <p v-if="!jobs.length" class="mini-empty">还没有后台归档任务。</p>
        <article v-for="job in jobs" :key="job.id" class="archive-job">
          <strong>{{ job.target_uin }} · {{ job.report.export_only ? '本地导出' : (job.mode === 'full' ? '全量归档' : '增量归档') }}</strong>
          <p role="status">{{ job.report.pipeline_incomplete && job.report.export_available ? '归档未完成，仅生成本地快照' : statusLabel(job.status) }} · {{ phaseLabel(job.phase) }}</p>
          <p v-if="errorLabel(job)" class="field-help" role="alert">{{ errorLabel(job) }}</p>
          <p>本次采集 {{ job.posts_saved }} 条 · {{ job.pages_completed }} 页<span v-if="job.report.export_available">；快照含本地说说 {{ job.report.posts_count }} 条</span></p>
          <p>媒体已校验 {{ job.report.export_available ? job.report.media_ready : job.media_ready }} / {{ job.report.export_available ? (job.report.media_ready ?? 0) + (job.report.media_missing ?? 0) : job.media_total }} · 待处理 {{ job.media_pending }} · {{ job.report.export_available ? `包内缺失 ${job.report.media_missing ?? 0}` : `失败 ${job.media_failed}` }}</p>
          <p v-if="mediaErrorLabels(job)" class="field-help" role="alert">{{ mediaErrorLabels(job) }}；未成功项将保留并可重试。</p>
          <div v-if="job.status === 'waiting_login'" class="archive-login-notice" role="alert">
            <p>QQ 会话缺失、已过期或被拒绝。请登录 QQ {{ job.login_uin }} 后继续；已保存的说说、评论和媒体不会丢失，当前尚未完成全量归档。</p>
            <button type="button" class="primary-action" @click="emit('login-required', job.login_uin)">前往登录并继续归档</button>
          </div>
          <p v-if="job.status === 'pending' && !job.worker_active" class="field-help">等待后台进程处理；请保持应用服务运行。</p>
          <p v-if="job.report.export_available && gapLabels(job)" class="field-help">{{ gapLabels(job) }}</p>
          <p v-if="job.report.export_available" class="field-help">包内文件校验通过；平台历史完整性仍有未确认项目。解压后打开 index.html，保留整个目录以读取媒体。缺失媒体 {{ job.report.media_missing ?? 0 }} 项。</p>
          <p v-if="job.report.export_available"><a :href="backupArtifactUrl(job.id)" download>下载离线备份 ZIP</a></p>
          <div class="archive-controls">
            <button v-if="['pending', 'running'].includes(job.status)" type="button" class="text-button" :disabled="busy" @click="control(job, 'pause')">暂停</button>
            <button v-if="job.status === 'paused'" type="button" class="text-button" :disabled="busy" @click="control(job, 'resume')">继续</button>
            <button v-if="['failed', 'partial'].includes(job.status)" type="button" class="text-button" :disabled="busy" @click="control(job, 'retry')">{{ job.report.export_only ? '重试本地打包' : '重试未完成项' }}</button>
            <button v-if="['pending', 'running', 'paused', 'waiting_login'].includes(job.status)" type="button" class="text-button" :disabled="busy" @click="control(job, 'cancel')">取消任务</button>
          </div>
          <details v-if="['failed', 'partial', 'cancelled'].includes(job.status)" class="archive-advanced"><summary>高级工具：只打包当前进度</summary><p class="field-help">此操作不会继续采集或下载媒体，成品可能缺失。</p><button type="button" class="text-button" :disabled="busy" @click="control(job, 'export')">仅生成当前本地快照</button></details>
        </article>
      </div>
    </div>
    <details class="archive-advanced local-package"><summary>高级工具：仅打包本地已有文件</summary>
      <form class="form-sheet local-export" @submit.prevent="exportLocal">
      <div class="sheet-label">仅打包本地已有文件 · 不补采集、不下载媒体</div>
      <label>本地账号<select v-model="exportTarget" required><option value="" disabled>还没有本地账号</option><option v-for="account in props.accounts" :key="account.uin" :value="account.uin">{{ account.nickname || account.uin }} · {{ account.uin }}</option></select></label>
      <p class="field-help">生成 ZIP，解压后打开 index.html 即可离线查看；包内包含说说、评论、可用媒体、缺失报告和文件摘要。这里只导出现有资产，不会连接腾讯。</p>
      <button type="submit" class="primary-action" :disabled="busy || !exportTarget">仅打包本地已有文件</button>
    </form>
    </details>
  </div>
</template>

<style scoped>
.archive-login-notice { margin: 1rem 0; padding: 1rem; background: var(--accent-soft); border-left: 2px solid var(--accent); }
.archive-advanced { margin: 1rem 0; }
.archive-advanced summary { color: var(--muted); cursor: pointer; font-size: .8rem; }
.archive-advanced label { display: grid; gap: .5rem; margin-top: 1rem; }
.local-package { margin-top: 1.5rem; }
.local-export { margin-bottom: 1.5rem; max-width: 42rem; }
.archive-job { padding: 1rem 0; border-bottom: 1px solid var(--line, #ddd5ca); }
.archive-job p { margin: .45rem 0; overflow-wrap: anywhere; }
.archive-job a { color: var(--accent); text-underline-offset: .2em; }
.archive-job a:hover { color: var(--ink); }
.archive-job a:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.archive-controls { display: flex; flex-wrap: wrap; gap: 1rem; margin-top: .7rem; }
.persistent-archive { margin-bottom: 2rem; }
</style>
