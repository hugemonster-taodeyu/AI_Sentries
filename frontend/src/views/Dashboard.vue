<script setup lang="ts">
import { computed, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  ArrowUpRight,
  AudioLines,
  BellOff,
  Cable,
  ChartNoAxesCombined,
  ChevronRight,
  ClipboardCheck,
  ClipboardList,
  FolderOpen,
  HardDrive,
  Plus,
  ShieldCheck,
  UserRoundCheck,
  UsersRound,
  Video,
} from 'lucide-vue-next';
import Heading from '../components/Heading.vue';
import Modal from '../components/Modal.vue';
import Steps from '../components/Steps.vue';
import { cameraTitle, useStation, steps } from '../store';
const store = useStation(),
  router = useRouter(),
  d = store.data;
const t = computed(() => store.current);
const alarms = computed(() => d.alarms.slice(0, 5));
const cards = computed(
  () =>
    [
      ['今日已开始', d.tasks.filter((x) => x.started_at?.startsWith(d.today)).length, '次', ClipboardList],
      ['在线机位', store.online, '/ 2', Video],
      ['在册人员', d.people.length, '人', UsersRound],
      ['待复核报警', d.alarms.filter((a) => a.status === '待复核').length, '条', ChartNoAxesCombined],
      ['已完成任务', d.tasks.filter((t) => t.status === '已完成').length, '次', ClipboardCheck],
    ] as const,
);
const show = ref(false);
const form = reactive({ object: '', equipment: '', station: d.settings.location, operator: '', guard: '' });
async function start() {
  if (await store.save('tasks', form)) {
    show.value = false;
    router.push('/monitor');
  }
}
</script>
<template>
  <Heading title="业务主屏" :badge="d.settings.location">
    <RouterLink class="btn" to="/archives"><FolderOpen />检测档案</RouterLink>
    <button class="primary" :disabled="!!t" @click="show = true"><Plus />新建检测任务</button>
  </Heading>
  <div class="dashboard">
    <div class="cards">
      <div v-for="[name, val, unit, icon] in cards" :key="name" class="panel stat">
        <div class="row">{{ name }}<component :is="icon" class="push cyan" /></div>
        <div>
          <b :class="{ cyan: name === '待复核报警' && val > 0 }" class="mono">{{ val }}</b>
          <span>{{ unit }}</span>
        </div>
      </div>
    </div>
    <section class="panel current">
      <h2>
        当前检测任务<span class="tag" :class="{ cyan: t }">{{ store.status }}</span>
        <small v-if="t" class="push mono">{{ t.id }}</small>
      </h2>
      <div class="summary">
        <div class="ring" :style="{ '--pct': ((t?.times.length || 0) / steps.length) * 100 + '%' }">
          <div>
            <b class="mono"
              >{{ t?.times.length ?? '—' }}<small> / {{ steps.length }}</small></b
            ><span>已确认工序</span>
          </div>
        </div>
        <div class="desc" v-if="t">
          <div class="section">{{ t.station }} · {{ t.object }}</div>
          <h2>{{ store.step < 0 ? '任务待开始' : steps[store.step][1] }}</h2>
          <div class="row people">
            <UserRoundCheck class="cyan" />操作人 {{ t.operator }} <ShieldCheck class="cyan" />监护人
            {{ t.guard }}
          </div>
        </div>
        <div class="desc" v-else>
          <h2>尚未创建检测任务</h2>
          <small>登记人员并创建任务后，在监控现场手动开始。</small>
          <RouterLink v-if="store.needsPeople" class="btn link" style="justify-self: start" to="/personnel"
            >登记操作人和监护人<ChevronRight
          /></RouterLink>
        </div>
        <RouterLink class="btn primary push" to="/monitor">进入监控现场<ArrowUpRight /></RouterLink>
      </div>
      <Steps />
    </section>
    <section class="panel devices">
      <h2>
        现场设备<RouterLink class="link push btn" to="/settings?tab=0">设备设置<ChevronRight /></RouterLink>
      </h2>
      <div class="device row" v-for="cam in d.cameras" :key="cam.slot">
        <em><Video /></em>
        <div>
          <b>{{ cameraTitle(cam) }}</b
          ><small> {{ cam.host || '尚未设置地址' }}</small>
        </div>
        <span class="push" :class="cam.state === '在线' ? 'green' : 'dim'"
          ><i class="dot" /> {{ cam.state }}</span
        >
      </div>
      <div class="row"><Cable />双机位同步偏差<b class="cyan mono push">—</b></div>
      <div class="row">
        <HardDrive />录像存储空间<RouterLink class="push" to="/settings?tab=5"
          ><small :class="d.recording.warning ? 'amber' : ''">{{
            d.recording.warning ||
            (d.recording.free === null ? '不可用' : (d.recording.free / 1073741824).toFixed(1) + ' GiB 可用')
          }}</small></RouterLink
        >
      </div>
    </section>
    <section class="panel latest">
      <h2>
        最新报警<RouterLink class="link push btn" to="/archives?tab=alarms"
          >全部报警<ChevronRight
        /></RouterLink>
      </h2>
      <table>
        <thead>
          <tr>
            <th>发生时间</th>
            <th>所属流程</th>
            <th>报警类型</th>
            <th>等级</th>
            <th>处理状态</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="a in alarms"
            :key="a.id"
            @click="router.push({ path: '/archives', query: { tab: 'alarms', id: a.id } })"
          >
            <td>{{ a.time }}</td>
            <td>{{ steps[a.step][0] }}</td>
            <td>{{ a.title }}</td>
            <td>{{ a.level }}</td>
            <td>{{ a.status }}</td>
          </tr>
        </tbody>
      </table>
      <div v-if="!alarms.length" class="empty"><BellOff />暂无报警记录</div>
    </section>
    <section class="panel guide">
      <h2>现场指引<AudioLines class="push cyan" /></h2>
      <div class="section">{{ store.status }}</div>
      <p>{{ store.guide }}</p>
      <RouterLink class="row dim" to="/settings?tab=0"
        >摄像头设置<span class="push"><ChevronRight /></span
      ></RouterLink>
    </section>
  </div>
  <Modal v-if="show" title="新建检测任务" @close="show = false">
    <form class="dialog-form" @submit.prevent="start">
      <p v-if="store.needsPeople">
        缺少可选的操作人或监护人，请先到<RouterLink to="/personnel" class="cyan">人员管理</RouterLink
        >登记并启用。
      </p>
      <p v-else>保存后任务为待开始，需双机位在线才能手动启动。</p>
      <div class="inputs">
        <label
          >检测对象<input required maxlength="20" v-model.trim="form.object" placeholder="输入检测对象"
        /></label>
        <label
          >设备编号<input required maxlength="24" v-model.trim="form.equipment" placeholder="输入设备编号"
        /></label>
        <label>检测工位<input required v-model.trim="form.station" /></label>
        <label
          >检测流程<select>
            <option>{{ d.settings.flow }}</option>
          </select></label
        >
        <label
          v-for="[field, role] in [
            ['operator', '操作人'],
            ['guard', '监护人'],
          ] as const"
          :key="field"
          >{{ role }}
          <select v-model="form[field]" required>
            <option value="" disabled>请选择{{ role }}</option>
            <option v-for="p in store.choices(role)" :key="p.code" :value="p.id">
              {{ p.name }} · {{ p.code }}
            </option>
          </select>
        </label>
      </div>
      <div class="actions">
        <button type="button" @click="show = false">取消</button
        ><button class="primary" :disabled="store.needsPeople || store.busy">保存待开始任务</button>
      </div>
    </form>
  </Modal>
