<template>
  <div>
    <PageHeader title="加密空间">
      <template #actions>
        <template v-if="state === 'mounted'">
          <button class="btn-primary flex items-center gap-1.5" style="padding: 7px 14px; font-size: 13px" @click="doImport">
            <Upload :size="15" />
            <span>导入文件</span>
          </button>
          <button class="icon-btn" title="锁定" @click="lockOpen = true"><Lock :size="15" /></button>
        </template>
      </template>
    </PageHeader>

    <div style="padding: 0 24px 24px">
      <!-- 入口未开启 -->
      <EmptyState v-if="enabled === false" :icon="Lock" title="请在 设置 → 高级 中开启加密空间入口" />

      <template v-else>
        <!-- 未创建：创建卡片 -->
        <div v-if="state === 'none'" class="flex justify-center pt-6">
          <div class="card" style="width: 360px; padding: 24px">
            <div class="flex items-center gap-2 font-semibold" style="font-size: 15px">
              <Lock :size="16" style="color: var(--primary)" />
              <span>创建加密空间</span>
            </div>
            <div class="mt-1.5" style="font-size: 12px; color: var(--text-dim)">
              文件将以加密形式存储，忘记密码无法找回。
            </div>
            <input
              v-model="pwd1" type="password"
              class="input w-full outline-none mt-4"
              placeholder="设置密码"
            />
            <input
              v-model="pwd2" type="password"
              class="input w-full outline-none mt-2"
              placeholder="确认密码"
            />
            <div v-if="pwd2 && pwd1 !== pwd2" class="mt-1.5" style="font-size: 12px; color: var(--danger)">
              两次输入的密码不一致
            </div>
            <div v-if="formError" class="mt-1.5" style="font-size: 12px; color: var(--danger)">{{ formError }}</div>
            <button
              class="btn-primary w-full mt-4"
              style="padding: 8px 0; font-size: 13px"
              :disabled="!pwd1 || pwd1 !== pwd2 || busy"
              @click="doCreate"
            >创建</button>
          </div>
        </div>

        <!-- 已创建未挂载：解锁卡片 -->
        <div v-else-if="state === 'locked'" class="flex justify-center pt-6">
          <div class="card" style="width: 360px; padding: 24px">
            <div class="flex items-center gap-2 font-semibold" style="font-size: 15px">
              <Unlock :size="16" style="color: var(--primary)" />
              <span>解锁加密空间</span>
            </div>
            <input
              v-model="pwd1" type="password"
              class="input w-full outline-none mt-4"
              placeholder="输入密码"
              @keyup.enter="doMount"
            />
            <div v-if="formError" class="mt-1.5" style="font-size: 12px; color: var(--danger)">{{ formError }}</div>
            <button
              class="btn-primary w-full mt-4"
              style="padding: 8px 0; font-size: 13px"
              :disabled="!pwd1 || busy"
              @click="doMount"
            >解锁</button>
          </div>
        </div>

        <!-- 已挂载 -->
        <template v-else>
          <!-- 条目表格卡片 -->
          <div class="card mt-3" style="padding: 0">
            <table v-if="entries.length" class="w-full" style="font-size: 13px; border-collapse: collapse">
              <thead>
                <tr style="color: var(--text-dim); font-size: 12px">
                  <th class="text-left font-normal" style="padding: 10px 16px; border-bottom: 1px solid var(--border)">名称</th>
                  <th class="text-left font-normal" style="padding: 10px 12px; border-bottom: 1px solid var(--border); width: 100px">大小</th>
                  <th class="text-left font-normal" style="padding: 10px 12px; border-bottom: 1px solid var(--border); width: 100px">加密等级</th>
                  <th class="text-left font-normal" style="padding: 10px 12px; border-bottom: 1px solid var(--border); width: 140px">存入时间</th>
                  <th class="text-right font-normal" style="padding: 10px 16px; border-bottom: 1px solid var(--border); width: 150px">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="e in entries" :key="e.id" class="vault-row">
                  <td style="padding: 9px 16px">
                    <input
                      v-if="renameId === e.id"
                      v-model="renameName"
                      v-focus
                      class="input w-full"
                      @keyup.enter="confirmRename(e)"
                      @keyup.esc="renameId = null"
                    />
                    <span v-else class="block max-w-0 truncate" style="min-width: 120px" :title="e.display_name">{{ e.display_name }}</span>
                  </td>
                  <td style="padding: 9px 12px; color: var(--text-dim)">{{ fmtSize(e.size) }}</td>
                  <td style="padding: 9px 12px; color: var(--text-dim)">{{ levelLabel(e.level) }}</td>
                  <td style="padding: 9px 12px; color: var(--text-dim)">{{ fmtTime(e.created_at) }}</td>
                  <td style="padding: 9px 16px">
                    <div class="flex items-center gap-1 justify-end">
                      <template v-if="renameId === e.id">
                        <button class="icon-btn" title="确认重命名" @click="confirmRename(e)"><Check :size="14" /></button>
                      </template>
                      <template v-else>
                        <button class="export-btn" title="导出" @click="doExtract(e)">
                          <Download :size="14" />
                          <span>导出</span>
                        </button>
                        <button class="icon-btn" title="重命名" @click="startRename(e)"><Pencil :size="14" /></button>
                        <button class="icon-btn danger" title="删除" @click="delEntry = e"><Trash2 :size="14" /></button>
                      </template>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
            <div v-else class="flex flex-col items-center justify-center gap-2" style="padding: 60px 0; color: var(--text-dim)">
              <FileLock :size="40" />
              <div style="font-size: 13px">暂无文件，点击右上角「导入文件」加入</div>
            </div>
          </div>
        </template>
      </template>
    </div>

    <ConfirmDialog
      :open="!!delEntry"
      title="删除文件"
      :body="`确定从加密空间删除「${delEntry && delEntry.display_name}」吗？`"
      confirm-text="删除"
      @confirm="doDelete"
      @cancel="delEntry = null"
    />

    <ConfirmDialog
      :open="lockOpen"
      title="锁定加密空间"
      body="锁定后需要重新输入密码才能访问文件"
      confirm-text="锁定"
      @confirm="doLock"
      @cancel="lockOpen = false"
    />

    <!-- 导入进度覆盖层 -->
    <div v-if="importing" class="glass fixed inset-0 z-40 flex items-center justify-center" style="background: rgba(0, 0, 0, .32)">
      <div class="card" style="width: 360px; padding: 20px">
        <div class="font-semibold" style="font-size: 14px">正在加密 {{ progress.done + 1 }}/{{ progress.total }}</div>
        <div class="mt-1.5 truncate" style="font-size: 12px; color: var(--text-dim)" :title="progress.name">{{ progress.name }}</div>
        <div class="mt-3 rounded-full" style="height: 6px; background: var(--border)">
          <div class="rounded-full" style="height: 6px; background: var(--primary); transition: width .2s ease"
               :style="{ width: progress.total ? `${Math.round(((progress.done + 1) / progress.total) * 100)}%` : '0%' }"></div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { Lock, Unlock, Upload, Download, Pencil, Trash2, Check, FileLock } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize, fmtTime } from '../utils/format'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'

