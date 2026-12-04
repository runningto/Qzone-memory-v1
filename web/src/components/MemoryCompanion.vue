<!--
file       : MemoryCompanion.vue
Author     : zhizi
Date       : 2026-11-13 17:00:00
LastEditors: zhizi
LastEditTime: 2026-11-13 17:16:26
Description: 全局拾落记忆伙伴、长期对话与用户线索管理

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
-->
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ArrowUp, Plus, X, History, Feather, Trash2, ArrowUpRight, ChevronDown } from '@lucide/vue'
import CompanionSeed from './CompanionSeed.vue'
import QzoneText from './QzoneText.vue'
import {
  fetchPublicSettings, fetchCompanionThreads, createCompanionThread, fetchCompanionThread,
  deleteCompanionThread, sendCompanionMessage, fetchCompanionNotes, saveCompanionNote, deleteCompanionNote,
  type PublicSettings, type CompanionThread, type CompanionMessage, type CompanionNote,
} from '../api'

const emit = defineEmits<{ openPost: [id: string] }>()
const opened = ref(false)
const section = ref<'chat' | 'history' | 'notes'>('chat')
const threads = ref<CompanionThread[]>([])
const moreThreads = ref(false)
const messages = ref<CompanionMessage[]>([])
const notes = ref<CompanionNote[]>([])
const current = ref<CompanionThread | null>(null)
const settings = ref<PublicSettings | null>(null)
const draft = ref('')
const noteDraft = ref('')
const busy = ref(false)
const loading = ref(false)
const noteBusy = ref(false)
const olderBusy = ref(false)
const hasMore = ref(false)
const pendingText = ref('')
const error = ref('')
const unread = ref(false)
const confirmingDelete = ref('')
const transcript = ref<HTMLElement | null>(null)
const input = ref<HTMLTextAreaElement | null>(null)
const launcher = ref<HTMLButtonElement | null>(null)
let initialized = false
let retry: { id: string; text: string; thread: string } | null = null
const seedState = computed(() => busy.value ? 'thinking' : unread.value || messages.value.length ? 'replying' : 'idle')
const suggestions = ['找找那些关于旅行的回忆', '那几年，我写下过怎样的自己？', '今天想慢慢聊一会儿']

function failure(cause: unknown): void {
  /** 统一呈现可重试错误，不清除输入或既有对话。 */
  error.value = cause instanceof Error ? cause.message : '暂时没能接上，请再试一次。'
}

async function bottom(): Promise<void> {
  /** 新消息呈现后滚到末尾，不影响用户主动翻阅旧页。 */
  await nextTick()
  transcript.value?.scrollTo({ top: transcript.value.scrollHeight, behavior: 'auto' })
}

async function toggle(): Promise<void> {
  /** 按需恢复本机对话，浮层关闭不会中断正在生成的回应。 */
  if (opened.value) { close(); return }
  opened.value = true
  unread.value = false
  if (!initialized) await initialize()
  await bottom()
  input.value?.focus()
}

function close(): void {
  /** 收起伙伴并把键盘焦点交还悬浮入口。 */
  opened.value = false
  launcher.value?.focus()
}

async function initialize(): Promise<void> {
  /** 加载模型状态、会话列表和个人线索，失败时允许重新连接。 */
  loading.value = true
  error.value = ''
  try {
    const [model, history, saved] = await Promise.all([fetchPublicSettings(), fetchCompanionThreads(), fetchCompanionNotes()])
    settings.value = model
    threads.value = history.items
    moreThreads.value = history.has_more
    notes.value = saved.items
    if (history.items[0]) await selectThread(history.items[0])
    initialized = true
  } catch (cause) { failure(cause) }
  finally { loading.value = false }
}

async function olderThreads(): Promise<void> {
  /** 使用复合游标继续翻阅旧会话，避免相同更新时间造成漏页。 */
  if (loading.value || !threads.value.length) return
  loading.value = true
  try {
    const result = await fetchCompanionThreads(threads.value[threads.value.length - 1].id)
    threads.value.push(...result.items)
    moreThreads.value = result.has_more
  } catch (cause) { failure(cause) }
  finally { loading.value = false }
}

