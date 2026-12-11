import test from 'node:test'
import assert from 'node:assert/strict'
import {
  buildCaptureDecision,
  normalizeCaptureScope,
  prioritizePending
} from '../src/utils/captureWindow.js'

const capture = {
  capture_id: 'cap-1',
  host: 'download.test',
  extension: 'zip',
  rule: { learn_key: 'download.test' }
}

test('capture scope accepts only the three supported choices', () => {
  assert.equal(normalizeCaptureScope('site'), 'site')
  assert.equal(normalizeCaptureScope('TYPE'), 'type')
  assert.equal(normalizeCaptureScope('all'), 'all')
  assert.equal(normalizeCaptureScope('everything'), '')
  assert.equal(normalizeCaptureScope(null), '')
})

test('site memory uses the learned site key', () => {
  assert.deepEqual(
    buildCaptureDecision(capture, { accept: true, remember: true, scope: 'site' }),
    {
      capture_id: 'cap-1',
      accept: true,
      remember: true,
      remember_scope: 'site',
      remember_key: 'download.test'
    }
  )
})

test('type memory uses the extension and all scope sends no key', () => {
  assert.equal(
    buildCaptureDecision(capture, { accept: false, remember: true, scope: 'type' }).remember_key,
    'zip'
  )
  assert.deepEqual(
    buildCaptureDecision(capture, { accept: true, remember: true, scope: 'all' }),
    {
      capture_id: 'cap-1',
      accept: true,
      remember: true,
      remember_scope: 'all',
      remember_key: ''
    }
  )
})

test('unchecked memory does not leak a scope or key', () => {
  assert.deepEqual(
    buildCaptureDecision(capture, { accept: true, remember: false, scope: 'site' }),
    {
      capture_id: 'cap-1',
      accept: true,
      remember: false,
      remember_scope: '',
      remember_key: ''
    }
  )
})

test('initial capture stays first while additional downloads queue', () => {
  const rows = [
    { capture_id: 'cap-2', filename: 'later.zip' },
    { capture_id: 'cap-1', filename: 'first.zip' }
  ]

  assert.deepEqual(
    prioritizePending(rows, 'cap-1').map(row => row.capture_id),
    ['cap-1', 'cap-2']
  )
})
