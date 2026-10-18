<template>
  <div
    v-if="open"
    class="glass fixed inset-0 z-40 flex items-center justify-center"
    style="background: rgba(0, 0, 0, .32)"
    @click.self="$emit('close')"
  >
    <div class="card flex flex-col" style="width: 560px; max-height: 86vh; padding: 20px">
      <div class="font-semibold" style="font-size: 15px">{{ isEdit ? '编辑动作链' : '新建动作链' }}</div>

      <div class="flex-1 overflow-y-auto mt-3 pr-1">
        <!-- 名称 / 触发时机 -->
        <div class="flex items-center gap-3">
          <label class="shrink-0" style="width: 72px; font-size: 13px; color: var(--text-dim)">名称</label>
          <input
            v-model="name"
            class="flex-1 rounded-md outline-none"
            style="padding: 7px 10px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text)"
            placeholder="动作链名称"
          />
        </div>
        <div class="flex items-center gap-3 mt-2">
          <label class="shrink-0" style="width: 72px; font-size: 13px; color: var(--text-dim)">触发时机</label>
          <select
            v-model="trigger"
            class="flex-1 rounded-md outline-none"
            style="padding: 7px 10px; font-size: 13px; background: var(--card); border: 1px solid var(--border); color: var(--text); cursor: pointer"
          >
            <option value="download_complete">下载完成时</option>
          </select>
        </div>

        <!-- 条件列表 -->
        <div class="flex items-center justify-between mt-4 mb-1.5">
          <div style="font-size: 13px; font-weight: 600">条件（全部满足才执行）</div>
          <button class="add-btn" @click="addCondition"><Plus :size="14" /> 添加条件</button>
        </div>
        <div v-for="(c, i) in conditions" :key="i" class="flex items-center gap-2 mb-1.5">
          <select
            v-model="c.type"
            class="rounded-md outline-none"
            style="width: 110px; padding: 6px 8px; font-size: 12px; background: var(--card); border: 1px solid var(--border); color: var(--text); cursor: pointer"
          >
            <option v-for="o in condTypeOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
          </select>
          <input
            v-model="c.value"
            class="flex-1 rounded-md outline-none"
            style="padding: 6px 10px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text)"
            :placeholder="condPlaceholder(c.type)"
          />
          <button class="del-btn" title="删除条件" @click="conditions.splice(i, 1)"><X :size="14" /></button>
        </div>
        <div v-if="conditions.length === 0" style="font-size: 12px; color: var(--text-dim)">无条件 = 对所有文件生效</div>

        <!-- 动作列表 -->
        <div class="flex items-center justify-between mt-4 mb-1.5">
          <div style="font-size: 13px; font-weight: 600">动作（依次执行）</div>
          <button class="add-btn" @click="addAction"><Plus :size="14" /> 添加动作</button>
        </div>
        <div v-for="(a, i) in actions" :key="i" class="flex items-center gap-2 mb-1.5">
          <select
            v-model="a.type"
            class="rounded-md outline-none"
            style="width: 110px; padding: 6px 8px; font-size: 12px; background: var(--card); border: 1px solid var(--border); color: var(--text); cursor: pointer"
          >
            <option v-for="o in actionTypeOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
          </select>
          <template v-if="a.type === 'move' || a.type === 'copy'">
            <input
              v-model="a.target"
              class="flex-1 rounded-md outline-none"
              style="padding: 6px 10px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text)"
              placeholder="目标目录"
            />
            <button class="del-btn" title="浏览" @click="browseTarget(a)"><FolderOpen :size="14" /></button>
          </template>
          <template v-else-if="a.type === 'run'">
            <input
              v-model="a.target"
              class="flex-1 rounded-md outline-none"
              style="padding: 6px 10px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text)"
              placeholder="命令行，如 python C:/a.py --opt"
            />
            <span style="width: 26px"></span>
          </template>
          <template v-else>
            <div class="flex-1" style="font-size: 12px; color: var(--text-dim)">删除已完成的文件</div>
            <span style="width: 26px"></span>
          </template>
          <button class="del-btn" title="删除动作" @click="actions.splice(i, 1)"><X :size="14" /></button>
        </div>
        <div v-if="actions.length === 0" style="font-size: 12px; color: var(--danger)">至少需要一个动作</div>

        <div v-if="error" class="mt-2" style="font-size: 12px; color: var(--danger)">{{ error }}</div>
      </div>

      <div class="flex justify-end gap-2 mt-4">
        <button
          class="rounded-md transition-colors"
          style="padding: 6px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          @click="$emit('close')"
        >取消</button>
        <button
          class="rounded-md"
          style="padding: 6px 14px; font-size: 13px; background: var(--primary); color: #fff; border: none; cursor: pointer"
          @click="save"
        >保存</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch, computed } from 'vue'
