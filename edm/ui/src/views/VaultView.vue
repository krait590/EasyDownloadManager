<template>
  <div>
    <PageHeader title="隐私空间">
      <template #actions>
        <template v-if="state === 'mounted'">
          <button v-if="activeTab === 'files'" class="btn-primary flex items-center gap-1.5" style="padding: 7px 14px; font-size: 13px" @click="doImport">
            <Upload :size="15" />
            <span>导入文件</span>
          </button>
          <button class="rounded-md flex items-center gap-1.5 transition-colors" style="padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer" @click="openSafe">
            <Shield :size="15" />
            <span>安全设置</span>
          </button>
          <button class="icon-btn" title="锁定" @click="lockOpen = true"><Lock :size="15" /></button>
        </template>
      </template>
    </PageHeader>

    <div style="padding: 0 24px 24px">
      <!-- 入口未开启 -->
      <EmptyState v-if="enabled === false" :icon="Lock" title="请在 设置 → 高级 中开启隐私空间" />

      <template v-else>
        <!-- 未创建：创建卡片 -->
        <div v-if="state === 'none'" class="flex justify-center pt-6">
          <div class="card" style="width: 360px; padding: 24px">
            <div class="flex items-center gap-2 font-semibold" style="font-size: 15px">
              <Lock :size="16" style="color: var(--primary)" />
              <span>创建隐私空间</span>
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
            <div class="mt-3 text-center" style="font-size: 12px; color: var(--text-dim)">
              创建后可在安全设置中绑定手势解锁
            </div>
          </div>
        </div>

        <!-- 已创建未挂载：解锁卡片 -->
        <div v-else-if="state === 'locked'" class="flex justify-center pt-6">
          <div class="card" :class="{ 'lock-shake': lockShake }" style="width: 340px; padding: 24px">
            <div class="flex items-center gap-2 font-semibold" style="font-size: 15px">
              <Unlock :size="16" style="color: var(--primary)" />
              <span>解锁隐私空间</span>
            </div>

            <!-- 手势解锁 -->
            <template v-if="unlockMode === 'pattern'">
              <div class="flex justify-center mt-3">
                <PatternLock mode="unlock" :error="patternError" @finish="onPatternUnlock" />
              </div>
            </template>

            <!-- 密码解锁 -->
            <template v-else>
              <input
                v-model="unlockPwd" type="password"
                class="input w-full outline-none mt-4"
                placeholder="输入密码"
                @keyup.enter="doMount"
              />
              <button
                class="btn-primary w-full mt-4"
                style="padding: 8px 0; font-size: 13px"
                :disabled="!unlockPwd || busy"
                @click="doMount"
              >解锁</button>
            </template>

            <div v-if="hasPattern" class="mt-3 text-center">
              <button
                class="link-btn"
                @click="unlockMode = unlockMode === 'pattern' ? 'password' : 'pattern'"
              >{{ unlockMode === 'pattern' ? '使用密码解锁' : '使用手势解锁' }}</button>
            </div>
          </div>
        </div>

        <!-- 已挂载 -->
        <template v-else>
          <!-- tab 切换 -->
          <div class="flex items-center gap-2 pt-1">
            <button class="chip" :class="{ active: activeTab === 'tasks' }" @click="activeTab = 'tasks'">下载中</button>
            <button class="chip" :class="{ active: activeTab === 'files' }" @click="activeTab = 'files'">文件</button>
          </div>

          <!-- 下载中 tab -->
          <template v-if="activeTab === 'tasks'">
            <div v-if="vaultTasks.length" class="flex flex-col gap-2 mt-3">
              <TaskCard v-for="t in vaultTasks" :key="t.id" :task="t" :compact="true" />
            </div>
            <div v-else class="card mt-3 flex flex-col items-center justify-center gap-2" style="padding: 60px 0; color: var(--text-dim)">
              <Download :size="40" />
              <div style="font-size: 13px">暂无进行中的隐私下载</div>
            </div>
          </template>

          <!-- 文件 tab -->
          <template v-else>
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
      </template>
    </div>

    <!-- 安全设置弹层 -->
    <div
      v-if="safeOpen"
      class="glass fixed inset-0 z-40 flex items-center justify-center"
      style="background: rgba(0, 0, 0, .32)"
      @click.self="closeSafe"
    >
      <div class="card" style="width: 360px; padding: 20px">
        <template v-if="safePanel === 'menu'">
          <div class="flex items-center justify-between">
            <div class="font-semibold" style="font-size: 15px">安全设置</div>
            <button class="icon-btn" title="关闭" @click="closeSafe"><X :size="15" /></button>
          </div>
          <div class="flex flex-col gap-2 mt-4">
            <button class="safe-item" @click="startBindPattern">
              <Fingerprint :size="15" />
              <span>{{ hasPattern ? '修改手势' : '绑定手势' }}</span>
            </button>
            <button v-if="hasPattern" class="safe-item" @click="clearPatternOpen = true">
              <Trash2 :size="15" />
              <span>移除手势</span>
            </button>
            <!-- 修改密码：桥接暂无对应方法，不做该项 -->
          </div>
        </template>
        <template v-else>
          <div class="flex items-center justify-between">
            <div class="font-semibold" style="font-size: 15px">{{ hasPattern ? '修改手势' : '绑定手势' }}</div>
            <button class="icon-btn" title="关闭" @click="closeSafe"><X :size="15" /></button>
          </div>
          <div class="mt-2 text-center" style="font-size: 12px; color: var(--text-dim)">
            {{ patternStep === 0 ? '请绘制解锁手势（至少连接 4 个点）' : '请再画一次确认' }}
          </div>
          <div class="flex justify-center mt-2">
            <PatternLock mode="set" @finish="onSetPatternFinish" />
          </div>
        </template>
      </div>
    </div>

    <ConfirmDialog
      :open="!!delEntry"
      title="删除文件"
      :body="`确定从隐私空间删除「${delEntry && delEntry.display_name}」吗？`"
      confirm-text="删除"
      @confirm="doDelete"
      @cancel="delEntry = null"
    />

    <ConfirmDialog
      :open="lockOpen"
      title="锁定隐私空间"
      body="锁定后需要重新验证才能访问文件"
      confirm-text="锁定"
      @confirm="doLock"
      @cancel="lockOpen = false"
    />

    <ConfirmDialog
      :open="clearPatternOpen"
      title="移除手势"
      body="移除后将无法使用手势解锁，确定移除吗？"
      confirm-text="移除"
      @confirm="doClearPattern"
      @cancel="clearPatternOpen = false"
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
import { useRoute } from 'vue-router'
import { Lock, Unlock, Upload, Download, Pencil, Trash2, Check, FileLock, Shield, Fingerprint, X } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { fmtSize, fmtTime } from '../utils/format'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PatternLock from '../components/PatternLock.vue'
import TaskCard from '../components/TaskCard.vue'

