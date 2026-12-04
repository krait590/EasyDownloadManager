import test from 'node:test'
import assert from 'node:assert/strict'
import { describeExtensionState } from '../src/utils/browserIntegration.js'

test('integration page distinguishes a registered host from a connected extension', () => {
  const disconnected = describeExtensionState({
    host_edge: true,
    extension_connected: false,
    version: '2.4.5'
  })
  assert.equal(disconnected.label, '扩展未连接')
  assert.equal(disconnected.tone, 'warn')
  assert.equal(disconnected.needsReload, false)

  const connected = describeExtensionState({
    host_edge: true,
    extension_connected: true,
    extension_version: '2.4.5',
    version: '2.4.5'
  })
  assert.equal(connected.label, '扩展已连接')
  assert.equal(connected.tone, 'good')
  assert.equal(connected.needsReload, false)
})

test('an outdated extension is connected but needs a reload', () => {
  const state = describeExtensionState({
    extension_connected: true,
    extension_version: '2.4.4',
    version: '2.4.5'
  })

  assert.equal(state.label, '扩展版本过旧')
  assert.equal(state.tone, 'warn')
  assert.equal(state.needsReload, true)
})
