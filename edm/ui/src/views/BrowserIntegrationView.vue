<template>
  <div>
    <PageHeader title="浏览器集成" subtitle="Chrome / Edge 下载接管、媒体组件与安全更新">
      <template #actions>
        <button class="action-button" :disabled="loading" @click="load(true)">
          <RefreshCw :size="14" :class="{ spinning: loading }" /> 重新检查
        </button>
      </template>
    </PageHeader>

    <div class="integration-page">
      <section class="hero card">
        <div class="hero-copy">
          <span class="eyebrow">BROWSER BRIDGE</span>
          <h2>扩展连接后，浏览器下载才会被接管</h2>
          <p>扩展通过本机命名管道连接；未连接时浏览器下载保持原样。</p>
          <div class="hero-badges">
            <span :class="['state-pill', extensionState.tone]">
              <span class="dot"></span>{{ extensionState.label }}
            </span>
            <span class="id-pill">{{ extensionVersionText }}</span>
          </div>
        </div>
        <div class="hero-side">
          <div class="host-line"><Puzzle :size="15" /><span>Chrome 宿主</span><b :class="status?.host_chrome ? 'ok' : 'bad'">{{ status?.host_chrome ? '已注册' : '未注册' }}</b></div>
          <div class="host-line"><Puzzle :size="15" /><span>Edge 宿主</span><b :class="status?.host_edge ? 'ok' : 'bad'">{{ status?.host_edge ? '已注册' : '未注册' }}</b></div>
          <div class="host-line"><Cable :size="15" /><span>扩展连接</span><b :class="extensionState.tone === 'good' ? 'ok' : 'bad'">{{ extensionState.label }}</b></div>
          <div class="host-line"><Cable :size="15" /><span>本机桥接</span><b :class="bridgeReady ? 'ok' : 'bad'">{{ bridgeReady ? '运行中' : '未就绪' }}</b></div>
        </div>
      </section>

      <section v-if="status && !status.extension_connected" class="card extension-alert">
        <div class="card-heading large">
          <Puzzle :size="17" />
          <span>扩展未连接</span>
          <span class="mini-state warn">自动接管未生效</span>
        </div>
        <p class="extension-hint">打开扩展页并加载 <code>{{ status?.extension_dir || '扩展目录' }}</code>。</p>
        <div class="card-actions">
          <button class="small-primary" @click="openExtensions('edge')"><ExternalLink :size="14" /> Edge 扩展页</button>
          <button class="outline-button" @click="openExtensions('chrome')"><ExternalLink :size="14" /> Chrome 扩展页</button>
          <button class="outline-button" @click="openExtensionDir"><FolderOpen :size="14" /> 扩展目录</button>
          <button class="outline-button" :disabled="loading" @click="load(true)"><RefreshCw :size="14" :class="{ spinning: loading }" /> 重新检查</button>
        </div>
      </section>

      <section v-else-if="status && extensionState.needsReload" class="card extension-alert">
        <div class="card-heading large">
          <Puzzle :size="17" />
          <span>扩展需要重新加载</span>
          <span class="mini-state warn">版本 {{ status?.extension_version || '未知' }}</span>
        </div>
        <p class="extension-hint">在扩展页点击“重新加载”，加载 <code>{{ status?.extension_dir || '扩展目录' }}</code>。</p>
        <div class="card-actions">
          <button class="small-primary" @click="openExtensions('edge')"><ExternalLink :size="14" /> Edge 扩展页</button>
          <button class="outline-button" @click="openExtensions('chrome')"><ExternalLink :size="14" /> Chrome 扩展页</button>
          <button class="outline-button" @click="openExtensionDir"><FolderOpen :size="14" /> 扩展目录</button>
        </div>
      </section>

      <div class="three-grid">
        <section class="card info-card">
          <div class="card-heading"><Gauge :size="17" /><span>aria2</span><span :class="['mini-state', status?.aria2?.available ? 'good' : 'warn']">{{ status?.aria2?.available ? '可用' : '缺失' }}</span></div>
          <dl>
            <dt>版本</dt><dd>{{ status?.aria2?.version || '1.37.0' }}</dd>
            <dt>许可证</dt><dd>GPL-2.0-or-later</dd>
            <dt>进程</dt><dd>{{ status?.aria2?.running ? '运行中' : '按需启动' }}</dd>
          </dl>
          <p>普通 HTTP(S)、FTP、BT 和磁力优先使用 aria2；异常时公开文件自动回退内置引擎。</p>
        </section>

        <section class="card info-card">
          <div class="card-heading"><Package :size="17" /><span>yt-dlp</span><span :class="['mini-state', components?.['yt-dlp']?.installed ? 'good' : 'warn']">{{ components?.['yt-dlp']?.installed ? '已安装' : '按需安装' }}</span></div>
          <dl>
            <dt>版本</dt><dd>{{ components?.['yt-dlp']?.version || components?.['yt-dlp']?.available_version }}</dd>
            <dt>大小</dt><dd>{{ formatBytes(components?.['yt-dlp']?.size) }}</dd>
            <dt>许可证</dt><dd>Unlicense</dd>
          </dl>
          <div class="card-actions">
            <button class="small-primary" :disabled="installing === 'yt-dlp'" @click="installComponent('yt-dlp')">{{ installing === 'yt-dlp' ? '安装中…' : '下载安装' }}</button>
          </div>
        </section>

        <section class="card info-card">
          <div class="card-heading"><Film :size="17" /><span>FFmpeg</span><span :class="['mini-state', components?.ffmpeg?.installed ? 'good' : 'warn']">{{ components?.ffmpeg?.installed ? '已安装' : '按需安装' }}</span></div>
          <dl>
            <dt>版本</dt><dd>{{ components?.ffmpeg?.version || components?.ffmpeg?.available_version }}</dd>
            <dt>大小</dt><dd>{{ formatBytes(components?.ffmpeg?.size) }}</dd>
            <dt>许可证</dt><dd>LGPL-2.1-or-later</dd>
          </dl>
          <div class="card-actions">
            <button class="small-primary" :disabled="installing === 'ffmpeg'" @click="installComponent('ffmpeg')">{{ installing === 'ffmpeg' ? '安装中…' : '下载安装' }}</button>
          </div>
        </section>
      </div>

      <section class="card">
        <div class="card-heading large"><Puzzle :size="17" /><span>在 Chrome / Edge 中加载扩展</span></div>
        <div class="install-grid">
          <ol>
            <li><b>1</b><span>打开 <code>chrome://extensions</code> 或 <code>edge://extensions</code>，启用开发者模式。</span></li>
            <li><b>2</b><span>选择“加载已解压的扩展程序”，指向下面的扩展目录。</span></li>
            <li><b>3</b><span>确认扩展 ID 为 <code>{{ extensionId }}</code>；重新加载后状态应变为“扩展已连接”。</span></li>
            <li><b>4</b><span>安装器会在当前用户注册 Chrome / Edge 的 Native Messaging 宿主。</span></li>
          </ol>
          <div class="path-panel">
            <span>扩展目录</span>
            <code>{{ status?.extension_dir || '正在读取…' }}</code>
            <button class="outline-button" @click="openExtensionDir"><FolderOpen :size="14" /> 打开目录</button>
          </div>
        </div>
      </section>

      <section class="card rules-card">
        <div class="card-heading large"><Settings2 :size="17" /><span>下载接管规则</span></div>
        <div class="rule-defaults">
          <label>默认行为
            <select v-model="defaultMode" @change="saveRules({ default: defaultMode })">
              <option value="ask">每次询问</option>
              <option value="edm">总是使用 EDM</option>
              <option value="browser">总是交给浏览器</option>
            </select>
          </label>
          <label>接管阈值
            <span class="inline-input"><input v-model.number="minMiB" type="number" min="0" max="2048" step="0.25" @change="saveThreshold" /> MiB</span>
          </label>
          <span class="rule-hint">站点规则优先于文件类型规则；已确认小于阈值的下载留给浏览器。</span>
        </div>

        <div class="rule-columns">
          <div>
            <h4>站点规则</h4>
            <div class="rule-add">
              <input v-model="newSite" placeholder="example.com 或 *.example.com" @keyup.enter="addRule('site')" />
              <select v-model="newSiteMode"><option value="edm">EDM</option><option value="browser">浏览器</option><option value="ask">询问</option></select>
              <button @click="addRule('site')"><Plus :size="13" /></button>
            </div>
            <div v-if="!siteRuleRows.length" class="rule-empty">尚无站点规则</div>
            <div v-for="[key, mode] in siteRuleRows" :key="`site-${key}`" class="rule-row">
              <code>{{ key }}</code><span>{{ modeLabel(mode) }}</span><button @click="removeRule('site', key)"><Trash2 :size="13" /></button>
            </div>
          </div>
          <div>
            <h4>文件类型规则</h4>
            <div class="rule-add">
              <input v-model="newType" placeholder="zip、mp4 或 video/mp4" @keyup.enter="addRule('type')" />
              <select v-model="newTypeMode"><option value="edm">EDM</option><option value="browser">浏览器</option><option value="ask">询问</option></select>
              <button @click="addRule('type')"><Plus :size="13" /></button>
            </div>
            <div v-if="!typeRuleRows.length" class="rule-empty">尚无文件类型规则</div>
            <div v-for="[key, mode] in typeRuleRows" :key="`type-${key}`" class="rule-row">
              <code>{{ key }}</code><span>{{ modeLabel(mode) }}</span><button @click="removeRule('type', key)"><Trash2 :size="13" /></button>
            </div>
          </div>
        </div>
      </section>

      <section class="card update-card">
        <div class="card-heading large"><ArrowUpCircle :size="17" /><span>应用更新</span><span class="mini-state good">仅接受 Ed25519 签名</span></div>
        <div class="update-grid">
          <div class="update-summary">
            <span>当前版本</span>
            <strong>{{ updateStatus?.current_version || status?.version || '2.4.5' }}</strong>
            <p v-if="!updateStatus?.public_key_configured" class="warning-box"><KeyRound :size="14" /> 在线更新已锁定：发布构建需注入 Ed25519 公钥。仍可从离线签名包更新。</p>
            <p v-else-if="updateInfo" class="update-found">发现 {{ updateInfo.version }}，安装包 {{ formatBytes(updateInfo.installer?.size) }}。</p>
            <p v-else>只允许升级，不允许降级；安装包必须同时通过签名、大小与 SHA256 校验。</p>
          </div>
          <div class="update-actions">
            <button class="outline-button" :disabled="checkingUpdate" @click="checkUpdate">{{ checkingUpdate ? '检查中…' : '检查更新' }}</button>
            <button class="outline-button" @click="importUpdate">导入离线更新包</button>
            <button v-if="updateInfo" class="small-primary" :disabled="downloadingUpdate" @click="downloadUpdate">{{ downloadingUpdate ? updateProgressText : '下载已验证更新' }}</button>
          </div>
        </div>
        <div v-if="updateStatus?.installer_ready" class="ready-update">
          <CheckCircle2 :size="16" />
          <span>已下载并校验更新安装包</span>
          <button class="small-primary" @click="installUpdateOpen = true">安装更新</button>
        </div>
        <div v-if="progress.total > 0" class="progress-track"><span :style="{ width: progressPercent + '%' }"></span></div>
      </section>

      <section class="card">
        <div class="card-heading large"><Upload :size="17" /><span>离线组件包</span></div>
        <p class="muted-copy">网络不可用时可导入独立组件 ZIP。安装前按固定版本、大小和 SHA256 复核；路径穿越、符号链接或解压后篡改都会被拒绝。</p>
        <div class="card-actions">
          <button class="outline-button" @click="importComponent"><Package :size="14" /> 导入组件包</button>
        </div>
      </section>

      <div v-if="notice.text" :class="['notice-box', notice.error ? 'error' : '']">{{ notice.text }}</div>
    </div>

    <ConfirmDialog
      :open="installUpdateOpen"
      title="安装已验证更新"
      :body="`将启动签名校验通过的 EasyDownloadManager ${updateStatus?.pending_version || ''} 安装器，并关闭当前程序。继续吗？`"
      confirm-text="安装并退出"
      @confirm="installUpdate"
      @cancel="installUpdateOpen = false"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import {
  ArrowUpCircle, Cable, CheckCircle2, ExternalLink, Film, FolderOpen, Gauge, KeyRound,
  Package, Plus, Puzzle, RefreshCw, Settings2, Trash2, Upload
} from 'lucide-vue-next'
import { call } from '../api/bridge'
import PageHeader from '../components/PageHeader.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import { describeExtensionState } from '../utils/browserIntegration'

