<!--
file       : App.vue
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-11-25 15:36:01
Description: Qzone Memory 归档工作台、采集流程和记忆时间线

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
-->
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ExternalLink, LogOut, X, Cookie, Globe } from '@lucide/vue'
import QzoneText from './components/QzoneText.vue'
import MemoryCompanion from './components/MemoryCompanion.vue'
import PersistentArchive from './components/PersistentArchive.vue'
import {
  collectPosts, downloadMedia, establishAccountSession, fetchAccounts, fetchCollectionRuns,
  fetchImportRuns, fetchPost, fetchPosts, importBackup, searchPosts, fetchIndexStatus, rebuildIndex,
  type IndexStatus,
  startBrowserLogin, fetchBrowserLogin, cancelBrowserLogin, logoutAccount,
  type BrowserLoginRun,
  type AccountItem, type CollectionRun, type ImportRun, type MediaItem, type PostDetail,
  type PostSummary, type SearchHit,
} from './api'

type View = 'timeline' | 'account' | 'import' | 'collect'
type MediaFilter = 'all' | 'with-media' | 'pending' | 'ready'

const view = ref<View>('timeline')
const archiveLoginUin = ref('')
const accounts = ref<AccountItem[]>([])
const imports = ref<ImportRun[]>([])
const collections = ref<CollectionRun[]>([])
const posts = ref<PostSummary[]>([])
const searchHits = ref<SearchHit[]>([])
const selectedPost = ref<PostDetail | null>(null)
const query = ref('')
const searchMode = ref(false)
const searchBusy = ref(false)
const retrievalMode = ref<'keyword' | 'semantic' | 'hybrid'>('keyword')
const indexStatus = ref<IndexStatus | null>(null)
const indexBusy = ref(false)
const loading = ref(false)
const detailLoading = ref(false)
const page = ref(1)
const total = ref(0)
const hasNext = ref(false)
const error = ref('')
const notice = ref('')
const dateFrom = ref('')
const dateTo = ref('')
const mediaFilter = ref<MediaFilter>('all')
const downloading = ref<string | null>(null)
const detailRequest = ref(0)

const sessionUin = ref('')
const sessionNickname = ref('')
const sessionCookie = ref('')
const sessionBusy = ref(false)
const loginMode = ref<'browser' | 'cookie'>('browser')
const rememberSession = ref(false)
const browserRun = ref<BrowserLoginRun | null>(null)
const browserBusy = ref(false)
const browserPending = computed(() => browserRun.value?.status === 'opening' || browserRun.value?.status === 'waiting')
const logoutBusy = ref<string | null>(null)
let loginPoll: ReturnType<typeof setTimeout> | undefined
let disposed = false
const importUin = ref('')
const importNickname = ref('')
const importFile = ref<File | null>(null)
const importBusy = ref(false)
const collectUin = ref('')
const collectNickname = ref('')
const collectLoginUin = ref('')
const collectMode = ref<'incremental' | 'full'>('incremental')
const collectPageSize = ref(20)
const collectBusy = ref(false)

const activeAccount = computed(() => accounts.value[0] ?? null)
const sessionAccounts = computed(() => accounts.value.filter((account) => account.session_ready))
const filteredPosts = computed(() => posts.value.filter((post) => {
  if (mediaFilter.value === 'with-media') return post.media.length > 0
  if (mediaFilter.value === 'pending') return post.media.some((item) => item.download_status !== 'ready')
  if (mediaFilter.value === 'ready') return post.media.length > 0 && post.media.every((item) => item.download_status === 'ready')
  return true
}))
const pendingMedia = computed(() => posts.value.reduce((count, post) => count + post.media.filter((item) => item.download_status !== 'ready').length, 0))
const pageLabel = computed(() => searchMode.value ? `返回 ${searchHits.value.length} 条结果（最多 30 条）` : `当前时间范围共 ${total.value} 条`)

function formatTime(timestamp: number | null, withTime = true): string {
  /** 将 Unix 秒以 Asia/Shanghai 时区格式化，避免浏览器时区造成日期漂移。 */
  if (!timestamp) return '时间未记录'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: 'long', day: 'numeric',
    ...(withTime ? { hour: '2-digit', minute: '2-digit' } : {}),
  }).format(new Date(timestamp * 1000))
}

