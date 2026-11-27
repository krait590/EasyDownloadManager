<template>
  <div>
    <PageHeader title="设置" />

    <div style="padding: 0 24px 24px">
      <div class="flex gap-5 pt-3">
        <!-- 左侧锚点导航（IntersectionObserver 高亮当前 section） -->
        <nav class="shrink-0" style="width: 130px">
          <div class="flex flex-col gap-0.5">
            <button
              v-for="s in sections" :key="s.id"
              class="text-left rounded-md px-3 py-2 transition-colors"
              :style="activeSection === s.id
                ? 'font-size: 13px; color: var(--primary); background: var(--card); border: none; cursor: pointer'
                : 'font-size: 13px; color: var(--text); background: transparent; border: none; cursor: pointer'"
              @click="scrollTo(s.id)"
            >{{ s.label }}</button>
          </div>
        </nav>

        <!-- 右侧分组卡片（滚动交给外层） -->
        <div class="flex-1 min-w-0 flex flex-col gap-4 pb-4">
      <!-- 常规 -->
      <div id="sec-general" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">常规</div>
        <div class="row">
          <div class="row-label">保存目录</div>
          <div class="flex items-center gap-1.5 flex-1 min-w-0">
            <input v-model="cfg.save_dir" class="input flex-1 min-w-0" @change="save('save_dir', cfg.save_dir)" />
            <button class="browse-btn" title="浏览" @click="browse('save_dir')"><FolderOpen :size="14" /></button>
          </div>
        </div>
        <div class="row">
          <div class="row-label">主题</div>
          <select v-model="cfg.theme" class="select" @change="appStore.setTheme(cfg.theme)">
            <option value="light">浅色</option>
            <option value="dark">深色</option>
            <option value="system">跟随系统</option>
          </select>
        </div>
        <div class="row">
          <div class="row-label">剪贴板监控</div>
          <Toggle :checked="!!cfg.clipboard_monitor" @update:checked="v => save('clipboard_monitor', v)" />
        </div>
      </div>

      <!-- 下载 -->
      <div id="sec-download" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">下载</div>
        <div class="row">
          <div class="row-label">默认线程数（1-32）</div>
          <input
            :value="cfg.default_threads" type="number" min="1" max="32" class="input num"
            @change="commitNum('default_threads', $event)" @keyup.enter="commitNum('default_threads', $event)" @blur="commitNum('default_threads', $event)"
          />
          <span class="hint-saved" :class="{ visible: savedHint.default_threads }">已保存</span>
        </div>
        <div class="row">
          <div class="row-label">最大同时任务数（1-10）</div>
          <input
            :value="cfg.max_concurrent" type="number" min="1" max="10" class="input num"
            @change="commitNum('max_concurrent', $event)" @keyup.enter="commitNum('max_concurrent', $event)" @blur="commitNum('max_concurrent', $event)"
          />
          <span class="hint-saved" :class="{ visible: savedHint.max_concurrent }">已保存</span>
        </div>
        <div class="row">
          <div class="row-label">全局限速（KB/s，0 不限）</div>
          <input
            :value="cfg.global_speed_limit" type="number" min="0" class="input num"
            @change="commitNum('global_speed_limit', $event)" @keyup.enter="commitNum('global_speed_limit', $event)" @blur="commitNum('global_speed_limit', $event)"
          />
          <span class="hint-saved" :class="{ visible: savedHint.global_speed_limit }">已保存</span>
        </div>
        <div class="row">
          <div class="row-label">单任务限速（KB/s，0 不限）</div>
          <input
            :value="cfg.per_task_speed_limit" type="number" min="0" class="input num"
            @change="commitNum('per_task_speed_limit', $event)" @keyup.enter="commitNum('per_task_speed_limit', $event)" @blur="commitNum('per_task_speed_limit', $event)"
          />
          <span class="hint-saved" :class="{ visible: savedHint.per_task_speed_limit }">已保存</span>
        </div>
        <div class="row">
          <div class="row-label">按分类自动整理</div>
          <Toggle :checked="!!cfg.category_auto_sort" @update:checked="v => save('category_auto_sort', v)" />
        </div>
        <div class="row">
          <div class="row-label">分类根目录</div>
          <div class="flex items-center gap-1.5 flex-1 min-w-0">
            <input v-model="cfg.categories_root" class="input flex-1 min-w-0" @change="save('categories_root', cfg.categories_root)" />
            <button class="browse-btn" title="浏览" @click="browse('categories_root')"><FolderOpen :size="14" /></button>
          </div>
        </div>
      </div>

      <!-- 连接 -->
      <div id="sec-connection" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">连接</div>
        <div class="row">
          <div class="row-label">代理</div>
          <input v-model="cfg.proxy" class="input flex-1 min-w-0" placeholder="http://host:port 或 socks5://..." @change="save('proxy', cfg.proxy)" />
        </div>
        <div class="row">
          <div class="row-label">代理用户名</div>
          <input v-model="cfg.proxy_user" class="input flex-1 min-w-0" @change="save('proxy_user', cfg.proxy_user)" />
        </div>
        <div class="row">
          <div class="row-label">代理密码</div>
          <input v-model="cfg.proxy_pass" type="password" class="input flex-1 min-w-0" @change="save('proxy_pass', cfg.proxy_pass)" />
        </div>
        <div class="row" style="align-items: flex-start; height: auto; padding: 8px 0">
          <div class="row-label" style="padding-top: 7px">User-Agent</div>
          <textarea
            v-model="cfg.user_agent" rows="3"
            class="input flex-1 min-w-0 resize-y"
            style="height: auto; padding: 7px 10px"
            @change="save('user_agent', cfg.user_agent)"
          ></textarea>
        </div>
      </div>

      <!-- 设备互联 -->
      <div id="sec-link" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">设备互联</div>
        <div class="row">
          <div class="row-label">局域网互传</div>
          <Toggle :checked="!!cfg.link_enabled" @update:checked="onLinkEnabled" />
        </div>
        <div class="row">
          <div class="row-label">本机名称</div>
          <input v-model="cfg.link_name" class="input" style="max-width: 260px"
                 placeholder="我的电脑" @change="onLinkName" />
        </div>
        <div class="row">
          <div class="row-label">设备与传输设置</div>
          <RouterLink to="/link" class="link-open">打开设备互联页面 →</RouterLink>
        </div>
      </div>

      <!-- 通知与完成后 -->
      <div id="sec-power" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">通知与完成后</div>
        <div class="row">
          <div class="row-label flex items-center gap-1">
            <AlertTriangle v-if="cfg.after_all_complete !== 'none'" :size="13" style="color: var(--danger); flex-shrink: 0" />
            <span>全部完成后</span>
          </div>
          <select v-model="cfg.after_all_complete" class="select" @change="onAfterCompleteChange">
            <option value="none">无</option>
            <option value="shutdown">关机</option>
            <option value="sleep">睡眠</option>
            <option value="hibernate">休眠</option>
          </select>
        </div>
        <div class="row">
          <div class="row-label">下载快照</div>
          <Toggle :checked="!!cfg.snapshot_enabled" @update:checked="v => save('snapshot_enabled', v)" />
        </div>
        <div class="row">
          <div class="row-label">杀毒扫描</div>
          <Toggle :checked="!!cfg.antivirus_scan" @update:checked="v => save('antivirus_scan', v)" />
        </div>
        <div class="row">
          <div class="row-label">下载后自动解压</div>
          <Toggle :checked="!!cfg.auto_extract_archives" @update:checked="v => save('auto_extract_archives', v)" />
        </div>
        <div class="row">
          <div class="row-label">解压后删除压缩包</div>
          <Toggle :checked="!!cfg.auto_extract_delete" @update:checked="v => save('auto_extract_delete', v)" />
        </div>
      </div>

      <!-- 高级 -->
      <div id="sec-advanced" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">高级</div>
        <div class="row">
          <div class="row-label">加密空间入口</div>
          <Toggle :checked="!!cfg.vault_enabled" @update:checked="v => save('vault_enabled', v)" />
        </div>
        <div class="row">
          <div class="row-label">隐私空间入口</div>
          <div class="flex items-center gap-2 flex-1">
            <select
              :value="appStore.vaultEntryMode" class="select"
              @change="onEntryModeChange"
            >
              <option value="logo">跟随系统默认（Logo 连点唤出）</option>
              <option value="always">常驻显示</option>
              <option value="settings">仅设置页进入</option>
            </select>
            <button
              v-if="appStore.vaultEntryMode === 'settings'"
              class="rounded-md transition-colors shrink-0"
              style="padding: 6px 12px; font-size: 12px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
              @click="$router.push('/vault')"
            >进入隐私空间</button>
          </div>
        </div>
        <div class="row">
          <div class="row-label">加密等级</div>
          <select v-model="cfg.vault_level" class="select" @change="save('vault_level', cfg.vault_level)">
            <option value="xor">XOR（快速）</option>
            <option value="aes128">AES-128</option>
            <option value="aes256">AES-256</option>
          </select>
        </div>
        <div class="row">
          <div class="row-label">隐身模式</div>
          <Toggle :checked="!!cfg.stealth_mode" @update:checked="v => save('stealth_mode', v)" />
        </div>
        <div class="row">
          <div class="row-label">资源嗅探</div>
          <Toggle :checked="!!cfg.sniff_enabled" @update:checked="v => save('sniff_enabled', v)" />
        </div>
        <div class="row">
          <div class="row-label">隐藏托盘图标</div>
          <Toggle :checked="!!cfg.tray_icon_hidden" @update:checked="v => save('tray_icon_hidden', v)" />
        </div>
      </div>

      <!-- 恢复默认 -->
      <div class="flex justify-end">
        <button
          class="rounded-md transition-colors"
          style="padding: 7px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text-dim); cursor: pointer"
          @click="resetOpen = true"
        >恢复默认设置</button>
      </div>
        </div>
      </div>
    </div>

    <ConfirmDialog
      :open="afterCompleteOpen"
      title="完成后系统操作"
      body="下载全部完成后会执行该系统操作，确认开启？"
      confirm-text="确认开启"
      @confirm="confirmAfterComplete"
      @cancel="cancelAfterComplete"
    />

    <ConfirmDialog
      :open="resetOpen"
      title="恢复默认设置"
      body="所有设置将恢复为默认值，确定继续吗？"
      confirm-text="恢复默认"
      @confirm="doReset"
      @cancel="resetOpen = false"
    />
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onUnmounted } from 'vue'
import { RouterLink } from 'vue-router'
import { FolderOpen, AlertTriangle } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { useAppStore } from '../stores/app'
import Toggle from '../components/Toggle.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import PageHeader from '../components/PageHeader.vue'

