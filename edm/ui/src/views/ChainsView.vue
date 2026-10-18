<template>
  <div class="p-5 flex flex-col h-full">
    <!-- 顶部工具行 -->
    <div class="flex items-center gap-2">
      <button class="btn-primary flex items-center gap-1.5" style="padding: 7px 14px; font-size: 13px" @click="editing = null; editorOpen = true">
        <Plus :size="15" />
        <span>新建动作链</span>
      </button>
    </div>

    <!-- 动作链列表 -->
    <div class="flex flex-col gap-2 mt-4 flex-1">
      <div v-for="c in chains" :key="c.id" class="card relative" style="padding: 14px 16px">
        <div class="flex items-center gap-2">
          <Workflow :size="16" style="color: var(--primary); flex-shrink: 0" />
          <div class="font-medium min-w-0 truncate" style="font-size: 14px">{{ c.name }}</div>
          <span class="trigger-badge">{{ triggerLabel(c.trigger) }}</span>
          <div class="actions absolute flex items-center gap-1">
            <button class="act-btn" title="编辑" @click="openEdit(c)"><Pencil :size="15" /></button>
            <button class="act-btn" title="删除" @click="delChain = c"><Trash2 :size="15" /></button>
          </div>
        </div>
        <div class="mt-1.5" style="font-size: 12px; color: var(--text-dim)">
          {{ (c.conditions || []).length }} 条件 / {{ (c.actions || []).length }} 动作
        </div>
      </div>
      <div v-if="chains.length === 0" class="flex-1 flex flex-col items-center justify-center gap-2" style="color: var(--text-dim)">
        <Workflow :size="48" />
        <div style="font-size: 14px">暂无动作链</div>
        <div style="font-size: 12px">点击上方「新建动作链」创建下载完成后的自动处理流程</div>
      </div>
    </div>

    <ChainEditorDialog
      :open="editorOpen"
      :chain="editing"
      @close="editorOpen = false"
      @saved="refresh"
    />

    <ConfirmDialog
      :open="!!delChain"
      title="删除动作链"
      :body="`确定删除动作链「${delChain && delChain.name}」吗？`"
      confirm-text="删除"
      @confirm="doDelete"
      @cancel="delChain = null"
    />
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { Plus, Pencil, Trash2, Workflow } from 'lucide-vue-next'
import { call } from '../api/bridge'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import ChainEditorDialog from '../components/ChainEditorDialog.vue'

const chains = ref([])
const editorOpen = ref(false)
const editing = ref(null)
const delChain = ref(null)

const triggerLabel = (t) => (t === 'download_complete' ? '下载完成时' : (t || ''))

async function refresh() {
  const res = await call('chain_list')
  chains.value = (res && res.ok && res.chains) || []
}

function openEdit(c) {
  editing.value = c
  editorOpen.value = true
}

async function doDelete() {
  const c = delChain.value
  delChain.value = null
  if (!c) return
  const res = await call('chain_delete', c.name)
  if (res && res.ok) {
    refresh()
  } else {
    window.EDM.emit('notification', { title: '删除失败', message: (res && res.error) || 'chain_delete' })
  }
}

onMounted(refresh)
</script>

<style scoped>
.trigger-badge {
  flex-shrink: 0;
  font-size: 11px;
  padding: 2px 9px;
  border-radius: 999px;
  color: var(--primary);
  background: rgba(79, 110, 247, .12);
}
.actions {
  top: 12px;
  right: 16px;
  opacity: 0;
  transition: opacity .2s ease;
  background: var(--card);
  padding-left: 8px;
}
.card:hover .actions { opacity: 1; }
.act-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  cursor: pointer;
  transition: color .15s ease, border-color .15s ease;
}
.act-btn:hover {
  color: var(--primary);
  border-color: var(--primary);
}
</style>
