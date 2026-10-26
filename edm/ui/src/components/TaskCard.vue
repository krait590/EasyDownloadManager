<template>
  <div
    class="card task-card"
    style="padding: 14px 16px"
  >
    <div class="flex items-center gap-3">
      <!-- 左侧：选择框 + 信息列 -->
      <div class="flex items-start gap-2 flex-1 min-w-0">
        <input
          v-if="selectable && !compact"
          type="checkbox"
          class="sel-box"
          :checked="selected"
          @change="$emit('update:selected', !selected)"
        />
        <div class="min-w-0 flex-1">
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
          <div class="mt-2" style="font-size: 12px; color: var(--text-dim)">
            <template v-if="task.status === 'failed'">
              <template v-if="!errorOpen">
                <span style="color: var(--danger)">下载失败</span>
                <button class="link-btn" @click="errorOpen = true">查看原因</button>
              </template>
              <template v-else>
                <div
                  class="err-text"
                  style="color: var(--danger); word-break: break-all; cursor: pointer"
                  title="点击收起"
                  @click="errorOpen = false"
                >{{ task.error || '下载失败' }}</div>
              </template>
            </template>
            <template v-else>
              <div class="truncate">
                {{ fmtSpeed(task.speed) }} · 已下载 {{ fmtSize(task.downloaded) }}/{{ fmtSize(task.total_size) }}
                <template v-if="task.status === 'running'"> · 剩余 {{ fmtEta(task.eta) }}</template>
              </div>
            </template>
          </div>
        </div>
      </div>

      <!-- 右侧：操作列（常驻可见） -->
      <div class="actions flex items-center gap-1.5 shrink-0">
        <button
          v-if="task.status === 'running' || task.status === 'queued'"
          class="icon-btn" title="暂停"
          @click="doAction('pause_task', task.id)"
        ><Pause :size="15" /></button>
        <button
          v-if="task.status === 'paused' || task.status === 'failed'"
          class="icon-btn" title="继续"
          @click="doAction('resume_task', task.id)"
        ><Play :size="15" /></button>
        <template v-if="task.status === 'completed' && !compact">
          <button class="icon-btn" title="打开文件" @click="doAction('open_file', task.id)"><ExternalLink :size="15" /></button>
          <button class="icon-btn" title="打开目录" @click="doAction('open_folder', task.id)"><FolderOpen :size="15" /></button>
        </template>
        <div v-if="!compact" class="relative">
          <button class="icon-btn" title="更多" @click.stop="menuOpen = !menuOpen"><MoreHorizontal :size="15" /></button>
          <div
            v-if="menuOpen"
            class="card absolute right-0 mt-1 py-1 z-20"
            style="width: 130px"
            @click.stop
          >
            <div class="menu-item" style="font-size: 13px" @click="copyLink">复制链接</div>
            <div class="menu-item" style="font-size: 13px" @click="menuAct('open_folder', task.id)">打开所在目录</div>
            <div class="menu-item" style="font-size: 13px" @click="onDeleteFromMenu">删除任务</div>
          </div>
        </div>
        <button class="icon-btn danger" title="删除" @click="confirmOpen = true"><Trash2 :size="15" /></button>
      </div>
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
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { Pause, Play, ExternalLink, FolderOpen, Trash2, MoreHorizontal } from 'lucide-vue-next'
import { fmtSize, fmtSpeed, fmtEta, statusMeta } from '../utils/format'
import { typeIconFor } from '../utils/fileIcons'
import { call } from '../api/bridge'
import ConfirmDialog from './ConfirmDialog.vue'

const props = defineProps({
  task: { type: Object, required: true },
  selectable: { type: Boolean, default: true },
  selected: { type: Boolean, default: false },
  // 紧凑模式（隐私空间页）：隐藏选择框 / 更多菜单 / 打开文件目录，仅保留暂停/继续/删除
  compact: { type: Boolean, default: false }
})
const emit = defineEmits(['update:selected'])

const meta = computed(() => statusMeta(props.task.status))
const confirmOpen = ref(false)
const menuOpen = ref(false)
const errorOpen = ref(false)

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

// 点击卡片外部关闭「更多」菜单
function onDocClick() {
  menuOpen.value = false
}
onMounted(() => document.addEventListener('click', onDocClick))
onUnmounted(() => document.removeEventListener('click', onDocClick))

// 桥接调用失败时 toast 提示（复用 notification 通道）
async function doAction(method, ...args) {
  const res = await call(method, ...args)
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || method })
  } else {
    window.EDM.emit('task_updated', { id: props.task.id })
  }
}

function menuAct(method, ...args) {
  menuOpen.value = false
  doAction(method, ...args)
}

async function copyLink() {
  menuOpen.value = false
  try {
    await navigator.clipboard.writeText(props.task.url || '')
    window.EDM.emit('notification', { title: '已复制', message: '链接已复制到剪贴板' })
  } catch (e) {
    window.EDM.emit('notification', { title: '复制失败', message: String(e && e.message || e) })
  }
}

function onDeleteFromMenu() {
  menuOpen.value = false
  confirmOpen.value = true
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

/* 选择框：默认低对比度，选中后高亮 */
.sel-box {
  width: 15px;
  height: 15px;
  flex-shrink: 0;
  margin-top: 3px;
  accent-color: var(--primary);
  cursor: pointer;
  opacity: .55;
  transition: opacity .15s ease;
}
.sel-box:checked {
  opacity: 1;
}

/* 操作区：常驻可见，卡片 hover 时提亮 */
.actions {
  width: 160px;
  justify-content: flex-end;
  opacity: .85;
  transition: opacity .2s ease;
}
.task-card:hover .actions {
  opacity: 1;
}
.menu-item {
  padding: 6px 12px;
  cursor: pointer;
}
.menu-item:hover {
  background: var(--hover);
}
.link-btn {
  margin-left: 8px;
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  color: var(--primary);
  cursor: pointer;
}
.err-text {
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
