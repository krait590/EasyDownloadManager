import { defineStore } from 'pinia'
import { call } from '../api/bridge'

export const useAppStore = defineStore('app', {
  state: () => ({
    stats: { total_speed: 0, active: 0 },
    theme: 'light',
    sidebarCollapsed: localStorage.getItem('edm-sidebar-collapsed') === '1',
    saveDir: '',
    speedLimit: 0,
    pendingDropUrl: '',
    savedFlashAt: 0
  }),
  getters: {
    // 字节/秒转人类可读，如 1.5MB/s
    speedText(state) {
      const v = state.stats.total_speed
      if (!v || v <= 0) return '0 B/s'
      const units = ['B/s', 'KB/s', 'MB/s', 'GB/s', 'TB/s']
      let i = 0
      let n = v
      while (n >= 1024 && i < units.length - 1) {
        n /= 1024
        i++
      }
      const s = i === 0 ? String(n) : n.toFixed(1)
      return `${s}${units[i]}`
    }
  },
  actions: {
    // 侧边栏折叠开关（写回 localStorage，刷新后保持）
    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed
      localStorage.setItem('edm-sidebar-collapsed', this.sidebarCollapsed ? '1' : '0')
    },
    // 应用主题：config theme 为单一数据源（失败回退 localStorage 一次性兼容读取）
    async initTheme() {
      window.EDM.on('config_changed', () => this._syncThemeFromConfig())
      let saved = null
      try {
        const res = await call('config_get', 'theme')
        if (res && res.ok && res.value) saved = res.value
      } catch (e) { /* 桥接不可用时走回退 */ }
      if (!saved) saved = localStorage.getItem('edm-theme') || 'light'
      this.theme = saved
      this._applyTheme()
      this._watchSystem()
    },
    // 设置主题（light/dark/system）：立即应用 + 写入 config
    async setTheme(value) {
      this.theme = value
      this._applyTheme()
      this._watchSystem()
      await call('config_set', 'theme', value)
    },
    // 循环 light→dark→system
    async cycleTheme() {
      const order = ['light', 'dark', 'system']
      await this.setTheme(order[(order.indexOf(this.theme) + 1) % order.length])
    },
    // 设置页保存提示：1.2s 内多次调用只显示一次（kind:'saved' 轻提示，可选撤销回调）
    flashSaved(onUndo) {
      const now = Date.now()
      if (now - this.savedFlashAt < 1200) {
        // 窗口内不再弹新提示，仅替换最近一条的撤销回调（只对最近一次修改生效）
        window.EDM.emit('saved_undo_replace', { onUndo })
        return
      }
      this.savedFlashAt = now
      window.EDM.emit('notification', { kind: 'saved', title: '已保存', onUndo })
    },
    // config_changed 后重新同步主题
    async _syncThemeFromConfig() {
      try {
        const res = await call('config_get', 'theme')
        if (res && res.ok && res.value && res.value !== this.theme) {
          this.theme = res.value
          this._applyTheme()
          this._watchSystem()
        }
      } catch (e) { /* 忽略 */ }
    },
    // theme=system 时跟随系统变化，其它主题时解除监听
    _watchSystem() {
      if (this.theme === 'system' && !this._mq) {
        this._mq = window.matchMedia('(prefers-color-scheme: dark)')
        this._mqHandler = () => this._applyTheme()
        this._mq.addEventListener('change', this._mqHandler)
      }
      if (this.theme !== 'system' && this._mq) {
        this._mq.removeEventListener('change', this._mqHandler)
        this._mq = null
        this._mqHandler = null
      }
    },
    _applyTheme() {
      const dark = this.theme === 'dark' ||
        (this.theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
      document.documentElement.classList.toggle('dark', dark)
    },
    // 拉取统计（开发预览时为 mock 数据）
    async refreshStats() {
      const res = await call('stats')
      if (res && res.ok) {
        this.stats.total_speed = res.total_speed || 0
        this.stats.active = res.active || 0
      }
    }
  }
})
