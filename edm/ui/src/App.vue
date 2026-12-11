<template>
  <div class="flex h-screen w-screen overflow-hidden">
    <!-- 左侧侧边栏：宽度由折叠态决定 -->
    <aside
      class="glass flex flex-col shrink-0"
      :style="{ width: store.sidebarCollapsed ? '72px' : '220px', transition: 'width .18s ease', borderRight: '1px solid var(--border)' }"
    >
      <!-- 顶部：应用名（折叠态只显示图标）；Logo 连点唤出隐私空间入口 -->
      <div
        class="flex items-center px-4"
        :class="store.sidebarCollapsed ? 'justify-center' : 'gap-2'"
        style="height: 56px; cursor: default"
        title=""
        @click="onLogoClick"
      >
        <Zap :size="18" style="color: var(--primary)" />
        <span v-if="!store.sidebarCollapsed" class="font-semibold" style="font-size: 14px">EasyDownloadManager</span>
      </div>

      <!-- 导航分组 -->
      <nav class="flex-1 overflow-y-auto px-2 py-2">
        <template v-for="group in groups" :key="group.label">
          <!-- 折叠态：分组标题换成一条分隔线 -->
          <hr v-if="store.sidebarCollapsed" style="border-color: var(--border); margin: 8px 6px" />
          <div v-else class="px-2 pt-3 pb-1" style="font-size: 11px; color: var(--text-dim)">{{ group.label }}</div>
          <RouterLink
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="relative flex items-center rounded-md px-3 py-2 mb-0.5 transition-colors"
            :class="store.sidebarCollapsed ? 'justify-center' : 'gap-2'"
            style="color: var(--text)"
            :style="isActive(item.path) ? 'background: var(--card); color: var(--primary)' : ''"
            :title="item.label"
          >
            <!-- 当前项 primary 左竖条 -->
            <span
              v-if="isActive(item.path)"
              class="absolute left-0 rounded"
              style="width: 3px; height: 18px; background: var(--primary)"
            ></span>
            <component :is="item.icon" :size="16" />
            <span v-if="!store.sidebarCollapsed">{{ item.label }}</span>
          </RouterLink>
        </template>
      </nav>

      <!-- 底部：主题切换 + 侧边栏折叠 -->
      <div class="px-3 py-3 flex flex-col gap-2" :class="store.sidebarCollapsed ? 'items-center' : ''" style="border-top: 1px solid var(--border)">
        <button
          class="flex items-center gap-2 rounded-md px-3 py-2 transition-colors"
          :class="store.sidebarCollapsed ? 'justify-center w-full' : 'w-full'"
          style="background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          title="切换主题（light → dark → system）"
          @click="store.cycleTheme()"
        >
          <component :is="themeIcon" :size="16" />
          <span v-if="!store.sidebarCollapsed" style="font-size: 12px">{{ themeLabel }}</span>
        </button>
        <button
          class="flex items-center justify-center rounded-md px-3 py-2 w-full transition-colors"
          style="background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          :title="store.sidebarCollapsed ? '展开侧边栏' : '折叠侧边栏'"
          @click="store.toggleSidebar()"
        >
          <PanelLeftClose v-if="!store.sidebarCollapsed" :size="16" />
          <PanelLeftOpen v-else :size="16" />
        </button>
      </div>
    </aside>

    <!-- 右侧内容区：不套卡片、不加 padding -->
    <main class="flex-1 flex flex-col min-w-0 overflow-hidden">
      <div class="content-scroll flex-1 overflow-y-auto min-h-0">
        <RouterView v-slot="{ Component }">
          <Transition name="page-fade" mode="out-in">
            <component :is="Component" />
          </Transition>
        </RouterView>
      </div>
      <!-- 状态栏 -->
      <StatusBar />
    </main>

    <!-- 全局通知 -->
    <BrowserCaptureDialog v-if="captureFallback" />
    <TaskContextMenu />
    <Toasts />

    <!-- 拖拽遮罩（仅拖拽期间显示，不拦截点击） -->
    <div
      v-if="dragOver"
      class="fixed inset-0 flex items-center justify-center"
      style="background: rgba(0, 0, 0, .35); z-index: 100; pointer-events: none"
    >
      <div
        class="flex flex-col items-center gap-3"
        style="border: 2px dashed var(--primary); border-radius: 16px; padding: 48px 72px; background: var(--card); color: var(--text)"
      >
        <Download :size="40" style="color: var(--primary)" />
        <div style="font-size: 15px; font-weight: 500">松开以添加下载任务</div>
        <div style="font-size: 12px; color: var(--text-dim)">支持链接 / .torrent / .edmtask / .edmchain</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { Zap, Download, CheckCircle2, Trash2, Radar, Lock, Workflow, Settings, Puzzle, Sun, Moon, MonitorCog, PanelLeftClose, PanelLeftOpen, Smartphone } from 'lucide-vue-next'
import { call } from './api/bridge'
import StatusBar from './components/StatusBar.vue'
import Toasts from './components/Toasts.vue'
import BrowserCaptureDialog from './components/BrowserCaptureDialog.vue'
import TaskContextMenu from './components/TaskContextMenu.vue'
import { useAppStore } from './stores/app'
import { useTasksStore } from './stores/tasks'
import { buildStartNotification } from './utils/downloadFeedback'

const route = useRoute()
const store = useAppStore()
const tasksStore = useTasksStore()
let offTaskAdded = null
let offTaskUpdated = null
let offTaskRemoved = null
let offBrowserCapture = null
let offBrowserCleared = null
let offDownloadStarted = null
let refreshTimer = null

// ---- 窗口级拖拽 ----
const dragOver = ref(false)
const captureFallback = ref(false)

