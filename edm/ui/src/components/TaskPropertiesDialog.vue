<template>
  <div
    v-if="open"
    class="glass fixed inset-0 flex items-center justify-center"
    style="z-index: 60; background: rgba(0, 0, 0, .32)"
    @click.self="$emit('close')"
  >
    <div class="card" style="width: min(520px, calc(100vw - 24px)); max-height: 78vh; padding: 20px" role="dialog" aria-modal="true">
      <div class="flex items-center justify-between gap-4">
        <div class="font-semibold truncate" style="font-size: 15px">{{ data?.filename || '文件属性' }}</div>
        <button class="icon-btn" title="关闭" @click="$emit('close')"><X :size="15" /></button>
      </div>
      <div class="mt-4 props-list">
        <div v-for="row in rows" :key="row.label" class="prop-row">
          <div class="prop-label">{{ row.label }}</div>
          <div class="prop-value" :title="row.value">{{ row.value || '-' }}</div>
        </div>
      </div>
      <div class="flex justify-end mt-5">
        <button class="btn-primary" style="padding: 6px 16px; font-size: 13px" @click="$emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import { fmtSize, fmtTime, statusMeta } from '../utils/format'

const props = defineProps({
  open: { type: Boolean, default: false },
  data: { type: Object, default: null }
})
defineEmits(['close'])

const rows = computed(() => {
  const d = props.data || {}
  return [
    { label: '状态', value: statusMeta(d.status).label },
    { label: '文件大小', value: d.size ? fmtSize(d.size) : '-' },
    { label: '已下载', value: d.total_size ? `${fmtSize(d.downloaded)} / ${fmtSize(d.total_size)}` : fmtSize(d.downloaded) },
    { label: '保存位置', value: d.path || d.save_path },
    { label: '下载引擎', value: d.engine === 'aria2' ? 'aria2' : d.engine === 'internal' ? '内置引擎' : '自动选择' },
    { label: '创建时间', value: d.created_at ? fmtTime(d.created_at) : '-' },
    { label: '修改时间', value: d.modified_at ? fmtTime(d.modified_at) : '-' },
    { label: '完成时间', value: d.finished_at ? fmtTime(d.finished_at) : '-' },
    { label: '下载链接', value: d.url }
  ]
})
</script>

<style scoped>
.props-list {
  border: 1px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
}
.prop-row {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 12px;
  padding: 9px 12px;
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}
.prop-row:last-child {
  border-bottom: none;
}
.prop-label {
  color: var(--text-dim);
}
.prop-value {
  min-width: 0;
  overflow-wrap: anywhere;
  line-height: 1.45;
}
</style>
