<template>
  <div class="p-5 flex flex-col h-full">
    <!-- 页头说明卡片 -->
    <div class="card flex items-center gap-3" style="padding: 14px 16px">
      <span class="badge" :class="running ? 'st-success' : 'st-danger'">{{ running ? '运行中' : '未启动' }}</span>
      <button
        class="flex items-center gap-1.5 rounded-md"
        :style="running
          ? 'padding: 6px 14px; font-size: 13px; background: var(--card); border: 1px solid var(--danger); color: var(--danger); cursor: pointer'
          : 'padding: 6px 14px; font-size: 13px; border: none; cursor: pointer'"
        :class="running ? '' : 'btn-primary'"
        @click="toggleSniff"
      >
        <component :is="running ? Square : Play" :size="14" />
        <span>{{ running ? '停止服务' : '启动服务' }}</span>
      </button>
      <div style="font-size: 12px; color: var(--text-dim)">
        浏览器扩展将页面中的媒体资源推送到这里（仅 127.0.0.1:8765）
      </div>
    </div>

    <!-- 工具行：类型筛选 chips + 清空 -->
    <div class="flex items-center gap-2 mt-4">
      <div class="flex gap-1.5">
        <button
          v-for="c in kindChips" :key="c.value"
          class="chip rounded-full"
          :class="{ active: kind === c.value }"
          @click="setKind(c.value)"
        >{{ c.label }}</button>
      </div>
      <div class="flex-1"></div>
      <button class="act-btn" title="清空列表" @click="clearOpen = true"><Trash2 :size="15" /></button>
    </div>

    <!-- 资源列表 -->
    <div class="flex flex-col gap-2 mt-3 flex-1">
      <div v-for="it in items" :key="it.id" class="card flex items-center gap-3" style="padding: 10px 14px">
        <component :is="typeIconFor(it.filename)" :size="18" style="color: var(--primary); flex-shrink: 0" />
        <div class="font-medium min-w-0 truncate" style="font-size: 13px; flex: 2" :title="it.filename || it.url">
          {{ it.filename || filenameFromUrl(it.url) }}
        </div>
        <div class="min-w-0 truncate" style="font-size: 12px; color: var(--text-dim); flex: 2" :title="it.page_url">
          {{ domainOf(it.page_url) }}
        </div>
        <div style="font-size: 12px; color: var(--text-dim); width: 84px; text-align: right; flex-shrink: 0">
          {{ fmtSize(it.size) }}
        </div>
        <div class="flex items-center gap-1 flex-shrink-0">
          <button class="act-btn" title="下载" @click="doDownload(it)"><Download :size="15" /></button>
          <button class="act-btn" title="移除" @click="doRemove(it)"><X :size="15" /></button>
        </div>
      </div>
      <div v-if="items.length === 0" class="flex-1 flex flex-col items-center justify-center gap-2" style="color: var(--text-dim)">
        <Radar :size="48" />
        <div style="font-size: 14px">等待浏览器扩展推送资源</div>
      </div>
    </div>

    <ConfirmDialog
      :open="clearOpen"
      title="清空列表"
      body="确定清空全部嗅探资源吗？"
      confirm-text="清空"
      @confirm="doClear"
      @cancel="clearOpen = false"
    />
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { Play, Square, Download, X, Trash2, Radar } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize } from '../utils/format'
import { typeIconFor, filenameFromUrl } from '../utils/fileIcons'
import ConfirmDialog from '../components/ConfirmDialog.vue'

const running = ref(false)
const kind = ref('all')
const items = ref([])
const clearOpen = ref(false)
let off = null

// kind 取值对齐 sniffer.py：video/audio/image/stream/file；其它 = 非视频/音频/图片
const kindChips = [
  { label: '全部', value: 'all' },
  { label: '视频', value: 'video' },
  { label: '音频', value: 'audio' },
  { label: '图片', value: 'image' },
  { label: '其它', value: 'other' }
]

function domainOf(url) {
  try { return new URL(url).hostname } catch { return '' }
}

async function loadRunning() {
  const res = await call('sniff_running')
  if (res && res.ok) running.value = !!res.running
}

async function load() {
  let list = []
  if (kind.value === 'all' || kind.value === 'other') {
    const res = await call('sniff_list')
    list = (res && res.ok && res.items) || []
    if (kind.value === 'other') {
      list = list.filter(it => !['video', 'audio', 'image'].includes(it.kind))
    }
  } else {
    const res = await call('sniff_list', kind.value)
    list = (res && res.ok && res.items) || []
  }
  items.value = list
}

function setKind(v) {
  kind.value = v
  load()
}

async function toggleSniff() {
  const res = await call(running.value ? 'sniff_stop' : 'sniff_start')
  if (res && res.ok) {
    running.value = !!res.running
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'sniff' })
  }
}

async function doDownload(it) {
  const res = await call('sniff_download', it.id)
  if (res && res.ok) {
    window.EDM.emit('notification', { title: '已加入下载', message: it.filename || '' })
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'sniff_download' })
  }
}

async function doRemove(it) {
  const res = await call('sniff_remove', it.id)
  if (res && res.ok) {
    load()
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'sniff_remove' })
  }
}

async function doClear() {
  clearOpen.value = false
  const res = await call('sniff_clear')
  if (res && res.ok) {
    load()
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'sniff_clear' })
  }
}

onMounted(() => {
  loadRunning()
  load()
  off = window.EDM.on('sniff_changed', load)
})

onUnmounted(() => {
  if (off) off()
})
</script>

<style scoped>
.badge {
  flex-shrink: 0;
  font-size: 11px;
  padding: 2px 9px;
  border-radius: 999px;
}
.st-success { color: var(--success); background: rgba(47, 189, 133, .12); }
.st-danger  { color: var(--danger);  background: rgba(242, 86, 79, .12); }

.chip {
  padding: 5px 12px;
  font-size: 12px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  cursor: pointer;
  transition: all .15s ease;
}
.chip.active {
  color: var(--primary);
  border-color: var(--primary);
  background: rgba(79, 110, 247, .08);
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
