<template>
  <footer
    class="flex items-center justify-between gap-4 px-4 shrink-0"
    style="height: 32px; border-top: 1px solid var(--border); font-size: 12px; color: var(--text-dim)"
  >
    <span class="shrink-0">
      总速度：{{ store.speedText }}<span v-if="store.speedLimit > 0"> · 限速 {{ fmtSize(store.speedLimit * 1024) }}/s</span>
    </span>
    <span class="shrink-0">活动 {{ store.stats.active }} · 全部 {{ tasksStore.items.length }}</span>
    <span
      v-if="store.saveDir"
      class="min-w-0 truncate cursor-pointer hover:opacity-80"
      :title="store.saveDir"
      style="text-align: right"
      @click="openDir"
    >{{ store.saveDir }}</span>
    <span v-else class="shrink-0">未设置下载目录</span>
  </footer>
</template>

<script setup>
import { onMounted, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app'
import { useTasksStore } from '../stores/tasks'
import { call } from '../api/bridge'
import { fmtSize } from '../utils/format'

const store = useAppStore()
const tasksStore = useTasksStore()
let offStats = null
let offConfig = null

async function loadConfig() {
  const res = await call('config_get')
  if (res && res.ok) {
    store.saveDir = res.save_dir || ''
    store.speedLimit = Number(res.global_speed_limit) || 0
  }
}

async function openDir() {
  if (!store.saveDir) return
  const res = await call('open_path', store.saveDir)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '打开目录失败', message: (res && res.error) || 'open_path' })
  }
}

onMounted(() => {
  // 开发预览时先拉一次 mock 数据
  store.refreshStats()
  loadConfig()
  // Python 侧推送统计
  offStats = window.EDM.on('stats_updated', (payload) => {
    if (payload && typeof payload === 'object') {
      if ('total_speed' in payload) store.stats.total_speed = payload.total_speed || 0
      if ('active' in payload) store.stats.active = payload.active || 0
    }
  })
  // 配置变更后重新拉取（save_dir / 限速）
  offConfig = window.EDM.on('config_changed', loadConfig)
})

onUnmounted(() => {
  if (offStats) offStats()
  if (offConfig) offConfig()
})
</script>
