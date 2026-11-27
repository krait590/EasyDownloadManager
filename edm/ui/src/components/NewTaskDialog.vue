<template>
  <div
    v-if="open"
    class="glass fixed inset-0 z-40 flex items-center justify-center"
    style="background: rgba(0, 0, 0, .32)"
    @click.self="close"
  >
    <div
      class="card flex flex-col"
      style="width: 660px; max-width: calc(100vw - 32px); max-height: 86vh"
      tabindex="-1"
      @keydown.esc="close"
      @keydown.ctrl.enter.prevent="submit(false)"
    >
      <div class="flex items-center justify-between px-5 pt-4 pb-2 shrink-0">
        <div class="font-semibold" style="font-size: 15px">新建下载任务</div>
        <button class="icon-btn" title="关闭（Esc）" @click="close"><X :size="15" /></button>
      </div>

      <div
        v-if="error"
        class="mx-5 mb-2 rounded-md shrink-0"
        style="padding: 8px 12px; font-size: 12px; background: rgba(242, 86, 79, .1); color: var(--danger); border: 1px solid rgba(242, 86, 79, .35)"
      >{{ error }}</div>

      <div class="flex-1 overflow-y-auto px-5 pb-3">
        <!-- 链接输入 -->
        <textarea
          ref="taRef"
          v-model="text"
          class="input w-full resize-none outline-none"
          style="height: 84px; padding: 10px"
          placeholder="每行一个链接（http/https 直链或磁力链接）"
        ></textarea>

        <!-- 资源清单 -->
        <div class="mt-3 rounded-lg" style="border: 1px solid var(--border)">
          <div class="flex items-center justify-between px-3 py-2" style="font-size: 12px; border-bottom: 1px solid var(--border)">
            <label class="flex items-center gap-2 select-none" style="cursor: pointer">
              <input
                type="checkbox"
                :checked="allChecked"
                :disabled="!hasSelectable"
                style="width: 16px; height: 16px; accent-color: var(--primary)"
                @change="toggleAll($event.target.checked)"
              />
              <span>全选</span>
            </label>
            <span style="color: var(--text-dim)">
              <template v-if="parsing">解析中…</template>
              <template v-else>已选 {{ selectedCount }}/{{ rows.length }} 个文件{{ selectedCount ? '，共 ' + fmtSize(selectedSize) : '' }}</template>
            </span>
          </div>
          <div v-if="rows.length" class="px-3" style="max-height: 190px; overflow-y: auto">
            <div
              class="grid items-center"
              style="grid-template-columns: 1fr 70px 96px; gap: 8px; padding: 6px 0; font-size: 11px; color: var(--text-dim); border-bottom: 1px solid var(--border)"
            >
              <span>文件名</span><span>类型</span><span style="text-align: right">大小</span>
            </div>
            <div
              v-for="(r, i) in rows"
              :key="r.url + '#' + i"
              class="grid items-center"
              style="grid-template-columns: 1fr 70px 96px; gap: 8px; padding: 7px 0; font-size: 12px; border-bottom: 1px solid var(--border)"
            >
              <div class="flex items-center gap-2 min-w-0">
                <input
                  v-model="r.checked"
                  type="checkbox"
                  :disabled="!r.ok"
                  style="width: 15px; height: 15px; accent-color: var(--primary); flex-shrink: 0"
                />
                <File :size="14" style="flex-shrink: 0; color: var(--text-dim)" />
                <div class="min-w-0">
                  <div class="truncate" :title="r.url">{{ r.filename || r.url }}</div>
                  <div v-if="!r.ok" class="truncate" style="color: var(--danger); font-size: 11px" :title="r.error">{{ r.error }}</div>
                </div>
              </div>
              <span class="truncate" :style="{ color: r.ok ? 'var(--text-dim)' : 'var(--danger)' }">{{ r.ok ? (r.type || '文件') : '无效' }}</span>
              <span style="text-align: right; color: var(--text-dim)">{{ r.ok ? fmtSize(r.size) : '—' }}</span>
            </div>
          </div>
          <div v-else-if="!parsing" class="px-3 py-4" style="font-size: 12px; color: var(--text-dim)">粘贴链接后自动解析</div>
        </div>

        <!-- 下载到 -->
        <div class="flex items-center gap-2 mt-3">
          <FolderOpen :size="15" style="color: var(--text-dim); flex-shrink: 0" />
          <span class="shrink-0" style="font-size: 12px; color: var(--text-dim); width: 56px">下载到</span>
          <input
            v-model="savePath"
            class="input flex-1 outline-none"
            style="font-size: 12px"
            :disabled="more.to_vault"
            :placeholder="more.to_vault ? '加密存储（隐私空间）' : ''"
          />
          <span v-if="diskFree > 0" style="font-size: 11px; color: var(--text-dim); white-space: nowrap">剩余 {{ fmtSize(diskFree) }}</span>
          <button
            class="rounded-md transition-colors"
            style="padding: 6px 12px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
            :disabled="more.to_vault"
            @click="browse"
          >浏览…</button>
        </div>

        <!-- 隐私空间 -->
        <div class="flex items-center gap-2 mt-2">
          <span class="shrink-0" style="width: 56px"></span>
          <span class="flex items-center gap-1.5 shrink-0" style="font-size: 12px; color: var(--text-dim)">
            <Lock :size="14" />
            <span>存入隐私空间</span>
          </span>
          <Toggle :checked="!!more.to_vault" @update:checked="v => more.to_vault = v" />
          <span v-if="more.to_vault && !vaultMounted" style="font-size: 12px; color: var(--text-dim)">未解锁</span>
          <button v-if="more.to_vault && !vaultMounted" class="link-btn" @click="goUnlock">去解锁</button>
        </div>

        <!-- 更多选项折叠 -->
        <div
          class="flex items-center gap-1 mt-3 cursor-pointer select-none"
          style="font-size: 13px; color: var(--text-dim)"
          @click="moreOpen = !moreOpen"
        >
          <ChevronDown :size="14" :style="{ transform: moreOpen ? 'rotate(180deg)' : '', transition: 'transform .2s' }" />
          <span>更多选项</span>
        </div>
        <div v-show="moreOpen" class="flex flex-col gap-2 mt-2">
          <div class="flex items-center gap-2">
            <span class="shrink-0" style="font-size: 12px; color: var(--text-dim); width: 56px">线程数</span>
            <input v-model.number="threads" type="number" min="1" max="32" class="input outline-none" style="width: 90px" />
          </div>
          <div v-for="f in moreFields" :key="f.key" class="flex items-center gap-2">
            <span class="shrink-0" style="font-size: 12px; color: var(--text-dim); width: 56px">{{ f.label }}</span>
            <input
              v-if="f.type !== 'checkbox'"
              v-model="more[f.key]"
              class="input flex-1 outline-none"
              :placeholder="f.placeholder || ''"
            />
            <input
              v-else
              v-model="more[f.key]"
              type="checkbox"
              style="width: 16px; height: 16px; accent-color: var(--primary); cursor: pointer"
            />
          </div>
        </div>
      </div>

      <!-- 底部按钮 -->
      <div class="flex items-center gap-2 px-5 py-3 shrink-0" style="border-top: 1px solid var(--border)">
        <button
          class="rounded-md transition-colors"
          style="padding: 7px 16px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          :disabled="busy || !selectedCount"
          @click="submit(true)"
        >稍后查看</button>
        <div class="flex-1"></div>
        <button class="icon-btn" title="计划下载（展开更多选项）" @click="moreOpen = true"><Clock :size="15" /></button>
        <button
          class="btn-primary"
          style="padding: 7px 16px; font-size: 13px"
          :disabled="busy || !selectedCount"
          @click="submit(false)"
        >{{ submitting ? '提交中…' : '立即下载' }}</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { X, ChevronDown, Lock, FolderOpen, Clock, File } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { useTasksStore } from '../stores/tasks'