const enabled = ref(null)          // null = 未知（加载中）
const exists = ref(false)
const mounted = ref(false)
const entries = ref([])
const pwd1 = ref('')
const pwd2 = ref('')
const formError = ref('')
const busy = ref(false)
const renameId = ref(null)
const renameName = ref('')
const delEntry = ref(null)
const lockOpen = ref(false)
const importing = ref(false)
const progress = ref({ name: '', done: 0, total: 0 })
let off = null
let offProgress = null

const state = computed(() => {
  if (!exists.value) return 'none'
  return mounted.value ? 'mounted' : 'locked'
})

const LEVEL_LABELS = { xor: 'XOR', aes128: 'AES-128', aes256: 'AES-256' }
const levelLabel = (l) => LEVEL_LABELS[l] || l || '-'

async function refreshStatus() {
  const res = await call('vault_status')
  if (res && res.ok) {
    exists.value = !!res.exists
    mounted.value = !!res.mounted
  }
}

async function refreshEntries() {
  const res = await call('vault_list')
  entries.value = (res && res.ok && res.entries) || []
}

async function refreshAll() {
  await refreshStatus()
  if (mounted.value) await refreshEntries()
}

async function doCreate() {
  formError.value = ''
  if (!pwd1.value || pwd1.value !== pwd2.value) return
  busy.value = true
  const res = await call('vault_create', pwd1.value)
  busy.value = false
  if (res && res.ok) {
    pwd1.value = pwd2.value = ''
    await refreshAll()
  } else {
    formError.value = (res && res.error) || '创建失败'
  }
}

