<template>
  <div class="p-5 flex h-full gap-5">
    <!-- 左侧锚点导航 -->
    <nav class="shrink-0" style="width: 130px">
      <div class="sticky top-0 flex flex-col gap-0.5">
        <button
          v-for="s in sections" :key="s.id"
          class="text-left rounded-md px-3 py-2 transition-colors"
          style="font-size: 13px; color: var(--text); background: transparent; border: none; cursor: pointer"
          @click="scrollTo(s.id)"
        >{{ s.label }}</button>
      </div>
    </nav>

    <!-- 右侧分组卡片 -->
    <div class="flex-1 overflow-y-auto min-w-0 flex flex-col gap-4 pb-4">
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
          <select v-model="cfg.theme" class="select" @change="onTheme">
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
            @change="saveNum('default_threads', $event, 1, 32)"
          />
        </div>
        <div class="row">
          <div class="row-label">最大同时任务数（1-10）</div>
          <input
            :value="cfg.max_concurrent" type="number" min="1" max="10" class="input num"
            @change="saveNum('max_concurrent', $event, 1, 10)"
          />
        </div>
        <div class="row">
          <div class="row-label">全局限速（KB/s，0 不限）</div>
          <input :value="cfg.global_speed_limit" type="number" min="0" class="input num" @change="saveInt('global_speed_limit', $event)" />
        </div>
        <div class="row">
          <div class="row-label">单任务限速（KB/s，0 不限）</div>
          <input :value="cfg.per_task_speed_limit" type="number" min="0" class="input num" @change="saveInt('per_task_speed_limit', $event)" />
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
        <div class="row" style="align-items: flex-start">
          <div class="row-label" style="padding-top: 7px">User-Agent</div>
          <textarea
            v-model="cfg.user_agent" rows="3"
            class="flex-1 min-w-0 rounded-md outline-none resize-y"
            style="padding: 7px 10px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); font-family: inherit"
            @change="save('user_agent', cfg.user_agent)"
          ></textarea>
        </div>
      </div>

      <!-- 通知与完成后 -->
      <div id="sec-power" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">通知与完成后</div>
        <div class="row">
          <div class="row-label">全部完成后</div>
          <select v-model="cfg.after_all_complete" class="select" @change="save('after_all_complete', cfg.after_all_complete)">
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
      </div>

      <!-- 高级 -->
      <div id="sec-advanced" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">高级</div>
        <div class="row">
          <div class="row-label">加密空间入口</div>
          <Toggle :checked="!!cfg.vault_enabled" @update:checked="v => save('vault_enabled', v)" />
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
          <div class="row-label">嗅探端口</div>
          <input :value="cfg.sniff_port" type="number" min="1" max="65535" class="input num" @change="saveInt('sniff_port', $event)" />
        </div>
        <div class="row">
          <div class="row-label">隐藏托盘图标</div>
          <Toggle :checked="!!cfg.tray_icon_hidden" @update:checked="v => save('tray_icon_hidden', v)" />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, onMounted } from 'vue'
import { FolderOpen } from 'lucide-vue-next'
import { call } from '../api/bridge'
import { useAppStore } from '../stores/app'
import Toggle from '../components/Toggle.vue'

const appStore = useAppStore()
const cfg = reactive({
  save_dir: '', theme: 'light', clipboard_monitor: false,
  default_threads: 8, max_concurrent: 3, global_speed_limit: 0, per_task_speed_limit: 0,
  category_auto_sort: false, categories_root: '',
  proxy: '', proxy_user: '', proxy_pass: '', user_agent: '',
  after_all_complete: 'none', snapshot_enabled: false, antivirus_scan: false,
  vault_enabled: false, vault_level: 'aes128', stealth_mode: false,
  sniff_enabled: true, sniff_port: 8765, tray_icon_hidden: false
})

const sections = [
  { id: 'general', label: '常规' },
  { id: 'download', label: '下载' },
  { id: 'connection', label: '连接' },
  { id: 'power', label: '通知与完成后' },
  { id: 'advanced', label: '高级' }
]

function scrollTo(id) {
  const el = document.getElementById(`sec-${id}`) || null
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function save(key, value) {
  const res = await call('config_set', key, value)
  if (res && res.ok) {
    window.EDM.emit('notification', { title: '已保存' })
  } else {
    window.EDM.emit('notification', { title: '保存失败', message: (res && res.error) || key })
  }
}

function saveInt(key, evt) {
  const v = Math.max(0, Math.round(Number(evt.target.value) || 0))
  evt.target.value = v
  cfg[key] = v
  save(key, v)
}

function saveNum(key, evt, min, max) {
  let v = Math.round(Number(evt.target.value) || 0)
  v = Math.min(max, Math.max(min, v))
  evt.target.value = v
  cfg[key] = v
  save(key, v)
}

async function browse(key) {
  const res = await call('pick_directory')
  const dirs = (res && res.ok && res.paths) || []
  if (!dirs.length) return
  cfg[key] = dirs[0]
  save(key, dirs[0])
}

// 主题：同步 config + 前端 store + localStorage
function onTheme() {
  const v = cfg.theme
  save('theme', v)
  appStore.theme = v
  localStorage.setItem('edm-theme', v)
  if (v === 'system' && !appStore._mq) {
    appStore._mq = window.matchMedia('(prefers-color-scheme: dark)')
    appStore._mqHandler = () => appStore._applyTheme()
    appStore._mq.addEventListener('change', appStore._mqHandler)
  }
  if (v !== 'system' && appStore._mq) {
    appStore._mq.removeEventListener('change', appStore._mqHandler)
    appStore._mq = null
    appStore._mqHandler = null
  }
  appStore._applyTheme()
}

onMounted(async () => {
  const res = await call('config_get')
  if (res && res.ok) {
    for (const k of Object.keys(cfg)) {
      if (res[k] !== undefined) cfg[k] = res[k]
    }
  }
})
</script>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 14px;
}
.row-label {
  width: 160px;
  flex-shrink: 0;
  font-size: 13px;
  color: var(--text-dim);
}
.input {
  padding: 7px 10px;
  font-size: 13px;
  background: transparent;
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 6px;
  outline: none;
}
.input.num { width: 120px; }
.select {
  padding: 7px 10px;
  font-size: 13px;
  background: var(--card);
  border: 1px solid var(--border);
  color: var(--text);
  border-radius: 6px;
  outline: none;
  cursor: pointer;
}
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
