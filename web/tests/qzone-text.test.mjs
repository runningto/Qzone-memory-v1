// file       : qzone-text.test.mjs
// Author     : zhizi
// Date       : 2026-10-10 17:39:08
// LastEditors: zhizi
// LastEditTime: 2026-10-10 18:18:20
// Description: QQ 表情展示、文本缩进保留和 HTML 安全回归测试
// Copyright (c) 2026 by ZHIZI, All Rights Reserved.

import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { createServer } from 'vite'
import { createSSRApp, h } from 'vue'
import { renderToString } from '@vue/server-renderer'

let server
let text
let QzoneText

before(async () => {
  /** 加载与实际页面相同的 Vue 组件和文本模块，避免测试复制实现。 */
  server = await createServer({
    root: new URL('..', import.meta.url).pathname,
    server: { middlewareMode: true, hmr: false },
    appType: 'custom',
  })
  text = await server.ssrLoadModule('/src/qzone-text.ts')
  QzoneText = (await server.ssrLoadModule('/src/components/QzoneText.vue')).default
})

after(async () => {
  /** 释放测试用 Vite 服务及文件监听器。 */
  await server?.close()
})

test('统一换行并完整保留正文中的各种缩进', () => {
  assert.equal(
    text.normalizeQzoneText('第一段\r\n 第二段\r\n\r\n  两空格缩进\n\t制表缩进\n　全角缩进\n两个  中间空格'),
    '第一段\n 第二段\n\n  两空格缩进\n\t制表缩进\n　全角缩进\n两个  中间空格',
  )
})

test('连续的新旧表情编号都被识别，文字及换行不丢失', () => {
  assert.deepEqual(text.tokenizeQzoneText('甲[em]e401182[/em][em]e100[/em]\n  乙'), [
    { kind: 'text', value: '甲' },
    { kind: 'emoji', code: 'e401182' },
    { kind: 'emoji', code: 'e100' },
    { kind: 'text', value: '\n  乙' },
  ])
})

test('不完整或非数字表情标记保持原文，不生成任意资源 URL', () => {
  const input = '[em]https://example.test/x[/em] [em]e401182 [em]e12x[/em]'
  assert.deepEqual(text.tokenizeQzoneText(input), [{ kind: 'text', value: input }])
})

test('空正文与连续解析不残留上一次表情匹配状态', () => {
  assert.deepEqual(text.tokenizeQzoneText(''), [])
  for (let index = 0; index < 2; index++) {
    assert.deepEqual(text.tokenizeQzoneText('[em]e401182[/em]'), [{ kind: 'emoji', code: 'e401182' }])
  }
})

test('组件转义正文 HTML，仅生成固定腾讯地址的行内图片', async () => {
  const html = await renderToString(createSSRApp({
    render() {
      /** 使用恶意 HTML 字符串确认组件仍按文本展示。 */
      return h(QzoneText, { as: 'p', text: '<img src=x onerror=alert(1)>[em]e401182[/em]\n 第二行' })
    },
  }))
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/)
  assert.equal((html.match(/<img /g) ?? []).length, 1)
  assert.match(html, /src="https:\/\/qzonestyle.gtimg.cn\/qzone\/em\/e401182.gif"/)
  assert.match(html, /referrerpolicy="no-referrer"/)
  assert.match(html, /\n 第二行/)
})