const status = ref(null)
const components = ref({})
const rules = reactive({ default: 'ask', min_bytes: 1048576, site_rules: {}, type_rules: {} })
const loading = ref(false)
const installing = ref('')
const checkingUpdate = ref(false)
const downloadingUpdate = ref(false)
const updateInfo = ref(null)
const updateStatus = ref(null)
const installUpdateOpen = ref(false)
const progress = reactive({ done: 0, total: 0, phase: '' })
const notice = reactive({ text: '', error: false })
const defaultMode = ref('ask')
const minMiB = ref(1)
const newSite = ref('')
const newSiteMode = ref('edm')
const newType = ref('')
const newTypeMode = ref('edm')
let offProgress = null
let offChanged = null

const extensionId = computed(() => status.value?.extension_id || 'glkfnenjhhebbojbmlilgdelmmndlohn')
const bridgeReady = computed(() => Boolean(status.value?.pipe_running))
const extensionState = computed(() => {
  if (!status.value) {
    return { label: '检查中…', tone: 'warn', needsReload: false }
  }
  return describeExtensionState(status.value)
})
const extensionVersionText = computed(() => {
  if (!status.value?.extension_connected) return extensionId.value
  const version = String(status.value.extension_version || '').trim()
  return version ? `扩展 ${version}` : '扩展已连接'
})
const siteRuleRows = computed(() => Object.entries(rules.site_rules || {}))
const typeRuleRows = computed(() => Object.entries(rules.type_rules || {}))
const progressPercent = computed(() => progress.total > 0 ? Math.min(100, progress.done * 100 / progress.total) : 0)
const updateProgressText = computed(() => progress.total ? `下载中 ${progressPercent.value.toFixed(0)}%` : '下载中…')

