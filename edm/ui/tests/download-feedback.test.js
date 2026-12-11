import test from 'node:test'
import assert from 'node:assert/strict'
import { buildStartNotification } from '../src/utils/downloadFeedback.js'

test('single file start notification names the real file', () => {
  assert.deepEqual(
    buildStartNotification({ count: 1, filename: 'model.pt', source: 'browser' }),
    {
      kind: 'started',
      title: '下载已开始',
      message: 'model.pt'
    }
  )
})

test('multi-file start notification is grouped into one toast', () => {
  assert.deepEqual(
    buildStartNotification({ count: 3, filename: 'first.zip', source: 'manual' }),
    {
      kind: 'started',
      title: '下载已开始',
      message: '3 个文件'
    }
  )
})

test('paused manual tasks report a queued state', () => {
  assert.equal(
    buildStartNotification({ count: 1, filename: 'later.iso', paused: true }).title,
    '已加入下载队列'
  )
})