</template>
<style lang="scss" scoped>
.dashboard {
  display: grid;
  flex: 1;
  min-height: 0;
  grid-template-columns: minmax(0, 1.92fr) minmax(0, 1fr);
  grid-template-rows: 144rem minmax(380rem, 1.47fr) minmax(222rem, 1fr);
  gap: 18rem;
}
.cards {
  grid-column: 1/-1;
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 18rem;
}
.stat {
  padding: 20rem 24rem;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  color: var(--soft);
  font-size: 21rem;
}
.stat svg {
  width: 26rem;
  height: 26rem;
}
.stat b {
  font-size: 46rem;
  line-height: 1.1;
  color: white;
  letter-spacing: 1rem;
}
.stat b.cyan {
  color: var(--cyan);
}
.stat span {
  color: var(--dim);
  font-size: 22rem;
}
.current,
.devices,
.guide {
  display: flex;
  flex-direction: column;
}
h2 .tag {
  font-weight: 400;
}
.summary {
  display: flex;
  align-items: center;
  flex: 1;
  padding: 0 12rem;
  gap: 36rem;
}
.ring {
  background: conic-gradient(var(--cyan) var(--pct), #142f3b 0);
  padding: 8rem;
  border-radius: 50%;
  box-shadow: 0 0 50rem #40e5f31c;
  width: 190rem;
  height: 190rem;
  flex: none;
}
.ring div {
  background: radial-gradient(#0c1c28 60%, #081320);
  border-radius: 50%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  color: var(--soft);
}
.ring b {
  font-size: 46rem;
  line-height: 1.16;
  color: white;
}
.ring small {
  font-size: 24rem;
}
.desc {
  display: grid;
  gap: 15rem;
}
.desc h2 {
  font-size: 34rem;
}
.summary .primary {
  height: 64rem;
  padding: 0 28rem;
  font-size: 21rem;
}
.people b,
.devices small {
  display: block;
}
.people em:nth-of-type(2) {
  margin-left: 30rem;
  position: relative;
}
.people em:nth-of-type(2):before {
  position: absolute;
  content: '';
  left: -23rem;
  width: 1px;
  height: 23rem;
  background: var(--line);
}
em {
  display: grid;
  place-items: center;
  width: 48rem;
  height: 48rem;
  border-radius: 12rem;
  border: 1px solid #174351;
  color: var(--cyan);
  background: #102d38;
}
.devices h2 {
  margin-bottom: 18rem;
}
.device {
  border-bottom: 1px solid var(--line);
  flex: 1;
}
.device small {
  margin-top: 5rem;
}
.devices > .row:not(.device) {
  margin-top: 13rem;
  color: var(--soft);
  font-size: 18rem;
}
.latest {
  display: flex;
  flex-direction: column;
  overflow: auto;
}
.latest table {
  margin-top: 24rem;
  table-layout: fixed;
}
.latest .empty {
  padding: 0;
  flex: 1;
}
.guide h2 svg {
  width: 30rem;
  height: 30rem;
}
.guide .section {
  margin: 22rem 0 10rem;
}
.guide p {
  font-size: 21rem;
  line-height: 1.6;
}
.guide .row {
  margin-top: auto;
  border-top: 1px solid var(--line);
  padding-top: 14rem;
  font-size: 18rem;
}
.guide .row span {
  color: var(--soft);
}
</style>
