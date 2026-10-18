// 格式化与状态元信息工具

// B/KB/MB/GB/TB，一位小数；0/undefined 显示「-」
export function fmtSize(bytes) {
  if (!bytes || bytes <= 0) return '-'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let n = bytes
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024
    i++
  }
  return `${n.toFixed(1)} ${units[i]}`
}

// 字节/秒，输出如 1.5 MB/s；0/undefined 显示「-」
export function fmtSpeed(bps) {
  if (!bps || bps <= 0) return '-'
  const units = ['B/s', 'KB/s', 'MB/s', 'GB/s', 'TB/s']
  let i = 0
  let n = bps
  while (n >= 1024 && i < units.length - 1) {
    n /= 1024
    i++
  }
  return `${n.toFixed(1)} ${units[i]}`
}

// 剩余时间：<60s「xx 秒」/「x 分 xx 秒」/ >1h「x 小时+」；0/undefined 显示「-」
export function fmtEta(sec) {
  if (!sec || sec <= 0) return '-'
  if (sec >= 3600) return `${Math.floor(sec / 3600)} 小时+`
  if (sec >= 60) {
    const m = Math.floor(sec / 60)
    const s = Math.floor(sec % 60)
    return `${m} 分 ${s} 秒`
  }
  return `${Math.floor(sec)} 秒`
}

// YYYY-MM-DD HH:mm
export function fmtTime(ts) {
  if (!ts) return '-'
  const d = new Date(ts * 1000)
  if (isNaN(d.getTime())) return '-'
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

const _STATUS = {
  queued: { label: '排队中', colorClass: 'st-amber' },
  running: { label: '下载中', colorClass: 'st-primary' },
  paused: { label: '已暂停', colorClass: 'st-dim' },
  completed: { label: '已完成', colorClass: 'st-success' },
  failed: { label: '失败', colorClass: 'st-danger' },
  cancelled: { label: '已取消', colorClass: 'st-dim' },
  mirroring: { label: '镜像抓取', colorClass: 'st-amber' },
  scraping: { label: '解析中', colorClass: 'st-amber' }
}

// 返回 {label, colorClass}
export function statusMeta(status) {
  return _STATUS[status] || { label: status || '未知', colorClass: 'st-dim' }
}
