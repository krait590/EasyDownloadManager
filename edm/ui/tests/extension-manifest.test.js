import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const extensionDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'extension')

test('browser extension declares toolbar and management icons', () => {
  const manifest = JSON.parse(readFileSync(join(extensionDir, 'manifest.json'), 'utf8'))
  const sizes = ['16', '32', '48', '128']

  const expectedKeys = [...sizes].sort()
  assert.deepEqual(Object.keys(manifest.icons || {}).sort(), expectedKeys)
  assert.deepEqual(Object.keys(manifest.action?.default_icon || {}).sort(), expectedKeys)

  for (const size of sizes) {
    assert.equal(manifest.icons[size], `icons/icon-${size}.png`)
    assert.equal(manifest.action.default_icon[size], `icons/icon-${size}.png`)
    assert.ok(statSync(join(extensionDir, manifest.icons[size])).size > 0)
  }
})