async function doMount() {
  formError.value = ''
  if (!pwd1.value) return
  busy.value = true
  const res = await call('vault_mount', pwd1.value)
  busy.value = false
  if (res && res.ok) {
    pwd1.value = ''
    await refreshAll()
  } else {
    formError.value = (res && res.error) || '密码错误'
  }
}

async function doImport() {
  const res = await call('pick_files')
  const paths = (res && res.ok && res.paths) || []
  if (!paths.length) return
  importing.value = true
  progress.value = { name: '', done: 0, total: paths.length }
  const r = await call('vault_import', paths)
  importing.value = false
  if (r && r.ok) {
    await refreshEntries()
    const errs = (r.errors || [])
    if (errs.length) {
      window.EDM.emit('notification', { title: '部分导入失败', message: `${errs.length} 个文件导入失败` })
    } else {
      window.EDM.emit('notification', { title: '已导入', message: `${r.count} 个文件` })
    }
  } else {
    importing.value = false
    window.EDM.emit('notification', { title: '导入失败', message: (r && r.error) || 'vault_import' })
  }
}

async function doLock() {
  lockOpen.value = false
  const res = await call('vault_lock')
  if (res && res.ok) {
    entries.value = []
    await refreshStatus()
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'vault_lock' })
  }
}

async function doExtract(e) {
  const res = await call('pick_directory')
  const dirs = (res && res.ok && res.paths) || []
  if (!dirs.length) return
  const r = await call('vault_extract', e.id, dirs[0])
  if (r && r.ok) {
    window.EDM.emit('notification', { title: '已导出', message: `已导出到 ${r.path || dirs[0]}` })
  } else {
    window.EDM.emit('notification', { title: '导出失败', message: (r && r.error) || 'vault_extract' })
  }
}

function startRename(e) {
  renameId.value = e.id
  renameName.value = e.display_name || ''
}

async function confirmRename(e) {
  const name = renameName.value.trim()
  if (!name || name === e.display_name) {
    renameId.value = null
    return
  }
  const res = await call('vault_rename', e.id, name)
  if (res && res.ok) {
    renameId.value = null
    await refreshEntries()
  } else {
    window.EDM.emit('notification', { title: '重命名失败', message: (res && res.error) || 'vault_rename' })
  }
}

async function doDelete() {
  const e = delEntry.value
  delEntry.value = null
  if (!e) return
  const res = await call('vault_delete', e.id)
  if (res && res.ok) {
    await refreshEntries()
  } else {
    window.EDM.emit('notification', { title: '删除失败', message: (res && res.error) || 'vault_delete' })
  }
}

async function loadEnabled() {
  const res = await call('config_get', 'vault_enabled')
  enabled.value = !!(res && res.ok && res.value)
}

// 行内重命名输入自动聚焦
const vFocus = { mounted: (el) => el.focus() }

onMounted(async () => {
  await loadEnabled()
  await refreshAll()
  off = window.EDM.on('vault_changed', refreshAll)
  offProgress = window.EDM.on('vault_progress', (p) => {
    progress.value = { name: (p && p.name) || '', done: (p && p.done) || 0, total: (p && p.total) || 0 }
  })
})

onUnmounted(() => {
  if (off) off()
  if (offProgress) offProgress()
})
</script>

<style scoped>
.vault-row:hover {
  background: var(--hover);
}
.export-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 26px;
  padding: 0 9px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  font-size: 12px;
  cursor: pointer;
  transition: color .15s ease, border-color .15s ease;
  flex-shrink: 0;
}
.export-btn:hover {
  color: var(--primary);
  border-color: var(--primary);
}
</style>
