<template>
  <div>
    <PageHeader title="回收站" subtitle="回收站记录用于重新发起下载，不会恢复已删除的文件">
      <template #actions>
        <button
          class="rounded-md transition-colors"
          :style="snapshots.length ? 'padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--danger); color: var(--danger); cursor: pointer'
                          : 'padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text-dim); cursor: not-allowed; opacity: .6'"
          :disabled="!snapshots.length"
          @click="purgeAllOpen = true"
        >
          清空回收站
        </button>
      </template>
    </PageHeader>

    <div style="padding: 0 24px 24px">
      <!-- 表格卡片式列表 -->
      <div class="card" style="padding: 4px 0" v-if="snapshots.length">
        <div
          class="flex items-center gap-3 px-4 py-2.5"
          style="font-size: 12px; color: var(--text-dim); border-bottom: 1px solid var(--border)"
        >
          <span class="flex-1">文件名</span>
          <span style="width: 90px">状态</span>
          <span style="width: 90px">大小</span>
          <span style="width: 160px">来源</span>
          <span style="width: 130px">删除时间</span>
          <span style="width: 68px"></span>
        </div>
        <div
          v-for="s in snapshots"
          :key="s.id"
          class="flex items-center gap-3 px-4 py-2.5 recycle-row"
          style="font-size: 13px; border-bottom: 1px solid var(--border)"
        >
          <span class="flex-1 min-w-0 truncate" :title="s.filename">{{ s.filename || '-' }}</span>
          <span style="width: 90px">
            <span class="exists-badge" :class="badgeClass(existsMap[s.id])">{{ badgeText(existsMap[s.id]) }}</span>
          </span>
          <span style="width: 90px; color: var(--text-dim)">{{ fmtSize(s.total_size) }}</span>
          <!-- 读不到 save_path 显示「-」 -->
          <span style="width: 160px; color: var(--text-dim)" class="truncate" :title="s.save_path">{{ s.save_path || '-' }}</span>
          <span style="width: 130px; color: var(--text-dim)">{{ fmtTime(s.downloaded_at) }}</span>
          <span class="flex items-center gap-1" style="width: 68px">
            <button class="icon-btn" title="重新下载" @click="restore(s)"><RotateCcw :size="14" /></button>
            <button class="icon-btn danger" title="彻底删除" @click="purgeOne = s"><X :size="14" /></button>
          </span>
        </div>
      </div>

      <!-- 空状态 -->
      <EmptyState v-else :icon="Trash2" title="回收站是空的" />
    </div>

    <ConfirmDialog
      :open="purgeAllOpen"
      title="清空回收站"
      body="确定清空回收站中的全部记录吗？此操作不可恢复。"
      confirm-text="全部清空"
      @confirm="doPurgeAll"
      @cancel="purgeAllOpen = false"
    />

    <ConfirmDialog
      :open="!!purgeOne"
      title="彻底删除"
      :body="`确定彻底删除「${purgeOne && purgeOne.filename}」的记录吗？此操作不可恢复。`"
      confirm-text="删除"
      @confirm="doPurgeOne"
      @cancel="purgeOne = null"
    />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { RotateCcw, Trash2, X } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize, fmtTime } from '../utils/format'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'

const snapshots = ref([])
const existsMap = ref({})   // snapshot_id -> true/false/null（null = 未知）
const purgeAllOpen = ref(false)
const purgeOne = ref(null)

function toast(title, message) {
  window.EDM.emit('notification', { title, message })
}

function badgeText(state) {
  if (state === true) return '文件仍存在'
  if (state === false) return '文件已删除'
  return '未知'
}

function badgeClass(state) {
  if (state === true) return 'ok'
  if (state === false) return 'gone'
  return 'unknown'
}

async function load() {
  const res = await call('trash_list')
  if (res && res.ok) {
    snapshots.value = res.snapshots || []
    // 并发查询各记录对应文件是否仍存在；失败按「未知」显示
    const entries = await Promise.all(snapshots.value.map(async (s) => {
      try {
        const r = await call('trash_file_exists', s.id)
        return [s.id, r && r.ok ? !!r.exists : null]
      } catch { return [s.id, null] }
    }))
    existsMap.value = Object.fromEntries(entries)
  } else {
    toast('加载回收站失败', (res && res.error) || 'trash_list')
  }
}

// 重新下载（trash_restore(snapshot.id)）
async function restore(s) {
  const res = await call('trash_restore', s.id)
  if (!res || !res.ok) {
    toast('重新下载失败', (res && res.error) || 'trash_restore')
    return
  }
  toast('已重新下载', s.filename || '')
  await load()
}

// 单条彻底删除（trash_purge_one）
async function doPurgeOne() {
  const s = purgeOne.value
  purgeOne.value = null
  if (!s) return
  const res = await call('trash_purge_one', s.id)
  if (!res || !res.ok) {
    toast('删除失败', (res && res.error) || 'trash_purge_one')
    return
  }
  await load()
}

// 清空回收站（trash_purge 全部）
async function doPurgeAll() {
  purgeAllOpen.value = false
  const res = await call('trash_purge')
  if (!res || !res.ok) {
    toast('清空失败', (res && res.error) || 'trash_purge')
    return
  }
  toast('回收站已清空', `共清除 ${res.count || 0} 条`)
  await load()
}

onMounted(load)
</script>

<style scoped>
.recycle-row:hover {
  background: var(--hover);
}
.exists-badge {
  font-size: 11px;
  padding: 2px 9px;
  border-radius: 999px;
  white-space: nowrap;
}
.exists-badge.ok { color: var(--success); background: rgba(47, 189, 133, .12); }
.exists-badge.gone { color: var(--text-dim); background: var(--border); }
.exists-badge.unknown { color: var(--text-dim); background: var(--border); }
</style>
