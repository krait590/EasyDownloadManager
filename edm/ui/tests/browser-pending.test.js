import test from 'node:test'
import assert from 'node:assert/strict'
import {
  cancelActionLabel,
  captureDecisionNotice,
  mergePendingCapture,
  reconcilePending
} from '../src/utils/browserPending.js'

const duplicate = {
  url: 'https://xmsky2-my.sharepoint.com/personal/xm_aoe_top/_layouts/15/download.aspx?e=1',
  filename: 'Release 2.8.3.zip',
  size: 2149020
}

test('duplicate capture events collapse by the underlying download', () => {
  let pending = mergePendingCapture([], {
    ...duplicate,
    capture_id: 'dl-1'
  })
  pending = mergePendingCapture(pending, {
    ...duplicate,
    size: 0,
    capture_id: 'dl-2'
  })

  assert.equal(pending.length, 1)
  assert.equal(pending[0].capture_id, 'dl-2')
})

test('server reconciliation removes expired captures and keeps real work', () => {
  const current = [
    { ...duplicate, capture_id: 'expired' },
    { ...duplicate, url: 'https://example.com/tool.exe', capture_id: 'server-1' }
  ]
  const server = [
    { ...duplicate, url: 'https://example.com/tool.exe', capture_id: 'server-1' }
  ]

  assert.deepEqual(
    reconcilePending(current, server).map(item => item.capture_id),
    ['server-1']
  )
})

test('browser uniquify filename variants collapse to the underlying URL', () => {
  const server = Array.from({ length: 100 }, (_, index) => ({
    url: 'https://download.test/WorkBuddy.exe',
    filename: index ? `WorkBuddy (${index}).exe` : 'WorkBuddy.exe',
    capture_id: `server-${index}`
  }))

  assert.deepEqual(
    reconcilePending([], server).map(item => item.capture_id),
    ['server-0']
  )
})

test('the mass return action only appears when more than one capture is pending', () => {
  assert.equal(cancelActionLabel(0), '')
  assert.equal(cancelActionLabel(1), '')
  assert.equal(cancelActionLabel(2), '全部交还')
})

test('accepting a capture does not add a second takeover notice', () => {
  const item = { filename: 'archive.zip', host: 'download.test' }

  assert.equal(captureDecisionNotice(true, item), null)
  assert.deepEqual(captureDecisionNotice(false, item), {
    title: '已交还浏览器',
    message: 'archive.zip'
  })
})
