<template>
  <div class="drawer-root" :class="{ open }" :style="{ left }">
    <!-- 遮罩：点击关闭 -->
    <div class="drawer-mask" @click="$emit('close')"></div>

    <!-- 左侧面板：从内容区左缘滑入 -->
    <aside ref="panelRef" class="drawer-panel">
      <div class="flex items-center justify-between" style="padding: 14px 14px 10px">
        <span style="font-size: 13px; font-weight: 600">按分类筛选</span>
        <button class="icon-btn" style="width: 26px; height: 26px" title="关闭" @click="$emit('close')">
          <X :size="15" />
        </button>
      </div>
      <div class="flex-1 overflow-y-auto" style="padding: 0 8px 8px">
        <div class="drawer-item" :class="{ active: category === '' }" @click="select('')">
          <DownloadCloud :size="15" />
          <span class="flex-1 truncate">全部任务</span>
          <span class="drawer-count">{{ total }}</span>
        </div>
        <div
          v-for="r in rules" :key="r.name"
          class="drawer-item"
          :class="{ active: category === r.name }"
          :data-cat="r.name"
          @click="select(r.name)"
        >
          <component :is="iconFor(r)" :size="15" />
          <span class="flex-1 truncate">{{ r.name }}</span>
          <span class="drawer-count">{{ counts[r.name] || 0 }}</span>
        </div>
      </div>
      <div v-if="category" style="padding: 10px 14px; border-top: 1px solid var(--border)">
        <button class="clear-btn" @click="select('')">清除筛选</button>
      </div>
    </aside>
  </div>
</template>

<script setup>
import { ref, computed, watch, onUnmounted, nextTick } from 'vue'
import { X, DownloadCloud, File } from 'lucide-vue-next'
import { useTasksStore } from '../stores/tasks'
import { useAppStore } from '../stores/app'
import { categoryOf, typeIconFor } from '../utils/fileIcons'

const props = defineProps({
  open: { type: Boolean, default: false },
  category: { type: String, default: '' },
  rules: { type: Array, default: () => [] }
})
const emit = defineEmits(['close', 'select'])

const tasksStore = useTasksStore()
const appStore = useAppStore()
const panelRef = ref(null)

// 内容区左缘 = 侧边栏宽度（折叠 72 / 展开 220）
const left = computed(() => (appStore.sidebarCollapsed ? 72 : 220) + 'px')

// 计数口径：当前下载页可见任务（completed/cancelled 除外）
const baseTasks = computed(() =>
  tasksStore.items.filter(t => t.status !== 'completed' && t.status !== 'cancelled'))
const total = computed(() => baseTasks.value.length)

const counts = computed(() => {
  const m = {}
  for (const t of baseTasks.value) {
    const c = categoryOf(t.filename, props.rules)
    m[c] = (m[c] || 0) + 1
  }
  return m
})

// 分类代表图标：取第一个扩展名走 fileIcons 映射，无扩展名用通用 File
function iconFor(rule) {
  const exts = rule.extensions || []
  return exts.length ? typeIconFor('x' + exts[0]) : File
}

function select(name) {
  emit('select', name)
  emit('close')
}

function onKey(e) {
  if (e.key === 'Escape') emit('close')
}

watch(() => props.open, (v) => {
  const sc = document.querySelector('.content-scroll')
  if (v) {
    window.addEventListener('keydown', onKey)
    // 抽屉打开时禁止背景滚动
    if (sc) sc.style.overflow = 'hidden'
    // 已有生效分类时滚动到对应项
    if (props.category) {
      nextTick(() => {
        const el = panelRef.value && panelRef.value.querySelector(`[data-cat="${props.category}"]`)
        if (el) el.scrollIntoView({ block: 'nearest' })
      })
    }
  } else {
    window.removeEventListener('keydown', onKey)
    if (sc) sc.style.overflow = ''
  }
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKey)
  const sc = document.querySelector('.content-scroll')
  if (sc) sc.style.overflow = ''
})
</script>

<style scoped>
.drawer-root {
  position: fixed;
  top: 0;
  bottom: 0;
  right: 0;
  z-index: 30;
  pointer-events: none;
  visibility: hidden;
  transition: visibility 0s linear 180ms;
}
.drawer-root.open {
  pointer-events: auto;
  visibility: visible;
  transition-delay: 0s;
}
.drawer-mask {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, .18);
  opacity: 0;
  transition: opacity 180ms ease;
  cursor: pointer;
}
.drawer-root.open .drawer-mask {
  opacity: 1;
}
.drawer-panel {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 240px;
  display: flex;
  flex-direction: column;
  background: var(--card);
  border-right: 1px solid var(--border);
  box-shadow: 4px 0 16px rgba(16, 24, 40, .08);
  transform: translateX(-100%);
  transition: transform 180ms ease;
}
.drawer-root.open .drawer-panel {
  transform: none;
}
.drawer-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 13px;
  cursor: pointer;
  color: var(--text);
}
.drawer-item:hover {
  background: var(--hover);
}
.drawer-item.active {
  background: var(--hover);
  box-shadow: inset 3px 0 0 var(--primary);
}
.drawer-count {
  font-size: 12px;
  color: var(--text-dim);
}
.clear-btn {
  width: 100%;
  padding: 7px 0;
  font-size: 13px;
  font-family: inherit;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
  cursor: pointer;
}
.clear-btn:hover {
  background: var(--hover);
}
</style>