import { Plus, X, FolderOpen } from 'lucide-vue-next'
import { call } from '../api/bridge'

const props = defineProps({
  open: { type: Boolean, default: false },
  // 传入则为编辑，null 为新建
  chain: { type: Object, default: null }
})
const emit = defineEmits(['close', 'saved'])

const isEdit = computed(() => !!props.chain)
const name = ref('')
const trigger = ref('download_complete')
const conditions = ref([])   // [{type, value}]
const actions = ref([])      // [{type, target, _raw?}]
const error = ref('')

// 条件/动作类型选项（卡片指定）；历史数据中引擎已有的类型动态追加，避免编辑时丢数据
const BASE_COND = [
  { value: 'file_extension', label: '扩展名' },
  { value: 'file_size', label: '大小' },
  { value: 'category', label: '分类' }
]
const BASE_ACTION = [
  { value: 'move', label: '移动到' },
  { value: 'copy', label: '复制到' },
  { value: 'run', label: '执行命令' },
  { value: 'delete', label: '删除' }
]
const condTypeOptions = computed(() => {
  const extra = [...new Set(conditions.value.map(c => c.type).filter(t => !BASE_COND.some(o => o.value === t) && t !== 'size_range'))]
  return [...BASE_COND, ...extra.map(t => ({ value: t, label: t }))]
})
const actionTypeOptions = computed(() => {
  const base = BASE_ACTION.map(o => o.value)
  // 引擎原生类型 run_script 显示为 run 选项；其余未知类型原样追加
  const extra = [...new Set(actions.value
    .map(a => (a.type === 'run_script' ? 'run' : a.type))
    .filter(t => !base.includes(t)))]
  return [...BASE_ACTION, ...extra.map(t => ({ value: t, label: t }))]
})

function condPlaceholder(type) {
  if (type === 'file_extension') return '扩展名逗号分隔，如 .zip,.rar'
  if (type === 'file_size') return '大小，如 >100MB、<50MB、10MB-1GB'
  return '分类名，如 视频'
}

function addCondition() {
  conditions.value.push({ type: 'file_extension', value: '' })
}
function addAction() {
  actions.value.push({ type: 'move', target: '' })
}

async function browseTarget(a) {
  const res = await call('pick_directory')
  const dirs = (res && res.ok && res.paths) || []
  if (dirs.length) a.target = dirs[0]
}

// ---------- 组装（字段名以 edm/actionchain.py evaluate_conditions/run_actions 为准） ----------
const UNITS = { B: 1, KB: 1024, MB: 1024 ** 2, GB: 1024 ** 3 }

function parseSize(text) {
  const m = String(text || '').trim().match(/^([\d.]+)\s*(B|KB|MB|GB)?$/i)
  if (!m) return 0
  return Math.round(parseFloat(m[1]) * (UNITS[(m[2] || 'MB').toUpperCase()] ?? 1))
}

