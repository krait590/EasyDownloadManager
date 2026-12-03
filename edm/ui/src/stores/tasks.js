import { defineStore } from 'pinia'
import { call } from '../api/bridge'

export const useTasksStore = defineStore('tasks', {
  state: () => ({
    items: [],
    filter: 'all',
    selectedIds: [],
    loaded: false
  }),
  getters: {
    selectedCount(state) {
      return state.selectedIds.length
    }
  },
  actions: {
    // 拉取任务列表（后端按 filter 过滤）
    async refresh() {
      const res = await call('list_tasks', this.filter)
      if (res && res.ok) {
        this.items = res.tasks || []
        this.loaded = true
      }
      // 清理已不存在任务的选择
      const ids = new Set(this.items.map(t => t.id))
      this.selectedIds = this.selectedIds.filter(id => ids.has(id))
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
      this.selectedIds = this.selectedIds.filter(x => x !== id)
    },
    toggleSelect(id) {
      const i = this.selectedIds.indexOf(id)
      if (i >= 0) this.selectedIds.splice(i, 1)
      else this.selectedIds.push(id)
    },
    clearSelection() {
      this.selectedIds = []
    },
    // 全选当前可见任务（ids 为视图传入的可见任务 id 列表）
    selectAll(ids) {
      this.selectedIds = [...(ids || this.items.map(t => t.id))]
    }
  }
})
