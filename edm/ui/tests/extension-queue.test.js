import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const queue = require('../../../extension/download-queue.js')

const now = 10_000_000
const url = 'https://xmsky2-my.sharepoint.com/personal/xm_aoe_top/_layouts/15/download.aspx?e=1'

test('stale and duplicate pending downloads are collapsed before restore', () => {
  const pending = {}
  for (let i = 0; i < 130; i += 1) {
    pending[`dl-${i}`] = {
      url,
      filename: 'Release 2.8.3.zip',
      createdAt: now - 1000 + i
    }
  }
  pending.expired = {
    url: 'https://example.com/old.zip',
    filename: 'old.zip',
    createdAt: now - queue.PENDING_TTL_MS - 1
  }

  const reconciled = queue.reconcilePending(pending, now)

  assert.equal(Object.keys(reconciled).length, 1)
  assert.ok(reconciled['dl-129'])
})

test('a restored browser download is ignored exactly once', () => {
  const fallbacks = queue.markFallback({}, url, now)
  const first = queue.claimFallback(fallbacks, { url, finalUrl: url }, now)
  const second = queue.claimFallback(first.fallbacks, { url, finalUrl: url }, now + 1)

  assert.equal(first.owned, true)
  assert.equal(second.owned, false)
})

test('an extension request uses the canonical backend capture id', () => {
  assert.equal(
    queue.canonicalCaptureId({
      action: 'confirm',
      capture_id: 'dl-1',
      capture: { capture_id: 'dl-1' }
    }, 'dl-2'),
    'dl-1'
  )
})
