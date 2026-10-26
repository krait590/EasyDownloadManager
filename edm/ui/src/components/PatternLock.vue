<template>
  <div
    ref="wrapRef"
    class="pl-wrap"
    :class="{ shake: errorActive }"
    style="width: 240px; height: 240px; position: relative; touch-action: none; user-select: none"
    @pointerdown="onDown"
    @pointermove="onMove"
    @pointerup="onUp"
    @pointercancel="onUp"
  >
    <svg width="240" height="240" style="position: absolute; inset: 0; pointer-events: none">
      <!-- 已选点之间的实线 -->
      <line
        v-for="(s, i) in solidSegs" :key="'s' + i"
        :x1="s.x1" :y1="s.y1" :x2="s.x2" :y2="s.y2"
        :stroke="errorActive ? 'var(--danger)' : 'var(--primary)'"
        stroke-width="2" stroke-linecap="round" opacity="0.5"
      />
      <!-- 拖动中：末选点到当前指针位置的连线 -->
      <line
        v-if="trailSeg"
        :x1="trailSeg.x1" :y1="trailSeg.y1" :x2="trailSeg.x2" :y2="trailSeg.y2"
        :stroke="errorActive ? 'var(--danger)' : 'var(--primary)'"
        stroke-width="2" stroke-linecap="round" opacity="0.35"
      />
      <!-- 当前拖动位置到最近点的虚线预览 -->
      <line
        v-if="previewSeg"
        :x1="previewSeg.x1" :y1="previewSeg.y1" :x2="previewSeg.x2" :y2="previewSeg.y2"
        :stroke="errorActive ? 'var(--danger)' : 'var(--primary)'"
        stroke-width="2" stroke-dasharray="4 4" stroke-linecap="round" opacity="0.5"
      />
    </svg>
    <div
      v-for="(p, i) in points" :key="i"
      class="pl-dot"
      :class="{ on: selected.includes(i) }"
      :style="{ left: p.x + 'px', top: p.y + 'px' }"
    ></div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onUnmounted } from 'vue'

const props = defineProps({
  mode: { type: String, default: 'unlock' },   // "unlock" / "set"
  error: { type: Boolean, default: false }
})
const emit = defineEmits(['finish'])

const wrapRef = ref(null)
const selected = ref([])
const pointerPos = ref(null)   // {x, y} 相对容器
const dragging = ref(false)
const errorActive = ref(false)
let errorTimer = null
let clearTimer = null
let prevError = false

// 3×3 点阵：240px 内均分（48 / 120 / 192）
const AXIS = [48, 120, 192]
const points = []
for (const y of AXIS) for (const x of AXIS) points.push({ x, y })

const HIT_R = 28        // 命中半径
const PREVIEW_R = 70    // 虚线预览触发距离

function hitTest(pos) {
  let best = -1
  let bestD = Infinity
  for (let i = 0; i < 9; i++) {
    const dx = pos.x - points[i].x
    const dy = pos.y - points[i].y
    const d = Math.sqrt(dx * dx + dy * dy)
    if (d < bestD) { bestD = d; best = i }
  }
  return bestD <= HIT_R ? best : -1
}

function nearestPoint(pos) {
  let best = -1
  let bestD = Infinity
  for (let i = 0; i < 9; i++) {
    const dx = pos.x - points[i].x
    const dy = pos.y - points[i].y
    const d = Math.sqrt(dx * dx + dy * dy)
    if (d < bestD) { bestD = d; best = i }
  }
  return bestD <= PREVIEW_R ? best : -1
}

function relPos(e) {
  const r = wrapRef.value.getBoundingClientRect()
  return { x: e.clientX - r.left, y: e.clientY - r.top }
}

function addPoint(i) {
  if (i >= 0 && !selected.value.includes(i)) selected.value.push(i)
}

function onDown(e) {
  if (errorActive.value) return
  const pos = relPos(e)
  const i = hitTest(pos)
  if (i < 0) return
  dragging.value = true
  pointerPos.value = pos
  addPoint(i)
  try { wrapRef.value.setPointerCapture(e.pointerId) } catch (err) { /* 忽略 */ }
}

function onMove(e) {
  if (!dragging.value || errorActive.value) return
  const pos = relPos(e)
  pointerPos.value = pos
  addPoint(hitTest(pos))
}

function onUp() {
  if (!dragging.value) return
  dragging.value = false
  pointerPos.value = null
  const seq = selected.value.join('')
  if (selected.value.length < 4) {
    // 不足 4 点：不提交，本地错误抖动后清空
    if (selected.value.length > 0) triggerError()
    return
  }
  emit('finish', seq)
  // 给父组件时间设置 error；无错误时稍后自动清空以便重画
  clearTimer = setTimeout(() => {
    clearTimer = null
    if (!errorActive.value) reset()
  }, 400)
}

function reset() {
  selected.value = []
  pointerPos.value = null
}

function triggerError() {
  if (clearTimer) { clearTimeout(clearTimer); clearTimer = null }
  errorActive.value = true
  if (errorTimer) clearTimeout(errorTimer)
  errorTimer = setTimeout(() => {
    errorTimer = null
    errorActive.value = false
    reset()
  }, 300)
}

// 父组件错误反馈：上升沿触发抖动 + 清空
watch(() => props.error, (v) => {
  if (v && !prevError) triggerError()
  prevError = v
})

onUnmounted(() => {
  if (errorTimer) clearTimeout(errorTimer)
  if (clearTimer) clearTimeout(clearTimer)
})

// 已选点之间的实线段
const solidSegs = computed(() => {
  const segs = []
  for (let i = 1; i < selected.value.length; i++) {
    const a = points[selected.value[i - 1]]
    const b = points[selected.value[i]]
    segs.push({ x1: a.x, y1: a.y, x2: b.x, y2: b.y })
  }
  return segs
})

// 末选点到当前指针
const trailSeg = computed(() => {
  if (!dragging.value || !pointerPos.value || !selected.value.length) return null
  const a = points[selected.value[selected.value.length - 1]]
  return { x1: a.x, y1: a.y, x2: pointerPos.value.x, y2: pointerPos.value.y }
})

// 当前拖动位置到最近未选点的虚线预览
const previewSeg = computed(() => {
  if (!dragging.value || !pointerPos.value) return null
  const i = nearestPoint(pointerPos.value)
  if (i < 0 || selected.value.includes(i)) return null
  const p = points[i]
  return { x1: pointerPos.value.x, y1: pointerPos.value.y, x2: p.x, y2: p.y }
})
</script>

<style scoped>
.pl-dot {
  position: absolute;
  width: 16px;
  height: 16px;
  margin: -8px 0 0 -8px;
  border-radius: 50%;
  border: 2px solid var(--border);
  background: transparent;
  transition: transform .12s ease, background .12s ease, border-color .12s ease;
}
.pl-dot.on {
  background: var(--primary);
  border-color: var(--primary);
  transform: scale(1.2);
}
.shake .pl-dot {
  border-color: var(--danger);
}
.shake .pl-dot.on {
  background: var(--danger);
  border-color: var(--danger);
}
.shake {
  animation: pl-shake .3s ease;
}
@keyframes pl-shake {
  0%, 100% { transform: translateX(0); }
  20% { transform: translateX(-8px); }
  40% { transform: translateX(8px); }
  60% { transform: translateX(-6px); }
  80% { transform: translateX(6px); }
}
</style>
