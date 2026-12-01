const ACTIVE_STATUSES = new Set(['running', 'queued', 'paused'])

export function taskHasFileLocation(task) {
  return !!(task && (task.result_path || (task.save_path && task.filename)))
}

export function canRedownloadTask(task) {
  return !!(task && task.url && !ACTIVE_STATUSES.has(task.status))
}

export function buildTaskMenu(task) {
  const hasFile = taskHasFileLocation(task)
  const hasUrl = !!(task && task.url)
  const canRedownload = canRedownloadTask(task)

  return [
    {
      key: 'file',
      items: [
        { key: 'open', label: '打开', icon: 'ExternalLink', disabled: !hasFile },
        { key: 'share', label: '分享', icon: 'Share2', disabled: !hasFile },
        { key: 'open-folder', label: '打开文件夹', icon: 'FolderOpen', disabled: !hasFile }
      ]
    },
    {
      key: 'download',
      items: [
        { key: 'redownload', label: '重新下载', icon: 'RotateCcw', disabled: !canRedownload },
        {
          key: 'redownload-options',
          label: '重下选项',
          icon: 'RefreshCw',
          disabled: !hasUrl,
          children: [
            { key: 'redownload-overwrite', label: '覆盖原文件', disabled: !canRedownload },
            { key: 'redownload-as', label: '另存到…', disabled: !canRedownload }
          ]
        }
      ]
    },
    {
      key: 'copy',
      items: [
        { key: 'copy-link', label: '复制下载链接', icon: 'Link2', disabled: !hasUrl },
        {
          key: 'copy',
          label: '复制',
          icon: 'Copy',
          disabled: !hasFile,
          children: [
            { key: 'copy-name', label: '文件名', disabled: !(task && task.filename) },
            { key: 'copy-path', label: '文件路径', disabled: !hasFile }
          ]
        }
      ]
    },
    {
      key: 'organize',
      items: [
        { key: 'move', label: '移动', icon: 'MoveRight', disabled: !hasFile },
        { key: 'rename', label: '重命名', icon: 'Pencil', disabled: !hasFile },
        { key: 'properties', label: '属性', icon: 'Info', disabled: !hasFile }
      ]
    },
    {
      key: 'danger',
      items: [
        { key: 'delete', label: '删除', icon: 'Trash2', danger: true, disabled: false }
      ]
    }
  ]
}

export function findTaskMenuItem(menu, key) {
  for (const section of menu || []) {
    for (const item of section.items || []) {
      if (item.key === key) return item
      const child = (item.children || []).find(entry => entry.key === key)
      if (child) return child
    }
  }
  return null
}
