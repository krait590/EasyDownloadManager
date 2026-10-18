<template>
  <div class="fixed top-4 right-4 z-50 flex flex-col gap-2" style="width: 320px">
    <TransitionGroup name="toast-slide">
      <div
        v-for="t in toasts"
        :key="t.id"
        class="card"
        style="padding: 10px 14px"
      >
        <div class="flex items-start gap-2">
          <Bell :size="15" style="color: var(--primary); margin-top: 2px; flex-shrink: 0" />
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
import { Bell } from 'lucide-vue-next'

const toasts = ref([])
let seq = 0
let off = null

onMounted(() => {
  // 全局通知：右上角滑入，4s 自动消失，最多叠 3 条
  off = window.EDM.on('notification', (payload) => {
    const p = payload || {}
    const id = ++seq
    toasts.value.push({ id, title: p.title || '通知', message: p.message || '' })
    if (toasts.value.length > 3) toasts.value.splice(0, toasts.value.length - 3)
    setTimeout(() => {
      const i = toasts.value.findIndex(t => t.id === id)
      if (i >= 0) toasts.value.splice(i, 1)
    }, 4000)
  })
})

onUnmounted(() => {
  if (off) off()
})
</script>

<style scoped>
.toast-slide-enter-active {
  transition: all .25s ease;
}
.toast-slide-leave-active {
  transition: all .2s ease;
}
.toast-slide-enter-from {
  opacity: 0;
  transform: translateX(24px);
}
.toast-slide-leave-to {
  opacity: 0;
}
</style>