function formatBytes(value) {
  const size = Number(value || 0)
  if (!size) return '—'
  if (size >= 1024 ** 3) return `${(size / 1024 ** 3).toFixed(1)} GiB`
  if (size >= 1024 ** 2) return `${(size / 1024 ** 2).toFixed(1)} MiB`
  return `${(size / 1024).toFixed(0)} KiB`
}

function modeLabel(mode) {
  return ({ ask: '询问', edm: 'EDM', browser: '浏览器' })[mode] || mode
}

function showNotice(text, error = false) {
  notice.text = text
  notice.error = error
}

async function load(showResult = false) {
  loading.value = true
  try {
    const [browserResponse, componentResponse, updateResponse] = await Promise.all([
      call('browser_status'), call('components_status'), call('update_status')
    ])
    if (browserResponse?.ok) {
      status.value = browserResponse.status
      Object.assign(rules, browserResponse.status?.rules || {})
      defaultMode.value = rules.default || 'ask'
      minMiB.value = Number(rules.min_bytes || 0) / 1048576
    }
    if (componentResponse?.ok) components.value = componentResponse.components || {}
    if (updateResponse?.ok) updateStatus.value = updateResponse.status
    if (showResult) showNotice('状态已刷新。')
  } catch (error) {
    showNotice(String(error.message || error), true)
  } finally {
    loading.value = false
  }
}

