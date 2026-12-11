<template>
  <div class="fixed top-4 right-4 z-50 flex flex-col gap-2" style="width: 360px; max-width: calc(100vw - 32px)">
    <TransitionGroup name="toast-slide">
      <div
        v-for="t in toasts"
        :key="t.id"
        class="card"
        :style="t.kind === 'saved' ? 'padding: 6px 12px' : 'padding: 10px 14px'"
      >
        <!-- 轻提示（设置页保存）：小字 + 撤销 -->
        <div v-if="t.kind === 'saved'" class="flex items-center gap-2">
          <span style="font-size: 12px; color: var(--text-dim)">已保存</span>
          <div class="flex-1"></div>
          <button v-if="t.onUndo" class="undo-btn" @click="doUndo(t)">撤销</button>
        </div>
        <!-- 普通通知 -->
        <div v-else class="flex items-start gap-2">
          <Download
            v-if="t.kind === 'started'"
            :size="15"
            style="color: var(--success); margin-top: 2px; flex-shrink: 0"
          />
          <Bell v-else :size="15" style="color: var(--primary); margin-top: 2px; flex-shrink: 0" />
          <div class="min-w-0 flex-1">
            <div class="font-medium" style="font-size: 13px">{{ t.title }}</div>
            <div v-if="t.message" style="font-size: 12px; color: var(--text-dim)">{{ t.message }}</div>
          </div>
        </div>
      </div>
    </TransitionGroup>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'
import { Bell, Download } from 'lucide-vue-next'

const toasts = ref([])
let seq = 0
let off = null
let offUndo = null

function removeToast(id) {
  const i = toasts.value.findIndex(t => t.id === id)
  if (i >= 0) toasts.value.splice(i, 1)
}

function doUndo(t) {
  if (typeof t.onUndo === 'function') t.onUndo()
  removeToast(t.id)
}

onMounted(() => {
  // 全局通知：右上角滑入，4s 自动消失，最多叠 3 条
  off = window.EDM.on('notification', (payload) => {
    const p = payload || {}
    const id = ++seq
    toasts.value.push({ id, kind: p.kind || '', title: p.title || '通知', message: p.message || '', onUndo: p.onUndo })
    if (toasts.value.length > 3) toasts.value.splice(0, toasts.value.length - 3)
    setTimeout(() => removeToast(id), p.kind === 'started' ? 5000 : 4000)
  })
  // 1.2s 窗口内的重复保存：仅替换最近一条「已保存」的撤销回调，不弹新提示
  offUndo = window.EDM.on('saved_undo_replace', (payload) => {
    for (let i = toasts.value.length - 1; i >= 0; i--) {
      if (toasts.value[i].kind === 'saved') {
        toasts.value[i].onUndo = (payload && payload.onUndo)
        break
      }
    }
  })
})

onUnmounted(() => {
  if (off) off()
  if (offUndo) offUndo()
})
</script>

<style scoped>
.toast-slide-enter-active {
  transition: opacity .2s ease, transform .2s ease;
}
.toast-slide-leave-active {
  transition: opacity .16s ease, transform .16s ease;
}
.toast-slide-enter-from {
  opacity: 0;
  transform: translateX(24px);
}
.toast-slide-leave-to {
  opacity: 0;
  transform: translateX(12px);
}
.undo-btn {
  padding: 2px 8px;
  font-size: 12px;
  border-radius: 5px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--primary);
  cursor: pointer;
}
.undo-btn:hover { border-color: var(--primary); }
@media (prefers-reduced-motion: reduce) {
  .toast-slide-enter-from,
  .toast-slide-leave-to {
    transform: none;
  }
}
</style>
