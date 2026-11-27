<template>
  <div>
    <PageHeader title="资源嗅探" subtitle="浏览器扩展自动收集媒体，可勾选批量下载">
      <template #actions>
        <button class="link-button" @click="$router.push('/browser')"><Puzzle :size="14" /> 浏览器集成</button>
      </template>
    </PageHeader>

    <div class="sniffer-page">
      <section class="card guide-card">
        <div class="guide-mark"><Radar :size="22" /></div>
        <div>
          <h2>在当前页一键嗅探</h2>
          <p>播放目标视频后点击浏览器工具栏中的 EDM 扩展图标。扩展会合并网络请求、video/source/track 标签和页面资源记录，按标签页隔离展示，并在导航或关页时清空。</p>
          <div class="steps">
            <span><b>1</b> 打开目标网页并播放媒体</span>
            <span><b>2</b> 点击 EDM 扩展，刷新扫描</span>
            <span><b>3</b> 选择单资源或“最佳画质一键下载”</span>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="list-heading">
          <label class="select-all">
            <input type="checkbox" :checked="allSelected" :disabled="!items.length" @change="toggleAll($event.target.checked)" />
            <span>全选</span>
            <span class="muted">已选 {{ selected.size }}/{{ items.length }}</span>
          </label>
          <button class="small-button" :disabled="!selected.size" @click="doBatch"><Download :size="13" /> 批量下载</button>
        </div>
        <div v-if="!items.length" class="empty-sniff">
          <Radar :size="28" />
          <strong>浏览器扩展会自动收集媒体</strong>
          <p>播放网页视频后，扩展把 m3u8/mpd/mp4 等资源推送到这里；记录会持久化，重启后保留。</p>
          <button class="primary-button" @click="$router.push('/browser')">查看扩展状态</button>
        </div>
        <div v-else class="sniff-list">
          <div v-for="item in items" :key="item.id" class="sniff-row">
            <input type="checkbox" :checked="selected.has(item.id)" @change="toggleOne(item.id, $event.target.checked)" />
            <component :is="typeIconFor(item.filename)" :size="18" />
            <div class="sniff-main">
              <strong :title="item.url">{{ item.filename || filenameFromUrl(item.url) }}</strong>
              <span :title="item.page_url">{{ domainOf(item.page_url) }}</span>
            </div>
            <span>{{ fmtSize(item.size) }}</span>
            <button class="small-button" @click="doDownload(item)"><Download :size="13" /> 下载</button>
            <button class="icon-button" @click="doRemove(item)"><X :size="14" /></button>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { Download, Puzzle, Radar, X } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize } from '../utils/format'
import { filenameFromUrl, typeIconFor } from '../utils/fileIcons'
import PageHeader from '../components/PageHeader.vue'

const items = ref([])
const selected = reactive(new Set())
let off = null

const allSelected = computed(() =>
  items.value.length > 0 && items.value.every(item => selected.has(item.id))
)

function toggleAll(checked) {
  selected.clear()
  if (checked) items.value.forEach(item => selected.add(item.id))
}

function toggleOne(id, checked) {
  if (checked) selected.add(id)
  else selected.delete(id)
}

function domainOf(url) {
  try { return new URL(url).hostname } catch { return '' }
}

async function load() {
  const response = await call('sniff_list')
  if (response?.ok) {
    items.value = response.items || []
    for (const id of [...selected]) {
      if (!items.value.some(item => item.id === id)) selected.delete(id)
    }
  }
}

async function doBatch() {
  const ids = [...selected]
  if (!ids.length) return
  const response = await call('sniff_batch_download', ids)
  window.EDM.emit('notification', response?.ok
    ? { title: '批量下载', message: `已加入 ${response.count} 个任务` }
    : { title: '批量下载失败', message: response?.error || 'sniff_batch_download' })
  if (response?.ok) {
    selected.clear()
    load()
  }
}

async function doDownload(item) {
  const response = await call('sniff_download', item.id)
  window.EDM.emit('notification', response?.ok
    ? { title: '已加入下载', message: item.filename || '' }
    : { title: '操作失败', message: response?.error || 'sniff_download' })
}

async function doRemove(item) {
  const response = await call('sniff_remove', item.id)
  if (response?.ok) load()
}

onMounted(() => {
  off = window.EDM.on('sniff_changed', load)
  load()
})

onUnmounted(() => { if (off) off() })
</script>

<style scoped>
.sniffer-page { padding: 0 24px 28px; display: flex; flex-direction: column; gap: 14px; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px; }
.link-button, .primary-button, .small-button, .icon-button {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  border-radius: 8px; cursor: pointer; font-size: 12px;
}
.link-button { height: 32px; padding: 0 12px; color: var(--text); background: var(--card); border: 1px solid var(--border); }
.primary-button { height: 33px; padding: 0 13px; color: white; background: var(--primary); border: none; }
.small-button { height: 28px; padding: 0 9px; color: var(--text); background: var(--card); border: 1px solid var(--border); }
.icon-button { width: 28px; height: 28px; color: var(--text-dim); background: transparent; border: 1px solid var(--border); }
.guide-card { display: flex; gap: 14px; align-items: flex-start; background: linear-gradient(120deg, color-mix(in srgb, var(--primary) 10%, var(--card)), var(--card) 58%); }
.guide-mark { width: 44px; height: 44px; flex-shrink: 0; display: grid; place-items: center; border-radius: 13px; color: white; background: var(--primary-grad); }
.guide-card h2 { margin: 0; font-size: 15px; }
.guide-card p { margin: 7px 0 11px; max-width: 820px; font-size: 11px; line-height: 1.7; color: var(--text-dim); }
.steps { display: flex; flex-wrap: wrap; gap: 8px; }
.steps span { display: inline-flex; align-items: center; gap: 5px; padding: 5px 8px; border-radius: 7px; background: var(--hover); font-size: 10px; color: var(--text-dim); }
.steps b { color: var(--primary); }
.list-heading { display: flex; justify-content: space-between; font-size: 11px; color: var(--text-dim); }
.empty-sniff { display: flex; flex-direction: column; align-items: center; gap: 7px; padding: 30px 14px 12px; text-align: center; color: var(--text-dim); }
.empty-sniff svg { color: var(--primary); opacity: .75; }
.empty-sniff strong { color: var(--text); font-size: 13px; }
.empty-sniff p { margin: 0 0 7px; max-width: 520px; font-size: 10px; line-height: 1.6; }
.sniff-list { margin-top: 12px; display: flex; flex-direction: column; gap: 5px; }
.select-all { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
.select-all .muted { color: var(--text-dim); }
.sniff-row { display: grid; grid-template-columns: 18px 22px minmax(0, 1fr) 80px auto 30px; align-items: center; gap: 9px; padding: 8px 9px; border-radius: 8px; background: var(--hover); font-size: 10px; color: var(--text-dim); }
.sniff-row > svg { color: var(--primary); }
.sniff-main { min-width: 0; display: flex; flex-direction: column; }
.sniff-main strong, .sniff-main span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sniff-main strong { color: var(--text); font-size: 11px; }
</style>
