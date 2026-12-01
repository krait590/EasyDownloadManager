<template>
  <Teleport to="body">
    <div
      v-if="store.open && store.task"
      class="task-menu-layer"
      @pointerdown.self="store.close()"
      @contextmenu.prevent="store.close()"
    >
      <div
        ref="menuRef"
        class="task-context-menu"
        :style="{ left: `${position.left}px`, top: `${position.top}px` }"
        role="menu"
        aria-label="下载任务操作"
        tabindex="-1"
        @pointerdown.stop
        @contextmenu.prevent
      >
        <template v-for="(section, sectionIndex) in menu" :key="section.key">
          <div v-if="sectionIndex" class="menu-divider"></div>
          <div
            v-for="item in section.items"
            :key="item.key"
            class="menu-entry"
            @mouseenter="openSubmenu(item)"
            @mouseleave="scheduleSubmenuClose"
          >
            <button
              class="menu-row"
              :class="{ danger: item.danger }"
              :disabled="item.disabled"
              role="menuitem"
              :aria-haspopup="item.children ? 'menu' : undefined"
              :aria-expanded="item.children ? activeSubmenu === item.key : undefined"
              @click="activate(item)"
            >
              <component :is="iconFor(item.icon)" :size="15" class="menu-icon" />
              <span class="menu-label">{{ item.label }}</span>
              <ChevronRight v-if="item.children" :size="14" class="menu-chevron" />
            </button>
            <div
              v-if="item.children && activeSubmenu === item.key"
              class="menu-submenu"
              :class="{ 'submenu-left': submenuOnLeft }"
              role="menu"
              @pointerdown.stop
              @mouseenter="cancelSubmenuClose"
              @mouseleave="scheduleSubmenuClose"
            >
              <button
                v-for="child in item.children"
                :key="child.key"
                class="menu-row"
                :disabled="child.disabled"
                role="menuitem"
                @click="activateChild(child)"
              >
                <span class="menu-label">{{ child.label }}</span>
              </button>
            </div>
          </div>
        </template>
      </div>
    </div>
  </Teleport>

  <ConfirmDialog
    :open="confirm.open"
    :title="confirm.title"
    :body="confirm.body"
    :confirm-text="confirm.confirmText"
    :danger="confirm.danger"
    @cancel="confirm.open = false"
    @confirm="runConfirmed"
  />

  <TextInputDialog
    :open="renameOpen"
    title="重命名"
    label="新文件名"
    :value="renameValue"
    :error="renameError"
    confirm-text="重命名"
    @cancel="renameOpen = false"
    @confirm="submitRename"
  />

  <TaskPropertiesDialog
    :open="propertiesOpen"
    :data="propertiesData"
    @close="propertiesOpen = false"
  />
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import {
  ChevronRight, Copy, ExternalLink, FolderOpen, Info, Link2, MoveRight,
  Pencil, RefreshCw, RotateCcw, Share2, Trash2
} from 'lucide-vue-next'
import { call } from '../api/bridge'
import { useTaskMenuStore } from '../stores/taskMenu'
import { buildTaskMenu } from '../utils/taskMenu'
import ConfirmDialog from './ConfirmDialog.vue'
import TextInputDialog from './TextInputDialog.vue'
import TaskPropertiesDialog from './TaskPropertiesDialog.vue'

const store = useTaskMenuStore()
const menuRef = ref(null)
const position = ref({ left: 8, top: 8 })
const activeSubmenu = ref('')
const submenuOnLeft = ref(false)
const renameOpen = ref(false)
const renameValue = ref('')
const renameError = ref('')
const propertiesOpen = ref(false)
const propertiesData = ref(null)
let submenuTimer = null
let actionTask = null

const menu = computed(() => buildTaskMenu(store.task))

const confirm = reactive({
  open: false,
  title: '',
  body: '',
  confirmText: '确定',
  danger: true,
  run: null
})

const ICONS = {
  ExternalLink,
  Share2,
  FolderOpen,
  RotateCcw,
  RefreshCw,
  Link2,
  Copy,
  MoveRight,
  Pencil,
  Info,
  Trash2
}

