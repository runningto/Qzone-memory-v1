/*
file       : backupViewer.test.mjs
Author     : zhizi
Date       : 2026-11-18 18:06:52
LastEditors: zhizi
LastEditTime: 2026-11-18 18:06:52
Description: 离线查看器脚本的搜索分页、文本安全及本地资源行为测试

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
*/
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

class Element {
  /** 最小 DOM 测试替身，仅提供模板实际使用的节点及事件契约。 */
  constructor(tag) {
    this.tag = tag
    this.childNodes = []
    this.style = {}
    this.events = {}
    this.textContent = ''
    this.value = ''
  }
  /** 保存子节点，供行为断言遍历。 */
  append(...children) { this.childNodes.push(...children) }
  /** 模拟重新绘制时替换节点。 */
  replaceChildren(...children) { this.childNodes = children }
  /** 保存事件处理器，不模拟浏览器网络与布局。 */
  addEventListener(name, handler) { this.events[name] = handler }
}

function nodes(root) {
  /** 深度遍历测试节点，检查实际渲染输出。 */
  return [root, ...root.childNodes.flatMap(nodes)]
}

function render() {
  /** 在无网络能力的 JS 环境运行实际模板脚本，合成 51 条说说。 */
  const template = readFileSync(new URL('../../packages/adapters/backups/viewer.html', import.meta.url), 'utf8')
  const elements = Object.fromEntries(['posts', 'search', 'count', 'report', 'clear'].map(id => [id, new Element('div')]))
  const data = {
    posts: Array.from({ length: 51 }, (_, i) => ({ public_id: `p${i}`, body: i ? `说说 ${i}` : '</script><script>bad()</script>', author_name: '合成作者', published_at: 1700000000 })),
    comments: [{ public_id: 'c1', content_item_id: 'p0', parent_comment_id: null, body: '专属评论', author_name: '评论甲' }, { public_id: 'c2', content_item_id: 'p0', parent_comment_id: 'c1', body: '子回复', author_name: '回复乙' }],
    media: [{ content_item_id: 'p0', comment_id: null, status: 'ready', file: 'media/local.png', media_type: 'image' }, { content_item_id: 'p0', comment_id: 'c2', status: 'unavailable' }],
    report: { posts_count: 51, comments_count: 2, media_ready: 1, media_missing: 1, gaps: {} },
  }
  const script = template.match(/<script>([\s\S]*?)<\/script>/)[1].replace('__BACKUP_DATA__', JSON.stringify(data))
  vm.runInNewContext(script, { document: { getElementById: id => elements[id], createElement: tag => new Element(tag) } })
  return elements
}

test('离线页限制单页条数，前后翻页保持一致', () => {
  const e = render()
  assert.equal(nodes(e.posts).filter(n => n.tag === 'article').length, 50)
  e.posts.childNodes.at(-1).childNodes[1].events.click()
  assert.equal(nodes(e.posts).filter(n => n.tag === 'article').length, 1)
  assert.match(e.count.textContent, /第 2 \/ 2 页/)
  e.posts.childNodes.at(-1).childNodes[0].events.click()
  assert.equal(nodes(e.posts).filter(n => n.tag === 'article').length, 50)
})

test('评论搜索、清除、回复及本地媒体通过实际脚本渲染', () => {
  const e = render()
  e.search.value = '专属评论'
  e.search.events.input()
  assert.equal(nodes(e.posts).filter(n => n.tag === 'article').length, 1)
  const rendered = nodes(e.posts)
  assert(rendered.some(n => n.textContent === '子回复'))
  assert(rendered.some(n => n.textContent === '</script><script>bad()</script>'))
  assert.equal(rendered.find(n => n.tag === 'img').src, 'media/local.png')
  assert(rendered.some(n => n.textContent === '媒体未归档，详见缺失报告'))
  e.search.value = '不存在'
  e.search.events.input()
  assert(nodes(e.posts).some(n => n.textContent === '没有匹配的本地记录。'))
  e.clear.events.click()
  assert.equal(nodes(e.posts).filter(n => n.tag === 'article').length, 50)
})