const appStore = useAppStore()
const cfg = reactive({
  save_dir: '', theme: 'light', clipboard_monitor: false,
  default_threads: 8, max_concurrent: 3, global_speed_limit: 0, per_task_speed_limit: 0,
  category_auto_sort: false, categories_root: '',
  proxy: '', proxy_user: '', proxy_pass: '', user_agent: '',
  after_all_complete: 'none', snapshot_enabled: false, antivirus_scan: false,
  auto_extract_archives: false, auto_extract_delete: false,
  vault_enabled: false, vault_level: 'aes128', stealth_mode: false,
  sniff_enabled: true, sniff_port: 8765, tray_icon_hidden: false,
  link_enabled: true, link_name: ''
})

const sections = [
  { id: 'general', label: '常规' },
  { id: 'download', label: '下载' },
  { id: 'connection', label: '连接' },
  { id: 'link', label: '设备互联' },
  { id: 'power', label: '通知与完成后' },
  { id: 'advanced', label: '高级' }
]

async function onLinkEnabled(v) {
  cfg.link_enabled = v
  await call('link_set_enabled', v)
}

async function onLinkName() {
  await call('link_set_name', cfg.link_name)
}

// ---------- 保存：统一走 flashSaved（1.2s 合并），lastChange 支持撤销 ----------
let lastChange = null        // { key, oldValue }，仅对最近一次修改生效
const prev = {}              // key -> 后端当前值（用于旧值回写与去重）
const savedHint = reactive({})