import Toggle from './Toggle.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  // 外部预填链接（拖拽/剪贴板提示条），非空时优先于剪贴板
  initialUrl: { type: String, default: '' }
})
const emit = defineEmits(['close'])

const router = useRouter()
const store = useTasksStore()

const taRef = ref(null)
const text = ref('')
const savePath = ref('')
const threads = ref(8)
const moreOpen = ref(false)
const error = ref('')
const submitting = ref(false)
const parsing = ref(false)
const rows = ref([])
const diskFree = ref(0)
const lastParsedText = ref('')
let parseTimer = null
let parseSeq = 0

const more = reactive({
  referer: '',
  cookie: '',
  user_agent: '',
  proxy: '',
  speed_limit: '',
  priority: 0,
  schedule_start: '',
  schedule_stop: '',
  note: '',
  expected_hash: '',
  to_vault: false
})
const moreFields = [
  { key: 'referer', label: 'Referer' },
  { key: 'cookie', label: 'Cookie' },
  { key: 'user_agent', label: 'User-Agent' },
  { key: 'proxy', label: '代理' },
  { key: 'speed_limit', label: '限速 KB/s', placeholder: '0 = 不限' },
  { key: 'priority', label: '队列优先级', placeholder: '数字越大越先下载' },
  { key: 'schedule_start', label: '计划开始', placeholder: 'YYYY-MM-DD HH:MM，留空不限' },
  { key: 'schedule_stop', label: '计划停止', placeholder: 'YYYY-MM-DD HH:MM，留空不限' },
  { key: 'note', label: '备注' },
  { key: 'expected_hash', label: '校验值', placeholder: 'sha256:… 或 md5:…' }
]

