<script setup lang="ts">
import { installPreviews } from './components/player';
import { ref, onUnmounted } from 'vue';
import {
  ScanEye,
  Video,
  History,
  FolderOpen,
  UsersRound,
  SlidersHorizontal,
  Volume2,
  VolumeX,
  Maximize,
  Minimize,
} from 'lucide-vue-next';
import { clock, dateOf, useStation } from './store';
const nav = [
  ['/', '业务主屏', ScanEye],
  ['/monitor', '监控现场', Video],
  ['/playback', '历史回放', History],
  ['/archives', '检测档案', FolderOpen],
  ['/personnel', '人员管理', UsersRound],
  ['/settings', '检测设置', SlidersHorizontal],
] as const;
const store = useStation();
installPreviews();
const now = ref(new Date());
const timer = window.setInterval(() => (now.value = new Date()), 1000);
const full = ref(false);
function changed() {
  full.value = !!document.fullscreenElement;
}
document.addEventListener('fullscreenchange', changed);
onUnmounted(() => {
  clearInterval(timer);
  document.removeEventListener('fullscreenchange', changed);
});
async function toggle() {
  try {
    if (full.value) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {
    store.notify('当前浏览器不支持全屏');
  }
}
async function voice() {
  if (await store.save('settings', { ...store.data.settings, voice: !store.data.settings.voice }, 'PUT')) {
    if (!store.data.settings.voice) window.speechSynthesis?.cancel();
  }
}
let poll: number;
let active = true;
async function sync() {
  if (!store.busy) await store.refresh();
  if (active) poll = window.setTimeout(sync, 1500);
}
sync();
onUnmounted(() => {
  active = false;
  clearTimeout(poll);
});
</script>
<template>
  <header class="top">
    <div class="logo">检</div>
    <div class="brand">
      <b>变压器检测全过程智控平台</b><small>TRANSFORMER TEST · INTELLIGENT SUPERVISION</small>
    </div>
    <span class="row online"><Video />{{ store.ready ? store.online + ' / 2 在线' : '机位状态未知' }}</span>
    <button class="voice" :disabled="!store.ready || store.busy" @click="voice">
      <component :is="store.data.settings.voice ? Volume2 : VolumeX" />语音播报<i
        class="switch"
        :class="{ on: store.data.settings.voice }"
      />
    </button>
    <div class="date">
      <b class="mono">{{ clock(now) }}</b
      ><small>{{ dateOf(now).slice(5) }} 周{{ '日一二三四五六'[now.getDay()] }}</small>
    </div>
    <button class="square" title="切换全屏" @click="toggle"><Minimize v-if="full" /><Maximize v-else /></button>
  </header>
  <aside class="sidebar">
    <RouterLink v-for="[path, label, icon] in nav" :key="path" :to="path"
      ><component :is="icon" />{{ label }}</RouterLink
    >
    <span class="hint">{{ store.ready ? '本机服务' : '连接中' }}</span>
  </aside>
  <main>
    <RouterView v-if="store.loaded && store.ready" />
    <section v-else class="panel empty" style="flex: 1">
      <h2>{{ store.loaded ? '本地服务未连接' : '正在读取工位状态' }}</h2>
      <small v-if="store.loaded">请运行项目目录中的「启动系统.bat」。系统会自动重试。</small>
      <button v-if="store.loaded" @click="store.refresh">重新连接</button>
    </section>
  </main>
  <Transition
    ><div class="toast" v-if="store.message" role="status">{{ store.message }}</div></Transition
  >
</template>