async function selectThread(thread: CompanionThread): Promise<void> {
  /** 恢复所选会话，生成期间禁用切换以避免回应写入错误页面。 */
  if (busy.value) return
  loading.value = true
  error.value = ''
  try {
    const result = await fetchCompanionThread(thread.id)
    current.value = result.thread
    messages.value = result.messages
    hasMore.value = result.has_more
    section.value = 'chat'
    draft.value = ''
    retry = null
    await bottom()
  } catch (cause) { failure(cause) }
  finally { loading.value = false }
}

function newConversation(): void {
  /** 清空界面上下文，首条消息发送时再创建新线程。 */
  if (busy.value) return
  current.value = null
  messages.value = []
  hasMore.value = false
  section.value = 'chat'
  error.value = ''
  draft.value = ''
  retry = null
  nextTick(() => input.value?.focus())
}

async function older(): Promise<void> {
  /** 向前翻页并保持阅读位置，支持超过模型上下文窗口的长期对话。 */
  if (!current.value || !messages.value[0] || olderBusy.value) return
  olderBusy.value = true
  const height = transcript.value?.scrollHeight ?? 0
  try {
    const result = await fetchCompanionThread(current.value.id, messages.value[0].id)
    messages.value = [...result.messages, ...messages.value]
    hasMore.value = result.has_more
    await nextTick()
    if (transcript.value) transcript.value.scrollTop += transcript.value.scrollHeight - height
  } catch (cause) { failure(cause) }
  finally { olderBusy.value = false }
}

async function submit(): Promise<void> {
  /** 用稳定请求 ID 发送消息，已成功的轮次重试时复用结果。 */
  const text = draft.value.trim()
  if (!text || busy.value || loading.value || !settings.value?.chat_configured) return
  busy.value = true
  error.value = ''
  pendingText.value = text
  draft.value = ''
  await bottom()
  try {
    if (!current.value) current.value = await createCompanionThread()
    if (!retry || retry.text !== text || retry.thread !== current.value.id) {
      retry = { id: crypto.randomUUID(), text, thread: current.value.id }
    }
    const result = await sendCompanionMessage(current.value.id, text, retry.id)
    for (const message of [result.user, result.assistant]) {
      if (!messages.value.some((item) => item.id === message.id)) messages.value.push(message)
    }
    retry = null
    if (!opened.value) unread.value = true
    const refreshed = await Promise.allSettled([fetchCompanionThreads(), fetchCompanionNotes()])
    if (refreshed[0].status === 'fulfilled') { threads.value = refreshed[0].value.items; moreThreads.value = refreshed[0].value.has_more }
    if (refreshed[1].status === 'fulfilled') notes.value = refreshed[1].value.items
  } catch (cause) { draft.value = text; failure(cause) }
  finally { pendingText.value = ''; busy.value = false; await bottom(); if (opened.value) input.value?.focus() }
}

function keydown(event: KeyboardEvent): void {
  /** Enter 发送，Shift+Enter 换行，中文输入法选字期间不发送。 */
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); void submit() }
}

function suggest(text: string): void {
  /** 将探索方向放入输入框，由用户决定何时发送。 */
  draft.value = text
  input.value?.focus()
}

function openSource(id: string): void {
  /** 收起浮层再打开原文，保证小屏也能完整阅读引用。 */
  close()
  emit('openPost', id)
}

async function removeThread(thread: CompanionThread): Promise<void> {
  /** 用户二次点选后删除该会话，删除当前会话则回到空白状态。 */
  if (confirmingDelete.value !== thread.id) { confirmingDelete.value = thread.id; return }
  loading.value = true
  try {
    await deleteCompanionThread(thread.id)
    threads.value = threads.value.filter((item) => item.id !== thread.id)
    if (current.value?.id === thread.id) newConversation()
    confirmingDelete.value = ''
  } catch (cause) { failure(cause) }
  finally { loading.value = false }
}

async function addNote(): Promise<void> {
  /** 保存用户主动输入的跨会话偏好，不由模型推断个人信息。 */
  if (!noteDraft.value.trim() || noteBusy.value) return
  noteBusy.value = true
  error.value = ''
  try {
    await saveCompanionNote(noteDraft.value.trim())
    notes.value = (await fetchCompanionNotes()).items
    noteDraft.value = ''
  } catch (cause) { failure(cause) }
  finally { noteBusy.value = false }
}

