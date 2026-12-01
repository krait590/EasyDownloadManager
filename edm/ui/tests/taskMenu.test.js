import test from 'node:test'
import assert from 'node:assert/strict'

import { buildTaskMenu, findTaskMenuItem } from '../src/utils/taskMenu.js'

const failedTask = {
  id: 'task-1',
  url: 'https://example.com/file.zip',
  filename: 'file.zip',
  save_path: 'C:\\Downloads',
  status: 'failed'
}

test('task menu exposes every requested file action', () => {
  const menu = buildTaskMenu(failedTask)
  const keys = menu.flatMap(section => section.items.map(item => item.key))

  assert.deepEqual(keys, [
    'open',
    'share',
    'open-folder',
    'redownload',
    'redownload-options',
    'copy-link',
    'copy',
    'move',
    'rename',
    'properties',
    'delete'
  ])
  assert.deepEqual(findTaskMenuItem(menu, 'copy').children.map(item => item.key), [
    'copy-name',
    'copy-path'
  ])
  assert.deepEqual(findTaskMenuItem(menu, 'redownload-options').children.map(item => item.key), [
    'redownload-overwrite',
    'redownload-as'
  ])
})

test('redownload is enabled for failed and completed tasks but disabled while active', () => {
  assert.equal(findTaskMenuItem(buildTaskMenu(failedTask), 'redownload').disabled, false)
  assert.equal(findTaskMenuItem(buildTaskMenu({ ...failedTask, status: 'completed' }), 'redownload').disabled, false)
  assert.equal(findTaskMenuItem(buildTaskMenu({ ...failedTask, status: 'running' }), 'redownload').disabled, true)
  assert.equal(findTaskMenuItem(buildTaskMenu({ ...failedTask, status: 'paused' }), 'redownload').disabled, true)
})

test('file actions are disabled when the task has no file location', () => {
  const menu = buildTaskMenu({ ...failedTask, filename: '', save_path: '' })
  assert.equal(findTaskMenuItem(menu, 'open').disabled, true)
  assert.equal(findTaskMenuItem(menu, 'move').disabled, true)
  assert.equal(findTaskMenuItem(menu, 'rename').disabled, true)
  assert.equal(findTaskMenuItem(menu, 'properties').disabled, true)
  assert.equal(findTaskMenuItem(menu, 'copy-link').disabled, false)
})