const route = useRoute()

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

// 解锁卡
const unlockPwd = ref('')
const unlockMode = ref('password')   // password / pattern
const hasPattern = ref(false)
const lockShake = ref(false)
const patternError = ref(false)

// tab 与隐私任务
const activeTab = ref('tasks')       // tasks / files
const vaultTasks = ref([])
let offTaskEv = []

// 安全设置弹层
const safeOpen = ref(false)
const safePanel = ref('menu')        // menu / pattern
const patternStep = ref(0)           // 0 第一遍 / 1 确认
const firstSeq = ref('')
const clearPatternOpen = ref(false)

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

async function refreshHasPattern() {
  const res = await call('vault_has_pattern')
  hasPattern.value = !!(res && res.ok && res.has)
}

async function refreshEntries() {
  const res = await call('vault_list')
  entries.value = (res && res.ok && res.entries) || []
}

async function refreshVaultTasks() {
  // 未挂载时桥接返回空列表，天然安全
  const res = await call('vault_tasks')
  vaultTasks.value = (res && res.ok && res.tasks) || []
}

async function refreshAll() {
  await refreshStatus()
  if (mounted.value) {
    await Promise.all([refreshEntries(), refreshVaultTasks()])
  } else {
    entries.value = []
    vaultTasks.value = []
    if (exists.value) await refreshHasPattern()
  }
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
  if (!unlockPwd.value) return
  busy.value = true
  const res = await call('vault_mount', unlockPwd.value)
  busy.value = false
  if (res && res.ok) {
    unlockPwd.value = ''
    unlockMode.value = 'password'
    await refreshAll()
  } else {
    // 密码错误：卡片抖动 + 清空输入，不显示错误文案细节
    unlockPwd.value = ''
    lockShake.value = true
    setTimeout(() => { lockShake.value = false }, 300)
  }
}

