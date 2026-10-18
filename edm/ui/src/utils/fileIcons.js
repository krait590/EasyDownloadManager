// 扩展名 -> 文件类型图标映射（原 TaskCard 内的映射，供多处复用）
import { Film, Music, Image, FileText, Archive, AppWindow, File } from 'lucide-vue-next'

const EXT_MAP = [
  ['mp4|mkv|avi|mov|flv|wmv|webm|m4v|ts|rmvb', Film],
  ['mp3|flac|wav|aac|ogg|m4a|wma', Music],
  ['jpg|jpeg|png|gif|bmp|webp|svg|ico', Image],
  ['pdf|doc|docx|xls|xlsx|ppt|pptx|txt|md|epub', FileText],
  ['zip|rar|7z|tar|gz|bz2|xz|iso', Archive],
  ['exe|msi|apk|app|bat|cmd|dmg', AppWindow]
]

// 按扩展名返回对应图标组件（未知类型返回通用 File）
export function typeIconFor(name) {
  const n = (name || '').toLowerCase()
  const ext = n.includes('.') ? n.split('.').pop() : ''
  for (const [pattern, icon] of EXT_MAP) {
    if (pattern.split('|').includes(ext)) return icon
  }
  return File
}

// 按分类规则判定文件名所属分类：extensions 小写包含匹配，未命中归「其它」
export function categoryOf(filename, rules) {
  const n = (filename || '').toLowerCase()
  for (const r of Array.isArray(rules) ? rules : []) {
    const exts = (r.extensions || []).map(e => String(e).toLowerCase()).filter(Boolean)
    if (exts.some(ext => n.includes(ext))) return r.name
  }
  return '其它'
}

// 从 URL 提取文件名（对齐 edm/sniffer.py 的 filename_from_url）
export function filenameFromUrl(url) {
  try {
    const path = new URL(url).pathname
    const name = path.includes('/') ? path.split('/').pop() : path
    return decodeURIComponent(name || '') || 'media'
  } catch {
    return 'media'
  }
}
