<template>
  <div>
    <PageHeader title="下载中">
      <template #actions>
        <button class="btn-primary flex items-center gap-1.5" style="padding: 7px 14px; font-size: 13px" @click="openDialog('')">
          <Plus :size="15" />
          <span>新建下载</span>
        </button>
        <button class="icon-btn" title="开始全部" @click="doAction('start_all')"><Play :size="15" /></button>
        <button class="icon-btn" title="暂停全部" @click="doAction('pause_all')"><Pause :size="15" /></button>
        <div class="relative">
          <button class="icon-btn" title="限速" @click="limitMenu = !limitMenu"><Gauge :size="15" /></button>
          <div
            v-if="limitMenu"
            class="card absolute right-0 mt-1 py-1 z-20"
            style="width: 110px"
            @mouseleave="limitMenu = false"
          >
            <div
              v-for="opt in limitOptions" :key="opt.value"
              class="menu-item"
              @click="setLimit(opt.value)"
            >{{ opt.label }}</div>
          </div>
        </div>
      </template>
      <template #toolbar>
        <div class="relative" style="width: 280px">
          <Search :size="14" class="absolute" style="left: 10px; top: 50%; transform: translateY(-50%); color: var(--text-dim)" />
          <input
            v-model="search"
            class="input w-full outline-none"
            style="padding-left: 30px"
            placeholder="搜索文件名 / 链接"
          />
        </div>
        <!-- 分类筛选按钮 -->
        <button
          class="filter-btn"
          :class="{ active: !!category }"
          @click="drawerOpen = true"
        >
          <SlidersHorizontal :size="14" />
          <span>{{ category || '筛选' }}</span>
        </button>
      </template>
    </PageHeader>

    <!-- 剪贴板链接提示条 -->
    <div v-if="clipBar" style="padding: 12px 24px 0">
      <div class="card flex items-center gap-3" style="padding: 10px 14px">
        <Link2 :size="15" style="color: var(--primary); flex-shrink: 0" />
        <div class="flex-1 min-w-0 truncate" style="font-size: 13px">
          检测到剪贴板链接：{{ clipBar.length > 60 ? clipBar.slice(0, 60) + '…' : clipBar }}
        </div>
        <button class="btn-primary" style="padding: 5px 12px; font-size: 12px" @click="openDialog(clipBar)">立即下载</button>
        <button
          class="rounded-md"
          style="padding: 5px 12px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          @click="ignoreClip"
        >忽略</button>
      </div>
    </div>

    <!-- 任务列表 -->
    <div style="padding: 0 24px 24px">
      <div class="flex flex-col gap-2.5 pt-3">
        <TaskCard
          v-for="t in visibleTasks" :key="t.id" :task="t"
          :selected="store.selectedIds.includes(t.id)"
          @update:selected="store.toggleSelect(t.id)"
        />
        <EmptyState
          v-if="store.loaded && visibleTasks.length === 0"
          :icon="DownloadCloud"
          :title="hasFilter ? '该分类下暂无任务' : '暂无下载任务'"
          :desc="hasFilter ? '' : '点击右上角新建，或从浏览器扩展发起下载'"
          :action-text="hasFilter ? '清除筛选' : ''"
          :action="hasFilter ? clearFilter : null"
        />
      </div>
    </div>

    <!-- 分类抽屉 -->
    <CategoryDrawer
      :open="drawerOpen"
      :category="category"
      :rules="categoryRules"
      @close="drawerOpen = false"
      @select="onSelectCategory"
    />

    <!-- 批量操作条 -->
    <div v-if="store.selectedCount > 0" style="position: sticky; bottom: 0; padding: 0 24px 14px; z-index: 15">
      <div class="glass card flex items-center justify-between gap-3" style="padding: 10px 16px">
        <div class="flex items-center gap-3">
          <span style="font-size: 13px">已选 {{ store.selectedCount }} 项</span>
          <button
            class="rounded-md"
            style="padding: 4px 10px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
            @click="store.clearSelection()"
          >取消选择</button>
        </div>
        <div class="flex items-center gap-2">
          <button class="btn-primary" style="padding: 5px 12px; font-size: 12px" @click="doBatch('pause_tasks', store.selectedIds)">暂停</button>
          <button class="btn-primary" style="padding: 5px 12px; font-size: 12px" @click="doBatch('resume_tasks', store.selectedIds)">继续</button>
          <button class="btn-primary" style="padding: 5px 12px; font-size: 12px" @click="doBatch('retry_failed')">重试失败</button>
          <button class="batch-danger" style="padding: 5px 12px; font-size: 12px" @click="batchConfirmOpen = true">删除</button>
        </div>
      </div>
    </div>

    <ConfirmDialog
      :open="batchConfirmOpen"
      title="批量删除"
      :body="`确定删除已选的 ${store.selectedCount} 个任务吗？`"
      confirm-text="删除"
      @confirm="confirmBatchDelete"
      @cancel="batchConfirmOpen = false"
    />

    <NewTaskDialog :open="dialogOpen" :initial-url="dialogInitial" @close="dialogOpen = false" />
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { Plus, Search, Play, Pause, Gauge, DownloadCloud, Link2, SlidersHorizontal } from 'lucide-vue-next'
import { useTasksStore } from '../stores/tasks'
import { useAppStore } from '../stores/app'
import { call } from '../api/bridge'
import { categoryOf } from '../utils/fileIcons'
import TaskCard from '../components/TaskCard.vue'
import NewTaskDialog from '../components/NewTaskDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import EmptyState from '../components/EmptyState.vue'
import CategoryDrawer from '../components/CategoryDrawer.vue'

