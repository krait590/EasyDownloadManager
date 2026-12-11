<template>
  <main class="capture-shell" aria-live="polite">
    <template v-if="status === 'started' || status === 'returned'">
      <section class="result-state">
        <div class="result-icon" :class="status">
          <CheckCircle2 v-if="status === 'started'" :size="28" />
          <ArrowLeftRight v-else :size="27" />
        </div>
        <h1>{{ status === 'started' ? '下载已开始' : '已交还浏览器' }}</h1>
        <p>{{ finishedName || current?.host || '浏览器下载' }}</p>
      </section>
    </template>

    <template v-else-if="current">
      <header class="capture-header">
        <div class="capture-mark"><Download :size="19" /></div>
        <div class="header-copy">
          <h1>下载确认</h1>
          <p>
            {{ current.host || '当前站点' }}
            <span v-if="pending.length > 1">· 还有 {{ pending.length - 1 }} 个</span>
          </p>
        </div>
        <button
          class="close-button"
          title="关闭并交还浏览器"
          aria-label="关闭并交还浏览器"
          :disabled="busy"
          @click="closeWindow"
        >
          <X :size="16" />
        </button>
      </header>

      <section class="file-card">
        <div class="file-name" :title="current.filename">{{ current.filename || '未命名下载' }}</div>
        <div class="file-meta">
          {{ formatSize(current.size) }}
          <span v-if="current.extension">· {{ current.extension.toUpperCase() }}</span>
          <span v-if="current.cookie_present" class="secure"><KeyRound :size="11" /> 登录态</span>
        </div>
        <div class="file-url" :title="current.url">{{ displayUrl }}</div>
      </section>

      <div class="takeover-note">
        <ShieldCheck :size="15" />
        <span>EDM 接管后显示进度；关闭小窗会交还浏览器。</span>
      </div>

      <label class="remember-row">
        <input v-model="remember" type="checkbox" :disabled="busy" />
        <span>记住此选择</span>
        <select v-model="scope" class="scope-select" :disabled="busy || !remember">
          <option value="site">此站点</option>
          <option value="type">此文件类型</option>
          <option value="all">所有下载</option>
        </select>
      </label>
      <p v-if="remember && scope === 'all'" class="scope-warning">所有浏览器下载都会沿用本次选择。</p>

      <p v-if="error" class="error-line">{{ error }}</p>

      <footer class="capture-actions">
        <button class="secondary-action" :disabled="busy" @click="decide(false)">
          交还浏览器
        </button>
        <button class="primary-action" :disabled="busy" @click="decide(true)">
          <Loader2 v-if="busy" :size="16" class="spin" />
          <Download v-else :size="16" />
          {{ busy ? '处理中…' : '使用 EDM 下载' }}
        </button>
      </footer>
    </template>

    <section v-else class="result-state">
      <div class="result-icon neutral">
        <Loader2 v-if="loading" :size="26" class="spin" />
        <CheckCircle2 v-else :size="26" />
      </div>
      <h1>{{ loading ? '正在读取下载' : '没有待确认下载' }}</h1>
      <p v-if="error" class="error-line">{{ error }}</p>
      <button v-else-if="!loading" class="secondary-action retry" @click="closeWindow">关闭</button>
    </section>
  </main>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowLeftRight,
  CheckCircle2,
  Download,
  KeyRound,
  Loader2,
  ShieldCheck,
  X
} from 'lucide-vue-next'
import { call } from './api/bridge'
import {
  buildCaptureDecision,
  prioritizePending
} from './utils/captureWindow'

const pending = ref([])
const initialId = ref('')
const loading = ref(true)
const busy = ref(false)
const remember = ref(false)
const scope = ref('site')
const error = ref('')
const status = ref('idle')
const finishedName = ref('')
let pollTimer = null
let closeTimer = null
let lastCurrentId = ''

const current = computed(() => pending.value[0] || null)
const displayUrl = computed(() => {
  if (!current.value) return ''
  try {
    const url = new URL(current.value.url)
    const path = url.pathname.length > 72 ? `${url.pathname.slice(0, 72)}…` : url.pathname
    return `${url.host}${path}`
  } catch {
    return current.value.url || ''
  }
})

