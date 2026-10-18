<template>
  <footer
    class="flex items-center justify-between px-4 shrink-0"
    style="height: 32px; border-top: 1px solid var(--border); font-size: 12px; color: var(--text-dim)"
  >
    <span>总速度：{{ store.speedText }}</span>
    <span>活动任务 {{ store.stats.active }}</span>
    <span>WebView2</span>
  </footer>
</template>

<script setup>
import { onMounted, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app'

const store = useAppStore()
let off = null

onMounted(() => {
  // 开发预览时先拉一次 mock 数据
  store.refreshStats()
  // Python 侧推送统计
  off = window.EDM.on('stats_updated', (payload) => {
    if (payload && typeof payload === 'object') {
      if ('total_speed' in payload) store.stats.total_speed = payload.total_speed || 0
      if ('active' in payload) store.stats.active = payload.active || 0
    }
  })
})

onUnmounted(() => {
  if (off) off()
})
</script>
