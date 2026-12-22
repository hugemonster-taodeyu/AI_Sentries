<script setup lang="ts">
import { playersKey } from './player';
import { computed, ref, watch, inject, onMounted, onBeforeUnmount } from 'vue';
import { VideoOff, Settings2, Maximize, Minimize, Camera as Shot, LoaderCircle } from 'lucide-vue-next';
import { useStation, cameraTitle } from '../store';
const props = defineProps<{ index: number; replay?: boolean; emptyText?: string }>();
const store = useStation();
const cam = computed(() => store.data.cameras[props.index]);
const online = computed(() => !props.replay && store.ready && cam.value.state === '在线');
const enlarged = ref(false);
const preview = inject(playersKey)![props.index];
const host = ref<HTMLElement>();
const visible = computed(() => online.value && preview.view.live);
const diagnostics = computed(() =>
  [
    '输入 ' + (cam.value.source_codec || '—') + ' ' + (cam.value.source_resolution || '—'),
    '输出 ' + (cam.value.codec || '—') + ' ' + (cam.value.resolution || '—'),
    '播放 ' + (preview.view.size || '—'),
  ].join('  /  '),
);
let detach: (() => void) | undefined;
onMounted(() => {
  if (!props.replay && host.value) detach = preview.attach(host.value);
});
onBeforeUnmount(() => detach?.());
watch(online, (on) => {
  if (!on) enlarged.value = false;
});
function snapshot() {
  const el = preview.video;
  if (!visible.value || !el?.videoWidth) return;
  const canvas = document.createElement('canvas');
  canvas.width = el.videoWidth;
  canvas.height = el.videoHeight;
  canvas.getContext('2d')?.drawImage(el, 0, 0);
  canvas.toBlob((blob) => {
    if (!blob) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'CAM-' + cam.value.slot + '-' + Date.now() + '.png';
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }, 'image/png');
}
</script>
<template>
  <div class="video" :class="{ enlarged }" @keydown.esc="enlarged = false">
    <div
      v-if="!replay"
      class="surface"
      ref="host"
      :aria-label="cameraTitle(cam)"
      :style="{ opacity: visible ? 1 : 0 }"
    ></div>
    <div class="row bar">
      <b>{{ cameraTitle(cam) }}</b>
      <span
        v-if="!replay"
        class="tag"
        :class="online ? 'green' : cam.state === '连接失败' || cam.state === '信号中断' ? 'amber' : ''"
        >{{ store.ready ? cam.state : '未知' }}</span
      >
      <span class="push"></span>
      <button v-if="visible" class="square" title="下载当前画面" @click="snapshot"><Shot /></button>
      <button
        v-if="visible"
        class="square"
        :title="enlarged ? '退出放大' : '放大机位'"
        @click="enlarged = !enlarged"
      >
        <Minimize v-if="enlarged" /><Maximize v-else />
      </button>
    </div>
    <div
      v-if="!visible"
      class="empty"
      :class="{ returning: online && preview.view.size && preview.view.message === '正在获取画面…' }"
    >
      <LoaderCircle v-if="!replay && cam.state === '连接中'" class="spin" /><VideoOff v-else />
      <b>{{
        replay
          ? emptyText || '暂无录像'
          : !store.ready
            ? '无法获取机位状态'
            : cam.state === '未配置'
              ? '摄像机未接入'
              : online
                ? preview.view.message
                : cam.format_pending
                  ? '正在同步分辨率…'
                  : cam.state
      }}</b>
      <RouterLink v-if="!replay && store.ready" class="link btn" :to="'/settings?tab=0&slot=' + cam.slot">
        <Settings2 />{{ cam.host ? '检查连接' : '配置摄像机' }}</RouterLink
      >
    </div>
    <small v-if="visible" class="resolution" :title="diagnostics"
      >{{ cam.format_pending ? '同步中 · ' : cam.compat ? (cam.hardware ? '硬件预览 · ' : '兼容预览 · ') : ''
      }}{{ preview.view.size }}{{ preview.view.fps ? ' · ' + preview.view.fps + ' FPS' : ''
      }}{{
        cam.compat && cam.source_resolution && cam.source_resolution !== preview.view.size
          ? ' · 源 ' + cam.source_resolution
          : ''
      }}</small
    >
  </div>
</template>
<style scoped>
.video {
  position: relative;
  min-height: 0;
  border: 1px solid var(--line);
  background: radial-gradient(ellipse at center, #0c1b27, #050c13 80%);
  border-radius: 20rem;
  overflow: hidden;
}
.surface,
.surface :deep(video) {
  width: 100%;
  height: 100%;
  object-fit: contain;
  position: absolute;
  inset: 0;
}
.video.enlarged {
  position: fixed;
  inset: 16rem;
  z-index: 5;
  box-shadow: 0 0 0 100vw #020b10f5;
}
.bar {
  position: relative;
  padding: 16rem;
  background: linear-gradient(#050e16d9, transparent);
  z-index: 1;
}
.empty {
  position: absolute;
  inset: 55rem 0 10rem;
  gap: 13rem;
  color: var(--soft);
}
.returning {
  animation: show-status 0s 250ms backwards;
}
@keyframes show-status {
  from {
    visibility: hidden;
  }
  to {
    visibility: visible;
  }
}
.empty b {
  font-weight: 500;
  font-size: 22rem;
}
.resolution {
  position: absolute;
  bottom: 15rem;
  right: 18rem;
  background: #040a11bc;
  padding: 6rem 12rem;
}
.spin {
  animation: spin 1s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