const vaultMounted = ref(true)

const urls = computed(() =>
  text.value.split('\n').map(l => l.trim()).filter(Boolean)
)
const hasSelectable = computed(() => rows.value.some(r => r.ok))
const selectedRows = computed(() => rows.value.filter(r => r.ok && r.checked))
const selectedCount = computed(() => selectedRows.value.length)
const selectedSize = computed(() => selectedRows.value.reduce((sum, r) => sum + (Number(r.size) || 0), 0))
const allChecked = computed(() => hasSelectable.value && rows.value.filter(r => r.ok).every(r => r.checked))
const busy = computed(() => submitting.value || parsing.value)

function fmtSize(n) {
  const v = Number(n)
  if (!v || v <= 0) return '未知'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let x = v
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i += 1 }
  return `${x >= 100 ? x.toFixed(0) : x.toFixed(2)} ${units[i]}`
}

function goUnlock() {
  close()
  router.push('/vault')
}

function isLink(s) {
  const t = (s || '').trim()
  if (!t || t.length >= 2000 || /\r|\n/.test(t)) return false
  return t.startsWith('magnet:') || /^https?:\/\//.test(t)
}

function toggleAll(checked) {
  for (const r of rows.value) {
    if (r.ok) r.checked = !!checked
  }
}

async function parseLinks() {
  const list = urls.value
  lastParsedText.value = text.value.trim()
  if (!list.length) {
    rows.value = []
    return
  }
  const seq = ++parseSeq
  parsing.value = true
  try {
    const res = await call('probe_links', {
      urls: list,
      proxy: more.proxy,
      user_agent: more.user_agent,
      referer: more.referer,
      cookie: more.cookie
    })
    if (seq !== parseSeq) return
    const items = (res && res.ok && Array.isArray(res.items)) ? res.items : []
    if (items.length) {
      rows.value = items.map(it => ({ ...it, checked: !!it.ok }))
    } else {
      // 后端不支持解析时的兜底：按基本格式校验生成行
      rows.value = list.map(u => {
        const ok = isLink(u)
        let filename = 'download'
        try { filename = decodeURIComponent((u.split('/').pop() || '').split('?')[0]) || 'download' } catch (e) {}
        return { url: u, ok, filename: ok ? filename : u, type: ok ? '' : '无效', size: null, checked: ok,
                 error: ok ? '' : '请输入 http(s) 或磁力链接' }
      })
    }
  } catch (e) {
    if (seq === parseSeq) error.value = '解析失败：' + ((e && e.message) || e)
  } finally {
    if (seq === parseSeq) parsing.value = false
  }
}

