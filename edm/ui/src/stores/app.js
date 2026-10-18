import { defineStore } from 'pinia'
import { call } from '../api/bridge'

export const useAppStore = defineStore('app', {
  state: () => ({
    stats: { total_speed: 0, active: 0 },
    theme: 'light'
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
    // 应用主题：localStorage edm-theme（light/dark/system），App 挂载时调用
    initTheme() {
      const saved = localStorage.getItem('edm-theme') || 'light'
      this.theme = saved
      this._applyTheme()
      if (saved === 'system') {
        this._mq = window.matchMedia('(prefers-color-scheme: dark)')
        this._mqHandler = () => this._applyTheme()
        this._mq.addEventListener('change', this._mqHandler)
      }
    },
    // 循环 light→dark→system
    cycleTheme() {
      const order = ['light', 'dark', 'system']
      this.theme = order[(order.indexOf(this.theme) + 1) % order.length]
      localStorage.setItem('edm-theme', this.theme)
      if (this.theme !== 'system' && this._mq) {
        this._mq.removeEventListener('change', this._mqHandler)
        this._mq = null
        this._mqHandler = null
      }
      this._applyTheme()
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
