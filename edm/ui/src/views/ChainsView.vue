<template>
  <div>
    <PageHeader title="动作链">
      <template #actions>
        <button class="btn-primary flex items-center gap-1.5" style="padding: 7px 14px; font-size: 13px" @click="editing = null; editorOpen = true">
          <Plus :size="15" />
          <span>新建动作链</span>
        </button>
      </template>
    </PageHeader>

    <div style="padding: 0 24px 24px">
      <!-- 说明卡 -->
      <div class="card" style="margin-top: 12px; padding: 14px 16px">
        <div class="flex items-center gap-2">
          <Info :size="15" style="color: var(--primary); flex-shrink: 0" />
          <div style="font-size: 13px">动作链 = 下载完成后自动做的事。例如：把 .zip 文件移动到指定目录。</div>
          <div class="flex-1"></div>
          <button class="example-btn" @click="showExample = !showExample">{{ showExample ? '收起示例' : '查看示例' }}</button>
        </div>
        <div v-if="showExample" class="example-text">
          <div>条件决定「哪些文件生效」，动作决定「对这些文件做什么」，两者搭配使用：</div>
          <div style="margin-top: 6px">示例 1：条件「文件扩展名 = .zip」+ 动作「移动到目录 D:/压缩包」→ 所有 .zip 下载完成后自动移动到 D:/压缩包。</div>
          <div>示例 2：条件「文件大小 &gt;100MB」+ 动作「删除文件」→ 超过 100MB 的大文件下载完成后自动删除。</div>
          <div>示例 3：无条件（不添加条件）+ 动作「执行命令 python clean.py」→ 每个文件下载完成后都运行一次该命令。</div>
        </div>
      </div>

      <!-- 动作链列表 -->
      <div class="flex flex-col gap-2 pt-3">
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
        <div v-if="chains.length === 0" class="flex flex-col items-center justify-center gap-2" style="padding: 80px 0; color: var(--text-dim)">
          <Workflow :size="48" />
          <div style="font-size: 14px">暂无动作链</div>
          <div style="font-size: 12px">点击右上角「新建动作链」创建下载完成后的自动处理流程</div>
        </div>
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
import { Plus, Pencil, Trash2, Workflow, Info } from 'lucide-vue-next'
import { call } from '../api/bridge'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import ChainEditorDialog from '../components/ChainEditorDialog.vue'
import PageHeader from '../components/PageHeader.vue'

const chains = ref([])
const editorOpen = ref(false)
const editing = ref(null)
const delChain = ref(null)
const showExample = ref(false)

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
.example-btn {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 6px;
  border: 1px solid var(--border);
  background: var(--card);
  color: var(--text-dim);
  cursor: pointer;
  flex-shrink: 0;
}
.example-btn:hover { color: var(--primary); border-color: var(--primary); }
.example-text {
  margin-top: 10px;
  font-size: 12px;
  color: var(--text-dim);
  line-height: 1.8;
}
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
