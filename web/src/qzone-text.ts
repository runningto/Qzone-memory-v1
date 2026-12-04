// file       : qzone-text.ts
// Author     : zhizi
// Date       : 2026-10-10 17:39:08
// LastEditors: zhizi
// LastEditTime: 2026-10-10 18:18:20
// Description: QQ 空间正文展示空白规范化与安全表情标记分词
// Copyright (c) 2026 by ZHIZI, All Rights Reserved.

export type TextSegment = { kind: 'text'; value: string } | { kind: 'emoji'; code: string }

export function normalizeQzoneText(value: string): string {
  /** 只统一不同平台的换行符，完整保留归档正文中的空格、Tab 和缩进。 */
  return value.replace(/\r\n?/g, '\n')
}

export function tokenizeQzoneText(value: string): TextSegment[] {
  /** 严格识别数字表情编号；普通文字和非法标记保持文本，交由 Vue 转义。 */
  const text = normalizeQzoneText(value)
  const segments: TextSegment[] = []
  let cursor = 0
  for (const match of text.matchAll(/\[em\](e\d{1,10})\[\/em\]/g)) {
    const start = match.index ?? cursor
    if (start > cursor) segments.push({ kind: 'text', value: text.slice(cursor, start) })
    segments.push({ kind: 'emoji', code: match[1] })
    cursor = start + match[0].length
  }
  if (cursor < text.length) segments.push({ kind: 'text', value: text.slice(cursor) })
  return segments
}
