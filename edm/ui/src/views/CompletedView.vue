<template>
  <div>
    <PageHeader title="已完成">
      <template #actions>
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
      </template>
    </PageHeader>

    <!-- 列表 -->
    <div style="padding: 0 24px 24px">
      <div class="flex flex-col gap-2.5 pt-3">
        <TaskCard v-for="t in visibleTasks" :key="t.id" :task="t" />
        <EmptyState v-if="visibleTasks.length === 0" :icon="CheckCircle2" title="还没有完成的任务" />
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
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'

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
