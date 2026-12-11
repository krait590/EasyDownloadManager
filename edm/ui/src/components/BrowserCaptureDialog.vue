<template>
  <Teleport to="body">
    <div v-if="current" class="capture-backdrop">
      <section class="capture-card" role="dialog" aria-modal="true" aria-labelledby="capture-title">
        <header>
          <div class="capture-icon"><Download :size="20" /></div>
          <div class="min-w-0">
            <h2 id="capture-title">接管浏览器下载？</h2>
            <p>{{ current.host || '当前站点' }}<span v-if="pending.length > 1"> · 还有 {{ pending.length - 1 }} 个待确认</span></p>
          </div>
          <span v-if="current.cookie_present" class="privacy-badge"><KeyRound :size="11" /> 使用登录 Cookie</span>
        </header>

        <div class="file-block">
          <div class="file-name" :title="current.url">{{ current.filename || '未命名下载' }}</div>
          <div class="file-meta">
            {{ formatSize(current.size) }}
            <span v-if="current.extension">· {{ current.extension.toUpperCase() }}</span>
            <span v-if="current.to_vault">· 隐私空间</span>
          </div>
          <div class="file-url" :title="current.url">{{ displayUrl }}</div>
        </div>

        <div class="notice-row">
          <ShieldCheck :size="15" />
          <span>接受后由 EDM 接管；拒绝会恢复浏览器下载。</span>
        </div>

        <label class="remember-row">
          <span>记忆规则</span>
          <select v-model="rememberScope">
            <option value="">仅本次</option>
            <option value="site">此站点总是使用 EDM</option>
            <option value="type">此文件类型总是使用 EDM</option>
          </select>
        </label>

        <footer>
          <button
            v-if="cancelLabel"
            class="cancel-all"
            :disabled="modalBusy"
            :aria-label="cancelLabel"
            @click="cancelPending"
          >
            <X :size="15" />
            {{ clearingAll ? '取消中…' : cancelLabel }}
          </button>
          <button class="reject" :disabled="modalBusy" @click="decide(false)">交还浏览器</button>
          <button class="accept" :disabled="modalBusy" @click="decide(true)">
            {{ busy ? '处理中…' : '使用 EDM 下载' }}
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Download, KeyRound, ShieldCheck, X } from 'lucide-vue-next'
import { call } from '../api/bridge'
import {
  cancelActionLabel,
  mergePendingCapture,
  reconcilePending
} from '../utils/browserPending'

const pending = ref([])
const busy = ref(false)
const clearingAll = ref(false)
const rememberScope = ref('')
const current = computed(() => pending.value[0] || null)
const modalBusy = computed(() => busy.value || clearingAll.value)
const cancelLabel = computed(() => cancelActionLabel(pending.value.length))
const displayUrl = computed(() => {
  if (!current.value) return ''
  try {
    const url = new URL(current.value.url)
    return `${url.host}${url.pathname.length > 90 ? url.pathname.slice(0, 90) + '…' : url.pathname}`
  } catch { return current.value.url }
})
let offCapture = null
let offDecision = null
let offCleared = null
let refreshTimer = null
let retryTimer = null
let refreshBusy = false

function formatSize(value) {
  const size = Number(value || 0)
  if (!size) return '大小未知'
  if (size >= 1024 ** 3) return `${(size / 1024 ** 3).toFixed(1)} GiB`
  if (size >= 1024 ** 2) return `${(size / 1024 ** 2).toFixed(1)} MiB`
  if (size >= 1024) return `${(size / 1024).toFixed(0)} KiB`
  return `${size} B`
}

function addCapture(capture) {
  if (!capture || !capture.capture_id) return
  pending.value = mergePendingCapture(pending.value, capture)
  schedulePendingRefresh()
}

function removeCapture(captureId) {
  pending.value = pending.value.filter(item => item.capture_id !== captureId)
}

async function loadPending() {
  if (refreshBusy) {
    schedulePendingRefresh(100)
    return
  }
  refreshBusy = true
  try {
    const response = await call('browser_pending')
    if (response && response.ok) pending.value = reconcilePending(pending.value, response.pending || [])
  } finally {
    refreshBusy = false
  }
}

function schedulePendingRefresh(delay = 180) {
  if (retryTimer) clearTimeout(retryTimer)
  retryTimer = setTimeout(() => {
    retryTimer = null
    loadPending().catch(() => {})
  }, delay)
}

async function decide(accept) {
  if (!current.value || modalBusy.value) return
  const item = current.value
  busy.value = true
  try {
    const rule = item.rule || {}
    const remember = Boolean(rememberScope.value)
    const payload = {
      capture_id: item.capture_id,
      accept,
      remember,
      remember_scope: rememberScope.value,
      remember_key: rule.learn_key || (rememberScope.value === 'site' ? item.host : item.extension)
    }
    const response = await call('browser_decide', payload)
    if (!response || !response.ok) throw new Error((response && response.error) || '确认失败')
    removeCapture(item.capture_id)
    rememberScope.value = ''
    window.EDM.emit('notification', {
      title: accept ? '已接管浏览器下载' : '已交还浏览器',
      message: item.filename || item.host || ''
    })
  } catch (error) {
    window.EDM.emit('notification', { title: '浏览器下载确认失败', message: String(error.message || error) })
    schedulePendingRefresh(0)
  } finally {
    busy.value = false
  }
}

