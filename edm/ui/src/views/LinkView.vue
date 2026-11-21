<template>
  <div>
    <PageHeader title="设备互联" />

    <div style="padding: 0 24px 24px" class="flex flex-col gap-4 pt-3">
      <!-- 待接收文件 -->
      <div v-if="offers.length" class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">手机发来的文件</div>
        <div v-for="o in offers" :key="o.transferId" class="row" style="align-items: flex-start">
          <div class="flex-1 min-w-0">
            <div style="font-size: 13px">{{ deviceName(o.peerId) }} 发来 {{ o.files.length }} 个文件（{{ fmtSize(o.totalSize) }}）</div>
            <div style="font-size: 12px; color: var(--text-dim); word-break: break-all">
              {{ o.files.map(f => f.name).join('、') }}
            </div>
          </div>
          <div class="flex items-center gap-2">
            <button class="btn-primary" @click="acceptOffer(o)">保存</button>
            <button class="btn-ghost" @click="rejectOffer(o)">拒绝</button>
          </div>
        </div>
      </div>

      <!-- 本机状态 -->
      <div class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">本机</div>
        <div class="row">
          <div class="row-label">设备互联</div>
          <Toggle :checked="status.enabled" @update:checked="setEnabled" />
        </div>
        <div class="row">
          <div class="row-label">本机名称</div>
          <input v-model="localName" class="input" style="max-width: 260px"
                 @change="saveName" placeholder="我的电脑" />
        </div>
        <div class="row">
          <div class="row-label">发送剪贴板</div>
          <button class="btn-ghost flex items-center gap-1.5" @click="sendClipboard">
            <ClipboardCopy :size="14" /> 把刚复制的内容发到手机
          </button>
        </div>
        <div class="row">
          <div class="row-label">发送文件</div>
          <button class="btn-ghost flex items-center gap-1.5" @click="pickAndSend">
            <Send :size="14" /> 选择文件发送到手机
          </button>
        </div>
      </div>

      <!-- 已配对设备 -->
      <div class="card" style="padding: 18px 20px">
        <div class="font-semibold" style="font-size: 14px">我的设备</div>
        <div v-if="!pairedList.length" style="font-size: 13px; color: var(--text-dim); padding: 8px 0">
          还没有连接过的设备。在手机上打开 AdmDownloader 的「设备互联」，找到这台电脑点连接即可。
        </div>
        <div v-for="d in pairedList" :key="d.device_id" style="border-top: 1px solid var(--border); padding: 12px 0">
          <div class="flex items-center gap-2">
            <Smartphone :size="16" style="color: var(--primary)" />
            <span style="font-size: 13px; font-weight: 500">{{ d.name }}</span>
            <span class="dot" :style="online(d.device_id) ? 'background:#22c55e' : 'background:var(--text-dim)'"></span>
            <span style="font-size: 12px; color: var(--text-dim)">{{ online(d.device_id) ? '在线' : '离线' }}</span>
            <div class="flex-1"></div>
            <button class="btn-ghost" style="font-size: 12px" @click="removeDevice(d)">断开连接</button>
          </div>
          <div class="row">
            <div class="row-label">复制内容自动发给它</div>
            <Toggle :checked="d.clipboard_send" @update:checked="v => setPolicy(d, 'clipboard_send', v)" />
          </div>
          <div class="row">
            <div class="row-label">接收它复制的内容</div>
            <Toggle :checked="d.clipboard_receive" @update:checked="v => setPolicy(d, 'clipboard_receive', v)" />
          </div>
          <div class="row">
            <div class="row-label">它发来的文件</div>
            <select class="select" :value="d.file_receive_mode"
                    @change="e => setPolicy(d, 'file_receive_mode', e.target.value)">
              <option value="ask">先问我</option>
              <option value="auto">直接保存</option>
              <option value="off">拒收</option>
            </select>
          </div>
          <div class="row" v-if="d.file_receive_mode !== 'off'">
            <div class="row-label">保存位置</div>
            <div class="flex items-center gap-1.5 flex-1 min-w-0">
              <input class="input flex-1 min-w-0" :value="d.save_dir" placeholder="默认：下载目录/ADM"
                     @change="e => setPolicy(d, 'save_dir', e.target.value)" />
              <button class="browse-btn" title="浏览" @click="browseDir(d)"><FolderOpen :size="14" /></button>
            </div>
          </div>
        </div>
      </div>

      <!-- 附近设备 -->
      <div class="card" style="padding: 18px 20px">
        <div class="flex items-center">
          <div class="font-semibold" style="font-size: 14px">附近的设备</div>
          <div class="flex-1"></div>
          <button class="btn-ghost" style="font-size: 12px" @click="refresh">刷新</button>
        </div>
        <div v-if="!unpairedPeers.length" style="font-size: 13px; color: var(--text-dim); padding: 8px 0">
          暂未发现新设备。请确认手机和电脑连着同一个 Wi-Fi，且手机上的互联开关已打开。
        </div>
        <div v-for="p in unpairedPeers" :key="p.deviceId" class="row">
          <div class="flex items-center gap-2 flex-1">
            <Smartphone :size="16" />
            <span style="font-size: 13px">{{ p.name }}</span>
          </div>
          <button class="btn-primary" :disabled="pairing === p.deviceId" @click="pair(p)">
            {{ pairing === p.deviceId ? '等待对方允许…' : '连接' }}
          </button>
        </div>
      </div>
    </div>

    <!-- 配对请求弹窗 -->
    <div v-if="pairRequest" class="modal-mask">
      <div class="card modal-box" style="padding: 24px">
        <div class="font-semibold" style="font-size: 15px">「{{ pairRequest.name }}」想连接这台电脑</div>
        <div style="font-size: 13px; color: var(--text-dim); margin-top: 8px">
          核对对方屏幕上显示的验证码：
        </div>
        <div style="font-size: 28px; letter-spacing: 6px; font-weight: 600; text-align: center; margin: 12px 0">
          {{ pairRequest.pin }}
        </div>
        <div class="flex gap-2 justify-end">
          <button class="btn-ghost" @click="respondPair(false)">拒绝</button>
          <button class="btn-primary" @click="respondPair(true)">允许连接</button>
        </div>
      </div>
    </div>

    <!-- 右键发送：选设备 -->
    <div v-if="sendtoPaths.length" class="modal-mask">
      <div class="card modal-box" style="padding: 24px">
        <div class="font-semibold" style="font-size: 15px">发送 {{ sendtoPaths.length }} 个文件到…</div>
        <div class="flex flex-col gap-2" style="margin-top: 12px">
          <button v-for="d in pairedList" :key="d.device_id" class="btn-ghost"
                  @click="sendTo(d.device_id)">{{ d.name }}</button>
          <button class="btn-ghost" @click="sendtoPaths = []">取消</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { Smartphone, FolderOpen, Send, ClipboardCopy } from 'lucide-vue-next'
