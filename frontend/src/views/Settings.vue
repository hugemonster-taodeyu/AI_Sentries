<script setup lang="ts">
import { computed, ref, watch, reactive } from 'vue';
import { useRoute } from 'vue-router';
import {
  Video,
  ListChecks,
  ScanEye,
  BellRing,
  Volume2,
  HardDrive,
  SlidersHorizontal,
  ChevronRight,
  RotateCcw,
  Check,
} from 'lucide-vue-next';
import { cameraTitle, steps, pad, useStation } from '../store';
import Heading from '../components/Heading.vue';
import RecordingSettings from '../components/RecordingSettings.vue';
import Switch from '../components/Switch.vue';
const menu = [
  ['摄像头设置', Video],
  ['检测流程', ListChecks],
  ['AI 识别参数', ScanEye],
  ['报警与存证', BellRing],
  ['语音播报', Volume2],
  ['录像与存储', HardDrive],
  ['基础设置', SlidersHorizontal],
] as const;
const store = useStation();
const route = useRoute();
const tab = ref(route.query.tab === '5' ? 5 : 0);
const storage = ref({ root: store.data.recording.root, enabled: store.data.recording.enabled });
const storageChanged = computed(
  () =>
    storage.value.enabled !== store.data.recording.enabled || storage.value.root !== store.data.recording.root,
);
function resetStorage() {
  storage.value = { root: store.data.recording.root, enabled: store.data.recording.enabled };
}
const slot = ref(route.query.slot === '2' ? 2 : 1);
const draft = ref({ ...store.data.settings });
watch(
  () => store.data.settings.voice,
  (v) => (draft.value.voice = v),
);
const devices = reactive(
  store.data.cameras.map(({ name, host, port, channel }) => ({ name, host, port, channel })),
);
const cfg = computed(() => devices[slot.value - 1]);
const actual = computed(() => store.data.cameras[slot.value - 1]);
const user = ref(''),
  password = ref('');
