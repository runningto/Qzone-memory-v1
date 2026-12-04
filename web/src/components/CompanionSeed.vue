<!--
file       : CompanionSeed.vue
Author     : zhizi
Date       : 2026-11-13 17:00:00
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: 拾落光种形象与呼吸、聚拢、舒展动画

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
-->
<script setup lang="ts">
withDefaults(defineProps<{ state?: 'idle' | 'thinking' | 'replying' }>(), { state: 'idle' })
</script>

<template>
  <span class="shiluo-seed" :class="state" aria-hidden="true">
    <span class="seed-aura"></span>
    <span class="seed-orbit"></span>
    <span class="seed-leaf leaf-one"></span><span class="seed-leaf leaf-two"></span>
    <span class="seed-leaf leaf-three"></span><span class="seed-leaf leaf-four"></span>
    <span class="seed-heart"></span><span class="seed-spark spark-one"></span><span class="seed-spark spark-two"></span>
  </span>
</template>

<style scoped>
.shiluo-seed { --seed-speed: 5s; position: relative; display: inline-block; width: 76px; height: 76px; isolation: isolate; flex: none; }
.seed-aura { position: absolute; inset: 9%; border-radius: 50%; background: radial-gradient(circle, #e6b57488, #e6b57400 72%); filter: blur(5px); animation: seed-breathe var(--seed-speed) ease-in-out infinite; }
.seed-orbit { position: absolute; inset: 5%; border: 1px solid #b58b4e38; border-radius: 48% 52% 55% 45%; transform: rotate(-26deg); }
.seed-leaf { position: absolute; left: 30%; top: 18%; width: 40%; height: 64%; border: 1px solid #c89e6855; border-radius: 80% 18% 75% 24%; background: linear-gradient(140deg, #fff6d3ce 4%, #dfaf729e 54%, #a96c492b); box-shadow: inset 2px 1px 7px #fff8dd8a; transform-origin: 50% 52%; mix-blend-mode: multiply; animation: seed-unfold var(--seed-speed) ease-in-out infinite; }
.leaf-one { --angle: -38deg; }.leaf-two { --angle: 40deg; animation-delay: -.7s; }.leaf-three { --angle: 122deg; animation-delay: -1.4s; opacity: .78; }.leaf-four { --angle: 215deg; animation-delay: -2.1s; opacity: .63; }
.seed-heart { position: absolute; inset: 40%; border-radius: 50%; background: #fff5d6; box-shadow: 0 0 9px 3px #efc885b0, inset 0 0 4px #fff; animation: seed-breathe var(--seed-speed) ease-in-out infinite; }
.seed-spark { position: absolute; width: 3px; height: 3px; border-radius: 50%; background: #b88b57; animation: seed-drift 5s ease-in-out infinite; }.spark-one { top: 12%; right: 20%; }.spark-two { bottom: 18%; left: 12%; animation-delay: -2s; width: 2px; height: 2px; }
.thinking { --seed-speed: 1.8s; }.thinking .seed-orbit { border-top-color: #a87842; animation: seed-orbit 3s linear infinite; }.thinking .seed-leaf { width: 32%; left: 34%; }
.replying .seed-aura { background: radial-gradient(circle, #dbb36f99, #e6b57400 72%); }.replying .seed-leaf { animation-duration: 3s; }
@keyframes seed-breathe { 0%,100% { transform: scale(.9); opacity: .65; } 50% { transform: scale(1.12); opacity: 1; } }
@keyframes seed-unfold { 0%,100% { transform: rotate(var(--angle)) scale(.9); } 50% { transform: rotate(calc(var(--angle) + 12deg)) scale(1.03); } }
@keyframes seed-orbit { to { transform: rotate(334deg); } }
@keyframes seed-drift { 0%,100% { transform: translateY(2px); opacity: .4; } 50% { transform: translateY(-5px); opacity: .9; } }
@media (prefers-reduced-motion: reduce) { .shiluo-seed *, .shiluo-seed *::before { animation: none !important; }.seed-leaf { transform: rotate(var(--angle)); } }
</style>
