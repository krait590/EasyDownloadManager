// 仅开发预览用
// 桥接封装：pywebview 桥接 + 事件总线 + dev 环境 mock

// 事件总线：Python 侧调用 window.EDM.emit(name, payload)
const listeners = new Map()
window.EDM = {
  emit(name, payload) { (listeners.get(name) || []).forEach(fn => { try { fn(payload) } catch (e) {} }) },
  on(name, fn) {
    if (!listeners.has(name)) listeners.set(name, [])
    listeners.get(name).push(fn)
    return () => { const a = listeners.get(name); const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1) }
  }
}

// API 封装：dev 环境（无 pywebview）用 mock
const hasBackend = () => !!(window.pywebview && window.pywebview.api)
const isDesktopUI = () => {
  try {
    if (window.location && window.location.protocol === 'file:') return true
    const params = new URLSearchParams((window.location && window.location.search) || '')
    return params.get('edm_desktop') === '1'
  } catch (e) {
    return false
  }
}

let backendWait = null
function waitForBackend(timeoutMs = 8000) {
  if (hasBackend()) return Promise.resolve(true)
  if (backendWait) return backendWait
  backendWait = new Promise((resolve) => {
    let timer = null
    let poll = null
    let onReady = null
    const cleanup = () => {
      if (timer) clearTimeout(timer)
      if (poll) clearInterval(poll)
      if (onReady) window.removeEventListener('pywebviewready', onReady)
    }
    const finish = () => {
      if (!hasBackend()) return
      cleanup()
      resolve(true)
    }
    onReady = finish
    window.addEventListener('pywebviewready', onReady)
    poll = setInterval(finish, 50)
    timer = setTimeout(() => {
      cleanup()
      resolve(false)
    }, timeoutMs)
  }).then((ready) => {
    if (!ready) backendWait = null
    return ready
  })
  return backendWait
}

export async function call(method, ...args) {
  if (!hasBackend()) {
    if (!isDesktopUI()) return mockCall(method, args)
    if (!(await waitForBackend())) {
      return { ok: false, error: '桌面桥接尚未就绪，请稍后重试' }
    }
  }
  return window.pywebview.api[method](...args)
}

// 最小假数据（仅开发预览用）：字段对齐后端任务 dict
const NOW = Math.floor(Date.now() / 1000)
const MOCK_TASKS = [
  { id: 't1', url: 'https://example.com/setup.zip', filename: '安装包-setup.zip', save_path: 'C:/Downloads',
    status: 'running', total_size: 104857600, downloaded: 65536000, speed: 819200, eta: 48, threads: 8,
    error: '', created_at: NOW - 100, task_type: 'direct', note: '', result_path: '' },
  { id: 't2', url: 'https://example.com/video.mp4', filename: '视频素材.mp4', save_path: 'C:/Downloads',
    status: 'paused', total_size: 209715200, downloaded: 31884288, speed: 0, eta: 0, threads: 8,
    error: '', created_at: NOW - 300, task_type: 'direct', note: '', result_path: '' },
  { id: 't3', url: 'https://example.com/docs.pdf', filename: '文档合集.pdf', save_path: 'C:/Downloads',
    status: 'queued', total_size: 5242880, downloaded: 0, speed: 0, eta: 0, threads: 8,
    error: '', created_at: NOW - 200, task_type: 'direct', note: '', result_path: '' },
  { id: 't4', url: 'https://example.com/failed.iso', filename: '镜像.iso', save_path: 'C:/Downloads',
    status: 'failed', total_size: 734003200, downloaded: 104857600, speed: 0, eta: 0, threads: 8,
    error: '连接超时（mock）', created_at: NOW - 500, task_type: 'direct', note: '', result_path: '' },
  { id: 't5', url: 'https://example.com/done.zip', filename: '已完成-压缩包.zip', save_path: 'C:/Downloads',
    status: 'completed', total_size: 104857600, downloaded: 104857600, speed: 0, eta: 0, threads: 8,
    error: '', created_at: NOW - 900, task_type: 'direct', note: '', result_path: 'C:/Downloads/已完成-压缩包.zip' }
]
const MOCK_TRASH = [
  { id: 1, filename: '旧文件-报告.pdf', total_size: 1048576, save_path: 'C:/Downloads/旧文件-报告.pdf',
    downloaded_at: NOW - 86400, source: 'browser' },
  { id: 2, filename: '旧文件-音乐.mp3', total_size: 5242880, save_path: '', downloaded_at: NOW - 172800, source: 'extension' }
]
// 与 edm/config.py DEFAULT_CONFIG 对齐的 mock 配置
const MOCK_CONFIG = {
  save_dir: 'C:/Downloads', theme: 'light', clipboard_monitor: true,
  default_threads: 8, max_concurrent: 3, global_speed_limit: 0, per_task_speed_limit: 0,
  category_auto_sort: false, categories_root: 'C:/Downloads',
  proxy: '', proxy_user: '', proxy_pass: '', user_agent: 'Mozilla/5.0 EDM/2.0',
  after_all_complete: 'none', snapshot_enabled: true, antivirus_scan: false,
  vault_enabled: false, vault_level: 'aes128', stealth_mode: false,
  sniff_enabled: true, tray_icon_hidden: false
}

