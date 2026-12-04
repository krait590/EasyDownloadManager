import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const policy = require('../../../extension/capture-policy.js')

const now = Date.parse('2026-12-04T08:30:00.000Z')

test('restored downloads that started long ago do not trigger a passive capture', () => {
  assert.equal(policy.isFreshDownload({
    startTime: new Date(now - 60_000).toISOString()
  }, now), false)
})

test('a download that just started is eligible for capture', () => {
  assert.equal(policy.isFreshDownload({
    startTime: new Date(now - 1_000).toISOString()
  }, now), true)
})

test('missing start time does not block a live browser download', () => {
  assert.equal(policy.isFreshDownload({}, now), true)
})
