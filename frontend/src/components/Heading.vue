<script setup lang="ts">
defineProps<{ title: string; badge?: string }>();
</script>
<template>
  <div class="heading">
    <h1>{{ title }}</h1>
    <span v-if="badge" class="tag cyan">{{ badge }}</span
    ><slot name="meta" />
    <div class="push"></div>
    <slot />
  </div>
</template>
