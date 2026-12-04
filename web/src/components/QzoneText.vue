<!--
file       : QzoneText.vue
Author     : zhizi
Date       : 2026-10-10 17:39:08
LastEditors: zhizi
LastEditTime: 2026-10-10 18:31:12
Description: 说说、搜索与评论共用的安全文本和 QQ 表情展示组件

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
-->
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { tokenizeQzoneText } from '../qzone-text'

const props = withDefaults(defineProps<{ text: string; as?: 'span' | 'p' | 'div' }>(), { as: 'span' })
const segments = computed(() => tokenizeQzoneText(props.text))
const failedCodes = ref(new Set<string>())

function markFailed(code: string): void {
  /** 资源失败时保留带编号的可读文字，由 Vue 更新节点，不直接操作 DOM。 */
  failedCodes.value.add(code)
}

watch(() => props.text, () => {
  /** 换到另一条正文时允许重新请求图片，避免沿用之前的失败状态。 */
  failedCodes.value = new Set<string>()
})
</script>

<template>
  <component :is="as" class="rich-text"><template v-for="(segment, index) in segments" :key="index"><span v-if="segment.kind === 'text'">{{ segment.value }}</span><span v-else-if="failedCodes.has(segment.code)" class="qzone-emoji-fallback">〔QQ 表情 {{ segment.code }}〕</span><img v-else class="qzone-emoji" :src="`https://qzonestyle.gtimg.cn/qzone/em/${segment.code}.gif`" :alt="`QQ 表情 ${segment.code}`" :title="`QQ 表情 ${segment.code}`" referrerpolicy="no-referrer" decoding="async" @error="markFailed(segment.code)" /></template></component>
</template>
