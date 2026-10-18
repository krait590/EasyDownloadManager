<template>
  <button
    type="button"
    role="switch"
    :aria-checked="checked"
    class="toggle"
    :class="{ on: checked }"
    @click="$emit('update:checked', !checked)"
  >
    <span class="knob"></span>
  </button>
</template>

<script setup>
defineProps({
  checked: { type: Boolean, default: false }
})
defineEmits(['update:checked'])
</script>

<style scoped>
.toggle {
  width: 38px;
  height: 22px;
  border-radius: 999px;
  border: none;
  position: relative;
  cursor: pointer;
  background: var(--border);
  transition: background .2s ease;
  flex-shrink: 0;
  padding: 0;
}
.toggle.on {
  background: var(--primary);
}
.knob {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, .25);
  transition: transform .2s ease;
}
.toggle.on .knob {
  transform: translateX(16px);
}
</style>
