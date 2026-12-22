<script setup lang="ts">
import { Check, Circle, LoaderCircle } from 'lucide-vue-next';
import { useStation, steps, pad } from '../store';
const store = useStation();
</script>
<template>
  <div class="stepbar">
    <div class="progress">
      已确认 <b class="mono">{{ pad(store.current?.times.length || 0) }} <span class="dim">/ 07</span></b>
    </div>
    <div
      v-for="([label], i) in steps"
      :key="label"
      class="step"
      :class="{
        now: i === store.step && store.online === 2,
        passed: i < store.step,
      }"
    >
      <span class="mono"
        >{{ pad(i + 1) }}<Check v-if="i < store.step" /><LoaderCircle
          v-else-if="i === store.step && store.online === 2" /><Circle v-else
      /></span>
      {{ label }}
    </div>
  </div>
</template>
<style scoped lang="scss">
.stepbar {
  display: flex;
  align-items: center;
  gap: 9rem;
  padding: 10rem 15rem;
  background: #08131e;
  border: 1px solid var(--line);
  border-radius: 17rem;
  height: 95rem;
  flex: none;
}
.progress {
  display: flex;
  gap: 22rem;
  align-items: center;
  font-size: 18rem;
  color: var(--dim);
  margin-right: 12rem;
  white-space: nowrap;
}
.progress b {
  font-size: 20rem;
  color: white;
}
.step {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 12rem;
  height: 74rem;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4rem;
  padding: 0 13rem;
  color: var(--soft);
  font-size: 20rem;
  white-space: nowrap;
}
.step span {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--dim);
  font-size: 17rem;
  font-weight: 700;
}
.step svg {
  width: 18rem;
}
.now {
  background: linear-gradient(105deg, #123743, #0b1c28);
  border-color: #267783;
  color: white;
  font-weight: bold;
}
.now span {
  color: var(--cyan);
}
.passed span {
  color: var(--green);
}
.passed {
  color: var(--text);
}
</style>
