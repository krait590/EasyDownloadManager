const SCOPES = new Set(['site', 'type', 'all'])

export function normalizeCaptureScope(value) {
  const scope = String(value || '').trim().toLowerCase()
  return SCOPES.has(scope) ? scope : ''
}

export function buildCaptureDecision(item, options = {}) {
  const capture = item || {}
  const remember = Boolean(options.remember)
  const scope = remember ? normalizeCaptureScope(options.scope) : ''
  let key = ''
  if (remember && scope === 'site') {
    const learned = capture.rule?.scope === 'site' ? capture.rule?.learn_key : ''
    key = String(learned || capture.host || '')
  } else if (remember && scope === 'type') {
    const learned = capture.rule?.scope === 'type' ? capture.rule?.learn_key : ''
    key = String(learned || capture.extension || capture.mime || '')
  }
  return {
    capture_id: String(capture.capture_id || ''),
    accept: Boolean(options.accept),
    remember,
    remember_scope: scope,
    remember_key: key
  }
}

export function prioritizePending(rows, preferredId) {
  const list = Array.isArray(rows) ? [...rows] : []
  const preferred = String(preferredId || '')
  if (!preferred) return list
  const index = list.findIndex(item => String(item?.capture_id || '') === preferred)
  if (index <= 0) return list
  const [item] = list.splice(index, 1)
  list.unshift(item)
  return list
}
