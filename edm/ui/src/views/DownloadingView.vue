<template>
  <div class="p-5 flex flex-col h-full">
    <!-- 顶部工具栏（sticky） -->
    <div class="sticky top-0 z-10 flex items-center gap-2 pb-3" style="background: var(--card)">
      <button class="btn-primary flex items-center gap-1.5" style="padding: 7px 14px; font-size: 13px" @click="dialogOpen = true">
        <Plus :size="15" />
        <span>新建下载</span>
      </button>
      <div class="relative flex-1" style="max-width: 280px">
        <Search :size="14" class="absolute" style="left: 10px; top: 50%; transform: translateY(-50%); color: var(--text-dim)" />
        <input
          v-model="search"
          class="w-full rounded-md outline-none"
          style="padding: 7px 10px 7px 30px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text)"
          placeholder="搜索文件名 / 链接"
        />
      </div>
      <select
        v-model="filter"
        class="rounded-md outline-none"
        style="padding: 7px 10px; font-size: 13px; background: var(--card); border: 1px solid var(--border); color: var(--text); cursor: pointer"
      >
        <option value="all">全部</option>
        <option value="running">下载中</option>
        <option value="paused">已暂停</option>
        <option value="failed">失败</option>
      </select>
      <div class="flex-1"></div>
      <button class="act-btn" title="开始全部" @click="doAction('start_all')"><Play :size="15" /></button>
      <button class="act-btn" title="暂停全部" @click="doAction('pause_all')"><Pause :size="15" /></button>
      <div class="relative">
        <button class="act-btn" title="限速" @click="limitMenu = !limitMenu"><Gauge :size="15" /></button>
        <div
          v-if="limitMenu"
          class="card absolute right-0 mt-1 py-1 z-20"
          style="width: 110px"
          @mouseleave="limitMenu = false"
        >
          <div
            v-for="opt in limitOptions" :key="opt.value"
            class="px-3 py-1.5 cursor-pointer hover:bg-black/5 dark:hover:bg-white/5"
            style="font-size: 13px"
            @click="setLimit(opt.value)"
          >{{ opt.label }}</div>
        </div>
      </div>
    </div>

    <!-- 任务列表 -->
    <div class="flex flex-col gap-2.5 flex-1">
      <TaskCard v-for="t in visibleTasks" :key="t.id" :task="t" />
      <div v-if="visibleTasks.length === 0" class="flex-1 flex flex-col items-center justify-center gap-2" style="color: var(--text-dim)">
        <DownloadCloud :size="48" />
        <div style="font-size: 14px">暂无下载任务</div>
        <div style="font-size: 12px">点击右上角新建，或从浏览器扩展发起下载</div>
      </div>
    </div>

    <NewTaskDialog :open="dialogOpen" @close="dialogOpen = false" />
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { Plus, Search, Play, Pause, Gauge, DownloadCloud } from 'lucide-vue-next'
import { useTasksStore } from '../stores/tasks'
import { call } from '../api/bridge'
import TaskCard from '../components/TaskCard.vue'
import NewTaskDialog from '../components/NewTaskDialog.vue'

const store = useTasksStore()
const search = ref('')
const filter = ref('all')
const dialogOpen = ref(false)
const limitMenu = ref(false)
const limitOptions = [
  { label: '不限', value: 0 },
  { label: '1MB/s', value: 1024 },
  { label: '5MB/s', value: 5120 },
  { label: '10MB/s', value: 10240 }
]

// 列表：非 completed/cancelled，经搜索+筛选本地过滤；queued/running 排前
const visibleTasks = computed(() => {
  const kw = debouncedKw.value.trim().toLowerCase()
  const statusOrder = { queued: 0, running: 0, mirroring: 0, scraping: 0, paused: 1, failed: 1, cancelled: 1 }
  return store.items
    .filter(t => t.status !== 'completed' && t.status !== 'cancelled')
    .filter(t => !kw || (t.filename || '').toLowerCase().includes(kw) || (t.url || '').toLowerCase().includes(kw))
    .filter(t => filter.value === 'all' || t.status === filter.value)
    .sort((a, b) => (statusOrder[a.status] ?? 2) - (statusOrder[b.status] ?? 2))
})

// 搜索防抖 200ms
const debouncedKw = ref('')
let searchTimer = null
watch(search, (v) => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { debouncedKw.value = v }, 200)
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

async function setLimit(kbps) {
  limitMenu.value = false
  const res = await call('set_speed_limit', kbps)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '限速设置失败', message: (res && res.error) || 'set_speed_limit' })
  } else {
    window.EDM.emit('notification', { title: '限速已设置', message: kbps > 0 ? `${kbps / 1024} MB/s` : '不限' })
  }
}

onMounted(() => {
  store.refresh()
})
onUnmounted(() => clearTimeout(searchTimer))
</script>

<style scoped>
.act-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  cursor: pointer;
  transition: color .15s ease, border-color .15s ease;
}
.act-btn:hover {
  color: var(--primary);
  border-color: var(--primary);
}
</style>
