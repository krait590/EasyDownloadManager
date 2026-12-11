function normalizedUrl(value) {
  try {
    const url = new URL(String(value || ''))
    url.hash = ''
    return url.href
  } catch {
    return String(value || '').trim()
  }
}

function stableFilename(value) {
  return String(value || '')
    .trim()
    .toLowerCase()
    .replace(/(?: \(\d+\))+(?=\.[^.]+$|$)/, '')
}

function captureIdentity(item) {
  const filename = stableFilename(item && item.filename)
  return `${normalizedUrl(item && item.url)}\n${filename}`
}

export function mergePendingCapture(current, capture) {
  if (!capture || !capture.capture_id) return current
  const identity = captureIdentity(capture)
  const index = current.findIndex(item =>
    item.capture_id === capture.capture_id || captureIdentity(item) === identity
  )
  if (index < 0) return [...current, capture]
  const next = [...current]
  next[index] = capture
  return next
}

export function reconcilePending(current, serverPending) {
  const rows = Array.isArray(serverPending) ? serverPending : []
  const seen = new Set()
  return rows.filter(item => {
    if (!item || !item.capture_id) return false
    const identity = captureIdentity(item)
    if (seen.has(identity)) return false
    seen.add(identity)
    return true
  })
}

export function cancelActionLabel(count) {
  const total = Number(count || 0)
  return total > 1 ? '全部交还' : ''
}

export function captureDecisionNotice(accept, item = {}) {
  if (accept) return null
  return {
    title: '已交还浏览器',
    message: item.filename || item.host || ''
  }
}
