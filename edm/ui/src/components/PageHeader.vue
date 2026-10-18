<template>
  <div class="page-header" :class="{ 'has-toolbar': !!$slots.toolbar }">
    <div class="flex items-center justify-between gap-3">
      <div class="min-w-0">
        <div style="font-size: 16px; font-weight: 600">{{ title }}</div>
        <div v-if="subtitle" style="font-size: 12px; color: var(--text-dim)">{{ subtitle }}</div>
      </div>
      <div class="flex items-center gap-2 shrink-0">
        <slot name="actions" />
      </div>
    </div>
    <div v-if="$slots.toolbar" class="flex items-center gap-2" style="padding: 10px 0 12px">
      <slot name="toolbar" />
    </div>
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' }
})
</script>

<style scoped>
.page-header {
  position: sticky;
  top: 0;
  z-index: 10;
  background: var(--bg);
  padding: 20px 24px 12px;
  border-bottom: 1px solid var(--border);
}
.page-header.has-toolbar {
  padding-bottom: 0;
}
</style>