function mockCall(method, args) {
  switch (method) {
    case 'list_tasks':
      return { ok: true, tasks: MOCK_TASKS }
    case 'task_detail': {
      const t = MOCK_TASKS.find(x => x.id === args[0])
      return t ? { ok: true, task: t } : { ok: false, error: '任务不存在' }
    }
    case 'stats':
      return { ok: true, total_speed: 819200, active: 1 }
    case 'config_get':
      return args[0] ? { ok: true, value: MOCK_CONFIG[args[0]] } : { ok: true, ...MOCK_CONFIG }
    case 'probe_links': {
      const list = (args[0] && args[0].urls) || []
      const items = list.map((u) => {
        if (/^magnet:/i.test(u)) {
          return { url: u, ok: true, filename: '磁力任务', type: 'bt', size: null, range_supported: false }
        }
        if (!/^https?:\/\//i.test(u)) {
          return { url: u, ok: false, error: '请输入 http(s) 或磁力链接' }
        }
        const name = (u.split('/').pop() || 'download').split('?')[0] || 'download'
        const dot = name.lastIndexOf('.')
        return { url: u, ok: true, filename: name,
                 type: dot >= 0 ? name.slice(dot + 1).toLowerCase() : '文件',
                 size: 6178189563, range_supported: true }
      })
      return { ok: true, items }
    }
    case 'disk_usage':
      return { ok: true, free: 189045000000, total: 512000000000 }
    case 'sniff_list':
      return { ok: true, items: [] }
    case 'sniff_running':
      return { ok: true, running: true, mode: 'browser-extension' }
    case 'browser_status':
      return { ok: true, status: {
        extension_id: 'glkfnenjhhebbojbmlilgdelmmndlohn', pipe_running: true,
        host_chrome: true, host_edge: true, extension_dir: 'C:/Example/EDM/extension',
        native_host: 'com.easydownloadmanager.host', version: '2.4.5',
        extension_connected: true, extension_version: '2.4.5',
        extension_browser: 'edge', extension_version_match: true,
        aria2: { available: true, version: '1.37.0', running: false },
        components: {}, rules: { default: 'ask', min_bytes: 1048576, site_rules: {}, type_rules: {} }
      } }
    case 'components_status':
      return { ok: true, components: {
        'yt-dlp': { installed: false, available_version: '2026.10.21', size: 17880111, license: 'Unlicense' },
        ffmpeg: { installed: false, available_version: '8.1.3-24-g92611900bb', size: 170541297, license: 'LGPL-2.1-or-later' }
      }, aria2: { available: true } }
    case 'update_status':
      return { ok: true, status: { current_version: '2.4.5', public_key_configured: false, installer_ready: false } }
    case 'browser_pending':
      return { ok: true, pending: [] }
    case 'browser_cancel_all':
      return { ok: true, result: { capture_ids: [], count: 0 } }
    case 'vault_status':
      return { ok: true, exists: false, mounted: false }
    case 'vault_list':
      return { ok: true, entries: [] }
    case 'chain_list':
      return { ok: true, chains: [] }
    case 'add_task':
      return { ok: true, id: 'mock-1', ids: ['mock-1'], count: 1 }
    case 'trash_list':
      return { ok: true, snapshots: MOCK_TRASH }
    case 'trash_restore':
      return { ok: true, id: 'mock-restored' }
    case 'task_properties': {
      const t = MOCK_TASKS.find(x => x.id === args[0])
      if (!t) return { ok: false, error: '任务不存在' }
      const path = t.result_path || `${t.save_path}/${t.filename}`
      return { ok: true, id: t.id, path, filename: t.filename, url: t.url,
               save_path: t.save_path, status: t.status, engine: 'internal',
               downloaded: t.downloaded, total_size: t.total_size, exists: !!t.result_path,
               size: t.downloaded, modified_at: t.created_at, created_at: t.created_at,
               started_at: t.created_at, finished_at: t.status === 'completed' ? t.created_at + 60 : 0 }
    }
    case 'open_file':
    case 'share_task':
    case 'open_folder':
    case 'move_task':
    case 'rename_task':
    case 'redownload_task':
      return { ok: true, id: args[0], path: '' }
    case 'pick_directory':
      return { ok: true, paths: ['C:/Downloads/重新下载'] }
    case 'trash_purge':
      return { ok: true, count: MOCK_TRASH.length }
    case 'trash_purge_one': {
      const i = MOCK_TRASH.findIndex(s => s.id === args[0])
      if (i >= 0) MOCK_TRASH.splice(i, 1)
      return { ok: true, id: args[0] }
    }
    case 'trash_file_exists':
      return { ok: true, exists: !!(args[0] % 2 === 1) }
    case 'config_reset':
      Object.assign(MOCK_CONFIG, { default_threads: 8, max_concurrent: 3, global_speed_limit: 0, per_task_speed_limit: 0 })
      return { ok: true, count: 1 }
    case 'open_extension_dir':
      return { ok: true, path: 'C:/Example/EDM/extension' }
    case 'open_extensions_page':
      return { ok: true, browser: args[0], url: `${args[0]}://extensions/` }
    case 'link_status':
      return { ok: true, enabled: true, running: true, deviceId: 'mock-pc', name: '我的电脑', port: 42990 }
    case 'link_devices':
      return { ok: true, devices: {
        'mock-phone': { name: '我的手机', clipboard_send: true, clipboard_receive: true,
                        file_receive_mode: 'ask', save_dir: '' }
      }, peers: [{ deviceId: 'mock-phone', name: '我的手机', os: 'android', paired: true }] }
    case 'link_pending_offers':
      return { ok: true, offers: [] }
    case 'link_pending_pairs':
      return { ok: true, pairs: [] }
    default:
      return { ok: true }
  }
}