const remember = ref(false);
const startup = ref(false);
watch(remember, (enabled) => {
  if (!enabled) startup.value = false;
});
async function changeStartup(e: Event) {
  const box = e.target as HTMLInputElement;
  const enabled = box.checked;
  box.checked = actual.value.auto_connect;
  const { host, port } = actual.value;
  if (await store.save('cameras/' + slot.value + '/startup', { enabled, host, port }, 'PUT')) {
    store.notify(enabled ? '已开启启动时自动连接' : '已关闭启动时自动连接');
  }
}
watch([slot, tab, () => actual.value.host, () => actual.value.port], () => {
  remember.value = false;
  password.value = '';
  user.value = '';
});
const dirty = computed(() =>
  Object.entries(cfg.value).some(([k, v]) => v !== actual.value[k as keyof typeof actual.value]),
);
const connecting = computed(() => ['在线', '连接中', '信号中断', '重连中'].includes(actual.value.state));
const canConnect = computed(
  () => !dirty.value && actual.value.host && (actual.value.saved || (user.value && password.value)),
);
async function forget() {
  if (await store.save('cameras/' + slot.value + '/account', {}, 'DELETE')) {
    password.value = '';
    user.value = '';
    remember.value = false;
    store.notify('已清除本机保存的账号和密码');
  }
}
async function connect() {
  const path = 'cameras/' + slot.value;
  if (connecting.value) {
    await store.save(path + '/disconnect', {});
    return;
  }
  const { host, port, channel } = cfg.value;
  if (!canConnect.value) return;
  const login = actual.value.saved
    ? { use_saved: true }
    : { user: user.value, password: password.value, remember: remember.value, auto_connect: startup.value };
  if (await store.save(path + '/connect', { host, port, channel, ...login })) {
    password.value = '';
    user.value = '';
    remember.value = false;
  }
}
async function save() {
  if (tab.value === 5) {
    if (await store.save('recording', storage.value, 'PUT')) {
      resetStorage();
      store.notify(storage.value.enabled ? '已保存，在线机位将持续录像' : '已保存，录像已关闭');
    }
    return;
  }
  if (tab.value === 0 && (!dirty.value || connecting.value || store.step >= 0)) return;
  const ok =
    tab.value === 0
      ? await store.save('cameras/' + slot.value, cfg.value, 'PUT')
      : await store.save('settings', draft.value, 'PUT');
  if (ok) store.notify(tab.value === 0 ? '机位配置已保存' : '设置已保存');
}
function undo() {
  resetStorage();
  draft.value = { ...store.data.settings };
  store.data.cameras.forEach(({ name, host, port, channel }, i) =>
    Object.assign(devices[i], { name, host, port, channel }),
  );
  password.value = '';
  store.notify('未保存的修改已撤销');
}
</script>
<template>
  <Heading title="检测设置" badge="工位配置">
    <button @click="undo"><RotateCcw />撤销修改</button>
    <button
      v-if="[0, 1, 4, 5, 6].includes(tab)"
      :disabled="
        store.busy ||
        (tab === 5 && (!storageChanged || !storage.root.trim())) ||
        (tab === 0 && (!dirty || connecting || store.step >= 0))
      "
      type="submit"
      form="config"
      class="primary"
    >
      <Check />保存设置
    </button>
  </Heading>
  <div class="config">
    <aside class="panel">
      <div class="section">设置分类</div>
      <button v-for="([name, icon], i) in menu" :key="name" :class="{ active: tab === i }" @click="tab = i">
        <component :is="icon" />{{ name }}<ChevronRight class="push" />
      </button>
    </aside>
    <form id="config" @submit.prevent="save">
      <h2>
        {{ menu[tab][0] }} <small v-if="tab === 3">｜　人工登记与复核</small>
        <RouterLink v-if="tab === 3" class="link btn push" to="/archives?tab=alarms"
          >查看报警记录<ChevronRight
        /></RouterLink>
      </h2>
      <section class="panel extra" v-if="tab === 0">
        <div class="tabs">
          <button
            type="button"
            v-for="c in store.data.cameras"
            :key="c.slot"
            :class="{ selected: slot === c.slot }"
            @click="slot = c.slot"
          >
            {{ cameraTitle(c) }} · {{ c.state }}
          </button>
        </div>
        <fieldset :disabled="connecting || store.step >= 0" class="inputs">
          <label
            >机位名称<input maxlength="20" v-model.trim="cfg.name" placeholder="可选，按实际安装位置填写"
          /></label>
          <label
            >摄像机内网 IP<input v-model.trim="cfg.host" placeholder="填写 IPv4 地址，留空解除配置"
          /></label>
          <label>RTSP 端口<input type="number" min="1" max="65535" required v-model.number="cfg.port" /></label>
          <label
            >取流通道<select v-model.number="cfg.channel">
              <option :value="101">101 主码流</option>
              <option :value="102">102 子码流</option>
            </select></label
          >
        </fieldset>
        <small>{{
          dirty
            ? actual.saved && (cfg.host !== actual.host || cfg.port !== actual.port)
              ? '保存新地址或端口会清除原设备的账号。'
              : '请先保存当前机位配置。'
            : connecting
              ? '更换配置前请先断开连接。'
              : actual.saved
                ? '可直接连接，切换账号请先忘记已保存的账号。'
                : '先保存机位配置，再输入摄像机账号连接。'
        }}</small>
        <div v-if="actual.saved" class="row">
          <span class="tag green">已保存账号和密码</span>
          <button type="button" class="link" :disabled="store.busy" @click="forget">忘记账号</button>
        </div>
        <div class="inputs" v-if="!connecting && !actual.saved">
          <label>设备用户名<input autocomplete="off" v-model.trim="user" /></label>
          <label
            >设备密码<input
              autocomplete="new-password"
              type="password"
              v-model="password"
              @keydown.enter.prevent="!dirty && user && password && actual.host && connect()"
          /></label>
        </div>
        <label v-if="!connecting && !actual.saved" class="remember">
          <input type="checkbox" v-model="remember" />保存账号和密码
          <small>连接成功后仅为当前 Windows 用户加密保存</small>
        </label>
        <label v-if="actual.saved" class="remember">
          <input
            type="checkbox"
            :checked="actual.auto_connect"
            :disabled="store.busy || dirty"
            @change="changeStartup"
          />启动时自动连接
          <small>{{
            actual.paused
              ? '已手动暂停，重新连接成功后恢复自动连接'
              : '手动断开会暂停自动连接，正常关闭系统不受影响'
          }}</small>
        </label>
        <label v-else-if="!connecting" class="remember">
          <input type="checkbox" v-model="startup" :disabled="!remember" />启动时自动连接
          <small>{{ remember ? '首次连接成功后生效' : '请先勾选保存账号和密码' }}</small>
        </label>
        <small v-if="actual.state === '在线'"
          >摄像机输入　{{ actual.source_codec }} {{ actual.source_resolution || '待确认' }}　　{{
            actual.compat ? '兼容转码' : '直接转发'
          }}　{{ actual.codec }} {{ actual.resolution || '待确认' }}</small
        >
        <small v-if="actual.warning" class="amber">{{ actual.warning }}</small>
        <div class="row">
          <span class="tag" :class="actual.state === '在线' ? 'green' : ''">{{ actual.state }}</span>
          <small v-if="!actual.warning && ['连接失败', '信号中断'].includes(actual.state)"
            >请检查网络、取流地址和设备凭据后重试。</small
          >
          <RouterLink class="btn link push" to="/monitor">监控现场<ChevronRight /></RouterLink>
          <button
            type="button"
            class="primary"
            :disabled="store.busy || (!connecting && !canConnect)"
            @click="connect"
          >
            {{ connecting ? '断开连接' : '连接摄像机' }}
          </button>
        </div>
      </section>
      <RecordingSettings v-else-if="tab === 5" v-model="storage" :changed="storageChanged" />
      <section v-else-if="[2, 3].includes(tab)" class="panel extra">
        <div class="empty">
          <component :is="menu[tab][1]" />{{
            tab === 2 ? 'AI 识别服务未接入' : '当前支持人工登记异常，可从检测档案定位事发时段。自动报警未启用。'
          }}
        </div>
      </section>
      <section v-else class="panel extra">
        <template v-if="tab === 1">
          <div class="setting">
            <div>流程名称</div>
            <input v-model="draft.flow" required />
          </div>
          <div v-for="(s, i) in steps" :key="s[0]" class="setting">
            <div>{{ pad(i + 1) }}　{{ s[1] }}</div>
            <small>人工确认</small>
          </div>
        </template>
        <template v-if="tab === 4">
          <div class="setting">
            <div>语音播报</div>
            <Switch v-model="draft.voice" label="语音播报" />
          </div>
          <div class="setting">
            <div>播报音量　{{ draft.volume }}%</div>
            <input type="range" v-model.number="draft.volume" />
          </div>
        </template>
        <div v-if="tab === 6" class="setting">
          <div>工位名称</div>
          <input v-model="draft.location" required />
        </div>
      </section>
    </form>
  </div>
