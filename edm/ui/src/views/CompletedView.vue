<template>
  <div class="p-5 flex flex-col h-full">
    <!-- 顶部：搜索 + 打开下载目录 -->
    <div class="flex items-center gap-2 pb-3">
      <div class="relative flex-1" style="max-width: 280px">
        <Search :size="14" class="absolute" style="left: 10px; top: 50%; transform: translateY(-50%); color: var(--text-dim)" />
        <input
          v-model="search"
          class="w-full rounded-md outline-none"
          style="padding: 7px 10px 7px 30px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text)"
          placeholder="搜索文件名 / 链接"
        />
      </div>
      <div class="flex-1"></div>
      <button
        class="rounded-md flex items-center gap-1.5 transition-colors"
        :style="firstTask ? 'padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer'
                        : 'padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text-dim); cursor: not-allowed; opacity: .6'"
        :disabled="!firstTask"
        @click="openFolder"
      >
        <FolderOpen :size="15" />
        <span>打开下载目录</span>
      </button>
    </div>

    <!-- 列表 -->
    <div class="flex flex-col gap-2.5 flex-1">
      <TaskCard v-for="t in visibleTasks" :key="t.id" :task="t" />
      <div v-if="visibleTasks.length === 0" class="flex-1 flex flex-col items-center justify-center gap-2" style="color: var(--text-dim)">
        <CheckCircle2 :size="48" />
        <div style="font-size: 14px">还没有完成的任务</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { Search, FolderOpen, CheckCircle2 } from 'lucide-vue-next'
import { useTasksStore } from '../stores/tasks'
import { call } from '../api/bridge'
import TaskCard from '../components/TaskCard.vue'

const store = useTasksStore()
const search = ref('')

const visibleTasks = computed(() => {
  const kw = search.value.trim().toLowerCase()
  return store.items
    .filter(t => t.status === 'completed')
    .filter(t => !kw || (t.filename || '').toLowerCase().includes(kw) || (t.url || '').toLowerCase().includes(kw))
})
const firstTask = computed(() => visibleTasks.value[0] || null)

async function openFolder() {
  if (!firstTask.value) return
  const res = await call('open_folder', firstTask.value.id)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '打开目录失败', message: (res && res.error) || 'open_folder' })
  }
}

onMounted(() => {
  store.refresh()
})
</script>
