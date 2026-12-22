<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { X } from 'lucide-vue-next';
defineProps<{ title: string }>();
defineEmits(['close']);
const el = ref<HTMLDialogElement>();
onMounted(() => el.value?.showModal());
</script>
<template>
  <dialog ref="el" :aria-label="title" @cancel.prevent="$emit('close')" @click.self="$emit('close')">
    <div class="panel modal">
      <h2>
        {{ title }}<button class="square push" aria-label="关闭" @click="$emit('close')"><X /></button>
      </h2>
      <slot />
    </div>
  </dialog>
</template>