async function openExtensionDir() {
  const response = await call('open_extension_dir')
  if (!response?.ok) showNotice(response?.error || '无法打开扩展目录', true)
}

async function openExtensions(browser) {
  const response = await call('open_extensions_page', browser)
  if (!response?.ok) showNotice(response?.error || '无法打开扩展管理页', true)
}

async function saveRules(changes) {
  const payload = { ...changes }
  if ('site_rules' in changes) payload.site_rules = changes.site_rules
  if ('type_rules' in changes) payload.type_rules = changes.type_rules
  const response = await call('browser_rules_set', payload)
  if (!response?.ok) return showNotice(response?.error || '规则保存失败', true)
  Object.assign(rules, response.rules || {})
  defaultMode.value = rules.default
  showNotice('接管规则已保存。')
}

function saveThreshold() {
  const bytes = Math.max(0, Math.round(Number(minMiB.value || 0) * 1048576))
  saveRules({ min_bytes: bytes })
}

function addRule(scope) {
  const key = String(scope === 'site' ? newSite.value : newType.value || '').trim()
  if (!key) return showNotice('请输入站点或文件类型。', true)
  const mode = scope === 'site' ? newSiteMode.value : newTypeMode.value
  const target = scope === 'site' ? { ...(rules.site_rules || {}) } : { ...(rules.type_rules || {}) }
  target[key] = mode
  saveRules(scope === 'site' ? { site_rules: target } : { type_rules: target })
  if (scope === 'site') newSite.value = ''
  else newType.value = ''
}