async function forgetNote(id: string): Promise<void> {
  /** 仅移除长期线索，原会话可在对话列表独立删除。 */
  noteBusy.value = true
  try { await deleteCompanionNote(id); notes.value = notes.value.filter((note) => note.id !== id) }
  catch (cause) { failure(cause) }
  finally { noteBusy.value = false }
}

function date(timestamp: number | null): string {
  /** 以项目时区展示原始说说日期和会话时间。 */
  return timestamp ? new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: 'short', day: 'numeric' }).format(new Date(timestamp * 1000)) : '时间未记录'
}
</script>

<template>
  <Teleport to="body">
    <div class="companion-dock">
      <Transition name="companion-reveal">
        <section v-if="opened" id="shiluo-panel" class="companion-panel" role="dialog" aria-label="与拾落对话" @keydown.esc.stop="close">
          <header class="companion-header">
            <CompanionSeed :state="seedState" />
            <div class="companion-name"><h2>拾落<span>SHILUO</span></h2><p>{{ busy ? '在散落的片段里，寻找回声…' : '不停散落，不停拾获。' }}</p></div>
            <button class="companion-icon" aria-label="收起拾落" @click="close"><X :size="18" /></button>
          </header>
          <nav class="companion-toolbar" aria-label="拾落功能">
            <button :disabled="busy || loading" @click="newConversation"><Plus :size="14" />新对话</button>
            <button :class="{ selected: section === 'history' }" :disabled="busy || loading" @click="section = section === 'history' ? 'chat' : 'history'; confirmingDelete = ''"><History :size="14" />聊过的</button>
            <button :class="{ selected: section === 'notes' }" :disabled="busy || loading" @click="section = section === 'notes' ? 'chat' : 'notes'"><Feather :size="14" />关于你<span v-if="notes.length" class="notes-count">{{ notes.length }}</span></button>
          </nav>

          <div v-if="section === 'chat'" ref="transcript" class="companion-transcript" role="log" aria-label="对话记录" :aria-busy="busy || loading" aria-live="polite">
            <p v-if="loading" class="companion-muted">正在翻开聊过的记忆…</p>
            <div v-else-if="!messages.length && !busy" class="companion-welcome">
              <div class="welcome-seed"><CompanionSeed /><span>一片记忆，一次相逢</span></div>
              <h3>那些散落的，<br />我们一起拾回来。</h3>
              <p>我是拾落。旧日的一个地名、一个人，<br />或今天想说的话，都可以从这里开始。</p>
              <div class="companion-suggestions"><button v-for="suggestion in suggestions" :key="suggestion" @click="suggest(suggestion)">{{ suggestion }}<ArrowUpRight :size="13" /></button></div>
            </div>
            <button v-if="hasMore" class="load-earlier" :disabled="olderBusy" @click="older">{{ olderBusy ? '正在翻阅…' : '翻看更早的对话' }}</button>
            <article v-for="message in messages" :key="message.id" class="companion-message" :class="message.role">
              <span class="message-who">{{ message.role === 'user' ? '你' : '拾落' }}</span>
              <p class="message-copy">{{ message.content }}</p>
              <details v-if="message.tools.length" class="companion-trace"><summary>翻阅了 {{ message.tools.length }} 组线索<span v-if="message.degraded"> · 本次使用关键词补找</span><ChevronDown :size="12" /></summary><p v-for="(tool, i) in message.tools" :key="i">{{ tool.query }} · {{ tool.count }} 条线索<span v-if="tool.published_from || tool.published_to"> · {{ date(tool.published_from ?? null) }} — {{ date(tool.published_to ?? null) }}</span></p></details>
              <div v-if="message.citations.length" class="companion-sources"><button v-for="citation in message.citations" :key="citation.number" @click="openSource(citation.content_item_id)"><span class="source-date">[{{ citation.number }}] {{ date(citation.published_at) }}<ArrowUpRight :size="13" /></span><QzoneText :text="citation.snippet" /></button></div>
              <span v-if="message.remembered" class="remembered-label"><Feather :size="11" />这条线索已收进「关于你」</span>
            </article>
            <article v-if="pendingText" class="companion-message user"><span class="message-who">你</span><p class="message-copy">{{ pendingText }}</p></article>
            <div v-if="busy" class="companion-thinking" role="status"><CompanionSeed state="thinking" /><div><strong>拾落正在整理线索</strong><p>听懂你的话，再让记忆慢慢浮现。</p></div><span class="thinking-dots"><i></i><i></i><i></i></span></div>
          </div>

          <div v-else-if="section === 'history'" class="companion-secondary">
            <h3>聊过的，都在这里。</h3><p class="companion-muted">重新打开一段对话，接着上次的线索聊。</p>
            <p v-if="!threads.length" class="companion-empty">还没有对话。第一句话，就会成为开头。</p>
            <div v-for="thread in threads" :key="thread.id" class="companion-thread" :class="{ current: thread.id === current?.id }"><button class="thread-select" :disabled="loading" @click="selectThread(thread)"><span>{{ thread.title }}</span><small>{{ date(thread.updated_at) }}{{ thread.id === current?.id ? ' · 正在聊' : '' }}</small></button><button class="companion-icon" :aria-label="`删除对话：${thread.title}`" :disabled="loading" @click="removeThread(thread)"><Trash2 v-if="confirmingDelete !== thread.id" :size="15" /><span v-else class="delete-confirm">确定删除</span></button></div>
            <button v-if="moreThreads" class="load-earlier" :disabled="loading" @click="olderThreads">翻看更早的对话</button>
          </div>

          <div v-else class="companion-secondary">
            <h3>慢慢，更了解你。</h3><p class="companion-muted">你主动留下的偏好和线索，会陪你走进下一段对话。也可以在聊天里说「记住：…」。</p>
            <form class="companion-note-form" @submit.prevent="addNote"><label for="shiluo-note">想让拾落记住什么？</label><textarea id="shiluo-note" v-model="noteDraft" rows="3" maxlength="500" placeholder="比如：我喜欢从照片中的地点开始回忆。"></textarea><button class="note-save" :disabled="noteBusy || !noteDraft.trim()">留给拾落</button></form>
            <div v-for="note in notes" :key="note.id" class="companion-note"><Feather :size="14" /><p>{{ note.text }}</p><button class="companion-icon" :aria-label="`忘记线索：${note.text}`" :disabled="noteBusy" @click="forgetNote(note.id)"><X :size="14" /></button></div>
            <p v-if="!notes.length" class="companion-empty">先从一句你愿意分享的话开始。</p><p class="companion-footnote">移除线索后，后续对话不再使用它。原聊天记录仍可在「聊过的」中独立删除。</p>
          </div>

          <div v-if="error" class="companion-error" role="alert">{{ error }}<button v-if="!initialized" @click="initialize">重新连接</button></div>
          <form v-if="section === 'chat'" class="companion-composer" @submit.prevent="submit">
            <label class="sr-only" for="shiluo-input">对拾落说的话</label><textarea id="shiluo-input" ref="input" v-model="draft" :disabled="busy || loading" rows="2" maxlength="2000" :placeholder="settings && !settings.chat_configured ? '配置问答模型后，就能和拾落聊聊。' : '说说你想找回的，或此刻的心情…'" @keydown="keydown"></textarea>
            <div class="composer-bottom"><span>{{ busy ? '收起窗口也会继续整理' : 'Enter 发送 · Shift + Enter 换行' }}</span><button aria-label="发送给拾落" :disabled="busy || loading || !draft.trim() || !settings?.chat_configured"><ArrowUp :size="18" /></button></div>
          </form>
          <footer class="companion-privacy"><span class="privacy-dot"></span>{{ settings?.chat_remote || settings?.embedding_remote ? '对话保存在本机 · 问题、有限上下文与检索片段会发送至远程模型' : settings ? '对话保存在本机 · 当前使用本地模型' : '正在读取模型连接状态' }}</footer>
        </section>
      </Transition>
      <button ref="launcher" class="companion-launcher" :class="{ expanded: opened, 'has-unread': unread }" aria-controls="shiluo-panel" :aria-expanded="opened" :aria-label="opened ? '收起拾落' : '与拾落聊聊'" @click="toggle"><CompanionSeed :state="seedState" /><span><strong>拾落</strong><small>{{ unread ? '有一段回应，等你回来' : busy ? '正在整理记忆…' : '不停散落，不停拾获' }}</small></span><span v-if="unread" class="companion-unread"></span></button>
    </div>
  </Teleport>
</template>

<style src="./memory-companion.css"></style>
