<script setup lang="ts">
import { computed, ref, reactive, shallowRef, watch, onBeforeUnmount } from 'vue';
import { useRoute } from 'vue-router';
import {
  FolderOpen,
  Settings2,
  Search,
  RotateCcw,
  SkipBack,
  StepBack,
  Play,
  Pause,
  StepForward,
  SkipForward,
  Volume2,
  VolumeX,
  ChevronLeft,
  ChevronRight,
  Download,
  Clock3,
} from 'lucide-vue-next';
import ReplayPane from '../components/ReplayPane.vue';
import {
  at,
  merge,
  windows,
  cut,
  stamp,
  taskMatch,
  alarmTime,
  type Day,
  type Filter,
} from '../components/timeline';
import Heading from '../components/Heading.vue';
import DateField from '../components/DateField.vue';
import { useStation, pad, dateOf, clock, steps, recordingLabel } from '../store';

const store = useStation(),
  route = useRoute();
const initial = (): Filter => ({ date: store.data.today, text: '', person: '', slot: 0, type: 'all' });
const form = reactive(initial());
const task = store.data.tasks.find((t) => t.id === route.query.task);
const alarm = store.data.alarms.find((a) => a.id === route.query.alarm);
form.text = String(route.query.task || '');
if (task?.started_at) form.date = task.started_at.slice(0, 10);
if (alarm) {
  form.date = alarm.date;
  form.type = 'alarm';
}
const applied = ref({ ...form });
const day = shallowRef<Day>({ start: 0, end: 86400000, latest: null, segments: [] });
const loading = ref(false),
  error = ref(''),
  time = ref(0),
  rate = ref(1),
  mute = ref(true),
  playing = ref(false);