function removeRule(scope, key) {
  const target = scope === 'site' ? { ...(rules.site_rules || {}) } : { ...(rules.type_rules || {}) }
  delete target[key]
  saveRules(scope === 'site' ? { site_rules: target } : { type_rules: target })
}

async function installComponent(name) {
  installing.value = name
  progress.done = 0
  progress.total = 0
  showNotice(`正在下载并校验 ${name}。下载前已固定版本与 SHA256。`)
  try {
    const response = await call('component_install', name)
    if (!response?.ok) throw new Error(response?.error || '组件安装失败')
    showNotice(`${name} 已通过校验并安装。`)
    await load()
  } catch (error) {
    showNotice(String(error.message || error), true)
  } finally {
    installing.value = ''
  }
}

async function importComponent() {
  const picked = await call('pick_files')
  const path = picked?.ok && picked.paths?.[0]
  if (!path) return
  try {
    const response = await call('component_import', path)
    if (!response?.ok) throw new Error(response?.error || '离线组件导入失败')
    showNotice('离线组件已复核并安装。')
    await load()
  } catch (error) {
    showNotice(String(error.message || error), true)
  }
}

async function checkUpdate() {
  checkingUpdate.value = true
  updateInfo.value = null
  try {
    const response = await call('update_check')
    if (!response?.ok) throw new Error(response?.error || '检查更新失败')
    updateInfo.value = response.update || null
    updateStatus.value = response.status
    if (response.update) showNotice(`发现签名有效的 ${response.update.version} 更新。`)
    else showNotice('当前安装的已是稳定通道最新版本。')
  } catch (error) {
    showNotice(`没有可用更新：${error.message || error}`, true)
  } finally {
    checkingUpdate.value = false
  }
}

async function downloadUpdate() {
  downloadingUpdate.value = true
  progress.done = 0
  progress.total = updateInfo.value?.installer?.size || 0
  try {
    const response = await call('update_download')
    if (!response?.ok) throw new Error(response?.error || '更新下载失败')
    updateStatus.value = response.status
    showNotice('更新安装包已通过大小与 SHA256 校验。')
  } catch (error) {
    showNotice(String(error.message || error), true)
  } finally {
    downloadingUpdate.value = false
  }
}

async function importUpdate() {
  const picked = await call('pick_files')
  const path = picked?.ok && picked.paths?.[0]
  if (!path) return
  try {
    const response = await call('update_import', path)
    if (!response?.ok) throw new Error(response?.error || '离线更新导入失败')
    updateStatus.value = response.status
    showNotice('离线更新包签名、版本、大小与哈希均已通过。')
  } catch (error) {
    showNotice(String(error.message || error), true)
  }
}

async function installUpdate() {
  installUpdateOpen.value = false
  try {
    const response = await call('update_install')
    if (!response?.ok) throw new Error(response?.error || '无法启动更新安装器')
    showNotice('已验证安装器已启动，请完成安装后重新打开 EDM。')
  } catch (error) {
    showNotice(String(error.message || error), true)
  }
}