function buildCondition(c) {
  const v = (c.value || '').trim()
  if (c.type === 'file_extension') {
    // 源码：match 为扩展名列表（小写比较）
    return { type: 'file_extension', match: v.split(/[，,]/).map(s => s.trim()).filter(Boolean) }
  }
  if (c.type === 'file_size') {
    // 源码：size_range 使用 min/max（字节）
    const range = v.match(/^([^<>]+?)\s*-\s*(.+)$/)
    if (v.startsWith('>')) return { type: 'size_range', min: parseSize(v.slice(1)), max: 0 }
    if (v.startsWith('<')) return { type: 'size_range', min: 0, max: parseSize(v.slice(1)) }
    if (range) return { type: 'size_range', min: parseSize(range[1]), max: parseSize(range[2]) }
    return { type: 'size_range', min: parseSize(v), max: 0 }
  }
  if (c.type === 'category') {
    return { type: 'category', value: v }
  }
  return c._raw || { type: c.type, value: v }
}

function buildAction(a) {
  if (a.type === 'move' || a.type === 'copy') {
    // 源码：move 使用 destination
    return { type: a.type, destination: (a.target || '').trim() }
  }
  if (a.type === 'run') {
    // 源码：run_script 使用 path + args
    const parts = (a.target || '').trim().split(/\s+/).filter(Boolean)
    return { type: 'run_script', path: parts[0] || '', args: parts.slice(1).join(' ') }
  }
  if (a.type === 'delete') {
    return { type: 'delete' }
  }
  return a._raw || { type: a.type }
}

// ---------- 回填（编辑时把源码字段还原为表单） ----------
function sizeToText(min, max) {
  const fmt = (n) => {
    if (n >= 1024 ** 3) return `${+(n / 1024 ** 3).toFixed(2)}GB`
    if (n >= 1024 ** 2) return `${+(n / 1024 ** 2).toFixed(2)}MB`
    if (n >= 1024) return `${+(n / 1024).toFixed(2)}KB`
    return `${n}B`
  }
  if (min > 0 && max > 0) return `${fmt(min)}-${fmt(max)}`
  if (min > 0) return `>${fmt(min)}`
  if (max > 0) return `<${fmt(max)}`
  return ''
}

function prefill() {
  if (!props.chain) {
    name.value = ''
    trigger.value = 'download_complete'
    conditions.value = []
    actions.value = []
    error.value = ''
    return
  }
  name.value = props.chain.name || ''
  trigger.value = props.chain.trigger || 'download_complete'
  conditions.value = (props.chain.conditions || []).map(c => {
    if (c.type === 'file_extension') return { type: 'file_extension', value: (c.match || []).join(','), _raw: c }
    if (c.type === 'size_range') return { type: 'file_size', value: sizeToText(c.min || 0, c.max || 0), _raw: c }
    if (c.type === 'category') return { type: 'category', value: c.value || '', _raw: c }
    return { type: c.type, value: c.value || '', _raw: c }
  })
  actions.value = (props.chain.actions || []).map(a => {
    if (a.type === 'move' || a.type === 'copy') return { type: a.type, target: a.destination || '', _raw: a }
    if (a.type === 'run_script') return { type: 'run', target: [a.path, a.args].filter(Boolean).join(' '), _raw: a }
    if (a.type === 'delete') return { type: 'delete', target: '', _raw: a }
    return { type: a.type, target: '', _raw: a }
  })
  error.value = ''
}

watch(() => [props.open, props.chain], ([o]) => {
  if (o) prefill()
})

async function save() {
  error.value = ''
  if (!name.value.trim()) { error.value = '请输入名称'; return }
  if (actions.value.length === 0) { error.value = '至少需要一个动作'; return }
  const chain = {
    id: props.chain ? props.chain.id : undefined,
    name: name.value.trim(),
    trigger: trigger.value,
    conditions: conditions.value.map(buildCondition),
    actions: actions.value.map(buildAction)
  }
  const res = await call('chain_save', chain)
  if (res && res.ok) {
    emit('saved')
    emit('close')
  } else {
    error.value = (res && res.error) || '保存失败'
  }
}
</script>

<style scoped>
.add-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  cursor: pointer;
}
.add-btn:hover { color: var(--primary); border-color: var(--primary); }
.del-btn {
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
  flex-shrink: 0;
}
.del-btn:hover { color: var(--danger); border-color: var(--danger); }
</style>