function isLink(s) {
  const t = (s || '').trim()
  if (!t || t.length >= 2000 || /\r|\n/.test(t)) return false
  return t.startsWith('magnet:') || /^https?:\/\//.test(t)
}

function readFileB64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result || ''))
    r.onerror = () => reject(new Error('读取文件失败'))
    r.readAsDataURL(file)
  })
}

async function handleDroppedFile(file) {
  const low = (file.name || '').toLowerCase()
  try {
    const b64 = await readFileB64(file)
    if (low.endsWith('.torrent')) {
      const res = await call('add_torrent_file', file.name, b64)
      if (res && res.ok) {
        window.EDM.emit('notification', { title: '已添加任务', message: res.name || file.name })
        tasksStore.refresh()
      } else {
        window.EDM.emit('notification', { title: '添加失败', message: (res && res.error) || file.name })
      }
    } else if (low.endsWith('.edmtask') || low.endsWith('.edmchain')) {
      const res = await call('import_dropped_task', file.name, b64)
      if (res && res.ok) {
        window.EDM.emit('notification', { title: '已添加任务', message: res.name || file.name })
        tasksStore.refresh()
      } else {
        window.EDM.emit('notification', { title: '导入失败', message: (res && res.error) || file.name })
      }
    }
  } catch (e) {
    window.EDM.emit('notification', { title: '导入失败', message: String(e && e.message || e) })
  }
}

function onDragOver(e) {
  e.preventDefault()
  dragOver.value = true
}
function onDragEnter(e) {
  e.preventDefault()
  dragOver.value = true
}
function onDragLeave(e) {
  if (!e.relatedTarget) dragOver.value = false
}
function onDrop(e) {
  e.preventDefault()
  dragOver.value = false
  const dt = e.dataTransfer
  if (!dt) return
  // 1) 文件：.torrent / .edmtask / .edmchain
  const files = [...(dt.files || [])].filter(f =>
    /\.(torrent|edmtask|edmchain)$/i.test(f.name || ''))
  if (files.length) {
    files.forEach(handleDroppedFile)
    return
  }
  // 2) 文本链接：打开新建下载对话框预填（不静默创建）
  const uri = dt.getData('text/uri-list') || dt.getData('text/plain')
  if (isLink(uri)) store.pendingDropUrl = uri.trim()
}

const groups = computed(() => {
  const resourceItems = [
    { path: '/sniffer', label: '资源嗅探', icon: Radar },
    { path: '/link', label: '设备互联', icon: Smartphone }
  ]
  // 隐私空间入口显示规则：always 常驻；logo 仅唤出后显示；settings 不显示（入口移到设置页）
  const showVault = store.vaultEntryMode === 'always' ||
    (store.vaultEntryMode === 'logo' && store.vaultEntryRevealed)
  if (showVault) resourceItems.push({ path: '/vault', label: '隐私空间', icon: Lock })
  return [
    {
      label: '下载',
      items: [
        { path: '/downloading', label: '下载中', icon: Download },
        { path: '/completed', label: '已完成', icon: CheckCircle2 },
        { path: '/recycle', label: '回收站', icon: Trash2 }
      ]
    },
    { label: '资源', items: resourceItems },
    {
      label: '系统',
      items: [
        { path: '/browser', label: '浏览器集成', icon: Puzzle },
        { path: '/chains', label: '动作链', icon: Workflow },
        { path: '/settings', label: '设置', icon: Settings }
      ]
    }
  ]
})

// Logo 连点：2 秒内满 5 次唤出隐私空间入口
let logoClickCount = 0
let logoClickTimer = null

function onLogoClick() {
  if (store.vaultEntryMode !== 'logo' || store.vaultEntryRevealed) return
  logoClickCount++
  if (logoClickTimer) clearTimeout(logoClickTimer)
  logoClickTimer = setTimeout(() => { logoClickCount = 0 }, 2000)
  if (logoClickCount >= 5) {
    logoClickCount = 0
    if (logoClickTimer) clearTimeout(logoClickTimer)
    logoClickTimer = null
    store.revealVaultEntry()
    window.EDM.emit('notification', { kind: 'saved', title: '已显示隐私空间入口' })
  }
}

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
  offBrowserCapture = window.EDM.on('browser_capture', () => {
    captureFallback.value = true
  })
  offBrowserCleared = window.EDM.on('browser_pending_cleared', () => {
    captureFallback.value = false
  })
  offDownloadStarted = window.EDM.on('download_started', (payload) => {
    window.EDM.emit('notification', buildStartNotification(payload || {}))
  })
  // 3s 兜底刷新（页面可见时）
  refreshTimer = setInterval(() => {
    if (document.visibilityState === 'visible') tasksStore.refresh()
  }, 3000)
  // 拖拽入窗口
  window.addEventListener('dragover', onDragOver)
  window.addEventListener('dragenter', onDragEnter)
  window.addEventListener('dragleave', onDragLeave)
  window.addEventListener('drop', onDrop)
})

onUnmounted(() => {
  if (offTaskAdded) offTaskAdded()
  if (offTaskUpdated) offTaskUpdated()
  if (offTaskRemoved) offTaskRemoved()
  if (offBrowserCapture) offBrowserCapture()
  if (offBrowserCleared) offBrowserCleared()
  if (offDownloadStarted) offDownloadStarted()
  if (refreshTimer) clearInterval(refreshTimer)
  window.removeEventListener('dragover', onDragOver)
  window.removeEventListener('dragenter', onDragEnter)
  window.removeEventListener('dragleave', onDragLeave)
  window.removeEventListener('drop', onDrop)
})
</script>