function scrollTo(id) {
  const el = document.getElementById(`sec-${id}`) || null
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function undoChange() {
  if (!lastChange) return
  const { key, oldValue } = lastChange
  lastChange = null
  call('config_set', key, oldValue).then(async () => {
    prev[key] = oldValue
    await reloadCfg()
  })
}

async function save(key, value) {
  const oldValue = prev[key] !== undefined ? prev[key] : cfg[key]
  const res = await call('config_set', key, value)
  if (res && res.ok) {
    prev[key] = value
    lastChange = { key, oldValue }
    appStore.flashSaved(undoChange)
  } else {
    window.EDM.emit('notification', { title: '保存失败', message: (res && res.error) || key })
  }
}

async function reloadCfg() {
  const res = await call('config_get')
  if (res && res.ok) {
    for (const k of Object.keys(cfg)) {
      if (res[k] !== undefined) cfg[k] = res[k]
    }
  }
}

// ---------- 数字项：change / enter / blur 三处触发，去重（值未变不重复保存），失焦即存 ----------
const NUM_RANGES = {
  default_threads: [1, 32],
  max_concurrent: [1, 10],
  global_speed_limit: [0, null],
  per_task_speed_limit: [0, null],
}

function commitNum(key, evt) {
  const [min, max] = NUM_RANGES[key]
  let v = Math.round(Number(evt.target.value) || 0)
  v = max != null ? Math.min(max, Math.max(min, v)) : Math.max(min, v)
  evt.target.value = v
  cfg[key] = v
  saveNum(key, v)
}

async function saveNum(key, v) {
  if (prev[key] === v) return  // 去重：与后端当前值一致则不重复保存
  const oldValue = prev[key] !== undefined ? prev[key] : cfg[key]
  const res = await call('config_set', key, v)
  if (res && res.ok) {
    prev[key] = v
    lastChange = { key, oldValue }
    appStore.flashSaved(undoChange)
    savedHint[key] = true
    setTimeout(() => { savedHint[key] = false }, 1500)
  } else {
    window.EDM.emit('notification', { title: '保存失败', message: (res && res.error) || key })
  }
}

async function browse(key) {
  const res = await call('pick_directory')
  const dirs = (res && res.ok && res.paths) || []
  if (!dirs.length) return
  cfg[key] = dirs[0]
  save(key, dirs[0])
}

// 隐私空间入口模式切换
function onEntryModeChange(e) {
  appStore.setVaultEntryMode(e.target.value)
}

// ---------- 危险项：shutdown/sleep/hibernate 需确认，取消回退 none ----------
const afterCompleteOpen = ref(false)
let pendingAfterComplete = 'none'

function onAfterCompleteChange() {
  const v = cfg.after_all_complete
  if (v === 'shutdown' || v === 'sleep' || v === 'hibernate') {
    pendingAfterComplete = v
    afterCompleteOpen.value = true
  } else {
    save('after_all_complete', v)
  }
}

function confirmAfterComplete() {
  afterCompleteOpen.value = false
  cfg.after_all_complete = pendingAfterComplete
  save('after_all_complete', pendingAfterComplete)
}

function cancelAfterComplete() {
  afterCompleteOpen.value = false
  cfg.after_all_complete = 'none'
  save('after_all_complete', 'none')
}

// ---------- 恢复默认设置 ----------
const resetOpen = ref(false)

async function doReset() {
  resetOpen.value = false
  const res = await call('config_reset', null)
  if (res && res.ok) {
    lastChange = null
    await reloadCfg()
    window.EDM.emit('notification', { title: '已恢复默认设置' })
  } else {
    window.EDM.emit('notification', { title: '操作失败', message: (res && res.error) || 'config_reset' })
  }
}

// ---------- 锚点导航高亮：IntersectionObserver（阈值 0.2，rootMargin 预留 PageHeader 高度） ----------
const activeSection = ref('')
let observer = null

onMounted(async () => {
  const res = await call('config_get')
  if (res && res.ok) {
    for (const k of Object.keys(cfg)) {
      if (res[k] !== undefined) cfg[k] = res[k]
      prev[k] = res[k]
    }
  }
  observer = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) activeSection.value = e.target.id.replace('sec-', '')
    }
  }, { threshold: 0.2, rootMargin: '-76px 0px -55% 0px' })
  for (const s of sections) {
    const el = document.getElementById(`sec-${s.id}`)
    if (el) observer.observe(el)
  }
})

onUnmounted(() => {
  if (observer) observer.disconnect()
})
</script>

<style scoped>
.font-semibold {
  margin-bottom: 10px;
}
.link-open { font-size: 13px; color: var(--primary); text-decoration: none; }
.link-open:hover { text-decoration: underline; }
.input.num { width: 120px; }
.hint-saved {
  font-size: 12px;
  color: var(--text-dim);
  opacity: 0;
  transition: opacity .2s ease;
}
.hint-saved.visible { opacity: 1; }
.browse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  cursor: pointer;
  flex-shrink: 0;
}
.browse-btn:hover { color: var(--primary); border-color: var(--primary); }
</style>