async function onPatternUnlock(seq) {
  const res = await call('vault_mount_pattern', seq)
  if (res && res.ok) {
    unlockMode.value = 'password'
    await refreshAll()
  } else {
    // 失败：手势组件抖动并清空
    patternError.value = true
    setTimeout(() => { patternError.value = false }, 350)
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
    unlockMode.value = 'password'
    await refreshAll()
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

// ---------- 安全设置弹层 ----------
function openSafe() {
  safeOpen.value = true
  safePanel.value = 'menu'
  patternStep.value = 0
  firstSeq.value = ''
}

function closeSafe() {
  safeOpen.value = false
  safePanel.value = 'menu'
  patternStep.value = 0
  firstSeq.value = ''
}

function startBindPattern() {
  patternStep.value = 0
  firstSeq.value = ''
  safePanel.value = 'pattern'
}

async function onSetPatternFinish(seq) {
  if (patternStep.value === 0) {
    firstSeq.value = seq
    patternStep.value = 1
    return
  }
  if (seq !== firstSeq.value) {
    window.EDM.emit('notification', { title: '两次绘制不一致', message: '请重新绘制手势' })
    patternStep.value = 0
    firstSeq.value = ''
    return
  }
  const res = await call('vault_set_pattern', seq)
  if (res && res.ok) {
    window.EDM.emit('notification', { title: '已绑定手势', message: '下次解锁可使用手势' })
    await refreshHasPattern()
    safePanel.value = 'menu'
  } else {
    window.EDM.emit('notification', { title: '绑定失败', message: (res && res.error) || 'vault_set_pattern' })
  }
}

async function doClearPattern() {
  clearPatternOpen.value = false
  const res = await call('vault_clear_pattern')
  if (res && res.ok) {
    window.EDM.emit('notification', { title: '已移除手势' })
    await refreshHasPattern()
    safePanel.value = 'menu'
    unlockMode.value = 'password'
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'vault_clear_pattern' })
  }
}

// ---------- 自动锁定 ----------
function onVisibilityChange() {
  if (document.hidden && route.path === '/vault') call('vault_lock')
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
  // 隐私任务事件：每次都重新拉取（未挂载返回空，天然安全）
  const onTaskEv = () => refreshVaultTasks()
  offTaskEv = [
    window.EDM.on('task_added', onTaskEv),
    window.EDM.on('task_updated', onTaskEv),
    window.EDM.on('task_removed', onTaskEv)
  ]
  // 页面隐藏时自动锁定
  document.addEventListener('visibilitychange', onVisibilityChange)
})

onUnmounted(() => {
  if (off) off()
  if (offProgress) offProgress()
  offTaskEv.forEach((f) => f && f())
  offTaskEv = []
  document.removeEventListener('visibilitychange', onVisibilityChange)
  // 切出即锁
  call('vault_lock')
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
.link-btn {
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  color: var(--primary);
  cursor: pointer;
}
.safe-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
  font-size: 13px;
  cursor: pointer;
  transition: background .15s ease, border-color .15s ease;
}
.safe-item:hover {
  background: var(--hover);
  border-color: var(--primary);
}
.lock-shake {
  animation: lock-shake .3s ease;
}
@keyframes lock-shake {
  0%, 100% { transform: translateX(0); }
  20% { transform: translateX(-8px); }
  40% { transform: translateX(8px); }
  60% { transform: translateX(-6px); }
  80% { transform: translateX(6px); }
}
</style>
