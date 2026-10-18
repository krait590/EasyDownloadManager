<template>
  <div
    v-if="open"
    class="glass fixed inset-0 z-40 flex items-center justify-center"
    style="background: rgba(0, 0, 0, .32)"
    @click.self="close"
  >
    <div
      class="card flex flex-col"
      style="width: 560px; max-height: 80vh"
      tabindex="-1"
      @keydown.esc="close"
      @keydown.ctrl.enter.prevent="submit"
    >
      <div class="flex items-center justify-between px-5 pt-4 pb-2 shrink-0">
        <div class="font-semibold" style="font-size: 15px">新建下载任务</div>
        <button class="act-btn" title="关闭（Esc）" @click="close"><X :size="15" /></button>
      </div>

      <!-- 错误红条 -->
      <div
        v-if="error"
        class="mx-5 mb-2 rounded-md shrink-0"
        style="padding: 8px 12px; font-size: 12px; background: rgba(242, 86, 79, .1); color: var(--danger); border: 1px solid rgba(242, 86, 79, .35)"
      >{{ error }}</div>

      <div class="flex-1 overflow-y-auto px-5 pb-4">
        <!-- 链接输入 -->
        <textarea
          ref="taRef"
          v-model="text"
          class="w-full rounded-md outline-none resize-y"
          style="height: 110px; padding: 10px; font-size: 13px; font-family: inherit; background: transparent; border: 1px solid var(--border); color: var(--text)"
          placeholder="每行一个链接（Ctrl+Enter 提交，Esc 关闭）"
        ></textarea>
        <!-- 识别标签 chips -->
        <div v-if="typeChips.length" class="flex flex-wrap gap-1.5 mt-2">
          <span
            v-for="c in typeChips" :key="c"
            class="rounded-full"
            style="padding: 2px 10px; font-size: 11px; background: rgba(79, 110, 247, .1); color: var(--primary)"
          >{{ c }}</span>
        </div>

        <!-- 常用项 -->
        <div class="flex items-center gap-2 mt-4">
          <span class="shrink-0" style="font-size: 12px; color: var(--text-dim); width: 64px">保存目录</span>
          <input
            v-model="savePath"
            class="flex-1 rounded-md outline-none"
            style="padding: 6px 10px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text)"
          />
          <button
            class="rounded-md transition-colors"
            style="padding: 6px 12px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
            @click="browse"
          >浏览…</button>
        </div>
        <div class="flex items-center gap-2 mt-2">
          <span class="shrink-0" style="font-size: 12px; color: var(--text-dim); width: 64px">线程数</span>
          <input
            v-model.number="threads"
            type="number" min="1" max="32"
            class="rounded-md outline-none"
            style="width: 90px; padding: 6px 10px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text)"
          />
        </div>

        <!-- 更多选项折叠 -->
        <div
          class="flex items-center gap-1 mt-4 cursor-pointer select-none"
          style="font-size: 13px; color: var(--text-dim)"
          @click="moreOpen = !moreOpen"
        >
          <ChevronDown :size="14" :style="{ transform: moreOpen ? 'rotate(180deg)' : '', transition: 'transform .2s' }" />
          <span>更多选项</span>
        </div>
        <div v-show="moreOpen" class="flex flex-col gap-2 mt-2">
          <div v-for="f in moreFields" :key="f.key" class="flex items-center gap-2">
            <span class="shrink-0" style="font-size: 12px; color: var(--text-dim); width: 64px">{{ f.label }}</span>
            <input
              v-if="f.type !== 'checkbox'"
              v-model="more[f.key]"
              class="flex-1 rounded-md outline-none"
              style="padding: 6px 10px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text)"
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
      <div class="flex justify-end gap-2 px-5 py-3 shrink-0" style="border-top: 1px solid var(--border)">
        <button
          class="rounded-md transition-colors"
          style="padding: 7px 16px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          @click="close"
        >取消</button>
        <button
          class="btn-primary"
          style="padding: 7px 16px; font-size: 13px"
          :disabled="submitting"
          @click="submit"
        >{{ submitting ? '提交中…' : '开始下载' }}</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onUnmounted } from 'vue'
import { X, ChevronDown } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { useTasksStore } from '../stores/tasks'

const props = defineProps({
  open: { type: Boolean, default: false }
})
const emit = defineEmits(['close'])

const store = useTasksStore()
const taRef = ref(null)
const text = ref('')
const savePath = ref('')
const threads = ref(8)
const moreOpen = ref(false)
const error = ref('')
const submitting = ref(false)

const more = reactive({
  referer: '',
  cookie: '',
  user_agent: '',
  proxy: '',
  speed_limit: '',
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
  { key: 'note', label: '备注' },
  { key: 'expected_hash', label: '校验值', placeholder: 'sha256:… 或 md5:…' },
  { key: 'to_vault', label: '存入加密空间', type: 'checkbox' }
]

// URL 类型识别
function detectType(url) {
  const u = (url || '').trim().toLowerCase()
  if (!u) return null
  if (u.startsWith('magnet:?')) return '磁力链接'
  if (u.endsWith('.torrent')) return 'BT 种子'
  if (u.endsWith('.m3u8') || u.includes('.m3u8?')) return 'HLS (m3u8)'
  if (/^(www\.)?(youtube\.com|youtu\.be|bilibili\.com)\//.test(u.replace(/^https?:\/\//, '')) &&
      /(video|watch|BV|av)/i.test(url)) return '视频站'
  if (/^https?:\/\//.test(u)) return '直链'
  return null
}

const urls = computed(() =>
  text.value.split('\n').map(l => l.trim()).filter(Boolean)
)
const typeChips = computed(() => {
  const set = new Set()
  for (const u of urls.value) {
    const t = detectType(u)
    if (t) set.add(t)
  }
  return [...set]
})

// 打开时加载默认配置；Esc 全局兜底关闭
function onKeydown(e) {
  if (e.key === 'Escape' && props.open) close()
}
watch(() => props.open, async (v) => {
  if (!v) return
  error.value = ''
  text.value = ''
  moreOpen.value = false
  window.addEventListener('keydown', onKeydown)
  const res = await call('config_get')
  if (res && res.ok) {
    savePath.value = res.save_dir || ''
    const t = parseInt(res.default_threads, 10)
    threads.value = isNaN(t) ? 8 : Math.min(32, Math.max(1, t))
  }
  nextTick(() => taRef.value && taRef.value.focus())
})
onUnmounted(() => window.removeEventListener('keydown', onKeydown))

function close() {
  emit('close')
}

async function browse() {
  const res = await call('pick_directory')
  if (!res || !res.ok) {
    error.value = (res && res.error) || '打开目录选择器失败'
    return
  }
  if (res.paths && res.paths.length) savePath.value = res.paths[0]
}

async function submit() {
  if (submitting.value) return
  error.value = ''
  if (!urls.value.length) {
    error.value = '请至少输入一个链接'
    return
  }
  const th = Math.min(32, Math.max(1, parseInt(threads.value, 10) || 8))
  const common = {
    save_path: savePath.value || '',
    threads: th,
    speed_limit: parseInt(more.speed_limit, 10) || 0,
    referer: more.referer || '',
    cookie: more.cookie || '',
    user_agent: more.user_agent || '',
    proxy: more.proxy || '',
    expected_hash: more.expected_hash || '',
    to_vault: !!more.to_vault,
    note: more.note || ''
  }
  submitting.value = true
  const res = await call('add_task', { urls: urls.value, ...common })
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