function iconFor(name) {
  return ICONS[name] || Info
}

function notify(title, message = '') {
  window.EDM.emit('notification', { title, message })
}

function markTaskUpdated(taskId) {
  window.EDM.emit('task_updated', { id: taskId })
}

async function placeMenu() {
  await nextTick()
  const el = menuRef.value
  if (!el) return
  const margin = 8
  const width = el.offsetWidth || 236
  const height = el.offsetHeight || 390
  let left = store.alignRight ? store.x - width : store.x
  let top = store.y
  left = Math.max(margin, Math.min(left, window.innerWidth - width - margin))
  top = Math.max(margin, Math.min(top, window.innerHeight - height - margin))
  position.value = { left, top }
  submenuOnLeft.value = left + width + 174 > window.innerWidth - margin
  await nextTick()
  el.focus({ preventScroll: true })
}

watch(() => store.open, (open) => {
  activeSubmenu.value = ''
  if (open) placeMenu()
})

function openSubmenu(item) {
  if (!item.children || item.disabled) return
  cancelSubmenuClose()
  activeSubmenu.value = item.key
}

function scheduleSubmenuClose() {
  cancelSubmenuClose()
  submenuTimer = setTimeout(() => {
    activeSubmenu.value = ''
  }, 120)
}

function cancelSubmenuClose() {
  if (submenuTimer) clearTimeout(submenuTimer)
  submenuTimer = null
}

function activate(item) {
  if (item.disabled) return
  if (item.children) {
    activeSubmenu.value = activeSubmenu.value === item.key ? '' : item.key
    return
  }
  runAction(item.key)
}

function activateChild(child) {
  if (!child.disabled) runAction(child.key)
}

function askConfirm({ title, body, confirmText = '确定', danger = true, run }) {
  actionTask = store.task
  store.close()
  Object.assign(confirm, { open: true, title, body, confirmText, danger, run })
}

async function runConfirmed() {
  const run = confirm.run
  confirm.open = false
  if (typeof run === 'function') await run()
}

async function copyText(value, successMessage) {
  try {
    await navigator.clipboard.writeText(value || '')
    notify('已复制', successMessage)
  } catch (error) {
    notify('复制失败', String(error?.message || error))
  }
}

async function getProperties(taskId) {
  const res = await call('task_properties', taskId)
  if (!res || !res.ok) {
    notify('读取属性失败', res?.error || 'task_properties')
    return null
  }
  return res
}

async function runAction(key) {
  const task = store.task
  if (!task?.id) return
  const taskId = task.id
  const filename = task.filename || task.url || '未命名'

  if (key === 'copy-link') {
    store.close()
    await copyText(task.url, '下载链接已复制到剪贴板')
    return
  }
  if (key === 'copy-name') {
    store.close()
    await copyText(task.filename, '文件名已复制到剪贴板')
    return
  }
  if (key === 'copy-path') {
    const props = await getProperties(taskId)
    store.close()
    if (props) await copyText(props.path, '文件路径已复制到剪贴板')
    return
  }
  if (key === 'rename') {
    actionTask = task
    store.close()
    renameValue.value = task.filename || ''
    renameError.value = ''
    renameOpen.value = true
    return
  }
  if (key === 'properties') {
    const props = await getProperties(taskId)
    store.close()
    if (props) {
      propertiesData.value = props
      propertiesOpen.value = true
    }
    return
  }
  if (key === 'redownload' || key === 'redownload-overwrite') {
    askConfirm({
      title: '重新下载',
      body: `重新下载「${filename}」？将从头下载并覆盖现有文件，旧任务进度会清空。`,
      confirmText: '重新下载',
      danger: false,
      run: () => redownload(actionTask, taskId, '', true, false)
    })
    return
  }
  if (key === 'redownload-as') {
    actionTask = task
    store.close()
    const picked = await call('pick_directory', '选择重新下载的保存目录')
    if (!picked || !picked.ok) {
      notify('选择目录失败', picked?.error || 'pick_directory')
      return
    }
    if (!picked.paths?.length) return
    await redownload(actionTask, taskId, picked.paths[0], false, true)
    return
  }
  if (key === 'delete') {
    askConfirm({
      title: '删除任务',
      body: `确定删除「${filename}」的任务记录吗？已下载文件会保留。`,
      confirmText: '删除',
      run: () => deleteTask(actionTask, taskId)
    })
    return
  }

  const method = {
    open: 'open_file',
    share: 'share_task',
    'open-folder': 'open_folder',
    move: 'move_task'
  }[key]
  if (!method) return
  store.close()
  const res = await call(method, taskId)
  if (!res || !res.ok) {
    notify('操作失败', res?.error || method)
    return
  }
  if (res.cancelled) return
  if (key === 'share' && res.copied) {
    notify('文件路径已复制', '当前系统不支持分享面板，可粘贴到聊天或邮件中')
  } else if (key === 'move') {
    notify('移动完成', res.path || '')
    markTaskUpdated(taskId)
  }
}

