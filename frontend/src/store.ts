import { defineStore } from 'pinia';
import { computed, reactive, ref } from 'vue';

export const pad = (n: number) => String(n).padStart(2, '0');
export function dateOf(d: Date) {
  return [d.getFullYear(), pad(d.getMonth() + 1), pad(d.getDate())].join('-');
}
export const clock = (d: Date) => d.toTimeString().slice(0, 8);
export const steps = [
  ['开始作业', '开始作业流程'],
  ['仪器校准', '仪器设备核查校准'],
  ['接线检测', '接线端子连接检测'],
  ['防护穿戴', '放电安全防护装备佩戴'],
  ['放电作业', '放电作业'],
  ['耐压接线', '耐压实验接线检测'],
  ['完成归档', '完成作业流程'],
];
export interface Person {
  id?: number;
  name: string;
  code: string;
  role: string;
  expiry: string;
  badge: string;
  enabled: boolean;
  type: string;
  reason: string;
}
export const blankPerson = (type = '白名单'): Person => ({
  name: '',
  code: '',
  role: '操作人',
  expiry: '',
  badge: '',
  enabled: true,
  type,
  reason: '',
});
export interface CameraState {
  slot: number;
  host: string;
  name: string;
  port: number;
  channel: number;
  state: string;
  resolution: string;
  stream: string;
  codec: string;
  compat: boolean;
  saved: boolean;
  auto_connect: boolean;
  paused: boolean;
  source_resolution: string;
  source_codec: string;
  hardware: boolean;
  format_pending: boolean;
  warning: string;
}
export const cameraTitle = (c: CameraState) => 'CAM-' + pad(c.slot) + (c.name ? ' · ' + c.name : '');
export interface Task {
  id: string;
  object: string;
  equipment: string;
  station: string;
  flow: string;
  operator: string;
  guard: string;
  date: string;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  status: string;
  step: number | null;
  times: string[];
  count: number;
}
export interface Alarm {
  id: string;
  task: string;
  date: string;
  time: string;
  step: number;
  title: string;
  level: string;
  status: string;
  detail: string;
  note: string;
  source: string;
}
export interface Settings {
  voice: boolean;
  volume: number;
  location: string;
  flow: string;
}
export interface Recording {
  enabled: boolean;
  root: string;
  active: number[];
  warning: string;
  free: number | null;
}
export function recordingLabel(r: Recording) {
  return (
    r.warning ||
    (!r.enabled ? '录像已关闭' : r.active.length ? '录像中 ' + r.active.length + ' / 2' : '等待视频写入')
  );
}
interface State {
  recording: Recording;
  people: Person[];
  settings: Settings;
  tasks: Task[];
  alarms: Alarm[];
  cameras: CameraState[];
  today: string;
}

export const useStation = defineStore('station', () => {
  const data = reactive<State>({
    recording: { enabled: false, root: '', active: [], warning: '', free: null },
    people: [],
    settings: { voice: false, volume: 80, location: '', flow: '' },
    tasks: [],
    alarms: [],
    today: '',
    cameras: [1, 2].map((slot) => ({
      slot,
      name: '',
      host: '',
      port: 554,
      channel: 101,
      state: '未知',
      resolution: '',
      stream: '',
      codec: '',
      compat: false,
      saved: false,
      warning: '',
      auto_connect: false,
      paused: false,
      source_resolution: '',
      source_codec: '',
      hardware: false,
      format_pending: false,
    })),
  });
  const current = computed(() => data.tasks.find((t) => !t.ended_at));
  const step = computed(() => current.value?.step ?? -1);
  const ready = ref(false),
    loaded = ref(false),
    busy = ref(false),
    message = ref('');
  const online = computed(() => (ready.value ? data.cameras.filter((c) => c.state === '在线').length : 0));
  const playing = reactive<Record<number, boolean>>({});
  const canProceed = computed(
    () => ready.value && online.value === 2 && playing[1] && playing[2] && !!current.value && !busy.value,
  );
  const status = computed(() =>
    !ready.value
      ? '服务未连接'
      : !current.value
        ? '暂无任务'
        : step.value < 0
          ? '待开始'
          : online.value < 2
            ? '监控中断'
            : '人工检查中',
  );
  const choices = (role: string) =>
    data.people.filter(
      (p) => p.type === '白名单' && p.enabled && p.role === role && (!p.expiry || p.expiry >= data.today),
    );
  const needsPeople = computed(() => !choices('操作人').length || !choices('监护人').length);
  const guide = computed(() => {
    if (!ready.value) return '本地服务未连接，正在重新获取状态。';
    if (data.cameras.some((c) => !c.host)) return '请在摄像头设置中配置两个机位，连接后核对现场画面。';
    if (online.value < 2) return '请检查未连接的机位。两路均有实时画面后才可开始或推进工序。';
    if (!current.value)
      return needsPeople.value ? '请先登记操作人和监护人。' : '请新建检测任务，选择操作人和监护人。';
    return step.value < 0
      ? '核对任务和现场信息后，手动开始检查。'
      : '当前为人工检查，请按现场作业规程核实后再确认。';
  });
  let timer: number;
  function notify(text: string) {
    message.value = text;
    clearTimeout(timer);
    timer = window.setTimeout(() => (message.value = ''), 3500);
  }
  let seq = 0;
  async function refresh() {
    const id = ++seq;
    try {
      const res = await fetch('/api/state', { cache: 'no-store', signal: AbortSignal.timeout(2800) });
      if (!res.ok) throw Error();
      const value: State = await res.json();
      if (id !== seq) return;
      Object.assign(data, value);
      ready.value = true;
    } catch {
      if (id === seq) ready.value = false;
    } finally {
      loaded.value = true;
    }
  }
  async function save(path: string, body: unknown, method = 'POST') {
    if (!ready.value || busy.value) return false;
    busy.value = true;
    try {
      const r = await fetch('/api/' + path, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-Sentries': 'local' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(6500),
      });
      if (!r.ok) {
        const detail = await r.json().catch(() => null);
        notify(detail?.detail || '提交失败，请检查服务和输入');
        return false;
      }
      return true;
    } catch {
      notify('无法确认操作结果，请检查本地服务并刷新');
      return false;
    } finally {
      await refresh();
      busy.value = false;
    }
  }
  return {
    data,
    current,
    step,
    ready,
    loaded,
    busy,
    message,
    online,
    canProceed,
    playing,
    status,
    choices,
    needsPeople,
    guide,
    notify,
    refresh,
    save,
  };
});