const seekVersion = ref(0);
const waiting = reactive<Record<number, boolean>>({});
const buffering = computed(() => !!(waiting[1] || waiting[2]));
const bufferNotice = ref(false);
let noticeTimer = 0;
watch(buffering, (active) => {
  clearTimeout(noticeTimer);
  if (active) noticeTimer = window.setTimeout(() => (bufferNotice.value = true), 350);
  else bufferNotice.value = false;
});
const slots = computed(() => (applied.value.slot ? [applied.value.slot] : [1, 2]));
const allowed = computed(() => windows(day.value, applied.value, store.data.tasks, store.data.alarms));
const rows = computed(() =>
  slots.value.map((slot) => {
    const list = cut(day.value, allowed.value, slot);
    return { slot, list, bars: merge(list, 100) };
  }),
);
const tracks = computed(() =>
  rows.value.map((row) => {
    const clip = at(row.list, time.value);
    const next = clip ? at(row.list, clip.end) : undefined;
    return { ...row, clip, next };
  }),
);
const available = computed(() =>
  merge(
    rows.value.flatMap((r) => r.bars),
    100,
  ),
);
const first = computed(() => available.value[0]?.start ?? 0);
const last = computed(() => available.value.at(-1)?.end ?? 0);
const missing = computed(() => day.value.segments.some((s) => s.missing && slots.value.includes(s.slot)));
const current = computed(() => tracks.value.find((r) => !!r.clip)?.clip);
const ranges = [
  [86400, '全天'],
  [21600, '6 小时'],
  [3600, '1 小时'],
  [300, '5 分钟'],
] as const;
const span = ref(300);
const offset = ref(0);
const duration = computed(() => span.value * 1000);
const origin = computed(() => day.value.start + offset.value);
const label = (ms: number) => clock(new Date(ms));
const ratio = (ms: number) => (100 * (ms - origin.value)) / duration.value;
const scale = computed(() =>
  Array.from({ length: 7 }, (_, i) => {
    const t = origin.value + (duration.value * i) / 6;
    return t === day.value.end ? '24:00' : label(t).slice(0, span.value === 300 ? 8 : 5);
  }),
);
const bars = computed(() =>
  rows.value.map((r) => ({
    slot: r.slot,
    list: r.bars
      .filter((b) => b.end > origin.value && b.start < origin.value + duration.value)
      .map((b) => ({
        start: b.start,
        end: b.end,
        x: Math.max(0, ratio(b.start)),
        width: Math.min(100, ratio(b.end)) - Math.max(0, ratio(b.start)),
      })),
  })),
);
const markers = computed(() => {
  const items: { ms: number; name: string; alarm: boolean }[] = [];
  for (const t of store.data.tasks.filter((t) => taskMatch(t, applied.value))) {
    items.push({ ms: stamp(t.started_at!), name: '任务开始 · ' + t.id, alarm: false });
    t.times.forEach((ts, i) => items.push({ ms: stamp(ts), name: '已确认 · ' + steps[i][0], alarm: false }));
    for (const a of store.data.alarms.filter((a) => a.task === t.id))
      items.push({ ms: alarmTime(a), name: a.title, alarm: true });
  }
  return items
    .filter((x) => x.ms >= origin.value && x.ms < origin.value + duration.value)
    .sort((a, b) => a.ms - b.ms);
});
function center(ms: number) {
  offset.value =
    Math.round(
      Math.max(
        0,
        Math.min(day.value.end - day.value.start - duration.value, ms - day.value.start - duration.value / 2),
      ) / 1000,
    ) * 1000;
}
function zoom(n: number) {
  span.value = n;
  center(time.value);
}
function moveWindow(delta: number) {
  offset.value = Math.min(
    day.value.end - day.value.start - duration.value,
    Math.max(0, offset.value + (delta * duration.value) / 2),
  );
}
function jump(ms: number, force = false, tick = false) {
  if (!tick) seekVersion.value++;
  time.value = Math.max(day.value.start, Math.min(day.value.end - 1, ms));
  if (force || ratio(time.value) < 0 || ratio(time.value) > 100) center(time.value);
}
function selectTime(e: Event) {
  playing.value = false;
  const input = e.target as HTMLInputElement;
  if (input.value) jump(day.value.start + input.valueAsNumber, true);
}
let seq = 0;
let ctl: AbortController | undefined;
async function search(keep = false, target?: number) {
  const f = keep ? applied.value : { ...form };
  if (!f.date) {
    store.notify('请选择录像日期');
    return;
  }
  if (!keep) {
    playing.value = false;
    loading.value = true;
    error.value = '';
  }
  const id = ++seq;
  ctl?.abort();
  ctl = new AbortController();
  try {
    const res = await fetch('/api/recording/timeline?day=' + f.date, { signal: ctl.signal });
    if (!res.ok) throw Error();
    const data: Day = await res.json();
    if (id !== seq) return;
    const wasEmpty = !available.value.length;
    day.value = data;
    if (!keep || wasEmpty) {
      applied.value = { ...f };
      // Open on the first shared frame when the cameras started slightly apart.
      const both = Math.max(...rows.value.map((r) => r.list[0]?.start || 0));
      const aligned = both - first.value <= 1000 && rows.value.every((r) => at(r.list, both));
      const t = target ?? (aligned ? both : first.value || data.start);
      jump(Math.max(first.value || data.start, t), true);
    }
    error.value = '';
  } catch {
    if (id === seq) {
      error.value = '查询录像失败，请重试';
      if (!keep) day.value = { ...day.value, segments: [] };
    }
  } finally {
    if (id === seq) loading.value = false;
  }
}
function reset() {
  Object.assign(form, initial());
  zoom(300);
  void search();
}
function nextDay(n: number) {
  const d = new Date((form.date || store.data.today) + 'T12:00:00');
  d.setDate(d.getDate() + n);
  form.date = dateOf(d);
  void search();
}
function latest() {
  if (!day.value.latest) return;
  Object.assign(form, initial(), { date: dateOf(new Date(day.value.latest)) });
  void search(false, day.value.latest);
}
function start() {
  if (playing.value) {
    playing.value = false;
    return;
  }
  if (!first.value) return;
  if (!current.value || time.value >= last.value - 50)
    jump(available.value.find((r) => r.start > time.value)?.start ?? first.value, true);
  lastTick = performance.now();
  playing.value = true;
}
function frame(n: number) {
  playing.value = false;
  jump(Math.max(first.value, Math.min(last.value - 1, time.value + (n * 1000) / (current.value?.fps || 25))));
}
const boundaries = computed(() =>
  [...new Set(rows.value.flatMap((r) => r.list.map((c) => c.start)))].sort((a, b) => a - b),
);
function skip(n: number) {
  const times = boundaries.value;
  const t =
    n > 0 ? times.find((t) => t > time.value + 500) : [...times].reverse().find((t) => t < time.value - 500);
  jump(t ?? (n > 0 ? last.value - 1 : first.value), true);
}
let dragging = false,
  resume = false;
