import test from 'node:test'
import assert from 'node:assert/strict'

function createWindow(protocol) {
  const win = new EventTarget()
  win.location = { protocol, search: '' }
  return win
}

async function loadBridge(caseName) {
  const url = new URL('../src/api/bridge.js', import.meta.url)
  url.searchParams.set('case', caseName)
  return import(url.href)
}

test('desktop startup waits for pywebview instead of returning mock tasks', async (t) => {
  const win = createWindow('file:')
  globalThis.window = win
  t.after(() => {
    delete globalThis.window
  })

  const bridge = await loadBridge('desktop-wait')
  const pending = bridge.call('list_tasks')
  let settled = false
  pending.then(() => {
    settled = true
  })

  await new Promise(resolve => setTimeout(resolve, 30))
  assert.equal(settled, false)

  win.pywebview = {
    api: {
      list_tasks: async () => ({ ok: true, tasks: [{ id: 'real-task' }] })
    }
  }
  win.dispatchEvent(new Event('pywebviewready'))

  const result = await pending
  assert.deepEqual(result.tasks.map(task => task.id), ['real-task'])
})

test('browser-only preview keeps using development mock data', async (t) => {
  const win = createWindow('http:')
  globalThis.window = win
  t.after(() => {
    delete globalThis.window
  })

  const bridge = await loadBridge('preview')
  const result = await bridge.call('list_tasks')

  assert.equal(result.ok, true)
  assert.equal(result.tasks[0].id, 't1')
})