async function redownload(task, taskId, savePath, overwrite, asNewLocation) {
  const res = await call('redownload_task', taskId, savePath || '', !!overwrite)
  if (!res || !res.ok) {
    notify('重新下载失败', res?.error || 'redownload_task')
    return
  }
  markTaskUpdated(taskId)
  notify('已开始重新下载', asNewLocation ? `${task?.filename || ''}（新位置）` : task?.filename || '')
}

async function submitRename(value) {
  if (!actionTask?.id) return
  renameError.value = ''
  const res = await call('rename_task', actionTask.id, value)
  if (!res || !res.ok) {
    renameError.value = res?.error || 'rename_task'
    return
  }
  renameOpen.value = false
  notify('重命名完成', res.path || value)
  markTaskUpdated(actionTask.id)
}

async function deleteTask(task, taskId) {
  const res = await call('delete_task', taskId)
  if (!res || !res.ok) {
    notify('删除失败', res?.error || 'delete_task')
    return
  }
  window.EDM.emit('task_removed', taskId)
  notify('任务已删除', task?.filename || '')
}

function onKeydown(event) {
  if (!store.open) return
  if (event.key === 'Escape') {
    event.preventDefault()
    store.close()
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  cancelSubmenuClose()
})
</script>

<style scoped>
.task-menu-layer {
  position: fixed;
  inset: 0;
  z-index: 55;
}
.task-context-menu {
  position: fixed;
  width: 236px;
  max-height: calc(100vh - 16px);
  padding: 5px;
  overflow-y: auto;
  background: var(--card);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 12px;
  box-shadow: 0 14px 34px -12px rgba(16, 24, 40, .32), 0 2px 6px rgba(16, 24, 40, .08);
}
.task-context-menu:focus {
  outline: none;
}
.menu-entry {
  position: relative;
}
.menu-row {
  width: 100%;
  height: 36px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}
.menu-row:hover,
.menu-row:focus-visible {
  background: var(--hover);
  outline: none;
}
.menu-row:focus-visible {
  box-shadow: inset 0 0 0 2px var(--primary);
}
.menu-row:disabled {
  opacity: .38;
  cursor: default;
}
.menu-row.danger {
  color: var(--danger);
}
.menu-icon {
  flex-shrink: 0;
  color: var(--text-dim);
}
.menu-row.danger .menu-icon {
  color: var(--danger);
}
.menu-label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.menu-chevron {
  flex-shrink: 0;
  color: var(--text-dim);
}
.menu-divider {
  height: 1px;
  margin: 5px 6px;
  background: var(--border);
}
.menu-submenu {
  position: absolute;
  left: calc(100% + 6px);
  top: -5px;
  width: 164px;
  padding: 5px;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 10px;
  box-shadow: 0 12px 28px -12px rgba(16, 24, 40, .3);
}
.menu-submenu.submenu-left {
  left: auto;
  right: calc(100% + 6px);
}
@media (max-width: 700px) {
  .menu-submenu,
  .menu-submenu.submenu-left {
    position: static;
    width: auto;
    margin: 2px 6px 5px 34px;
    padding: 0;
    border: 0;
    background: transparent;
    box-shadow: none;
  }
  .menu-submenu .menu-row {
    height: 32px;
    padding-left: 8px;
  }
}
</style>
