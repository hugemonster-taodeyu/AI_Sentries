<script setup lang="ts">
import { ref } from 'vue';
import { ArrowLeft, CircleAlert, History, RotateCcw, AudioLines, ChevronRight, Video } from 'lucide-vue-next';
import { steps, useStation, recordingLabel } from '../store';
import Heading from '../components/Heading.vue';
import Camera from '../components/Camera.vue';
import Steps from '../components/Steps.vue';
import Modal from '../components/Modal.vue';
const store = useStation(),
  d = store.data;
const dialog = ref(''),
  title = ref(''),
  detail = ref(''),
  level = ref('一般');
const target = ref({ id: '', step: null as number | null });
function open(action: string) {
  const task = store.current;
  if (!task) return;
  target.value = { id: task.id, step: task.step };
  dialog.value = action;
}
async function submit() {
  const { id, step } = target.value;
  const alarm = dialog.value === '异常记录';
  const saved = await store.save(
    'tasks/' + id + (alarm ? '/alarms' : '/action'),
    alarm
      ? { title: title.value, detail: detail.value, level: level.value, step }
      : { action: dialog.value, step },
  );
  if (saved) {
    dialog.value = '';
    title.value = '';
    detail.value = '';
    store.notify(alarm ? '异常已登记' : '任务状态已更新');
  }
}
function speak() {
  if (!window.speechSynthesis) return store.notify('浏览器不支持语音播报');
  window.speechSynthesis.cancel();
  const msg = new SpeechSynthesisUtterance(store.guide);
  msg.lang = 'zh-CN';
  msg.volume = d.settings.volume / 100;
  window.speechSynthesis.speak(msg);
}
</script>
<template>
  <Heading title="监控现场">
    <template #meta
      ><span class="tag"><Video />{{ store.online }} / 2 在线</span
      ><small :class="d.recording.warning ? 'amber' : d.recording.active.length ? 'green' : ''"
        >{{ recordingLabel(d.recording) }} · AI 未启用</small
      ></template
    >
    <RouterLink class="btn" to="/"><ArrowLeft />返回业务主屏</RouterLink>
    <RouterLink class="btn" to="/playback"><History />历史回放</RouterLink>
  </Heading>
  <div class="monitor">
    <div class="pair"><Camera :index="0" /><Camera :index="1" /></div>
    <Steps />
    <section class="panel speech row">
      <div class="icon"><AudioLines /></div>
      <div>
        <div class="row cyan">
          <b>现场指引</b><small>{{ store.status }}</small>
        </div>
        <h2>{{ store.guide }}</h2>
        <small v-if="store.current"
          >{{ store.current.object }} · {{ store.current.station }}　操作人 {{ store.current.operator }}　监护人
          {{ store.current.guard }}</small
        >
      </div>
      <button class="push" :disabled="!d.settings.voice" @click="speak"><RotateCcw />播报指引</button>
    </section>
    <section class="panel checks">
      <h2>
        {{ store.step < 0 ? '工序尚未开始' : steps[store.step][1] }}
        <RouterLink
          class="btn link push"
          :to="{ path: '/archives', query: { tab: 'alarms', task: store.current?.id } }"
          >事件记录<ChevronRight
        /></RouterLink>
      </h2>
      <div class="items row">
        <div>
          机位状态<span class="push dim">{{ store.online }} / 2 在线</span>
        </div>
        <div>
          当前任务<span class="push dim">{{ store.status }}</span>
        </div>
        <div>检测结果<span class="push dim">暂无判定</span></div>
      </div>
      <div class="row">
        <button :disabled="store.step < 0 || store.busy" @click="open('异常记录')">
          <CircleAlert />异常记录
        </button>
        <button v-if="store.current" :disabled="store.busy" @click="open(store.step < 0 ? '取消' : '终止')">
          {{ store.step < 0 ? '取消任务' : '终止任务' }}
        </button>
        <button class="primary" :disabled="!store.canProceed" @click="open(store.step < 0 ? '开始' : '确认')">
          {{ store.step < 0 ? '开始检测' : store.step === 6 ? '人工确认并完成任务' : '人工确认并进入下一步' }}
        </button>
      </div>
    </section>
  </div>
  <Modal v-if="dialog" :title="dialog === '异常记录' ? dialog : dialog + '操作'" @close="dialog = ''">
    <form class="dialog-form" @submit.prevent="submit">
      <template v-if="dialog === '异常记录'">
        <label>异常类型<input required maxlength="24" v-model.trim="title" /></label>
        <label
          >等级<select v-model="level">
            <option>一般</option>
            <option>重要</option>
            <option>严重</option>
          </select></label
        >
        <label>现场情况<textarea required maxlength="1500" v-model.trim="detail" /></label>
      </template>
      <p v-else-if="dialog === '确认'">
        确认已人工核对「{{ steps[target.step!][1] }}」并记录完成时间？系统不会自动判定合规。
      </p>
      <p v-else>
        {{ dialog }}当前任务？{{
          dialog === '开始'
            ? '本次采用人工确认。' + recordingLabel(d.recording) + '，未启用 AI 识别。'
            : '任务记录将保留在检测档案中。'
        }}
      </p>
      <div class="actions">
        <button type="button" @click="dialog = ''">返回</button
        ><button class="primary" :disabled="store.busy">确定</button>
      </div>
    </form></Modal
  >
</template>
<style scoped lang="scss">
.monitor {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 15rem;
  min-height: 0;
}
.pair {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 18rem;
  flex: 1;
  min-height: 0;
}
.speech {
  height: 135rem;
  padding: 15rem 30rem;
  gap: 28rem;
  position: relative;
  background: linear-gradient(100deg, #12384480, #0a1722 80%);
  border-color: #245766;
  overflow: hidden;
}
.speech:before {
  content: '';
  width: 6rem;
  background: var(--cyan);
  position: absolute;
  inset: 0 auto 0 0;
}
.speech .icon {
  width: 84rem;
  height: 84rem;
  flex: none;
  color: var(--cyan);
  border-radius: 50%;
  border: 1px solid #225562;
  background: #0b202b;
  display: grid;
  place-items: center;
  box-shadow: 0 0 28rem #22e6fa24;
}
.icon svg {
  width: 46rem;
  height: 46rem;
}
.speech h2 {
  font-size: 27rem;
  margin: 4rem 0;
}
.speech button {
  border-radius: 28rem;
}
.checks {
  height: 198rem;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 18rem 26rem;
}
.checks .primary {
  flex: 1;
}
.items > div {
  flex: 1;
  display: flex;
  align-items: center;
  padding: 0 15rem;
  height: 42rem;
  font-size: 18rem;
  border: 1px solid var(--line);
  border-radius: 10rem;
  background: #08131e;
}
.items span {
  gap: 7rem;
}
</style>