function formatSize(value) {
  const size = Number(value || 0)
  if (!size) return '大小未知'
  if (size >= 1024 ** 3) return `${(size / 1024 ** 3).toFixed(1)} GiB`
  if (size >= 1024 ** 2) return `${(size / 1024 ** 2).toFixed(1)} MiB`
  if (size >= 1024) return `${(size / 1024).toFixed(0)} KiB`
  return `${size} B`
}

function applyTheme(value) {
  const theme = String(value || 'dark')
  const dark = theme === 'dark' ||
    (theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
  document.documentElement.classList.toggle('dark', dark)
}

async function loadPending() {
  if (status.value !== 'idle') return
  try {
    const response = await call('capture_state')
    if (!response?.ok) throw new Error(response?.error || '无法读取待确认下载')
    applyTheme(response.theme)
    initialId.value = String(response.initial_capture_id || initialId.value || '')
    const preferred = current.value?.capture_id || initialId.value
    pending.value = prioritizePending(response.pending || [], preferred)
    error.value = ''
    const nextId = current.value?.capture_id || ''
    if (lastCurrentId && nextId && nextId !== lastCurrentId) {
      remember.value = false
    }
    lastCurrentId = nextId
    if (!pending.value.length) {
      status.value = 'returned'
      setTimeout(closeWindow, 280)
    }
  } catch (err) {
    error.value = String(err?.message || err)
  } finally {
    loading.value = false
  }
}

async function decide(accept) {
  if (!current.value || busy.value) return
  busy.value = true
  error.value = ''
  const item = current.value
  finishedName.value = item.filename || item.host || ''
  try {
    const payload = buildCaptureDecision(item, {
      accept,
      remember: remember.value,
      scope: scope.value
    })
    const response = await call('capture_decide', payload)
    if (!response?.ok) throw new Error(response?.error || '确认下载失败')
    pending.value = pending.value.filter(row => row.capture_id !== item.capture_id)
    remember.value = false
    lastCurrentId = ''
    status.value = accept ? 'started' : 'returned'
    if (pending.value.length) {
      closeTimer = setTimeout(async () => {
        status.value = 'idle'
        await loadPending()
      }, 720)
    } else {
      closeTimer = setTimeout(finishWindow, 920)
    }
  } catch (err) {
    error.value = String(err?.message || err)
  } finally {
    busy.value = false
  }
}

async function finishWindow() {
  try {
    await call('capture_finish')
  } catch {
    // The native window closes itself; a failed bridge call is harmless here.
  }
}

async function closeWindow() {
  if (busy.value) return
  try {
    const response = await call('capture_close')
    if (!response?.ok) throw new Error(response?.error || '关闭失败')
  } catch (error) {
    try {
      const fallback = await call('capture_abort')
      if (!fallback?.ok) throw new Error(fallback?.error || error.message || error)
    } catch (fallbackError) {
      error.value = String(fallbackError?.message || fallbackError)
    }
  }
}

function onKeydown(event) {
  if (event.key === 'Escape') {
    event.preventDefault()
    closeWindow()
  } else if (event.ctrlKey && event.key === 'Enter') {
    event.preventDefault()
    decide(true)
  }
}

window.EDM_CAPTURE_REFRESH = () => {
  if (status.value === 'idle' && !busy.value) loadPending()
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  loadPending()
  pollTimer = setInterval(() => {
    if (status.value === 'idle' && !busy.value) loadPending()
  }, 1500)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  if (pollTimer) clearInterval(pollTimer)
  if (closeTimer) clearTimeout(closeTimer)
  delete window.EDM_CAPTURE_REFRESH
})
</script>