async function cancelPending() {
  if (!pending.value.length || modalBusy.value) return
  const rows = [...pending.value]
  clearingAll.value = true
  try {
    for (const item of rows) {
      const response = await call('browser_decide', {
        capture_id: item.capture_id,
        accept: false
      })
      if (!response || !response.ok) throw new Error((response && response.error) || '交还失败')
    }
    pending.value = []
    rememberScope.value = ''
    window.EDM.emit('notification', {
      title: '已交还全部待确认',
      message: `${rows.length} 个下载`
    })
  } catch (error) {
    window.EDM.emit('notification', { title: '交还待确认失败', message: String(error.message || error) })
    schedulePendingRefresh(0)
  } finally {
    clearingAll.value = false
  }
}

onMounted(() => {
  offCapture = window.EDM.on('browser_capture', payload => addCapture(payload && payload.capture))
  offDecision = window.EDM.on('browser_decision', payload => {
    if (payload && payload.capture_id) removeCapture(payload.capture_id)
  })
  offCleared = window.EDM.on('browser_pending_cleared', payload => {
    const ids = new Set((payload && payload.capture_ids) || [])
    pending.value = ids.size
      ? pending.value.filter(item => !ids.has(item.capture_id))
      : []
  })
  loadPending().catch(() => {})
  refreshTimer = setInterval(() => {
    if (pending.value.length) schedulePendingRefresh(0)
  }, 15000)
})

onUnmounted(() => {
  if (offCapture) offCapture()
  if (offDecision) offDecision()
  if (offCleared) offCleared()
  if (refreshTimer) clearInterval(refreshTimer)
  if (retryTimer) clearTimeout(retryTimer)
})
</script>

<style scoped>
.capture-backdrop {
  position: fixed; inset: 0; z-index: 160;
  display: grid; place-items: center;
  padding: 24px;
  background: rgba(7, 11, 20, .58);
  backdrop-filter: blur(7px);
}
.capture-card {
  width: min(520px, 94vw);
  border: 1px solid var(--border);
  border-radius: 18px;
  padding: 20px;
  color: var(--text);
  background: var(--card);
  box-shadow: 0 24px 80px rgba(0, 0, 0, .28);
}
header { display: flex; align-items: center; gap: 12px; }
header h2 { margin: 0; font-size: 16px; font-weight: 650; }
header p { margin: 2px 0 0; font-size: 12px; color: var(--text-dim); }
.capture-icon {
  width: 42px; height: 42px; flex-shrink: 0; border-radius: 13px;
  display: grid; place-items: center;
  color: white; background: var(--primary-grad);
}
.privacy-badge {
  margin-left: auto; display: inline-flex; align-items: center; gap: 4px;
  padding: 4px 7px; border-radius: 999px; white-space: nowrap;
  font-size: 10px; color: var(--success); background: rgba(47, 189, 133, .11);
}
.file-block {
  margin: 18px 0 12px; padding: 14px; border-radius: 12px;
  border: 1px solid var(--border); background: var(--hover);
}
.file-name { font-size: 14px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-meta { margin-top: 3px; font-size: 11px; color: var(--text-dim); }
.file-url {
  margin-top: 9px; padding-top: 9px; border-top: 1px solid var(--border);
  font-size: 10px; color: var(--text-dim);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.notice-row {
  display: flex; gap: 8px; align-items: flex-start;
  padding: 10px 11px; border-radius: 9px;
  font-size: 11px; line-height: 1.55; color: var(--text-dim);
  background: var(--hover);
}
.notice-row svg { flex-shrink: 0; color: var(--success); margin-top: 1px; }
.remember-row {
  display: flex; align-items: center; gap: 10px;
  margin-top: 14px; font-size: 12px; color: var(--text-dim);
}
.remember-row select {
  margin-left: auto; min-width: 210px; height: 32px;
  border: 1px solid var(--border); border-radius: 8px;
  padding: 0 9px; color: var(--text); background: var(--card);
}
footer { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 9px; margin-top: 18px; }
footer button {
  min-width: 112px; height: 44px; border-radius: 9px;
  border: 1px solid var(--border); color: var(--text);
  background: transparent; cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  transition: background 120ms ease, border-color 120ms ease, opacity 120ms ease;
}
footer button.accept { border: none; color: white; background: var(--primary-grad); }
footer button.cancel-all {
  margin-right: auto; min-width: 100px; padding: 0 12px;
  border-color: transparent; color: var(--text-dim); background: transparent;
}
footer button:hover:not(:disabled) { background: var(--hover); }
footer button.accept:hover:not(:disabled) { background: var(--primary-grad); filter: brightness(.94); }
footer button:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
footer button:disabled { opacity: .55; cursor: default; }
@media (max-width: 420px) {
  footer {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 9px;
  }
  footer button { min-width: 0; width: 100%; }
  footer button.cancel-all {
    grid-column: 1 / -1;
    margin-right: 0;
  }
}
</style>