const store = useTasksStore()
const appStore = useAppStore()
const search = ref('')
const dialogOpen = ref(false)
const dialogInitial = ref('')
const limitMenu = ref(false)
const limitOptions = [
  { label: '不限', value: 0 },
  { label: '1MB/s', value: 1024 },
  { label: '5MB/s', value: 5120 },
  { label: '10MB/s', value: 10240 }
]
const batchConfirmOpen = ref(false)
const clipBar = ref('')
const category = ref('')
const drawerOpen = ref(false)
const categoryRules = ref([])

// 列表基础口径：非 completed/cancelled
const baseTasks = computed(() =>
  store.items.filter(t => t.status !== 'completed' && t.status !== 'cancelled'))

// 列表：搜索 + 分类过滤叠加，按 created_at 倒序（新任务在上）
const visibleTasks = computed(() => {
  const kw = debouncedKw.value.trim().toLowerCase()
  return baseTasks.value
    .filter(t => !kw || (t.filename || '').toLowerCase().includes(kw) || (t.url || '').toLowerCase().includes(kw))
    .filter(t => !category.value || categoryOf(t.filename, categoryRules.value) === category.value)
    .sort((a, b) => (b.created_at || 0) - (a.created_at || 0))
})

// 有筛选条件（搜索或分类）时切换空状态文案
const hasFilter = computed(() => !!category.value || !!debouncedKw.value.trim())

function clearFilter() {
  category.value = ''
  search.value = ''
}

function onSelectCategory(name) {
  category.value = name
}

// 搜索防抖 200ms
const debouncedKw = ref('')
let searchTimer = null
watch(search, (v) => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { debouncedKw.value = v }, 200)
})

// 剪贴板链接校验：magnet: 或 http(s)://，<2000 字符，不含换行
function isLink(s) {
  const t = (s || '').trim()
  if (!t || t.length >= 2000 || /\r|\n/.test(t)) return false
  return t.startsWith('magnet:') || /^https?:\/\//.test(t)
}

const CLIP_IGNORE_KEY = 'edm-clip-ignored'

function ignoredLinks() {
  try {
    return new Set(JSON.parse(sessionStorage.getItem(CLIP_IGNORE_KEY) || '[]'))
  } catch (e) {
    return new Set()
  }
}

function ignoreClip() {
  try {
    const set = ignoredLinks()
    set.add(clipBar.value)
    sessionStorage.setItem(CLIP_IGNORE_KEY, JSON.stringify([...set]))
  } catch (e) { /* sessionStorage 不可用时忽略 */ }
  clipBar.value = ''
}

function openDialog(prefill) {
  dialogInitial.value = prefill || ''
  dialogOpen.value = true
}

// 拖拽链接入窗口：打开新建下载对话框并预填
watch(() => appStore.pendingDropUrl, (v) => {
  if (v) {
    openDialog(v)
    appStore.pendingDropUrl = ''
  }
})

// 桥接失败 toast 提示
async function doAction(method) {
  const res = await call(method)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || method })
  } else {
    store.refresh()
  }
}

// 批量操作：成功后清理选择并刷新
async function doBatch(method, ...args) {
  const res = await call(method, ...args)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '批量操作失败', message: (res && res.error) || method })
  } else {
    store.clearSelection()
    store.refresh()
  }
}

async function confirmBatchDelete() {
  batchConfirmOpen.value = false
  await doBatch('delete_tasks', store.selectedIds)
}

async function setLimit(kbps) {
  limitMenu.value = false
  const res = await call('set_speed_limit', kbps)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '限速设置失败', message: (res && res.error) || 'set_speed_limit' })
  } else {
    window.EDM.emit('notification', { title: '限速已设置', message: kbps > 0 ? `${kbps / 1024} MB/s` : '不限' })
  }
}

onMounted(async () => {
  store.refresh()
  // 分类规则（前端归类用，桥接不可用时无分类）
  try {
    const res = await call('config_get', 'category_rules')
    if (res && res.ok && Array.isArray(res.value)) categoryRules.value = res.value
  } catch (e) { /* 桥接不可用时跳过 */ }
  // 剪贴板链接检测（忽略本次会话已忽略的链接）
  try {
    const res = await call('clipboard_read')
    const text = (res && res.ok && res.text || '').trim()
    if (isLink(text) && !ignoredLinks().has(text)) clipBar.value = text
  } catch (e) { /* 桥接不可用时跳过 */ }
})
onUnmounted(() => clearTimeout(searchTimer))
</script>

<style scoped>
/* 分类筛选按钮（次级样式） */
.filter-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 34px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
  font-size: 13px;
  font-family: inherit;
  cursor: pointer;
  transition: background 150ms ease, color 150ms ease;
}
.filter-btn:hover {
  background: var(--hover);
}
.filter-btn.active {
  color: var(--primary);
}
.menu-item {
  padding: 6px 12px;
  font-size: 13px;
  cursor: pointer;
}
.menu-item:hover {
  background: var(--hover);
}
.batch-danger {
  background: var(--danger);
  color: #fff;
  border: none;
  border-radius: 6px;
  cursor: pointer;
}
.batch-danger:hover {
  opacity: .9;
}
</style>
