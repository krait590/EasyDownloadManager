import { defineStore } from 'pinia'
import { call } from '../api/bridge'

export const useTasksStore = defineStore('tasks', {
  state: () => ({
    items: [],
    filter: 'all'
  }),
  actions: {
    // 拉取任务列表（后端按 filter 过滤）
    async refresh() {
      const res = await call('list_tasks', this.filter)
      if (res && res.ok) this.items = res.tasks || []
    },
    // 单条局部更新：task_detail 失败则从列表移除该 id
    async applyUpdate(id) {
      if (!id) return
      const res = await call('task_detail', id)
      if (res && res.ok && res.task) {
        const i = this.items.findIndex(t => t.id === id)
        if (i >= 0) this.items.splice(i, 1, res.task)
        else this.items.unshift(res.task)
      } else {
        this.removeLocal(id)
      }
    },
    removeLocal(id) {
      const i = this.items.findIndex(t => t.id === id)
      if (i >= 0) this.items.splice(i, 1)
    }
  }
})
