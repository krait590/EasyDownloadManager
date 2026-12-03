import test from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const windowState = require('../../../extension/window-state.js')

test('background-only browser processes do not permit passive capture', () => {
  assert.equal(windowState.hasVisibleNormalWindow([]), false)
  assert.equal(windowState.hasVisibleNormalWindow([
    { id: 1, state: 'minimized' },
    { id: 2, state: 'minimized' }
  ]), false)
})

test('an open or maximized normal browser window permits passive capture', () => {
  assert.equal(windowState.hasVisibleNormalWindow([{ id: 1, state: 'normal' }]), true)
  assert.equal(windowState.hasVisibleNormalWindow([{ id: 1, state: 'maximized' }]), true)
})
