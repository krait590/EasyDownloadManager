<template>
  <div>
    <PageHeader title="资源嗅探" :subtitle="subtitle">
      <template #actions>
        <button
          class="flex items-center gap-1.5 rounded-md"
          :style="running
            ? 'padding: 6px 14px; font-size: 13px; background: transparent; border: 1px solid var(--danger); color: var(--danger); cursor: pointer'
            : 'padding: 6px 14px; font-size: 13px; background: var(--success); color: #fff; border: none; cursor: pointer'"
          @click="toggleSniff"
        >
          <component :is="running ? Square : Play" :size="14" />
          <span>{{ running ? '停止监听' : '开始监听' }}</span>
        </button>
      </template>
      <template #toolbar>
        <div class="flex gap-1.5">
          <button
            v-for="c in kindChips" :key="c.value"
            class="chip"
            :class="{ active: kind === c.value }"
            @click="setKind(c.value)"
          >{{ c.label }}</button>
        </div>
        <div class="flex-1"></div>
        <div style="font-size: 12px; color: var(--text-dim)">
          浏览器扩展将页面中的媒体资源推送到这里（仅 127.0.0.1:8765）
        </div>
        <button class="icon-btn" title="清空列表" @click="clearOpen = true"><Trash2 :size="15" /></button>
      </template>
    </PageHeader>

    <div style="padding: 0 24px 24px">
      <!-- 引导卡：如何抓取资源 -->
      <div class="card" style="margin-top: 12px; padding: 14px 16px">
        <div class="flex items-center gap-2">
          <button
            class="flex items-center gap-1"
            style="font-size: 13px; font-weight: 600; background: transparent; border: none; color: var(--text); cursor: pointer; padding: 0"
            @click="toggleGuide"
          >
            <component :is="guideOpen ? ChevronDown : ChevronRight" :size="15" />
            <span>如何抓取资源</span>
          </button>
          <div class="flex-1"></div>
          <button class="btn-primary flex items-center gap-1.5" style="padding: 5px 12px; font-size: 12px" @click="openExtDir">
            <FolderOpen :size="14" />
            <span>打开扩展目录</span>
          </button>
        </div>
        <ol v-if="guideOpen" class="guide-steps">
          <li>点击右上角按钮打开扩展目录；</li>
          <li>在 Chrome/Edge 扩展页开启「开发者模式」→「加载已解压的扩展程序」→ 选择该目录；</li>
          <li>正常浏览网页，媒体资源会自动出现在下方列表。</li>
        </ol>
      </div>

      <!-- 资源列表 -->
      <div class="flex flex-col gap-2 pt-3">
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
            <button class="icon-btn" title="下载" @click="doDownload(it)"><Download :size="15" /></button>
            <button class="icon-btn danger" title="移除" @click="doRemove(it)"><X :size="15" /></button>
          </div>
        </div>
        <EmptyState
          v-if="items.length === 0"
          :icon="Radar" title="暂无嗅探资源"
          desc="点击下方按钮打开扩展目录，在 Chrome/Edge 扩展页开启「开发者模式」→「加载已解压的扩展程序」→ 选择该目录，正常浏览网页后媒体资源会自动出现在这里。"
          action-text="打开扩展目录"
          :action="openExtDir"
        />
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
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { Play, Square, Download, X, Trash2, Radar, FolderOpen, ChevronDown, ChevronRight } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize } from '../utils/format'
import { typeIconFor, filenameFromUrl } from '../utils/fileIcons'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'

const running = ref(false)
const sniffUrl = ref('')
const kind = ref('all')
const items = ref([])
const clearOpen = ref(false)
let off = null

// 引导卡折叠状态存 localStorage（默认展开）
const GUIDE_KEY = 'edm-sniff-guide-collapsed'
const guideOpen = ref(localStorage.getItem(GUIDE_KEY) !== '1')
function toggleGuide() {
  guideOpen.value = !guideOpen.value
  localStorage.setItem(GUIDE_KEY, guideOpen.value ? '0' : '1')
}

const subtitle = computed(() => {
  let host = '127.0.0.1:8765'
  try { host = new URL(sniffUrl.value).host } catch { /* 保持默认 */ }
  return running.value ? `监听中 · ${host}` : '未启动'
})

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
  if (res && res.ok) {
    running.value = !!res.running
    sniffUrl.value = res.url || ''
  }
}

async function openExtDir() {
  const res = await call('open_extension_dir')
  if (!res || !res.ok) {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'open_extension_dir' })
  }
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
    sniffUrl.value = res.url || sniffUrl.value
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
.guide-steps {
  margin: 10px 0 0;
  padding-left: 20px;
  font-size: 12px;
  color: var(--text-dim);
  line-height: 1.9;
}
</style>