function seek(e: PointerEvent) {
  const el = e.currentTarget as HTMLElement;
  if (e.type === 'pointerdown') {
    dragging = true;
    resume = playing.value;
    playing.value = false;
    el.setPointerCapture(e.pointerId);
  }
  if (!dragging) return;
  const rect = el.getBoundingClientRect();
  jump(origin.value + Math.max(0, Math.min(0.999999, (e.clientX - rect.left) / rect.width)) * duration.value);
  if (e.type === 'pointerup' || e.type === 'pointercancel') {
    dragging = false;
    playing.value = resume;
  }
}
let lastTick = performance.now();
const timer = window.setInterval(() => {
  const now = performance.now();
  const dt = Math.min(250, now - lastTick);
  lastTick = now;
  if (!playing.value || buffering.value) return;
  const ms = time.value + rate.value * dt;
  if (ms >= last.value) {
    playing.value = false;
    jump(last.value - 1);
    return;
  }
  if (!tracks.value.some((t) => !!at(t.list, ms))) {
    const next = available.value.find((a) => a.start > ms);
    if (next && !available.value.some((a) => ms >= a.start && ms < a.end)) {
      jump(next.start);
      return;
    }
  }
  jump(ms, false, true);
}, 50);
const refresh = window.setInterval(() => {
  if (!loading.value && store.data.today === applied.value.date) void search(true);
}, 10000);
onBeforeUnmount(() => {
  clearTimeout(noticeTimer);
  clearInterval(timer);
  clearInterval(refresh);
  ctl?.abort();
});
void search(false, alarm ? alarmTime(alarm) - 15000 : undefined);
const empty = computed(
  () =>
    error.value ||
    (loading.value
      ? '正在查询…'
      : first.value
        ? '此时段无录像'
        : missing.value
          ? '原录像文件不可用'
          : store.data.recording.active.length
            ? '正在等待可回放画面'
            : '所选条件下暂无录像'),
);
</script>
<template>
  <Heading title="历史回放" :badge="recordingLabel(store.data.recording)">
    <RouterLink class="btn" to="/archives"><FolderOpen />检测档案</RouterLink>
    <RouterLink class="btn" to="/settings?tab=5"><Settings2 />录像与存储</RouterLink>
    <a
      v-if="current"
      class="btn"
      :href="'/api/recording/segments/' + current.id + '?download=true'"
      :title="'下载 CAM-0' + current.slot + ' 当前完整录像文件（最长一天）'"
      ><Download />下载 CAM-0{{ current.slot }} 原片</a
    >
  </Heading>
  <form class="panel filters" @submit.prevent="search()">
    <DateField v-model="form.date" />
    <label class="field search"
      ><Search /><input v-model="form.text" placeholder="任务编号 / 检测对象 / 设备编号"
    /></label>
    <input v-model="form.person" placeholder="人员姓名" style="width: 175rem" />
    <select aria-label="机位" v-model.number="form.slot">
      <option :value="0">全部机位</option>
      <option :value="1">CAM-01</option>
      <option :value="2">CAM-02</option>
    </select>
    <select aria-label="录像类型" v-model="form.type">
      <option value="all">全部录像</option>
      <option value="task">任务录像</option>
      <option value="alarm">报警录像</option>
    </select>
    <button class="primary push" :disabled="loading"><Search />查询</button>
    <button type="button" @click="reset"><RotateCcw />重置</button>
  </form>
  <div class="replays" :class="{ single: slots.length === 1 }">
    <ReplayPane
      v-for="row of tracks"
      :key="row.slot"
      :slot="row.slot"
      :clip="row.clip"
      :next="row.next"
      :seek-version="seekVersion"
      :time="time"
      :rate="rate"
      :muted="mute || row.slot !== slots[0]"
      :playing="playing && !buffering"
      :empty="empty"
      @loading="(slot, v) => (waiting[slot] = v)"
    />
  </div>
  <section class="panel timeline">
    <div class="row line">
      <b>录像时间轴</b>
      <button title="前一天" class="link square" @click="nextDay(-1)"><ChevronLeft /></button
      ><b class="mono">{{ applied.date }}</b>
      <button class="link square" title="后一天" @click="nextDay(1)"><ChevronRight /></button>
      <small v-if="missing" class="amber">部分原片不可用</small>
      <small v-else-if="store.data.recording.active.length" class="dim">按天录像 · 回放更新中</small>
      <span class="push"></span>
      <button class="link cyan" :disabled="!day.latest" @click="latest"><Clock3 />最近录像</button>
      <button class="square" @click="moveWindow(-1)" :disabled="offset <= 0" title="向前平移">
        <ChevronLeft />
      </button>
      <button v-for="[n, text] in ranges" :key="n" :class="{ selected: n === span }" @click="zoom(n)">
        {{ text }}
      </button>
      <button class="square" :disabled="origin + duration >= day.end" @click="moveWindow(1)" title="向后平移">
        <ChevronRight />
      </button>
    </div>
    <div class="axis">
      <div class="row scale mono">
        <span v-for="s of scale" :key="s">{{ s }}</span>
      </div>
      <div class="tracks" @pointerdown="seek" @pointermove="seek" @pointerup="seek" @pointercancel="seek">
        <div v-for="row of bars" :key="row.slot" class="lane">
          <small class="mono">CAM-0{{ row.slot }}</small>
          <span
            v-for="b of row.list"
            :key="b.start"
            class="bar"
            :title="label(b.start) + ' – ' + label(b.end)"
            :style="{ left: b.x + '%', width: b.width + '%' }"
          ></span>
        </div>
        <button
          v-for="m of markers"
          :key="m.ms + m.name"
          class="mark"
          :class="{ alarm: m.alarm }"
          :title="label(m.ms) + ' ' + m.name"
          :style="{ left: ratio(m.ms) + '%' }"
          @pointerdown.stop
          @click="jump(m.ms)"
        ></button>
        <i
          v-if="ratio(time) >= 0 && ratio(time) <= 100"
          class="cursor"
          :style="{ left: ratio(time) + '%' }"
        ></i>
      </div>
    </div>
    <div class="controls">
      <div class="row">
        <input
          aria-label="跳转至录像时间"
          class="mono"
          type="time"
          step="1"
          @focus="playing = false"
          :value="time ? label(time) : '00:00:00'"
          @change="selectTime"
        />
        <small class="dim">{{
          bufferNotice ? '缓冲中' : playing ? '播放中' : current ? '已暂停' : '无录像'
        }}</small>
      </div>
      <div class="row">
        <button title="上一段" class="link" :disabled="!first" @click="skip(-1)"><SkipBack /></button>
        <button title="上一帧" class="link" :disabled="!first" @click="frame(-1)"><StepBack /></button>
        <button :title="playing ? '暂停' : '播放'" class="primary" :disabled="!first" @click="start">
          <Pause v-if="playing" /><Play v-else />
        </button>
        <button title="下一帧" class="link" :disabled="!first" @click="frame(1)"><StepForward /></button>
        <button title="下一段" class="link" :disabled="!first" @click="skip(1)"><SkipForward /></button>
      </div>
      <div class="row push">
        <span class="legend"><i />录像 <i />工序 <i />报警</span>
        <select v-model.number="rate" aria-label="播放速度">
          <option v-for="n in [0.5, 1, 1.5, 2]" :key="n" :value="n">{{ n }} ×</option>
        </select>
        <button class="link" :disabled="!current" :title="mute ? '取消静音' : '静音'" @click="mute = !mute">
          <VolumeX v-if="mute" /><Volume2 v-else />
        </button>
      </div>
    </div>
  </section>
