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

test('a browser restore batch ignores every download even when URLs match', () => {
  let fallbacks = {}
  for (let i = 0; i < 100; i += 1) {
    fallbacks = queue.markFallback(fallbacks, url, now + i)
  }

  for (let i = 0; i < 100; i += 1) {
    const claimed = queue.claimFallback(fallbacks, { url, finalUrl: url }, now + 1000 + i)
    assert.equal(claimed.owned, true)
    fallbacks = claimed.fallbacks
  }

  const next = queue.claimFallback(fallbacks, { url, finalUrl: url }, now + 2000)
  assert.equal(next.owned, false)
})

test('browser uniquify filename variants collapse before restore', () => {
  const pending = {}
  for (let i = 0; i < 130; i += 1) {
    pending[`dl-${i}`] = {
      url,
      filename: i ? `Release 2.8.3 (${i}).zip` : 'Release 2.8.3.zip',
      createdAt: now - 1000 + i
    }
  }

  assert.equal(Object.keys(queue.reconcilePending(pending, now)).length, 1)
})

test('clearing selected captures leaves unrelated browser work pending', () => {
  const pending = {
    'dl-1': { url: 'https://download.test/one.exe', filename: 'one.exe', createdAt: now },
    'dl-2': { url: 'https://download.test/two.exe', filename: 'two.exe', createdAt: now + 1 }
  }

  const remaining = queue.clearPending(pending, ['dl-1'], now + 2)

  assert.deepEqual(Object.keys(remaining), ['dl-2'])
})

test('failed browser restore keeps the capture queued for a heartbeat retry', () => {
  const pending = {
    'dl-1': { url: 'https://download.test/one.exe', filename: 'one.exe', createdAt: now },
    'dl-2': { url: 'https://download.test/two.exe', filename: 'two.exe', createdAt: now }
  }

  const failed = queue.settlePendingRestore(pending, 'dl-1', false)
  const restored = queue.settlePendingRestore(failed, 'dl-1', true)

  assert.deepEqual(Object.keys(failed), ['dl-1', 'dl-2'])
  assert.deepEqual(Object.keys(restored), ['dl-2'])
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

test('heartbeat restores browser-only pending captures when EDM no longer owns them', () => {
  const pending = {
    'dl-1': { url: 'https://download.test/one.exe', filename: 'one.exe', createdAt: now },
    'dl-2': { url: 'https://download.test/two.exe', filename: 'two.exe', createdAt: now }
  }

  assert.deepEqual(queue.stalePendingIds(pending, ['dl-1']), ['dl-2'])
  assert.deepEqual(queue.stalePendingIds(pending, ['dl-1', 'dl-2']), [])
})