function scheduleParse() {
  if (parseTimer) clearTimeout(parseTimer)
  parseTimer = setTimeout(() => { parseLinks() }, 600)
}
watch(text, scheduleParse)

async function refreshDisk() {
  try {
    const res = await call('disk_usage', savePath.value || '')
    if (res && res.ok) diskFree.value = Number(res.free) || 0
  } catch (e) { /* 忽略 */ }
}

function onKeydown(e) {
  if (e.key === 'Escape' && props.open) close()
}

watch(() => props.open, async (v) => {
  if (!v) return
  error.value = ''
  text.value = ''
  rows.value = []
  lastParsedText.value = ''
  moreOpen.value = false
  more.to_vault = false
  window.addEventListener('keydown', onKeydown)
  try {
    const st = await call('vault_status')
    vaultMounted.value = !!(st && st.ok && st.mounted)
  } catch (e) { vaultMounted.value = true }
  if (!text.value) {
    if (isLink(props.initialUrl)) {
      text.value = props.initialUrl.trim()
    } else {
      try {
        const res = await call('clipboard_read')
        const clip = (res && res.ok && res.text || '').trim()
        if (isLink(clip)) text.value = clip
      } catch (e) { /* 桥接不可用时跳过 */ }
    }
  }
  const res = await call('config_get')
  if (res && res.ok) {
    savePath.value = res.save_dir || ''
    const t = parseInt(res.default_threads, 10)
    threads.value = isNaN(t) ? 8 : Math.min(32, Math.max(1, t))
  }
  refreshDisk()
  if (urls.value.length) parseLinks()
  nextTick(() => taRef.value && taRef.value.focus())
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  if (parseTimer) clearTimeout(parseTimer)
})

function close() {
  emit('close')
}

async function browse() {
  const res = await call('pick_directory')
  if (!res || !res.ok) {
    error.value = (res && res.error) || '打开目录选择器失败'
    return
  }
  if (res.paths && res.paths.length) {
    savePath.value = res.paths[0]
    refreshDisk()
  }
}

async function submit(paused) {
  if (busy.value) return
  error.value = ''
  if (!urls.value.length) {
    error.value = '请至少输入一个链接'
    return
  }
  // 文本改动后尚未重新解析：先解析再继续，保证勾选与输入一致
  if (lastParsedText.value !== text.value.trim()) {
    await parseLinks()
  }
  const picked = selectedRows.value
  if (!picked.length) {
    error.value = '请至少勾选一个资源'
    return
  }
  const th = Math.min(32, Math.max(1, parseInt(threads.value, 10) || 8))
  const common = {
    save_path: savePath.value || '',
    threads: th,
    speed_limit: parseInt(more.speed_limit, 10) || 0,
    priority: parseInt(more.priority, 10) || 0,
    schedule_start: more.schedule_start || '',
    schedule_stop: more.schedule_stop || '',
    referer: more.referer || '',
    cookie: more.cookie || '',
    user_agent: more.user_agent || '',
    proxy: more.proxy || '',
    expected_hash: more.expected_hash || '',
    to_vault: !!more.to_vault,
    note: more.note || '',
    paused: !!paused
  }
  submitting.value = true
  const res = await call('add_task', { urls: picked.map(r => r.url), ...common })
  submitting.value = false
  if (!res || !res.ok) {
    error.value = (res && res.error) || '创建任务失败'
    return
  }
  close()
  store.refresh()
}
</script>

<style scoped>
.link-btn {
  background: none;
  border: none;
  padding: 0;
  font-size: 12px;
  color: var(--primary);
  cursor: pointer;
}
</style>
