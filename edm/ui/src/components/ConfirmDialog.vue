<template>
  <div
    v-if="open"
    class="glass fixed inset-0 flex items-center justify-center"
    style="z-index: 60; background: rgba(0, 0, 0, .32)"
    @click.self="$emit('cancel')"
  >
    <div class="card" style="width: min(380px, calc(100vw - 24px)); padding: 20px">
      <div class="font-semibold" style="font-size: 15px">{{ title }}</div>
      <div class="mt-2" style="font-size: 13px; color: var(--text-dim); word-break: break-all">{{ body }}</div>
      <div class="flex justify-end gap-2 mt-5">
        <button
          class="rounded-md transition-colors"
          style="padding: 6px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          @click="$emit('cancel')"
        >取消</button>
        <button
          class="rounded-md"
          :style="`padding: 6px 14px; font-size: 13px; background: ${danger ? 'var(--danger)' : 'var(--primary)'}; color: #fff; border: none; cursor: pointer`"
          @click="$emit('confirm')"
        >{{ confirmText }}</button>
      </div>
    </div>
  </div>
</template>

<script setup>
defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '确认' },
  body: { type: String, default: '' },
  confirmText: { type: String, default: '确定' },
  danger: { type: Boolean, default: true }
})
defineEmits(['confirm', 'cancel'])
</script>
