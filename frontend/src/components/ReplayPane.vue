<script setup lang="ts">
import { ref, computed, watch, shallowRef, onMounted, onBeforeUnmount } from 'vue';
import { Camera, Download, VideoOff, Minimize, Maximize, LoaderCircle } from 'lucide-vue-next';
import { useStation, pad } from '../store';
import type { Clip } from './timeline';
const props = defineProps<{
  slot: number;
  clip?: Clip;
  next?: Clip;
  seekVersion: number;
  time: number;
  playing: boolean;
  rate: number;
  muted: boolean;
  empty: string;
}>();
const emit = defineEmits<{ loading: [slot: number, value: boolean] }>();
const store = useStation();
const surface = ref<HTMLElement>();
const video = shallowRef<HTMLVideoElement>();
const compat = ref(false),
  error = ref(''),
  busy = ref(false),
  showLoading = ref(false),
  enlarged = ref(false);
const dimensions = ref('');
const source = computed(() => (props.clip ? '/api/recording/segments/' + props.clip.id : ''));
const name = computed(() => 'CAM-' + pad(props.slot));
const key = (c: Clip) => c.id + '-' + c.offset;
type Player = { el: HTMLVideoElement; clip: Clip; fallback: boolean; failed: boolean };
let current: Player | undefined, queued: Player | undefined;
let timeout = 0,
  indicator = 0,
  stall = 0,
  lastCorrection = 0,
  lastSeek = -1;