function dateBoundary(value: string, end = false): number | undefined {
  /** 将日期控件转换为上海时区当天的起止秒数。 */
  if (!value) return undefined
  return Math.floor(new Date(`${value}T${end ? '23:59:59' : '00:00:00'}+08:00`).getTime() / 1000)
}

function mediaName(type: string): string {
  /** 将事实层媒体类型翻译成界面用语。 */
  return ({ image: '图片', video: '视频', audio: '音频', file: '文件' } as Record<string, string>)[type] ?? type
}

function statusName(status: string): string {
  /** 将后端运行状态翻译成可读状态。 */
  return ({ pending: '等待中', running: '进行中', completed: '已完成', failed: '失败', ready: '已保存', downloading: '保存中', skipped: '已跳过' } as Record<string, string>)[status] ?? status
}

function clearFeedback(): void {
  /** 开始新操作前清理上一条反馈，避免不同操作的结果混淆。 */
  error.value = ''
  notice.value = ''
}

async function loadWorkspace(): Promise<void> {
  /** 并行加载工作台概览、运行记录与首屏时间线。 */
  loading.value = true
  clearFeedback()
  try {
    const [accountResult, importResult, collectionResult] = await Promise.all([fetchAccounts(), fetchImportRuns(), fetchCollectionRuns()])
    accounts.value = accountResult.items
    if (!sessionAccounts.value.some((account) => account.uin === collectLoginUin.value)) {
      collectLoginUin.value = sessionAccounts.value[0]?.uin ?? ''
    }
    imports.value = importResult.items
    collections.value = collectionResult.items
    if (!importUin.value && activeAccount.value) importUin.value = activeAccount.value.uin
    if (!collectUin.value && activeAccount.value) collectUin.value = activeAccount.value.uin
    await loadPosts(1)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '工作台加载失败'
  } finally {
    loading.value = false
  }
}

async function loadPosts(nextPage = 1): Promise<void> {
  /** 按时间范围请求当前时间线页面。 */
  if (searchMode.value) return
  loading.value = true
  clearFeedback()
  if (dateFrom.value && dateTo.value && dateFrom.value > dateTo.value) {
    error.value = '起始日期不能晚于结束日期'
    loading.value = false
    return
  }
  try {
    const result = await fetchPosts(nextPage, 20, { publishedFrom: dateBoundary(dateFrom.value), publishedTo: dateBoundary(dateTo.value, true) })
    posts.value = result.items
    page.value = result.page
    total.value = result.total
    hasNext.value = result.has_next
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '时间线加载失败'
  } finally {
    loading.value = false
  }
}

async function refreshIndex(): Promise<void> {
  /** 刷新索引进度，错误显示为反馈。 */
  try { indexStatus.value = await fetchIndexStatus() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '读取索引失败' }
}

async function startRebuild(): Promise<void> {
  /** 显式创建持久重建任务并展示任务编号。 */
  indexBusy.value = true
  clearFeedback()
  try {
    const result = await rebuildIndex()
    notice.value = `重建任务已入队（${result.job_id}），后台索引服务将持续处理。`
    await refreshIndex()
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '创建重建任务失败' }
  finally { indexBusy.value = false }
}

async function runSearch(): Promise<void> {
  /** 执行全库说说与评论关键词搜索。 */
  if (!query.value.trim()) return
  searchBusy.value = true
  clearFeedback()
  try {
    const result = await searchPosts(query.value.trim(), 30, retrievalMode.value, {
      published_from: dateBoundary(dateFrom.value), published_to: dateBoundary(dateTo.value, true),
    })
    searchHits.value = result.hits
    if (result.degraded_reason) notice.value = '语义索引尚未就绪或服务暂不可用，本次已使用关键词搜索。'
    searchMode.value = true
    selectedPost.value = null
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '搜索失败'
  } finally {
    searchBusy.value = false
  }
}

function exitSearch(): void {
  /** 返回时间线并保留用户之前的筛选条件。 */
  searchMode.value = false
  searchHits.value = []
  loadPosts(1)
}

async function openPost(id: string): Promise<void> {
  /** 打开详情并用请求序号避免快速点击时旧响应覆盖新选择。 */
  const requestId = ++detailRequest.value
  detailLoading.value = true
  clearFeedback()
  try {
    const detail = await fetchPost(id)
    if (requestId === detailRequest.value) selectedPost.value = detail
  } catch (cause) {
    if (requestId === detailRequest.value) error.value = cause instanceof Error ? cause.message : '详情加载失败'
  } finally {
    if (requestId === detailRequest.value) detailLoading.value = false
  }
}