import PageHeader from '../components/PageHeader.vue'
import Toggle from '../components/Toggle.vue'
import { call } from '../api/bridge'

const status = ref({ enabled: true, running: false, name: '', port: null })
const localName = ref('')
const devices = ref({})
const peers = ref([])
const offers = ref([])
const pairRequest = ref(null)
const pairing = ref('')
const sendtoPaths = ref([])
const offs = []

const pairedList = computed(() =>
  Object.entries(devices.value).map(([id, d]) => ({ device_id: id, ...d })))
const unpairedPeers = computed(() => peers.value.filter(p => !p.paired))

function online(id) { return peers.value.some(p => p.deviceId === id) }
function deviceName(id) { return (devices.value[id] || {}).name || '手机' }
function fmtSize(n) {
  if (!n) return '0 B'
  const u = ['B', 'KB', 'MB', 'GB']; let i = 0
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++ }
  return n.toFixed(i ? 1 : 0) + ' ' + u[i]
}

async function refresh() {
  const [s, d, o] = await Promise.all([
    call('link_status'), call('link_devices'), call('link_pending_offers')
  ])
  if (s && s.ok) { status.value = s; if (!localName.value) localName.value = s.name || '' }
  if (d && d.ok) { devices.value = d.devices || {}; peers.value = d.peers || [] }
  if (o && o.ok) offers.value = o.offers || []
  const pr = await call('link_pending_pairs')
  if (pr && pr.ok && pr.pairs.length && !pairRequest.value) pairRequest.value = pr.pairs[0]
}