let preferCompat = '';
function pending(value: boolean) {
  if (busy.value === value) return;
  busy.value = value;
  emit('loading', props.slot, value);
  clearTimeout(timeout);
  clearTimeout(indicator);
  if (value) {
    indicator = window.setTimeout(() => (showLoading.value = true), 350);
    timeout = window.setTimeout(
      () => {
        if (current) failed(current);
      },
      compat.value ? 115000 : 20000,
    );
  } else showLoading.value = false;
}
function discard(player?: Player) {
  if (!player) return;
  const el = player.el;
  el.onwaiting = el.onloadeddata = el.oncanplay = el.onplaying = el.onerror = el.onseeked = null;
  el.pause();
  el.removeAttribute('src');
  el.load();
  el.remove();
}
function load(player: Player) {
  const { el, clip: c, fallback } = player;
  const params = new URLSearchParams();
  if (c.offset != null) {
    params.set('offset', String(c.offset));
    params.set('until', String(c.until));
  }
  if (fallback) params.set('compat', 'true');
  el.src = '/api/recording/segments/' + c.id + '?' + params;
}
function failed(player: Player) {
  if (!player.fallback) {
    player.fallback = true;
    preferCompat = player.clip.codec;
    if (player === current) {
      compat.value = true;
      pending(false);
      pending(true);
    }
    load(player);
  } else {
    player.failed = true;
    if (player === current) {
      error.value = '录像无法读取，请检查文件或下载原片';
      pending(false);
    }
  }
}
function prepare(clip: Clip): Player {
  const el = document.createElement('video');
  const player = { el, clip, failed: false, fallback: preferCompat === clip.codec };
  el.muted = true;
  el.playsInline = true;
  el.preload = 'auto';
  el.onerror = () => failed(player);
  el.onwaiting = () => {
    if (current !== player || el.seeking || el.ended) return;
    clearTimeout(stall);
    stall = window.setTimeout(() => {
      if (current === player && !el.seeking && !el.ended && el.readyState < 3) pending(true);
    }, 400);
  };
  el.oncanplay =
    el.onloadeddata =
    el.onplaying =
    el.onseeked =
      () => {
        if (current === player && el.readyState >= 2) {
          clearTimeout(stall);
          pending(false);
          sync();
        }
      };
  load(player);
  return player;
}
function sync() {
  if (!surface.value) return;
  const c = props.clip;
  if (!c) {
    discard(current);
    discard(queued);
    current = queued = undefined;
    video.value = undefined;
    error.value = '';
    pending(false);
    return;
  }
  // Freeze a growing file's URL until the loaded range is exhausted.
  if (
    !current ||
    key(current.clip) !== key(c) ||
    (props.time >= current.clip.end && c.end > current.clip.end)
  ) {
    const old = current;
    current = queued && key(queued.clip) === key(c) && !queued.failed ? queued : prepare(c);
    if (current !== queued) discard(queued);
    queued = undefined;
    discard(old);
    surface.value.appendChild(current.el);
    video.value = current.el;
    compat.value = current.fallback;
    dimensions.value = '';
    error.value = '';
    lastSeek = -1;
    pending(false);
    pending(current.el.readyState < 2);
  }
  const { el, clip } = current;
  if (error.value || el.readyState < 2) return;
  dimensions.value = el.videoWidth + ' × ' + el.videoHeight;
  el.muted = props.muted;
  const now = performance.now();
  const desired = Math.min(Math.max(0, (props.time - clip.origin) / 1000), Math.max(0, el.duration - 0.03));
  const drift = desired - el.currentTime;
  // Only explicit seeks and sustained, large drift may reposition the decoder.
  const explicit = lastSeek !== props.seekVersion;
  if (!el.seeking && (explicit || (props.playing && Math.abs(drift) > 0.85 && now - lastCorrection > 3000))) {
    lastSeek = props.seekVersion;
    lastCorrection = now;
    if (Math.abs(drift) > 0.008) el.currentTime = desired;
  }
  const speed =
    props.playing && !el.seeking && Math.abs(drift) > 0.15
      ? props.rate * (drift > 0 ? 1.05 : 0.95)
      : props.rate;
  if (el.playbackRate !== speed) el.playbackRate = speed;
  if (props.playing && !busy.value && el.paused && !el.ended) {
    void el.play().catch((e) => {
      if (e.name === 'NotAllowedError' && current?.el === el) {
        el.muted = true;
        void el.play().catch(() => {});
      }
    });
  } else if (!props.playing && !el.paused) el.pause();
  if (props.playing && clip.end - props.time < 20000 && props.next && key(props.next) !== key(c) && !queued)
    queued = prepare(props.next);
}
onMounted(sync);
watch(() => [props.time, props.playing, props.rate, props.muted, props.seekVersion, props.clip], sync, {
  flush: 'post',
});
onBeforeUnmount(() => {
  clearTimeout(stall);
  pending(false);
  discard(current);
  discard(queued);
});
function snapshot() {
  const el = video.value;
  if (!el || el.readyState < 2) return;
  const canvas = document.createElement('canvas');
  canvas.width = el.videoWidth;
  canvas.height = el.videoHeight;
  canvas.getContext('2d')?.drawImage(el, 0, 0);
  const title = name.value + '-' + Math.floor(props.time) + '.png';
  canvas.toBlob((blob) => {
    if (!blob) return store.notify('抓拍失败');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = title;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  });
}
</script>
<template>
  <div class="pane" :class="{ enlarged }" @keydown.esc="enlarged = false">
    <div ref="surface" class="surface"></div>
    <div class="row bar">
      <b>{{ name }}</b
      ><span class="tag" v-if="clip"
        >{{ clip.codec === 'hevc' ? 'H.265' : 'H.264' }}{{ compat ? ' · 兼容播放' : '' }}</span
      >
      <span class="push"></span>
      <template v-if="clip">
        <button class="square" title="抓拍" :disabled="busy || !!error" @click="snapshot"><Camera /></button>
        <a :href="source + '?download=true'" class="btn square" title="下载完整录像文件（最长一天）"
          ><Download
        /></a>
      </template>
      <button class="square" :title="enlarged ? '退出放大' : '放大机位'" @click="enlarged = !enlarged">
        <Minimize v-if="enlarged" /><Maximize v-else />
      </button>
    </div>
    <div class="empty" v-if="!clip || error || showLoading">
      <LoaderCircle v-if="busy" class="spin" /><VideoOff v-else />
      {{ error || (busy ? (compat ? '正在准备兼容播放…' : '正在加载录像…') : empty) }}
    </div>
    <small v-if="clip && !busy && !error" class="dims mono">{{ dimensions }}</small>
  </div>
</template>
<style scoped>
.pane {
  position: relative;
  border-radius: 18rem;
  overflow: hidden;
  border: 1px solid var(--line);
  background: radial-gradient(ellipse at center, #0c1b27, #050c13 80%);
  min-height: 0;
}
.pane.enlarged {
  position: fixed;
  inset: 16rem;
  z-index: 8;
  box-shadow: 0 0 0 100vw #020b10ed;
}
.surface :deep(video) {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.bar {
  position: absolute;
  top: 0;
  width: 100%;
  z-index: 1;
  padding: 13rem 16rem;
  background: linear-gradient(#050e16d9, transparent);
}
.dims {
  position: absolute;
  bottom: 14rem;
  right: 14rem;
  padding: 4rem 9rem;
  background: #07131ecc;
  border-radius: 6rem;
}
.empty {
  position: absolute;
  inset: 0;
  background: #06111ab5;
}
.spin {
  animation: rot 1s infinite linear;
}
@keyframes rot {
  to {
    transform: rotate(360deg);
  }
}
@media (max-width: 800px) {
  .pane {
    min-height: 290rem;
  }
}
</style>