onMounted(() => {
  offProgress = window.EDM.on('component_progress', payload => {
    progress.done = Number(payload?.done || 0)
    progress.total = Number(payload?.total || 0)
    progress.phase = String(payload?.phase || '')
  })
  offChanged = window.EDM.on('update_progress', payload => {
    progress.done = Number(payload?.done || 0)
    progress.total = Number(payload?.total || 0)
  })
  load().catch(() => {})
})

onUnmounted(() => {
  if (offProgress) offProgress()
  if (offChanged) offChanged()
})
</script>

<style scoped>
.integration-page { padding: 0 24px 30px; display: flex; flex-direction: column; gap: 14px; }
.action-button, .outline-button, .small-primary {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  border-radius: 8px; cursor: pointer; font-size: 12px;
}
.action-button, .outline-button { height: 32px; padding: 0 12px; color: var(--text); background: var(--card); border: 1px solid var(--border); }
.small-primary { min-height: 31px; padding: 0 12px; color: #fff; background: var(--primary); border: none; }
button:disabled { opacity: .55; cursor: default; }
.spinning { animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px; }
.extension-alert {
  border-color: rgba(226, 155, 49, .26);
  background: color-mix(in srgb, #e29b31 6%, var(--card));
}
.extension-hint { margin: 10px 0 0; font-size: 11px; line-height: 1.65; color: var(--text-dim); }
.extension-hint code { word-break: break-all; }
.extension-alert .card-actions { flex-wrap: wrap; }
.hero { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 24px; background: linear-gradient(130deg, color-mix(in srgb, var(--primary) 11%, var(--card)), var(--card) 54%); }
.eyebrow { color: var(--primary); font-size: 10px; font-weight: 700; letter-spacing: 1.4px; }
.hero h2 { margin: 7px 0 7px; font-size: 19px; line-height: 1.35; }
.hero p { margin: 0; max-width: 680px; font-size: 12px; line-height: 1.7; color: var(--text-dim); }
.hero-badges { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.state-pill, .id-pill { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 5px 9px; font-size: 10px; }
.state-pill.good { color: var(--success); background: rgba(47, 189, 133, .1); }
.state-pill.warn { color: #e29b31; background: rgba(226, 155, 49, .11); }
.dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.id-pill { color: var(--text-dim); background: var(--hover); font-family: Consolas, monospace; }
.hero-side { display: flex; flex-direction: column; justify-content: center; gap: 7px; }
.host-line { display: grid; grid-template-columns: 18px 1fr auto; align-items: center; gap: 7px; padding: 8px 10px; border-radius: 9px; background: rgba(127, 127, 127, .06); font-size: 11px; color: var(--text-dim); }
.host-line b { font-size: 10px; font-weight: 550; }
.ok { color: var(--success); }
.bad { color: var(--danger); }
.three-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.info-card dl { display: grid; grid-template-columns: 72px 1fr; gap: 5px 10px; margin: 13px 0 8px; font-size: 11px; }
.info-card dt { color: var(--text-dim); }
.info-card dd { margin: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.info-card p { margin: 10px 0 0; font-size: 10px; line-height: 1.6; color: var(--text-dim); }
.card-heading { display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600; }
.card-heading.large { font-size: 14px; }
.card-heading svg { color: var(--primary); }
.mini-state { margin-left: auto; border-radius: 999px; padding: 3px 7px; font-size: 9px; font-weight: 500; }
.mini-state.good { color: var(--success); background: rgba(47, 189, 133, .1); }
.mini-state.warn { color: #d89b34; background: rgba(216, 155, 52, .1); }
.card-actions { display: flex; gap: 8px; margin-top: 12px; }
.install-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(280px, 420px); gap: 24px; margin-top: 15px; }
.install-grid ol { list-style: none; padding: 0; margin: 0; display: grid; gap: 9px; }
.install-grid li { display: grid; grid-template-columns: 23px 1fr; align-items: flex-start; gap: 8px; font-size: 11px; line-height: 1.65; color: var(--text-dim); }
.install-grid li b { width: 21px; height: 21px; display: grid; place-items: center; border-radius: 6px; color: var(--primary); background: rgba(79, 110, 247, .1); font-size: 10px; }
code { font-family: Consolas, monospace; font-size: 10px; color: var(--text); background: var(--hover); border-radius: 5px; padding: 2px 5px; }
.path-panel { display: flex; flex-direction: column; gap: 8px; padding: 12px; border: 1px solid var(--border); border-radius: 10px; background: var(--hover); }
.path-panel > span { font-size: 10px; color: var(--text-dim); }
.path-panel code { white-space: normal; word-break: break-all; line-height: 1.5; }
.path-panel .outline-button { align-self: flex-start; }
.rule-defaults { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; margin-top: 14px; padding: 11px; border-radius: 9px; background: var(--hover); font-size: 11px; }
.rule-defaults label { display: flex; align-items: center; gap: 7px; color: var(--text-dim); }
.rule-defaults select, .rule-add select, .rule-add input, .inline-input input { height: 30px; border: 1px solid var(--border); border-radius: 7px; background: var(--card); color: var(--text); padding: 0 8px; font-size: 11px; }
.inline-input { display: flex; align-items: center; gap: 5px; color: var(--text); }
.inline-input input { width: 65px; }
.rule-hint { margin-left: auto; max-width: 330px; color: var(--text-dim); line-height: 1.5; }
.rule-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; margin-top: 16px; }
.rule-columns h4 { margin: 0 0 8px; font-size: 12px; }
.rule-add { display: grid; grid-template-columns: minmax(0, 1fr) 82px 31px; gap: 6px; }
.rule-add button, .rule-row button { display: grid; place-items: center; border: 1px solid var(--border); border-radius: 7px; background: var(--card); color: var(--text-dim); cursor: pointer; }
.rule-row { display: grid; grid-template-columns: 1fr 62px 28px; align-items: center; gap: 7px; min-height: 31px; padding: 0 3px 0 8px; margin-top: 5px; border-radius: 7px; background: var(--hover); font-size: 10px; }
.rule-row code { background: none; overflow: hidden; text-overflow: ellipsis; }
.rule-row span { color: var(--text-dim); }
.rule-empty { padding: 13px; margin-top: 7px; border: 1px dashed var(--border); border-radius: 8px; text-align: center; font-size: 10px; color: var(--text-dim); }
.update-grid { display: grid; grid-template-columns: 1fr auto; gap: 20px; align-items: center; margin-top: 14px; }
.update-summary { display: flex; flex-direction: column; gap: 3px; }
.update-summary > span { font-size: 10px; color: var(--text-dim); }
.update-summary > strong { font-size: 19px; }
.update-summary p { margin: 4px 0 0; font-size: 10px; line-height: 1.6; color: var(--text-dim); }
.warning-box { display: flex; gap: 6px; color: #d89b34 !important; }
.update-found { color: var(--success) !important; }
.update-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 7px; }
.ready-update { display: flex; align-items: center; gap: 8px; margin-top: 13px; padding: 9px 11px; border-radius: 9px; background: rgba(47, 189, 133, .08); color: var(--success); font-size: 11px; }
.ready-update .small-primary { margin-left: auto; }
.progress-track { height: 4px; margin-top: 11px; overflow: hidden; border-radius: 999px; background: var(--hover); }
.progress-track span { display: block; height: 100%; background: var(--primary-grad); transition: width .2s ease; }
.muted-copy { margin: 10px 0 0; font-size: 11px; line-height: 1.65; color: var(--text-dim); }
.notice-box { padding: 10px 12px; border: 1px solid rgba(47, 189, 133, .25); border-radius: 9px; color: var(--success); background: rgba(47, 189, 133, .07); font-size: 11px; }
.notice-box.error { border-color: rgba(242, 86, 79, .25); color: var(--danger); background: rgba(242, 86, 79, .07); }
@media (max-width: 1050px) {
  .hero, .three-grid, .install-grid, .rule-columns { grid-template-columns: 1fr; }
  .update-grid { grid-template-columns: 1fr; }
  .update-actions { justify-content: flex-start; }
  .rule-hint { margin-left: 0; }
}
</style>
