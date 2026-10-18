<template>
  <div
    class="card task-card relative"
    style="padding: 14px 16px"
  >
    <!-- 第一行：图标 + 文件名 + 状态徽章 -->
    <div class="flex items-center gap-2">
      <component :is="typeIcon" :size="18" style="color: var(--primary); flex-shrink: 0" />
      <div class="font-medium flex-1 min-w-0 truncate" :title="task.filename || task.url">
        {{ task.filename || task.url || '未命名' }}
      </div>
      <span class="badge" :class="meta.colorClass">{{ meta.label }}</span>
    </div>

    <!-- 第二行：进度条 + 百分比 -->
    <div class="flex items-center gap-3 mt-2.5">
      <div class="flex-1 rounded overflow-hidden" style="height: 6px; background: var(--border)">
        <div
          class="h-full rounded"
          :style="{ width: percentText, background: task.status === 'completed' ? 'var(--success)' : 'var(--primary-grad)', transition: 'width .3s' }"
        ></div>
      </div>
      <span class="shrink-0" style="font-size: 12px; color: var(--text-dim)">
        {{ percentText }}
      </span>
    </div>

    <!-- 第三行：速度 / 大小 / 剩余，或失败原因 -->
    <div class="mt-2 truncate" style="font-size: 12px; color: var(--text-dim)">
      <template v-if="task.status === 'failed'">
        <span style="color: var(--danger)">{{ task.error || '下载失败' }}</span>
      </template>
      <template v-else>
        {{ fmtSpeed(task.speed) }} · 已下载 {{ fmtSize(task.downloaded) }}/{{ fmtSize(task.total_size) }}
        <template v-if="task.status === 'running'"> · 剩余 {{ fmtEta(task.eta) }}</template>
      </template>
    </div>

    <!-- 悬浮操作按钮 -->
    <div class="actions absolute flex items-center gap-1">
      <button
        v-if="task.status === 'running' || task.status === 'queued'"
        class="act-btn" title="暂停"
        @click="doAction('pause_task', task.id)"
      ><Pause :size="15" /></button>
      <button
        v-if="task.status === 'paused' || task.status === 'failed'"
        class="act-btn" title="继续"
        @click="doAction('resume_task', task.id)"
      ><Play :size="15" /></button>
      <template v-if="task.status === 'completed'">
        <button class="act-btn" title="打开文件" @click="doAction('open_file', task.id)"><ExternalLink :size="15" /></button>
        <button class="act-btn" title="打开目录" @click="doAction('open_folder', task.id)"><FolderOpen :size="15" /></button>
      </template>
      <button class="act-btn" title="删除" @click="confirmOpen = true"><Trash2 :size="15" /></button>
    </div>

    <ConfirmDialog
      :open="confirmOpen"
      title="删除任务"
      :body="`确定删除「${task.filename || task.url || '未命名'}」吗？`"
      confirm-text="删除"
      @confirm="doDelete"
      @cancel="confirmOpen = false"
    />
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { Pause, Play, ExternalLink, FolderOpen, Trash2 } from 'lucide-vue-next'
import { fmtSize, fmtSpeed, fmtEta, statusMeta } from '../utils/format'
import { typeIconFor } from '../utils/fileIcons'
import { call } from '../api/bridge'
import ConfirmDialog from './ConfirmDialog.vue'

const props = defineProps({
  task: { type: Object, required: true }
})

const meta = computed(() => statusMeta(props.task.status))
const confirmOpen = ref(false)

// 百分比（total_size>0 显示百分比，否则显示已下载大小）
const percentText = computed(() => {
  const total = props.task.total_size || 0
  if (total > 0) {
    const p = Math.min(100, ((props.task.downloaded || 0) / total) * 100)
    return `${p.toFixed(1)}%`
  }
  return fmtSize(props.task.downloaded)
})

// 按扩展名映射图标（复用 utils/fileIcons）
const typeIcon = computed(() => typeIconFor(props.task.filename || props.task.url || ''))

// 桥接调用失败时 toast 提示（复用 notification 通道）
async function doAction(method, ...args) {
  const res = await call(method, ...args)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || method })
  } else {
    window.EDM.emit('task_updated', { id: props.task.id })
  }
}

async function doDelete() {
  confirmOpen.value = false
  const res = await call('delete_task', props.task.id)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '删除失败', message: (res && res.error) || 'delete_task' })
  }
}
</script>

<style scoped>
.task-card {
  transition: box-shadow .2s ease;
}
.task-card:hover {
  box-shadow: 0 4px 14px rgba(16, 24, 40, .12);
}

/* 状态徽章 pill */
.badge {
  flex-shrink: 0;
  font-size: 11px;
  padding: 2px 9px;
  border-radius: 999px;
}
.st-primary { color: var(--primary); background: rgba(79, 110, 247, .12); }
.st-success { color: var(--success); background: rgba(47, 189, 133, .12); }
.st-danger  { color: var(--danger);  background: rgba(242, 86, 79, .12); }
.st-amber   { color: #D97706;        background: rgba(217, 119, 6, .12); }
.st-dim     { color: var(--text-dim); background: var(--border); }

/* 悬浮操作按钮 */
.actions {
  top: 12px;
  right: 16px;
  opacity: 0;
  transition: opacity .2s ease;
  background: var(--card);
  padding-left: 8px;
}
.task-card:hover .actions {
  opacity: 1;
}
.act-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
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