</template>
<style scoped lang="scss">
.search {
  width: 354rem;
}
.replays {
  flex: 1;
  display: grid;
  min-height: 0;
  gap: 18rem;
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.replays.single {
  grid-template-columns: 1fr;
}
.timeline {
  padding: 16rem 26rem;
  display: grid;
  gap: 16rem;
}
.line {
  gap: 8rem;
  flex-wrap: wrap;
}
.line button {
  height: 39rem;
  padding-inline: 13rem;
}
.line b:first-child {
  margin-right: 12rem;
  font-size: 22rem;
}
.line .selected {
  color: var(--cyan);
  background: #103541;
  border-color: #287784;
}
.axis {
  padding-left: 95rem;
  margin-right: 4rem;
}
.scale {
  font-size: 16rem;
  justify-content: space-between;
  color: var(--soft);
  padding-bottom: 7rem;
  border-bottom: 1px solid var(--line);
}
.tracks {
  position: relative;
  display: grid;
  gap: 6rem;
  margin-top: 13rem;
  touch-action: none;
  cursor: crosshair;
  user-select: none;
}
.lane {
  position: relative;
  height: 24rem;
  background: #1b2b3a;
  border-radius: 4rem;
}
.lane small {
  position: absolute;
  right: calc(100% + 13rem);
  color: var(--soft);
  font-size: 16rem;
  top: 50%;
  transform: translateY(-50%);
  white-space: nowrap;
}
.bar {
  position: absolute;
  top: 2rem;
  bottom: 2rem;
  min-width: 2px;
  border-radius: 4rem;
  background: #178fad;
}
.cursor {
  position: absolute;
  top: -9rem;
  bottom: -5rem;
  border-left: 2px solid #eee;
  pointer-events: none;
}
.cursor:before {
  content: '';
  position: absolute;
  top: -2rem;
  left: -6rem;
  background: white;
  width: 10rem;
  height: 10rem;
  transform: rotate(45deg);
}
.mark {
  position: absolute;
  top: 0;
  height: 100%;
  min-width: 0;
  width: 4px;
  padding: 0;
  border: none;
  background: #61e2a2;
  z-index: 1;
}
.mark.alarm {
  background: #ff6d64;
}
.controls {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
}
.controls .row {
  gap: 12rem;
}
.controls select {
  width: 108rem;
  height: 42rem;
}
.controls input {
  width: 175rem;
  height: 44rem;
}
.controls .link {
  padding: 0;
  width: 46rem;
  color: var(--soft);
}
.controls .primary {
  border-radius: 50%;
  padding: 0;
  width: 52rem;
  height: 52rem;
}
.legend {
  display: flex;
  align-items: center;
  gap: 7rem;
  color: var(--dim);
  font-size: 16rem;
}
.legend i {
  background: #178fad;
  height: 11rem;
  width: 11rem;
  border-radius: 3rem;
  margin-left: 7rem;
}
.legend i:nth-child(2) {
  background: #61e2a2;
}
.legend i:last-child {
  background: #ff6d64;
}
@media (max-width: 1000px) {
  .legend {
    display: none;
  }
  .controls {
    display: flex;
    flex-wrap: wrap;
    gap: 10rem;
    justify-content: space-between;
  }
}
</style>
