<template>
  <div class="flex h-screen w-screen overflow-hidden">
    <!-- 左侧固定 220px 侧边栏 -->
    <aside class="glass flex flex-col shrink-0" style="width: 220px; border-right: 1px solid var(--border)">
      <!-- 顶部：应用名 -->
      <div class="flex items-center gap-2 px-4" style="height: 56px">
        <Zap :size="18" style="color: var(--primary)" />
        <span class="font-semibold" style="font-size: 14px">EasyDownloadManager</span>
      </div>

      <!-- 导航分组 -->
      <nav class="flex-1 overflow-y-auto px-2 py-2">
        <template v-for="group in groups" :key="group.label">
          <div class="px-2 pt-3 pb-1" style="font-size: 11px; color: var(--text-dim)">{{ group.label }}</div>
          <RouterLink
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="relative flex items-center gap-2 rounded-md px-3 py-2 mb-0.5 transition-colors"
            style="color: var(--text)"
            :style="isActive(item.path) ? 'background: var(--card); color: var(--primary)' : ''"
          >
            <!-- 当前项 primary 左竖条 -->
            <span
              v-if="isActive(item.path)"
              class="absolute left-0 rounded"
              style="width: 3px; height: 18px; background: var(--primary)"
            ></span>
            <component :is="item.icon" :size="16" />
            <span>{{ item.label }}</span>
          </RouterLink>
        </template>
      </nav>

      <!-- 底部：主题切换 -->
      <div class="px-3 py-3" style="border-top: 1px solid var(--border)">
        <button
          class="flex items-center gap-2 rounded-md px-3 py-2 w-full transition-colors"
          style="background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          title="切换主题（light → dark → system）"
          @click="store.cycleTheme()"
        >
          <component :is="themeIcon" :size="16" />
          <span style="font-size: 12px">{{ themeLabel }}</span>
        </button>
      </div>
    </aside>

    <!-- 右侧内容区 -->
    <main class="flex-1 flex flex-col overflow-hidden" style="padding: 16px">
      <div class="card flex-1 overflow-hidden flex flex-col" style="border-radius: 12px">
        <div class="flex-1 overflow-y-auto">
          <RouterView v-slot="{ Component }">
            <Transition name="page-fade" mode="out-in">
              <component :is="Component" />
            </Transition>
          </RouterView>
        </div>
        <!-- 状态栏 -->
        <StatusBar />
      </div>
    </main>

    <!-- 全局通知 -->
    <Toasts />
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { Zap, Download, CheckCircle2, Trash2, Radar, Lock, Workflow, Settings, Sun, Moon, MonitorCog } from 'lucide-vue-next'
import StatusBar from './components/StatusBar.vue'
import Toasts from './components/Toasts.vue'
import { useAppStore } from './stores/app'
import { useTasksStore } from './stores/tasks'

const route = useRoute()
const store = useAppStore()
const tasksStore = useTasksStore()
let offTaskAdded = null
let offTaskUpdated = null
let offTaskRemoved = null
let refreshTimer = null

const groups = [
  {
    label: '下载',
    items: [
      { path: '/downloading', label: '下载中', icon: Download },
      { path: '/completed', label: '已完成', icon: CheckCircle2 },
      { path: '/recycle', label: '回收站', icon: Trash2 }
    ]
  },
  {
    label: '资源',
    items: [
      { path: '/sniffer', label: '资源嗅探', icon: Radar },
      { path: '/vault', label: '加密空间', icon: Lock }
    ]
  },
  {
    label: '系统',
    items: [
      { path: '/chains', label: '动作链', icon: Workflow },
      { path: '/settings', label: '设置', icon: Settings }
    ]
  }
]

const isActive = (path) => route.path === path

const themeIcon = computed(() => {
  if (store.theme === 'dark') return Moon
  if (store.theme === 'system') return MonitorCog
  return Sun
})
const themeLabel = computed(() => ({ light: '浅色', dark: '深色', system: '跟随系统' }[store.theme]))

onMounted(() => {
  store.initTheme()
  // 任务事件订阅：单条局部更新
  offTaskAdded = window.EDM.on('task_added', (p) => tasksStore.applyUpdate(p && p.id))
  offTaskUpdated = window.EDM.on('task_updated', (p) => tasksStore.applyUpdate(p && p.id))
  offTaskRemoved = window.EDM.on('task_removed', (p) => tasksStore.removeLocal(p && p.id))
  // 3s 兜底刷新（页面可见时）
  refreshTimer = setInterval(() => {
    if (document.visibilityState === 'visible') tasksStore.refresh()
  }, 3000)
})

onUnmounted(() => {
  if (offTaskAdded) offTaskAdded()
  if (offTaskUpdated) offTaskUpdated()
  if (offTaskRemoved) offTaskRemoved()
  if (refreshTimer) clearInterval(refreshTimer)
})
</script>
