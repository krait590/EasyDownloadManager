export function describeExtensionState(status) {
  const value = status || {}
  const connected = value.extension_connected === true
  const version = String(value.extension_version || '')
  const appVersion = String(value.version || '')
  const needsReload = connected && Boolean(appVersion) && version !== appVersion
  if (needsReload) {
    return {
      label: '扩展版本过旧',
      tone: 'warn',
      needsReload: true,
      version,
      appVersion,
    }
  }
  if (connected) {
    return {
      label: '扩展已连接',
      tone: 'good',
      needsReload: false,
      version,
      appVersion,
    }
  }
  return {
    label: '扩展未连接',
    tone: 'warn',
    needsReload: false,
    version,
    appVersion,
  }
}
