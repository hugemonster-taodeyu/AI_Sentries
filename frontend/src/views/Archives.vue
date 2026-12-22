<script setup lang="ts">
import { computed, ref, reactive, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  ChevronLeft,
  ChevronRight,
  History,
  Download,
  Search,
  Film,
  FolderOpen,
  RotateCcw,
  Bell,
  ClipboardCheck,
} from 'lucide-vue-next';
import Heading from '../components/Heading.vue';
import Modal from '../components/Modal.vue';
import DateField from '../components/DateField.vue';
import { useStation, steps, pad, type Alarm, type Task } from '../store';
const store = useStation(),
  d = store.data,
  route = useRoute(),
  router = useRouter();
const isAlarm = computed(() => route.query.tab === 'alarms');
const query = () => ({ date: '', text: '', step: '', status: '', level: '' });
const f = reactive(query()),
  applied = ref(query());
const page = ref(1),
  selected = ref('');
const reviewing = ref(''),
  opinion = ref(''),
  decision = ref('整改中');
const match = (text: string) => text.toLowerCase().includes(applied.value.text.toLowerCase().trim());
const findTask = (id: string) => d.tasks.find((t) => t.id === id) || { operator: '—', guard: '—' };
const filtered = computed<(Task | Alarm)[]>(() => {
  const q = applied.value;
  if (isAlarm.value)
    return d.alarms.filter((a) => {
      const t = findTask(a.task);
      return (
        match([a.task, a.title, t.operator, t.guard].join(' ')) &&
        (!q.date || q.date === a.date) &&
        (!q.step || q.step === String(a.step)) &&
        (!q.status || a.status === q.status) &&
        (!q.level || a.level === q.level)
      );
    });
  return d.tasks.filter(
    (t) =>
      match([t.id, t.object, t.equipment, t.operator, t.guard].join(' ')) &&
      (!q.date || q.date === t.date) &&
      (!q.status || t.status === q.status) &&
      (!q.level || (q.level === '2' ? t.count >= 2 : t.count === Number(q.level))),
  );
});
const rows = computed(() => filtered.value.slice((page.value - 1) * 10, page.value * 10));
const current = computed(() => rows.value.find((t) => t.id === selected.value) || rows.value[0]);
const task = computed(() => current.value as Task);
const alarm = computed(() => current.value as Alarm);
const countAt = (i: number) => d.alarms.filter((a) => a.task === task.value.id && a.step === i).length;
function apply() {
  applied.value = { ...f };
  page.value = 1;
  selected.value = '';
}
function reset() {
  Object.assign(f, query());
  apply();
}
watch(
  () => route.fullPath,
  () => {
    reset();
    f.text = String(route.query.task || '');
    f.step = String(route.query.step ?? '');
    apply();
    selected.value = String(route.query.id || '');
    page.value = Math.max(1, 1 + Math.floor(filtered.value.findIndex((t) => t.id === selected.value) / 10));
  },
  { immediate: true },
);
const statusColor = (s: string) => ({ 待复核: 'amber', 已复核: 'green', 整改中: 'red' })[s] || '';
function related(i?: number) {
  router.push({ path: '/archives', query: { tab: 'alarms', task: task.value.id, step: i } });
}
function openReview() {
  selected.value = alarm.value.id;
  reviewing.value = alarm.value.id;
  opinion.value = '';
  decision.value = '整改中';
}
async function save() {
  if (!opinion.value.trim() || !alarm.value || alarm.value.id !== reviewing.value) return;
  if (
    await store.save('alarms/' + alarm.value.id + '/review', { status: decision.value, note: opinion.value })
  ) {
    reviewing.value = '';
    opinion.value = '';
    store.notify('复核意见已保存');
  }
}
function duration(t: Task) {
  if (!t.started_at) return '—';
  if (!t.ended_at) return '进行中';
  return (
    Math.max(
      0,
      Math.round(
        (Date.parse(t.ended_at.replace(' ', 'T')) - Date.parse(t.started_at.replace(' ', 'T'))) / 1000,
      ),
    ) + ' 秒'
  );
}
const heads = computed(() =>
  isAlarm.value
    ? ['报警时间', '关联任务', '所属流程', '报警类型', '等级', '处置状态']
    : ['任务编号', '检测对象', '开始时间', '检测耗时', '报警次数', '任务状态'],
);
function exportRecords() {
  const data = filtered.value.map((r) =>
    'task' in r
      ? [r.date + ' ' + r.time, r.task, steps[r.step][0], r.title, r.level, r.status]
      : [r.id, r.object, r.started_at || '—', duration(r), r.count, r.status],
  );
  const csv = [heads.value, ...data]
    .map((row) =>
      row
        .map(
          (cell) =>
            '"' +
            String(cell)
              .replace(/^[=+@-]/, "'$&")
              .replaceAll('"', '""') +
            '"',
        )
        .join(','),
    )
    .join('\r\n');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv' }));
  link.download = (isAlarm.value ? '异常报警' : '检测任务') + '.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function selectRow(id: string) {
  selected.value = id;
}
</script>
<template>
  <Heading title="检测档案">
    <template #meta
      ><small>{{ current?.date.slice(5).replace('-', ' 月 ') }} {{ current ? '日' : '' }}</small></template
    >
    <RouterLink class="btn" to="/playback"><History />历史回放</RouterLink>
    <button @click="exportRecords" :disabled="!rows.length"><Download />导出记录</button>
  </Heading>
  <form class="filters panel" @submit.prevent="apply">
    <DateField v-model="f.date" placeholder="选择日期" />
    <label class="field search"
      ><Search /><input
        v-model="f.text"
        :placeholder="isAlarm ? '关联任务 / 报警类型 / 人员' : '任务编号 / 设备名称 / 人员'"
    /></label>
    <template v-if="isAlarm">
      <select v-model="f.step">
        <option value="">全部流程</option>
        <option v-for="(s, i) in steps" :key="i" :value="String(i)">{{ s[0] }}</option>
      </select>
      <select v-model="f.level">
        <option value="">全部等级</option>
        <option>一般</option>
        <option>重要</option>
        <option>严重</option>
      </select>
      <select v-model="f.status">
        <option value="">全部状态</option>
        <option>待复核</option>
        <option>整改中</option>
        <option>已复核</option>
        <option>误报关闭</option>
      </select>
    </template>
    <template v-else>
      <select v-model="f.status">
        <option value="">全部任务状态</option>
        <option v-for="s in ['待开始', '进行中', '已取消', '已终止', '已完成']" :key="s">{{ s }}</option>
      </select>
      <select v-model="f.level">
        <option value="">全部报警次数</option>
        <option value="0">0 次</option>
        <option value="1">1 次</option>
        <option value="2">2 次及以上</option>
      </select>
    </template>
    <button class="primary push"><Search />查询</button
    ><button type="button" @click="reset"><RotateCcw />重置</button>
  </form>
  <div class="list-layout">
    <section class="panel">
      <div class="tabs">
        <button :class="{ selected: !isAlarm }" @click="router.push('/archives')">检测任务记录</button>
        <button :class="{ selected: isAlarm }" @click="router.push('/archives?tab=alarms')">
          异常报警记录
        </button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th v-for="h in heads" :key="h">{{ h }}</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="r in rows"
              :key="r.id"
              @click="selectRow(r.id)"
              :class="{ chosen: current?.id === r.id }"
            >
              <template v-if="'task' in r">
                <td class="mono">{{ r.date.slice(5) }} {{ r.time }}</td>
                <td class="cyan mono">
                  <b>{{ r.task }}</b>
                </td>
                <td>{{ steps[r.step][0] }}</td>
                <td>{{ r.title }}</td>
                <td>
                  <span :class="['tag', r.level === '重要' ? 'amber' : r.level === '严重' ? 'red' : 'cyan']">{{
                    r.level
                  }}</span>
                </td>
                <td>
                  <span :class="['tag', statusColor(r.status)]">{{ r.status }}</span>
                </td>
              </template>
              <template v-else>
                <td class="cyan mono">
                  <b>{{ r.id }}</b>
                </td>
                <td>{{ r.object }}</td>
                <td class="mono">{{ r.started_at?.slice(5, 16) || '—' }}</td>
                <td>{{ duration(r) }}</td>
                <td :class="r.count ? 'amber' : 'dim'">{{ r.count }} 次</td>
                <td>
                  <span :class="['tag', r.status === '已完成' ? 'green' : '']">{{ r.status }}</span>
                </td>
              </template>
              <td>
                <button class="link">详情<ChevronRight /></button>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="!rows.length" class="empty">
          {{ filtered.length ? '暂无匹配记录' : isAlarm ? '暂无报警记录' : '暂无任务记录' }}
        </div>
      </div>
      <div class="foot">
        共 {{ filtered.length }} 条记录<span class="push">每页 10 条</span>
        <button title="上一页" :disabled="page === 1" @click="page--"><ChevronLeft /></button
        ><button class="active">{{ page }}</button>
        <button title="下一页" :disabled="page * 10 >= filtered.length" @click="page++">
          <ChevronRight />
        </button>
      </div>
    </section>
    <section class="panel details">
      <div v-if="!current" class="empty">请选择记录</div>
      <template v-else-if="!isAlarm">
        <h2>
          检测任务详情<small class="push mono cyan">{{ task.id }}</small>
        </h2>
        <h2>
          {{ task.object }}<span class="tag push">{{ task.status }}</span>
        </h2>
        <p>{{ task.station }} · {{ task.equipment }}</p>
        <p>创建于 {{ task.created_at }} · {{ task.flow }}</p>
        <p v-if="task.started_at">开始 {{ task.started_at }}　{{ duration(task) }}</p>
        <p>操作人 {{ task.operator }}　｜　监护人 {{ task.guard }}</p>
        <div class="section">
          人工确认记录<small>{{ task.times.length }} / {{ steps.length }} 已确认</small>
        </div>
        <div class="log" v-for="(s, i) in steps" :key="i">
          <small class="mono">{{ pad(i + 1) }}</small
          >{{ s[0] }}<time class="push">{{ task.times[i]?.slice(11) || '—' }}</time>
          <button class="link amber" v-if="countAt(i)" @click="related(i)">{{ countAt(i) }} 条报警</button
          ><span v-else :class="task.times[i] ? 'green' : 'dim'">{{
            task.times[i] ? '已确认' : '未确认'
          }}</span>
        </div>
        <div class="actions">
          <button @click="related()"><Bell />关联报警（{{ task.count }}）</button>
          <RouterLink class="primary btn" :to="{ path: '/playback', query: { task: task.id } }"
            ><History />查询回放</RouterLink
          >
        </div>
      </template>
      <template v-else>
        <h2>
          报警证据<span :class="['tag push', statusColor(alarm.status)]">{{ alarm.status }}</span>
        </h2>
        <h2>
          {{ alarm.title
          }}<RouterLink
            class="btn push link mono"
            :to="
              alarm.task === store.current?.id ? '/monitor' : { path: '/archives', query: { id: alarm.task } }
            "
            ><FolderOpen />{{ alarm.task }}</RouterLink
          >
        </h2>
        <p>{{ alarm.detail }}</p>
        <p>{{ alarm.source }} · {{ alarm.date }} {{ alarm.time }}</p>
        <div class="empty media"><Film />可查询报警前后 15 秒的录像</div>
        <div class="section">
          处置记录<small>{{ steps[alarm.step][0] }} · {{ findTask(alarm.task).operator }}</small>
        </div>
        <p>{{ alarm.note }}</p>
        <div class="actions">
          <RouterLink class="btn" :to="{ path: '/playback', query: { task: alarm.task, alarm: alarm.id } }"
            ><History />查询回放</RouterLink
          >
          <button class="primary" @click="openReview"><ClipboardCheck />复核处置</button>
        </div>
      </template>
    </section>
  </div>
  <Modal v-if="reviewing" title="复核处置" @close="reviewing = ''">
    <form class="dialog-form" @submit.prevent="save">
      <label
        >处置状态<select v-model="decision">
          <option>整改中</option>
          <option>误报关闭</option>
          <option>已复核</option>
        </select></label
      >
      <label>复核意见<textarea required v-model.trim="opinion" /></label>
      <div class="actions"><button class="primary">保存复核意见</button></div>
    </form>
  </Modal>
