<template>
  <div class="empty-state">
    <component :is="icon" :size="44" class="empty-icon" />
    <div class="empty-title">{{ title }}</div>
    <div v-if="desc" class="empty-desc">{{ desc }}</div>
    <button
      v-if="actionText"
      class="btn-primary empty-action"
      @click="onAction"
    >{{ actionText }}</button>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'

const props = defineProps({
  icon: { type: [Object, Function], required: true },
  title: { type: String, required: true },
  desc: { type: String, default: '' },
  actionText: { type: String, default: '' },
  actionTo: { type: [String, Object], default: null },
  action: { type: Function, default: null }
})

const router = useRouter()

function onAction() {
  if (props.actionTo) {
    router.push(props.actionTo)
  } else if (props.action) {
    props.action()
  }
}
</script>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 80px 24px;
  color: var(--text-dim);
  animation: fade-up 180ms ease;
}
.empty-icon {
  color: var(--text-dim);
  opacity: .8;
}
.empty-title {
  font-size: 14px;
}
.empty-desc {
  font-size: 12px;
  max-width: 460px;
  text-align: center;
  line-height: 1.7;
}
.empty-action {
  padding: 6px 14px;
  font-size: 13px;
  margin-top: 4px;
}
@keyframes fade-up {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
