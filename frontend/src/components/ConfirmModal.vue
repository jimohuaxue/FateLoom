<template>
  <Teleport to="body">
    <Transition name="confirm-fade">
      <div v-if="modelValue" class="confirm-overlay" @click.self="emitCancel">
        <div class="confirm-card" :class="variant">
          <div class="confirm-icon">{{ variant === 'danger' ? '!' : '?' }}</div>
          <div class="confirm-content">
            <h3>{{ title }}</h3>
            <p>{{ message }}</p>
          </div>
          <div class="confirm-actions">
            <button class="confirm-btn secondary" @click="emitCancel">
              {{ cancelText }}
            </button>
            <button class="confirm-btn primary" :class="variant" @click="emitConfirm">
              {{ confirmText }}
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: '' },
  message: { type: String, default: '' },
  confirmText: { type: String, default: 'Confirm' },
  cancelText: { type: String, default: 'Cancel' },
  variant: { type: String, default: 'default' },
})

const emit = defineEmits(['update:modelValue', 'confirm', 'cancel'])

const emitCancel = () => {
  emit('update:modelValue', false)
  emit('cancel')
}

const emitConfirm = () => {
  emit('confirm')
  emit('update:modelValue', false)
}
</script>

<style scoped>
.confirm-overlay {
  position: fixed;
  inset: 0;
  z-index: 3000;
  background: rgba(0, 0, 0, 0.32);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px;
}

.confirm-card {
  width: min(460px, 100%);
  background: #FFF;
  border: 1px solid #EAEAEA;
  border-radius: 14px;
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.18);
  padding: 22px;
  display: grid;
  grid-template-columns: 42px 1fr;
  gap: 14px;
}

.confirm-icon {
  width: 42px;
  height: 42px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #F3F4F6;
  color: #111;
  font-weight: 900;
  font-family: 'JetBrains Mono', monospace;
}

.confirm-card.danger .confirm-icon {
  background: #FFF1F0;
  color: #B42318;
}

.confirm-content h3 {
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 800;
  color: #111;
}

.confirm-content p {
  margin: 0;
  color: #666;
  line-height: 1.6;
  font-size: 13px;
}

.confirm-actions {
  grid-column: 1 / -1;
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 8px;
}

.confirm-btn {
  border-radius: 8px;
  padding: 10px 16px;
  font-size: 13px;
  font-weight: 800;
  cursor: pointer;
  transition: all .2s ease;
}

.confirm-btn.secondary {
  background: #FFF;
  color: #111;
  border: 1px solid #DDD;
}

.confirm-btn.primary {
  background: #111;
  color: #FFF;
  border: 1px solid #111;
}

.confirm-btn.primary.danger {
  background: #B42318;
  border-color: #B42318;
}

.confirm-btn:hover {
  transform: translateY(-1px);
}

.confirm-fade-enter-active,
.confirm-fade-leave-active {
  transition: opacity .18s ease;
}

.confirm-fade-enter-from,
.confirm-fade-leave-to {
  opacity: 0;
}
</style>