</template>
<style scoped lang="scss">
.search {
  width: 398rem;
}
.filters select {
  width: 205rem;
}
.details h2 + h2 {
  margin-top: 22rem;
}
.tag {
  font-weight: 400;
}
.details p {
  display: flex;
  align-items: center;
  gap: 8rem;
  font-size: 18rem;
  color: var(--soft);
  margin-top: 13rem;
  overflow-wrap: anywhere;
}
.section {
  padding: 20rem 0 11rem;
  border-top: 1px solid var(--line);
  margin-top: 20rem;
}
.log {
  display: flex;
  align-items: center;
  gap: 14rem;
  border-bottom: 1px solid var(--line);
  font-size: 18rem;
  min-height: 48rem;
  height: 54rem;
}
.log > :last-child {
  width: 95rem;
  justify-content: flex-end;
  text-align: right;
}
.details .actions > * {
  flex: 1;
}
.details .actions {
  padding-top: 16rem;
}
.media-head {
  margin: 22rem 0 14rem;
  gap: 0;
}
.media-head button {
  border-radius: 9rem;
  height: 40rem;
}
.chosen {
  background: #123743;
  color: var(--cyan);
}
.media {
  background: #040b11;
  flex: 1;
  min-height: 126rem;
  max-height: 210rem;
  border: 1px solid var(--line);
  border-radius: 16rem;
}
.timeline {
  margin-top: 12rem;
  font-size: 18rem;
}
.timeline .row {
  justify-content: space-between;
}
.line {
  height: 5rem;
  background: #33757e;
  margin: 12rem 0;
  position: relative;
}
.line:after {
  content: '';
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  background: #ff817b;
  box-shadow: 0 0 0 7rem #ff827f26;
  border-radius: 50%;
  width: 16rem;
  height: 16rem;
}
</style>
