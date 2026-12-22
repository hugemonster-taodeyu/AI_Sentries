<script setup lang="ts">
const value = defineModel<boolean>({ required: true });
defineProps<{ label: string }>();
</script>
<template>
  <button
    type="button"
    class="toggle"
    role="switch"
    :aria-label="label"
    :aria-checked="value"
    @click="value = !value"
  >
    <i :class="['switch', { on: value }]" />
  </button>
</template>
<style scoped>
.toggle,
.toggle:hover {
  padding: 0;
  background: transparent;
  border: none;
  height: 32rem;
}
</style>