async function ensureMedia(media: MediaItem): Promise<void> {
  /** 显式保存单个媒体，并在详情中更新本地状态。 */
  downloading.value = media.id
  clearFeedback()
  try {
    const result = await downloadMedia(media.id)
    Object.assign(media, result)
    notice.value = `已保存${mediaName(media.media_type)}，可在详情中查看。`
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '媒体保存失败'
  } finally {
    downloading.value = null
  }
}

async function requestArchiveLogin(uin: string): Promise<void> {
  /** 保留所需身份并跳转登录，刷新被拒绝的会话状态，成功后返回进度。 */
  archiveLoginUin.value = uin
  sessionUin.value = uin
  loginMode.value = 'browser'
  view.value = 'account'
  clearFeedback()
  try {
    accounts.value = (await fetchAccounts()).items
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '账号状态刷新失败，请重新登录后继续。'
  }
  notice.value = uin ? `请登录 QQ ${uin}；登录成功后归档会从断点继续。` : '请登录 QQ 后开始全量归档。'
}

function returnToArchive(uin: string): void {
  /** 仅在登录了归档需要的账号后返回进度，不切换到其他身份。 */
  if (archiveLoginUin.value && archiveLoginUin.value === uin) {
    archiveLoginUin.value = ''
    view.value = 'collect'
    notice.value = '登录已完成，等待中的归档已自动继续；可在此查看说说、评论和媒体进度。'
  }
}

async function connectAccount(): Promise<void> {
  /** 建立内存 Cookie 会话并刷新账号概览。 */
  if (!sessionUin.value.trim() || !sessionCookie.value.trim()) return
  sessionBusy.value = true
  clearFeedback()
  try {
    const cookie = sessionCookie.value.trim()
    sessionCookie.value = ''
    const result = await establishAccountSession({ uin: sessionUin.value.trim(), nickname: sessionNickname.value.trim() || undefined, cookie_header: cookie, remember: rememberSession.value })
    const sessionMessage = `${result.message} 腾讯有效性将在采集时确认。`
    sessionCookie.value = ''
    await loadWorkspace()
    notice.value = sessionMessage
    returnToArchive(result.account.uin)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '账号连接失败'
  } finally {
    sessionBusy.value = false
  }
}

async function beginBrowserLogin(): Promise<void> {
  /** 启动官方登录窗口并串行轮询，禁止同时创建多个窗口。 */
  browserBusy.value = true
  clearFeedback()
  try {
    browserRun.value = await startBrowserLogin(rememberSession.value, sessionNickname.value.trim() || undefined)
    await pollBrowserLogin()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '无法打开登录窗口'
  } finally {
    browserBusy.value = false
  }
}

