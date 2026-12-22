<script setup lang="ts">
import { CalendarDays } from 'lucide-vue-next';
defineProps<{ placeholder?: string }>();
const model = defineModel<string>();
</script>
<template>
  <label class="field calendar"
    ><CalendarDays /><span v-if="!model">{{ placeholder || '选择日期' }}</span>
    <input
      type="date"
      v-model="model"
      :aria-label="placeholder || '选择日期'"
      :class="{ blank: !model }"
      @click="($event.target as HTMLInputElement).showPicker?.()"
    />
  </label>
</template>
<style scoped>
.field.calendar {
  display:flex;
  align-items:center;
  flex-wrap:nowrap;
  min-width:0;
  line-height:1.2;
  position: relative;
  width: min(100%, 245rem);
  white-space: nowrap;
}
.calendar svg { flex:0 0 auto; }
.calendar input { min-width:0; width:100%; color:var(--text); }
.calendar input.blank {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}
</style>