<style scoped>
.capture-shell {
  box-sizing: border-box;
  min-height: 100vh;
  padding: 18px 20px 20px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg);
  color: var(--text);
}
.capture-header {
  display: flex;
  align-items: center;
  gap: 11px;
  min-height: 43px;
}
.capture-mark {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  border-radius: 12px;
  display: grid;
  place-items: center;
  color: #fff;
  background: var(--primary-grad);
}
.header-copy { min-width: 0; }
.header-copy h1 {
  margin: 0;
  font-size: 16px;
  line-height: 1.25;
  font-weight: 600;
}
.header-copy p {
  margin: 2px 0 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: var(--text-dim);
}
.close-button {
  margin-left: auto;
  width: 36px;
  height: 36px;
  border: 0;
  border-radius: 9px;
  display: grid;
  place-items: center;
  color: var(--text-dim);
  background: transparent;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.close-button:hover:not(:disabled) { color: var(--text); background: var(--hover); }
.close-button:active:not(:disabled) { transform: scale(.97); }
.close-button:disabled { opacity: .45; cursor: default; }
.file-card {
  margin-top: 13px;
  padding: 13px 14px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--card);
  box-shadow: 0 1px 2px rgba(16, 24, 40, .04);
}
.file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  font-weight: 600;
}
.file-meta {
  margin-top: 4px;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: var(--text-dim);
}
.secure {
  margin-left: 3px;
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--success);
}
.file-url {
  margin-top: 9px;
  padding-top: 9px;
  border-top: 1px solid var(--border);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 10px;
  color: var(--text-dim);
}
.takeover-note {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 9px;
  font-size: 11px;
  line-height: 1.45;
  color: var(--text-dim);
  background: var(--hover);
}
.takeover-note svg { flex-shrink: 0; color: var(--success); margin-top: 1px; }
.remember-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 11px;
  min-height: 32px;
  font-size: 12px;
  color: var(--text-dim);
  cursor: pointer;
}
.remember-row input {
  width: 18px;
  height: 18px;
  margin: 0;
  accent-color: var(--primary);
  cursor: pointer;
}
.scope-select {
  margin-left: auto;
  width: 126px;
  height: 34px;
  padding: 0 26px 0 9px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
  color: var(--text);
  font-family: inherit;
  font-size: 11px;
  outline: none;
  cursor: pointer;
}
.scope-select:disabled { opacity: .48; cursor: default; }
.scope-warning {
  margin: 3px 0 0 25px;
  font-size: 10px;
  line-height: 1.4;
  color: #d89b34;
}
.error-line {
  margin: 8px 0 0;
  font-size: 11px;
  line-height: 1.45;
  color: var(--danger);
}
.capture-actions {
  display: grid;
  grid-template-columns: minmax(0, .9fr) minmax(0, 1.35fr);
  gap: 9px;
  margin-top: auto;
  padding-top: 16px;
}
.capture-actions button {
  height: 44px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.capture-actions button:disabled { opacity: .5; cursor: default; }
.secondary-action {
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text);
}
.secondary-action:hover:not(:disabled) { background: var(--hover); }
.primary-action {
  border: 0;
  color: #fff;
  background: var(--primary-grad);
  transition: filter 130ms ease, transform 130ms ease;
}
.primary-action:hover:not(:disabled) { filter: brightness(1.04); }
.primary-action:active:not(:disabled) { transform: scale(.985); }
.result-state {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding-bottom: 20px;
}
.result-icon {
  width: 58px;
  height: 58px;
  border-radius: 18px;
  display: grid;
  place-items: center;
  color: var(--success);
  background: rgba(47, 189, 133, .12);
}
.result-icon.returned {
  color: var(--primary);
  background: rgba(79, 110, 247, .12);
}
.result-icon.neutral {
  color: var(--text-dim);
  background: var(--hover);
}
.result-state h1 {
  margin: 16px 0 4px;
  font-size: 19px;
  line-height: 1.25;
  font-weight: 600;
}
.result-state p {
  margin: 0;
  max-width: 340px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: var(--text-dim);
}
.result-state .retry {
  min-width: 110px;
  height: 44px;
  margin-top: 16px;
  border-radius: 9px;
  font-family: inherit;
  font-size: 12px;
}
.spin { animation: spin 800ms linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .spin { animation-duration: 1.8s; }
  .close-button,
  .primary-action { transition: none; }
  .primary-action:active:not(:disabled),
  .close-button:active:not(:disabled) { transform: none; }
}
</style>