async function pollBrowserLogin(): Promise<void> {
  /** 等待完成、取消或超时；每次轮询结束后才安排下次请求。 */
  const id = browserRun.value?.id
  if (!id || disposed) return
  try {
    const result = await fetchBrowserLogin(id)
    if (disposed || browserRun.value?.id !== id) return
    browserRun.value = result
    if (result.status === 'opening' || result.status === 'waiting') {
      loginPoll = setTimeout(() => { void pollBrowserLogin() }, 1500)
    } else if (result.status === 'completed') {
      await loadWorkspace()
      notice.value = result.message
      if (result.uin) returnToArchive(result.uin)
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '登录状态读取失败'
  }
}

async function stopBrowserLogin(): Promise<void> {
  /** 取消服务器登录运行，并停止页面轮询。 */
  if (!browserRun.value) return
  clearTimeout(loginPoll)
  try {
    browserRun.value = await cancelBrowserLogin(browserRun.value.id)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '取消登录失败'
  }
}

async function disconnectAccount(uin: string): Promise<void> {
  /** 删除该账号保存的登录会话，并刷新采集账号选择。 */
  logoutBusy.value = uin
  clearFeedback()
  try {
    const result = await logoutAccount(uin)
    await loadWorkspace()
    notice.value = result.message
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '退出失败'
  } finally {
    logoutBusy.value = null
  }
}

function chooseImportFile(event: Event): void {
  /** 记录用户选中的本地备份文件，不读取其路径。 */
  importFile.value = (event.target as HTMLInputElement).files?.[0] ?? null
}

async function startImport(): Promise<void> {
  /** 上传并导入一个 QZoneExport Messages JSON 文件。 */
  if (!importFile.value || !importUin.value.trim()) return
  importBusy.value = true
  clearFeedback()
  try {
    const result = await importBackup(importFile.value, importUin.value.trim(), importNickname.value.trim() || undefined)
    importFile.value = null
    await loadWorkspace()
    notice.value = `导入完成：读取 ${result.total_count} 条，写入 ${result.imported_count} 条。`
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '备份导入失败'
  } finally {
    importBusy.value = false
  }
}

async function startCollection(run?: CollectionRun): Promise<void> {
  /** 发起采集或按原参数恢复失败运行，保留已完成页和增量水位。 */
  if (collectBusy.value) return
  const targetUin = run?.target_uin ?? collectUin.value.trim()
  if (!targetUin || !collectLoginUin.value) return
  collectBusy.value = true
  clearFeedback()
  try {
    const result = await collectPosts({ target_uin: targetUin, nickname: run ? undefined : collectNickname.value.trim() || undefined, login_uin: collectLoginUin.value, mode: run?.mode ?? collectMode.value, page_size: run?.page_size ?? collectPageSize.value, comment_page_size: 100, run_id: run?.id })
    await loadWorkspace()
    notice.value = `采集完成：${result.pages_completed} 页，写入 ${result.imported_count} 条说说。`
    view.value = 'timeline'
  } catch (cause) {
    const message = cause instanceof Error ? cause.message : '在线采集失败，运行记录已保留。'
    await loadWorkspace()
    error.value = message
  } finally {
    collectBusy.value = false
  }
}

onMounted(loadWorkspace)
onUnmounted(() => {
  /** 页面销毁时停止轮询，防止后台响应写入已卸载页面。 */
  disposed = true
  clearTimeout(loginPoll)
})
</script>

<template>
  <main class="app-frame">
    <aside class="archive-rail">
      <div class="brand-lockup"><span class="brand-index">QM / 01</span><h1>Qzone<br /><em>Memory</em></h1><p>个人空间记忆档案</p></div>
      <nav class="primary-nav" aria-label="主导航">
        <button :class="{ active: view === 'timeline' }" :aria-current="view === 'timeline' ? 'page' : undefined" @click="view = 'timeline'"><span>01</span><div>时间线<small>沿着时间，重逢往日</small></div></button>
        <button :class="{ active: view !== 'timeline' }" :aria-current="view !== 'timeline' ? 'page' : undefined" @click="view = 'account'"><span>02</span><div>归档室<small>让散落的记忆，有处可归</small></div></button>
      </nav>
      <div class="rail-motto"><span>GATHER THE SCATTERED</span><p>不停散落，<br />不停拾获。</p></div>
      <div class="rail-footer"><span class="status-dot" :class="{ live: sessionAccounts.length > 0 }"></span><span>{{ sessionAccounts.length ? '采集会话已就绪' : '等待账号会话' }}</span></div>
    </aside>

    <section class="workspace">
      <header class="workspace-header"><div><p class="kicker">PERSONAL ARCHIVE / {{ view === 'timeline' ? 'READ' : 'SETUP' }}</p><p class="header-note">本机归档 · 使用远程 AI 时会发送所选问题与证据</p></div><button class="refresh-button" title="刷新工作台" @click="loadWorkspace">↻ <span>刷新</span></button></header>
      <p v-if="error" class="flash error" role="alert">{{ error }}</p><p v-if="notice" class="flash success" role="status">{{ notice }}</p>

      <section v-if="view !== 'timeline'" class="archive-hub" aria-label="归档室">
        <div class="hub-heading"><div><p class="kicker">THE ARCHIVE ROOM</p><h2>给记忆，一个安放的地方。</h2><p>连接你的空间，将旧日备份与新的片段，一起收进来。</p></div><span class="hub-stamp">{{ accounts.length.toString().padStart(2, '0') }}<small>份空间档案</small></span></div>
        <nav class="archive-tabs" aria-label="归档室分栏">
          <button :class="{ selected: view === 'account' }" :aria-current="view === 'account' ? 'page' : undefined" @click="view = 'account'"><span class="tab-number">01</span><span><strong>账号连接</strong><small>打开记忆的门</small></span><span v-if="sessionAccounts.length" class="tab-ready"></span></button>
          <button :class="{ selected: view === 'import' }" :aria-current="view === 'import' ? 'page' : undefined" @click="view = 'import'"><span class="tab-number">02</span><span><strong>备份导入</strong><small>接住旧日的片段</small></span></button>
          <button :class="{ selected: view === 'collect' }" :aria-current="view === 'collect' ? 'page' : undefined" @click="view = 'collect'"><span class="tab-number">03</span><span><strong>在线采集</strong><small>让故事继续归来</small></span></button>
        </nav>
      </section>
      <section v-if="view === 'timeline'" class="timeline-view">
        <div class="intro-block"><p class="kicker">THE ARCHIVE, IN ORDER</p><h2>那些日子，仍有迹可循。</h2><p>浏览说说与评论，找回文字、地点和影像。</p></div>
        <form class="search-line" @submit.prevent="runSearch"><span class="search-mark">⌕</span><select v-model="retrievalMode" aria-label="搜索模式"><option value="keyword">关键词</option><option value="semantic">语义</option><option value="hybrid">混合</option></select><input v-model="query" type="search" placeholder="搜索一个词，找回一段记忆" aria-label="搜索说说和评论" /><button type="submit" :disabled="searchBusy">{{ searchBusy ? '检索中…' : '搜索归档' }}</button></form>
        <div class="memory-controls"><button class="text-button" @click="refreshIndex">查看索引进度</button><span v-if="indexStatus">已索引 {{ indexStatus.indexed }}/{{ indexStatus.documents }} 块 · 待处理 {{ indexStatus.jobs.pending }} · 失败 {{ indexStatus.jobs.failed }}</span><button class="text-button" :disabled="indexBusy" @click="startRebuild">{{ indexBusy ? '提交中…' : '重建语义索引' }}</button><small v-if="retrievalMode !== 'keyword'">语义检索会将搜索词发送至远程模型服务。</small></div>
        <div v-if="searchMode" class="search-banner"><div><span class="kicker">SEARCH / {{ query }}</span><strong>{{ pageLabel }}</strong><small>搜索覆盖归档说说与评论，并应用当前日期范围</small></div><button class="text-button" @click="exitSearch">返回时间线</button></div>
        <div v-else class="timeline-tools"><div class="date-fields"><label>从 <input v-model="dateFrom" type="date" @change="loadPosts(1)" /></label><span>—</span><label>到 <input v-model="dateTo" type="date" @change="loadPosts(1)" /></label><button v-if="dateFrom || dateTo" class="text-button" @click="dateFrom = ''; dateTo = ''; loadPosts(1)">清除日期</button></div><label class="media-select">当前页媒体 <select v-model="mediaFilter"><option value="all">全部</option><option value="with-media">有媒体</option><option value="pending">待保存</option><option value="ready">全部已保存</option></select></label></div>
        <div class="timeline-summary"><span>{{ searchMode ? `“${query}”的检索结果` : pageLabel }}</span><span v-if="!searchMode && pendingMedia">当前页有 {{ pendingMedia }} 个媒体待保存</span></div>
        <div v-if="loading" class="reading-state"><span class="loader"></span>正在读取归档…</div>
        <div v-else-if="searchMode" class="search-results"><button v-for="hit in searchHits" :key="`${hit.entity_type}-${hit.entity_id}`" class="search-result" @click="openPost(hit.content_item_id)"><span class="result-type">{{ hit.entity_type === 'comment' ? '评论' : '说说' }}</span><QzoneText :text="hit.snippet" /><small>打开所属说说 →</small></button><div v-if="!searchHits.length" class="empty-state"><strong>没有找到这段记忆。</strong><p>试试缩短关键词，或换成正文里出现过的词。</p><button class="text-button" @click="query = ''; exitSearch()">清空搜索</button></div></div>
        <div v-else class="timeline-list"><article v-for="post in filteredPosts" :key="post.id" class="timeline-entry" :class="{ selected: selectedPost?.id === post.id }" tabindex="0" @click="openPost(post.id)" @keydown.enter="openPost(post.id)"><div class="entry-date"><time>{{ formatTime(post.published_at, false) }}</time><span>{{ formatTime(post.published_at).split(' ')[3] || '' }}</span></div><div class="entry-marker"><span></span></div><div class="entry-body"><div class="entry-meta"><strong>{{ post.author_name || post.author_uin || '未知作者' }}</strong><span>{{ post.location_name || post.device_name || '说说' }}</span></div><QzoneText as="p" :text="post.body || '（无文字内容）'" /><div class="entry-footer"><span v-if="post.media.length" class="media-count">▧ {{ post.media.length }} 项媒体</span><span>查看详情 →</span></div></div></article><div v-if="!filteredPosts.length" class="empty-state"><strong>{{ posts.length ? '当前页没有匹配项。' : '记忆库还没有内容。' }}</strong><p>{{ posts.length ? '清除媒体筛选或翻到下一页。' : '先导入 QZoneExport 备份，或运行已配置的在线采集，再回来刷新。' }}</p><button v-if="posts.length" class="text-button" @click="mediaFilter = 'all'">清除媒体筛选</button><div v-else class="empty-actions"><button @click="view = 'import'">去导入备份</button><button @click="view = 'collect'">去配置采集</button></div></div></div>
        <nav v-if="!searchMode && (page > 1 || hasNext)" class="pager" aria-label="时间线分页"><button :disabled="page === 1 || loading" @click="loadPosts(page - 1)">← 上一页</button><span>第 {{ page }} 页</span><button :disabled="!hasNext || loading" @click="loadPosts(page + 1)">下一页 →</button></nav>
      </section>

      <section v-else-if="view === 'account'" class="management-view">
        <div class="page-heading"><p class="kicker">CONNECT / 01</p><h2>连接你的空间。</h2><p>在腾讯官方窗口登录，或导入已有 Cookie。项目不接收 QQ 密码。</p></div>
        <div class="management-grid">
          <div class="form-sheet">
            <div class="login-modes" role="group" aria-label="登录方式">
              <button :class="{ active: loginMode === 'browser' }" :aria-pressed="loginMode === 'browser'" @click="loginMode = 'browser'"><Globe :size="16" aria-hidden="true" />浏览器登录</button>
              <button :class="{ active: loginMode === 'cookie' }" :aria-pressed="loginMode === 'cookie'" @click="loginMode = 'cookie'"><Cookie :size="16" aria-hidden="true" />手动 Cookie</button>
            </div>
            <label>显示名称 <span class="optional">可选</span><input v-model="sessionNickname" placeholder="例如 我的空间" maxlength="255" /></label>
            <label class="remember-option"><input v-model="rememberSession" type="checkbox" :disabled="browserBusy || browserPending" />记住登录状态（macOS 钥匙串）</label>
            <template v-if="loginMode === 'browser'">
              <p class="field-help">登录会打开独立 Chrome 窗口，当前页面保持不变。请在腾讯窗口扫码或输入账号密码，并完成验证。</p>
              <button class="primary-action login-launch" :disabled="browserBusy || browserPending" @click="beginBrowserLogin"><ExternalLink :size="16" aria-hidden="true" />{{ browserBusy || browserRun?.status === 'opening' ? '打开中…' : '打开腾讯登录窗口' }}</button>
            </template>
            <form v-else class="cookie-form" @submit.prevent="connectAccount">
              <label>登录 QQ 号<input v-model="sessionUin" inputmode="numeric" placeholder="Cookie 所属账号" pattern="[0-9]{1,32}" required /></label>
              <label>Cookie 请求头<textarea v-model="sessionCookie" rows="5" placeholder="粘贴已登录浏览器的 Cookie 请求头" autocomplete="off" spellcheck="false" maxlength="16000" required></textarea></label>
              <p class="field-help">Cookie 必须包含 uin 与 p_skey/skey；不要填写密码。提交后输入内容会清空。</p>
              <button class="primary-action" :disabled="sessionBusy || browserBusy || browserPending">{{ sessionBusy ? '导入中…' : '导入登录会话' }}</button>
            </form>
            <div v-if="browserRun" class="login-progress" role="status">
              <strong>{{ browserRun.status === 'opening' ? '正在打开窗口' : browserRun.status === 'waiting' ? '等待腾讯登录' : browserRun.status === 'completed' ? '会话已导入' : browserRun.status === 'cancelled' ? '已取消' : browserRun.status === 'expired' ? '等待超时' : '登录未完成' }}</strong>
              <p>{{ browserRun.message }}</p>
              <button v-if="browserPending" class="text-button login-launch" @click="stopBrowserLogin"><X :size="16" aria-hidden="true" />取消登录</button>
            </div>
            <p class="field-help">未勾选时仅本次运行可用；记住后可跨重启恢复。腾讯会话过期仍需重新登录。</p>
          </div>
          <div class="info-sheet">
            <div class="sheet-label">登录账号</div>
            <div v-if="!accounts.length" class="mini-empty">还没有登记账号。<br />登录后可直接前往采集，无需再次粘贴 Cookie。</div>
            <section v-for="account in accounts" :key="account.id" class="session-account">
              <div class="account-card"><div class="account-symbol">{{ (account.nickname || account.uin).slice(0, 1) }}</div><div><strong>{{ account.nickname || '未命名账号' }}</strong><span>QQ {{ account.uin }}</span></div><b :class="{ online: account.session_ready }">{{ account.session_ready ? '已导入会话' : '未连接' }}</b></div>
              <p class="field-help">{{ account.session_message }}</p>
              <small>{{ account.remembered ? '已保存到钥匙串' : '未记住登录' }}</small>
              <div class="session-actions">
                <button v-if="account.session_ready" class="text-button" @click="collectLoginUin = account.uin; collectUin = account.uin; view = 'collect'">前往采集</button>
                <button class="text-button" :disabled="logoutBusy === account.uin" @click="sessionUin = account.uin; sessionNickname = account.nickname || ''; loginMode = 'browser'">重新登录</button>
                <button v-if="account.session_ready || account.remembered || account.session_message.includes('恢复')" class="text-button login-launch" :disabled="logoutBusy === account.uin" @click="disconnectAccount(account.uin)"><LogOut :size="16" aria-hidden="true" />{{ logoutBusy === account.uin ? '退出中…' : '退出并移除会话' }}</button>
              </div>
              <div class="fact-stats"><div><strong>{{ account.post_count }}</strong><span>条说说</span></div><div><strong>{{ account.media_count }}</strong><span>项媒体</span></div><div><strong>{{ account.source_count }}</strong><span>个来源</span></div></div>
            </section>
          </div>
        </div>
      </section>

      <section v-else-if="view === 'import'" class="management-view"><div class="page-heading"><p class="kicker">IMPORT / 02</p><h2>把旧日备份放回这里。</h2><p>选择 QZoneExport 的 `Messages/json/messages.json`，导入会自动脱敏、去重，并保留失败运行记录。</p></div><div class="management-grid"><form class="form-sheet" @submit.prevent="startImport"><div class="sheet-label">导入 QZoneExport</div><label>归属 QQ 号<input v-model="importUin" inputmode="numeric" placeholder="例如 10001" required /></label><label>显示名称 <span class="optional">可选</span><input v-model="importNickname" placeholder="用于识别这份归档" /></label><label class="file-picker">备份文件<input type="file" accept="application/json,.json" @change="chooseImportFile" required /><span>{{ importFile?.name || '选择 messages.json' }}</span></label><p class="field-help">文件只会发送到本机 API 进程的临时文件，导入完成后删除。</p><button class="primary-action" :disabled="importBusy || !importFile">{{ importBusy ? '导入中…' : '开始导入' }}</button></form><div class="run-sheet"><div class="sheet-label">最近导入</div><div v-if="imports.length" class="run-list"><div v-for="run in imports" :key="run.id" class="run-row"><div><strong>{{ run.input_filename }}</strong><span>{{ formatTime(run.created_at) }}</span></div><b :class="`state-${run.status}`">{{ statusName(run.status) }}</b><small>{{ run.imported_count }} / {{ run.total_count }} 条</small></div></div><div v-else class="mini-empty">还没有导入记录。选择左侧文件开始建立档案。</div></div></div></section>

      <section v-else-if="view === 'collect'" class="management-view"><div class="page-heading"><p class="kicker">COLLECT / 03</p><h2>让空间里的记忆，留在本机。</h2><p>一键全量归档说说、评论和媒体，完成后生成离线备份；需要重新登录时会明确提示。</p></div><PersistentArchive :accounts="accounts" @login-required="requestArchiveLogin" /><details><summary>早期采集入口与历史记录</summary><div class="management-grid"><form class="form-sheet" @submit.prevent="startCollection()"><div class="sheet-label">在线采集设置</div><label>登录账号<select v-model="collectLoginUin" required><option value="" disabled>选择已导入会话</option><option v-for="account in sessionAccounts" :key="account.id" :value="account.uin">{{ account.nickname || account.uin }} · {{ account.uin }}</option></select></label><p v-if="!sessionAccounts.length" class="field-help">尚无会话。<button type="button" class="text-button" @click="view = 'account'">前往登录</button></p><label>目标 QQ 号<input v-model="collectUin" inputmode="numeric" placeholder="例如 10001" required /></label><label>显示名称 <span class="optional">可选</span><input v-model="collectNickname" placeholder="用于识别这份归档" /></label><div class="form-row"><label>采集模式<select v-model="collectMode"><option value="incremental">增量：从上次进度继续</option><option value="full">完整：重新遍历全部页面</option></select></label><label>每页条数<input v-model.number="collectPageSize" type="number" min="1" max="100" /></label></div><p class="field-help">不要输入密码。QQ 接口不稳定时可以回到这里重新发起；之前已成功页面不会丢失。</p><button class="primary-action" :disabled="collectBusy || !collectLoginUin">{{ collectBusy ? '采集中…' : '开始在线采集' }}</button></form><div class="run-sheet"><div class="sheet-label">最近采集</div><div v-if="collections.length" class="run-list"><div v-for="run in collections" :key="run.id" class="run-row"><div><strong>{{ run.mode === 'full' ? '完整采集' : '增量采集' }} · {{ run.target_uin }}</strong><span>{{ formatTime(run.created_at) }}</span></div><b :class="`state-${run.status}`">{{ statusName(run.status) }}</b><small>{{ run.imported_count }} 条 · {{ run.failed_count ? `${run.failed_count} 页失败` : `${run.page_size} 条/页` }}</small><p v-if="run.error_summary" class="field-help">{{ run.error_summary }}</p><button v-if="run.status === 'failed'" class="text-button" :disabled="collectBusy || !collectLoginUin" @click="startCollection(run)">{{ collectBusy ? '采集中…' : '重试失败页' }}</button></div></div><div v-else class="mini-empty">还没有采集记录。连接账号后可以开始第一次同步。</div></div></div></details></section>

      <aside class="detail-drawer" :class="{ open: selectedPost || detailLoading }" aria-live="polite"><button class="drawer-close" title="关闭详情" @click="selectedPost = null">×</button><div v-if="detailLoading" class="reading-state"><span class="loader"></span>正在打开详情…</div><template v-else-if="selectedPost"><p class="kicker">DETAIL / {{ formatTime(selectedPost.published_at, false) }}</p><h3>{{ selectedPost.author_name || selectedPost.author_uin || '未知作者' }}</h3><p class="detail-date">{{ formatTime(selectedPost.published_at) }}<span v-if="selectedPost.location_name"> · {{ selectedPost.location_name }}</span></p><QzoneText as="div" class="detail-copy" :text="selectedPost.body || '（无文字内容）'" /><section v-if="selectedPost.media.length" class="detail-section"><div class="section-title"><strong>影像</strong><span>{{ selectedPost.media.length }} 项</span></div><div class="detail-media"><div v-for="media in selectedPost.media" :key="media.id" class="media-item"><img v-if="media.download_status === 'ready' && media.local_url && media.media_type === 'image'" :src="media.local_url" alt="说说图片" /><video v-else-if="media.download_status === 'ready' && media.local_url && media.media_type === 'video'" :src="media.local_url" controls /><audio v-else-if="media.download_status === 'ready' && media.local_url && media.media_type === 'audio'" :src="media.local_url" controls /><div v-else class="media-pending"><span>{{ mediaName(media.media_type) }}</span><small>{{ statusName(media.download_status) }}</small><button :disabled="downloading === media.id" @click="ensureMedia(media)">{{ downloading === media.id ? '保存中…' : `保存${mediaName(media.media_type)}到本地` }}</button></div></div></div></section><section class="detail-section comments"><div class="section-title"><strong>评论</strong><span>{{ selectedPost.comments.length }} 条</span></div><div v-if="selectedPost.comments.length" v-for="comment in selectedPost.comments" :key="comment.id" class="comment"><strong>{{ comment.author_name || comment.author_uin || '匿名' }}</strong><QzoneText :text="comment.body" /><small>{{ formatTime(comment.published_at) }}</small><div v-for="reply in comment.replies" :key="reply.id" class="reply"><strong>{{ reply.author_name || reply.author_uin || '匿名' }}</strong><QzoneText :text="reply.body" /></div></div><p v-else class="mini-empty">这条说说暂未记录评论。</p></section></template></aside>
    </section>
  </main>
  <MemoryCompanion @open-post="openPost" />
</template>
