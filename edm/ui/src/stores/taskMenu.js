import { defineStore } from 'pinia'

export const useTaskMenuStore = defineStore('taskMenu', {
  state: () => ({
    open: false,
    task: null,
    x: 0,
    y: 0,
    alignRight: false
  }),
  actions: {
    show(task, x, y, alignRight = false) {
      this.task = task
      this.x = Math.max(8, Number(x) || 0)
      this.y = Math.max(8, Number(y) || 0)
      this.alignRight = !!alignRight
      this.open = true
    },
    showFromElement(task, element) {
      if (!element) return
      const rect = element.getBoundingClientRect()
      this.show(task, rect.right, rect.bottom + 6, true)
    },
    close() {
      this.open = false
      this.task = null
    }
  }
})
