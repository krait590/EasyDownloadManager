<template>
  <div
    v-if="open"
    class="glass fixed inset-0 flex items-center justify-center"
    style="z-index: 60; background: rgba(0, 0, 0, .32)"
    @click.self="cancel"
  >
    <div class="card" style="width: min(460px, calc(100vw - 24px)); padding: 20px" role="dialog" aria-modal="true">
      <div class="font-semibold" style="font-size: 15px">{{ title }}</div>
      <label class="block mt-4" style="font-size: 13px; font-weight: 500">{{ label }}</label>
      <input
        ref="inputRef"
        v-model="draft"
        class="input w-full outline-none mt-2"
        :placeholder="placeholder"
        @keydown.enter.prevent="submit"
        @keydown.esc.prevent="cancel"
      />
      <div v-if="error" class="mt-2" style="font-size: 12px; color: var(--danger)">{{ error }}</div>
      <div class="flex justify-end gap-2 mt-5">
        <button
          class="rounded-md"
          style="padding: 6px 14px; font-size: 13px; background: transparent; border: 1px solid var(--border); color: var(--text); cursor: pointer"
          @click="cancel"
        >取消</button>
        <button
          class="btn-primary"
          style="padding: 6px 14px; font-size: 13px"
          :disabled="!draft.trim()"
          @click="submit"
        >{{ confirmText }}</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '编辑' },
  label: { type: String, default: '' },
  value: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  confirmText: { type: String, default: '确定' },
  error: { type: String, default: '' }
})
const emit = defineEmits(['confirm', 'cancel'])

const draft = ref('')
const inputRef = ref(null)

watch(() => props.open, async (open) => {
  if (!open) return
  draft.value = props.value
  await nextTick()
  if (inputRef.value) {
    inputRef.value.focus()
    inputRef.value.select()
  }
})

function submit() {
  const value = draft.value.trim()
  if (value) emit('confirm', value)
}

function cancel() {
  emit('cancel')
}
</script>