async function setEnabled(v) {
  await call('link_set_enabled', v)
  refresh()
}
async function saveName() {
  await call('link_set_name', localName.value)
  refresh()
}
async function setPolicy(d, key, value) {
  d[key] = value
  await call('link_set_policy', d.device_id, { [key]: value })
}
async function browseDir(d) {
  const res = await call('pick_directory')
  if (res && res.ok && res.paths && res.paths.length) setPolicy(d, 'save_dir', res.paths[0])
}
async function removeDevice(d) {
  await call('link_remove_device', d.device_id)
  refresh()
}
async function pair(p) {
  pairing.value = p.deviceId
  const res = await call('link_pair_start', p.deviceId)
  pairing.value = ''
  if (res && res.ok) {
    window.EDM.emit('notification', { title: '连接成功', message: p.name + ' 已加入我的设备' })
  } else {
    window.EDM.emit('notification', { title: '连接失败', message: (res && res.error) || '对方未允许' })
  }
  refresh()
}
async function respondPair(allow) {
  if (pairRequest.value) await call('link_pair_respond', pairRequest.value.reqId, allow)
  pairRequest.value = null
  refresh()
}
async function acceptOffer(o) {
  await call('link_respond_offer', o.transferId, true, '')
  refresh()
}
async function rejectOffer(o) {
  await call('link_respond_offer', o.transferId, false, '')
  refresh()
}
async function sendClipboard() {
  const res = await call('link_send_clipboard')
  window.EDM.emit('notification', res && res.ok
    ? { title: '已发送', message: '剪贴板内容已推送到手机' }
    : { title: '发送失败', message: (res && res.error) || '' })
}
async function pickAndSend() {
  const res = await call('link_pick_and_send', '')
  if (res && !res.ok) window.EDM.emit('notification', { title: '发送失败', message: res.error || '' })
}
async function sendTo(deviceId) {
  const paths = sendtoPaths.value
  sendtoPaths.value = []
  const res = await call('link_send_files', paths, deviceId)
  window.EDM.emit('notification', res && res.ok
    ? { title: '已发送', message: '等待对方确认保存' }
    : { title: '发送失败', message: (res && res.error) || '' })
}

onMounted(() => {
  refresh()
  for (const ev of ['link_devices_changed', 'link_peers_changed', 'link_offers_changed', 'link_pairs_changed']) {
    offs.push(window.EDM.on(ev, refresh))
  }
  offs.push(window.EDM.on('link_pair_request', entry => { pairRequest.value = entry }))
  offs.push(window.EDM.on('link_offer', () => refresh()))
  offs.push(window.EDM.on('link_sendto_request', data => { sendtoPaths.value = data.paths || [] }))
  offs.push(window.EDM.on('link_clipboard_received', data => {
    window.EDM.emit('notification', { title: '收到剪贴板', message: deviceName(data.origin) + ' 复制的内容已可粘贴' })
  }))
})
onUnmounted(() => offs.forEach(off => off && off()))
</script>

<style scoped>
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.modal-mask {
  position: fixed; inset: 0; background: rgba(0,0,0,.45);
  display: flex; align-items: center; justify-content: center; z-index: 60;
}
.modal-box { width: 380px; max-width: calc(100vw - 48px); }
.btn-primary {
  background: var(--primary); color: #fff; border: none; border-radius: 6px;
  padding: 6px 14px; font-size: 13px; cursor: pointer;
}
.btn-primary:disabled { opacity: .6; cursor: default; }
.btn-ghost {
  background: transparent; color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 6px 14px; font-size: 13px; cursor: pointer;
}
.row { display: flex; align-items: center; gap: 12px; padding: 8px 0; }
.row-label { width: 150px; font-size: 13px; color: var(--text-dim); flex-shrink: 0; }
.input, .select {
  background: var(--bg); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 5px 10px; font-size: 13px;
}
.browse-btn {
  background: transparent; border: 1px solid var(--border); border-radius: 6px;
  color: var(--text); padding: 6px 8px; cursor: pointer;
}
</style>
