export function buildStartNotification(payload = {}) {
  const count = Math.max(1, Number(payload.count) || 1)
  const filename = String(payload.filename || '').trim()
  return {
    kind: 'started',
    title: payload.paused ? '已加入下载队列' : '下载已开始',
    message: count > 1 ? `${count} 个文件` : filename
  }
}