</template>
<style scoped lang="scss">
.config {
  display: grid;
  grid-template-columns: 320rem 1fr;
  gap: 18rem;
  flex: 1;
  min-height: 0;
}
aside {
  padding: 24rem 18rem;
}
.section {
  margin: 0 0 22rem 12rem;
}
aside button {
  display: flex;
  justify-content: flex-start;
  width: 100%;
  height: 66rem;
  border: 1px solid transparent;
  background: transparent;
  font-size: 20rem;
  margin-bottom: 9rem;
  padding: 0 20rem;
  gap: 15rem;
}
.active {
  color: var(--cyan);
  background: #103541;
  border-color: #1e5868;
}
form {
  display: flex;
  flex-direction: column;
  gap: 18rem;
  min-height: 0;
  overflow: auto;
}
form > h2 {
  padding: 5rem 0 5rem 2rem;
}
h2 small,
h2 .tag {
  font-weight: 400;
}
form .panel {
  padding: 22rem 28rem;
  display: flex;
  flex-direction: column;
}
.rules {
  flex: 1.1;
}
.evidence {
  flex: 1;
}
section h2 {
  margin-bottom: 12rem;
}
.setting {
  display: flex;
  gap: 14rem;
  align-items: center;
  border-bottom: 1px solid var(--line);
  min-height: 61rem;
  flex: 1;
  font-size: 21rem;
}
.setting:last-child {
  border: 0;
}
.setting > div {
  margin-right: auto;
}
.setting small {
  display: block;
  font-size: 17rem;
  margin-top: 2rem;
  color: var(--dim);
}
.setting span {
  color: var(--soft);
  font-size: 18rem;
}
.num {
  display: flex;
  align-items: center;
  width: 162rem;
  gap: 12rem;
  padding-right: 16rem;
  border: 1px solid var(--line);
  border-radius: 10rem;
  color: var(--soft);
  background: #08121c;
  font-size: 18rem;
  height: 48rem;
}
.num input {
  min-width: 0;
  text-align: right;
  padding: 0;
  background: none;
  border: 0;
  height: auto;
  appearance: textfield;
}
.num input::-webkit-inner-spin-button {
  appearance: none;
}
.columns {
  display: grid;
  grid-template-columns: 1fr 0.91fr;
  gap: 26rem;
  flex: 1;
}
.columns > div:first-child {
  display: flex;
  flex-direction: column;
}
.illustration {
  background: #07121c;
  border: 1px solid var(--line);
  border-radius: 16rem;
  padding: 22rem 26rem;
  display: flex;
  flex-direction: column;
  color: var(--soft);
  font-size: 18rem;
  margin: 14rem 0;
}
.illustration small {
  margin-top: auto;
  display: flex;
  gap: 8rem;
}
.illustration .row {
  justify-content: space-between;
}
.illustration .cyan {
  font-size: 22rem;
}
.bar {
  height: 14rem;
  position: relative;
  background: #42bbcd;
  border-radius: 6rem;
  margin: auto 0 14rem;
}
.bar div {
  height: 100%;
  background: #286576;
  border-right: 4rem solid #ffc576;
  position: relative;
  border-radius: 6rem 0 0 6rem;
}
.bar div:after {
  content: '';
  position: absolute;
  right: -5rem;
  top: -10rem;
  width: 4rem;
  height: 34rem;
  background: #ffc576;
}
.extra {
  flex: 1;
}
.extra .setting {
  max-height: 90rem;
}
.extra input {
  width: 320rem;
  accent-color: var(--cyan);
}
.extra {
  gap: 24rem;
  overflow: auto;
}
fieldset {
  border: 0;
  margin: 0;
  padding: 0;
}
.remember {
  display: flex;
  align-items: center;
  gap: 10rem;
  cursor: pointer;
  flex-wrap: wrap;
  color: var(--soft);
}
.extra .remember input {
  width: 21rem;
  height: 21rem;
  cursor: pointer;
  margin: 0;
}
.remember small {
  color: var(--dim);
}
.extra .inputs label {
  display: grid;
  gap: 10rem;
  color: var(--soft);
}
.extra .inputs input {
  width: 100%;
}
.extra .empty {
  height: 100%;
}
</style>
