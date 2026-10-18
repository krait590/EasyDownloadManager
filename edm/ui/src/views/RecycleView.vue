<template>
  <div class="p-5 flex flex-col h-full">
    <!-- 页头 -->
    <div class="flex items-center gap-2 pb-3">
      <div class="flex-1"></div>
      <!-- 后端 trash_purge() 无单条签名（仅全部清空），故按卡内二选一取页头「清空回收站」方案 -->
      <button
        class="rounded-md transition-colors"
        :style="snapshots.length ? 'padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--danger); color: var(--danger); cursor: pointer'
                        : 'padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text-dim); cursor: not-allowed; opacity: .6'"
        :disabled="!snapshots.length"
        @click="purgeAllOpen = true"
      >
        清空回收站
      </button>
    </div>

    <!-- 表格卡片式列表 -->
    <div class="card flex-1 overflow-y-auto" style="padding: 4px 0" v-if="snapshots.length">
      <div
        class="flex items-center gap-3 px-4 py-2.5"
        style="font-size: 12px; color: var(--text-dim); border-bottom: 1px solid var(--border)"
      >
        <span class="flex-1">文件名</span>
        <span style="width: 90px">大小</span>
        <span style="width: 160px">来源</span>
        <span style="width: 130px">删除时间</span>
        <span style="width: 34px"></span>
      </div>
      <div
        v-for="s in snapshots"
        :key="s.id"
        class="flex items-center gap-3 px-4 py-2.5"
        style="font-size: 13px; border-bottom: 1px solid var(--border)"
      >
        <span class="flex-1 min-w-0 truncate" :title="s.filename">{{ s.filename || '-' }}</span>
        <span style="width: 90px; color: var(--text-dim)">{{ fmtSize(s.total_size) }}</span>
        <!-- 读不到 save_path 显示「-」 -->
        <span style="width: 160px; color: var(--text-dim)" class="truncate" :title="s.save_path">{{ s.save_path || '-' }}</span>
        <span style="width: 130px; color: var(--text-dim)">{{ fmtTime(s.downloaded_at) }}</span>
        <span style="width: 34px">
          <button class="act-btn" title="恢复下载" @click="restore(s)"><RotateCcw :size="14" /></button>
        </span>
      </div>
    </div>

    <!-- 空状态 -->
    <div v-else class="flex-1 flex flex-col items-center justify-center gap-2" style="color: var(--text-dim)">
      <Trash2 :size="48" />
      <div style="font-size: 14px">回收站是空的</div>
    </div>

    <ConfirmDialog
      :open="purgeAllOpen"
      title="清空回收站"
      body="确定清空回收站中的全部记录吗？此操作不可恢复。"
      confirm-text="全部清空"
      @confirm="doPurgeAll"
      @cancel="purgeAllOpen = false"
    />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { RotateCcw, Trash2 } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize, fmtTime } from '../utils/format'
import ConfirmDialog from '../components/ConfirmDialog.vue'

const snapshots = ref([])
const purgeAllOpen = ref(false)

function toast(title, message) {
  window.EDM.emit('notification', { title, message })
}

async function load() {
  const res = await call('trash_list')
  if (res && res.ok) snapshots.value = res.snapshots || []
  else toast('加载回收站失败', (res && res.error) || 'trash_list')
}

// 恢复下载（trash_restore(snapshot.id)）
async function restore(s) {
  const res = await call('trash_restore', s.id)
  if (!res || !res.ok) {
    toast('恢复失败', (res && res.error) || 'trash_restore')
    return
  }
  toast('已恢复下载', s.filename || '')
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
